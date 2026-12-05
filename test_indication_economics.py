"""Point-in-time RU scenario checks using the public issue-13 protocol and its negative controls."""
import unittest
from decision_econ import analyze


def dossier(name='Olaparib', ncts=('NCT01081951',), as_of='2026-12-03', inputs=None):
    return analyze(name, ['Ovarian Cancer'], 'molecule', inputs, ncts, as_of)


class IndicationEconomicsTests(unittest.TestCase):
    def test_scope_and_point_in_time(self):
        for name, ncts, cutoff in [
            ('Carboplatin', ['NCT01081951'], '2026-12-03'),
            ('Olaparib plus placebo', ['NCT01081951'], '2026-12-03'),
            ('Olaparib', ['NCT02032823'], '2026-12-03'),
            ('Olaparib', ['NCT01081951'], '2020-01-01'),
            ('Olaparib', ['NCT01081951'], None),
        ]:
            with self.subTest(name=name, ncts=ncts, cutoff=cutoff):
                self.assertEqual(dossier(name, ncts, cutoff)['indication_cases'], [])
        record = dossier(ncts=['NCT01081951', 'NCT02032823'])
        self.assertEqual([r['trial_id'] for r in record['indication_cases']], ['NCT01081951'])
        self.assertIsNone(record['forecast']['revenue_rub'])
        self.assertFalse(record['quality']['verified_market'])

    def test_separate_population_and_therapy_stages(self):
        case = dossier()['indication_cases'][0]
        self.assertIn('ответ', case['cohort'].lower())
        self.assertIn('рецидив', case['cohort'].lower())
        self.assertEqual(case['effect_scope'], 'whole_trial_regimen')
        self.assertEqual(case['forecast']['eligible'], None)
        self.assertFalse(case['forecast']['ranking_eligible'])
        refs = {s['id'] for s in case['sources']}
        for option in case['ru_alternatives']:
            self.assertTrue(set(option['source_ids']) <= refs)
            self.assertEqual(option['funding_status'], 'unknown')
        regimen = next(r for r in case['ru_alternatives'] if r['stage']=='induction_then_maintenance')
        self.assertIn('VEGF', regimen['applies_if'])
        early = dossier(as_of='2025-12-01')['indication_cases'][0]
        self.assertFalse(any('bevacizumab_label' in r['source_ids'] for r in early['ru_alternatives']))
        self.assertFalse(any(s['id']=='bevacizumab_label' for s in early['sources']))

    def test_general_statistics_respect_publication_cutoff(self):
        for condition, old, public in [
            ('Alzheimer disease', '2020-12-31', '2021-04-20'),
            ('Type 2 Diabetes', '2021-12-31', '2023-04-21'),
            ('Obesity', '2024-08-31', '2024-09-17'),
            ('Breast Cancer', '2025-01-01', '2026-03-01'),
        ]:
            with self.subTest(condition=condition):
                self.assertEqual(analyze('X', [condition], 'molecule', as_of=old)['context'], [])
                entry = analyze('X', [condition], 'molecule', as_of=public)['context'][0]
                self.assertLessEqual(entry['public_by'], public)
                self.assertFalse(entry['used_in_calculation'])
        dated = analyze('X', [], 'molecule', as_of='2025-01-01')
        self.assertFalse(any('4000202602160009' in s['url'] for s in dated['sources']))

    def test_partial_or_malformed_trial_ids_do_not_match(self):
        for ids in (['NCT01081'], 'NCT01081951-tail', ['NCT010819510']):
            self.assertEqual(dossier(ncts=ids)['indication_cases'], [])

    def test_calendar_price_edit_and_unknown(self):
        params = dict(eligible=120, access=1, share=1, launch=1, duration=2, price=56000)
        custom = lambda row: dossier(inputs={'BASE': row})['indication_cases'][0]
        base = custom(params)
        scenario = base['scenario']
        self.assertEqual(scenario['status'], 'illustrative')
        self.assertEqual(len(scenario['monthly']), 12)
        jan, feb = scenario['monthly'][:2]
        self.assertEqual((jan['starts'], jan['continuing'], jan['tablets']), (10, 0, 1240))
        self.assertEqual((feb['starts'], feb['continuing'], feb['tablets']), (10, 10, 2240))
        self.assertAlmostEqual(jan['packs'], 1240 / 56)
        self.assertAlmostEqual(jan['revenue_rub'], 1240000)
        self.assertAlmostEqual(scenario['annual']['packs'], sum(m['packs'] for m in scenario['monthly']))
        revised = custom(dict(params, price=42000))['scenario']
        self.assertAlmostEqual(revised['annual']['revenue_rub'], .75 * scenario['annual']['revenue_rub'])
        self.assertEqual(revised['annual']['packs'], scenario['annual']['packs'])
        self.assertEqual(revised['annual']['starts'], scenario['annual']['starts'])
        self.assertIsNone(custom(dict(params, price=None))['scenario']['annual']['revenue_rub'])
        self.assertIsNone(custom(dict(params, eligible=None))['scenario']['annual']['packs'])
        self.assertIsNone(base['forecast']['revenue_rub'])

    def test_reviewer_detects_tampered_calendar_and_accepts_unknown(self):
        from review12 import economic_check
        record = dossier()
        check = economic_check(record)
        self.assertEqual((check['checked'], check['total']), (4, 4))
        self.assertFalse(check['verified'])
        record['indication_cases'][0]['scenario']['monthly'][0]['tablets'] += 1
        self.assertIn('NCT01081951', economic_check(record)['errors'])
        partial = economic_check(dossier(inputs={'BASE': {'price': None}}))
        self.assertEqual(partial['indication_calendars'][0]['status'], 'partial')
        self.assertEqual(partial['errors'], [])

    def test_no_live_forecast_from_generic_teaching_inputs(self):
        for condition in ('Breast Cancer', 'Type 2 Diabetes'):
            row = analyze('X', [condition], 'molecule', {'BASE': {'eligible':1000, 'price':40000}})
            self.assertIsNone(row['forecast']['eligible'])
            self.assertIsNone(row['forecast']['revenue_rub'])
            self.assertFalse(row['forecast']['ranking_eligible'])


if __name__ == '__main__':
    unittest.main()
