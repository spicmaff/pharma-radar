"""Verify archived Ask runs, replay a full question in a private data directory, or check golden answers.

Run with the service interpreter. Each command creates a new receipt; caller chooses the
destination. Replay preserves the saved request and uses live public providers. Only public
study and regulator observations are projected from the read-only local archive.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BLADDER = "c03cd37e1fea4fa4a810d99d7ee48c20"
BREAST = "7842222464d6415fa5db33d1916e0e90"
MELANOMA = "2d3dd0ff98da48ae91651030c68a941a"
SCREEN = {"review": 1, "combo": 2, "watch": 40, "hold": 1, "resolve": 5}


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")


def ledger(data, ident):
    if not re.fullmatch(r"[a-f0-9]{32}", ident):
        raise ValueError("Invalid run ID")
    return data / "decisions-v5" / ident


def summarize(data, ident):
    query_file = data / "questions" / (ident + ".json")
    q = read(query_file)
    d = ledger(data, ident)
    status_file = d / "status.json"
    relay_file = data / "relay15" / (ident + ".json")
    status = read(status_file) if status_file.is_file() else {}
    relay = read(relay_file) if relay_file.is_file() else {}
    field = lambda row, keys: {key: row.get(key) for key in keys}
    items = q.get("items", [])
    result = dict(id=ident, question=q["question"], created=q["created"],
                  query_sha256=sha(query_file), query_state=q.get("state"), mode=q.get("speed"),
                  all_pages=q.get("pages_full"), scope=q.get("params"), model_field=q.get("model"),
                  selection_rows=len(items), events=len(q.get("event_ledger", items)),
                  runtime=q.get("runtime"), ncts=len({i["nct"] for i in items if i.get("nct")}),
                  journal=q.get("event_ledger") is not None, event_dates=sorted(
                      {i["date"] for i in items if i.get("date")}), web_coverage=q.get("source_coverage", []),
                  archive_rows=q.get("archive"), summary=q.get("summary"), notes=q.get("notes", []),
                  sources=dict(Counter(i.get("source") for i in items)), kinds=dict(Counter(i.get("kind") for i in items)))
    if relay:
        result.update(relay_sha256=sha(relay_file), relay_wall_seconds=(relay["finished"] - relay["started"]) / 1000
                      if relay.get("finished") else None)
    if status:
        rows = status["rows"]
        result["dossiers"] = dict(**field(status, ("state", "version", "done", "total", "counts", "fetched",
                                    "errors", "started", "updated", "records", "hash", "failures")),
                                    status_sha256=sha(status_file), method_sha256=status.get("method_manifest", {}).get("hash"),
                                    modality=dict(Counter(r.get("kind") for r in rows)),
                                    source_health=status.get("source_health"),
                                    literature_status=dict(Counter(str(r.get("literature_status")) for r in rows)),
                                    quantitative_inputs=dict(Counter(str(r.get("known")) for r in rows)))
        result["examples"] = []
        for row in rows:
            if row["name"].casefold() not in ("olaparib", "imlunestrant", "nivolumab"):
                continue
            card_file = d / (row["key"] + ".json")
            card = read(card_file)
            result["examples"].append(dict(
                **field(row, ("name", "key", "papers", "depth", "known", "kind", "bucket")), card_sha256=sha(card_file),
                metric_keys=list(card["metrics"]), known_keys=[k for k, v in card["metrics"].items() if v is not None],
                papers_sample=[field(p, ("pmid", "ncts", "matched_ncts", "kind", "date")) for p in card["papers"].get("papers", [])[:2]]))
    return result


def history(args):
    source = args.archive.resolve()
    runs = [summarize(source, ident) for ident in (BLADDER, BREAST, MELANOMA)]
    statuses = []
    for path in sorted((source / "decisions-v5").glob("*/status.json")):
        s = read(path)
        statuses.append({k: s.get(k) for k in ("id", "state", "done", "total", "counts", "version")} | {"sha256": sha(path)})
    write(args.output, dict(runs=runs, questions=len(list((source / "questions").glob("*.json"))),
                            statuses=statuses, screenshot_counts=SCREEN,
                            screenshot_final_status_matches=[s["id"] for s in statuses if s["state"] == "done"
                                and s["done"] == s["total"] == 49 and Counter(s["counts"]) == Counter(SCREEN)]))


def archive_inputs(source_data, data):
    """Match the normal search index without copying accounts, tokens, private notes or job history."""
    from research import seed
    seed()
    source = source_data / "radar.sqlite3"
    local = sqlite3.connect(data / "radar.sqlite3", uri=True)
    try:
        local.execute("PRAGMA foreign_keys=ON")
        local.execute("ATTACH DATABASE ? AS archive", (source.as_uri() + "?mode=ro",))
        public = ("ClinicalTrials.gov", "FDA", "PMDA", "MHLW", "NMPA", "CDE")
        marks = ",".join("?" for _ in public)
        obs = f"SELECT * FROM archive.observation WHERE source IN ({marks})"
        with local:
            local.execute("INSERT OR REPLACE INTO main.asset SELECT * FROM archive.asset")
            local.execute(f"INSERT INTO main.snapshot SELECT s.* FROM archive.snapshot s WHERE EXISTS "
                          f"(SELECT 1 FROM archive.observation o WHERE o.hash=s.hash AND o.source IN ({marks}))", public)
            local.execute("INSERT INTO main.observation " + obs, public)
            local.execute("INSERT INTO main.study SELECT t.* FROM archive.study t JOIN main.observation o ON o.id=t.snapshot_id")
            if local.execute("SELECT 1 FROM archive.sqlite_master WHERE name='knowledge_source_state'").fetchone():
                local.execute("CREATE TABLE main.knowledge_source_state(observation TEXT, at TEXT, status TEXT, PRIMARY KEY(observation,at))")
                local.execute("INSERT INTO main.knowledge_source_state SELECT s.observation,s.at,s.status FROM archive.knowledge_source_state s "
                              "JOIN main.observation o ON o.id=s.observation")
        return {t: local.execute("SELECT count(*) FROM main." + t).fetchone()[0] for t in ("asset", "observation", "study")}
    finally:
        local.close()


def result(data, ident):
    from quality_check import digest
    from decision_policy_v2 import KEYS
    s = summarize(data, ident)
    q = read(data / "questions" / (ident + ".json"))
    d = ledger(data, ident)
    status = read(d / "status.json")
    rows = status["rows"]
    if status["state"] != "done" or not rows or len(rows) != status["total"] or status["total"] != status["done"]:
        raise ValueError("Incomplete dossier batch")
    if len({r["key"] for r in rows}) != len(rows) or status.get("failures") or digest(q["items"]) != status["hash"]:
        raise ValueError("Dossier ledger differs from query")
    files, pmids, linked, inputs = {}, set(), set(), set()
    examples = []
    for row in rows:
        key = row["key"]
        if not re.fullmatch("[0-9a-f]{18}", key):
            raise ValueError("Invalid dossier key")
        path = d / (key + ".json")
        card = read(path)
        if card["key"] != key or card["input_hash"] != status["hash"] or set(card["metrics"]) != set(KEYS):
            raise ValueError("Dossier input or criteria mismatch " + key)
        if any(c.get("date", "") > q["params"]["end"] for c in card["inputs"]):
            raise ValueError("Event beyond cutoff " + key)
        if row["known"] != sum(v is not None for v in card["metrics"].values()):
            raise ValueError("Counter differs from values " + key)
        files[path.name] = sha(path)
        inputs.update(t.get("event_id") for t in card["inputs"] if t.get("event_id"))
        for paper in card["papers"].get("papers", []):
            if any(paper.get(k) and paper[k] > q["params"]["end"] for k in ("date", "indexed")):
                raise ValueError("Publication after cutoff " + key)
            pmid = str(paper.get("pmid") or "")
            if pmid:
                pmids.add(pmid)
                if set(paper.get("matched_ncts") or []) & set(card["ncts"]):
                    linked.add(pmid)
        if len(examples) < 6 and card["ncts"] and card["papers"].get("papers"):
            examples.append({"key": key, "name": card["name"], "ncts": card["ncts"],
                             "role": card["roles"], "bucket": card["triage"]["bucket"],
                             "first_papers": [{"pmid": p.get("pmid"), "ncts": p.get("matched_ncts"), "kind": p.get("kind")}
                                              for p in card["papers"]["papers"][:2]]})
    import decision_hub
    audit = decision_hub.dispatch("audit", {"id": ident})
    if audit["failed"] or audit["counts"]["checked"] != len(files):
        raise ValueError("Read-back evidence audit failed")
    s.update(cards_verified=len(files), cards_sha256=digest(files), card_files=files, integrity=audit,
             distinct_pmids=len(pmids), pmids_matching_card_nct=len(linked), events_referenced_by_cards=len(inputs),
             clinical_examples=examples)
    return s


def replay(args):
    source = args.archive.resolve()
    data = args.data.resolve()
    if data == source or data.is_relative_to(source) or source.is_relative_to(data):
        raise ValueError("Use a separate empty replay directory")
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(data.iterdir()) or args.output.exists() or args.output.with_suffix(".start.json").exists():
        raise ValueError("Replay destination must be new; inspect an existing run without submitting another")
    os.environ["RADAR_DATA"] = str(data)
    import query_engine
    import decision_hub
    archived_query = source / "questions" / (args.ident + ".json")
    original = read(archived_query)
    if original.get("parent"):
        raise ValueError("A standalone archived question is required")
    request = {k: original.get(k) for k in ("question", "speed", "pages_full")}
    seed = archive_inputs(source, data)
    start = time.monotonic()
    ident = query_engine.dispatch("submit", request)["id"]
    write(args.output.with_suffix(".start.json"), dict(id=ident, source=original["id"], source_sha256=sha(archived_query),
                                                      request=request, seed_counts=seed))
    print("run", ident, flush=True)
    while True:
        q = query_engine.dispatch("read", {"id": ident})
        if q["state"] == "error":
            raise ValueError(q["summary"])
        if q["state"] == "done":
            break
        time.sleep(0.5)
    if not q.get("items"):
        write(args.output, {"run": summarize(data, ident), "seconds": time.monotonic()-start})
        raise ValueError("Empty result")
    finished_search = time.monotonic()
    previous = None
    while True:
        status = decision_hub.dispatch("status", {"id": ident})
        if status.get("state") in ("error", "partial"):
            raise ValueError("Incomplete " + str(status.get("failures")))
        current = (status.get("state"), status.get("fetched"), status.get("done"), status.get("total"))
        if current != previous:
            print("status", *current, flush=True)
            previous = current
        if status.get("state") == "done":
            break
        time.sleep(2.0)
    done = time.monotonic()
    write(args.output, {"run": result(data, ident), "source_id": original["id"], "seed_counts": seed,
                        "search_seconds": finished_search-start, "query_to_complete_seconds": done-start})


def golden(args):
    import tempfile
    from checks import quality_pair_candidate as candidate
    from checks import quality_pair_benchmark as benchmark
    args.work.mkdir(parents=True, exist_ok=False)
    sets = []
    for series, tasks_path, gold_path, ref in (
        ("development", benchmark.PACK, benchmark.GOLD, ROOT/"fixtures/quality_pair_retest/quality_pair_radar.json"),
        ("control", *candidate.control_paths(), ROOT/"fixtures/quality_pair_holdout/quality_pair_radar.json"),
    ):
        tasks = read(tasks_path)
        reference = {r["task_id"]: r for r in read(ref)["records"]}
        output = []
        for task in tasks["tasks"]:
            task_id = task["task_id"]
            receipt = args.work / (task_id + ".json")
            with tempfile.TemporaryDirectory(dir=args.work) as data:
                env = dict(os.environ, RADAR_DATA=data, RADAR_LOCAL_DIR=str(Path(data)/"model-off"), PYTHONDONTWRITEBYTECODE="1")
                subprocess.run([sys.executable, "-B", str(ROOT/"checks/quality_pair_candidate.py"), "one", str(tasks_path),
                                task_id, str(receipt)], check=True, env=env)
            record = read(receipt)
            calls = record["calls"]
            if calls["frozen_registry_reads"] != 1 or calls["unavailable_literature_adapter"] != 1:
                raise ValueError(f"{task_id}: a frozen source adapter was bypassed")
            if calls["network_calls"] or calls["llm_calls"]:
                raise ValueError(f"{task_id}: unexpected external call")
            output.append(record)
        scored = candidate.evaluate(tasks, tasks_path, gold_path, output)
        sets.append(dict(series=series, original_sha256=sha(ref), score={k: scored[k] for k in ("correct","total")},
                         answers=[dict(task=r["task_id"], sha256=r["answer_sha256"], seconds=r["seconds"],
                                       exact=r["answer_sha256"] == reference[r["task_id"]]["answer_sha256"],
                                       network_calls=r["calls"]["network_calls"], model_calls=r["calls"]["llm_calls"])
                                  for r in output]))
    write(args.output, sets)
    if not all(a["exact"] for s in sets for a in s["answers"]):
        raise ValueError("Archived answer changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("history")
    p.add_argument("archive", type=Path)
    p.add_argument("output", type=Path)
    p = sub.add_parser("replay")
    p.add_argument("archive", type=Path)
    p.add_argument("data", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--ident", default=BLADDER, choices=[BLADDER, BREAST, MELANOMA])
    p = sub.add_parser("inspect")
    p.add_argument("data", type=Path)
    p.add_argument("ident")
    p.add_argument("output", type=Path)
    p = sub.add_parser("golden")
    p.add_argument("work", type=Path)
    p.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "inspect":
        os.environ["RADAR_DATA"] = str(args.data.resolve())
        write(args.output, result(args.data, args.ident))
    else:
        {"history": history, "replay": replay, "golden": golden}[args.command](args)


if __name__ == "__main__":
    main()
