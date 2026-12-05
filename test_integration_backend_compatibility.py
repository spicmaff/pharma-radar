"""Offline merge-contract checks. All model replies/usage below are synthetic fixtures.

These tests exercise local provider framing and orchestration accounting, not
model quality, measured production throughput, or scientific evidence.
"""
from pathlib import Path
import json
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pharma_orchestra import backends as b
from pharma_orchestra.engine import Orchestra

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}},
          "required": ["ok"], "additionalProperties": False}


def meter(stop="maxTokens", input_tokens=701, output_tokens=512):
    return {"schema": "local-model-failed-usage/1", "code": "incomplete_generation",
            "stop_reason": stop, "input_tokens": input_tokens, "output_tokens": output_tokens}


def diagnostic(row):
    return {key: row[key] for key in ("stop_reason", "input_tokens", "output_tokens")}


def frame(row):
    return "ORCHESTRA_FAILED_USAGE:" + json.dumps(row) + "\n"


def stderr(row=None):
    text = "ORCHESTRA_FAILURE:" + json.dumps(diagnostic(row)) + "\n" if row else ""
    return text + "ORCHESTRA_ERROR:incomplete_generation\n"


class BackendMergeContractTests(unittest.TestCase):
    def invoke_fake_node(self, stdout="", stderr_text="", timeout=False):
        with tempfile.TemporaryDirectory() as td:
            runtime = Path(td)
            (runtime / "model.gguf").touch()
            entry = runtime / "node_modules/node-llama-cpp/dist/index.js"
            entry.parent.mkdir(parents=True)
            entry.touch()
            provider = b.NodeLlamaBackend(runtime, runtime / "own.lock", gpu=False, check_gpu=False)
            result = subprocess.CompletedProcess(["synthetic-node"], 1, stdout, stderr_text)
            failure = subprocess.TimeoutExpired(["synthetic-node"], 1, output=stdout.encode())
            with patch.object(b.shutil, "which", return_value="/synthetic/node"), \
                 patch.object(b.subprocess, "run", side_effect=failure if timeout else None,
                              return_value=result) as mocked:
                with self.assertRaises(b.ModelError) as caught:
                    provider.generate("critic", "Synthetic policy", {}, SCHEMA, timeout_s=2)
                self.assertEqual(mocked.call_count, 1)
            return caught.exception

    def test_strict_and_legacy_frames_produce_the_same_typed_meter(self):
        for stop in ("maxTokens", "abort"):
            expected = meter(stop)
            strict = b.ModelError("Synthetic failure", code="incomplete_generation")
            strict.failed_generation_usage = expected.copy()
            legacy = b.ModelError("Synthetic failure", code="incomplete_generation",
                                  diagnostics={**diagnostic(expected), "private_text": "MUST_NOT_ESCAPE"})
            self.assertEqual(b.measured_failure_usage(strict), expected)
            self.assertEqual(b.measured_failure_usage(legacy), expected)
            self.assertNotIn("private_text", legacy.diagnostics)
            detached = b.measured_failure_usage(strict)
            detached["input_tokens"] = 0
            self.assertEqual(strict.failed_generation_usage["input_tokens"], 701)

    def test_invalid_strict_meter_cannot_fall_back_to_legacy_diagnostics(self):
        error = b.ModelError("Synthetic failure", code="incomplete_generation",
                             diagnostics=diagnostic(meter()))
        error.failed_generation_usage = dict(meter(), input_tokens=True)
        self.assertIsNone(b.measured_failure_usage(error))

    def test_partial_or_wrong_failure_code_never_claims_measured_usage(self):
        for code, values in [
            ("model_timeout", diagnostic(meter())),
            ("model_busy", diagnostic(meter())),
            ("incomplete_generation", {"stop_reason": "abort", "input_tokens": 701}),
            ("incomplete_generation", {"stop_reason": "abort", "input_tokens": True, "output_tokens": -1}),
        ]:
            with self.subTest(code=code, values=values):
                error = b.ModelError("Synthetic failure", code=code, diagnostics=values)
                self.assertIsNone(b.measured_failure_usage(error))

    def test_provider_accepts_each_versioned_frame_without_losing_runtime_metrics(self):
        expected = meter()
        for stdout, err in [(frame(expected), stderr()), ("", stderr(expected)),
                            (frame(expected), stderr(expected))]:
            with self.subTest(stdout=bool(stdout), diagnostics="ORCHESTRA_FAILURE" in err):
                failure = self.invoke_fake_node(stdout, err)
                self.assertEqual(failure.code, "incomplete_generation")
                self.assertEqual(b.measured_failure_usage(failure), expected)
                self.assertEqual(failure.runtime_metrics["schema"], "local-model-runtime-metrics/1")
                self.assertIsNotNone(failure.runtime_metrics["subprocess_ms"])

    def test_conflicting_complete_meters_fail_instead_of_double_counting(self):
        failure = self.invoke_fake_node(frame(meter()), stderr(meter(output_tokens=511)))
        self.assertEqual(failure.code, "invalid_json")
        self.assertIsNone(b.measured_failure_usage(failure))
        self.assertIsNotNone(failure.runtime_metrics["subprocess_ms"])

    def test_timeout_remains_unknown_even_with_a_partial_stdout_meter(self):
        failure = self.invoke_fake_node(frame(meter()), "", timeout=True)
        self.assertEqual(failure.code, "model_timeout")
        self.assertIsNone(b.measured_failure_usage(failure))
        self.assertFalse(hasattr(failure, "failed_generation_usage"))
        self.assertIsNotNone(failure.runtime_metrics["subprocess_ms"])


