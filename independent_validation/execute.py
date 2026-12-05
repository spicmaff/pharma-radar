"""Auditable POSIX launcher for an explicitly trusted external adapter.

Each subprocess receives one ``core.participant_task_pack`` JSON on stdin and
must emit exactly one JSON answer on stdout; diagnostics belong on stderr.
Only bounded output is retained, and failures/timeouts remain in the run log.

Separate processes, directories and a credential-free environment are NOT an
OS security boundary. A command running as the same Unix user can still read
other files, credentials on disk, or use the network. The caller must trust the
command; an independent owner must provide real holdout access separation.
This module implements no model API and makes no network requests itself.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from .core import (SCHEMA, ContractError, canonical, digest, finite, load_json,
                   participant_task_pack, validate_submission, verify_pack,
                   write_json)

try:
    import resource
except ImportError:  # CPU accounting is explicitly unavailable off Unix.
    resource = None


DEFAULT_MAX_OUTPUT_BYTES = 5 * 1024 * 1024
_READ_CHUNK = 64 * 1024
_DRAIN_GRACE_SECONDS = 0.5


def _utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _file_sha256(path: str | Path) -> str | None:
    try:
        candidate = Path(path)
        if not candidate.is_file():
            return None
        result = hashlib.sha256()
        with candidate.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                result.update(block)
        return result.hexdigest()
    except OSError:
        return None


def _validate_command(command: list[str]) -> None:
    if not isinstance(command, list) or not command:
        raise ContractError("command must be a non-empty argv list; shell strings are forbidden")
    if any(not isinstance(arg, str) or not arg or "\x00" in arg for arg in command):
        raise ContractError("every argv item must be a non-empty string without NUL")
    if not command[0].strip():
        raise ContractError("empty executable")


def _clean_environment(task_dir: Path) -> dict[str, str]:
    # Do not inherit HOME, PYTHONPATH, proxies, agent sockets, or API credentials.
    # Python executable/absolute script paths should be supplied explicitly.
    env = {"PATH": os.environ.get("PATH", os.defpath),
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
           "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1",
           "PYTHONSAFEPATH": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "RADAR_AUTO_RUN": "0"}
    for folder, variable in (("data", "RADAR_DATA"), ("tmp", "TMPDIR"),
                             ("cache", "XDG_CACHE_HOME"), ("config", "XDG_CONFIG_HOME")):
        path = task_dir / folder
        path.mkdir()
        env[variable] = str(path)
    return env


def _command_proof(command: list[str], env: dict[str, str]) -> tuple[list[str], dict]:
    executable = shutil.which(command[0], path=env["PATH"])
    # Preserve a virtualenv executable's symlink path: resolving it can change
    # Python's selected environment. File hashing still reads the actual bytes.
    actual = [os.path.abspath(executable), *command[1:]] if executable else list(command)
    scripts = []
    for arg in command[1:]:
        if arg.endswith((".py", ".sh", ".pl", ".js")) and "\n" not in arg:
            path = Path(arg)
            if path.is_absolute():
                sha = _file_sha256(path)
                if sha:
                    scripts.append({"path": str(path), "sha256": sha})
    inline_hash = None
    if "-c" in command:
        index = command.index("-c")
        if index + 1 < len(command):
            inline_hash = hashlib.sha256(command[index + 1].encode("utf-8")).hexdigest()
    return actual, {
        "argv": list(command), "command_sha256": digest(command),
        "executed_argv": actual, "executed_command_sha256": digest(actual),
        "executable_path": actual[0] if executable else None,
        "executable_sha256": _file_sha256(actual[0]) if executable else None,
        "script_files": scripts, "inline_code_sha256": inline_hash,
        "code_hash_scope": "executable and identifiable absolute scripts/inline code; imported dependencies are not fully captured",
    }


def _usage() -> dict | None:
    if resource is None:
        return None
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {"user_seconds": usage.ru_utime, "system_seconds": usage.ru_stime,
            "max_rss_native": usage.ru_maxrss}


def _resource_report(before: dict | None, after: dict | None,
                     wall_seconds: float, *, reaped: bool) -> dict:
    cpu = None
    if before is not None and after is not None and reaped:
        cpu = max(0.0, after["user_seconds"] + after["system_seconds"]
                  - before["user_seconds"] - before["system_seconds"])
    return {
        "wall_seconds": wall_seconds, "cpu_seconds": cpu, "max_rss_kib": None,
        "wall_scope": "subprocess launch through output capture and cleanup; excludes task-file preparation",
        "cpu_scope": "RUSAGE_CHILDREN delta in launcher process; may include other children reaped concurrently by this caller",
        "max_rss_scope": "per-task peak not measured; never subtract cumulative child high-water values",
        "children_usage_before": before, "children_usage_after": after,
        "children_max_rss_native_unit": "bytes" if sys.platform == "darwin" else "KiB" if sys.platform.startswith("linux") else "platform_native",
        "children_max_rss_scope": "launcher-process cumulative maximum across reaped children, not this task's peak",
        "tokens_input": None, "tokens_output": None, "tool_calls": None,
        "cost": None, "gpu_seconds": None,
        "reported_usage_provenance": "unavailable; no validated adapter usage has been supplied",
    }


def _terminate_group(process: subprocess.Popen) -> str:
    try:
        os.killpg(process.pid, signal.SIGKILL)
        return "SIGKILL sent to the subprocess's new process group"
    except ProcessLookupError:
        return "process group already exited"
    except OSError as exc:
        if process.poll() is None:
            process.kill()
        return f"process-group termination unavailable ({type(exc).__name__}); direct child kill attempted"


def _capture(process: subprocess.Popen, stdout_file, stderr_file,
             deadline: float, max_output_bytes: int) -> dict:
    """Drain nonblocking POSIX pipes in bounded chunks; never buffer a flood."""
    captures = {
        name: {"bytes_observed": 0, "bytes_retained": 0,
               "limit_bytes": max_output_bytes, "truncated": False, "eof": False}
        for name in ("stdout", "stderr")
    }
    handles = {"stdout": stdout_file, "stderr": stderr_file}
    stop_reason, stopped_at, termination = None, None, None
    with selectors.DefaultSelector() as selector:
        for name, pipe in (("stdout", process.stdout), ("stderr", process.stderr)):
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe, selectors.EVENT_READ, name)
        try:
            while selector.get_map() or process.poll() is None:
                now = time.monotonic()
                if stop_reason is None and now >= deadline:
                    stop_reason, stopped_at = "timeout", now
                    termination = _terminate_group(process)
                if stopped_at is not None and now - stopped_at >= _DRAIN_GRACE_SECONDS:
                    break
                wait = 0.02 if stop_reason else min(0.02, max(0.0, deadline - now))
                for key, _ in selector.select(wait):
                    name = key.data
                    try:
                        block = os.read(key.fileobj.fileno(), _READ_CHUNK)
                    except BlockingIOError:
                        continue
                    if not block:
                        captures[name]["eof"] = True
                        selector.unregister(key.fileobj)
                        key.fileobj.close()
                        continue
                    entry = captures[name]
                    entry["bytes_observed"] += len(block)
                    remaining = max_output_bytes - entry["bytes_retained"]
                    if remaining > 0:
                        kept = block[:remaining]
                        handles[name].write(kept)
                        entry["bytes_retained"] += len(kept)
                    if entry["bytes_observed"] > max_output_bytes:
                        entry["truncated"] = True
                        if stop_reason is None:
                            stop_reason, stopped_at = "output_limit_exceeded", time.monotonic()
                            termination = _terminate_group(process)
        finally:
            for key in list(selector.get_map().values()):
                selector.unregister(key.fileobj)
                key.fileobj.close()
    if process.poll() is None:
        termination = _terminate_group(process)
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        stop_reason = stop_reason or "cleanup_incomplete"
    for handle in handles.values():
        handle.flush()
    return {"stop_reason": stop_reason, "termination": termination,
            "stdout": captures["stdout"], "stderr": captures["stderr"]}


def _candidate_submission(pack: dict, system: dict, answers: list[dict], status="partial") -> dict:
    return {"schema": SCHEMA, "pack_sha256": pack["pack_sha256"],
            "strict_snapshot": pack["strict_snapshot"], "status": status,
            "system": system, "answers": answers}


def _execute_task(pack: dict, task: dict, command: list[str], task_dir: Path,
                  timeout: float | None, max_output_bytes: int, system: dict) -> tuple[dict | None, dict]:
    task_dir.mkdir()
    single = participant_task_pack(pack, task["task_id"])
    raw_input = canonical(single) + b"\n"
    input_path = task_dir / "input.json"
    with input_path.open("xb") as handle:
        handle.write(raw_input)
    env = _clean_environment(task_dir)
    actual_command, proof = _command_proof(command, env)
    budget = finite(task.get("budget", {}).get("wall_seconds"), "task wall budget", minimum=0)
    if budget <= 0:
        raise ContractError("task wall budget must be positive")
    effective_timeout = min(budget, timeout) if timeout is not None else budget
    stdout_path, stderr_path = task_dir / "raw_stdout.txt", task_dir / "stderr.txt"
    execution = {
        "task_id": task["task_id"], "as_of": task["as_of"],
        "parent_pack_sha256": pack["pack_sha256"], "input_sha256": hashlib.sha256(raw_input).hexdigest(),
        "single_task_pack_sha256": digest(single), "task_directory": str(task_dir),
        "started_at": _utc(), "finished_at": None, "status": "starting",
        "effective_timeout_seconds": effective_timeout,
        "declared_tool_call_budget": task.get("budget", {}).get("max_tool_calls"),
        "tool_call_budget_enforced": False, "command": proof,
        "environment_keys": sorted(env), "radar_data": env["RADAR_DATA"],
        "pid": None, "session_id_observed": None, "process_group_id_observed": None,
        "new_session_requested": True, "returncode": None,
        "output_limit_scope": "independent retained-byte limit for each of stdout and stderr",
        "security_scope": {"per_task_subprocess": True, "per_task_cwd_and_RADAR_DATA": True,
                           "inherited_API_credentials": False, "os_sandbox": False,
                           "filesystem_read_restrictions": False, "network_denial": False},
    }
    before = _usage()
    start = time.monotonic()
    process, capture, error = None, None, None
    with input_path.open("rb") as stdin_file, stdout_path.open("xb") as stdout_file, stderr_path.open("xb") as stderr_file:
        try:
            process = subprocess.Popen(actual_command, stdin=stdin_file, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, cwd=str(task_dir), env=env,
                                       shell=False, close_fds=True, start_new_session=True,
                                       bufsize=0)
            execution["pid"] = process.pid
            try:
                execution["session_id_observed"] = os.getsid(process.pid)
                execution["process_group_id_observed"] = os.getpgid(process.pid)
            except ProcessLookupError:
                pass
            capture = _capture(process, stdout_file, stderr_file,
                               start + effective_timeout, max_output_bytes)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            if process is not None:
                execution["termination"] = _terminate_group(process)
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
    execution["finished_at"] = _utc()
    execution["returncode"] = process.returncode if process is not None else None
    execution["resources"] = _resource_report(before, _usage(), time.monotonic() - start,
                                                reaped=process is not None and process.returncode is not None)
    if capture:
        execution.update(capture)
    for name, path in (("stdout", stdout_path), ("stderr", stderr_path)):
        entry = execution.setdefault(name, {"bytes_retained": path.stat().st_size,
                                            "bytes_observed": None, "truncated": None, "eof": False})
        entry.update({"path": str(path), "retained_sha256": _file_sha256(path)})
    answer = None
    if error:
        execution["status"] = "launch_error" if process is None else "capture_error"
        execution["error"] = error
    elif capture["stop_reason"]:
        execution["status"] = capture["stop_reason"]
    elif process.returncode != 0:
        execution["status"] = "nonzero_exit"
    elif not stdout_path.stat().st_size:
        execution["status"] = "missing_output"
    else:
        try:
            parsed = load_json(stdout_path)
            if not isinstance(parsed, dict) or parsed.get("task_id") != task["task_id"]:
                raise ContractError("adapter must emit exactly one JSON answer for the requested task_id")
            validate_submission(_candidate_submission(pack, system, [parsed]), pack)
            execution["raw_answer_sha256"] = digest(parsed)
            reported = parsed.get("resources", {})
            execution["adapter_reported_resources"] = reported
            measured = execution["resources"]
            answer = dict(parsed)
            answer["resources"] = {key: measured[key] for key in ("wall_seconds", "cpu_seconds", "max_rss_kib")}
            for key in ("tokens_input", "tokens_output", "tool_calls", "cost"):
                # The evaluator aggregates execution records so failed attempts
                # stay in the denominator. Preserve the adapter's separately
                # validated usage here as well; never replace measured times.
                measured[key] = answer["resources"][key] = reported.get(key)
            measured["reported_usage_provenance"] = (
                "adapter_reported_unverified; tokens_input, tokens_output, tool_calls and cost only; "
                "missing values remain null; measured wall/cpu and unknown peak RSS are not overridden"
            )
            answer["resource_provenance"] = {
                "wall_seconds": measured["wall_scope"], "cpu_seconds": measured["cpu_scope"],
                "max_rss_kib": measured["max_rss_scope"],
                "tokens_tools_cost": "adapter-reported values, if any, are unverified; missing values remain null",
            }
            answer["execution"] = {"execution_json": str(task_dir / "execution.json"),
                                   "input_sha256": execution["input_sha256"],
                                   "raw_answer_sha256": execution["raw_answer_sha256"],
                                   "command_sha256": proof["command_sha256"],
                                   "pid": process.pid, "returncode": process.returncode}
            validate_submission(_candidate_submission(pack, system, [answer]), pack)
            write_json(task_dir / "answer.json", answer, exclusive=True)
            execution["status"] = "completed"
        except (ContractError, ValueError, TypeError, AttributeError, RecursionError, UnicodeError) as exc:
            answer = None
            execution["status"] = "invalid_output"
            execution["error"] = {"type": type(exc).__name__, "message": str(exc)}
    write_json(task_dir / "execution.json", execution, exclusive=True)
    return answer, execution


def run_adapter(pack: dict, command: list[str], output_dir: str | Path, *,
                timeout: float | None = None,
                max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
                system: dict | None = None) -> dict:
    """Execute a trusted argv once per task, retaining all attempt artifacts.

    ``output_dir`` is a parent directory: a fresh ``adapter-run-*`` is always
    created inside it. ``timeout`` is an optional additional per-task ceiling,
    never an override that expands a task's own wall budget. Return the complete
    submission (also saved as ``submission.json``). Failed tasks have no invented
    answer; their measured execution record stays in ``execution.records``.
    Use absolute script paths because child cwd is an empty per-task directory.
    """
    if os.name != "posix":
        raise ContractError("this bounded-pipe launcher currently supports POSIX hosts only")
    verify_pack(pack)
    _validate_command(command)
    if timeout is not None:
        timeout = finite(timeout, "timeout", minimum=0)
        if timeout <= 0:
            raise ContractError("timeout must be positive")
    if type(max_output_bytes) is not int or max_output_bytes < 1:
        raise ContractError("max_output_bytes must be a positive integer")
    identity = dict(system or {"name": "external-adapter", "version": "unknown", "kind": "external_adapter"})
    validate_submission(_candidate_submission(pack, identity, [], "not_run"), pack)
    for task in pack["tasks"]:
        if finite(task.get("budget", {}).get("wall_seconds"), "task wall budget", minimum=0) <= 0:
            raise ContractError("task wall budget must be positive")
    parent = Path(output_dir).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="adapter-run-", dir=parent))
    started_at = _utc()
    records, answers = [], []
    for task in pack["tasks"]:
        answer, record = _execute_task(pack, task, command, directory / task["task_id"],
                                       timeout, max_output_bytes, identity)
        records.append(record)
        if answer is not None:
            answers.append(answer)
    status = ("not_run" if not records else "completed" if len(answers) == len(records)
              else "partial" if answers else "failed")
    submission = _candidate_submission(pack, identity, answers, status)
    submission["execution"] = {
        "kind": "actual_trusted_subprocess_execution", "output_directory": str(directory),
        "started_at": started_at, "finished_at": _utc(), "records": records,
        "tasks_attempted": len(records), "tasks_completed": len(answers),
        "command_sha256": digest(command),
        "resource_accounting": "per-task execution records include failed and timed-out attempts; answer-only resource aggregates omit those attempts",
    }
    submission["limitations"] = [
        "This is process and data-directory separation, not an OS sandbox or a blind holdout boundary.",
        "The trusted command may access same-user files or network; the launcher neither calls nor blocks external APIs.",
        "Tool-call budgets are declared but cannot be enforced inside an arbitrary external adapter.",
        "CPU is a launcher-process RUSAGE_CHILDREN delta; concurrent unrelated child reaping can contribute.",
        "Per-task peak RSS, internal model compute and unreported tokens/cost remain unknown.",
        "These execution artifacts prove a subprocess attempt, not a particular external model identity or clinical validity.",
    ]
    validate_submission(submission, pack)
    write_json(directory / "submission.json", submission, exclusive=True)
    return submission
