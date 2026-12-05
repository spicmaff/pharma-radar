"""Readiness checks must not masquerade as tool/model execution."""
import fcntl
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import execution_availability as availability
from pharma_orchestra.backends import ModelError, NodeLlamaBackend


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        availability.clear_cache()

    def tearDown(self):
        availability.clear_cache()

    def test_mode_validation(self):
        self.assertEqual(availability.normalize_mode("full"), "FULL")
        for value in (None, {}, " full", "AUTO", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                availability.preflight(value)

    def test_fast_never_probes_or_constructs_backend(self):
        with patch.object(NodeLlamaBackend, "__init__", side_effect=AssertionError("no model")):
            row = availability._model_status("FAST", "/not/accessed", "/not/accessed/lock")
        self.assertEqual(row["status"], "not_required")
        self.assertFalse(row["inference_tested"])

    def test_missing_runtime_is_unavailable_without_guessing_other_environment(self):
        with patch.dict(os.environ, {"RADAR_LOCAL_DIR": "/some/semantic/runtime"}, clear=True), \
             patch.object(availability, "_calculation_status", return_value={"id": "calculations", "status": "ready"}):
            report = availability.preflight("FULL")
        self.assertEqual(report["components"][0]["reason"], "backend_unavailable")
        self.assertFalse(report["blocks_launch"])
        self.assertNotIn("/some/semantic/runtime", json.dumps(report))

    def test_missing_model_files_cannot_be_ready(self):
        with tempfile.TemporaryDirectory() as directory:
            before = list(Path(directory).rglob("*"))
            with patch.object(NodeLlamaBackend, "generate", side_effect=AssertionError("no inference")):
                row = availability._model_status("FULL", directory, str(Path(directory) / "absent.lock"))
            self.assertEqual(row["status"], "unavailable")
            self.assertEqual(list(Path(directory).rglob("*")), before)
            self.assertNotIn(directory, json.dumps(row))

    def _installed_probe(self, gpu_error=None, lease="free", nvidia=True):
        def which(name):
            return "/usr/bin/" + name if name != "nvidia-smi" or nvidia else None
        with patch.object(Path, "is_file", return_value=True), patch("os.access", return_value=True), \
             patch.object(availability.shutil, "which", side_effect=which), \
             patch.object(availability, "_lock_probe", return_value=lease), \
             patch.object(NodeLlamaBackend, "_gpu_available", side_effect=gpu_error) as probe, \
             patch.object(NodeLlamaBackend, "generate", side_effect=AssertionError("no inference")):
            row = availability._model_status("DEEP", "/private/runtime", "/private/lock")
        self.assertNotIn("/private", json.dumps(row))
        return row, probe.call_count

    def test_busy_and_failed_probe_are_distinct(self):
        row, count = self._installed_probe(ModelError("sensitive message", code="model_busy"))
        self.assertEqual(row["status"], "busy")
        self.assertEqual(count, 1)
        row, _ = self._installed_probe(ModelError("private path", code="gpu_probe_failed"))
        self.assertEqual(row["status"], "unknown")
        self.assertNotIn("private path", json.dumps(row))

    def test_missing_gpu_probe_or_unverified_lease_cannot_be_ready(self):
        row, count = self._installed_probe(nvidia=False)
        self.assertEqual((row["status"], count), ("unknown", 0))
        row, _ = self._installed_probe(lease="unverified")
        self.assertEqual(row["status"], "unknown")

    def test_busy_lease_stops_before_gpu_probe(self):
        row, count = self._installed_probe(lease="busy")
        self.assertEqual((row["status"], count), ("busy", 0))

    def test_ready_is_not_an_inference_claim(self):
        row, count = self._installed_probe()
        self.assertEqual((row["status"], count), ("ready", 1))
        self.assertIs(row["inference_tested"], False)
        self.assertIs(row["required"], False)

    def test_lock_probe_never_creates_or_modifies_file(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "lease.lock"
            self.assertEqual(availability._lock_probe(str(lock)), "not_present")
            self.assertFalse(lock.exists())
            lock.write_text("existing lease content")
            self.assertEqual(availability._lock_probe(str(lock)), "free")
            with lock.open("r") as stream:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    self.assertEqual(availability._lock_probe(str(lock)), "busy")
                finally:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            self.assertEqual(lock.read_text(), "existing lease content")

    def test_calculations_check_callable_handlers_not_catalog_names(self):
        bad = SimpleNamespace(handler="named but not callable", read_only=True, network=False)
        with patch.object(availability, "_load_registry", return_value=SimpleNamespace(tools={"calculation.x": bad})), \
             patch.object(availability, "_load_lab_executor", return_value=None):
            self.assertEqual(availability._calculation_status()["status"], "unavailable")
        good = SimpleNamespace(handler=lambda *a: None, read_only=True, network=False)
        with patch.object(availability, "_load_registry", return_value=SimpleNamespace(tools={"calculation.x": good})), \
             patch.object(availability, "_load_lab_executor", return_value=lambda *a: None):
            row = availability._calculation_status()
        self.assertEqual(row["status"], "ready")
        self.assertFalse(row["execution_tested"])
        self.assertFalse(row["bound_inputs_checked"])

    def test_enabled_network_is_never_claimed_to_be_reachable(self):
        self.assertEqual(availability._source_status(True)["status"], "unverified")
        self.assertFalse(availability._source_status(True)["connectivity_tested"])
        self.assertEqual(availability._source_status(False)["status"], "disabled")
        for enabled in (True, False):
            self.assertEqual(availability._source_status(enabled)["label"],
                             "Дополнительный исследовательский поиск")
        self.assertIn("основной поиск", availability._source_status(False)["detail"])
        report = availability._snapshot("FULL", [availability._source_status(False)])
        self.assertIn("additional_search_permission", report["scope"])
        self.assertTrue(any("Основной поиск" in note for note in report["caveats"]))

    def test_cache_is_bounded_and_defensive_and_config_sensitive(self):
        with patch.dict(os.environ, {"RADAR_LOCAL_RUNTIME": "r", "RADAR_RESEARCH_NETWORK": "1"}, clear=True), \
             patch.object(availability, "_model_status", return_value={"id": "research_model", "status": "ready"}) as model, \
             patch.object(availability, "_calculation_status", return_value={"id": "calculations", "status": "ready"}):
            first = availability.preflight("FULL")
            first["components"][0]["status"] = "forged"
            second = availability.preflight("FULL")
            self.assertTrue(second["cached"])
            self.assertEqual(second["components"][0]["status"], "ready")
            self.assertEqual(second["status"], "unverified")
            self.assertEqual(model.call_count, 1)
            os.environ["RADAR_RESEARCH_NETWORK"] = "0"
            third = availability.preflight("FULL")
            self.assertEqual(third["status"], "limited")
            self.assertEqual(model.call_count, 2)

    def test_parallel_request_reports_pending_without_second_probe(self):
        availability._PROBE_LOCK.acquire()
        try:
            with patch.object(availability, "_model_status", side_effect=AssertionError("parallel probe")):
                report = availability.preflight("FULL")
        finally:
            availability._PROBE_LOCK.release()
        self.assertEqual(report["status"], "checking")
        self.assertTrue(report["probe_pending"])
        self.assertFalse(report["blocks_launch"])


if __name__ == "__main__":
    unittest.main()
