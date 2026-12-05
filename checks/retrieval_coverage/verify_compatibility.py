#!/usr/bin/env python3
"""Run selected integration boundaries in an explicit, isolated offline snapshot.

Tests retain their original assertions. No network or model quality is inferred.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

DEFAULT_PATTERNS = [
    "test_retrieval*.py",
    "test_decision_lit*.py",
    "test_decision_papers.py",
    "test_source_inventory.py",
    "test_integration_research.py",
    "test_integration_source_date_projection.py",
    "test_public_research_tools.py",
]


def source_manifest(source):
    raw = subprocess.check_output(
        ["git", "-C", str(source), "ls-files", "-co", "--exclude-standard", "-z"]
    )
    paths = sorted(set(raw.decode().split("\0")) - {""})
    return {
        name: hashlib.sha256((source / name).read_bytes()).hexdigest()
        for name in paths
        if (source / name).is_file() and not (source / name).is_symlink()
    }


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pattern", action="append", dest="patterns")
    args = parser.parse_args()
    source, data, plan, output = (
        value.resolve() for value in (args.source, args.data, args.plan, args.output)
    )
    if any("Pharma_Radar_Pilot" in path.parts for path in (source, data, plan, output)):
        raise SystemExit("Use only an isolated source and data snapshot.")
    if data == source or output == source or source in output.parents or source in data.parents:
        raise SystemExit("Data and output must be separate from the source worktree.")
    if output.exists():
        raise SystemExit("A fresh output directory is required; receipts are immutable.")
    if not (plan / "method_registry.json").is_file():
        raise SystemExit("An isolated planning snapshot with method_registry.json is required.")
    data.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True)
    private = output / "environment"
    for name in ("home", "cache", "tmp"):
        (private / name).mkdir(parents=True)
    os.environ.update({
        "RADAR_DATA": str(data),
        "RADAR_PLAN": str(plan),
        "RADAR_AUTO_RUN": "0",
        "RADAR_RESEARCH_NETWORK": "0",
        "RADAR_SEMANTIC_MODELS": "0",
        "RADAR_LOCAL_RUNTIME": "0",
        "RADAR_NATIVE_DEVICE": "cpu",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "HOME": str(private / "home"),
        "XDG_CACHE_HOME": str(private / "cache"),
        "TMPDIR": str(private / "tmp"),
    })
    sys.dont_write_bytecode = True
    # tempfile may already have been imported by the unittest loader.
    import tempfile
    tempfile.tempdir = str(private / "tmp")
    os.chdir(source)
    sys.path.insert(0, str(source))
    before = source_manifest(source)
    head = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True
    ).strip()
    diff = subprocess.check_output(["git", "-C", str(source), "diff", "--binary"])
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    network_attempts = []
    active = {"enabled": True, "test": "test discovery"}

    def network_guard(event, arguments):
        if not active["enabled"] or event not in {
            "socket.connect", "socket.getaddrinfo", "socket.sendto"
        }:
            return
        if event == "socket.getaddrinfo":
            host, port = arguments[:2]
        else:
            address = arguments[1] if event == "socket.connect" else arguments[-1]
            if isinstance(address, str):  # Local UNIX sockets are not external I/O.
                return
            if not isinstance(address, tuple) or not address:
                return
            host, port = address[:2]
        # Never reach the observed application or model services, even on loopback.
        protected_service = port in {8926, 11434}
        loopback = host in {None, "localhost", b"localhost"}
        try:
            ip = ipaddress.ip_address(host.decode() if isinstance(host, bytes) else str(host))
            loopback = loopback or ip.is_loopback or bool(
                getattr(ip, "ipv4_mapped", None) and ip.ipv4_mapped.is_loopback
            )
        except ValueError:
            pass
        if loopback and not protected_service:
            return
        network_attempts.append({
            "test": active["test"], "event": event, "host": str(host)[:256], "port": port
        })
        raise OSError("Unmocked external or protected-service request is forbidden.")

    class ObservedResult(unittest.TextTestResult):
        def startTest(self, test):
            active["test"] = str(test)
            super().startTest(test)

    patterns = args.patterns or DEFAULT_PATTERNS
    sys.addaudithook(network_guard)
    ids = []
    with (output / "unittest.log").open("w") as stream:
        try:
            with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                tests = {}
                for pattern in patterns:
                    for case in flatten(unittest.defaultTestLoader.discover(str(source), pattern=pattern)):
                        tests.setdefault(case.id(), case)
                ids = sorted(tests)
                result = unittest.TextTestRunner(
                    stream=stream, verbosity=2, resultclass=ObservedResult
                ).run(unittest.TestSuite(tests[key] for key in ids))
        finally:
            active["enabled"] = False
    after = source_manifest(source)
    changed = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))
    (output / "source-manifest.json").write_text(json.dumps(before, indent=2) + "\n")
    (output / "test-ids.json").write_text(json.dumps(ids, indent=2) + "\n")
    receipt = {
        "schema": "pharma-retrieval-compatibility-acceptance/1",
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "source": str(source), "source_commit": head,
        "tracked_diff_sha256": hashlib.sha256(diff).hexdigest(),
        "source_manifest_sha256": hashlib.sha256(
            (output / "source-manifest.json").read_bytes()
        ).hexdigest(),
        "python": sys.version, "python_executable": sys.executable,
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "patterns": patterns, "tests": result.testsRun,
        "failures": len(result.failures), "errors": len(result.errors),
        "skipped": [{"test": str(test), "reason": reason} for test, reason in result.skipped],
        "expected_failures": len(result.expectedFailures),
        "unexpected_successes": len(result.unexpectedSuccesses),
        "failure_details": [
            {"test": str(test), "traceback": detail}
            for test, detail in result.failures + result.errors
        ],
        "network_attempts": network_attempts,
        "source_changed_during_run": changed,
        "successful": bool(result.testsRun and result.wasSuccessful() and not network_attempts and not changed),
        "log_sha256": hashlib.sha256((output / "unittest.log").read_bytes()).hexdigest(),
        "planning_sha256": {
            name: hashlib.sha256((plan / name).read_bytes()).hexdigest()
            for name in ("method_registry.json", "requirements.json")
            if (plan / name).is_file()
        },
        "resource_policy": {"execution": "serial suite",
            "process_nice": os.getpriority(os.PRIO_PROCESS, 0),
            "thread_environment": {key: os.environ[key] for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
            "external_network_and_protected_services": "blocked",
            "model_environment": "disabled"},
        "limitations": [
            "Engineering and controlled integration checks, not scientific or model-quality validation.",
            "A successful text merge or test suite does not qualify untested external worker deliveries.",
            "No live source completeness, GPU inference or production deployment is evaluated.",
        ],
    }
    (output / "results.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: receipt[key] for key in (
        "source_commit", "tests", "failures", "errors", "skipped", "successful",
        "network_attempts", "source_changed_during_run", "elapsed_seconds"
    )}, ensure_ascii=False))
    return 0 if receipt["successful"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
