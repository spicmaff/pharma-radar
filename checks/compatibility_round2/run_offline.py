"""Bounded offline compatibility tests in an isolated worktree.

Every invocation needs a fresh result directory inside this cycle. Actual
process execution, network access and filesystem writes outside this cycle
are rejected. Mocks are contract evidence, not scientific model validation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

STAGE = Path(__file__).resolve().parents[2]
CYCLE = STAGE.parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--modules", nargs="+", required=True)
args = parser.parse_args()
out = args.out.resolve()
if not out.is_relative_to(CYCLE.resolve()) or out == CYCLE.resolve():
    raise SystemExit("Results must be a new directory inside this cycle")
out.mkdir(parents=True, exist_ok=False)
for name in ("tmp", "data"):
    (out / name).mkdir()
# Do not discover or hash configured live model weights through inherited settings.
for name in ("RADAR_LOCAL_DIR", "RADAR_LOCAL_RUNTIME", "RADAR_E5_MODEL", "RADAR_E5_PYTHON"):
    os.environ.pop(name, None)
os.environ.update(
    RADAR_DATA=str(out / "data"), RADAR_FACTORY=str(out / "data/factory"),
    RADAR_PLAN=str(CYCLE / "runtime/planning"), RADAR_AUTO_RUN="0",
    RADAR_MODEL_LOCK=str(out / "data/local-model.lock"),
    HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
    PYTHONDONTWRITEBYTECODE="1", GIT_OPTIONAL_LOCKS="0",
    TMPDIR=str(out / "tmp"), PYTHONNOUSERSITE="1",
    OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
    NUMEXPR_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
sys.dont_write_bytecode = True
sys.path.insert(0, str(STAGE))
os.chdir(STAGE)
base = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
tracked = subprocess.check_output(["git", "ls-files"], text=True).splitlines()
sources = {p for p in tracked if p.endswith((".py", ".mjs", ".js", ".json"))
           and not p.startswith(("docs/", "fixtures/", "validation/"))}
sources.add(str(Path(__file__).resolve().relative_to(STAGE)))
for name in args.modules:
    candidate = name.split(".")[0] + ".py"
    if (STAGE / candidate).is_file():
        sources.add(candidate)

def hashes():
    return {p: hashlib.sha256((STAGE / p).read_bytes()).hexdigest()
            for p in sorted(sources)}

before = hashes()
counts = Counter()
blocked = []

def deny(event, reason):
    counts["blocked_" + reason] += 1
    blocked.append({"event": event, "reason": reason})
    raise AssertionError("Offline compatibility gate rejected " + reason)

def own_path(path):
    if isinstance(path, int):
        return True
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    try:
        return Path(path).resolve().is_relative_to(CYCLE.resolve())
    except (TypeError, ValueError):
        return False

def audit(event, event_args):
    if event == "subprocess.Popen" or event in ("os.system", "os.posix_spawn", "os.exec"):
        deny(event, "process_execution")
    if event in ("socket.connect", "socket.bind", "socket.getaddrinfo",
                 "socket.gethostbyname", "socket.gethostbyaddr", "socket.sendto"):
        deny(event, "network_operation")
    if event == "open":
        path, mode, flags = event_args
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+"))
        writing = writing or bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT |
                                          os.O_TRUNC | os.O_APPEND))
        if writing and not own_path(path):
            deny(event, "outside_cycle_write")
    if event in ("os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate"):
        if event_args and not own_path(event_args[0]):
            deny(event, "outside_cycle_mutation")
    if event in ("os.rename", "os.link", "os.symlink"):
        if not all(own_path(p) for p in event_args[:2]):
            deny(event, "outside_cycle_mutation")

sys.addaudithook(audit)

class LiveStream:
    def __init__(self, file):
        self.file = file
    def write(self, text):
        self.file.write(text)
        self.file.flush()
        sys.stdout.write(text)
        sys.stdout.flush()
    def flush(self):
        self.file.flush()
        sys.stdout.flush()

start = time.monotonic()
with (out / "tests.log").open("w") as log:
    suite = unittest.defaultTestLoader.loadTestsFromNames(args.modules)
    result = unittest.TextTestRunner(stream=LiveStream(log), verbosity=2).run(suite)
after = hashes()
log_bytes = (out / "tests.log").read_bytes()
record = {
    "schema": "compatibility-round2-offline/1", "base": base,
    "modules": args.modules, "tests_run": result.testsRun,
    "failures": [str(t) for t, _ in result.failures],
    "errors": [str(t) for t, _ in result.errors],
    "skipped": [(str(t), why) for t, why in result.skipped],
    "expected_failures": [str(t) for t, _ in result.expectedFailures],
    "unexpected_successes": [str(t) for t in result.unexpectedSuccesses],
    "test_success": result.wasSuccessful(),
    "seconds": round(time.monotonic() - start, 3),
    "source_unchanged": before == after,
    "changed_sources": [p for p in before if before[p] != after[p]],
    "source_sha256": before, "boundary_counts": dict(counts),
    "blocked_attempts": blocked,
    "actual_external_network_calls": 0, "actual_model_inference_calls": 0,
    "actual_child_processes_after_guard": 0,
    "log_sha256": hashlib.sha256(log_bytes).hexdigest(),
    "limits": [
        "Scripted contract tests do not establish model accuracy or clinical validity.",
        "No live service, database, external API or inference runtime is qualified.",
        "Git metadata was read before installing the no-process guard."
    ]
}
(out / "receipt.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({k: v for k, v in record.items() if k != "source_sha256"},
                 ensure_ascii=False, indent=2))
raise SystemExit(0 if result.wasSuccessful() and before == after and not blocked else 1)
