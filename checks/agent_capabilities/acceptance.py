#!/usr/bin/env python3
"""Offline full regression with explicit isolated data and durable evidence."""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import unittest


def digest_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_manifest(root):
    listing = subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"])
    names = sorted(set(x.decode() for x in listing.split(b"\0") if x))
    return {name: digest_file(root / name) for name in names
            if (root / name).is_file() and not (root / name).is_symlink()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pattern", default="test*.py")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    data, plan, output = args.data.resolve(), args.plan.resolve(), args.output.resolve()
    if not (plan / "method_registry.json").is_file():
        raise SystemExit("Supply an isolated RADAR_PLAN snapshot with method_registry.json.")
    if any("Pharma_Radar_Pilot" in p.parts for p in (data, plan, output)):
        raise SystemExit("Production directories are forbidden; supply isolated data/results.")
    if data == root or output == root:
        raise SystemExit("Use separate data and results directories.")
    data.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    os.environ["RADAR_DATA"] = str(data)
    os.environ["RADAR_PLAN"] = str(plan)
    os.chdir(root)
    sys.path.insert(0, str(root))
    before = source_manifest(root)
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    network_attempts = []
    active = {"enabled": True, "test": "test discovery"}

    def network_guard(event, arguments):
        if not active["enabled"] or event not in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            return
        if event == "socket.getaddrinfo":
            host, port = arguments[:2]
        else:
            address = arguments[1] if event == "socket.connect" else arguments[-1]
            if isinstance(address, str):  # Local UNIX socket.
                return
            if not isinstance(address, tuple) or not address:
                return
            host, port = address[:2]
        if host in {None, "localhost", b"localhost"}:
            return
        try:
            address = ipaddress.ip_address(host.decode() if isinstance(host, bytes) else str(host))
            if address.is_loopback or (getattr(address, "ipv4_mapped", None) and address.ipv4_mapped.is_loopback):
                return
        except ValueError:
            pass
        network_attempts.append({"test": active["test"], "event": event,
                                 "host": str(host)[:256], "port": port})
        raise OSError("Unmocked external network is forbidden in unit acceptance: " + str(host))

    class ObservedResult(unittest.TextTestResult):
        def startTest(self, test):
            active["test"] = str(test)
            super().startTest(test)

    sys.addaudithook(network_guard)
    try:
        with (output / "unittest.log").open("w") as stream:
            with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                suite = unittest.defaultTestLoader.discover(str(root), pattern=args.pattern)
                result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=ObservedResult).run(suite)
    finally:
        active["enabled"] = False
    after = source_manifest(root)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    summary = {
        "schema": "agent-capability-acceptance/1", "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "python": platform.python_version(), "executable": sys.executable,
        "stage": str(root), "RADAR_DATA": str(data), "RADAR_PLAN": str(plan),
        "planning_snapshot": {p.name: digest_file(p) for p in sorted(plan.glob("*.json"))},
        "network_policy": "loopback_only; external DNS/connect attempts make acceptance fail",
        "network_attempts": network_attempts,
        "head_at_start": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "test_pattern": args.pattern, "tests": result.testsRun,
        "failures": len(result.failures), "errors": len(result.errors),
        "skipped": [{"test": str(test), "reason": reason} for test, reason in result.skipped],
        "expected_failures": len(result.expectedFailures),
        "unexpected_successes": len(result.unexpectedSuccesses),
        "successful": result.wasSuccessful() and not changed and not network_attempts,
        "source_changed_during_run": changed,
        "source_manifest": before,
        "log_sha256": digest_file(output / "unittest.log"),
        "failure_details": [{"test": str(t), "traceback": tb}
                            for t, tb in result.failures + result.errors],
        "limitations": [
            "Unit and controlled integration acceptance, not independent LLM scientific validation.",
            "Skipped, blocked and unavailable cases are not counted as successful experiments."
        ],
    }
    (output / "results.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items()
                      if k not in {"source_manifest", "failure_details"}}, ensure_ascii=False))
    return 0 if summary["successful"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
