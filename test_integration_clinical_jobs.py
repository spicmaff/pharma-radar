"""Actual scheduler control between atomic clinical calculations; synthetic data."""
from copy import deepcopy
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import research_jobs as jobs


def observations(count=6):
    contract = ci._base("synthetic-control-batch", "2026-12-04")
    for index in range(count):
        contract["claims"].append(ci._claim(contract["asset"], {
            "kind": "endpoint_proportion", "scope": "candidate", "study": "NCT00000001",
            "population": ["Synthetic test cohort"],
            "source": {"url": "https://clinicaltrials.gov/study/NCT00000001",
                       "date": "2025-01-01", "version": "2025-01-01",
                       "public_by": "2025-01-01", "locator": "synthetic/outcome/" + str(index)},
            "value": {"events": index + 1, "total": 20, "endpoint": "ORR",
                      "arm": "experimental", "outcome_id": str(index),
                      "table_path": "synthetic/" + str(index), "event_type": "benefit"}}))
    return contract


class ClinicalJobControl(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="clinical-job-control-")
        self.scheduler = jobs.Scheduler(Path(self.temp.name))
        self.release = threading.Event()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.scheduler.shutdown)
        self.addCleanup(self.release.set)

    def run_control(self, mode, action):
        reference = observations()
        ci._compute_observations(reference)
        ci._finish(reference)
        self.assertTrue(ci.validate_contract(reference, recompute=True)["valid"])
        entered = threading.Event()
        calls, partials, controls = [], [], []
        actual_binary = ci.stats.binary_single
        previous = {"completed_dossiers": 1, "saved_card": "already-persisted-card",
                    "cursor": "next-dossier"}
        payload = {"mode": mode, "total_observations": 6}
        ident = mode + "-" + action

        def gated_binary(*args, **kwargs):
            # Run the real numerical function unchanged. The event only holds
            # its first completed atomic operation while control is requested.
            result = actual_binary(*args, **kwargs)
            calls.append(deepcopy(result))
            if len(calls) == 1:
                entered.set()
                if not self.release.wait(5):
                    raise RuntimeError("Test did not release its own atomic calculation")
            return result

        def calculate(value):
            current = observations() if value["mode"] == "observations" else deepcopy(reference)
            partials.append(current)
            try:
                if value["mode"] == "observations":
                    ci._compute_observations(current)
                    return current["calculations"]
                return ci.validate_contract(current, recompute=True)
            except (jobs.Cancelled, jobs.Paused) as exc:
                controls.append(exc)
                raise

        def worker(value):
            jobs.progress(None, "clinical", **previous)
            # Ordinary dossier work uses this pool and propagated job context.
            return jobs.get_pool(kind="clinical").submit(calculate, value).result(10)

        expected_error = jobs.Cancelled if action == "cancel" else jobs.Paused
        with patch.object(ci.stats, "binary_single", side_effect=gated_binary):
            future = self.scheduler.submit(ident, "dossiers", payload, worker)
            self.assertTrue(entered.wait(5))
            before = self.scheduler.status(ident)["jobs"][0]
            self.assertEqual(before["status"], "running")
            request = self.scheduler.request_cancel if action == "cancel" else self.scheduler.pause
            self.assertEqual(request(ident)["state"], "cancelling" if action == "cancel" else "pausing")
            self.assertFalse(future.done())  # No forced interruption inside numerical code.
            self.release.set()
            with self.assertRaises(expected_error):
                future.result(5)
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(controls), 1)
            self.assertIs(future.exception(), controls[0])
            state = self.scheduler.status(ident)
            row = state["jobs"][0]
            self.assertEqual(state["state"], "cancelled" if action == "cancel" else "paused")
            self.assertEqual(row["failures"], 0)
            self.assertEqual(row["attempts"], 1)
            self.assertEqual(row["payload_hash"], before["payload_hash"])
            self.assertEqual(row["progress"], before["progress"])
            for key, value in previous.items():
                self.assertEqual(row["progress"][key], value)
            if mode == "observations":
                self.assertEqual(partials[0]["calculations"], reference["calculations"][:1])
            else:
                self.assertEqual(partials[0], reference)
            observer = jobs.Scheduler(self.temp.name)
            try:
                self.assertEqual(observer.status(ident)["state"], state["state"])
                self.assertEqual(observer.status(ident)["jobs"][0]["progress"], row["progress"])
            finally:
                observer.shutdown()
            if action == "cancel":
                with self.assertRaises(jobs.Cancelled):
                    self.scheduler.resume(ident)
                self.assertEqual(len(calls), 1)
            else:
                # Resume may rebuild the unfinished dossier; completed dossier
                # progress and the original payload remain durable.
                resumed = self.scheduler.resume(ident)["dossiers"].result(5)
                expected = reference["calculations"] if mode == "observations" else ci.validate_contract(reference)
                if mode == "replay":
                    expected["recomputed"] = True
                self.assertEqual(resumed, expected)
                self.assertEqual(len(calls), 7)
                self.assertEqual(self.scheduler.status(ident)["state"], "done")
                self.assertEqual(self.scheduler.status(ident)["jobs"][0]["failures"], 0)

    def test_running_observation_batch_cancel_stops_before_second_calculation(self):
        self.run_control("observations", "cancel")

    def test_running_observation_batch_pause_preserves_progress_and_can_resume(self):
        self.run_control("observations", "pause")

    def test_running_replay_cancel_propagates_unchanged(self):
        self.run_control("replay", "cancel")

    def test_running_replay_pause_propagates_and_can_resume(self):
        self.run_control("replay", "pause")

    def test_standalone_calculation_creates_no_scheduler_and_preserves_numbers(self):
        contract = observations(1)
        expected = ci.stats.binary_single(1, 20)
        with patch.object(jobs, "_scheduler", side_effect=AssertionError("No job context")):
            ci._compute_observations(contract)
        self.assertEqual(contract["calculations"][0]["result"], expected)


if __name__ == "__main__":
    unittest.main()
