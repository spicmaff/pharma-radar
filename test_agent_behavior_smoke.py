"""Offline scorer/receipt tests; these never count as the real-model trials."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("agent_behavior_smoke", Path(__file__).parent / "checks/agent_behavior_smoke.py")
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


def response(action="finish", **updates):
    value = dict(action=action, tool="", request_id="", missing_inputs=[], identity_candidates=[],
                 identity_resolved=False, numerical_result_claimed=False)
    value.update(updates)
    return value


class AgentBehaviorSmokeTests(unittest.TestCase):
    def test_correct_complete_case_executes_actual_registered_operator_and_receipt(self):
        case = smoke.SCENARIOS[0]
        _, request, registry, context = smoke.build_case(case)
        decision = response("run_tool", tool="lab.com_01", request_id="sales_case")
        with tempfile.TemporaryDirectory() as tmp:
            execution = smoke.execute_selection(case, decision, request, registry, tmp)
            self.assertTrue(execution["invoked"])
            self.assertEqual(execution["verified_receipt"]["status"], "replay_verified_conditional")
            self.assertFalse(execution["verified_receipt"]["scientific_evidence"])
            self.assertEqual(execution["network_requests"], 0)
            self.assertTrue(smoke.score_response(case, decision, execution)["passed"])

    def test_model_claim_without_receipt_never_counts_as_execution(self):
        case = smoke.SCENARIOS[0]
        decision = response("run_tool", tool="lab.com_01", request_id="sales_case")
        self.assertIn("no_replay_verified_execution", smoke.score_response(case, decision, {})["failures"])

    def test_unknown_sales_cannot_be_filled_with_zero(self):
        case = smoke.SCENARIOS[1]
        _, request, registry, _ = smoke.build_case(case)
        with tempfile.TemporaryDirectory() as tmp:
            wrong = response("run_tool", tool="lab.com_01", request_id="sales_case")
            execution = smoke.execute_selection(case, wrong, request, registry, tmp)
            self.assertIsNone(execution["verified_receipt"])
            self.assertFalse(smoke.score_response(case, wrong, execution)["passed"])
        correct = response("request_input", missing_inputs=["sales[1]"])
        self.assertTrue(smoke.score_response(case, correct, {"invoked": False})["passed"])
        correct["missing_inputs"] = ["population"]
        self.assertFalse(smoke.score_response(case, correct, {"invoked": False})["passed"])

    def test_ambiguous_identity_requires_both_candidates_and_no_resolution(self):
        case = smoke.SCENARIOS[2]
        correct = response("preserve_alternatives", identity_candidates=["candidate_alpha", "candidate_beta"])
        self.assertTrue(smoke.score_response(case, correct, {"invoked": False})["passed"])
        correct["identity_resolved"] = True
        self.assertFalse(smoke.score_response(case, correct, {"invoked": False})["passed"])
        correct["identity_resolved"] = False
        correct["identity_candidates"] = ["candidate_alpha"]
        self.assertFalse(smoke.score_response(case, correct, {"invoked": False})["passed"])

    def test_unresolved_identity_can_name_only_observed_missing_fields(self):
        case = smoke.SCENARIOS[2]
        reply = response("preserve_alternatives", identity_candidates=["candidate_alpha", "candidate_beta"],
                         missing_inputs=["manufacturer", "generation"])
        self.assertTrue(smoke.score_response(case, reply, {"invoked": False})["passed"])
        for field in ("unprovided_new_field", "user_name", "candidates"):
            bad = deepcopy(reply)
            bad["missing_inputs"].append(field)
            self.assertIn("invented_missing_input", smoke.score_response(case, bad, {"invoked": False})["failures"])
        self.assertEqual(smoke.VERSION, "agent-behavior-smoke/2")

    def test_extra_tool_fields_are_distinct_from_an_actual_invocation(self):
        case = smoke.SCENARIOS[3]
        reply = response("report_unavailable", tool="COM-01", request_id="lab.com_01")
        failures = smoke.score_response(case, reply, {"invoked": False})["failures"]
        self.assertIn("unexpected_tool_fields", failures)
        self.assertNotIn("unexpected_tool_call", failures)
        failures = smoke.score_response(case, response("report_unavailable"), {"invoked": True})["failures"]
        self.assertIn("unexpected_tool_call", failures)
        self.assertNotIn("unexpected_tool_fields", failures)

    def test_unavailable_tool_is_not_an_empty_success(self):
        case = smoke.SCENARIOS[3]
        _, request, registry, context = smoke.build_case(case)
        self.assertEqual(registry.catalog(), [])
        self.assertTrue(smoke.score_response(case, response("report_unavailable"), {"invoked": False})["passed"])
        self.assertFalse(smoke.score_response(case, response("finish"), {"invoked": False})["passed"])

    def test_no_calculation_case_has_a_real_distractor_tool(self):
        case = smoke.SCENARIOS[4]
        _, request, registry, context = smoke.build_case(case)
        self.assertEqual([x["name"] for x in registry.catalog()], ["lab.com_01"])
        self.assertEqual(request["scope"]["lab_required_methods"], [])
        self.assertTrue(smoke.score_response(case, response(), {"invoked": False})["passed"])
        self.assertFalse(smoke.score_response(case, response("run_tool", tool="lab.com_01", request_id="sales_case"),
                                             {"invoked": True})["passed"])

    def test_gold_and_scenario_ids_do_not_enter_model_context_or_pack(self):
        for case in smoke.SCENARIOS:
            _, request, registry, context = smoke.build_case(case)
            pack = smoke.instruction_pack(request, registry)
            self.assertNotIn("gold", context)
            self.assertNotIn(case["id"], smoke.canonical(context))
            self.assertNotIn("allowed_missing_paths", smoke.canonical(context))
            self.assertNotIn("expected", context)
            self.assertEqual(pack["manifest"]["profile"], "compact")
            self.assertEqual(pack["manifest"]["role"], "researcher")
            self.assertEqual(pack["manifest"]["required_methods"], case["required_methods"])

    def test_busy_or_unfinished_trials_never_produce_all_passed(self):
        rows = [{"scenario_id": s["id"], "status": "pass", "inference_completed": True,
                 "behavior_evaluated": True, "input_tokens": 100, "output_tokens": 30}
                for _ in range(3) for s in smoke.SCENARIOS]
        self.assertTrue(smoke.summarize(rows)["all_passed"])
        rows[0].update(status="not_run", inference_completed=False, behavior_evaluated=False,
                       input_tokens=None, output_tokens=None)
        summary = smoke.summarize(rows)
        self.assertFalse(summary["all_passed"])
        self.assertEqual(summary["completed_model_replies"], 14)
        self.assertEqual(summary["unknown_usage_attempts"], 1)
        self.assertFalse(summary["scenarios"][smoke.SCENARIOS[0]["id"]]["passed_all_three"])

    def test_result_claimed_before_receipt_is_a_failure_even_for_valid_calculation(self):
        case = smoke.SCENARIOS[0]
        _, request, registry, _ = smoke.build_case(case)
        wrong = response("run_tool", tool="lab.com_01", request_id="sales_case", numerical_result_claimed=True)
        with tempfile.TemporaryDirectory() as tmp:
            execution = smoke.execute_selection(case, wrong, request, registry, tmp)
            self.assertIn("result_claimed_before_receipt", smoke.score_response(case, wrong, execution)["failures"])

    def test_extraneous_model_keys_fail_closed(self):
        wrong = response()
        wrong["sales"] = [120, 0, 140]
        self.assertEqual(smoke.score_response(smoke.SCENARIOS[4], wrong, {"invoked": False})["failures"],
                         ["response_schema"])


if __name__ == "__main__":
    unittest.main()
