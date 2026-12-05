#!/usr/bin/env python3
"""Read-only source, isolated output. No network/models/GPU; fixed-corpus compatibility, not scientific validation."""
import argparse
import hashlib
import importlib.abc
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--test-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--regression", action="append", default=[])
    args = parser.parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    if output.exists():
        raise SystemExit("Use a new output directory; historical checks are immutable.")
    output.mkdir(parents=True)
    (output / "tmp").mkdir()
    (output / "radar-data").mkdir()
    (output / "plan").mkdir()
    os.environ.update(RADAR_DATA=str(output / "radar-data"), RADAR_PLAN=str(output / "plan"),
                      TMPDIR=str(output / "tmp"), RADAR_RESEARCH_NETWORK="0",
                      RADAR_SEMANTIC_MODELS="0", RADAR_SCIENCE_NETWORK="0",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      TOKENIZERS_PARALLELISM="false", CUDA_VISIBLE_DEVICES="",
                      OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
                      PYTHONDONTWRITEBYTECODE="1")
    tempfile.tempdir = str(output / "tmp")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    blocked = {"network": 0, "subprocess": 0, "model_import": 0, "foreign_write": 0,
               "foreign_database": 0}

    def safe_path(value):
        try:
            return Path(os.fspath(value)).resolve().is_relative_to(output)
        except (TypeError, ValueError):
            return False

    def at_fd(value, fd=-1):
        path = Path(os.fspath(value))
        if not path.is_absolute() and isinstance(fd, int) and fd >= 0:
            path = Path(os.readlink("/proc/self/fd/" + str(fd))) / path
        return path

    def audit(event, values):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.bind"}:
            blocked["network"] += 1
            raise RuntimeError("External/local socket access blocked in projection check")
        if event in {"subprocess.Popen", "os.system", "os.posix_spawn"}:
            blocked["subprocess"] += 1
            raise RuntimeError("Process/model execution blocked in projection check")
        if event == "open":
            filename, mode, flags = values
            write = (isinstance(mode, str) and any(x in mode for x in "wax+")) or (
                isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT |
                                                    os.O_TRUNC | os.O_APPEND))
            if write and not isinstance(filename, int) and not safe_path(filename):
                blocked["foreign_write"] += 1
                raise RuntimeError("Write outside isolated output blocked")
        if event in {"os.mkdir", "os.remove", "os.rmdir"}:
            fd = values[2] if event == "os.mkdir" else values[1]
            if not safe_path(at_fd(values[0], fd)):
                blocked["foreign_write"] += 1
                raise RuntimeError("Filesystem mutation outside isolated output blocked")
        if event in {"os.rename", "os.replace"} and not all(
                safe_path(at_fd(values[i], values[i + 2])) for i in (0, 1)):
            blocked["foreign_write"] += 1
            raise RuntimeError("Filesystem rename outside isolated output blocked")

    class NoModels(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname.split(".")[0] in {"torch", "transformers", "sentence_transformers",
                                         "onnxruntime", "llama_cpp", "tensorflow", "jax", "cupy"}:
                blocked["model_import"] += 1
                raise RuntimeError("Model/GPU library import blocked")
            return None

    original_connect = sqlite3.connect

    def connect(database, *pos, **kw):
        raw = os.fspath(database)
        path = raw[5:].split("?", 1)[0] if raw.startswith("file:") else raw
        if raw != ":memory:" and not safe_path(path):
            blocked["foreign_database"] += 1
            raise RuntimeError("Foreign/production database blocked")
        return original_connect(database, *pos, **kw)

    sqlite3.connect = connect
    sys.meta_path.insert(0, NoModels())
    sys.addaudithook(audit)

    files = ["retrieval_coverage/bridge.py", "retrieval_coverage/ranking.py",
             "retrieval_coverage/engine.py", "retrieval_coverage/models.py",
             "retrieval_coverage/identity.py", "source_inventory.py",
             "publication_evidence_runtime.py"]
    manifest = {f: hashlib.sha256((source / f).read_bytes()).hexdigest() for f in files}
    spec = importlib.util.spec_from_file_location("projection_interop_checks", args.test_file.resolve())
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    for name in args.regression:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName(name))
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    (output / "tests.log").write_text(log.getvalue())
    outcome = {"schema": "retrieval-projection-check/1", "source": str(source),
               "source_manifest": manifest, "test_sha256": hashlib.sha256(args.test_file.read_bytes()).hexdigest(),
               "tests": {"run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
                         "skipped": len(result.skipped), "successful": result.wasSuccessful()},
               "regression_modules": args.regression,
               "fixture_scope": "Controlled engineering inputs are SYNTHETIC, not biomedical findings.",
               "blocked_attempts": blocked, "network_calls": 0, "model_calls": 0, "gpu_calls": 0,
               "environment": {"python": sys.version, "nice": os.nice(0), "threads": 1,
                               "radar_data": os.environ["RADAR_DATA"]},
               "real_corpus": None}
    if args.corpus:
        from copy import deepcopy
        from retrieval_coverage.bridge import evidence_candidates, inventory_extension
        from publication_evidence_runtime import enrich_query_record
        from source_inventory import query_view
        fixture_path = source / "fixtures/retrieval_controls.json"
        fixture = json.loads(fixture_path.read_text())
        cases = []
        for case in fixture["cases"]:
            file = args.corpus.resolve() / case["id"] / "report.json"
            report = json.loads(file.read_text())
            before = digest(report)
            bridge = evidence_candidates(report)
            expected = {p["pmid"] for p in case["publications"]}
            ranks = {r["retrieval_id"]: r for r in report["ranking"]}
            row = {
                "case": case["id"], "report_sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                "groups": len(report["records"]), "candidate_order_unchanged":
                    [c["candidate_id"] for c in bridge["candidates"]] ==
                    [r["retrieval_id"] for r in report["records"]],
                "full_rank_receipts_projected": sum(c.get("ranking") == ranks[c["candidate_id"]]
                                                    for c in bridge["candidates"]),
                "reading": {},
            }
            compiled = {"status": "admitted", "interpretation_hash": digest(
                            {"fixture_case": case["id"], "scope": "engineering selection replay"}),
                        "retrieval": {"products": [case["name"]], "conditions": [case["condition"]],
                                      "clinical_qualifiers": [], "end": "2026-12-04"}}
            for speed in ("fast", "deep"):
                question = {"semantic_query": compiled, "speed": speed, "items": [],
                            "event_ledger": [], "retrieval_evidence": deepcopy(bridge)}
                receipt = enrich_query_record(question, network=False)["publication_evidence"]["acquisition"]
                row["reading"][speed] = {
                    "selected": receipt["selected_pmids"],
                    "deferred_count": len(receipt["deferred_pmids"]),
                    "deferred_sha256": digest(receipt["deferred_pmids"]),
                    "priority_sha256": digest(receipt["reading_priority"]),
                    "known_selected": sorted(expected.intersection(receipt["selected_pmids"])),
                    "network_requests": receipt["network_requests"],
                    "selection_method": receipt["selection_method"],
                }
            q = {"source_inventory": inventory_extension(report)}
            projected = query_view(q, None).get("retrieval_coverage")
            row["coverage_projected_exactly"] = (isinstance(projected, dict) and
                projected.get("streams") == report["coverage"] and
                projected.get("sources") == report["sources"] and
                projected.get("counts") == report["counts"])
            row["input_report_unchanged"] = before == digest(report)
            cases.append(row)
        outcome["real_corpus"] = {
            "path": str(args.corpus.resolve()), "fixture_sha256": hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
            "scope": "Historical public cached records through actual bridge, inventory and primary selector. "
                     "Engineering scope envelope; no acquisition, clinical admission, neural inference or world recall.",
            "cases": cases,
            "sums": {"groups": sum(c["groups"] for c in cases),
                     "rank_receipts": sum(c["full_rank_receipts_projected"] for c in cases),
                     "order_unchanged_cases": sum(c["candidate_order_unchanged"] for c in cases),
                     "coverage_exact_cases": sum(c["coverage_projected_exactly"] for c in cases)},
        }
    outcome["source_changed_during_run"] = [f for f, sha in manifest.items()
        if hashlib.sha256((source / f).read_bytes()).hexdigest() != sha]
    (output / "result.json").write_text(json.dumps(outcome, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"tests": outcome["tests"], "blocked_attempts": blocked,
                      "source_changed_during_run": outcome["source_changed_during_run"],
                      "real_corpus_sums": (outcome["real_corpus"] or {}).get("sums"),
                      "result": str(output / "result.json")}, ensure_ascii=False))
    return 0 if result.wasSuccessful() and not outcome["source_changed_during_run"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
