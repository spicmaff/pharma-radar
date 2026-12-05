"""Saved science UI status follows actual commercial outcomes, including old receipts."""
from copy import deepcopy
import unittest
import execution_summary as summary
import science_runtime as runtime
import unified_decision as unified
from test_integration_science import prepared_card, request, bound_case


class CommercialExecutionStatus(unittest.TestCase):
    def setUp(self):
        runtime.clear_cache()

    def item(self, req, response):
        card = dict(science_requests=[req], scientific_tool_results=[response])
        before = deepcopy(card)
        result = summary.build_execution_summary(card)
        self.assertEqual(card, before)
        return next(x for x in result['items'] if x['id'].startswith('science:'))

    def missing(self):
        card = prepared_card()
        case = unified.finalize_card(card)['science_runtime']['commercial_input']
        req = request(card, 'commercial.evaluate', {'case': case})
        response = runtime.dispatch_request(card, req)
        self.assertTrue(response['ok'])
        self.assertEqual(response['result']['status'], 'insufficient_inputs')
        return req, response

    def test_real_missing_inputs_are_visible_as_missing(self):
        req, response = self.missing()
        self.assertEqual(self.item(req, response)['status'], 'missing_inputs')
        self.assertIsNone(response['result']['finance']['npv_rub'])

    def test_historical_calculated_receipt_cannot_hide_actual_missing_inputs(self):
        req, response = self.missing()
        response['receipt']['outcome'] = 'calculated'
        response['receipt'].pop('result_status', None)
        self.assertEqual(self.item(req, response)['status'], 'missing_inputs')

    def test_real_conditional_scenario_and_cache_have_conditional_status(self):
        card = prepared_card()
        req = request(card, 'commercial.evaluate', {'case': bound_case(card)})
        first = runtime.dispatch_request(card, req)
        cached = runtime.dispatch_request(card, req)
        self.assertEqual(first['result']['status'], 'scenario')
        self.assertIsNotNone(first['result']['finance']['npv_rub'])
        self.assertEqual(self.item(req, first)['status'], 'completed_conditional')
        self.assertEqual(self.item(req, cached)['status'], 'completed_conditional')
        self.assertFalse(cached['receipt']['invoked'])
        self.assertFalse(first['implementation_allowed'])

    def test_changed_result_still_requires_matching_hash(self):
        req, response = self.missing()
        response['result']['status'] = 'scenario'
        self.assertEqual(self.item(req, response)['status'], 'unknown')


if __name__ == '__main__':
    unittest.main()
