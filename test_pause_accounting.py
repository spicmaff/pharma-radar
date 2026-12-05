"""Interleavings of local worker submissions, control commands and recovery."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

import run_core as k
import store
from test_run_core import ASSET, BASE, packet


class PauseAccountingTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(store, "DATA", Path(temp)))
        store.init()
        with store.db(True) as conn:
            conn.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)", (ASSET, "Test", "{}"))
        self.rid = k.create(BASE, packet())["id"]
        self.lease = k.claim_next(self.rid, "worker")
        self.token = self.lease["lease_token"]
        self.assertTrue(k.start_work(self.rid, self.token))
        self.artifact = k.execute_lease(self.rid, self.token)

    def assert_books(self, state, *, spent, reserved):
        b = state["budget"]
        self.assertEqual((b["spent"], b["reserved"]), (spent, reserved))
        self.assertEqual(spent + reserved + b["available"] + b["audit_reserve"], b["cap"])
        with store.db() as conn:
            rows = conn.execute("SELECT state,cost FROM rk_attempt").fetchall()
        self.assertEqual(sum(cost for status,cost in rows if status in ("running", "leased")), reserved)
        self.assertEqual(sum(cost for status,cost in rows if status in ("spent", "interrupted")), spent)

    def test_pause_through_lease_expiry_restart_submissions_and_resume_replay(self):
        paused = k.pause(self.rid)
        later = (k.stamp(self.lease["expires"]) + timedelta(hours=1)).isoformat()
        with patch.object(k, "now", return_value=later):
            self.assert_books(k.advance(self.rid), spent=0, reserved=1)
            self.assertFalse(k.start_work(self.rid, self.token))
            self.assertIsNone(k.claim_next(self.rid, "other"))
            with self.assertRaises(store.Conflict):
                k.execute_lease(self.rid, self.token)
            with ThreadPoolExecutor(4) as pool:
                receipts = list(pool.map(lambda _: k.submit(self.rid, self.token, self.artifact), range(4)))
            self.assertTrue(all(r["deferred"] and not r["accepted"] for r in receipts))
            self.assertEqual(sum(not r["repeat"] for r in receipts), 1)
            self.assertEqual(k.submit(self.rid, self.token, {})["reason"], "conflicting_submission")
            held = k.status(self.rid)
            self.assertEqual(paused["budget"], held["budget"])
            self.assertEqual(paused["tasks"], held["tasks"])
            k.init()
            with ThreadPoolExecutor(4) as pool:
                states = list(pool.map(lambda _: k.resume(self.rid, "same-resume"), range(4)))
            self.assertEqual(len({s["version"] for s in states}), 1)
            self.assert_books(states[0], spent=1, reserved=0)
            self.assertEqual(k.submit(self.rid, self.token, self.artifact), {"accepted": True, "repeat": True})
            self.assertEqual(next(t for t in states[0]["tasks"] if t["domain"] == "identity")["result"], self.artifact)
            self.assertEqual([e["kind"] for e in states[0]["events"]].count("accepted"), 1)

    def test_unsubmitted_running_lease_resumes_with_remaining_time(self):
        k.pause(self.rid)
        later = (k.stamp(self.lease["expires"]) + timedelta(hours=1)).isoformat()
        with patch.object(k, "now", return_value=later):
            resumed = k.resume(self.rid)
            self.assert_books(resumed, spent=0, reserved=1)
            self.assertEqual(k.execute_lease(self.rid, self.token), self.artifact)
            self.assertTrue(k.submit(self.rid, self.token, self.artifact)["accepted"])

    def test_held_bad_result_verified_on_resume(self):
        k.pause(self.rid)
        self.assertTrue(k.submit(self.rid, self.token, {"invalid": True})["deferred"])
        self.assert_books(k.status(self.rid), spent=0, reserved=1)
        resumed = k.resume(self.rid)
        self.assert_books(resumed, spent=1, reserved=0)
        rejected = next(t for t in resumed["tasks"] if t["domain"] == "identity")
        self.assertEqual((rejected["status"], rejected["reason"], rejected["result"]),
                         ("proposed", "verification_failed", None))
        self.assertEqual(k.submit(self.rid, self.token, self.artifact)["reason"], "stale_lease")

    def test_held_result_cancelled_without_publication(self):
        k.pause(self.rid)
        k.submit(self.rid, self.token, self.artifact)
        cancelled = k.cancel(self.rid, "stop")
        self.assert_books(cancelled, spent=1, reserved=0)
        self.assertEqual(cancelled["result"]["stop_reason"], "cancelled")
        self.assertEqual(k.resume(self.rid)["status"], "cancelled")
        self.assertEqual(k.submit(self.rid, self.token, self.artifact)["reason"], "stale_lease")
        self.assertNotIn("accepted", [e["kind"] for e in cancelled["events"]])

    def test_held_result_deadline_releases_once(self):
        paused = k.pause(self.rid)
        k.submit(self.rid, self.token, self.artifact)
        with patch.object(k, "now", return_value=paused["budget"]["deadline"]):
            closed = k.resume(self.rid)
            self.assertEqual(closed["status"], "deadline")
            self.assert_books(closed, spent=1, reserved=0)
            self.assertEqual(k.submit(self.rid, self.token, self.artifact)["reason"], "stale_lease")

    def test_submission_racing_resume_charges_once(self):
        k.pause(self.rid)
        barrier = Barrier(2)
        def race(action):
            barrier.wait(timeout=5)
            return action()
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(race, action) for action in
                       (lambda: k.resume(self.rid), lambda: k.submit(self.rid, self.token, self.artifact))]
            for future in futures:
                future.result(timeout=10)
        final = k.status(self.rid)
        self.assert_books(final, spent=1, reserved=0)
        self.assertEqual([e["kind"] for e in final["events"]].count("accepted"), 1)
