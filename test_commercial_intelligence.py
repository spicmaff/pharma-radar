from copy import deepcopy
import math
import unittest

import commercial_intelligence as ci
from commercial_examples import synthetic_case


class CommercialContracts(unittest.TestCase):
    def setUp(self):
        self.case = synthetic_case()

    def change(self, path, value):
        self.case = ci.set_parameter(self.case, path, value)

    def test_calendar_independent_closed_form_every_month(self):
        r = ci.evaluate_case(self.case)
        for t, row in enumerate(r['monthly'], 1):
            expected = 10*min(t, 6)
            self.assertAlmostEqual(row['starts'], 10)
            self.assertAlmostEqual(row['delivered_units'], expected)
            self.assertAlmostEqual(row['revenue_rub'], expected*40000)
        self.assertAlmostEqual(r['annual'][0]['delivered_units'], 570)
        self.assertAlmostEqual(r['annual'][1]['delivered_units'], 720)
        self.assertAlmostEqual(r['finance']['starts'], 600)
        independently = -30000000+sum((10*min(t, 6)*30000-500000)/1.12**(t/12) for t in range(1, 61))
        self.assertAlmostEqual(r['finance']['npv_rub'], independently, places=6)
        self.assertFalse(r['approval'])
        self.assertFalse(r['commercial_ranking_eligible'])
        self.assertEqual(r['forecast_status'], 'not_validated')

    def test_zero_access_not_unknown(self):
        self.change('channels.synthetic_payer.access_fraction', 0)
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['finance']['revenue_rub'], 0)
        self.assertLess(r['finance']['npv_rub'], -30000000)
        self.assertEqual(r['recommendation']['action_code'], 'redesign_or_decline_scenario')

    def test_missing_population_never_uses_teaching_defaults(self):
        self.case['inputs']['eligible_new_per_year'] = ci.unknown('patients/year')
        r = ci.evaluate_case(self.case)
        self.assertIsNone(r['finance']['revenue_rub'])
        self.assertIsNone(r['finance']['npv_rub'])
        self.assertEqual(r['status'], 'insufficient_inputs')

    def test_missing_cost_preserves_revenue_but_not_profit(self):
        self.case['inputs']['variable_cost_rub'] = ci.unknown('RUB/unit')
        r = ci.evaluate_case(self.case)
        self.assertGreater(r['finance']['revenue_rub'], 0)
        self.assertIsNone(r['finance']['npv_rub'])
        self.assertEqual(r['recommendation']['action_code'], 'collect_cost_and_price_inputs')

    def test_late_launch_and_tail_into_next_year(self):
        self.change('inputs.launch_month', 12)
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['annual'][0]['starts'], 10)
        self.assertEqual(r['annual'][0]['delivered_units'], 10)
        self.assertEqual(r['monthly'][12]['continuing'], 10)
        self.change('inputs.launch_month', 70)
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['finance']['starts'], 0)
        self.assertEqual(r['finance']['revenue_rub'], 0)
        self.assertLess(r['finance']['npv_rub'], 0)

    def test_pack_calendar_february_leap_year(self):
        self.case['model']['start_month'] = '2028-01'
        self.case['model']['treatment_mode'] = 'daily_pack'
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['monthly'][1]['days'], 29)
        self.assertAlmostEqual(r['monthly'][1]['delivered_units'], 20*29*4/56)

    def test_cell_is_episode_not_six_monthly_packs(self):
        self.case['model']['treatment_mode'] = 'one_time_episode'
        self.case['sku']['unit_type'] = 'episode'
        self.case['modality'] = 'cell'
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['annual'][0]['delivered_units'], 120)
        self.assertIn('Исходный клеточный материал', r['production']['requirements'][0])

    def test_backlog_stock_cannot_be_recruited_twice(self):
        self.case['model']['include_backlog'] = True
        self.change('inputs.eligible_new_per_year', 0)
        self.change('inputs.eligible_backlog', 100)
        self.change('inputs.backlog_monthly_hazard', 1)
        r = ci.evaluate_case(self.case)
        self.assertLessEqual(r['finance']['starts'], 60+1e-8)
        self.assertGreater(r['finance']['starts'], 59)

    def test_opening_cohort_uses_conditional_survival(self):
        self.change('inputs.eligible_new_per_year', 0)
        self.case['persistence'] = ci.assumption([1, .8, .4, .2], 'fraction', 'Синтетическая выживаемость на лечении')
        self.case['opening_cohorts'] = [{'channel_id': 'synthetic_payer', 'age_months': 1,
                                        'patients': ci.assumption(80, 'patients', 'Переходящие активные пациенты')}]
        r = ci.evaluate_case(self.case)
        self.assertAlmostEqual(r['monthly'][0]['active'], 40)
        self.assertAlmostEqual(r['monthly'][1]['active'], 20)
        self.assertAlmostEqual(r['monthly'][2]['active'], 0)

    def test_overlapping_channel_partition_rejected(self):
        c = deepcopy(self.case['channels'][0])
        c['id'] = 'duplicate_population'
        self.case['channels'].append(c)
        with self.assertRaises(ValueError):
            ci.evaluate_case(self.case)

    def test_mixed_channels_conserve_population_and_capacity(self):
        self.case['channels'][0]['inputs']['population_fraction']['value'] = .4
        c = deepcopy(self.case['channels'][0])
        c['id'] = 'second'
        c['inputs']['population_fraction']['value'] = .6
        self.case['channels'].append(c)
        self.change('inputs.start_capacity_monthly', 5)
        r = ci.evaluate_case(self.case)
        for row in r['monthly']:
            self.assertAlmostEqual(row['starts'], 5)
            self.assertAlmostEqual(sum(c['starts'] for c in row['channels']), row['starts'])
        self.assertEqual(r['monthly'][0]['channels'][0]['starts'], 2)

    def test_budget_caps_new_starts_and_preserves_existing_priority(self):
        self.change('channels.synthetic_payer.monthly_budget_rub', 900000)
        r = ci.evaluate_case(self.case)
        for row in r['monthly']:
            self.assertLessEqual(row['payer_spend_rub'], 900000+1e-7)
        self.assertEqual(r['monthly'][2]['starts'], 0)
        self.assertAlmostEqual(r['monthly'][2]['delivered_units'], 20)

    def test_underfunded_opening_courses_are_explicit(self):
        self.case['opening_cohorts'] = [{'channel_id': 'synthetic_payer', 'age_months': 0,
                                        'patients': ci.assumption(100, 'patients', 'Переходящие курсы')}]
        self.change('channels.synthetic_payer.monthly_budget_rub', 450000)
        r = ci.evaluate_case(self.case)
        self.assertGreater(r['finance']['funding_shortfall_units'], 0)
        self.assertEqual(r['recommendation']['action_code'], 'resolve_delivery_capacity')

    def test_receivable_delay_and_terminal_receivables(self):
        self.change('inputs.receivable_delay_months', 2)
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['monthly'][0]['cash_collected_rub'], 0)
        self.assertEqual(r['monthly'][1]['cash_collected_rub'], 0)
        self.assertEqual(r['monthly'][2]['cash_collected_rub'], r['monthly'][0]['revenue_rub'])
        self.assertAlmostEqual(r['finance']['terminal_receivables_rub'], sum(z['revenue_rub'] for z in r['monthly'][-2:]))
        self.assertAlmostEqual(r['finance']['revenue_rub'], r['finance']['cash_collected_rub']+r['finance']['terminal_receivables_rub'])

    def test_price_access_patent_and_cost_change_decision(self):
        before = ci.evaluate_case(self.case)
        self.assertEqual(before['recommendation']['action_code'], 'consider_route_under_assumptions')
        for path, value in [('inputs.net_price_rub', 30000), ('channels.synthetic_payer.access_fraction', .25),
                            ('inputs.patent_entry_month', 37), ('inputs.variable_cost_rub', 25000)]:
            with self.subTest(path=path):
                result = ci.compare_cases(self.case, ci.set_parameter(self.case, path, value))
                self.assertLess(result['delta']['npv_rub'], 0)
                self.assertTrue(result['route_changed'])
                self.assertEqual(result['after_recommendation']['action_code'], 'redesign_or_decline_scenario')

    def test_rights_and_clinical_block_not_offset_by_price(self):
        self.change('inputs.net_price_rub', 1000000)
        self.change('gates.license_ru', False)
        r = ci.evaluate_case(self.case)
        self.assertGreater(r['finance']['npv_rub'], 0)
        self.assertEqual(r['recommendation']['action_code'], 'resolve_route_constraints')
        self.change('gates.clinical_benefit_risk', False)
        self.assertEqual(ci.evaluate_case(self.case)['recommendation']['action_code'], 'clinical_hold')

    def test_unknown_rights_never_become_permission(self):
        self.case['gates']['license_ru'] = ci.unknown('boolean')
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['recommendation']['action_code'], 'resolve_route_evidence')
        self.assertFalse(r['recommendation']['implementation_allowed'])

    def test_zero_upfront_negative_margin_not_sustained_payback(self):
        self.change('inputs.upfront_rub', 0)
        self.change('inputs.variable_cost_rub', 50000)
        p = ci.evaluate_case(self.case)['finance']['payback']
        self.assertEqual(p['first_month'], 0)
        self.assertIsNone(p['sustained_month'])
        self.assertEqual(p['status'], 'outside_horizon')

    def test_unit_nan_boolean_and_survival_rejected(self):
        mutations = [('inputs.net_price_rub', True), ('inputs.net_price_rub', float('nan')),
                     ('channels.synthetic_payer.access_fraction', 1.1), ('inputs.launch_month', 2.5)]
        for path, value in mutations:
            with self.subTest(path=path), self.assertRaises(ValueError):
                ci.evaluate_case(ci.set_parameter(self.case, path, value))
        self.case['persistence']['value'] = [1, .5, .6]
        with self.assertRaises(ValueError):
            ci.evaluate_case(self.case)

    def test_observed_future_source_and_other_cohort_excluded(self):
        self.case['sources'] = [{'id': 's', 'url': 'https://example.test/record', 'locator': 'row 1',
                                 'sha256': 'a'*64, 'document_date': '2027-01-01', 'available_by': '2027-01-01', 'retrieved_at': '2027-01-02'}]
        self.case['inputs']['eligible_new_per_year'] = {'value': 1000, 'unit': 'patients/year', 'status': 'observed',
                                                     'scope': dict(self.case['scope']), 'source_ids': ['s']}
        r = ci.evaluate_case(self.case)
        self.assertIsNone(r['finance']['npv_rub'])
        self.assertIn('после', r['inputs']['inputs.eligible_new_per_year']['reason'])
        self.case['sources'][0].update(document_date='2026-01-01', available_by='2026-01-02', retrieved_at='2026-01-03')
        self.case['inputs']['eligible_new_per_year']['scope']['cohort_id'] = 'other'
        self.assertIsNone(ci.evaluate_case(self.case)['finance']['npv_rub'])

    def test_counterfactual_cannot_keep_observed_status(self):
        revised = ci.set_parameter(self.case, 'inputs.net_price_rub', 12345)
        self.assertEqual(revised['inputs']['net_price_rub']['status'], 'assumption')
        self.assertEqual(revised['inputs']['net_price_rub']['source_ids'], [])
        self.assertNotEqual(ci.canonical_hash(self.case), ci.canonical_hash(revised))

    def test_competitor_changes_only_from_entry_month(self):
        self.case['competition_events'] = [{'month': 13, 'label': 'Синтетический конкурент',
            'share_multiplier': ci.assumption(.5, 'fraction', 'Условное замещение'),
            'price_multiplier': ci.assumption(.75, 'fraction', 'Условное снижение цены')}]
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['monthly'][11]['starts'], 10)
        self.assertEqual(r['monthly'][12]['starts'], 5)
        self.assertEqual(r['monthly'][12]['net_price_rub'], 30000)
        self.assertEqual(r['monthly'][12]['continuing'], 50)

    def test_funnel_unknown_stage_is_not_imputed(self):
        r = ci.population_funnel(10000, [{'label': 'stage', 'denominator': 'all diagnoses', 'fraction': .2},
                                        {'label': 'biomarker', 'denominator': 'eligible stage', 'fraction': None}])
        self.assertEqual(r['steps'][0]['remaining'], 2000)
        self.assertIsNone(r['eligible'])

    def test_risk_tree_keeps_failure_costs(self):
        self.case['risk_paths'] = {'mutually_exclusive_exhaustive': True, 'paths': [
            {'id': 'success', 'probability': ci.assumption(.25, 'fraction', 'Синтетическое допущение'), 'uses_operating_ledger': True, 'stage_flows': []},
            {'id': 'failure', 'probability': ci.assumption(.75, 'fraction', 'Синтетическое допущение'), 'uses_operating_ledger': False,
             'stage_flows': [{'id': 'failure_development', 'basis': 'incremental_to_operating_and_upfront',
                              'month': 12, 'amount': ci.assumption(-1000000, 'RUB', 'Затраты неуспешной ветви')}]}]}
        r = ci.evaluate_case(self.case)
        expected = .25*r['finance']['npv_rub']+.75*(-30000000-1000000/1.12)
        self.assertAlmostEqual(r['finance']['rnpv']['rnpv_rub'], expected, places=6)
        self.assertFalse(r['finance']['rnpv']['implementation_allowed'])
        self.assertNotIn('probabilities_justified', r['finance']['rnpv'])
        self.assertTrue(r['finance']['risk_adjusted_dissent'])
        self.assertEqual(r['recommendation']['action_code'], 'resolve_risk_adjusted_conflict')
        self.case['model']['decision_metric'] = 'rnpv'
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['recommendation']['action_code'], 'redesign_or_decline_scenario')
        self.assertEqual(r['finance']['decision_value_rub'], r['finance']['rnpv']['rnpv_rub'])

    def test_selected_rnpv_is_unknown_without_probability_tree(self):
        self.case['model']['decision_metric'] = 'rnpv'
        r = ci.evaluate_case(self.case)
        self.assertIsNotNone(r['finance']['npv_rub'])
        self.assertIsNone(r['finance']['decision_value_rub'])
        self.assertEqual(r['recommendation']['action_code'], 'collect_risk_inputs')

    def test_float_month_count_rejected_as_contract_error(self):
        self.case['model']['horizon_months'] = 60.0
        with self.assertRaises(ValueError):
            ci.evaluate_case(self.case)

    def test_future_unknown_competitor_price_does_not_erase_patients(self):
        self.case['competition_events'] = [{'month': 13, 'label': 'Цена конкурента неизвестна',
            'share_multiplier': ci.assumption(.5, 'fraction', 'Сценарий'), 'price_multiplier': ci.unknown('fraction')}]
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['monthly'][0]['starts'], 10)
        self.assertEqual(r['monthly'][12]['starts'], 5)
        self.assertIsNotNone(r['monthly'][11]['revenue_rub'])
        self.assertIsNone(r['monthly'][12]['revenue_rub'])
        self.assertIn('competition_events.0.price_multiplier', r['finance']['missing'])
        self.case['competition_events'][0]['month'] = 70
        self.assertIsNotNone(ci.evaluate_case(self.case)['finance']['npv_rub'])

    def test_unknown_competitor_share_preserves_earlier_months(self):
        self.case['competition_events'] = [{'month': 13, 'label': 'Доля неизвестна',
            'share_multiplier': ci.unknown('fraction'), 'price_multiplier': ci.assumption(.5, 'fraction', 'Сценарий')}]
        r = ci.evaluate_case(self.case)
        self.assertEqual(r['status'], 'partial_scenario')
        self.assertEqual(r['monthly'][11]['starts'], 10)
        self.assertIsNone(r['monthly'][12]['starts'])
        self.assertIn('competition_events.0.share_multiplier', r['population']['missing'])

    def test_risk_cannot_add_upfront_twice(self):
        self.case['risk_paths'] = {'mutually_exclusive_exhaustive': True, 'paths': [
            {'id': 'success', 'probability': ci.assumption(1, 'fraction', 'Контроль'), 'uses_operating_ledger': True,
             'stage_flows': [{'id': 'upfront', 'basis': 'incremental_to_operating_and_upfront', 'month': 0,
                              'amount': ci.assumption(-30000000, 'RUB', 'Недопустимый повтор аванса')}]}]}
        with self.assertRaises(ValueError):
            ci.evaluate_case(self.case)

    def test_risk_requires_explicit_costs_even_when_empty(self):
        self.case['risk_paths'] = {'mutually_exclusive_exhaustive': True, 'paths': [
            {'id': 'success', 'probability': ci.assumption(1, 'fraction', 'Контроль'), 'uses_operating_ledger': True}]}
        with self.assertRaises(ValueError):
            ci.evaluate_case(self.case)

    def test_source_backed_marker_includes_additional_investment(self):
        self.case['sources'] = [{'id': 's', 'url': 'https://example.test/synthetic', 'locator': 'synthetic', 'sha256': 'a'*64,
                                 'document_date': '2026-01-01', 'available_by': '2026-01-02', 'retrieved_at': '2026-01-03'}]
        for d in [*self.case['inputs'].values(), *self.case['channels'][0]['inputs'].values(), self.case['persistence']]:
            d.update(status='observed', source_ids=['s'], scope=dict(self.case['scope'], sku_id=self.case['sku']['id']))
        self.assertTrue(ci.evaluate_case(self.case)['source_backed_inputs'])
        self.case['investment'] = [{'month': 12, 'amount': ci.assumption(1000, 'RUB', 'Не подтверждённая сумма')}]
        self.assertFalse(ci.evaluate_case(self.case)['source_backed_inputs'])

    def test_observed_price_requires_exact_sku_not_just_inn(self):
        self.case['sources'] = [{'id': 'price', 'url': 'https://example.test/price', 'locator': 'record', 'sha256': 'b'*64,
                                 'document_date': '2026-01-01', 'available_by': '2026-01-02', 'retrieved_at': '2026-01-03'}]
        d = self.case['inputs']['net_price_rub']
        d.update(status='observed', source_ids=['price'], scope=dict(self.case['scope'], sku_id='different_pack'))
        r = ci.evaluate_case(self.case)
        self.assertIsNone(r['finance']['npv_rub'])
        self.assertIn('SKU', r['inputs']['inputs.net_price_rub']['reason'])
        d['scope']['sku_id'] = self.case['sku']['id']
        self.assertIsNotNone(ci.evaluate_case(self.case)['finance']['npv_rub'])

    def test_common_random_counterfactual_and_reproducibility(self):
        p = {'inputs.net_price_rub': {'distribution': 'uniform', 'low': 35000, 'high': 45000, 'unit': 'RUB/unit'}}
        a = ci.uncertainty(self.case, p, n=20, seed=7, counterfactual={'inputs.variable_cost_rub': 25000})
        b = ci.uncertainty(self.case, p, n=20, seed=7, counterfactual={'inputs.variable_cost_rub': 25000})
        self.assertEqual(a, b)
        self.assertTrue(a['common_random_numbers'])
        self.assertFalse(a['validated_forecast'])
        self.assertLess(a['paired_delta_npv_rub']['mean'], 0)

    def test_uncertainty_units_and_continuous_months_rejected(self):
        with self.assertRaises(ValueError):
            ci.uncertainty(self.case, {'inputs.net_price_rub': {'distribution': 'fixed', 'value': 40000, 'unit': 'USD/pack'}}, n=2)
        with self.assertRaises(ValueError):
            ci.uncertainty(self.case, {'inputs.launch_month': {'distribution': 'uniform', 'low': 1, 'high': 12, 'unit': 'month_index'}}, n=2)
        r = ci.uncertainty(self.case, {'inputs.launch_month': {'distribution': 'fixed', 'value': 1, 'unit': 'month_index'}}, n=2)
        self.assertEqual(r['npv_rub']['count'], 2)


if __name__ == '__main__':
    unittest.main()
