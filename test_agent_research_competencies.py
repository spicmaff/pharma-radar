"""Independent fault injection for specialist workflows, not LLM benchmarks.

Every fixture in this file is artificial and is labelled as such. The public
planner, dispatcher, audits and dossier finalizer run unmocked; only network
access is forbidden. Assertions concern admission, closure and provenance,
not whether a simulated agent is medically, legally or financially competent.
"""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import agent_capability_registry as capability
import agent_research as agents
import science_runtime as science
import unified_decision


SPECIALISTS = (
    "clinical", "biostatistics", "molecular_pharmacology", "literature",
    "normalization", "regulatory", "patents", "manufacturing", "economics",
    "forecasting", "strategy", "evidence_integrity",
)


def empty_dossier():
    return {
        "key": "artificial-agent-boundary-case",
        "name": "Artificial competence boundary fixture",
        "kind": "molecule",
        "conditions": ["Artificial test condition"],
        "clinical": [],
        "evidence": {"as_of": "2026-12-04"},
        "context": {},
    }


def task_for(card, specialist):
    return next(t for t in agents.build_plan(card)["tasks"]
                if t["agent_id"] == specialist and t["kind"] == "scientific_question")


def audit_request(card, specialist):
    task = task_for(card, specialist)
    return dict(schema=agents.REQUEST, task_id=task["id"], agent_id=specialist,
                tool_id="dossier." + specialist + "_audit",
                binding=science.request_binding(card), inputs={})


def normalized_fixture():
    # The query occurrence is artificial. The actual normalizer resolves its
    # ingredient against the repository's pinned public RxNorm artifact.
    from normalization_runtime import normalize_query_items
    from test_integration_science_normalization import event
    result = normalize_query_items([event("Olaparib")], "2026-12-04")
    group = result["groups"][0]
    card = empty_dossier()
    card.update(key=group["key"], name=group["name"])
    card["normalization"] = dict(
        canonical_id=group["canonical_id"], identity_status=group["identity_status"],
        identity_context=group["identity_context"],
        resolution_ids=group["normalization_resolution_ids"],
        manifest=deepcopy(result["normalization_manifest"]),
        effect_transfer_allowed=False, bundle=deepcopy(result["bundle"]),
        bundle_payload_sha256=science.digest(result["bundle"]),
        bundle_sha256=science.digest(result["bundle"]))
    return card


