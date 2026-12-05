"""Trace compatibility against actual frozen Git revisions, using public registry replay.

The archived oracle functions are extracted as AST without importing old runtime
modules or touching their data. Negative controls deliberately alter copied cards.
"""
import ast
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import unittest

import decision_audit
import decision_hub as hub
from dossier_evidence import gates
from quality_check import digest
import test_release_quantitative_v56 as replay_support

BASELINE = "af926cf92077387dbca8ecbe4cc669ad58de73e5"
INLINE_RELEASE = "0a04a3091dffc16a706f3eb12ac65faa33cf5552"
RESEARCH_KEYS = ("quantitative_analysis", "research_plan")
# Explicit audit contract, separate from the implementation field constant.
INTEGRATION_KEYS = ("clinical_intelligence", "commercial", "unified_decision",
                    "science_runtime", "scientific_tool_results", "observation_inventory",
                    "orchestra", "normalization", "semantic_scope", "integration_research",
                    "semantic_candidate_scope", "publication_evidence", "regulatory_evidence", "lab_runtime", "agent_research",
                    "publication_reading_context", "decision_forecast", "decision_forecast_inputs")
ALL_RESEARCH_KEYS = RESEARCH_KEYS + INTEGRATION_KEYS
BINDING = "research_trace_binding"


def frozen_trace(revision):
    root = Path(__file__).parent
    source = subprocess.check_output(
        ["git", "-C", str(root), "show", revision + ":decision_hub.py"], text=True)
    parsed = ast.parse(source)
    definition = next(node for node in parsed.body
                      if isinstance(node, ast.FunctionDef) and node.name == "trace")
    namespace = {"digest": digest}
    exec(compile(ast.Module(body=[definition], type_ignores=[]),
                 revision + ":decision_hub.py:trace", "exec"), namespace)
    return namespace["trace"]


class ReleaseTraceCompatibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline_trace = staticmethod(frozen_trace(BASELINE))
        cls.inline_trace = staticmethod(frozen_trace(INLINE_RELEASE))
        cls.harness = replay_support.ReleaseQuantitativeReplay()
        cls.harness.setUp()
        cls.addClassCleanup(cls.harness.doCleanups)
        cls.run_id, cls.card, _ = cls.harness.replay("NCT02032823", "Olaparib")
        cls.saved = cls.harness.data / "decisions-v5" / cls.run_id / (cls.card["key"] + ".json")
        cls.saved_bytes = cls.saved.read_bytes()
        cls.raw = json.loads(cls.saved_bytes)

    def fresh(self):
        return deepcopy(self.raw)

    def old_inline(self, version="v5.6"):
        card = self.fresh()
        # Reconstruct the historical field format, not a purported historical
        # clinical result. New integration fields never existed in that format.
        for key in INTEGRATION_KEYS:
            card.pop(key, None)
        self.assertFalse(set(INTEGRATION_KEYS).intersection(card),
                         "Historical inline fixture may not retain later extension fields")
        for key in ("commercial_decision", "unified_constraints"):
            card["policy"].pop(key, None)
        for key in ("commercial_next_step", "unified_next_step"):
            card["triage"].pop(key, None)
        card.pop("research_trace", None)
        card["evidence"].pop(BINDING, None)
        card["policy"]["evidence_hash"] = digest(card["evidence"])
        card["version"] = version
        card["trace"] = self.inline_trace(card)
        return card

    def test_bound_v1_archive_is_verified_without_resigning_or_admitting_unbound_nodes(self):
        card=self.fresh()
        schema="decision-research-trace/1"
        card["evidence"][BINDING]["schema"]=schema
        card["policy"]["evidence_hash"]=digest(card["evidence"])
        card["trace"]=hub.trace(card)
        card["research_trace"]=hub.research_trace(card,schema=schema)
        before=deepcopy(card)
        self.assertEqual(decision_audit.replay(card),before)
        self.assertEqual(card,before)
        for field in ("agent_research","lab_runtime"):
            changed=deepcopy(card)
            changed[field]={"unbound_replacement":True}
            with self.assertRaises(ValueError):
                decision_audit.replay(changed)

    def test_new_saved_core_equals_actual_baseline_algorithm(self):
        card = self.fresh()
        self.assertEqual(self.baseline_trace(card), card["trace"])
        self.assertEqual(set(hub.RESEARCH_TRACE_FIELDS), set(ALL_RESEARCH_KEYS))
        self.assertFalse(set(ALL_RESEARCH_KEYS) & {node["id"] for node in card["trace"]["nodes"]})
        extension = card["research_trace"]
        self.assertEqual(extension["schema"], "decision-research-trace/2")
        self.assertEqual(extension["core_hash"], card["trace"]["hash"])
        self.assertEqual({node["id"] for node in extension["nodes"]},
                         {key for key in ALL_RESEARCH_KEYS if key in card})
        self.assertEqual(card["evidence"][BINDING]["nodes"], extension["nodes"])
        self.assertEqual(card["policy"]["evidence_hash"], digest(card["evidence"]))
        self.assertEqual(decision_audit.replay(card), card)
        self.assertEqual(self.saved.read_bytes(), self.saved_bytes)

    def test_numeric_plan_core_and_extension_tampering_is_rejected(self):
        controls = (
            lambda a: a["quantitative_analysis"]["clinical"]["risks"][0].update(affected=80),
            lambda a: a["research_plan"].update(status="tampered"),
            lambda a: a["clinical"][0]["metrics"].update(comparator=False),
            lambda a: a["trace"].update(hash="0" * 64),
            lambda a: a["research_trace"].update(core_hash="0" * 64),
            lambda a: a["research_trace"]["nodes"][0].update(hash="0" * 64),
            lambda a: a["research_trace"]["edges"].append(["strategy", "quantitative_analysis"]),
            lambda a: a["research_trace"].update(schema="unrecognized"),
            lambda a: a["evidence"][BINDING]["nodes"][0].update(hash="0" * 64),
            lambda a: a["policy"].update(evidence_hash="0" * 64),
        )
        for index, mutate in enumerate(controls):
            with self.subTest(control=index):
                card = self.fresh()
                mutate(card)
                with self.assertRaises(ValueError):
                    decision_audit.replay(card)

    def test_stripping_and_downgrade_are_rejected(self):
        controls = (
            lambda a: a.pop("research_trace"),
            lambda a: a["evidence"].pop(BINDING),
            lambda a: [a.pop("research_trace"), a["evidence"].pop(BINDING)],
            lambda a: [a.pop(k) for k in RESEARCH_KEYS],
            lambda a: [a.pop("research_trace"), a["evidence"].pop(BINDING),
                       *[a.pop(k) for k in RESEARCH_KEYS]],
            lambda a: [a.pop("research_trace"), a.update(version="v5.5-context.2")],
            lambda a: a.pop("trace"),
            lambda a: a.pop("policy"),
            lambda a: a.update(research_trace=None),
            lambda a: [a["quantitative_analysis"].update(tampered=True),
                       a.update(policy_view={"source_hash": "fake"})],
        )
        for index, mutate in enumerate(controls):
            with self.subTest(control=index):
                card = self.fresh()
                mutate(card)
                with self.assertRaises(ValueError):
                    decision_audit.replay(card)

    def test_old_inline_versions_are_read_without_migration(self):
        for version in ("v5.6-depth.1", "v5.6"):
            with self.subTest(version=version):
                card = self.old_inline(version)
                before = deepcopy(card)
                self.assertEqual(decision_audit.replay(card), before)
                self.assertEqual(card, before)
                self.assertEqual(hub.trace(card), self.inline_trace(card))
                self.assertNotIn("research_trace", card)
                for key in RESEARCH_KEYS:
                    corrupt = deepcopy(card)
                    corrupt[key]["tampered"] = True
                    with self.assertRaises(ValueError):
                        decision_audit.replay(corrupt)

    def test_policy_replay_rebinds_extension_without_mutating_source(self):
        card = self.fresh()
        card["context"].pop("has_control", None)
        card["policy"]["method"] = "MCDA-v2"
        hub.seal_research_trace(card)
        before = deepcopy(card)
        replayed = decision_audit.replay(card)
        self.assertEqual(card, before)
        self.assertIn("policy_view", replayed)
        self.assertNotEqual(replayed["trace"]["hash"], before["trace"]["hash"])
        self.assertEqual(replayed["trace"], self.baseline_trace(replayed))
        self.assertEqual(replayed["research_trace"]["core_hash"], replayed["trace"]["hash"])
        self.assertEqual(replayed["research_trace"]["nodes"], before["research_trace"]["nodes"])
        self.assertEqual(replayed["policy"]["evidence_hash"], digest(replayed["evidence"]))
        expected_policy = decision_audit.evaluate(before["metrics"], replayed["context"])
        from commercial_bridge import apply_to_policy
        from unified_decision import _apply_policy
        if before.get("commercial"):
            expected_policy = apply_to_policy(expected_policy, before["commercial"])
        expected = {"policy": expected_policy, "triage": deepcopy(before["triage"])}
        if before.get("unified_decision"):
            _apply_policy(expected, before["unified_decision"])
        self.assertEqual({key:value for key,value in replayed["policy"].items()
                          if key != "evidence_hash"}, expected["policy"])
        self.assertEqual(replayed["triage"], expected["triage"])
        self.assertFalse(replayed["policy"]["implementation"]["allowed"])
        self.assertEqual(decision_audit.replay(replayed), replayed)
        replayed["quantitative_analysis"]["clinical"]["risks"][0]["affected"] += 1
        with self.assertRaises(ValueError):
            decision_audit.replay(replayed)

    def test_old_inline_policy_replay_keeps_valid_inline_contract(self):
        card = self.old_inline("v5.6-depth.1")
        card["context"].pop("has_control", None)
        card["policy"]["method"] = "MCDA-v2"
        card["trace"] = self.inline_trace(card)
        before = deepcopy(card)
        replayed = decision_audit.replay(card)
        self.assertEqual(card, before)
        self.assertIn("policy_view", replayed)
        self.assertNotIn("research_trace", replayed)
        self.assertEqual(replayed["trace"], self.inline_trace(replayed))
        self.assertEqual(decision_audit.replay(replayed), replayed)
        replayed["research_plan"]["status"] = "tampered"
        with self.assertRaises(ValueError):
            decision_audit.replay(replayed)

    def test_binding_changes_no_claim_gate_or_strategy_score(self):
        card = self.old_inline()
        before = deepcopy(card)
        hub.seal_research_trace(card)
        self.assertEqual(card["evidence"]["claims"], before["evidence"]["claims"])
        self.assertEqual(gates(card["evidence"]), gates(before["evidence"]))
        for key in ("metrics", "scenarios", "leader", "implementation", "evidence_gates"):
            self.assertEqual(card["policy"][key], before["policy"][key])
        self.assertEqual(card["trace"], self.baseline_trace(card))
        self.assertEqual(card["policy"]["evidence_hash"], digest(card["evidence"]))

    def test_old_core_archive_remains_readable(self):
        card = self.old_inline("v5.5-context.2")
        for key in RESEARCH_KEYS:
            card.pop(key)
        card["trace"] = self.baseline_trace(card)
        self.assertEqual(decision_audit.replay(card), card)
        self.assertNotIn("research_trace", card)


if __name__ == "__main__":
    unittest.main()
