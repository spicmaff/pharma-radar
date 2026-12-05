"""Measure local inference per question without storing prompts or model transcripts."""
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path
import fcntl
from functools import wraps
import json
import os
import re
import subprocess
import time

_active = ContextVar("ask_runtime", default=None)


def record(state):
    return {"schema": 1, "orchestration": "python", "external_ai": False,
            "model": {"label": "Qwen3-4B", "backend": "node-llama-cpp",
                      "state": state, "calls": []}}


def tracked(worker):
    @wraps(worker)
    def run(question, *args, **kwargs):
        trace = question["runtime"] = record("not_used")
        token = _active.set(trace)
        try:
            return worker(question, *args, **kwargs)
        finally:
            _active.reset(token)
    return run


def public(question):
    trace = question.get("runtime")
    if not isinstance(trace, dict):
        return record("unknown_legacy")
    model = trace["model"]
    if question.get("state") in {"start", "search", "analysis"} and not model["calls"]:
        return {**trace, "model": {**model, "state": "pending"}}
    return trace


@contextmanager
def _model_lease():
    import store,research_jobs
    path=Path(os.environ.get('RADAR_MODEL_LOCK',str(store.DATA/'local-model.lock')))
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a') as handle:
        until=time.monotonic()+15
        while True:
            research_jobs.checkpoint()
            try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>until:raise TimeoutError('Local model busy')
                time.sleep(.1)
        try:yield
        finally:fcntl.flock(handle,fcntl.LOCK_UN)

def _failed_usage(stdout, event):
    """Retain only bounded meter fields, never a partial answer or stderr."""
    if isinstance(stdout, bytes):
        stdout = stdout[:262144].decode("utf-8", errors="replace")
    if not isinstance(stdout, str):
        return
    for line in stdout[:262144].splitlines():
        if not line.startswith("RADAR_USAGE:"):
            continue
        try:
            counts = json.loads(line.removeprefix("RADAR_USAGE:"))
        except (ValueError, TypeError):
            continue
        if not isinstance(counts, dict):
            continue
        loaded = counts.get("loaded_model")
        if isinstance(loaded, str) and loaded.strip():
            event["loaded_model"] = loaded.strip()[:120]
        for key in ("input_tokens", "output_tokens"):
            if type(counts.get(key)) is int and counts[key] >= 0:
                event[key] = counts[key]


def infer(system, prompt, tokens, *, stage, directory, script, lock):
    start = time.monotonic()
    event = {"stage": stage, "status": "unavailable"}
    try:
        if not (directory / "model.gguf").is_file() or not (directory / "node_modules/node-llama-cpp/dist/index.js").is_file():
            return ""
        event["status"] = "failed"
        with lock, _model_lease():
            result = subprocess.run(
                ["/usr/bin/node", str(script)], cwd=directory,
                input=json.dumps({"system": system, "prompt": prompt, "tokens": tokens}, ensure_ascii=False),
                env={k: v for k, v in os.environ.items() if k in ("PATH","HOME","LANG","LD_LIBRARY_PATH","CUDA_VISIBLE_DEVICES")},
                text=True, capture_output=True, timeout=90, check=True)
        reply = ""
        for line in result.stdout.splitlines():
            if line.startswith("RADAR_USAGE:"):
                counts = json.loads(line.removeprefix("RADAR_USAGE:"))
                loaded = counts.get("loaded_model")
                if isinstance(loaded, str) and loaded.strip():
                    event["loaded_model"] = loaded.strip()[:120]
                for key in ("input_tokens", "output_tokens"):
                    if type(counts.get(key)) is int and counts[key] >= 0:
                        event[key] = counts[key]
            if line.startswith("RADAR:"):
                response = json.loads(line.removeprefix("RADAR:"))
                if isinstance(response, str):
                    reply = re.sub(r"<think>.*?</think>", "", response, flags=re.S).strip()[:3500]
        if reply:
            event["status"] = "used"
        return reply
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        _failed_usage(getattr(exc, "stdout", None), event)
        event["reason"] = type(exc).__name__
        return ""
    finally:
        trace = _active.get()
        if trace is not None:
            event["elapsed_ms"] = round((time.monotonic() - start) * 1000)
            model = trace["model"]
            model["calls"].append(event)
            if event.get("loaded_model"):
                model["loaded_model"] = event["loaded_model"]
            states = {attempt["status"] for attempt in model["calls"]}
            model["state"] = next(s for s in ("used", "failed", "unavailable") if s in states)
