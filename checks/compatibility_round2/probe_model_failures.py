"""Bounded mock observations of model boundaries. Never starts a model/provider.

Exit 1 means an expected defect was observed, not a successful acceptance gate.
Exit 0 means no listed defect reproduced. Exit 2 means the probe itself failed.
Only bounded synthetic mocks are allowed. --phase keeps baseline and fixed receipts separate.
"""
from contextlib import ExitStack, nullcontext
import argparse
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

STAGE = Path(__file__).resolve().parents[2]
CYCLE = STAGE.parent
OUT = CYCLE / "results" / "models"
BASE = "b1c48f6080d4ab053ed545072b7d8e1476258b21"


def ask_probe(runtime, directory, *, failed):
    measured = {"input_tokens": 11, "output_tokens": 5, "loaded_model": "SYNTHETIC_GGUF"}
    stdout = "RADAR_USAGE:" + json.dumps(measured) + "\n"
    if failed:
        # The real JS runner writes usage before rejecting an empty answer.
        error = subprocess.CalledProcessError(
            1, ["synthetic-node"], output=stdout, stderr="RADAR_ERROR empty response")
        replacement = dict(side_effect=error)
    else:
        # A valid text envelope with no usage proves neither model identity nor tokens.
        replacement = dict(return_value=SimpleNamespace(stdout='RADAR:"synthetic result"\n', returncode=0))
    trace = runtime.record("not_used")
    token = runtime._active.set(trace)
    try:
        with patch.object(Path, "is_file", return_value=True), \
             patch.object(runtime, "_model_lease", return_value=nullcontext()), \
             patch.object(runtime.subprocess, "run", **replacement) as fake_process:
            reply = runtime.infer(
                "Synthetic audit system", "Synthetic audit input", 16,
                stage="synthetic_model_boundary", directory=directory,
                script=directory / "synthetic_runner.mjs", lock=nullcontext())
        event = trace["model"]["calls"][0]
    finally:
        runtime._active.reset(token)
    if failed:
        lost = event.get("input_tokens") != 11 or event.get("output_tokens") != 5
        return dict(id="ASK_FAILED_USAGE_LOSS", classification="defect" if lost else "not_reproduced",
                    defect_reproduced=lost, returned_text=reply, observed_event=event,
                    simulated_provider_usage=measured, mocked_process_calls=fake_process.call_count,
                    actual_provider_calls=0,
                    code_refs=["ask_model.mjs:40-41", "ask_runtime.py:68-91"],
                    expected_contract="Measured tokens emitted before failure remain identifiable in failure receipt.")
    return dict(id="ASK_UNKNOWN_USAGE", classification="observation",
                defect_reproduced=False, observed_event=event, returned_text_present=bool(reply),
                unknown_input_tokens=event.get("input_tokens") is None,
                unknown_output_tokens=event.get("output_tokens") is None,
                displayed_default_label=trace["model"]["label"],
                loaded_model=trace["model"].get("loaded_model"),
                actual_provider_calls=0,
                code_refs=["ask_runtime.py:16-19", "ask_runtime.py:74-89"],
                interpretation="A used text result can have unknown usage/identity; do not convert absence to zero or qualify the default model label.")


class FakePipe:
    def __init__(self):
        self.parts = []
        self.closed = False
    def write(self, text):
        if self.closed:
            raise ValueError("closed synthetic pipe")
        self.parts.append(text)
    def flush(self):
        pass
    def close(self):
        self.closed = True
    def getvalue(self):
        return "".join(self.parts)


class FakeWorker:
    def __init__(self):
        self.stdin = FakePipe()
        self.stdout = FakePipe()
        self.stderr = None
        self.terminate_calls = 0
        self.wait_calls = 0
        self.kill_calls = 0
        self.exited = False
    def poll(self):
        return 0 if self.exited else None
    def terminate(self):
        self.terminate_calls += 1
        self.exited = True
    def wait(self, timeout=None):
        self.wait_calls += 1
        if not self.exited:
            raise subprocess.TimeoutExpired("synthetic-worker", timeout)
        return 0
    def kill(self):
        self.kill_calls += 1
        self.exited = True


def stale_worker_probe(semantic):
    first, replacement = FakeWorker(), FakeWorker()
    errors = []
    reads = {id(first): 0, id(replacement): 0}
    first_retained = False
    second_succeeded = False
    def read_response(proc, deadline):
        reads[id(proc)] += 1
        if proc is first:
            if reads[id(proc)] == 1:
                raise TimeoutError("synthetic response deadline")
            return {"id": "synthetic-first", "results": [], "elapsed_ms": 1}
        if reads[id(proc)] == 1:
            return {"ready": True, "manifest": {"synthetic": True}}
        return {"id": "synthetic-second", "results": [], "elapsed_ms": 1}
    with patch.object(semantic, "_WORKER", first), \
         patch.object(semantic, "_MANIFEST", {"synthetic": True}), \
         patch.object(semantic, "_WORKER_KEY", "synthetic-binding", create=True), \
         patch.object(semantic, "_worker_key", return_value="synthetic-binding", create=True), \
         patch.dict(os.environ, {"RADAR_E5_PYTHON": "MOCK_ONLY", "RADAR_E5_MODEL": "MOCK_ONLY"}), \
         patch.object(semantic.uuid, "uuid4", side_effect=[SimpleNamespace(hex="synthetic-first"), SimpleNamespace(hex="synthetic-second")]), \
         patch.object(semantic, "_readline", side_effect=read_response), \
         patch.object(semantic.subprocess, "Popen", return_value=replacement) as start_worker:
        for index in range(2):
            try:
                _, usage = semantic._embedding(["synthetic unmapped term"])
                if index == 1:
                    second_succeeded = usage.get("status") == "used"
            except Exception as exc:
                errors.append({"call": index + 1, "type": type(exc).__name__, "message": str(exc)})
            if index == 0:
                first_retained = semantic._WORKER is first
        sent = [json.loads(line)["id"] for proc in (first, replacement)
                for line in proc.stdin.getvalue().splitlines()]
        recovered = (not first_retained and second_succeeded and first.terminate_calls > 0
                     and first.wait_calls > 0 and start_worker.call_count == 1)
    return dict(id="E5_STALE_WORKER", classification="not_reproduced" if recovered else "defect",
                defect_reproduced=not recovered, first_worker_retained=first_retained,
                terminate_calls=first.terminate_calls, wait_calls=first.wait_calls,
                second_request_succeeded=second_succeeded, recovered_after_failure=recovered,
                submitted_mock_task_ids=sent, errors=errors, actual_provider_calls=0,
                code_refs=["semantic_models.py:_embedding"],
                expected_contract="Reset and reap a failed worker; a later task receives only its own response.")


