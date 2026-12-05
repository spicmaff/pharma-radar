"""Legacy commercial APIs must retain frozen scope and decision constraints.

All cases are synthetic. The old graph algorithm is a SHA-pinned function fixture from an immutable
Git commit; it works without .git. No older runtime or external source is used.
"""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import commercial_bridge as bridge
import commercial_intelligence as commercial
from commercial_examples import synthetic_case
import decision_audit
import decision_hub as hub
import decision_policy_v2 as policy
import dossier_evidence
from quality_check import digest
import review12
import science_runtime
import unified_decision

COMMERCIAL_RELEASE = "efd3f5456d2328295a3c86483daec64e9c41a1a6"
RUN = "7" * 32
KEY = "1234567890abcdef12"


def frozen_commercial_trace():
    path = Path(__file__).parent / "fixtures/commercial_compatibility/efd3f54_trace.json"
    frozen = json.loads(path.read_text())
    if (frozen["commit"], frozen["path"], frozen["name"]) != (COMMERCIAL_RELEASE, "decision_hub.py", "trace"):
        raise AssertionError("Unexpected frozen commercial trace identity")
    source = frozen["source"]
    expected = "e01be83764edfa3b9798ce36419a1436ccf97430cc4958332cdd004715a77904"
    if frozen["source_sha256"] != expected or hashlib.sha256(source.encode()).hexdigest() != expected:
        raise AssertionError("Frozen commercial trace source changed")
    parsed = ast.parse(source)
    if len(parsed.body) != 1 or not isinstance(parsed.body[0], ast.FunctionDef) or parsed.body[0].name != "trace":
        raise AssertionError("The historical oracle must contain only the trace function")
    definition = parsed.body[0]
    namespace = {"digest": digest}
    exec(compile(ast.Module(body=[definition], type_ignores=[]),
                 COMMERCIAL_RELEASE + ":decision_hub.py:trace", "exec"), namespace)
    return namespace["trace"]


def synthetic_card(*, unified=True):
    context = dict(kind="molecule", phase="PHASE3", stopped=False,
                   comparator=False, has_control=None)
    evidence = dossier_evidence.build(
        dict(key=KEY, name="Synthetic compatibility candidate"), [], {}, {}, None, "2026-12-04")
    metrics = dict.fromkeys(policy.KEYS)
    card = dict(key=KEY, name="Synthetic compatibility candidate",
                aliases=["Synthetic compatibility candidate"],
                conditions=["Synthetic specified cohort"], modality="molecule",
                inputs=[], clinical=[], roles={}, ncts=[], checks=[],
                papers=dict(papers=[], status="synthetic"),
                industry={k: dict(metrics={}) for k in ("regulatory", "rights", "production", "competition")},
                economics=dict(as_of="2026-12-04", scenarios=[], indication_cases=[]),
                triage=dict(study="", bucket="watch", combined=False, why="Synthetic",
                            title="Synthetic", confidence="Synthetic", depth=None),
                metrics=metrics, context=context, evidence=evidence,
                policy=policy.evaluate(metrics, context, evidence=evidence))
    case = synthetic_case()
    case["scope"] = bridge.scope_for_card(card)
    card["commercial"] = commercial.evaluate_case(case)
    card["policy"] = bridge.apply_to_policy(card["policy"], card["commercial"])
    if unified:
        # A dated saved constraint snapshot; these are synthetic policy controls,
        # not claims that the product has a clinically validated contract.
        snapshot = dict(schema=unified_decision.VERSION,
                        routes=[dict(route=r, status="unresolved") for r in commercial.ROUTES],
                        recommendation=dict(action_code="resolve_product_identity",
                            text="Synthetic unresolved identity prevents a strategy.", implementation_allowed=False))
        card["unified_decision"] = snapshot
        unified_decision._apply_policy(card, snapshot)
        card["version"] = hub.VERSION
        hub.seal_research_trace(card)
    return card, case


def optimistic_policy(card):
    out = deepcopy(card["policy"])
    out.pop("unified_constraints", None)
    out.pop("commercial_decision", None)
    out.update(leader="license_import", eligible_routes=["license_import"],
               text="Synthetic optimistic policy")
    out["disagreement"]["robust"] = True
    out["implementation"]["allowed"] = True
    for row in out["scenarios"]:
        row["robust"] = row["id"] == "license_import"
        row["admission"]["ready_for_review"] = row["id"] == "license_import"
    return out


