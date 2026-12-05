#!/usr/bin/env python3
"""Paired saved-information replay on exact public CT.gov inputs, with no inference.

Rebuilds an admitted card in the caller's empty data directory using the existing
controlled public fixture helper. This is presentation acceptance, not a new
ordinary DEEP run, a retrieval-recall experiment, or model validation.
"""
from argparse import ArgumentParser
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("source", "baseline", "data", "plan", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    source, baseline, data, plan, output = (getattr(args, k).resolve() for k in ("source", "baseline", "data", "plan", "output"))
    if any("Pharma_Radar_Pilot" in p.parts for p in (source, baseline, data, plan, output)):
        parser.error("Use isolated copies, never the production checkout/data.")
    if data == output or data.is_relative_to(source) or output.is_relative_to(source):
        parser.error("Data and output must be separate from source.")
    if (data.exists() and any(data.iterdir())) or (output.exists() and any(output.iterdir())):
        parser.error("Replay refuses to overwrite a previous data/output run.")
    data.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    os.environ.update(RADAR_DATA=str(data), RADAR_PLAN=str(plan), RADAR_AUTO_RUN="0",
        RADAR_ALLOW_REMOTE_LLM="0", PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    os.chdir(source)

    def manifest(root):
        names = subprocess.check_output(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"]).split(b"\0")
        return {name.decode(): digest((root / name.decode()).read_bytes()) for name in sorted(set(names))
                if name and (root / name.decode()).is_file() and not (root / name.decode()).is_symlink()}
    before = manifest(source)
    network_attempts = []
    def network_guard(event, arguments):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            network_attempts.append(event)
            raise OSError("Network is forbidden in saved-information replay")
    sys.addaudithook(network_guard)
    from test_result_dossier_integration import copy_public_fixture, fixture_root, QUESTION_ID, CARD_KEY
    from test_result_dossier_context import rebuild_public_fixture
    import export_rights
    import result_dossier_service as service
    from result_dossier_render import render_result_dossier

    copy_public_fixture(fixture_root(), data)
    rebuild = rebuild_public_fixture(data)
    export_rights.initialize(data / "export_policy.sqlite3")
    data_before = {str(p.relative_to(data)): digest(p.read_bytes()) for p in data.rglob("*") if p.is_file()}
    request = {"id": QUESTION_ID, "key": CARD_KEY}
    saved = service._load_saved(request)
    (output / "admitted-card.json").write_bytes(json_bytes(saved["card"]))
    started = time.monotonic()
    view = service.dispatch("view", request)
    view_seconds = time.monotonic() - started
    started = time.monotonic()
    summary = service.dispatch("summary", request)
    summary_seconds = time.monotonic() - started
    started = time.monotonic()
    html = render_result_dossier(view)
    render_seconds = time.monotonic() - started
    (output / "view.json").write_bytes(json_bytes(view))
    (output / "summary.json").write_bytes(json_bytes(summary))
    (output / "report.html").write_text(html, encoding="utf-8")
    (output / "summary.html").write_text('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PHARMA RADAR — обзор</title><body>' + summary["html"] + '</body></html>', encoding="utf-8")

    # The same admitted card bytes enter both pure presentation adapters.
    # This comparison is not a second clinical admission under the old code.
    child = r"""
import json,sys,pathlib,socket
sys.dont_write_bytecode=True
sys.path.insert(0,sys.argv[1])
def deny(*a,**kw): raise AssertionError('No network during baseline presentation')
socket.socket.connect=deny
from result_dossier_contract import build_result_dossier
from result_dossier_render import render_result_dossier
out=pathlib.Path(sys.argv[2])
card=json.loads((out/'admitted-card.json').read_text())
view=build_result_dossier(card,run_id=sys.argv[3])
(out/'baseline-view.json').write_text(json.dumps(view,ensure_ascii=False,sort_keys=True,indent=2)+'\n')
(out/'baseline-report.html').write_text(render_result_dossier(view))
"""
    subprocess.run([sys.executable, "-B", "-c", child, str(baseline), str(output), QUESTION_ID],
                   cwd=baseline, env=os.environ.copy(), check=True)
    old = json.loads((output / "baseline-view.json").read_bytes())
    if old["results"] != view["results"] or old["sections"] != view["sections"]:
        raise AssertionError("The information layer changed scientific result rows or their sections")
    data_after = {str(p.relative_to(data)): digest(p.read_bytes()) for p in data.rglob("*") if p.is_file()}
    if data_before != data_after:
        raise AssertionError("Delivery changed saved input or export-policy bytes")
    after = manifest(source)
    if before != after:
        raise AssertionError("Source changed during replay")
    if network_attempts:
        raise AssertionError("Network was attempted during replay")
    info, coverage, tasks = summary["information"], summary["search_coverage"], summary["next_steps"]
    receipt = {
        "schema": "dossier-information-acceptance/1", "at_utc": datetime.now(timezone.utc).isoformat(),
        "source_commit": subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip(),
        "baseline_commit": subprocess.check_output(["git", "-C", str(baseline), "rev-parse", "HEAD"], text=True).strip(),
        "source_manifest": before, "source_unchanged": True, "saved_files_unchanged": True,
        "public_rebuild": rebuild, "new_model_calls": 0, "external_requests": 0,
        "presentation_input_sha256": digest((output / "admitted-card.json").read_bytes()),
        "same_scientific_rows": True, "results": len(view["results"]), "source_records": len(view["source_inventory"]),
        "before": {"coverage_lanes": len(old.get("search_coverage", {}).get("lanes", [])),
                   "next_steps": len(old.get("next_steps", {}).get("items", [])),
                   "report_bytes": (output / "baseline-report.html").stat().st_size},
        "after": {"coverage_lanes": len(coverage["lanes"]), "source_summaries": len(coverage["sources"]),
                  "coverage_scope": coverage["scope"], "world_recall": coverage["world_recall"],
                  "key_result_refs": len(info["key_results"]), "key_result_metrics": [r["metric"] for r in info["key_results"]],
                  "next_steps": len(tasks["items"]), "next_steps_status": tasks["status"],
                  "next_steps_recorded": tasks["total_recorded"], "next_steps_omitted": tasks.get("omitted_count"),
                  "summary_json_bytes": len(json_bytes(summary)), "summary_html_bytes": len(summary["html"].encode()),
                  "view_json_bytes": len(json_bytes(view)), "report_bytes": len(html.encode())},
        "timings_seconds_this_machine": {"view": view_seconds, "summary": summary_seconds, "full_render": render_seconds},
        "limitations": ["One public saved case; not a new ordinary execution or global recall/quality benchmark.",
                        "Current clinical rebuild uses exact public CT.gov bytes; historical native receipts are not reused.",
                        "Paired baseline is a pure presentation adapter on the same admitted input, not a separate admission."],
    }
    receipt["artifacts"] = {p.name: {"sha256": digest(p.read_bytes()), "bytes": p.stat().st_size}
                            for p in sorted(output.iterdir()) if p.is_file()}
    (output / "receipt.json").write_bytes(json_bytes(receipt))
    print(json.dumps({k: receipt[k] for k in ("same_scientific_rows", "results", "before", "after", "timings_seconds_this_machine")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
