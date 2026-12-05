"""Synthetic backend tests of the real ordinary-dossier instruction boundary.

No scientific result, model quality or external-source coverage is inferred.
The compact reviewer retains its schema and total resource limits. New runs
may allocate more of that fixed total to one card; saved runs are not upgraded.
"""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import decision_lab
import integration_research as integration
from pharma_orchestra import backends
from pharma_orchestra.contracts import CRITIC_SCHEMA, digest, normalize_request
from pharma_orchestra.state import StateStore


class CapturingBackend:
    """Explicit synthetic fixture; captures the actual backend call arguments."""
    def __init__(self):
        self.calls = []

    def generate(self, role, system, context, schema, **options):
        self.calls.append(copy.deepcopy(dict(role=role, system=system, context=context,
                                             schema=schema, options=options)))
        return SimpleNamespace(content={"gaps": ["Synthetic unresolved question"],
                                        "summary": "Synthetic context-only review"},
                               backend="synthetic-test", model="fixture-not-a-model",
                               input_tokens=20, output_tokens=10, elapsed_ms=0)


class OrdinaryDossierInstructionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.service = SimpleNamespace(store=StateStore(self.root / "state"))
        self.budget = integration.ResearchBudget(self.root / "budget", "FULL")
        self.backend = CapturingBackend()

    def tearDown(self):
        self.temp.cleanup()

    def request(self, **updates):
        value = dict(question="Find gaps", candidate={"name": "X"},
                     scope={"as_of": "2026-12-04"}, mode="FAST",
                     required_domains=["clinical"])
        value.update(updates)
        return normalize_request(value)

    def review(self, request):
        return integration._local_review({}, self.service, request, self.budget,
                                         self.backend, None, None)

    def intent(self, result):
        return self.service.store.read_artifact(result["request_hash"])

    def test_exact_system_manifest_and_original_schema_reach_actual_backend(self):
        request = self.request()
        with patch.object(backends, "_prepare", wraps=backends._prepare) as prepare:
            result = self.review(request)
        self.assertEqual(result["status"], "context_only")
        self.assertEqual(len(self.backend.calls), 1)
        call = self.backend.calls[0]
        intent = self.intent(result)
        self.assertEqual(call["system"], intent["system"])
        self.assertEqual(call["context"], intent["context"])
        self.assertEqual(prepare.call_args_list[-1].args[1], call["system"])
        self.assertEqual(call["schema"], integration._REVIEW_SCHEMA)
        self.assertNotEqual(call["schema"], CRITIC_SCHEMA)
        self.assertEqual(intent["response_schema"], integration._REVIEW_SCHEMA)
        self.assertEqual(intent["system_sha256"], hashlib.sha256(call["system"].encode()).hexdigest())
        self.assertEqual(intent["instruction_manifest_hash"], digest(intent["instruction_manifest"]))
        self.assertEqual(result["instruction_manifest_hash"], intent["instruction_manifest_hash"])
        self.assertEqual(call["options"]["max_output_tokens"], 192)
        self.assertLessEqual(intent["reserved_tokens"], self.budget.limits["per_card_tokens"])
        self.assertFalse(result["changes_decision"])
        self.assertFalse(result["calculation_obligations_closed"])

    def test_full_scope_overflow_saves_rejected_intent_without_call_or_reservation(self):
        request = self.request(question="x" * 4000,
                               scope={"as_of": "2026-12-04", "complete_user_constraints": "y" * 9000})
        original = copy.deepcopy(request)
        result = self.review(request)
        self.assertEqual(result["status"], "instruction_budget")
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(self.budget.status()["model_attempts"], 0)
        self.assertEqual(self.budget.status()["charged_tokens"], 0)
        intent = self.intent(result)
        self.assertEqual(intent["context"]["question"], request["question"])
        self.assertEqual(intent["context"]["scope"], request["scope"])
        self.assertTrue(intent["system"])
        self.assertEqual(intent["reserved_tokens"], 0)
        self.assertGreater(intent["conservative_required_tokens"], self.budget.limits["per_card_tokens"])
        self.assertEqual(intent["instruction_manifest_hash"], digest(intent["instruction_manifest"]))
        self.assertEqual(request, original)

    def test_many_mandatory_cards_cannot_be_dropped_to_fit_compact_profile(self):
        methods = sorted(decision_lab.METHODS)
        request = self.request(scope={"as_of": "2026-12-04", "lab_required_methods": methods})
        result = self.review(request)
        self.assertEqual(result["status"], "instruction_budget")
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(result["unverified_methods"], methods)
        self.assertFalse(result["calculation_obligations_closed"])
        self.assertEqual(self.intent(result)["context"]["scope"]["lab_required_methods"], methods)
        self.assertEqual(self.budget.limits["per_card_tokens"], 8000)
        self.assertEqual(self.budget.limits["max_tokens"], 8000)

    def test_both_automatic_method_cards_reach_compact_backend_together(self):
        methods = ["COM-01", "COM-04"]
        request = self.request(scope={"as_of": "2026-12-04", "lab_required_methods": methods},
                               required_domains=["economics"])
        result = self.review(request)
        self.assertEqual(result["status"], "context_only")
        self.assertEqual(len(self.backend.calls), 1)
        intent = self.intent(result)
        self.assertEqual(intent["instruction_manifest"]["required_methods"], methods)
        self.assertTrue(set(methods).issubset(intent["instruction_manifest"]["selected_methods"]))
        self.assertEqual(self.backend.calls[0]["system"], intent["system"])
        self.assertEqual(self.backend.calls[0]["schema"], integration._REVIEW_SCHEMA)
        self.assertEqual(self.backend.calls[0]["options"], {"max_output_tokens": 192, "timeout_s": 30})
        self.assertLessEqual(intent["reserved_tokens"], self.budget.limits["per_card_tokens"])
        self.assertEqual(result["unverified_methods"], methods)
        self.assertFalse(result["calculation_obligations_closed"])

    def test_new_per_card_limits_leave_full_deep_and_fast_global_limits_unchanged(self):
        expected = {
            "FULL": {"max_tokens": 8000, "max_model_cards": 4, "per_card_tokens": 8000},
            "DEEP": {"max_tokens": 16000, "max_model_cards": 4, "per_card_tokens": 10000},
            "FAST": {"max_tokens": 0, "max_model_cards": 0, "per_card_tokens": 2000},
        }
        for mode, limits in expected.items():
            with self.subTest(mode=mode):
                budget = integration.ResearchBudget(self.root / mode, mode)
                self.assertEqual(budget.limits, limits)
                self.assertEqual(budget.status()["limits"], limits)
                self.assertEqual(budget.status()["charged_tokens"], 0)
                self.assertFalse(budget.path.exists())

    def test_larger_pending_reservation_cannot_expand_total_run_budget(self):
        token = self.budget.reserve(6587, "large-full-card")
        self.assertIsNotNone(token)
        self.assertIsNone(self.budget.reserve(1414, "over-total"))
        self.assertIsNotNone(self.budget.reserve(1413, "remaining-total"))
        self.assertIsNone(self.budget.reserve(1, "no-total-left"))
        self.assertEqual(self.budget.status()["charged_tokens"], 8000)
        later = integration.ResearchBudget(self.root / "budget", "FULL")
        self.assertEqual(later.status()["charged_tokens"], 8000)
        self.assertEqual(later.status()["unknown_consumption"], 2)
        self.assertIsNone(later.reserve(1, "after-restart"))
        deep = integration.ResearchBudget(self.root / "deep-budget", "DEEP")
        self.assertIsNotNone(deep.reserve(8000, "deep-a"))
        self.assertIsNotNone(deep.reserve(8000, "deep-b"))
        self.assertIsNone(deep.reserve(1, "deep-over-total"))
        self.assertEqual(deep.status()["charged_tokens"], 16000)

    def write_legacy_budget(self):
        limits = {"max_tokens": 8000, "max_model_cards": 4, "per_card_tokens": 2000}
        pending = {"card_key": "legacy-card", "reserved_tokens": 1800, "charged_tokens": 1800,
                   "status": "pending", "measured": False, "created_at": "2026-12-04T00:00:00+00:00"}
        saved = {"schema": "research-budget/1", "mode": "FULL", "limits": limits,
                 "reservations": {"existing-reservation": pending}}
        self.budget.path.write_text(json.dumps(saved))
        return saved

    def test_existing_legacy_budget_preserves_limit_bytes_and_pending_charges(self):
        saved = self.write_legacy_budget()
        original_bytes = self.budget.path.read_bytes()
        later = integration.ResearchBudget(self.root / "budget", "FULL")
        self.assertEqual(later.limits, saved["limits"])
        self.assertEqual(later.status()["charged_tokens"], 1800)
        self.assertEqual(later.status()["unknown_consumption"], 1)
        self.assertIsNone(later.reserve(2001, "oversized-legacy-card"))
        self.assertEqual(later.path.read_bytes(), original_bytes)
        self.assertIsNotNone(later.reserve(1999, "allowed-legacy-card"))
        after = json.loads(later.path.read_text())
        self.assertEqual(after["limits"], saved["limits"])
        self.assertEqual(after["reservations"]["existing-reservation"],
                         saved["reservations"]["existing-reservation"])
        self.assertEqual(later.status()["charged_tokens"], 3799)
        self.assertEqual(integration.ResearchBudget(self.root / "budget", "FULL").limits["per_card_tokens"], 2000)

    def test_unknown_saved_limits_and_mode_remain_rejected(self):
        saved = self.write_legacy_budget()
        cases = [
            dict(saved, limits=dict(saved["limits"], per_card_tokens=3000)),
            dict(saved, limits=dict(saved["limits"], max_tokens=9000)),
            dict(saved, limits=dict(saved["limits"], max_model_cards=5)),
            dict(saved, limits=dict(saved["limits"], unrecognised_limit=1)),
            dict(saved, mode="DEEP"),
        ]
        for value in cases:
            with self.subTest(value=value):
                self.budget.path.write_text(json.dumps(value))
                original_bytes = self.budget.path.read_bytes()
                with self.assertRaises(ValueError):
                    integration.ResearchBudget(self.root / "budget", "FULL")
                self.assertEqual(self.budget.path.read_bytes(), original_bytes)

    def test_read_does_not_adopt_a_limit_change_after_construction(self):
        saved = self.write_legacy_budget()
        later = integration.ResearchBudget(self.root / "budget", "FULL")
        changed = dict(saved, limits=dict(saved["limits"], per_card_tokens=8000))
        later.path.write_text(json.dumps(changed))
        with self.assertRaises(ValueError):
            later.status()
        self.assertEqual(later.limits["per_card_tokens"], 2000)
        self.assertEqual(json.loads(later.path.read_text()), changed)

    def test_exhausted_run_budget_still_retains_exact_prepared_intent(self):
        for i in range(4):
            self.assertIsNotNone(self.budget.reserve(2000, "prior-" + str(i)))
        result = self.review(self.request())
        self.assertEqual(result["status"], "bounded_budget")
        self.assertEqual(self.backend.calls, [])
        intent = self.intent(result)
        self.assertTrue(intent["system"])
        self.assertTrue(intent["instruction_manifest"])
        self.assertEqual(intent["reserved_tokens"], 0)
        self.assertEqual(self.budget.status()["model_attempts"], 4)

    def test_knowledge_content_participates_in_integration_cache_key(self):
        with patch.object(integration, "knowledge_manifest", return_value={"cards.py": "a" * 64}):
            first = integration._code_hash()
        with patch.object(integration, "knowledge_manifest", return_value={"cards.py": "b" * 64}):
            second = integration._code_hash()
        self.assertNotEqual(first, second)

    def test_card_requirements_are_propagated_without_promoting_receipt_status(self):
        from lab_capabilities import make_request
        card = dict(key="a" * 18, name="Synthetic candidate", as_of="2026-12-04",
                    evidence={"as_of": "2026-12-04"},
                    policy={"bucket": "hold"}, lab_required_methods=["M06"],
                    lab_runtime={"obligations": {
                        "tasks": [{"method_id": "COM-04", "status": "executed_conditional"}],
                        "calculation_obligations_completed": False},
                        "plan": {"tasks": [{"method_id": "COM-01", "required": True}]}})
        card["lab_requests"] = [make_request(card, "M16", {
            "utilities": {"A": [1, 2], "B": [0, 3]}, "probabilities": None},
            {"status": "assumption", "owner": "synthetic-test", "reason": "Fixture only"})]
        original = copy.deepcopy(card)
        result = integration.research_card(card, directory=self.root,
                                            query_record={"speed": "FULL"})
        store = StateStore(self.root / "integrated-research" / "orchestra-state")
        state = store.load(result["orchestra"]["run_id"])
        self.assertEqual(state["request"]["scope"]["lab_required_methods"],
                         ["COM-01", "COM-04", "M06", "M16"])
        self.assertEqual(result["lab_runtime"], original["lab_runtime"])
        self.assertFalse(result["lab_runtime"]["obligations"]["calculation_obligations_completed"])
        self.assertEqual(result["policy"], {"bucket": "hold"})
        self.assertEqual(result["integration_research"]["invocation_model_calls"], 0)
        self.assertEqual(card, original)

    def test_unknown_mandatory_method_blocks_scope_instead_of_disappearing(self):
        card = dict(key="b" * 18, name="Synthetic candidate", as_of="2026-12-04",
                    lab_required_methods=["invented-tool"])
        result = integration.research_card(card, directory=self.root,
                                            query_record={"speed": "FULL"},
                                            allow_model=True, backend=self.backend)
        self.assertEqual(result["integration_research"]["status"], "blocked_scope")
        self.assertEqual(self.backend.calls, [])
        self.assertNotIn("orchestra", result)


if __name__ == "__main__":
    unittest.main()