class CommercialCompatibility(unittest.TestCase):
    def setUp(self):
        for boundary in ("socket.getaddrinfo", "socket.create_connection", "socket.socket.connect",
                         "semantic_models.propose", "query_engine.model"):
            guard = self.enterContext(patch(boundary, side_effect=AssertionError("Offline compatibility control")))
            self.addCleanup(guard.assert_not_called)

    def call_hub(self, card, operation, **extra):
        with patch.object(hub, "ledger", return_value=Path("/not-used")), \
             patch.object(hub, "readpath", return_value=deepcopy(card)), \
             patch.object(hub.query_engine, "read", return_value={"params": {"end": "2026-12-04"}}):
            return hub.dispatch(operation, dict(id=RUN, key=KEY, **extra))

    def assert_constrained(self, result, card):
        self.assertIsNone(result["leader"])
        self.assertFalse(result["disagreement"]["robust"])
        self.assertFalse(result["implementation"]["allowed"])
        self.assertNotIn("license_import", result["eligible_routes"])
        route = next(r for r in result["scenarios"] if r["id"] == "license_import")
        self.assertFalse(route["robust"])
        self.assertFalse(route["admission"]["ready_for_review"])
        self.assertEqual(result["unified_constraints"]["decision_sha256"],
                         digest(card["unified_decision"]))
        self.assertEqual(result["text"], card["unified_decision"]["recommendation"]["text"])

    def test_scenario_reapplies_unified_snapshot_without_mutating_sources(self):
        card, _ = synthetic_card()
        self.assertEqual(decision_audit.replay(card), card)
        original = deepcopy(card)
        optimistic = optimistic_policy(card)
        cache_before = deepcopy(optimistic)
        with patch.object(policy, "evaluate", return_value=optimistic):
            result = self.call_hub(card, "scenario", values={})
        self.assert_constrained(result, card)
        self.assertEqual(card, original)
        self.assertEqual(optimistic, cache_before)

    def test_whatif_policy_work_and_sensitivity_keep_unified_veto(self):
        card, _ = synthetic_card()
        original = deepcopy(card)
        optimistic = optimistic_policy(card)
        cache_before = deepcopy(optimistic)
        base = review12.review(card, RUN)
        with patch.object(review12, "attach", return_value=base), \
             patch.object(review12, "evaluate", return_value=optimistic), \
             patch.object(review12, "priority", wraps=review12.priority) as sensitivity:
            result = self.call_hub(card, "whatif12", values={})
        self.assert_constrained(result["policy"], card)
        self.assertIsNone(result["work"]["leader"])
        self.assertFalse(result["work"]["robust"])
        self.assert_constrained(sensitivity.call_args.args[0]["policy"], card)
        self.assertEqual(card, original)
        self.assertEqual(optimistic, cache_before)

    def test_real_mcda_scenario_keeps_the_saved_constraint_descriptor(self):
        card, _ = synthetic_card()
        result = self.call_hub(card, "scenario", values={"economics": 100})
        self.assertEqual(result["metrics"]["economics"], 100)
        self.assertEqual(result.get("unified_constraints"), card["policy"]["unified_constraints"])
        self.assertFalse(result["implementation"]["allowed"])

    def test_foreign_and_unresolved_markets_rejected_before_case_read_or_calculation(self):
        for markets in (["IT"], ["ES"], ["RU", "IT"], [], None):
            with self.subTest(markets=markets):
                card, case = synthetic_card()
                card["research_scope"] = {"query": {"semantic_query": {"retrieval": {"market_countries": markets}}}}
                self.assertFalse(science_runtime.market_scope(card)["evaluation_allowed"])
                for operation, extra in (("commercial_template", {}), ("commercial", {"case": case}),
                                         ("commercial", {})):
                    with self.subTest(operation=operation, provided=bool(extra)):
                        with patch.object(commercial, "evaluate_case", side_effect=AssertionError("Market gate too late")) as calculate:
                            with self.assertRaisesRegex(ValueError, "market_scope_not_supported"):
                                self.call_hub(card, operation, **extra)
                            calculate.assert_not_called()
                with patch.object(Path, "read_text", side_effect=AssertionError("Foreign case file was read")) as read:
                    with self.assertRaisesRegex(ValueError, "market_scope_not_supported"):
                        bridge.load_case(card, data_root=Path("/not-used"))
                    read.assert_not_called()

    def test_ru_and_pre_semantic_legacy_scope_remain_available(self):
        card, case = synthetic_card()
        original_scope = bridge.template_for_card(card)["scope"]
        self.assertEqual(original_scope["territory"], "RU")
        card["research_scope"] = {"query": {"semantic_query": {"retrieval": {"market_countries": ["RU"]}}}}
        self.assertEqual(bridge.template_for_card(card)["scope"], original_scope)
        self.assertIsNone(bridge._bound(case, card))

    def test_commercial_recalculate_preserves_existing_unified_identity_hold(self):
        card, case = synthetic_card()
        original = deepcopy(card)
        for price in (45000, 30000):
            with self.subTest(net_price_rub=price):
                result = self.call_hub(card, "commercial", case=case,
                                       changes={"inputs.net_price_rub": price})
                delta = result["comparison"]["delta"]["npv_rub"]
                self.assertGreater(delta if price > 40000 else -delta, 0)
                self.assertFalse(result["persisted"])
                self.assertIsNone(result["policy"]["leader"])
                self.assertFalse(result["policy"]["implementation"]["allowed"])
                self.assertEqual(result["policy"]["unified_constraints"], card["policy"]["unified_constraints"])
                self.assertNotIn("license_import", result["policy"]["eligible_routes"])
                route = next(r for r in result["policy"]["scenarios"] if r["id"] == "license_import")
                self.assertFalse(route["robust"])
                self.assertFalse(route["admission"]["ready_for_review"])
                self.assertEqual(result["policy"]["text"], card["unified_decision"]["recommendation"]["text"])
                self.assertEqual(card, original)

    def archived(self, *, replay=False):
        card, case = synthetic_card(unified=False)
        case["inputs"]["net_price_rub"]["value"] = 30000
        card["commercial"] = commercial.evaluate_case(case)
        card["policy"] = bridge.apply_to_policy(card["policy"], card["commercial"])
        card["version"] = "v5.5-context.2"
        if replay:
            card["context"].pop("has_control", None)
        card["trace"] = frozen_commercial_trace()(card)
        return card

    def test_original_commercial_branch_archive_remains_readable(self):
        card = self.archived()
        original = deepcopy(card)
        self.assertEqual(hub.trace(card), card["trace"])
        self.assertEqual(decision_audit.replay(card), card)
        self.assertEqual(card, original)

    def test_legacy_policy_replay_preserves_commercial_veto_and_cached_policy(self):
        card = self.archived(replay=True)
        original = deepcopy(card)
        optimistic = optimistic_policy(card)
        cache_before = deepcopy(optimistic)
        with patch.object(decision_audit, "_cached", return_value=optimistic):
            result = decision_audit.replay(card)
        self.assertIsNone(result["policy"]["leader"])
        self.assertIn("policy_view", result)
        self.assertEqual(result["policy"]["commercial_decision"]["case_hash"], card["commercial"]["case_hash"])
        self.assertEqual(result["trace"], hub.trace(result))
        self.assertEqual(decision_audit.replay(result), result)
        self.assertEqual(card, original)
        self.assertEqual(optimistic, cache_before)

    def test_archive_compatibility_does_not_accept_unbound_new_fields_or_tampering(self):
        card = self.archived()
        tampered = deepcopy(card)
        tampered["commercial"]["finance"]["npv_rub"] += 1
        with self.assertRaises(ValueError):
            decision_audit.replay(tampered)
        for field in ("unified_decision", "normalization", "science_runtime", "lab_runtime", "agent_research"):
            with self.subTest(field=field):
                injected = deepcopy(card)
                injected[field] = {"synthetic_unbound": True}
                with self.assertRaises(ValueError):
                    decision_audit.replay(injected)
        stripped = deepcopy(card)
        stripped.pop("commercial")
        with self.assertRaises(ValueError):
            decision_audit.replay(stripped)

    def test_new_research_binding_cannot_be_downgraded_to_commercial_archive(self):
        card, _ = synthetic_card()
        card.pop("research_trace")
        card["evidence"].pop(hub.RESEARCH_TRACE_BINDING)
        card["version"] = "v5.5-context.2"
        with self.assertRaises(ValueError):
            decision_audit.replay(card)


if __name__ == "__main__":
    unittest.main()
