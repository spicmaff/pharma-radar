"""Read-only replay of handoff tar snapshots; never opens the working SQLite database."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import tarfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from biomedical_normalization.adapters import normalize_dossier
from biomedical_normalization.contract import digest
from biomedical_normalization.search_bridge import identify_items
from biomedical_normalization.service import NormalizationService
from biomedical_normalization.contract import VERSION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{32}", args.run):
        raise ValueError("Invalid run id")
    args.output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    cards, status, question = [], None, None
    with tarfile.open(args.archive, "r|xz") as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith(".json"):
                continue
            if "/decisions-v5/" + args.run + "/" in "/" + member.name:
                data = json.loads(archive.extractfile(member).read())
                if member.name.endswith("/status.json"):
                    status = data
                elif "key" in data and "metrics" in data:
                    cards.append(data)
            elif member.name.endswith("/questions/" + args.run + ".json"):
                question = json.loads(archive.extractfile(member).read())
    if not cards or status is None or question is None:
        raise ValueError("Requested snapshot is incomplete or archive layout is unsupported")
    indexed = {card["key"]: card for card in cards}
    ordered = [indexed[row["key"]] for row in status["rows"]]
    if len(ordered) != status["done"] or len(indexed) != len(cards):
        raise ValueError("Snapshot count/integrity mismatch")
    if any(card.get("input_hash") != status["hash"] for card in ordered):
        raise ValueError("Stale dossier input hash")
    baseline = dict(run=args.run, started=status["started"], updated=status["updated"],
        speed=status["speed"], state=status["state"], inputs=status["hash"],
        records=status["records"], nct=status["ncts"], expected=status["total"], saved=len(ordered),
        failed=len(status["failures"]), buckets=dict(Counter(c["triage"]["bucket"] for c in ordered)),
        phase=dict(Counter(c["context"]["phase"] for c in ordered)),
        criteria={key: sum(c["metrics"].get(key) is not None for c in ordered)
                  for key in sorted(set().union(*(c["metrics"] for c in ordered)))},
        literature=dict(Counter(c["papers"]["status"] for c in ordered)),
        paired=sum(bool(c["cross14"]["metrics"]["supported"]) for c in ordered) if all("cross14" in c for c in ordered) else None,
        linked=sum(bool(c["cross14"]["metrics"]["linked"]) for c in ordered) if all("cross14" in c for c in ordered) else None,
        robust=sum(bool(c["policy"]["disagreement"]["robust"]) for c in ordered) if all("policy" in c for c in ordered) else None,
        economy=dict(Counter(c["economics"]["status"] for c in ordered)),
        feeds=[[v["country"], v["status"], len(v["records"])] for v in question.get("national14", [])],
        coverage=[[z.get("country"), z.get("status"), z.get("updates_loaded"), z.get("total")]
                  for z in question.get("coverage", [])])
    baseline_equal = baseline == json.loads(args.baseline.read_text()) if args.baseline else None
    (args.output / "observed-baseline.json").write_text(json.dumps(baseline, ensure_ascii=False, indent=2) + "\n")
    service = NormalizationService(dict(schema_version=VERSION, entities=[], sources=[], relations=[]))
    failures, observations, copied_claims, examples = [], 0, 0, []
    with (args.output / "preservation-ledger.jsonl").open("w") as ledger:
        for card in ordered:
            try:
                src = dict(id="archive:" + args.run + ":" + card["key"], url="urn:radar:archive:" + args.run,
                    version=card.get("version") or "historical-snapshot", available_at=status["updated"],
                    license="internal-project-snapshot-not-redistributed", status="unverified")
                output = normalize_dossier(card, source=src, service=service)
                row = dict(key=card["key"], input_sha256=digest(card), output_raw_sha256=digest(output["raw"]),
                           raw_equal=card == output["raw"], integrity_valid=output["integrity"]["valid"],
                           input_claims=len((card.get("evidence") or {}).get("claims") or []),
                           output_claims=len(output["claims"]), admission_promotions=sum(c["admission_ready"] for c in output["claims"]))
                if not row["raw_equal"] or not row["integrity_valid"] or row["input_claims"] != row["output_claims"]:
                    failures.append(row)
                observations += 1
                copied_claims += row["output_claims"]
                name = str(card.get("name", "")).casefold()
                if len(examples) < 3 and any(token in name for token in ("olaparib", "trastuzumab deruxtecan", "car-t")):
                    fn = "example-" + card["key"] + ".json"
                    (args.output / fn).write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
                    examples.append(dict(name=card.get("name"), file=fn))
                ledger.write(json.dumps(row, ensure_ascii=False) + "\n")
            except Exception as error:
                failures.append(dict(key=card.get("key"), error_type=type(error).__name__, error=str(error)))
    grouped = identify_items(question.get("items") or [], service, as_of=(question.get("params") or {}).get("end"))
    report = dict(run=args.run, archive=str(args.archive), scope="structural preservation only; no identity ground truth",
        observed_baseline_equal_to_handoff=baseline_equal, dossiers=len(ordered), normalized_dossiers=observations,
        preserved_claims=copied_claims, failures=failures, input_events=len(question.get("items") or []),
        retained_mentions=grouped["retained_mentions"], all_events_accounted_for=grouped["all_input_events_accounted_for"],
        unresolved_mentions=sum(m["resolution"]["canonical_id"] is None for m in grouped["mentions"]),
        catalogue="empty deliberately; no fabricated identities or acceptance", examples=examples,
        elapsed_seconds=time.monotonic()-started)
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not failures and baseline_equal is not False and grouped["all_input_events_accounted_for"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
