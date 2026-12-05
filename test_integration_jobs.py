"""Concurrency/restart acceptance for durable ordinary-query queues, no network."""
import concurrent.futures as cf
import contextvars
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

import research_jobs as jobs
from research_jobs import Scheduler, Cancelled, Paused, PayloadConflict, QueueFull


def wait_state(scheduler, run_id, expected, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = scheduler.status(run_id)
        if status["state"] in expected:
            return status
        time.sleep(0.01)
    raise AssertionError("Unexpected job state: " + repr(scheduler.status(run_id)))


class DurableJobsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.scheduler = Scheduler(Path(self.temp.name))
        self.cleanup_events = []
    def tearDown(self):
        for event in self.cleanup_events:
            event.set()
        self.scheduler.shutdown(wait=True)
        self.temp.cleanup()
    def event(self):
        value = threading.Event()
        self.cleanup_events.append(value)
        return value

    def test_submit_idempotence_and_payload_conflict(self):
        entered, release = self.event(), self.event()
        calls = []
        def worker(payload):
            calls.append(payload)
            entered.set()
            release.wait(2)
            return {"ok": payload["x"]}
        first = self.scheduler.submit("a", "query", {"x": 1}, worker)
        self.assertTrue(entered.wait(2))
        second = self.scheduler.submit("a", "query", {"x": 1}, worker)
        self.assertIs(first, second)
        with self.assertRaises(PayloadConflict):
            self.scheduler.submit("a", "query", {"x": 2}, worker)
        release.set()
        self.assertEqual(first.result(2), {"ok": 1})
        self.assertEqual(self.scheduler.submit("a", "query", {"x": 1}, worker).result(2), {"ok": 1})
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.scheduler.status("a")["jobs"][0]["attempts"], 1)

    def test_bulk_does_not_block_interactive_and_dossier_queue(self):
        entered, release = self.event(), self.event()
        def blocking(payload):
            entered.set()
            release.wait(3)
            return "bulk"
        bulk = self.scheduler.submit("bulk", "query", {}, blocking, lane="bulk")
        self.assertTrue(entered.wait(2))
        interactive = self.scheduler.submit("interactive", "query", {}, lambda value: "interactive")
        dossier = self.scheduler.submit("dossier", "dossiers", {}, lambda value: "dossier")
        self.assertEqual(interactive.result(1), "interactive")
        self.assertEqual(dossier.result(1), "dossier")
        self.assertFalse(bulk.done())
        release.set()
        self.assertEqual(bulk.result(2), "bulk")

    def test_cancel_queued_future_immediately_and_block_new_stage(self):
        entered, release = self.event(), self.event()
        def block(payload):
            entered.set()
            release.wait(3)
        active = self.scheduler.submit("active", "query", {}, block, lane="bulk")
        self.assertTrue(entered.wait(2))
        called = []
        queued = self.scheduler.submit("queued", "query", {}, lambda value: called.append(value), lane="bulk")
        status = self.scheduler.request_cancel("queued")
        self.assertEqual(status["state"], "cancelled")
        self.assertTrue(queued.cancelled())
        with self.assertRaises(Cancelled):
            self.scheduler.submit("queued", "dossiers", {}, lambda value: None).result()
        self.assertEqual(called, [])
        release.set()
        active.result(2)

    def test_inflight_cancel_context_propagates_into_child_pool(self):
        entered = self.event()
        def child():
            entered.set()
            while True:
                jobs.checkpoint()
                time.sleep(0.01)
        def worker(payload):
            self.assertEqual(jobs.current_run_id(), "running")
            self.assertEqual(jobs.current_lane(), "interactive")
            return jobs.get_pool(kind="clinical").submit(child).result(3)
        future = self.scheduler.submit("running", "dossiers", {}, worker)
        self.assertTrue(entered.wait(2))
        status = self.scheduler.request_cancel("running")
        self.assertIn(status["state"], {"cancelling", "cancelled"})
        with self.assertRaises(Cancelled):
            future.result(2)
        self.assertEqual(self.scheduler.status("running")["state"], "cancelled")

    def test_pause_resume_retains_payload_and_progress(self):
        entered = self.event()
        calls = []
        def worker(payload):
            calls.append(payload)
            if len(calls) == 1:
                jobs.progress(None, "registry", pages=2, cursor="page3")
                entered.set()
                while True:
                    jobs.checkpoint()
                    time.sleep(0.01)
            return payload["x"]
        first = self.scheduler.submit("paused", "query", {"x": 7}, worker)
        self.assertTrue(entered.wait(2))
        self.scheduler.pause("paused")
        with self.assertRaises(Paused):
            first.result(2)
        status = self.scheduler.status("paused")
        self.assertEqual(status["state"], "paused")
        self.assertEqual(status["jobs"][0]["progress"]["cursor"], "page3")
        self.assertEqual(self.scheduler.recover({"query": worker}), [])
        resumed = self.scheduler.resume("paused")
        self.assertEqual(resumed["query"].result(2), 7)
        self.assertEqual(calls, [{"x": 7}, {"x": 7}])
        self.assertEqual(self.scheduler.status("paused")["jobs"][0]["failures"], 0)

    def test_cancelled_and_done_jobs_not_restarted_by_recover_or_resume(self):
        calls = []
        self.scheduler.submit("done", "query", {}, lambda value: calls.append("done")).result(2)
        self.scheduler.request_cancel("cancelled")
        with self.assertRaises(Cancelled):
            self.scheduler.resume("cancelled")
        self.assertEqual(self.scheduler.resume("done"), {})
        self.assertEqual(self.scheduler.recover({"query": lambda value: calls.append("bad")}), [])
        self.assertEqual(calls, ["done"])

    def test_failed_worker_requires_explicit_retry_and_is_bounded(self):
        def broken(payload):
            raise ValueError("Synthetic failure")
        for attempt in range(3):
            future = self.scheduler.submit("broken", "query", {}, broken, retry=attempt > 0)
            with self.assertRaises(ValueError):
                future.result(2)
            self.assertEqual(self.scheduler.recover({"query": broken}), [])
        repeated = self.scheduler.submit("broken", "query", {}, broken, retry=True)
        with self.assertRaises(RuntimeError):
            repeated.result(2)
        status = self.scheduler.status("broken")["jobs"][0]
        self.assertEqual(status["attempts"], 3)
        self.assertEqual(status["failures"], 3)

    def test_restart_recovers_orphan_using_saved_payload(self):
        # Create a saved job, then replace only our synthetic test row with a
        # deliberately dead owner. This is a crash simulation, not production editing.
        self.scheduler.submit("orphan", "query", {"x": 9}, lambda value: value).result(2)
        with self.scheduler._db(write=True) as db:
            db.execute("UPDATE job SET status='running',owner='dead',owner_pid=999999999,owner_start='0',result=NULL WHERE run_id='orphan'")
        recovered = self.scheduler.recover({"query": lambda value: {"restored": value["x"]}})
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]["future"].result(2), {"restored": 9})
        row = self.scheduler.status("orphan")["jobs"][0]
        self.assertEqual(row["attempts"], 2)
        self.assertEqual(row["failures"], 1)

    def test_live_foreign_owner_is_not_recovered(self):
        self.scheduler.submit("owned", "query", {}, lambda value: None).result(2)
        with self.scheduler._db(write=True) as db:
            db.execute("UPDATE job SET status='running' WHERE run_id='owned'")
        self.assertEqual(self.scheduler.recover({"query": lambda value: self.fail("Duplicated live worker")}), [])

    def test_queue_quota_does_not_block_other_lane(self):
        entered, release = self.event(), self.event()
        def block(value):
            entered.set()
            release.wait(3)
        active = self.scheduler.submit("first", "query", {}, block, lane="bulk")
        self.assertTrue(entered.wait(2))
        for index in range(jobs.LANES["bulk"]["pending"] - 1):
            self.scheduler.submit("queued" + str(index), "query", {}, lambda value: None, lane="bulk")
        with self.assertRaises(QueueFull):
            self.scheduler.submit("overflow", "query", {}, lambda value: None, lane="bulk")
        self.assertEqual(self.scheduler.submit("fresh", "query", {}, lambda value: "ready").result(1), "ready")
        release.set()
        active.result(2)

    def test_query_can_wait_for_separate_dossier_queue_without_deadlock(self):
        def worker(value):
            return self.scheduler.submit("child", "dossiers", {"x": 1}, lambda data: data["x"]).result(1)
        self.assertEqual(self.scheduler.submit("parent", "query", {}, worker, lane="bulk").result(2), 1)

    def test_snapshot_context_is_copied_for_each_io_task(self):
        marker = contextvars.ContextVar("test_marker", default="none")
        def worker(value):
            marker.set("run")
            pool = jobs.get_pool(kind="io")
            def nested(number):
                initial = marker.get()
                marker.set(str(number))
                return initial, jobs.current_run_id()
            futures = [pool.submit(nested, i) for i in range(6)]
            return [future.result(2) for future in futures]
        result = self.scheduler.submit("context", "dossiers", {}, worker).result(3)
        self.assertEqual(result, [("run", "context")] * 6)

    def test_second_scheduler_observes_same_running_job_without_duplicate_execution(self):
        entered, release = self.event(), self.event()
        calls = []
        def worker(payload):
            calls.append(payload)
            entered.set()
            release.wait(2)
            return "original"
        first = self.scheduler.submit("shared", "query", {"x": 1}, worker)
        self.assertTrue(entered.wait(2))
        observer = Scheduler(self.temp.name)
        try:
            second = observer.submit("shared", "query", {"x": 1}, lambda value: self.fail("Duplicate worker"))
            release.set()
            self.assertEqual(first.result(2), "original")
            self.assertEqual(second.result(2), "original")
            self.assertEqual(len(calls), 1)
        finally:
            observer.shutdown()

    def test_scheduler_uses_own_database_only(self):
        self.scheduler.submit("isolated", "query", {}, lambda value: None).result(2)
        self.assertTrue((Path(self.temp.name) / "jobs.sqlite").exists())
        self.assertFalse((Path(self.temp.name) / "radar.sqlite3").exists())

    def test_controlled_shutdown_preserves_queued_work_for_new_scheduler(self):
        entered, release = self.event(), self.event()
        def active(value):
            entered.set()
            release.wait(2)
        first = self.scheduler.submit("live", "query", {}, active, lane="bulk")
        self.assertTrue(entered.wait(2))
        self.scheduler.submit("saved", "query", {"x": 3}, lambda value: value, lane="bulk")
        self.scheduler.shutdown(wait=False)
        self.assertEqual(self.scheduler.status("saved")["state"], "paused")
        release.set()
        first.result(2)
        other = Scheduler(self.temp.name)
        try:
            restored = other.recover({"query": lambda value: value["x"]})
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0]["future"].result(2), 3)
        finally:
            other.shutdown()


if __name__ == "__main__":
    unittest.main()
