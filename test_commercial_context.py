from fractions import Fraction
import unittest

import commercial_context as context


class PublicExamples(unittest.TestCase):
    def test_exact_oral_courses_and_inventory_rounding(self):
        case = next(c for c in context.catalog()['cases'] if c['candidate_id'] == 'olaparib')
        examples = {x['id']: x for x in context.recompute_examples(case)}
        self.assertEqual(examples['olaparib_28_days']['calculation']['packs'], '2')
        self.assertEqual(examples['olaparib_30_days']['calculation']['packs'], '3')
        self.assertEqual(examples['olaparib_60_days_continuous']['calculation']['packs'], '5')
        self.assertTrue(all(x['drug_cost_rub'] is None for x in examples.values()))

    def test_weight_vial_rounding_changes_quantity_not_estimated_price(self):
        case = next(c for c in context.catalog()['cases'] if c['candidate_id'] == 'trastuzumab_deruxtecan')
        rows = context.recompute_examples(case)
        self.assertEqual([x['calculation']['packs'] for x in rows], ['16', '20'])
        self.assertEqual(Fraction(rows[1]['calculation']['packs'])/Fraction(rows[0]['calculation']['packs']), Fraction(5, 4))
        self.assertFalse(case['source_scope_conflicts'][0]['withdrawal_inferred'])
        self.assertFalse(case['source_scope_conflicts'][0]['auto_deny_HER2_low'])

    def test_wrong_trial_same_target_not_merged(self):
        wrong = {'name': 'CD19/CD22-CAR T cells', 'ncts': ['NCT00000000']}
        self.assertEqual(context.for_card(wrong, '2026-12-04'), [])
        right = dict(wrong, ncts=['NCT06213636'])
        rows = context.for_card(right, '2026-12-04')
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]['case']['trial_context']['enrollment_may_be_used_for_market_size'])
        self.assertEqual(rows[0]['physical_calculations'], [])

    def test_future_snapshot_not_available_in_historical_replay(self):
        card = {'name': 'olaparib', 'ncts': ['NCT01081951']}
        self.assertEqual(context.for_card(card, '2025-01-01'), [])
        self.assertEqual(len(context.for_card(card, '2026-12-04')), 1)
        self.assertEqual(context.for_card({'name': 'olaparib', 'ncts': ['NCT00000000']}, '2026-12-04'), [])


if __name__ == '__main__':
    unittest.main()
