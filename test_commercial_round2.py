"""Focused negative-before and positive controls; synthetic data only."""
import unittest

from checks.compatibility_round2.probe_commercial_boundaries import observations


class CommercialRound2Boundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = observations()

    def test_zero_npv_cannot_change_decline_into_conditional_review(self):
        row = self.rows["zero_npv"]
        self.assertEqual(row["decision_value_rub"], 0)
        self.assertEqual(row["core_action"], "redesign_or_decline_scenario")
        self.assertEqual(row["portfolio_selected"], [])
        self.assertEqual(row["unified_route_status"], "redesign_scenario")
        self.assertEqual(row["unified_action"], "redesign_scenario")
        self.assertIn("zero_conditional_npv", row["unified_constraints"])
        self.assertIsNone(row["policy_leader"])
        self.assertEqual(row["policy_eligible_routes"], [])
        self.assertFalse(row["policy_route_robust"])
        self.assertFalse(row["policy_ready_for_review"])

    def test_zero_rnpv_cannot_change_decline_into_conditional_review(self):
        row = self.rows["zero_rnpv"]
        self.assertEqual(row["decision_value_rub"], 0)
        self.assertEqual(row["rnpv_rub"], 0)
        self.assertEqual(row["core_action"], "redesign_or_decline_scenario")
        self.assertEqual(row["portfolio_selected"], [])
        self.assertEqual(row["unified_route_status"], "redesign_scenario")
        self.assertEqual(row["unified_action"], "redesign_scenario")
        self.assertIn("zero_conditional_rnpv", row["unified_constraints"])
        self.assertIsNone(row["policy_leader"])
        self.assertEqual(row["policy_eligible_routes"], [])
        self.assertFalse(row["policy_route_robust"])
        self.assertFalse(row["policy_ready_for_review"])

    def test_negative_margin_remains_redesign_without_fake_approval(self):
        # Independent arithmetic: 10 new starts/month, six-month continuation:
        # 10 * (1+2+3+4+5+6+6+6+6+6+6+6) = 570 units; margin -1 RUB.
        for metric in ("npv", "rnpv"):
            with self.subTest(metric=metric):
                row = self.rows["negative_" + metric]
                self.assertEqual(row["delivered_units"], 570)
                self.assertEqual(row["decision_value_rub"], -570)
                self.assertEqual(row["core_action"], "redesign_or_decline_scenario")
                self.assertEqual(row["unified_route_status"], "redesign_scenario")
                self.assertEqual(row["unified_action"], "redesign_scenario")
                self.assertEqual(row["portfolio_selected"], [])
                self.assertIn("negative_conditional_" + metric, row["unified_constraints"])
                self.assertIsNone(row["policy_leader"])
                self.assertEqual(row["policy_eligible_routes"], [])

    def test_positive_margin_remains_conditional_with_explicit_assumptions(self):
        for metric in ("npv", "rnpv"):
            with self.subTest(metric=metric):
                row = self.rows["positive_" + metric]
                self.assertEqual(row["decision_value_rub"], 570)
                self.assertEqual(row["core_action"], "consider_route_under_assumptions")
                self.assertEqual(row["unified_route_status"], "conditional_review")
                self.assertEqual(row["unified_action"], "review_conditional_strategy")
                self.assertEqual(row["portfolio_selected"], ["synthetic"])
                self.assertEqual(row["unified_constraints"], [])
                self.assertEqual(row["policy_leader"], "license_import")
                self.assertEqual(row["policy_eligible_routes"], ["license_import"])
                self.assertTrue(row["policy_ready_for_review"])

    def test_unknown_cost_preserves_unknown_profit_and_unresolved_route(self):
        row = self.rows["unknown_cost"]
        self.assertIsNone(row["npv_rub"])
        self.assertIsNone(row["decision_value_rub"])
        self.assertEqual(row["unified_route_status"], "unresolved")
        self.assertEqual(row["unified_action"], "collect_decision_inputs")
        self.assertEqual(row["portfolio_selected"], [])

    def test_unknown_rnpv_is_not_replaced_by_known_positive_npv(self):
        row = self.rows["unknown_rnpv"]
        self.assertEqual(row["npv_rub"], 570)
        self.assertIsNone(row["rnpv_rub"])
        self.assertIsNone(row["decision_value_rub"])
        self.assertEqual(row["core_action"], "collect_risk_inputs")
        self.assertEqual(row["unified_route_status"], "unresolved")
        self.assertEqual(row["portfolio_selected"], [])

    def test_unknown_rights_stay_unknown_with_positive_cashflow(self):
        row = self.rows["unknown_rights"]
        self.assertEqual(row["decision_value_rub"], 570)
        self.assertEqual(row["core_action"], "resolve_route_evidence")
        self.assertEqual(row["unified_route_status"], "unresolved")
        self.assertIn("gate.license_ru", row["unified_unresolved"])
        self.assertEqual(row["portfolio_selected"], [])

    def test_unknown_blocked_and_clinical_gates_keep_priority_at_zero(self):
        for name, status, action in (
            ("zero_unknown_rights", "unresolved", "collect_decision_inputs"),
            ("zero_blocked_rights", "blocked", "collect_decision_inputs"),
            ("zero_clinical_hold", "blocked", "resolve_clinical_blocker"),
        ):
            with self.subTest(case=name):
                row = self.rows[name]
                self.assertEqual(row["decision_value_rub"], 0)
                self.assertEqual(row["unified_route_status"], status)
                self.assertEqual(row["unified_action"], action)
                self.assertIsNone(row["policy_leader"])
                self.assertEqual(row["policy_eligible_routes"], [])
                self.assertFalse(row["policy_route_robust"])
                self.assertFalse(row["policy_ready_for_review"])

    def test_projection_and_portfolio_do_not_mutate_case_or_grant_implementation(self):
        for name, row in self.rows.items():
            with self.subTest(case=name):
                self.assertTrue(row["case_unchanged"])
                self.assertEqual(row["implementation_allowed"], [False, False, False])


if __name__ == "__main__":
    unittest.main()
