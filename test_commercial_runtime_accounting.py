"""Real calculator/ordinary finalizer accounting; no invented financial outcome."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import science_runtime as runtime
import unified_decision as unified
from test_integration_science import prepared_card, request, bound_case


class CommercialOutcomeAccounting(unittest.TestCase):
    def setUp(self):
        runtime.clear_cache()

    def test_ordinary_missing_inputs_are_invoked_without_calculated_finance(self):
        card = prepared_card()
        before = deepcopy(card)
        with patch("socket.socket.connect", side_effect=AssertionError("offline only")):
            result = unified.finalize_card(card)
        receipt = next(r for r in result["science_runtime"]["executions"] if r["tool"] == "commercial.evaluate")
        self.assertEqual(result["commercial"]["status"], "insufficient_inputs")
        self.assertTrue(receipt["invoked"])
        self.assertEqual(receipt["outcome"], "insufficient_inputs")
        self.assertEqual(receipt["result_status"], "insufficient_inputs")
        self.assertIsNone(result["commercial"]["finance"]["npv_rub"])
        self.assertFalse(result["unified_decision"]["recommendation"]["implementation_allowed"])
        self.assertEqual(card, before)

    def test_dispatch_and_cache_preserve_real_abstention(self):
        card = prepared_card()
        complete = unified.finalize_card(card)
        case = complete["science_runtime"]["commercial_input"]
        req = request(card, "commercial.evaluate", {"case": case})
        first = runtime.dispatch_request(card, req)
        warm = runtime.dispatch_request(card, req)
        self.assertTrue(first["ok"])
        self.assertTrue(first["receipt"]["invoked"])
        self.assertEqual(first["receipt"]["outcome"], "insufficient_inputs")
        self.assertEqual(warm["receipt"]["status"], "cached")
        self.assertFalse(warm["receipt"]["invoked"])
        self.assertEqual(warm["receipt"]["outcome"], first["receipt"]["outcome"])
        self.assertEqual(warm["result"], first["result"])

    def test_complete_engine_fixture_remains_conditional_scenario(self):
        card = prepared_card()
        result = runtime.dispatch_request(card, request(card, "commercial.evaluate", {"case": bound_case(card)}))
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"]["status"], "scenario")
        self.assertEqual(result["receipt"]["outcome"], "scenario")
        self.assertIsNotNone(result["result"]["finance"]["npv_rub"])
        self.assertFalse(result["implementation_allowed"])
        self.assertEqual(result["result"]["forecast_status"], "not_validated")

    def test_list_sensitivity_is_executed_without_financial_validation_claim(self):
        card = prepared_card()
        result = runtime.dispatch_request(card, request(card, "commercial.sensitivity", {
            "case": bound_case(card), "changes": {"inputs.net_price_rub": [30000, 40000]}}))
        self.assertTrue(result["ok"])
        self.assertIsInstance(result["result"], list)
        self.assertTrue(result["result"])
        self.assertEqual(result["receipt"]["outcome"], "evaluated")
        self.assertIsNone(result["receipt"]["result_status"])
        self.assertEqual(result["evidence_class"], "conditional_computation_not_validated_forecast")


if __name__ == "__main__":
    unittest.main()
