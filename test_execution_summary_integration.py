"""Exercise the summary against actual lab dispatch outputs on a synthetic case.

Uses installed project modules, not external services or a model. The fixture is
an explicitly hypothetical commercial scenario, never market evidence.
"""
from copy import deepcopy
import unittest

from execution_summary import build_execution_summary


class ExecutionSummaryIntegrationTests(unittest.TestCase):
    def test_actual_lab_dispatch_outputs_round_trip_to_summary(self):
        import commercial_bridge
        import commercial_intelligence
        from commercial_examples import synthetic_case
        import lab_capabilities
        card = dict(key="summary-integration-synthetic", name="SYNTHETIC", modality="molecule",
                    evidence={"as_of": "2026-12-04", "focus": None}, conditions=["SYNTHETIC"],
                    context={}, triage={"bucket": "watch"}, policy={}, ncts=[])
        case = synthetic_case()
        case["scope"] = commercial_bridge.scope_for_card(card)
        report = commercial_intelligence.evaluate_case(case)
        runtime = lab_capabilities.attach(card, case, report)
        card["lab_runtime"] = runtime
        before = deepcopy(card)
        view = build_execution_summary(card)
        self.assertEqual(view["counts"]["required"], 2)
        self.assertEqual(view["counts"]["completed"], 2)
        self.assertEqual({i["method_id"] for i in view["items"]}, {"COM-01", "COM-04"})
        self.assertTrue(all(i["status"] == "completed_conditional" for i in view["items"]))
        self.assertEqual(card, before)
        removed = runtime["executions"].pop()
        changed = build_execution_summary(card)
        self.assertEqual(changed["counts"]["completed"], 1)
        self.assertEqual(next(i for i in changed["items"] if i["method_id"] == removed["method_id"])["status"], "invalid_receipt")


if __name__ == "__main__":
    unittest.main()
