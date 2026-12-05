#!/usr/bin/env python3
"""Reproducible stdlib regression runner for this isolated worktree.

No live services are started. Python audit hooks block all network connections,
non-Python subprocesses and file/database writes outside this run's directories.
Python children inherit the guard via an isolated sitecustomize module. These
are application-level test guards, not a general OS sandbox for hostile code.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import unittest
from urllib.parse import unquote, urlparse
import uuid


_INSTALLED = False
_EVENTS = []
_REFERENCE_BOOTSTRAP = (
    "import os,runpy,sys\n"
    "_target=sys.argv[1]\n"
    "_guard=runpy.run_path(os.environ['BIOMEDICAL_SUITE_RUNNER'],run_name='_regression_guard')\n"
    "_guard['install_guards']()\n"
    "sys.argv=[_target]\n"
    "runpy.run_path(_target,run_name='__main__')\n"
)


class IsolationViolation(PermissionError):
    pass


def _is_below(path, roots, dir_fd=None):
    if isinstance(path, int):
        return True
    try:
        candidate = Path(os.fsdecode(path))
        if not candidate.is_absolute():
            base = Path(os.readlink(f"/proc/self/fd/{dir_fd}")) if isinstance(dir_fd, int) and dir_fd >= 0 else Path.cwd()
            candidate = base / candidate
        candidate = candidate.resolve()
        return any(candidate == root or root in candidate.parents for root in roots)
    except (OSError, ValueError, TypeError):
        return False


def _record_event(kind, detail):
    event = dict(kind=kind, detail=str(detail)[:160], pid=os.getpid())
    _EVENTS.append(event)
    target = os.environ.get("BIOMEDICAL_SUITE_GUARD_EVENTS")
    if target:
        with open(target, "a", encoding="utf-8") as output:
            output.write(json.dumps(event, sort_keys=True) + "\n")


def _record_block(kind, detail):
    _record_event(kind, detail)
    raise IsolationViolation("Regression isolation blocked " + kind + ": " + str(detail)[:160])


def _reference_target():
    return Path(os.environ["BIOMEDICAL_SUITE_RUNNER"]).resolve().parents[2] / "module_review.py"


def _guarded_reference(args):
    return (len(args) == 6 and list(args[1:4]) == ["-I", "-S", "-c"]
            and args[4] == _REFERENCE_BOOTSTRAP and Path(args[5]).resolve() == _reference_target())


def _validate_command(args, executable=None, env=None):
    if not isinstance(args, (list, tuple)) or not args:
        _record_block("subprocess", "shell/string command")
    command = Path(os.fsdecode(executable or args[0]))
    if not command.is_absolute() or command.resolve() != Path(sys.executable).resolve():
        _record_block("subprocess", command.name)
    if any(arg in ("-S", "-I", "-E") for arg in args[1:]) and not _guarded_reference(args):
        _record_block("subprocess", "Python flag bypassing sitecustomize")
    effective = os.environ if env is None else env
    if effective.get("BIOMEDICAL_SUITE_RUNNER") != os.environ.get("BIOMEDICAL_SUITE_RUNNER"):
        _record_block("subprocess", "missing child isolation configuration")
    expected_prefix = os.environ.get("BIOMEDICAL_SUITE_BOOTSTRAP", "")
    if not expected_prefix or not effective.get("PYTHONPATH", "").split(os.pathsep)[0] == expected_prefix:
        _record_block("subprocess", "missing child sitecustomize path")


def install_guards():
    """Install before importing application/tests; also invoked in Python children."""
    global _INSTALLED
    if _INSTALLED:
        return
    roots = tuple(Path(p).resolve() for p in json.loads(os.environ["BIOMEDICAL_SUITE_WRITE_ROOTS"]))
    runtime_root = Path(os.environ["BIOMEDICAL_SUITE_RUN_ROOT"]).resolve()

    def require_write(path, dir_fd=None):
        if not _is_below(path, roots, dir_fd):
            _record_block("filesystem_write", Path(os.fsdecode(path)).name if not isinstance(path, int) else "fd")

    def audit(event, args):
        if event == "open":
            path, mode, flags = args
            writing = bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            if writing or isinstance(mode, str) and any(c in mode for c in "wax+"):
                require_write(path)
        elif event in ("os.remove", "os.rmdir"):
            require_write(args[0], args[1] if len(args) > 1 else None)
        elif event in ("os.mkdir", "os.chmod"):
            require_write(args[0], args[2] if len(args) > 2 else None)
        elif event == "os.rename":
            require_write(args[0], args[2] if len(args) > 2 else None)
            require_write(args[1], args[3] if len(args) > 3 else None)
        elif event == "os.symlink":
            require_write(args[1], args[2] if len(args) > 2 else None)
        elif event == "os.truncate":
            require_write(args[0])
        elif event == "sqlite3.connect":
            database = os.fsdecode(args[0])
            if database in ("", ":memory:") or database.startswith("file::memory:"):
                return
            path = unquote(urlparse(database).path) if database.startswith("file:") else database
            if not _is_below(path, (runtime_root,)):
                _record_block("database", Path(path).name)
        elif event in ("socket.connect", "socket.bind", "socket.sendto"):
            sock = args[0]
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                _record_block("network", event)
            if event == "socket.connect" and sock.family == socket.AF_UNIX:
                if not _is_below(args[1], (runtime_root,)):
                    _record_block("local_service", "Unix socket outside run")
        elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"):
            _record_block("network", event)
        elif event == "subprocess.Popen":
            executable, argv, _, env = args
            _validate_command(argv, executable, env)

    original = subprocess.Popen

    class GuardedPopen(original):
        def __init__(self, args, *pos, **kwargs):
            if kwargs.get("shell"):
                _record_block("subprocess", "shell execution")
            if kwargs.get("env") is not None:
                env = dict(kwargs["env"])
                for key in os.environ:
                    if key.startswith("BIOMEDICAL_SUITE_") or key in ("PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "TMPDIR"):
                        env[key] = os.environ[key]
                kwargs["env"] = env
            if (isinstance(args, (list, tuple)) and len(args) == 4 and list(args[1:3]) == ["-I", "-S"]
                    and Path(args[3]).resolve() == _reference_target()):
                # Preserve the evaluator's isolated interpreter flags and original
                # code; install the same guard explicitly before running its body.
                args = [args[0], "-I", "-S", "-c", _REFERENCE_BOOTSTRAP, str(_reference_target())]
                _record_event("guarded_reference_evaluator", hashlib.sha256(_reference_target().read_bytes()).hexdigest())
            _validate_command(args, kwargs.get("executable"), kwargs.get("env"))
            super().__init__(args, *pos, **kwargs)

    subprocess.Popen = GuardedPopen
    sys.addaudithook(audit)
    _INSTALLED = True


def _hash_files(stage):
    paths = sorted(p for p in stage.rglob("*.py") if not any(part.startswith(".") for part in p.relative_to(stage).parts))
    values = {str(p.relative_to(stage)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    aggregate = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    return values, aggregate


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def flatten(suite):
    for row in suite:
        if isinstance(row, unittest.TestSuite):
            yield from flatten(row)
        else:
            yield row


def relocate_readonly_fixtures(stage, run_root):
    """Keep a legacy test's temporary mutations away from its source checkout."""
    module = sys.modules.get("historical_screen")
    if module is None:
        return []
    original = Path(module.ROOT).resolve()
    if original != stage:
        raise RuntimeError("Unexpected historical_screen fixture root")
    destination = run_root / "fixtures" / "historical_screen"
    destination.mkdir(parents=True)
    copied = []
    for name in ("historical_inputs.json", "historical_labels.json"):
        data = (original / name).read_bytes()
        target = destination / name
        target.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Fixture copy hash mismatch")
        copied.append(dict(filename=name, sha256=digest, bytes=len(data)))
    module.ROOT = destination
    return [dict(module="historical_screen", attribute="ROOT", original=str(original), isolated=str(destination),
                 reason="Legacy test TemporaryDirectory(dir=h.ROOT); unchanged fixture bytes and assertions", files=copied)]