def fallback_probe(semantic, store, directory):
    entities = [{"id": "SYNTHETIC:1", "label": "unmapped synthetic term",
                 "aliases": [], "kind": "molecule"}]
    with patch.object(store, "DATA", directory), \
         patch.object(semantic.lex, "catalog", return_value=entities), \
         patch.object(semantic.lex, "manifest", return_value={"synthetic": True}), \
         patch.object(semantic, "model_manifest", return_value={}), \
         patch.object(semantic, "_embedding", side_effect=TimeoutError("synthetic after-request timeout")) as embedding, \
         patch.dict(os.environ, {"RADAR_LOCAL_DIR": str(directory / "unconfigured-model"),
                                 "RADAR_LOCAL_RUNTIME": str(directory / "unconfigured-model")}):
        proposals, usage = semantic.propose(
            "unmapped synthetic term", [],
            [{"text": "unmapped synthetic term", "reason": "unmapped_constraint_or_term"}])
    mislabelled = bool(proposals) and all(p.get("kind") == "e5_candidate" for p in proposals)
    zero_reported = embedding.call_count == 1 and usage["e5"]["calls"] == 0
    return dict(id="E5_FAILURE_AND_LEXICAL_FALLBACK", classification="defect" if mislabelled or zero_reported else "not_reproduced",
                defect_reproduced=mislabelled or zero_reported,
                observed_usage=usage,
                proposal_kinds=[p.get("kind") for p in proposals],
                accepted_flags=[p.get("accepted") for p in proposals],
                mocked_embedding_entries=embedding.call_count,
                failed_request_reported_as_zero_calls=zero_reported,
                lexical_candidates_labelled_e5=mislabelled,
                actual_provider_calls=0,
                code_refs=["semantic_models.py:75-91"],
                expected_contract="Track attempted/failed embedding separately; lexical fallback must retain its true origin.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=["baseline", "fixed"])
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(STAGE))
    report = {"schema": "agent-model-boundary-probe/1", "base": BASE, "phase": args.phase,
              "synthetic_mock_inputs": True, "actual_model_inference": False,
              "models_qualified": False, "runtime_source_modified": args.phase != "baseline", "observations": []}
    boundary_names = ("socket.getaddrinfo", "socket.create_connection", "socket.socket.connect",
                      "urllib.request.urlopen", "subprocess.Popen", "subprocess.run")
    try:
        with tempfile.TemporaryDirectory(prefix="mock-data-", dir=OUT) as temp, ExitStack() as stack:
            directory = Path(temp)
            stack.enter_context(patch.dict(os.environ, {
                "RADAR_DATA": str(directory), "RADAR_FACTORY": str(directory / "factory"),
                "RADAR_AUTO_RUN": "0", "PYTHONDONTWRITEBYTECODE": "1"}))
            guards = {name: stack.enter_context(patch(name, side_effect=AssertionError(
                "Real external/process boundary denied by offline probe"))) for name in boundary_names}
            import ask_runtime
            import semantic_models
            import store
            report["observations"] = [
                ask_probe(ask_runtime, directory, failed=True),
                ask_probe(ask_runtime, directory, failed=False),
                stale_worker_probe(semantic_models),
                fallback_probe(semantic_models, store, directory),
            ]
            report["forbidden_boundary_calls"] = {name: guard.call_count for name, guard in guards.items()}
        if any(report["forbidden_boundary_calls"].values()):
            raise RuntimeError("Probe attempted a denied boundary")
        reproduced = [row["id"] for row in report["observations"] if row["defect_reproduced"]]
        report.update(status="defects_reproduced" if reproduced else "no_listed_defect_reproduced",
                      reproduced_defects=reproduced, acceptance_passed=not reproduced)
        code = 1 if reproduced else 0
    except Exception as exc:
        report.update(status="probe_error", acceptance_passed=False,
                      probe_error={"type": type(exc).__name__, "message": str(exc)[:240]})
        code = 2
    report["source_sha256"] = {name: hashlib.sha256((STAGE / name).read_bytes()).hexdigest()
                              for name in ("ask_runtime.py", "ask_model.mjs", "semantic_models.py",
                                           "semantic_embedding_worker.py", "checks/compatibility_round2/probe_model_failures.py")}
    path = OUT / (args.phase + "_model_failures.json")
    if path.exists():
        raise RuntimeError("Refusing to overwrite an existing probe receipt")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"receipt": str(path), "status": report["status"],
                      "defects": report.get("reproduced_defects"), "exit_code": code}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
