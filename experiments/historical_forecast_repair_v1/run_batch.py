"""Execute frozen historical packets in separate, guarded product processes.

This controller may hash evaluator documents but never sends them to workers.
It does not start services or change any product implementation.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from replay_worker import validate_packet

BASE = "b1c48f6080d4ab053ed545072b7d8e1476258b21"
PROTOCOL_SHA = "aa281ed8a10c2edb192008fa81e153639259d5050dd0a250635d3c3b8465b57f"
EXPERIMENT = "experiments/historical_forecast_repair_v1"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def git(stage, *args):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    return subprocess.check_output(["git", "-C", str(stage), *args], env=env, text=True).strip()


def attest_product(stage, expected_head):
    subprocess.run(["git", "-C", str(stage), "merge-base", "--is-ancestor", BASE, "HEAD"], check=True,
                   env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    if git(stage, "rev-parse", "HEAD") != expected_head:
        raise ValueError("Unexpected frozen product commit")
    if git(stage, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Commit the implementation before a measured run")
    diff = git(stage, "diff", "--name-only", BASE, "--", ".")
    changes = diff.splitlines()
    tracked = git(stage, "ls-files").splitlines()
    product = {f: sha(stage / f) for f in tracked if not f.startswith(EXPERIMENT+"/")
               and (stage / f).is_file()}
    return {"head": git(stage, "rev-parse", "HEAD"), "base": BASE,
            "base_tree": git(stage, "rev-parse", BASE + "^{tree}"),
            "tracked_product_file_hashes": product, "product_changes_from_base": changes}


def freeze(cycle, packets, receipt_path, forecast_dir, evaluator_manifest):
    root = cycle / "stage" / EXPERIMENT
    if sha(root / "protocol.json") != PROTOCOL_SHA:
        raise ValueError("The pre-execution protocol hash changed")
    inventory, pmids = {}, set()
    for path in packets:
        packet = validate_packet(json.loads(path.read_text()))
        for source in packet["xml_sources"]:
            f = cycle / source["path"]
            body = f.read_bytes()
            if hashlib.sha256(body).hexdigest() != source["sha256"]:
                raise ValueError("Captured source bytes do not match frozen receipt: " + str(f))
            observed = [x.text for x in ET.fromstring(body).findall("PubmedArticle/MedlineCitation/PMID")]
            if len(observed) != len(set(observed)) or set(observed) != set(source["pmids"]):
                raise ValueError("Actual XML PMID set differs from receipt")
            if pmids.intersection(observed):
                raise ValueError("Repeated source PMID across cases")
            pmids.update(observed)
            inventory[source["path"]] = {"sha256": source["sha256"], "bytes": len(body), "pmids": observed}
    payload = {"schema": "historical-input-freeze/1", "frozen_at": now(),
               "product_execution_started": False, "protocol_sha256": PROTOCOL_SHA,
               "packet_hashes": {x.name: sha(x) for x in packets},
               "forecast_packet_hashes": {x.name: sha(forecast_dir / x.name)
                                           for x in packets if (forecast_dir / x.name).exists()},
               "evaluator_manifest_sha256": sha(evaluator_manifest),
               "evaluator_manifest_path": str(evaluator_manifest.relative_to(cycle)),
               "worker_sha256": sha(root / "replay_worker.py"),
               "controller_sha256": sha(Path(__file__)), "verified_raw_sources": inventory,
               "case_count": len(packets), "unique_pmids": len(pmids),
               "original_historical_web_edition_verified": False}
    save(receipt_path, payload)
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycle", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--head", required=True)
    parser.add_argument("--expanded-forecasts", action="store_true")
    parser.add_argument("--packet-dir", default="packets")
    parser.add_argument("--forecast-dir", default="packets/forecast_requests")
    parser.add_argument("--evaluator-manifest",default="evaluator/cases.json")
    parser.add_argument("--input-arm",choices=['unchanged_pubmed_packets','expanded_pre_cutoff_documents','independent_raw_pubmed'],default=None)
    args = parser.parse_args()
    cycle = args.cycle.resolve()
    packet_dir=(cycle/args.packet_dir).resolve()
    forecast_dir=(cycle/args.forecast_dir).resolve()
    evaluator_manifest=(cycle/args.evaluator_manifest).resolve()
    if not packet_dir.is_relative_to(cycle/'packets') or not forecast_dir.is_relative_to(cycle/'packets'):
        raise ValueError('Participant directories must be inside this cycle/packets')
    if not evaluator_manifest.is_relative_to(cycle/'evaluator'):
        raise ValueError('Evaluator manifest must be in the worker-denied evaluator directory')
    if not args.run_id or any(x in args.run_id for x in ("/", "..")):
        raise ValueError("Invalid run ID")
    batch = cycle / "results" / args.run_id
    batch.mkdir(parents=True, exist_ok=False)
    stage = cycle / "stage"
    code = stage / EXPERIMENT
    packets = sorted(packet_dir.glob("*.json"))
    if not packets:raise ValueError('No participant packets supplied')
    if args.case:
        packets = [p for p in packets if p.stem in args.case]
        if set(p.stem for p in packets) != set(args.case):
            raise ValueError("Unknown case ID")
    before = attest_product(stage, args.head)
    save(batch / "product-attestation-before.json", before)
    manifest = freeze(cycle, packets, batch / "input-freeze.json",forecast_dir,evaluator_manifest)
    started = now()
    timer = time.perf_counter()
    rows = []
    for packet in packets:
        logdir = batch / "controller-logs"
        logdir.mkdir(exist_ok=True)
        command = [str(cycle / "runtime/venv/bin/python"), "-B", str(code / "replay_worker.py"),
                   "--cycle", str(cycle), "--packet", str(packet), "--run-id", args.run_id]
        forecast_path = forecast_dir / packet.name
        if args.expanded_forecasts and forecast_path.exists():
            command.extend(["--forecast-input",str(forecast_path)])
        row = {"id": packet.stem, "started_at": now(), "command": command, "timeout_seconds": args.timeout}
        t0 = time.perf_counter()
        stdout, stderr = logdir / (packet.stem + ".stdout.txt"), logdir / (packet.stem + ".stderr.txt")
        try:
            with stdout.open("w") as out, stderr.open("w") as err:
                completed = subprocess.run(command, cwd=stage, stdout=out, stderr=err, timeout=args.timeout,
                                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
            row.update(exit_code=completed.returncode, timed_out=False)
        except subprocess.TimeoutExpired:
            row.update(exit_code=None, timed_out=True)
        row.update(finished_at=now(), controller_wall_seconds=time.perf_counter() - t0,
                   stdout_sha256=sha(stdout), stderr_sha256=sha(stderr))
        output = batch / packet.stem / "product-result.json"
        row["product_result_present"] = output.exists()
        if output.exists():
            row["product_result_sha256"] = sha(output)
            result = json.loads(output.read_text())
            row.update(original_status=result["original_question"]["status"],
                       source_probe_status=result["source_probe"]["status"],
                       source_probe_card_count=result["source_probe"]["card_count"])
        save(logdir / (packet.stem + ".receipt.json"), row)
        rows.append(row)
        print(json.dumps({k: row.get(k) for k in ("id", "exit_code", "timed_out", "product_result_present",
                                                "original_status", "source_probe_status", "source_probe_card_count")}), flush=True)
    after = attest_product(stage, args.head)
    save(batch / "product-attestation-after.json", after)
    unchanged = before["tracked_product_file_hashes"] == after["tracked_product_file_hashes"]
    input_unchanged = all(sha(packet_dir / k) == v for k, v in manifest["packet_hashes"].items())
    forecast_inputs_unchanged = all(sha(forecast_dir / k)==v
                                   for k,v in manifest["forecast_packet_hashes"].items())
    summary = {"schema": "historical-batch-receipt/1", "run_id": args.run_id, "started_at": started,
               "finished_at": now(), "wall_seconds": time.perf_counter() - timer,
               "system_base": BASE, "product_unchanged": unchanged, "input_packets_unchanged": input_unchanged,
               "protocol_sha256": PROTOCOL_SHA, "input_freeze_sha256": sha(batch / "input-freeze.json"),
               "worker_processes": rows, "process_failures": sum(x["exit_code"] != 0 for x in rows),
               "platform": {"python_controller": sys.version, "platform": platform.platform(), "machine": platform.machine()},
               "no_services_started": True, "production_data_used": False, "paid_APIs_used": False}
    summary["input_arm"] = args.input_arm or ("expanded_pre_cutoff_documents" if args.expanded_forecasts else "unchanged_pubmed_packets")
    summary["forecast_inputs_unchanged"] = forecast_inputs_unchanged
    save(batch / "batch-receipt.json", summary)
    if not unchanged or not input_unchanged or not forecast_inputs_unchanged:
        raise RuntimeError("Frozen input or product changed during execution")


if __name__ == "__main__":
    main()