def preflight(stage, run_root):
    checks = {}
    for label, fn in (
        ("network_denied", lambda: socket.getaddrinfo("example.invalid", 443)),
        ("non_python_subprocess_denied", lambda: subprocess.run(["tailscale", "status"], capture_output=True)),
        ("worktree_write_denied", lambda: (stage / ("guard-canary-" + uuid.uuid4().hex)).write_text("must not be created")),
    ):
        try:
            fn()
        except IsolationViolation:
            checks[label] = True
        else:
            raise RuntimeError("Isolation preflight failed: " + label)
    script = "import socket\ntry: socket.getaddrinfo('example.invalid',443)\nexcept PermissionError: print('child_guard_ok')\nelse: raise SystemExit(7)"
    child = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=15)
    if child.returncode != 0 or child.stdout.strip() != "child_guard_ok":
        raise RuntimeError("Child network guard preflight failed")
    checks["python_child_guard"] = True
    probe = run_root / "selfcheck.json"
    probe.write_text('{"isolated_write":true}', encoding="utf-8")
    checks["isolated_write_allowed"] = json.loads(probe.read_text())["isolated_write"]
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--legacy-only", action="store_true", help="Exclude test_biomedical_*.py before import")
    modes.add_argument("--new-only", action="store_true", help="Only test_biomedical_*.py")
    parser.add_argument("--label", default="full-regression", help="Artifact filename prefix, letters/digits/hyphens only")
    parser.add_argument("--timeout", type=int, default=60, help="Per-test SIGALRM seconds; default 60")
    parser.add_argument("--rerun-failures", type=Path, help="Run only failed/error test IDs from an earlier summary")
    parser.add_argument("--rerun-affected-modules", action="store_true", help="With --rerun-failures, select every case in each affected module")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--keep-fixture-paths", action="store_true", help="Diagnostic: keep source fixture paths; writes remain denied")
    args = parser.parse_args(argv)
    if not args.label or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-" for c in args.label):
        parser.error("Invalid artifact label")
    if not 1 <= args.timeout <= 600:
        parser.error("timeout must be in 1..600")
    if args.rerun_affected_modules and args.rerun_failures is None:
        parser.error("--rerun-affected-modules requires --rerun-failures")
    stage = Path(__file__).resolve().parents[2]
    cycle = stage.parent
    if stage.name != "stage" or cycle.name != "pro-biomedical-normalization":
        parser.error("This runner is scoped to the pro-biomedical-normalization/stage worktree")
    started = datetime.now(timezone.utc).isoformat()
    run_root = cycle / "runtime" / "regressions" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    qa = cycle / "qa"
    published = stage / "docs" / "biomedical_normalization" / "results"
    for directory in (run_root, qa, published):
        directory.mkdir(parents=True, exist_ok=True)
    environment = {
        "RADAR_DATA": str(run_root / "data"), "RADAR_FACTORY": str(run_root / "factory"),
        "RADAR_LOCAL_DIR": str(run_root / "local"), "RADAR_PLAN": str(cycle / "runtime" / "planning"),
        "RADAR_AUTO_RUN": "0", "RADAR_PORT": "0", "PYTHONDONTWRITEBYTECODE": "1",
        "TMPDIR": str(run_root / "tmp"), "XDG_CACHE_HOME": str(run_root / "home" / "cache"),
        "XDG_CONFIG_HOME": str(run_root / "home" / "config"), "XDG_DATA_HOME": str(run_root / "home" / "data"),
        "XDG_STATE_HOME": str(run_root / "home" / "state"), "MPLCONFIGDIR": str(run_root / "home" / "matplotlib"),
        "HF_HOME": str(run_root / "home" / "huggingface"), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
    }
    for key, value in environment.items():
        if key not in ("RADAR_AUTO_RUN", "RADAR_PORT", "PYTHONDONTWRITEBYTECODE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "RADAR_PLAN"):
            Path(value).mkdir(parents=True, exist_ok=True)
    os.environ.update(environment)
    tempfile.tempdir = environment["TMPDIR"]
    bootstrap = run_root / "bootstrap"
    bootstrap.mkdir()
    bootstrap.joinpath("sitecustomize.py").write_text(
        "import os, runpy\n_guard = runpy.run_path(os.environ['BIOMEDICAL_SUITE_RUNNER'], run_name='_regression_guard')\n_guard['install_guards']()\n",
        encoding="utf-8")
    os.environ.update(BIOMEDICAL_SUITE_RUNNER=str(Path(__file__).resolve()),
                      BIOMEDICAL_SUITE_RUN_ROOT=str(run_root), BIOMEDICAL_SUITE_BOOTSTRAP=str(bootstrap),
                      BIOMEDICAL_SUITE_WRITE_ROOTS=json.dumps([str(run_root), str(qa), str(published)]),
                      BIOMEDICAL_SUITE_GUARD_EVENTS=str(run_root / "guard-events.jsonl"),
                      PYTHONPATH=os.pathsep.join((str(bootstrap), str(stage))))
    os.chdir(stage)
    sys.path.insert(0, str(stage))
    head = subprocess.run(["git", "-C", str(stage), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    branch = subprocess.run(["git", "-C", str(stage), "branch", "--show-current"], capture_output=True, text=True, check=True).stdout.strip()
    before, before_hash = _hash_files(stage)
    install_guards()
    checks = preflight(stage, run_root)
    if args.preflight_only:
        print(json.dumps(dict(preflight=checks, run_root=str(run_root), environment=environment), ensure_ascii=False))
        return 0
    prior = json.loads(args.rerun_failures.read_text()) if args.rerun_failures else None
    failed_only = {row["id"] for key in ("failures", "errors") for row in (prior or {}).get(key, [])} if prior else None
    log_path, summary_path = qa / (args.label + ".log"), qa / (args.label + ".json")
    progress_path = qa / (args.label + ".progress.json")
    console = sys.stdout
    started_clock = time.monotonic()
    selected_ids, selected_files, fixture_relocations = [], [], []
    print(f"Starting {'legacy' if args.legacy_only else 'new' if args.new_only else 'complete'} stdlib regression with network/database/write guards", flush=True)

    class Loader(unittest.TestLoader):
        def _match_path(self, path, full_path, pattern):
            new = path.startswith("test_biomedical_")
            return super()._match_path(path, full_path, pattern) and not (args.legacy_only and new) and not (args.new_only and not new)

    class Result(unittest.TextTestResult):
        def __init__(self, *values, **kwargs):
            super().__init__(*values, **kwargs)
            self.safe_failures, self.safe_errors, self.completed, self.started_tests = [], [], [], {}

        def startTest(self, test):
            super().startTest(test)
            self.started_tests[test.id()] = time.monotonic()
            signal.setitimer(signal.ITIMER_REAL, args.timeout)
            if self.testsRun == 1 or self.testsRun % 25 == 0:
                state = dict(started=self.testsRun, total=len(selected_ids), last_test=test.id(), elapsed_s=round(time.monotonic()-started_clock, 3))
                _write_json(progress_path, state)
                console.write(f"Regression {self.testsRun}/{len(selected_ids)}: {test.id()}\n")
                console.flush()

        def stopTest(self, test):
            signal.setitimer(signal.ITIMER_REAL, 0)
            self.completed.append(dict(id=test.id(), duration_s=round(time.monotonic()-self.started_tests[test.id()], 6)))
            super().stopTest(test)

        def safe_error(self, test, err):
            parent = getattr(test, "test_case", test)
            return dict(id=parent.id(), exception_type=err[0].__name__, diagnostic_sha256=hashlib.sha256(str(err[1]).encode()).hexdigest())

        def addFailure(self, test, err):
            self.safe_failures.append(self.safe_error(test, err))
            super().addFailure(test, err)

        def addError(self, test, err):
            self.safe_errors.append(self.safe_error(test, err))
            super().addError(test, err)

        def addSubTest(self, test, subtest, err):
            if err is not None:
                target = self.safe_failures if issubclass(err[0], test.failureException) else self.safe_errors
                target.append(self.safe_error(test, err))
            super().addSubTest(test, subtest, err)

    def timeout_handler(*_):
        raise TimeoutError("Regression test exceeded per-test isolated timeout")

    signal.signal(signal.SIGALRM, timeout_handler)
    with log_path.open("w", encoding="utf-8", buffering=1) as log, contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        log.write(json.dumps(dict(started_utc=started, branch=branch, head=head, mode="legacy-only" if args.legacy_only else "new-only" if args.new_only else "all",
                                  preflight=checks, environment=environment, source_sha256=before_hash), ensure_ascii=False) + "\n")
        suites = [Loader().discover(str(stage), pattern="test_*.py", top_level_dir=str(stage))]
        tests = list(flatten(suites[0]))
        collected = {Path(sys.modules[t.__class__.__module__].__file__).resolve() for t in tests if t.__class__.__module__ in sys.modules and getattr(sys.modules[t.__class__.__module__], "__file__", None)}
        directories = sorted({p.parent for p in stage.rglob("test_*.py") if not any(part.startswith(".") for part in p.relative_to(stage).parts)
                              and p.parent != stage and p.resolve() not in collected})
        for directory in directories:
            # unittest's ordinary recursion ignores directories without __init__.py.
            extra = list(flatten(Loader().discover(str(directory), pattern="test_*.py", top_level_dir=str(directory))))
            seen = {t.id() for t in tests}
            tests.extend(t for t in extra if t.id() not in seen)
        if failed_only is not None:
            if args.rerun_affected_modules:
                affected = {t.__class__.__module__ for t in tests if t.id() in failed_only}
                tests = [t for t in tests if t.__class__.__module__ in affected]
            else:
                tests = [t for t in tests if t.id() in failed_only]
        selected_ids[:] = [t.id() for t in tests]
        selected_files[:] = sorted({str(Path(sys.modules[t.__class__.__module__].__file__).resolve().relative_to(stage))
                                   for t in tests if t.__class__.__module__ in sys.modules and getattr(sys.modules[t.__class__.__module__], "__file__", None)
                                   and _is_below(sys.modules[t.__class__.__module__].__file__, (stage,))})
        if not args.keep_fixture_paths:
            fixture_relocations = relocate_readonly_fixtures(stage, run_root)
            log.write(json.dumps(dict(fixture_relocations=fixture_relocations), ensure_ascii=False) + "\n")
        result = unittest.TextTestRunner(stream=log, verbosity=2, resultclass=Result).run(unittest.TestSuite(tests))
    signal.setitimer(signal.ITIMER_REAL, 0)
    after, after_hash = _hash_files(stage)
    changed = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))
    events_file = run_root / "guard-events.jsonl"
    events = [json.loads(line) for line in events_file.read_text().splitlines()] if events_file.exists() else []
    failures_unique = {row["id"] for row in result.safe_failures + result.safe_errors}
    summary = dict(schema="pharma-radar-regression-summary/1", started_utc=started,
        completed_utc=datetime.now(timezone.utc).isoformat(), duration_s=round(time.monotonic()-started_clock, 6),
        status="passed" if result.wasSuccessful() else "failed", legacy_only=args.legacy_only, new_only=args.new_only,
        branch=branch, head=head, python=sys.version, executable=sys.executable,
        count=result.testsRun, selected_count=len(selected_ids), passed=result.testsRun-len(failures_unique)-len(result.skipped)-len(result.expectedFailures)-len(result.unexpectedSuccesses),
        failure_count=len(result.failures), error_count=len(result.errors), skipped_count=len(result.skipped),
        expected_failure_count=len(result.expectedFailures), unexpected_success_count=len(result.unexpectedSuccesses),
        failures=result.safe_failures, errors=result.safe_errors,
        skipped=[dict(id=t.id(), reason=reason) for t, reason in result.skipped],
        expected_failures=[t.id() for t, _ in result.expectedFailures], unexpected_successes=[t.id() for t in result.unexpectedSuccesses],
        environment=environment, home_policy="HOME unchanged; XDG/application/temp paths isolated; real_reviewer_drill not invoked",
        isolation=dict(network="all IP connections/DNS/listeners blocked, including localhost", subprocess="same Python with inherited sitecustomize; exact module_review.py -I -S call receives explicit guard bootstrap",
                       filesystem="writes restricted to this run, qa and result-summary directories", database="only this run or in-memory SQLite", preflight=checks),
        guard_events=events, fixture_relocations=fixture_relocations, collected_test_modules=selected_files, selected_test_ids=selected_ids,
        source_before_sha256=before_hash, source_after_sha256=after_hash, source_changed_during_run=changed,
        elapsed_by_test=result.completed, log_path=str(log_path), run_root=str(run_root),
        excludes="JavaScript/browser/manual --real-qa, runtime model evaluation and external live acceptance are separate gates",
        rerun_of=str(args.rerun_failures) if args.rerun_failures else None,
        rerun_scope="affected-modules" if args.rerun_affected_modules else "failed-cases" if args.rerun_failures else None)
    _write_json(summary_path, summary)
    _write_json(published / (args.label + ".json"), summary)
    _write_json(progress_path, dict(completed=True, status=summary["status"], count=result.testsRun, duration_s=summary["duration_s"]))
    print(json.dumps({k:summary[k] for k in ("status", "count", "passed", "failure_count", "error_count", "skipped_count", "duration_s", "source_changed_during_run")}, ensure_ascii=False), flush=True)
    print("Summary: " + str(summary_path), flush=True)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
