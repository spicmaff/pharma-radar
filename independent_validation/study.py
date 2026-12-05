"""Freeze an independent study first; run descriptive development baselines later.

Usage requires an evaluator-owned history input. Control answers are never
copied into the source repository, runner prompt or development result folder.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import platform
import statistics
import time
from pathlib import Path

from .build_research_bundle import build
from .conformance import synthetic_bundle, oracle_submission
from .core import (SCHEMA, ContractError, digest, freeze, load_json, public_pack,
                   verify_freeze, validate_bundle, blank_submission, write_json)
from .baselines import run_baseline, stable_answer_hash, temporal_prevalence
from .capture import prepare_manual
from .evaluator import evaluate
from .exposure import audit_repository
from .stats import probability_metrics


def _subset(bundle, splits, *, track=None):
    value = copy.deepcopy(bundle)
    value["tasks"] = [t for t in value["tasks"] if t["split"] in splits]
    if track:
        for task in value["tasks"]:
            if task["track"] != "synthetic_conformance":
                task["track"] = track
                task["input"]["scope"] = "independent_public_source_search" if track == "open_web" else "finite_reference_pool_not_exhaustive_web"
    ids = {t["task_id"] for t in value["tasks"]}
    families = {t["family_id"] for t in value["tasks"]}
    value["gold"] = [g for g in value["gold"] if g["task_id"] in ids]
    value["sources"] = [s for s in value["sources"] if s["family_id"] in families]
    value["protocol"]["release_track"] = track or "sourcecard_conformance"
    return value


def prepare_study(history_file, package_dir, private_parent, repositories):
    history = load_json(history_file)
    package_dir, private_parent = Path(package_dir), Path(private_parent)
    if package_dir.resolve() in private_parent.resolve().parents or private_parent.resolve() == package_dir.resolve():
        raise ContractError("control directory must be outside source package")
    private = private_parent / "study-v1"
    private.mkdir(parents=True, exist_ok=False, mode=0o700)
    checks = []
    for i, repo in enumerate(repositories):
        audit = audit_repository(history, repo)
        write_json(private / f"exposure-{i}.json", audit, exclusive=True)
        checks.append(audit)
    if not checks or any(not c["control_text_exposure_gate"] for c in checks):
        raise ContractError("control exposure gate failed; inspect private audit; do not score")
    bundle = build(history)
    synth = synthetic_bundle()
    bundle["tasks"].extend(synth["tasks"])
    bundle["sources"].extend(synth["sources"])
    bundle["gold"].extend(synth["gold"])
    bundle["protocol"].update(
        name="PHARMA RADAR independent validation v1",
        exposure_audit_sha256=[digest(c) for c in checks],
        exposure_gate="no_control_match_in_scanned_preexisting_project_text",
        code_and_protocol="hash-locked at local freeze; not an external timestamp authority",
        acceptance="no missing-data imputation; no universal quality score; expert judgment pending",
        conformance_tasks=8, sourcecard_research_tasks=20,
        openweb_research_tasks=20,
        inference_status="descriptive_pilot_only; no clinical_or_commercial_superiority_claim")
    counts = validate_bundle(bundle)
    write_json(private / "master-curation.json", history, exclusive=True)
    write_json(private / "master-bundle.json", bundle, exclusive=True)
    data = package_dir / "data"
    dev = _subset(bundle, {"development", "conformance"})
    opened = _subset(bundle, {"development"}, track="open_web")
    control = _subset(bundle, {"control"}, track="open_web")
    # Each track is frozen BEFORE any response is scored. Hashes of the sealed
    # control may be shared; the documents and answers are not committed to git.
    source_manifest = freeze(dev, data / "frozen-sourcecard-development")
    web_manifest = freeze(opened, data / "frozen-openweb-development")
    control_manifest = freeze(control, private / "frozen-openweb-control")
    write_json(data / "development-bundle.json", dev, exclusive=True)
    write_json(data / "openweb-development-bundle.json", opened, exclusive=True)
    public = {"schema": SCHEMA, "status": "frozen_before_execution",
              "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
              "combined_counts": counts,
              "sourcecard_development": source_manifest,
              "openweb_development": web_manifest,
              "control_commitment": {"manifest_sha256": digest(control_manifest),
                                     "bundle_sha256": control_manifest["bundle_sha256"],
                                     "files": control_manifest["files"], "splits": control_manifest["splits"],
                                     "custody": "procedural_same_unix_user_not_truly_blind", "executions": 0},
              "exposure_audit": [{"repository_commit": c["repository_commit"], "scanned_file_count": c["scanned_file_count"],
                                  "scanned_file_hashes_sha256": c["scanned_file_hashes_sha256"], "control_text_exposure_gate": True} for c in checks],
              "limits": ["Control creator saw reference labels.", "A separate custodian is required before a truly blinded evaluation."]}
    write_json(data / "release-commitment.json", public, exclusive=True)
    return {"counts": counts, "control_directory": str(private / "frozen-openweb-control"),
            "sourcecard_sha256": source_manifest["bundle_sha256"], "openweb_sha256": web_manifest["bundle_sha256"],
            "control_sha256": control_manifest["bundle_sha256"]}


def historical_baselines(frozen):
    tasks = {t["task_id"]: t for t in load_json(Path(frozen) / "development/tasks.json")}
    gold = load_json(Path(frozen) / "development/gold.json")
    observations = []
    for record in gold:
        for event in record.get("historical_outcomes", {}).get("events", []):
            if event.get("binary_label") not in (0, 1):
                continue
            observations.append({"case_id": record["task_id"] + ":" + event["kind"], "task_id": record["task_id"],
                                 "as_of": tasks[record["task_id"]]["as_of"], "target": event["kind"],
                                 "horizon_end": event["horizon_end"], "outcome": event["binary_label"],
                                 "horizon_days": (dt.date.fromisoformat(event["horizon_end"]) - dt.date.fromisoformat(tasks[record["task_id"]]["as_of"])).days,
                                 "outcome_available_at": event["event_date"], "split": "development"})
    results = []
    for record in observations:
        eligible = [r for r in observations if r["task_id"] != record["task_id"]]
        prevalence = temporal_prevalence(eligible, record["as_of"], record["target"], horizon_days=record["horizon_days"])
        references = {"uninformative_0.5": .5, "always_event": 1., "never_event": 0.,
                      "temporally_available_development_prevalence": prevalence["probability"]}
        results.append({**record, "baselines": {name: {"probability": p,
                                "metrics": probability_metrics([p], [record["outcome"]]) if p is not None else None}
                                for name, p in references.items()}, "prevalence_training": prevalence})
    return {"kind": "retrospective_event_specific_reference_models", "rows": results,
            "pooled_success_score": None,
            "limits": ["Hand-selected historical labels; no unbiased forecast validation.",
                       "Endpoints and horizons differ and are never pooled.",
                       "Phase is used as a retrieval ranking heuristic, not as an invented success probability."]}


def run_development(package_dir, output_parent):
    package_dir = Path(package_dir)
    root = Path(output_parent) / "development-v1"
    root.mkdir(parents=True, exist_ok=False)
    frozen = package_dir / "data/frozen-sourcecard-development"
    manifest = verify_freeze(frozen)
    pack = public_pack(frozen, "development")
    write_json(root / "sourcecard-pack-evaluator-index.json", pack, exclusive=True)
    summaries = []
    for method in ("bm25", "phase_recency", "all_eligible", "abstain"):
        hashes, timings, reports = [], [], []
        for repeat in range(1, 4):
            start = time.perf_counter()
            response = run_baseline(pack, method, k=5)
            elapsed = time.perf_counter()-start
            write_json(root / f"{method}-{repeat}-submission.json", response, exclusive=True)
            report = evaluate(frozen, "development", response)
            write_json(root / f"{method}-{repeat}-report.json", report, exclusive=True)
            hashes.append(stable_answer_hash(response)); timings.append(elapsed); reports.append(report)
        summaries.append({"method": method, "repeats": 3, "semantic_hashes": hashes,
                          "semantic_replay_identical": len(set(hashes)) == 1,
                          "wall_seconds_total_call": timings, "wall_seconds_median": statistics.median(timings),
                          "summary": reports[0]["summary"], "resources": reports[0]["resources"]})
    conformance_pack = public_pack(frozen, "conformance")
    synthetic = oracle_submission(conformance_pack, load_json(frozen / "conformance/gold.json"))
    synthetic_report = evaluate(frozen, "conformance", synthetic)
    write_json(root / "synthetic-oracle-conformance.json", synthetic_report, exclusive=True)
    write_json(root / "historical-baselines.json", historical_baselines(frozen), exclusive=True)
    openweb = package_dir / "data/frozen-openweb-development"
    web_pack = public_pack(openweb, "development")
    write_json(root / "openweb-pack-evaluator-index.json", web_pack, exclusive=True)
    for name in ("pharma-radar", "ordinary-chatgpt"):
        sub = blank_submission(web_pack, name)
        write_json(root / (name + "-openweb-not-run.json"), sub, exclusive=True)
        write_json(root / (name + "-openweb-report.json"), evaluate(openweb, "development", sub), exclusive=True)
    prepare_manual(web_pack, root / "ordinary-chatgpt-openweb-prompts")
    strict = public_pack(frozen, "development", strict_snapshot=True)
    summary = {"schema": SCHEMA, "status": "development_baselines_executed",
               "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
               "python": platform.python_version(), "platform": platform.platform(),
               "sourcecard_benchmark_sha256": manifest["bundle_sha256"],
               "research_tasks": len(pack["tasks"]), "participant_sourcecards": len(pack["sources"]),
               "synthetic_conformance_tasks": len(conformance_pack["tasks"]), "baselines": summaries,
               "strict_historical_primary_sources": len(strict["sources"]),
               "new_pharma_radar_vs_chatgpt": {"status": "not_run", "superiority_claim": False},
               "control_executions": 0, "paid_api_calls": 0,
               "notes": ["Measured runs are simple local retrieval baselines on a small fact-card corpus.",
                         "Perfect synthetic oracle checks the scorer, not product quality.",
                         "No closed-control answers were evaluated or supplied to a system.",
                         "New matched full research sessions require real independent outputs and shared source adjudication."]}
    write_json(root / "experiment-summary.json", summary, exclusive=True)
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    q = sub.add_parser("prepare"); q.add_argument("--history", required=True); q.add_argument("--package", required=True); q.add_argument("--private", required=True); q.add_argument("--repo", action="append", required=True)
    q = sub.add_parser("run-development"); q.add_argument("--package", required=True); q.add_argument("--out", required=True)
    args = p.parse_args()
    result = prepare_study(args.history, args.package, args.private, args.repo) if args.action == "prepare" else run_development(args.package, args.out)
    print(json.dumps({k: v for k, v in result.items() if k != "baselines"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