class OrchestraMergeReceiptTests(unittest.TestCase):
    def run_model(self, backend):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        engine = Orchestra(Path(temporary.name) / "state", backend=backend)
        created = engine.create({
            "question": "Synthetic integration accounting check.",
            "candidate": {"name": "SYN-Drug"},
            "scope": {"as_of": "2026-12-04"},
            "classification": "private", "mode": "DEEP",
            "required_domains": ["clinical"], "budget": {},
        })
        state = engine.store.load(created["run_id"])
        value = engine._model(state, "planner", SCHEMA, output_tokens=64)
        return engine, state, value

    def test_response_keeps_instruction_hashes_and_measured_runtime_together(self):
        class FixtureBackend:
            def generate(self, role, system, context, schema, **kwargs):
                self.system = system
                return b.ModelReply({"ok": True}, "synthetic", "fixture", 17, 3,
                                    runtime_metrics={"schema": "fixture-metrics/1", "elapsed_ms": 2})
        backend = FixtureBackend()
        engine, state, value = self.run_model(backend)
        self.assertEqual(value, {"ok": True})
        receipt = engine.store.read_artifact(state["model_ready"]["response_hash"])
        instruction_call = state["instruction_calls"][-1]
        self.assertEqual(receipt["instruction_sha256"], instruction_call["instruction_sha256"])
        self.assertEqual(receipt["instruction_manifest_sha256"],
                         instruction_call["instruction_manifest_sha256"])
        self.assertEqual(receipt["runtime_metrics"]["elapsed_ms"], 2)
        self.assertEqual(state["usage"]["charged_tokens"], 20)

    def test_failed_legacy_provider_is_charged_once_with_diagnostics_and_metrics(self):
        class FixtureBackend:
            def generate(self, *args, **kwargs):
                error = b.ModelError("Synthetic incomplete generation", code="incomplete_generation",
                                     diagnostics=diagnostic(meter()))
                error.runtime_metrics = {"schema": "fixture-metrics/1", "elapsed_ms": 3}
                raise error
        _, state, value = self.run_model(FixtureBackend())
        self.assertIsNone(value)
        self.assertEqual(state["usage"]["input_tokens"], 701)
        self.assertEqual(state["usage"]["output_tokens"], 512)
        self.assertEqual(state["usage"]["charged_tokens"], 1213)
        self.assertEqual(state["usage"]["failed_model_attempts"], 1)
        self.assertEqual(state["last_error"]["accounting"], "provider_failure_measurement")
        self.assertEqual(state["last_error"]["diagnostics"], diagnostic(meter()))
        self.assertEqual(state["last_error"]["runtime_metrics"]["elapsed_ms"], 3)
        self.assertFalse(state["last_error"]["reply_received"])

    def test_timeout_and_verified_nonexecution_have_different_usage_semantics(self):
        for code in ("model_timeout", "model_busy"):
            with self.subTest(code=code):
                class FixtureBackend:
                    def generate(self, *args, **kwargs):
                        raise b.ModelError("Synthetic provider failure", code=code,
                                           diagnostics=diagnostic(meter()))
                _, state, value = self.run_model(FixtureBackend())
                self.assertIsNone(value)
                if code == "model_busy":
                    self.assertEqual(state["usage"]["charged_tokens"], 0)
                    self.assertEqual(state["last_error"]["inference_performed"], False)
                    self.assertEqual(state["last_error"]["input_tokens"], 0)
                else:
                    self.assertGreater(state["usage"]["charged_tokens"], 0)
                    self.assertFalse(state["usage"]["usage_complete"])
                    self.assertEqual(state["last_error"]["inference_performed"], "unknown")
                    self.assertIsNone(state["last_error"]["input_tokens"])


if __name__ == "__main__":
    unittest.main()
