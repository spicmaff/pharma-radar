from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
import unittest

import science_runtime as runtime


class DossierSingleFlight(unittest.TestCase):
    def setUp(self):
        runtime.clear_cache()
        self.addCleanup(runtime.clear_cache)

    def test_identical_work_is_reused_and_result_objects_are_independent(self):
        started, release = Event(), Event()
        calls = []
        def replay(card, *, recompute):
            calls.append(card)
            started.set()
            self.assertTrue(release.wait(5))
            return {"valid": True, "errors": []}
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(runtime._verified_replay, "A", {}, replay)
            self.assertTrue(started.wait(5))
            second = pool.submit(runtime._verified_replay, "A", {}, replay)
            release.set()
            a, b = first.result(), second.result()
        self.assertEqual(len(calls), 1)
        self.assertEqual((a[1], b[1]), (False, True))
        a[0]["errors"].append("test")
        self.assertEqual(b[0]["errors"], [])

    def test_distinct_inputs_execute_concurrently_and_failed_work_can_retry(self):
        barrier = Barrier(2)
        def replay(card, *, recompute):
            barrier.wait(5)
            return {"value": card}
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(runtime._verified_replay, "A", "a", replay)
            second = pool.submit(runtime._verified_replay, "B", "b", replay)
            self.assertEqual((first.result()[0]["value"],second.result()[0]["value"]), ("a","b"))
        def fail(card, *, recompute):
            raise ValueError("invalid fixture")
        with self.assertRaisesRegex(ValueError, "invalid fixture"):
            runtime._verified_replay("F", None, fail)
        self.assertEqual(runtime._verified_replay("F", {}, lambda *a, **kw: {"valid": True}), ({"valid": True},False))

    def test_reset_does_not_reinsert_pre_reset_value(self):
        started, release = Event(), Event()
        def old(card, *, recompute):
            started.set()
            self.assertTrue(release.wait(5))
            return {"revision": "old"}
        def new(card, *, recompute):
            return {"revision": "new"}
        with ThreadPoolExecutor(1) as pool:
            previous = pool.submit(runtime._verified_replay, "A", {}, old)
            self.assertTrue(started.wait(5))
            runtime.clear_cache()
            self.assertEqual(runtime._verified_replay("A", {}, new), ({"revision":"new"},False))
            release.set()
            self.assertEqual(previous.result(), ({"revision":"old"},False))
        self.assertEqual(runtime._verified_replay("A", {}, new), ({"revision":"new"},True))
