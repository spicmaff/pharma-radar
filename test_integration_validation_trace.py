"""Independent extension tampering and replay-veto controls; no live/model I/O."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import decision_audit
import decision_hub as hub
from quality_check import digest
import test_release_quantitative_v56 as replay_support
import test_release_trace_v56 as trace_support


class IntegrationTraceControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline_trace = staticmethod(trace_support.frozen_trace(trace_support.BASELINE))
        cls.inline_trace = staticmethod(trace_support.frozen_trace(trace_support.INLINE_RELEASE))
        cls.harness = replay_support.ReleaseQuantitativeReplay()
        cls.harness.setUp()
        cls.addClassCleanup(cls.harness.doCleanups)
        run_id, card, _ = cls.harness.replay("NCT02032823", "Olaparib")
        cls.saved = cls.harness.data / "decisions-v5" / run_id / (card["key"] + ".json")
        cls.saved_bytes = cls.saved.read_bytes()
        cls.raw = json.loads(cls.saved_bytes)

    def fresh(self):
        return deepcopy(self.raw)

    def old_inline(self):
        return trace_support.ReleaseTraceCompatibility.old_inline(self)

    def tearDown(self):
        self.assertEqual(self.saved.read_bytes(), self.saved_bytes)

    def test_every_extension_is_outside_actual_baseline_and_bound(self):
        card = self.fresh()
        # Optional extension fields use visibly synthetic integrity-only values.
        # This test does not claim that optional scientific tools executed.
        for key in trace_support.ALL_RESEARCH_KEYS:
            card.setdefault(key, {"schema": "integrity-test-only/1"})
        hub.seal_research_trace(card)
        self.assertEqual(card["trace"], self.baseline_trace(card))
        ids = {n["id"] for n in card["trace"]["nodes"]}
        self.assertFalse(ids.intersection(trace_support.ALL_RESEARCH_KEYS))
        expected = [{"id": k, "hash": digest(card[k])} for k in trace_support.ALL_RESEARCH_KEYS]
        self.assertEqual(card["research_trace"]["nodes"], expected)
        self.assertEqual(card["evidence"][trace_support.BINDING]["nodes"], expected)
        self.assertEqual(card["research_trace"]["core_hash"], card["trace"]["hash"])

    def test_each_extension_change_or_removal_is_rejected_before_sealing(self):
        original = self.fresh()
        for key in trace_support.ALL_RESEARCH_KEYS:
            original.setdefault(key, {"schema": "integrity-test-only/1"})
        hub.seal_research_trace(original)
        # A negative control is informative only if its unaltered source is a
        # valid archive. Placeholder forecast inputs may not make every variant
        # fail independently of the extension mutation under test.
        self.assertEqual(decision_audit.replay(original),original)
        for key in trace_support.ALL_RESEARCH_KEYS:
            for operation in ("replace", "remove"):
                with self.subTest(field=key, operation=operation):
                    card = deepcopy(original)
                    if operation == "remove":
                        card.pop(key)
                    else:
                        card[key] = {"untrusted": "changed after archive seal"}
                    before = deepcopy(card)
                    with patch.object(hub, "seal_research_trace",
                                      side_effect=AssertionError("must verify before resealing")):
                        with self.assertRaises(ValueError):
                            decision_audit.replay(card)
                    self.assertEqual(card, before)

    def test_new_fields_cannot_be_smuggled_into_frozen_inline_archive(self):
        original = self.old_inline()
        self.assertEqual(decision_audit.replay(original), original)
        for key in trace_support.INTEGRATION_KEYS:
            with self.subTest(field=key):
                card = deepcopy(original)
                card[key] = {"untrusted": "not hashed by historical algorithm"}
                self.assertEqual(card["trace"], self.inline_trace(card))
                self.assertEqual(hub.trace(card), card["trace"])
                with self.assertRaises(ValueError):
                    decision_audit.replay(card)

    def test_unified_snapshot_veto_survives_optimistic_mcda_replay(self):
        card = self.fresh()
        # Isolate unified veto from the separate commercial overlay. The
        # deliberately constructed fixture is fully sealed before replay.
        card.pop("commercial", None)
        card["context"].pop("has_control", None)
        card["policy"]["method"] = "MCDA-v2"
        card["unified_decision"] = {
            "schema": "unified-decision/1",
            "routes": [
                {"route": "license_import", "status": "blocked"},
                {"route": "local_production", "status": "unresolved"},
                {"route": "co_development", "status": "redesign_scenario"}],
            "recommendation": {"text": "Test snapshot: unresolved restrictions prohibit promotion."}}
        hub.seal_research_trace(card)
        before = deepcopy(card)
        optimistic = deepcopy(card["policy"])
        optimistic.update(method="MCDA-v2.1", leader="license_import",
                          eligible_routes=["license_import", "local_production", "co_development"])
        optimistic.pop("unified_constraints", None)
        optimistic.pop("commercial_decision", None)
        optimistic["implementation"]["allowed"] = True
        optimistic["disagreement"]["robust"] = True
        optimistic["scenarios"] = [
            {"id": route, "robust": True, "admission": {"ready_for_review": True}}
            for route in optimistic["eligible_routes"]]
        cached_before = deepcopy(optimistic)
        with patch.object(decision_audit, "_cached", return_value=optimistic), \
             patch("unified_decision.finalize_card", side_effect=AssertionError("no recomputation")):
            replayed = decision_audit.replay(card)
        self.assertEqual(card, before)
        self.assertEqual(optimistic, cached_before)
        self.assertIsNone(replayed["policy"]["leader"])
        self.assertEqual(replayed["policy"]["eligible_routes"], [])
        self.assertFalse(replayed["policy"]["disagreement"]["robust"])
        self.assertFalse(replayed["policy"]["implementation"]["allowed"])
        self.assertTrue(all(not r["robust"] and not r["admission"]["ready_for_review"]
                            for r in replayed["policy"]["scenarios"]))
        self.assertEqual(replayed["policy"]["unified_constraints"]["decision_sha256"],
                         digest(before["unified_decision"]))
        self.assertEqual(replayed["unified_decision"], before["unified_decision"])
        self.assertEqual(replayed["research_trace"]["nodes"], before["research_trace"]["nodes"])
        self.assertEqual(replayed["trace"], self.baseline_trace(replayed))
        self.assertEqual(decision_audit.replay(replayed), replayed)

    def test_forged_extension_and_spoofed_policy_view_do_not_bypass_integrity(self):
        card = self.fresh()
        card["unified_decision"]["tampered"] = True
        # Recomputing only the untrusted supplement cannot repair its binding.
        card["research_trace"] = hub.research_trace(card)
        card["policy_view"] = {"source_hash": "0" * 64}
        with patch.object(hub, "seal_research_trace",
                          side_effect=AssertionError("must not repair archived evidence")):
            with self.assertRaises(ValueError):
                decision_audit.replay(card)


class CurrentForecastExtensionControls(unittest.TestCase):
    """Current source replay independent of Git; frozen-oracle tests stay above."""
    @classmethod
    def setUpClass(cls):
        cls.harness = replay_support.ReleaseQuantitativeReplay()
        cls.harness.setUp()
        cls.addClassCleanup(cls.harness.doCleanups)
        _, cls.original, _ = cls.harness.replay("NCT02032823", "Olaparib")

    def test_explicit_extension_contract_is_additive_and_ordered(self):
        import test_integration_rollback as rollback_support
        self.assertEqual(trace_support.ALL_RESEARCH_KEYS,tuple(hub.RESEARCH_TRACE_FIELDS))
        self.assertEqual(rollback_support.gate.EXTENSIONS,trace_support.ALL_RESEARCH_KEYS)
        self.assertEqual(trace_support.INTEGRATION_KEYS[-3:],
                         ("publication_reading_context","decision_forecast","decision_forecast_inputs"))

    def test_current_forecast_inputs_replay_then_each_new_extension_tamper_fails(self):
        card=deepcopy(self.original)
        # No publication acquisition occurred in this registry-only fixture.
        card.setdefault("publication_reading_context",{"schema":"integrity-test-only/1"})
        self.assertIn("decision_forecast",card)
        self.assertIn("decision_forecast_inputs",card)
        hub.seal_research_trace(card)
        self.assertEqual(decision_audit.replay(card),card)
        for key in ("publication_reading_context","decision_forecast","decision_forecast_inputs"):
            for operation in ("replace","remove"):
                with self.subTest(field=key,operation=operation):
                    bad=deepcopy(card)
                    if operation=="remove":bad.pop(key)
                    else:bad[key]={"untrusted":"changed after seal"}
                    before=deepcopy(bad)
                    with patch.object(hub,"seal_research_trace",side_effect=AssertionError("verify before reseal")):
                        with self.assertRaises(ValueError):decision_audit.replay(bad)
                    self.assertEqual(bad,before)


if __name__ == "__main__":
    unittest.main()
