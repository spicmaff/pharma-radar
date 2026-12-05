"""Offline model-boundary regressions; every provider/worker is synthetic."""
from contextlib import nullcontext
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import ask_runtime
import semantic_models as semantic
import semantic_embedding_worker as worker_module
import semantic_query
import store
from checks.compatibility_round2.probe_model_failures import FakeWorker


class StubbornWorker(FakeWorker):
    def terminate(self):
        self.terminate_calls += 1


class ModelFailureCompatibilityTests(unittest.TestCase):
    def setUp(self):
        # The real compiler memoizes aliases from the temporarily mocked catalogue.
        semantic_query._patterns.cache_clear()
        self.addCleanup(semantic_query._patterns.cache_clear)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "ask-runtime"
        node = self.runtime / "node_modules/node-llama-cpp/dist/index.js"
        node.parent.mkdir(parents=True)
        node.write_text("// synthetic; never executed")
        (self.runtime / "model.gguf").write_bytes(b"synthetic; never loaded")
        self.e5 = self.root / "e5"
        self.e5.mkdir()
        (self.e5 / "config.json").write_text('{"synthetic":true}')
        self.enterContext(patch.object(store, "DATA", self.root / "data"))
        self.enterContext(patch.dict(os.environ, {
            "RADAR_E5_PYTHON": "synthetic-python-a",
            "RADAR_E5_MODEL": str(self.e5),
            "RADAR_LOCAL_DIR": str(self.root / "no-qwen"),
            "RADAR_LOCAL_RUNTIME": str(self.root / "no-qwen"),
            "RADAR_AUTO_RUN": "0"}))
        self.enterContext(patch.object(semantic, "_WORKER", None))
        self.enterContext(patch.object(semantic, "_MANIFEST", None))
        self.enterContext(patch.object(semantic, "_WORKER_KEY", None, create=True))
        self.enterContext(patch.object(semantic.subprocess, "Popen",
            side_effect=AssertionError("real subprocess denied")))
        self.enterContext(patch.object(ask_runtime.subprocess, "run",
            side_effect=AssertionError("real subprocess denied")))
        self.rows = [
            {"id": "SYNTHETIC:alpha", "label": "alpha", "aliases": [], "kind": "disease"},
            {"id": "SYNTHETIC:beta", "label": "beta", "aliases": [], "kind": "disease"}]
        self.enterContext(patch.object(semantic.lex, "catalog", return_value=self.rows))
        self.enterContext(patch.object(semantic.lex, "manifest", return_value={"synthetic": True}))

    def infer(self, error=None, stdout=None):
        trace = ask_runtime.record("not_used")
        token = ask_runtime._active.set(trace)
        try:
            values = {"side_effect": error} if error else {
                "return_value": SimpleNamespace(stdout=stdout, returncode=0)}
            with patch.object(ask_runtime, "_model_lease", return_value=nullcontext()), \
                 patch.object(ask_runtime.subprocess, "run", **values):
                value = ask_runtime.infer("synthetic system", "synthetic input", 16,
                    stage="synthetic", directory=self.runtime,
                    script=self.runtime / "not-executed.mjs", lock=nullcontext())
            return value, trace["model"]
        finally:
            ask_runtime._active.reset(token)

    def test_failed_process_retains_measured_usage_but_never_partial_answer(self):
        stdout = 'RADAR_USAGE:{"input_tokens":11,"output_tokens":5,"loaded_model":"SYNTHETIC"}\nRADAR:"unaccepted partial answer"\n'
        value, model = self.infer(subprocess.CalledProcessError(1, ["mock"], output=stdout))
        event = model["calls"][0]
        self.assertEqual(value, "")
        self.assertEqual(event["status"], "failed")
        self.assertEqual((event.get("input_tokens"), event.get("output_tokens")), (11, 5))
        self.assertEqual(event.get("loaded_model"), "SYNTHETIC")
        self.assertEqual(event.get("reason"), "CalledProcessError")
        self.assertNotIn("unaccepted partial answer", json.dumps(model))

    def test_timeout_bytes_stdout_preserves_available_meter(self):
        output = b'RADAR_USAGE:{"input_tokens":13,"output_tokens":2}\n'
        _, model = self.infer(subprocess.TimeoutExpired("mock", 90, output=output))
        event = model["calls"][0]
        self.assertEqual((event.get("input_tokens"), event.get("output_tokens")), (13, 2))
        self.assertEqual(event.get("reason"), "TimeoutExpired")

    def test_timeout_without_meter_stays_unknown(self):
        _, model = self.infer(subprocess.TimeoutExpired("mock", 90))
        event = model["calls"][0]
        self.assertEqual(event["status"], "failed")
        self.assertIsNone(event.get("input_tokens"))
        self.assertIsNone(event.get("output_tokens"))

    def test_malformed_failed_meter_does_not_invent_zero_or_leak_stderr(self):
        output = 'RADAR_USAGE:not-json\nRADAR_USAGE:{"input_tokens":true,"output_tokens":-3}\n'
        _, model = self.infer(subprocess.CalledProcessError(
            1, ["mock"], output=output, stderr="PRIVATE_MARKER_MUST_NOT_BE_RECORDED"))
        event = model["calls"][0]
        self.assertIsNone(event.get("input_tokens"))
        self.assertIsNone(event.get("output_tokens"))
        self.assertNotIn("PRIVATE_MARKER", json.dumps(model))

    def test_success_without_usage_keeps_unknown_identity_and_tokens(self):
        value, model = self.infer(stdout='RADAR:"synthetic result"\n')
        self.assertEqual(value, "synthetic result")
        self.assertEqual(model["state"], "used")
        self.assertIsNone(model.get("loaded_model"))
        self.assertIsNone(model["calls"][0].get("input_tokens"))

    def active_worker(self, proc):
        semantic._WORKER = proc
        semantic._MANIFEST = {"synthetic": True}
        semantic._WORKER_KEY = "bound"
        self.enterContext(patch.object(semantic, "_worker_key", return_value="bound", create=True))

    def test_request_timeout_reaps_and_clears_worker(self):
        proc = FakeWorker()
        self.active_worker(proc)
        with patch.object(semantic, "_readline", side_effect=TimeoutError("synthetic deadline")):
            with self.assertRaises(TimeoutError):
                semantic._embedding(["alpha"])
        self.assertIsNone(semantic._WORKER)
        self.assertIsNone(semantic._MANIFEST)
        self.assertEqual(proc.terminate_calls, 1)
        self.assertGreater(proc.wait_calls, 0)
        self.assertTrue(proc.stdin.closed and proc.stdout.closed)

    def test_mismatched_response_reaps_worker(self):
        proc = FakeWorker()
        self.active_worker(proc)
        with patch.object(semantic, "_readline",
                          return_value={"id": "wrong", "results": [], "elapsed_ms": 1}):
            with self.assertRaises(ValueError):
                semantic._embedding(["alpha"])
        self.assertIsNone(semantic._WORKER)
        self.assertGreater(proc.wait_calls, 0)

    def test_startup_error_is_reaped_without_retaining_manifest(self):
        proc = FakeWorker()
        with patch.object(semantic.subprocess, "Popen", return_value=proc), \
             patch.object(semantic, "_readline",
                          return_value={"ready": False, "manifest": {"bad": True}}):
            with self.assertRaises(ValueError):
                semantic._embedding(["alpha"])
        self.assertIsNone(semantic._WORKER)
        self.assertIsNone(semantic._MANIFEST)
        self.assertGreater(proc.wait_calls, 0)

    def test_worker_that_ignores_terminate_gets_bounded_kill_and_wait(self):
        proc = StubbornWorker()
        self.active_worker(proc)
        timeouts = []
        original_wait = proc.wait
        def wait(timeout=None):
            timeouts.append(timeout)
            return original_wait(timeout=timeout)
        with patch.object(proc, "wait", side_effect=wait), \
             patch.object(semantic, "_readline", side_effect=TimeoutError("synthetic deadline")):
            with self.assertRaises(TimeoutError):
                semantic._embedding(["alpha"])
        self.assertEqual(proc.kill_calls, 1)
        self.assertEqual(len(timeouts), 2)
        self.assertTrue(all(isinstance(t, (int, float)) and 0 < t <= 1 for t in timeouts))
        self.assertIsNone(semantic._WORKER)

    def test_control_exception_propagates_after_worker_cleanup(self):
        class Cancelled(RuntimeError):
            pass
        proc = FakeWorker()
        self.active_worker(proc)
        error = Cancelled("synthetic cancellation")
        with patch.object(semantic, "_readline", side_effect=error):
            with self.assertRaises(Cancelled) as caught:
                semantic._embedding(["alpha"])
        self.assertIs(caught.exception, error)
        self.assertIsNone(semantic._WORKER)
        self.assertGreater(proc.wait_calls, 0)

    @staticmethod
    def replies():
        seen = set()
        def read(proc, deadline):
            if id(proc) not in seen:
                seen.add(id(proc))
                return {"ready": True, "manifest": {"synthetic_process": len(seen)}}
            task = json.loads(proc.stdin.getvalue().splitlines()[-1])
            return {"id": task["id"], "results": [[] for _ in task["texts"]], "elapsed_ms": 1}
        return read

    def test_same_configuration_reuses_worker_and_matches_current_request(self):
        proc = FakeWorker()
        with patch.object(semantic.subprocess, "Popen", return_value=proc) as start, \
             patch.object(semantic, "_readline", side_effect=self.replies()):
            semantic._embedding(["alpha"])
            semantic._embedding(["beta"])
        self.assertEqual(start.call_count, 1)
        self.assertEqual(len(proc.stdin.parts), 2)
        self.assertEqual(proc.terminate_calls, 0)

    def test_changed_interpreter_replaces_worker(self):
        first, second = FakeWorker(), FakeWorker()
        with patch.object(semantic.subprocess, "Popen", side_effect=[first, second]) as start, \
             patch.object(semantic, "_readline", side_effect=self.replies()):
            _, before = semantic._embedding(["alpha"])
            with patch.dict(os.environ, {"RADAR_E5_PYTHON": "synthetic-python-b"}):
                _, after = semantic._embedding(["beta"])
        self.assertEqual(start.call_count, 2)
        self.assertNotEqual(before["manifest_hash"], after["manifest_hash"])
        self.assertGreater(first.wait_calls, 0)

    def test_changed_tokenizer_replaces_worker(self):
        tokenizer = self.e5 / "tokenizer_config.json"
        tokenizer.write_text('{"synthetic":"first"}')
        first, second = FakeWorker(), FakeWorker()
        with patch.object(semantic.subprocess, "Popen", side_effect=[first, second]) as start, \
             patch.object(semantic, "_readline", side_effect=self.replies()):
            semantic._embedding(["alpha"])
            tokenizer.write_text('{"synthetic":"second-longer"}')
            semantic._embedding(["beta"])
        self.assertEqual(start.call_count, 2)
        self.assertGreater(first.wait_calls, 0)

    def test_changed_binary_weights_or_shard_changes_binding(self):
        for name in ("pytorch_model.bin", "pytorch_model-00001-of-00002.bin"):
            with self.subTest(filename=name):
                semantic._WORKER = None
                semantic._MANIFEST = None
                semantic._WORKER_KEY = None
                weights = self.e5 / name
                weights.write_bytes(b"synthetic snapshot A")
                first, second = FakeWorker(), FakeWorker()
                with patch.object(semantic.subprocess, "Popen", side_effect=[first, second]) as start, \
                     patch.object(semantic, "_readline", side_effect=self.replies()):
                    before = semantic.model_manifest()
                    semantic._embedding(["alpha"])
                    weights.write_bytes(b"synthetic snapshot B changed")
                    after = semantic.model_manifest()
                    semantic._embedding(["beta"])
                self.assertNotEqual(before.get(str(weights)), after.get(str(weights)))
                self.assertEqual(after.get(str(weights)), hashlib.sha256(weights.read_bytes()).hexdigest())
                self.assertEqual(start.call_count, 2)
                self.assertGreater(first.wait_calls, 0)

    def test_worker_error_envelope_keeps_current_id_and_never_previous_id(self):
        index = SimpleNamespace(manifest={"synthetic": True})
        index.propose = lambda text, limit: [] if text == "good" else (_ for _ in ()).throw(ValueError("synthetic bad input"))
        requests = '\n'.join([
            json.dumps({"id": "first", "texts": ["bad"]}), "{invalid-json",
            json.dumps({"id": "third", "texts": ["good"]})]) + '\n'
        output = StringIO()
        with patch.object(worker_module, "LocalEmbeddingIndex", return_value=index), \
             patch.object(worker_module.sys, "stdin", StringIO(requests)), \
             patch.object(worker_module.sys, "stdout", output):
            worker_module.main()
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(rows[1].get("id"), "first")
        self.assertEqual(rows[1].get("error"), "ValueError")
        self.assertIsNone(rows[2].get("id"))
        self.assertEqual(rows[3]["id"], "third")

    @staticmethod
    def unresolved(text):
        return [{"text": text, "reason": "unmapped_constraint_or_term"}]

    @staticmethod
    def dense(texts):
        ranks = [[{"entity_id": "SYNTHETIC:" + text, "score": .5,
                   "method": "local_dense_multilingual_e5"}] for text in texts]
        return ranks, {"status": "used", "calls": 1, "identity_decision": False}

    def test_failed_embedding_reports_attempt_and_unknown_inference(self):
        with patch.object(semantic, "_embedding", side_effect=TimeoutError("synthetic")):
            proposals, usage = semantic.propose("alpha", [], self.unresolved("alpha"))
        self.assertEqual(usage["e5"]["status"], "failed")
        self.assertEqual(usage["e5"]["calls"], 1)
        self.assertEqual(usage["e5"].get("inference_performed"), "unknown")
        self.assertIsNone(usage["e5"].get("input_tokens"))
        self.assertIsNone(usage["e5"].get("output_tokens"))
        self.assertTrue(proposals)

    def test_lexical_fallback_retains_origin_and_never_accepts_identity(self):
        with patch.object(semantic, "_embedding",
                          return_value=([], {"status": "unavailable", "calls": 0})):
            proposals, usage = semantic.propose("alpha", [], self.unresolved("alpha"))
        self.assertTrue(proposals)
        self.assertTrue(all(row["kind"] == "lexical_candidate" for row in proposals))
        self.assertTrue(all("char_ngram_tfidf_v1" in row.get("reason", "") for row in proposals))
        self.assertTrue(all(row["accepted"] is False for row in proposals))
        self.assertEqual(usage["e5"]["calls"], 0)

    def test_changed_unresolved_input_cannot_hit_old_cache(self):
        with patch.object(semantic, "_embedding", side_effect=self.dense) as embed:
            first, _ = semantic.propose("alpha beta", [], self.unresolved("alpha"))
            second, usage = semantic.propose("alpha beta", [], self.unresolved("beta"))
        self.assertEqual(embed.call_count, 2)
        self.assertNotEqual(first, second)
        self.assertEqual(usage["e5"]["status"], "used")

    def test_exact_cache_keeps_original_usage_and_zero_current_calls(self):
        with patch.object(semantic, "_embedding", side_effect=self.dense) as embed:
            first, _ = semantic.propose("alpha", [], self.unresolved("alpha"))
            second, usage = semantic.propose("alpha", [], self.unresolved("alpha"))
        self.assertEqual(first, second)
        self.assertEqual(embed.call_count, 1)
        self.assertEqual(usage["current_calls"], 0)
        self.assertEqual(usage["e5"]["calls"], 0)
        self.assertEqual(usage["e5"]["source_usage"]["calls"], 1)

    def test_unused_entities_argument_does_not_require_new_inference(self):
        with patch.object(semantic, "_embedding", side_effect=self.dense) as embed:
            semantic.propose("alpha", [], self.unresolved("alpha"))
            semantic.propose("alpha", [{"unused": "different"}], self.unresolved("alpha"))
        self.assertEqual(embed.call_count, 1)

    def test_manifest_binds_retrieval_and_full_local_tokenizer_files(self):
        files = ["tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model", "vocab.txt"]
        for name in files:
            (self.e5 / name).write_bytes(b"synthetic " + name.encode())
        manifest = semantic.model_manifest()
        for name in files:
            path = self.e5 / name
            self.assertEqual(manifest.get(str(path)), hashlib.sha256(path.read_bytes()).hexdigest())
        implementation = Path(semantic.__file__).parent / "biomedical_normalization/retrieval.py"
        self.assertEqual(manifest.get(str(implementation)), hashlib.sha256(implementation.read_bytes()).hexdigest())

    def test_cache_survives_crossed_writer_replace(self):
        replace = Path.replace
        interleavings = []
        def crossed_replace(source, destination):
            destination = Path(destination)
            if destination.parent.name == "semantic-cache" and not interleavings:
                interleavings.append(str(source))
                competitor = destination.with_suffix(".tmp")
                competitor.write_bytes(source.read_bytes())
                replace(competitor, destination)
            return replace(source, destination)
        with patch.object(semantic, "_embedding", side_effect=self.dense), \
             patch.object(Path, "replace", crossed_replace):
            proposals, _ = semantic.propose("alpha", [], self.unresolved("alpha"))
        self.assertEqual(len(interleavings), 1)
        files = list((store.DATA / "semantic-cache").glob("*.json"))
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(files[0].read_text())["proposals"], proposals)
        self.assertEqual(list((store.DATA / "semantic-cache").glob("*.tmp")), [])

    @staticmethod
    def qwen_process(success=True):
        code = 0 if success else 1
        payload = {"usage": {"input_tokens": 10, "output_tokens": 3, "model": "SYNTHETIC"},
                   "output": {"suggestions": [], "unresolved": []}}
        return SimpleNamespace(stdin=StringIO(), stdout=StringIO(json.dumps(payload) if success else ""),
            stderr=StringIO(), returncode=code, poll=lambda: code, terminate=lambda: None)

    def test_failed_qwen_retries_then_success_is_cached(self):
        with patch.dict(os.environ, {"RADAR_LOCAL_DIR": str(self.runtime)}), \
             patch.object(semantic, "_embedding", side_effect=self.dense) as embed, \
             patch.object(semantic.subprocess, "Popen",
                          side_effect=[self.qwen_process(False), self.qwen_process(True)]) as start:
            _, first = semantic.propose("alpha", [], self.unresolved("alpha"))
            self.assertEqual(first["qwen"]["status"], "failed")
            self.assertEqual(list((store.DATA / "semantic-cache").glob("*.json")), [])
            _, second = semantic.propose("alpha", [], self.unresolved("alpha"))
            _, third = semantic.propose("alpha", [], self.unresolved("alpha"))
        self.assertEqual(second["qwen"]["status"], "used")
        self.assertEqual(third["delivery"], "disk_cache")
        self.assertEqual(third["qwen"]["source_usage"]["status"], "used")
        self.assertEqual(third["current_calls"], 0)
        self.assertEqual((start.call_count, embed.call_count), (2, 2))

    def test_busy_qwen_retries_without_caching_transient_status(self):
        ticks = iter(range(0, 100000, 6))
        with patch.dict(os.environ, {"RADAR_LOCAL_DIR": str(self.runtime)}), \
             patch.object(semantic, "_embedding", side_effect=self.dense) as embed, \
             patch.object(semantic.subprocess, "Popen", return_value=self.qwen_process()) as start:
            with patch.object(semantic.fcntl, "flock", side_effect=BlockingIOError), \
                 patch.object(semantic.time, "monotonic", side_effect=lambda: next(ticks)), \
                 patch.object(semantic.time, "sleep", return_value=None):
                _, first = semantic.propose("alpha", [], self.unresolved("alpha"))
            self.assertEqual(first["qwen"]["status"], "busy")
            self.assertEqual(start.call_count, 0)
            self.assertEqual(list((store.DATA / "semantic-cache").glob("*.json")), [])
            _, second = semantic.propose("alpha", [], self.unresolved("alpha"))
        self.assertEqual(second["qwen"]["status"], "used")
        self.assertEqual((start.call_count, embed.call_count), (1, 2))

    def test_lexical_proposal_passes_actual_schema_and_compiler_consumer(self):
        with patch.object(semantic, "_embedding",
                          return_value=([], {"status": "unavailable", "calls": 0})):
            proposals, usage = semantic.propose("alpha", [], self.unresolved("alpha"))
        self.assertEqual(proposals[0]["kind"], "lexical_candidate")
        with patch.object(semantic, "propose", return_value=(proposals, usage)) as bridge:
            contract = semantic_query.compile_query(
                "Найди клинические исследования фробницивала при раке лёгкого",
                today="2026-12-05", use_model=True)
        self.assertTrue(bridge.called)
        self.assertEqual(contract["proposals"], proposals)
        validation = semantic_query.validate(contract)
        self.assertTrue(validation["valid"], validation["errors"])
        self.assertTrue(all(row["accepted"] is False for row in contract["proposals"]))


if __name__ == "__main__":
    unittest.main()