class IndependentSpecialistCompetencies(unittest.TestCase):
    def setUp(self):
        science.clear_cache()
        guard = patch("socket.socket.connect", side_effect=AssertionError("No live source/model calls in fault injection"))
        guard.start()
        self.addCleanup(guard.stop)

    def assert_open(self, card):
        ledger = card["agent_research"]
        self.assertIs(ledger["completion"]["scientifically_complete"], False)
        self.assertGreater(ledger["completion"]["open_required"], 0)
        self.assertFalse(card["policy"]["implementation"]["allowed"])
        self.assertFalse(card["unified_decision"]["agent_completion"]["scientifically_complete"])

    def test_all_twelve_have_distinct_addressed_obligations_and_owners(self):
        plan = agents.build_plan(empty_dossier())
        roots = [t for t in plan["tasks"] if t["kind"] == "scientific_question"]
        self.assertEqual({t["agent_id"] for t in roots}, set(SPECIALISTS))
        self.assertEqual(len({t["id"] for t in roots}), 12)
        self.assertEqual(len({t["obligation_id"] for t in roots}), 12)
        self.assertTrue(all(t["mandatory"] and t["status"] == "pending" for t in roots))
        ids = {t["id"] for t in roots}
        self.assertTrue(all(set(t["dependencies"]) <= ids for t in roots))
        strategy = next(t for t in roots if t["agent_id"] == "strategy")
        self.assertEqual(set(strategy["dependencies"]), ids - {strategy["id"]})

    def test_wrong_candidate_cutoff_and_cohort_reject_all_specialists(self):
        original = empty_dossier()
        for field in ("candidate", "cutoff", "cohort"):
            changed = deepcopy(original)
            if field == "candidate":
                changed["key"] = "different-artificial-candidate"
            elif field == "cutoff":
                changed["evidence"]["as_of"] = "2026-12-03"
            else:
                changed["conditions"] = ["Different artificial condition"]
            for specialist in SPECIALISTS:
                with self.subTest(field=field, specialist=specialist):
                    result = agents.invoke(changed, audit_request(original, specialist))
                    self.assertFalse(result["ok"])
                    self.assertFalse(result["receipt"]["invoked"])
                    self.assertFalse(result["receipt"]["permission_granted"])
                    self.assert_open(result["card"])

    def test_specialist_cannot_use_another_specialists_audit(self):
        card = empty_dossier()
        for i, specialist in enumerate(SPECIALISTS):
            request = audit_request(card, specialist)
            request["tool_id"] = "dossier." + SPECIALISTS[(i + 1) % len(SPECIALISTS)] + "_audit"
            with self.subTest(specialist=specialist):
                result = agents.invoke(card, request)
                self.assertFalse(result["ok"])
                self.assertFalse(result["receipt"]["invoked"])
                self.assertFalse(result["receipt"]["permission_granted"])

    def test_empty_calculator_inputs_never_activate_examples(self):
        card = empty_dossier()
        cases = (
            ("clinical", "clinical.binary_single"),
            ("biostatistics", "clinical.binary_comparison"),
            ("molecular_pharmacology", "lab.cd_02"),
            ("regulatory", "lab.reg_04"),
            ("patents", "lab.fc_03"),
            ("manufacturing", "lab.cmc_05"),
            ("economics", "commercial.evaluate"),
            ("forecasting", "commercial.forecast_backtest"),
            ("strategy", "lab.m19"),
        )
        for specialist, tool in cases:
            request = audit_request(card, specialist)
            request["tool_id"] = tool
            if tool.startswith("lab."):
                request["basis"] = dict(status="assumption", owner="artificial-fault-test",
                                        reason="Explicitly absent measurements; sample defaults forbidden")
            with self.subTest(specialist=specialist, tool=tool):
                result = agents.invoke(card, request)
                if tool.startswith("lab."):
                    # The lab validator really ran and abstained. Counting that
                    # call is correct; manufacturing a calculation is not.
                    returned = result.get("result") or {}
                    self.assertIn(returned.get("status"), {"abstained", "blocked", "rejected"})
                    self.assertEqual(returned.get("inputs"), {})
                    self.assertIsNone((returned.get("result") or {}).get("result"))
                    self.assertFalse(result["card"].get("lab_requests"))
                else:
                    self.assertFalse(result["ok"])
                    self.assertFalse(result["receipt"]["invoked"])
                self.assert_open(result["card"])
                self.assertNotEqual((result.get("result") or {}).get("status"), "calculated")

    def test_saved_invoked_booleans_are_not_current_observations(self):
        card = empty_dossier()
        fake_hash = "f" * 64
        card["science_runtime"] = {
            "executions": [dict(tool="clinical.binary_single", invoked=True,
                                input_sha256=fake_hash, result_sha256=fake_hash)],
            "execution_count": 9999,
        }
        card["lab_runtime"] = {"executions": [dict(method_id="M19", invoked=True,
                                                  payload_sha256=fake_hash, result_sha256=fake_hash)]}
        out = agents.finalize_card(card)
        calls = out["agent_research"]["calls"]
        self.assertEqual(len(calls), 12)
        self.assertTrue(all(c["origin"] == "specialist_contract_audit" for c in calls))
        self.assertTrue(all(c["execution_type"] == "contract_audit" for c in calls))
        self.assertFalse(any(c.get("result_sha256") == fake_hash for c in calls))
        self.assertEqual(out["agent_research"]["metrics"]["actual_tool_invocations"], 12)
        self.assertFalse(out["agent_research"]["metrics"]["model_quality_measured"])
        self.assertIsNone(out["agent_research"]["metrics"]["model_unsupported_conclusion_rate"])
        self.assert_open(out)

    def test_unverified_prior_completion_cannot_survive_revalidation(self):
        card = empty_dossier()
        card["agent_research"] = {
            "schema": agents.VERSION, "ledger_sha256": "0" * 64,
            "completion": {"scientifically_complete": True, "open_required": 0},
            "tasks": [dict(task_for(card, agent), status="completed") for agent in SPECIALISTS],
            "calls": [{"invoked": True, "tool_id": "fabricated.tool"}],
        }
        out = agents.finalize_card(card)
        self.assertTrue(out["agent_research"]["rejected_prior_ledgers"])
        self.assertEqual({t["agent_id"] for t in out["agent_research"]["tasks"]
                          if t["status"] != "completed"}, set(SPECIALISTS))
        self.assertFalse(any(c["tool_id"] == "fabricated.tool" for c in out["agent_research"]["calls"]))
        self.assert_open(out)

    def test_fabricated_normalizer_receipt_cannot_close_identity(self):
        for fake_hash in ("invalid", "f" * 64):
            card = empty_dossier()
            card["normalization"] = {
                "identity_status": "resolved", "canonical_id": "fabricated-canonical-id",
                "manifest": {"never_executed": True}, "bundle_sha256": fake_hash,
                "resolution_ids": ["fabricated-resolution"], "effect_transfer_allowed": False,
            }
            with self.subTest(hash_shape=fake_hash):
                audit = agents.audit_domain(card, "normalization")
                self.assertEqual(audit["status"], "blocked")
                self.assertTrue(audit["missing"])

    def test_unverified_saved_task_cannot_authorize_execution(self):
        card = empty_dossier()
        request = audit_request(card, "clinical")
        request["task_id"] = "injected-not-a-planned-task"
        card["agent_research"] = {"tasks": [dict(
            id=request["task_id"], agent_id="clinical", binding=request["binding"],
            allowed_tools=[request["tool_id"]], mandatory=False)]}
        result = agents.invoke(card, request)
        self.assertFalse(result["ok"])
        self.assertFalse(result["receipt"]["invoked"])
        self.assertFalse(result["receipt"]["permission_granted"])

    def test_replayed_normalization_can_close_identity_without_closing_science(self):
        card = normalized_fixture()
        audit = agents.audit_domain(card, "normalization")
        self.assertEqual(audit["status"], "completed")
        self.assertEqual(audit["missing"], [])
        self.assertTrue(audit["evidence_refs"])
        out = agents.finalize_card(card)
        normalization = next(t for t in out["agent_research"]["tasks"]
                             if t["kind"] == "scientific_question" and t["agent_id"] == "normalization")
        self.assertEqual(normalization["status"], "completed")
        self.assert_open(out)

    def test_normalization_reopens_for_changed_bundle_query_name_or_resolution(self):
        original = normalized_fixture()
        self.assertEqual(agents.audit_domain(original, "normalization")["status"], "completed")
        for mutation in ("bundle_bytes", "raw_with_rehashed_envelope", "query", "name", "resolution", "early_cutoff"):
            card = deepcopy(original)
            n = card["normalization"]
            if mutation in {"bundle_bytes", "raw_with_rehashed_envelope"}:
                n["bundle"]["raw"][0]["interventions"] = ["Different artificial ingredient"]
                if mutation == "raw_with_rehashed_envelope":
                    n["bundle_payload_sha256"] = science.digest(n["bundle"])
            elif mutation == "query":
                card["research_scope"] = {"query": {"countries": ["GB"]}}
            elif mutation == "name":
                card["name"] = "Different artificial drug"
            elif mutation == "resolution":
                n["resolution_ids"] = ["fabricated-new-resolution"]
            else:
                # The only pinned catalog source was unavailable at this date.
                card["evidence"]["as_of"] = "2010-01-01"
            with self.subTest(mutation=mutation):
                changed = agents.finalize_card(card)
                task = next(t for t in changed["agent_research"]["tasks"]
                            if t["kind"] == "scientific_question" and t["agent_id"] == "normalization")
                self.assertEqual(task["status"], "blocked")
                self.assert_open(changed)

    def test_individual_clinical_gaps_remain_distinct_and_unclosed(self):
        card = empty_dossier()
        card["unified_decision"] = {"research_tasks": [
            {"id": "synthetic-safety-denominator", "domain": "safety", "missing_input": "arm_denominators",
             "question": "Supply candidate-specific safety denominators", "acceptance": "Exact arm source counts"},
            {"id": "synthetic-benefit-duration", "domain": "clinical", "missing_input": "follow_up",
             "question": "Supply follow-up for the benefit endpoint", "acceptance": "Exact endpoint follow-up source"},
            {"id": "synthetic-unknown-gap", "domain": "opaque_new_domain", "question": "Classify this new question"},
        ]}
        out = agents.finalize_card(card)
        gaps = [t for t in out["agent_research"]["tasks"] if t["kind"] == "acquisition"]
        self.assertEqual(len(gaps), 3)
        self.assertEqual(len({t["id"] for t in gaps}), 3)
        self.assertTrue(all(t["status"] == "blocked" and t["mandatory"] for t in gaps))
        clinical = [t for t in gaps if t["agent_id"] == "clinical"]
        self.assertEqual(len(clinical), 2)
        self.assertEqual({t["obligation_id"] for t in clinical}, {"arm_denominators", "follow_up"})
        unknown = next(t for t in gaps if t["source_task_id"] == "synthetic-unknown-gap")
        self.assertEqual(unknown["reason"], "needs_classification")
        queued = {r["task_id"] for r in out["agent_research"]["replanning"]["queue"]}
        self.assertTrue({t["id"] for t in gaps} <= queued)
        self.assertTrue(all(r["automatic_external_action"] is False
                            for r in out["agent_research"]["replanning"]["queue"]))
        self.assert_open(out)

    def test_partial_real_computation_does_not_close_other_specialists(self):
        # Existing artificial registry fixture has true executable count arithmetic,
        # but no real rights, manufacturing, monetary or forecast evidence.
        from test_integration_science import prepared_card
        out = unified_decision.finalize_card(prepared_card())
        self.assertTrue(out["unified_decision"]["clinical"]["contract_valid"])
        self.assertTrue(any(c.get("status") == "calculated"
                            for c in out["clinical_intelligence"]["calculations"]))
        roots = {t["agent_id"]: t for t in out["agent_research"]["tasks"]
                 if t["kind"] == "scientific_question"}
        for specialist in ("patents", "manufacturing", "economics", "forecasting", "molecular_pharmacology"):
            self.assertNotEqual(roots[specialist]["status"], "completed")
        self.assert_open(out)
        self.assertFalse(out["agent_research"]["completion"]["clinical_or_investment_approval"])

    def test_stale_clinical_contract_is_reopened_after_scope_change(self):
        from test_integration_science import prepared_card
        current = unified_decision.finalize_card(prepared_card())
        current["conditions"] = ["Different artificial cohort"]
        current["key"] = "different-artificial-product"
        out = unified_decision.finalize_card(current)
        self.assertFalse(out["unified_decision"]["clinical"]["contract_valid"])
        biostatistics = next(t for t in out["agent_research"]["tasks"]
                             if t["kind"] == "scientific_question" and t["agent_id"] == "biostatistics")
        self.assertNotEqual(biostatistics["status"], "completed")
        self.assert_open(out)

    def test_retry_budget_counts_semantic_attempts_not_request_id_nonce(self):
        card = empty_dossier()
        results = []
        for index in range(4):
            request = audit_request(card, "clinical")
            request["request_id"] = "artificial-nonce-" + str(index)
            result = agents.invoke(card, request)
            results.append(result)
            card = result["card"]
        self.assertTrue(all(r["receipt"]["invoked"] for r in results[:3]))
        self.assertFalse(results[-1]["receipt"]["invoked"])
        self.assertIn("attempt", (results[-1]["receipt"].get("reason") or "").lower())

    def test_unknown_fields_and_boolean_forgeries_fail_request_contract(self):
        card = empty_dossier()
        for key, value in (("invoked", True), ("completed", True), ("proof", {"valid": True}),
                           ("result", {"scientifically_complete": True})):
            request = audit_request(card, "clinical")
            request[key] = value
            with self.subTest(field=key):
                result = agents.invoke(card, request)
                self.assertFalse(result["receipt"]["invoked"])
                self.assertFalse(result["receipt"]["permission_granted"])
                self.assert_open(result["card"])

    def test_audit_and_ledger_are_json_serializable_and_copy_source(self):
        card = empty_dossier()
        before = deepcopy(card)
        out = agents.finalize_card(card)
        self.assertEqual(card, before)
        payload = json.dumps(out, ensure_ascii=False, allow_nan=False)
        self.assertIn("agent-research-ledger/", payload)
        ledger = out["agent_research"]
        body = {k: v for k, v in ledger.items() if k != "ledger_sha256"}
        self.assertEqual(ledger["ledger_sha256"], science.digest(body))
        self.assertEqual(out["unified_decision"]["agent_research_sha256"], ledger["ledger_sha256"])


def _owned_audit_is_not_competence(specialist):
    def test(self):
        card = empty_dossier()
        tool = "dossier." + specialist + "_audit"
        self.assertEqual(capability.authorize(specialist, tool)["owner"], specialist)
        result = agents.invoke(card, audit_request(card, specialist))
        self.assertTrue(result["receipt"]["invoked"])
        self.assertTrue(result["receipt"]["permission_granted"])
        self.assertEqual(result["result"]["execution_type"], "contract_audit")
        self.assertEqual(result["result"]["status"], "blocked")
        self.assertFalse(result["result"]["independent_expert_validation"])
        self.assertTrue(result["result"]["missing"])
        self.assert_open(result["card"])
        self.assertFalse(result["scientifically_complete"])
    test.__doc__ = specialist + ": a permitted actual audit must not manufacture absent domain evidence."
    return test


for _specialist in SPECIALISTS:
    setattr(IndependentSpecialistCompetencies,
            "test_owned_tool_does_not_demonstrate_competence_" + _specialist,
            _owned_audit_is_not_competence(_specialist))


if __name__ == "__main__":
    unittest.main()
