"""Offline operational-receipt fault tests; all inputs are synthetic fixtures.

These tests exercise the real operators and controller without a model, source
acquisition, production data or scientific-validation claims.
"""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import decision_lab
import lab_capabilities as lab
from pharma_orchestra.contracts import digest
from pharma_orchestra.engine import Orchestra
from pharma_orchestra.method_receipts import verified_execution
from pharma_orchestra.tools import default_registry


BASIS = {"status": "assumption", "owner": "synthetic_receipt_test",
         "reason": "Explicit synthetic test, not a medical or market observation."}


class MethodReceiptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.card = dict(key="synthetic_receipt_card", name="SYNTHETIC RECEIPT CANDIDATE",
                         evidence={"as_of": "2026-12-04"}, ncts=[], conditions=["SYNTHETIC"])

    def packet(self, method="M19", inputs=None):
        values = deepcopy(decision_lab.METHODS[method]["example"] if inputs is None else inputs)
        return lab.make_request(self.card, method, values, BASIS)

    def engine(self, packets, required_packets=None, domain="economics"):
        registry = lab.register_lab_tools(default_registry(), self.card, packets)
        required = list(packets.values()) if required_packets is None else required_packets
        methods = sorted({p["method_id"] for p in required})
        request = dict(question="Synthetic operational receipt test", candidate=self.card["name"],
                       scope={"as_of": "2026-12-04", "lab_binding": lab.binding(self.card),
                              "lab_required_methods": methods,
                              "lab_required_packets": [dict(method_id=p["method_id"], packet_sha256=digest(p))
                                                       for p in required]},
                       required_domains=[domain], mode="DEEP", classification="private")
        engine = Orchestra(Path(self.tmp.name) / ("run_"+str(len(list(Path(self.tmp.name).iterdir())))),
                           registry=registry)
        run_id = engine.create(request)["run_id"]
        state = engine.store.load(run_id)
        state["phase"] = "research"
        return engine, state

    def execute(self, engine, state, packet_id, method="M19", domain="economics"):
        engine._execute(state, dict(tool="lab."+method.lower().replace("-", "_"),
                                   arguments={"request_id": packet_id}, domain=domain,
                                   reason="Synthetic bound operator execution"))

    def test_four_real_calculations_are_progress_but_never_clinical_evidence(self):
        methods = ["M16", "M18", "M19", "M20"]
        packets = {key: self.packet(key) for key in methods}
        engine, state = self.engine(packets)
        for key in methods:
            state["no_progress"] = 3
            self.execute(engine, state, key, key)
            with self.subTest(method=key):
                self.assertEqual(state["actions"][-1]["status"], "ok")
                self.assertEqual(state["no_progress"], 0)
                self.assertEqual(state["phase"], "review")
                self.assertEqual(state["sources"], {})
                self.assertEqual(state["calculations"], [])
                self.assertEqual(state["gaps"]["economics"]["status"], "open")
        self.assertEqual(len(state["method_executions"]), 4)
        self.assertTrue(all(r["scientific_evidence"] is False for r in state["method_executions"]))
        coverage = engine._method_coverage(state)
        self.assertEqual((coverage["required_count"], coverage["fulfilled_count"], coverage["open_count"]), (4, 4, 0))
        self.assertFalse(coverage["scientific_validation"])
        self.assertEqual(state["usage"]["model_calls"], 0)
        self.assertEqual(state["usage"]["network_requests"], 0)

    def test_repeated_packet_does_not_create_new_progress(self):
        packet = self.packet()
        engine, state = self.engine({"p1": packet, "same_packet_alias": deepcopy(packet)})
        self.execute(engine, state, "p1")
        first_id = state["method_executions"][0]["id"]
        self.execute(engine, state, "same_packet_alias")
        self.assertEqual(len(state["method_executions"]), 1)
        self.assertEqual(state["method_executions"][0]["id"], first_id)
        self.assertEqual(state["no_progress"], 1)
        self.assertEqual(engine._method_coverage(state)["required_count"], 1)
        self.assertEqual(engine._method_coverage(state)["fulfilled_count"], 1)

    def test_foreign_scope_rejects_replayed_receipt(self):
        engine, state = self.engine({"p1": self.packet()})
        self.execute(engine, state, "p1")
        saved = state["method_executions"][0]
        result = engine.store.read_artifact(saved["artifact_hash"])
        foreign = deepcopy(state["request"])
        foreign["scope"]["lab_binding"]["asset"] = "another_dossier"
        self.assertIsNone(verified_execution(foreign, "lab.m19", result, saved["artifact_hash"], "economics"))
        changed = deepcopy(state)
        changed["request"] = foreign
        self.assertEqual(engine._method_coverage(changed)["open_count"], 1)

    def test_altered_result_with_fresh_hash_does_not_close_obligation(self):
        engine, state = self.engine({"p1": self.packet()})
        self.execute(engine, state, "p1")
        saved = deepcopy(state["method_executions"][0])
        forged = deepcopy(engine.store.read_artifact(saved["artifact_hash"]))
        forged["data"]["result"]["forged_result_claim"] = "not produced by this operator"
        forged["data"]["result_sha256"] = lab.digest(forged["data"]["result"])
        forged_hash = engine.store.artifact(forged, "synthetic_forged_receipt")
        self.assertIsNone(verified_execution(state["request"], "lab.m19", forged, forged_hash, "economics"))
        saved.update(artifact_hash=forged_hash, result_sha256=forged["data"]["result_sha256"])
        state["method_executions"] = [saved]
        self.assertEqual(engine._method_coverage(state)["fulfilled_count"], 0)
        self.assertEqual(engine._method_coverage(state)["open_count"], 1)

    def test_other_valid_packet_is_not_the_requested_scenario(self):
        p1 = self.packet()
        changed = deepcopy(p1["inputs"])
        changed["utilities"]["A"][0] += 1
        p2 = self.packet(inputs=changed)
        engine, state = self.engine({"p1": p1, "p2": p2}, required_packets=[p2])
        self.execute(engine, state, "p1")
        self.assertEqual(len(state["method_executions"]), 1)
        coverage = engine._method_coverage(state)
        self.assertEqual((coverage["required_count"], coverage["fulfilled_count"], coverage["open_count"]), (1, 0, 1))
        self.execute(engine, state, "p2")
        self.assertEqual(engine._method_coverage(state)["fulfilled_count"], 1)

    def test_same_method_with_two_scenarios_requires_both_receipts(self):
        p1 = self.packet()
        changed = deepcopy(p1["inputs"])
        changed["utilities"]["A"][0] += 1
        p2 = self.packet(inputs=changed)
        engine, state = self.engine({"p1": p1, "p2": p2})
        self.execute(engine, state, "p1")
        first = engine._method_coverage(state)
        self.assertEqual((first["required_count"], first["fulfilled_count"], first["open_count"]), (2, 1, 1))
        self.execute(engine, state, "p2")
        final = engine._method_coverage(state)
        self.assertEqual((final["required_count"], final["fulfilled_count"], final["open_count"]), (2, 2, 0))

    def test_model_completion_cannot_replace_missing_execution(self):
        engine, state = self.engine({"p1": self.packet()})
        state["request"]["scope"]["lab_obligations"] = {"status": "completed", "open_count": 0}
        state["gaps"]["economics"]["status"] = "supported_bounded"
        engine._finish(state, "bounded_plan_satisfied", "A model claims all work completed")
        self.assertEqual(state["status"], "limited")
        self.assertEqual(state["stop_reason"], "unfulfilled_calculations")
        self.assertEqual(state["method_obligations"]["open_count"], 1)

    def test_synthesis_cannot_close_a_missing_mandatory_calculation(self):
        engine, state = self.engine({"p1": self.packet()})
        state["gaps"]["economics"]["status"] = "supported_bounded"
        engine._synthesize(state, {"conclusions": [], "limitations": []})
        self.assertEqual(state["status"], "limited")
        self.assertEqual(state["method_obligations"]["open_count"], 1)

    def test_caller_supplied_verified_status_is_ignored_without_artifact(self):
        engine, state = self.engine({"p1": self.packet()})
        state["_verified_method_executions"] = [dict(method_id="M19", packet_sha256=digest(self.packet()),
                                                     status="replay_verified_conditional")]
        self.assertEqual(engine._method_coverage(state)["open_count"], 1)

    def test_missing_receipt_artifact_reopens_calculation(self):
        engine, state = self.engine({"p1": self.packet()})
        self.execute(engine, state, "p1")
        state["method_executions"][0]["artifact_hash"] = "f"*64
        self.assertEqual(engine._method_coverage(state)["open_count"], 1)

    def test_abstention_cannot_be_promoted_by_changing_only_outer_status(self):
        inputs = dict(successes=[8], mature_totals=[10], complete=False)
        packet = self.packet("CD-01", inputs)
        engine, state = self.engine({"p1": packet}, domain="clinical")
        row = lab.execute_request(self.card, packet)
        self.assertEqual(row["status"], "abstained")
        row["status"] = "calculated"
        forged = dict(status="ok", sources=[], data=row, gaps=[], network_requests=0)
        artifact_hash = engine.store.artifact(forged, "synthetic_promoted_abstention")
        self.assertIsNone(verified_execution(state["request"], "lab.cd_01", forged, artifact_hash, "clinical"))

    def test_non_object_receipt_cannot_crash_or_satisfy_verification(self):
        engine, state = self.engine({"p1": self.packet()})
        for malformed in (None, [], "not a receipt", 1):
            with self.subTest(value=malformed):
                self.assertIsNone(verified_execution(state["request"], "lab.m19", malformed,
                                                     digest(malformed), "economics"))


if __name__ == "__main__":
    unittest.main()
