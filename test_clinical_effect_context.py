"""Semantic controls for the read-only effect-context projection.

Small synthetic contracts below test the projection, not clinical validity.
The real-case test uses the existing admitted publication fixture pipeline.
"""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from clinical_effect_context import build_effect_context


def example(kind='contrast'):
    return dict(schema='clinical-intelligence/1', asset='fixture-asset',
                as_of='2026-12-04', contract_hash='a'*64,
                assessments={}, calculations=[], claims=[
                    dict(id='claim-1', study='NCT00000001', kind=kind,
                         scope='regimen', status='published_fact', validated=True,
                         population=['Condition label'], source=dict(
                             url='https://example.org/public-study', date='2024-01-01',
                             version='2024-01-01', locator='Table 2', source_sha256='b'*64),
                         value=dict(endpoint='OS', measure='HR', candidate_arm='A plus B',
                                    other_arm='C', analysis_set='ITT',
                                    timeframe='Up to 36 months', orientation='not_verified'))])


class EffectContextTests(unittest.TestCase):
    def test_explicit_values_have_paths_without_component_attribution(self):
        result = build_effect_context(example())
        row = result['entries'][0]
        self.assertEqual(row['attribution_scope'], 'regimen')
        self.assertIn('whole_regimen_not_individual_component', row['interpretation_flags'])
        self.assertEqual(row['dimensions']['treatment']['value'], 'A plus B')
        self.assertEqual(row['dimensions']['treatment']['input_paths'], ['/claims/0/value/candidate_arm'])
        self.assertEqual(row['dimensions']['population']['status'], 'reported_input')
        self.assertIn('не подтверждает полноту', row['dimensions']['population']['note'])
        self.assertEqual(row['source']['locator'], 'Table 2')

    def test_randomization_and_alignment_do_not_invent_estimand(self):
        contract = example()
        contract['claims'][0]['value']['comparison'] = dict(
            randomized=True, estimand_aligned=True, complete_followup=True,
            same_timeframe=True, safety_estimand='treatment_policy_fixed_horizon')
        row = build_effect_context(contract)['entries'][0]
        for key in ('estimand', 'intercurrent_strategy', 'time_origin'):
            self.assertEqual(row['dimensions'][key]['status'], 'unknown')
            self.assertIsNone(row['dimensions'][key]['value'])
        self.assertIn('alignment_flag_is_not_estimand_description', row['interpretation_flags'])

    def test_unknown_direction_is_distinct_from_explicit_direction(self):
        contract = example()
        unknown = build_effect_context(contract)['entries'][0]
        self.assertEqual(unknown['dimensions']['ratio_orientation']['value'], 'not_verified')
        self.assertEqual(unknown['dimensions']['ratio_orientation']['status'], 'unknown')
        contract['claims'][0]['value']['orientation'] = 'first_arm_over_second_arm'
        known = build_effect_context(contract)['entries'][0]
        self.assertEqual(known['dimensions']['ratio_orientation']['status'], 'reported_input')
        self.assertNotIn('ratio_direction_not_verified_from_input', known['interpretation_flags'])

    def test_calendar_cutoff_does_not_become_followup_origin(self):
        contract = example('published_endpoint')
        value = contract['claims'][0]['value']
        value.update(timeframe='2023-11-20', timepoint_months=36, metric='survival_probability')
        row = build_effect_context(contract)['entries'][0]
        self.assertEqual(row['dimensions']['timeframe']['value'], '2023-11-20')
        self.assertEqual(row['dimensions']['landmark_timepoint']['value'], 36)
        self.assertEqual(row['dimensions']['landmark_timepoint']['unit'], 'months')
        self.assertIsNone(row['dimensions']['time_origin']['value'])
        self.assertIn('calendar_date_is_not_followup_horizon', row['interpretation_flags'])

    def test_study_assessor_is_not_assigned_to_each_endpoint(self):
        contract = example('safety_counts')
        contract['assessments']['cohort'] = dict(
            endpoint_assessor='Investigator for ORR; BICR for an earlier PFS analysis')
        row = build_effect_context(contract)['entries'][0]
        self.assertEqual(row['dimensions']['endpoint_assessor']['status'], 'unknown')
        self.assertEqual(row['study_context']['endpoint_assessor']['status'], 'study_context')
        contract['claims'][0]['value']['endpoint_assessor'] = 'Central adjudication of this endpoint'
        row = build_effect_context(contract)['entries'][0]
        self.assertEqual(row['dimensions']['endpoint_assessor']['value'], 'Central adjudication of this endpoint')
        self.assertEqual(row['dimensions']['endpoint_assessor']['input_paths'], ['/claims/0/value/endpoint_assessor'])

    def test_global_assessor_is_not_borrowed_across_studies(self):
        contract = example()
        contract['assessments']['cohort'] = dict(endpoint_assessor='Study one investigator')
        other = deepcopy(contract['claims'][0])
        other.update(id='claim-2', study='NCT00000002')
        contract['claims'].append(other)
        result = build_effect_context(contract)
        self.assertTrue(all(not row['study_context'] for row in result['entries']))
        self.assertEqual(result['summary']['distinct_reported_study_ids'], 2)

    def test_unknown_study_is_not_an_independent_trial_identifier(self):
        contract = example()
        contract['claims'][0]['study'] = None
        row2 = deepcopy(contract['claims'][0])
        row2['id'] = 'claim-2'
        contract['claims'].append(row2)
        result = build_effect_context(contract)
        self.assertEqual(result['summary']['distinct_reported_study_ids'], 0)
        self.assertEqual(result['summary']['unknown_study_claims'], 2)

    def test_explicit_intercurrent_map_is_preserved(self):
        contract = example()
        definition = dict(treatment_discontinuation='treatment_policy',
                          subsequent_systemic_therapy='hypothetical')
        contract['claims'][0]['value'].update(
            intercurrent_strategy=definition, estimand='Explicit protocol description',
            time_origin='randomization')
        row = build_effect_context(contract)['entries'][0]
        self.assertEqual(row['dimensions']['intercurrent_strategy']['value'], definition)
        self.assertEqual(row['dimensions']['intercurrent_strategy']['status'], 'reported_input')
        self.assertEqual(row['dimensions']['time_origin']['value'], 'randomization')

    def test_zero_counts_and_zero_timepoint_are_not_missing(self):
        contract = example('safety_counts')
        contract['claims'][0]['value'] = dict(
            endpoint='Severe CRS', events=0, total=15, timepoint_months=0,
            comparison=None, intercurrent_strategy=False)
        row = build_effect_context(contract)['entries'][0]
        self.assertEqual(row['dimensions']['summary_measure']['status'], 'structural_summary')
        self.assertEqual(row['dimensions']['summary_measure']['value'], 'participant_proportion')
        self.assertEqual(row['dimensions']['landmark_timepoint']['value'], 0)
        self.assertEqual(row['dimensions']['landmark_timepoint']['status'], 'reported_input')
        self.assertEqual(row['dimensions']['intercurrent_strategy']['status'], 'unknown')
        self.assertNotIn('comparator', row['dimensions'])

    def test_censored_event_accounting_is_not_called_binomial_risk(self):
        contract = example('survival_event_accounting')
        contract['claims'][0]['value'] = dict(endpoint='OS', events=50, total=100)
        row = build_effect_context(contract)['entries'][0]
        self.assertEqual(row['dimensions']['summary_measure']['value'], 'censored_event_accounting')
        self.assertIn('не бинарная вероятность', row['dimensions']['summary_measure']['note'])

    def test_no_mutation_stable_view_and_changed_input_fingerprint(self):
        contract = example()
        contract['calculations'] = [dict(id='calc-1', input_claim_ids=['claim-1'])]
        before = deepcopy(contract)
        result = build_effect_context(contract)
        self.assertEqual(contract, before)
        self.assertEqual(result, build_effect_context(contract))
        self.assertEqual(result['input_contract_hash'], contract['contract_hash'])
        self.assertEqual(result['entries'][0]['related_calculation_ids'], ['calc-1'])
        contract['claims'][0]['value']['analysis_set'] = 'Safety'
        changed = build_effect_context(contract)
        self.assertNotEqual(result['input_fingerprint'], changed['input_fingerprint'])
        for key in ('scientific_certainty_assessed', 'pooling_authorized',
                    'causal_effect_authorized', 'strategy_scores_changed'):
            self.assertIs(changed[key], False)

    def test_nonclinical_or_unadmitted_claims_cannot_fill_context(self):
        contract = example()
        other = deepcopy(contract['claims'][0])
        other.update(id='claim-2', kind='net_price')
        contract['claims'].append(other)
        contract['claims'][0]['validated'] = False
        result = build_effect_context(contract)
        self.assertEqual(result['entries'], [])
        self.assertEqual(result['summary']['skipped_claims'],
                         dict(non_clinical_claim=1, not_admitted_source_claim=1))

    def test_malformed_identity_and_nonfinite_input_fail(self):
        for changed in (dict(schema='wrong'), dict(contract_hash=''), dict(claims=None)):
            contract = example()
            contract.update(changed)
            with self.assertRaises(ValueError):
                build_effect_context(contract)
        contract = example()
        contract['claims'].append(deepcopy(contract['claims'][0]))
        with self.assertRaises(ValueError):
            build_effect_context(contract)
        contract = example()
        contract['claims'][0]['value']['estimate'] = float('nan')
        with self.assertRaises(ValueError):
            build_effect_context(contract)

    def test_network_contrast_keeps_explicit_treatment_and_comparator(self):
        contract = example('network_contrast')
        contract['claims'][0]['value'] = dict(
            treatment='Treatment A', comparator='Treatment B', endpoint='OS',
            metric='logHR', orientation='treatment_over_comparator')
        row = build_effect_context(contract)['entries'][0]
        self.assertEqual(row['dimensions']['treatment']['value'], 'Treatment A')
        self.assertEqual(row['dimensions']['treatment']['input_paths'], ['/claims/0/value/treatment'])
        self.assertEqual(row['dimensions']['comparator']['value'], 'Treatment B')
        self.assertEqual(row['dimensions']['summary_measure']['value'], 'logHR')

    def test_five_public_cases_preserve_facts_and_calculations(self):
        import clinical_intelligence as clinical
        fixture = json.loads((Path(__file__).parent / 'fixtures/clinical_intelligence_cases.json').read_text())
        claim_count = calculations = ratios = 0
        for case in fixture['cases']:
            with self.subTest(case=case['case_id']):
                contract = clinical.analyze_case(case, fixture['sources'])
                self.assertTrue(clinical.validate_contract(contract, recompute=True)['valid'])
                before = deepcopy(contract)
                view = build_effect_context(contract)
                self.assertEqual(contract, before)
                self.assertEqual(len(view['entries']), len(contract['claims']))
                self.assertEqual(view['summary']['distinct_reported_study_ids'], 1)
                for entry in view['entries']:
                    for key in ('estimand', 'intercurrent_strategy', 'time_origin'):
                        self.assertEqual(entry['dimensions'][key]['status'], 'unknown')
                    if entry['kind'] == 'contrast':
                        ratios += 1
                        self.assertEqual(entry['dimensions']['ratio_orientation']['value'], 'first_arm_over_second_arm')
                claim_count += len(contract['claims'])
                calculations += len(contract['calculations'])
        self.assertEqual((claim_count, calculations, ratios), (75, 40, 7))


if __name__ == '__main__':
    unittest.main()
