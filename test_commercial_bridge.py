from copy import deepcopy
import tempfile
import unittest

import commercial_bridge as cb
import commercial_intelligence as ci
from commercial_examples import synthetic_case


def card():
    return {'key': '1234567890abcdef12', 'name': 'Candidate X', 'conditions': ['specified indication'], 'modality': 'molecule',
            'economics': {'as_of': '2026-12-04', 'indication_cases': []},
            'evidence': {'as_of': '2026-12-04', 'focus': 'NCT00000000'}, 'context': {'stopped': False, 'comparator': False},
            'policy': {'leader': 'license_import', 'eligible_routes': ['license_import'], 'implementation': {'allowed': False},
                       'scenarios': [{'id': 'license_import', 'admission': {'ready_for_review': True}}]},
            'triage': {'bucket': 'watch', 'why': 'Need clinical evidence'}, 'metrics': {'economics': None}}


class BridgeTests(unittest.TestCase):
    def fixture(self):
        c, s = card(), synthetic_case()
        s['scope'] = cb.scope_for_card(c)
        return c, s

    def test_scaffold_no_universal_revenue(self):
        c = card()
        with tempfile.TemporaryDirectory() as d:
            r = cb.attach(c, data_root=d)
        self.assertIsNone(r['commercial']['finance']['npv_rub'])
        self.assertIsNone(r['commercial']['finance']['revenue_rub'])
        self.assertIsNone(r['metrics']['economics'])
        self.assertNotIn('commercial', c)
        self.assertIsNone(r['policy']['leader'])

    def test_explicit_recalculation_changes_policy_without_mutating_card(self):
        c, s = self.fixture()
        before = deepcopy(c)
        r = cb.recalculate(c, s, {'inputs.net_price_rub': 30000})
        self.assertTrue(r['comparison']['route_changed'])
        self.assertIsNone(r['policy']['leader'])
        self.assertEqual(r['policy']['commercial_decision']['action_code'], 'redesign_or_decline_scenario')
        self.assertFalse(r['persisted'])
        self.assertEqual(c, before)

    def test_positive_cashflow_cannot_override_stopped_study(self):
        c, s = self.fixture()
        c['context']['stopped'] = True
        r = cb.attach(c, s)
        self.assertEqual(r['commercial']['recommendation']['action_code'], 'clinical_scope_hold')
        self.assertFalse(r['policy']['implementation']['allowed'])
        self.assertEqual(r['triage']['bucket'], 'watch')
        self.assertIsNone(r['policy']['leader'])

    def test_clinical_hold_blocks_all_routes_not_only_evaluated_route(self):
        c, s = self.fixture()
        c['context']['stopped'] = True
        c['policy']['leader'] = 'own_development'
        c['policy']['eligible_routes'] = ['own_development']
        c['policy']['scenarios'] = [{'id': 'own_development', 'robust': True, 'admission': {'ready_for_review': True}}]
        c['policy']['disagreement'] = {'robust': True}
        c['policy']['text'] = 'Old saved priority'
        r = cb.attach(c, s)
        self.assertIsNone(r['policy']['leader'])
        self.assertEqual(r['policy']['eligible_routes'], [])
        self.assertFalse(r['policy']['scenarios'][0]['robust'])
        self.assertFalse(r['policy']['scenarios'][0]['admission']['ready_for_review'])
        self.assertEqual(r['policy']['prior_text'], 'Old saved priority')
        self.assertEqual(r['policy']['text'], r['commercial']['recommendation']['text'])
        self.assertEqual(cb.attach(r, s)['policy'], r['policy'])

    def test_negative_scenario_replaces_stale_strategy_sentence(self):
        c, s = self.fixture()
        c['policy']['text'] = 'Positive economics justify licensing'
        r = cb.recalculate(c, s, {'inputs.net_price_rub': 30000})
        self.assertIsNone(r['policy']['leader'])
        self.assertEqual(r['policy']['prior_text'], c['policy']['text'])
        self.assertEqual(r['policy']['text'], r['commercial']['recommendation']['text'])

    def test_other_cohort_date_or_territory_fails_binding(self):
        for key in ('candidate_id', 'cohort_id', 'territory', 'as_of'):
            c, s = self.fixture()
            s['scope'][key] = 'unrelated'
            with self.subTest(key=key), self.assertRaises(ValueError):
                cb.attach(c, s)

    def test_local_input_is_specific_to_scope_and_asof(self):
        a = cb.scope_for_card(card())
        c = card()
        c['conditions'] = ['different indication']
        b = cb.scope_for_card(c)
        self.assertNotEqual(cb.input_filename(a), cb.input_filename(b))

    def test_html_escapes_all_values(self):
        c, s = self.fixture()
        c['name'] = '<script>alert(1)</script>'
        s['scope'] = cb.scope_for_card(c)
        r = cb.attach(c, s)
        r['commercial']['scope']['indication'] = '<img src=x onerror=alert(1)>'
        html = cb.render_html(r['commercial'])
        self.assertNotIn('<img src=x', html)
        self.assertIn('&lt;img', html)
        self.assertIn('Коммерческое досье', html)


if __name__ == '__main__':
    unittest.main()
