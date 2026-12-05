"""Synthetic contract tests for acquisition requirements; no clinical evidence."""
from copy import deepcopy
import unittest
from clinical_criterion_requirements import KEYS, requirements, research_plan


def contract():
    return dict(schema='clinical-intelligence/1', asset='synthetic-test', as_of='2026-01-02',
                evidence_validation=dict(valid=True, errors=[]), calculations=[],
                claims=[dict(id='c1', kind='contrast', scope='candidate', status='published_fact',
                             validated=True, study='SYNTHETIC', population='synthetic population',
                             source=dict(url='https://example.org/synthetic', date='2025-01-02',
                                         locator='synthetic test table'),
                             value=dict(endpoint='OS', estimate=.75, ci_low=.6, ci_high=.95, ci_pct=95, interval_valid=True,
                                        estimand='synthetic treatment-policy OS',time_origin='randomization',
                                        timeframe='12 months',analysis_set='ITT'))])


class ClinicalCriterionRequirementsTests(unittest.TestCase):
    def setUp(self):
        self.card=dict(key='synthetic-test', name='TEST ONLY', metrics={k:100 for k in KEYS})

    def test_exact_twelve_keys_and_every_input_has_actionable_method(self):
        r=requirements()
        self.assertEqual([x['key'] for x in r['criteria']], list(KEYS))
        self.assertEqual(r['criteria_total'], 12)
        for criterion in r['criteria']:
            self.assertTrue(criterion['target_sources'])
            self.assertTrue(criterion['prohibited_substitutions'])
            for item in criterion['required_inputs']:
                self.assertTrue(item['method'])
                self.assertTrue(item['public_query'])
                self.assertTrue(item['accepted_claim_kinds'])

    def test_facts_close_native_inputs_but_never_manufacture_scores(self):
        p=research_plan(self.card, contract())
        clinical=p['criteria'][0]
        self.assertEqual(clinical['status'],'partial')
        self.assertEqual([i['id'] for i in clinical['inputs'] if i['status']=='documented_input'],
                         ['population_estimand','effect','precision'])
        self.assertFalse(p['scores_generated'])
        self.assertTrue(all(c['numeric_score'] is None for c in p['criteria']))
        self.assertTrue(p['tasks'])
        self.assertTrue(all(t['public_query_is_template'] and not t['automatically_execute'] for t in p['tasks']))
        self.assertTrue(all('TEST ONLY' not in t['public_query'] for t in p['tasks']))

    def test_invalid_contract_cannot_fill_inputs(self):
        for mutation in ('invalid','asset','schema'):
            c=contract()
            if mutation=='invalid':c['evidence_validation']['valid']=False
            if mutation=='asset':c['asset']='another-candidate'
            if mutation=='schema':c['schema']='unknown/99'
            result=research_plan(self.card,c)
            self.assertFalse(result['evidence_contract_admitted'])
            self.assertEqual(result['accepted_claim_ids'],[])
            self.assertTrue(all(x['status']=='missing' for x in result['criteria']))

    def test_source_guards_future_no_locator_unvalidated_and_nonfact(self):
        variants=[]
        for change in ('future','future_version','locator','unvalidated','hypothesis','bad_url','unknown_date'):
            c=contract(); claim=c['claims'][0]
            if change=='future':claim['source']['date']='2027-01-01'
            if change=='future_version':claim['source']['version']='2027-01-01'
            if change=='locator':claim['source'].pop('locator')
            if change=='unvalidated':claim['validated']=False
            if change=='hypothesis':claim['status']='hypothesis'
            if change=='bad_url':claim['source']['url']='javascript:alert(1)'
            if change=='unknown_date':claim['source'].pop('date')
            variants.append(c)
        for c in variants:
            self.assertEqual(research_plan(self.card,c)['accepted_claim_ids'],[])

    def test_duplicate_claim_id_is_not_double_counted_or_accepted(self):
        c=contract(); c['claims'].append(deepcopy(c['claims'][0]))
        result=research_plan(self.card,c)
        self.assertEqual(result['accepted_claim_ids'],[])
        self.assertEqual(result['rejected_duplicate_ids'],['c1'])

    def test_safety_requires_patient_counts_not_percentage_or_event_total(self):
        c=contract(); row=c['claims'][0]
        row.update(kind='safety_counts',value=dict(percent=22.0))
        result=research_plan(self.card,c)
        safety=next(v for v in result['criteria'] if v['key']=='safety')
        self.assertIn('toxicity_counts',safety['missing_inputs'])
        row['value']=dict(affected=4,at_risk=20)
        result=research_plan(self.card,c)
        safety=next(v for v in result['criteria'] if v['key']=='safety')
        self.assertNotIn('toxicity_counts',safety['missing_inputs'])
        row['value']=dict(affected=24,at_risk=20)
        self.assertIn('toxicity_counts',next(v for v in research_plan(self.card,c)['criteria']
                                           if v['key']=='safety')['missing_inputs'])

    def test_broken_calculation_lineage_is_not_credited(self):
        c=contract()
        c['calculations']=[dict(id='good',status='calculated',reproducible=True,input_claim_ids=['c1']),
                           dict(id='bad',status='calculated',reproducible=True,input_claim_ids=['unknown']),
                           dict(id='abstain',status='abstained',reproducible=True,input_claim_ids=['c1'])]
        self.assertEqual(research_plan(self.card,c)['reproducible_calculation_ids'],['good'])

    def test_deterministic_pure_function_and_no_use_of_raw_card_flags(self):
        c=contract(); a=deepcopy(c); b=deepcopy(self.card)
        one=research_plan(self.card,c); two=research_plan(self.card,c)
        self.assertEqual(one,two)
        self.assertEqual(a,c); self.assertEqual(b,self.card)
        self.assertFalse(one['raw_card_claims_used'])
        altered=deepcopy(self.card); altered['metrics']={k:None for k in KEYS}
        self.assertEqual(one,research_plan(altered,c))

    def test_derived_precision_closes_input_without_becoming_published_fact(self):
        c=contract()
        c['claims'][0].update(kind='endpoint_proportion',
                             value=dict(endpoint='ORR', events=7, total=20))
        c['calculations']=[dict(id='derived1', operation='binary_single', status='calculated',
                              reproducible=True, evidence_class='reproducible_calculation',
                              input_claim_ids=['c1'],result=dict(status='calculated',
                              estimates=dict(proportion=dict(value=.35,ci=[.18,.57],ci_level=.95,
                              interval_type='confidence_interval'))))]
        r=research_plan(self.card,c)
        clinical=next(v for v in r['criteria'] if v['key']=='clinical')
        precision=next(v for v in clinical['inputs'] if v['id']=='precision')
        self.assertEqual(precision['status'],'calculated_input')
        self.assertEqual(precision['claim_ids'],[])
        self.assertEqual(precision['calculation_ids'],['derived1'])
        self.assertEqual(precision['calculation_input_claim_ids'],['c1'])
        self.assertNotIn('effect',clinical['missing_inputs'])
        self.assertIsNone(clinical['numeric_score'])
        c['calculations'][0]['evidence_class']='model_extrapolation'
        self.assertIn('precision',research_plan(self.card,c)['criteria'][0]['missing_inputs'])

    def test_range_or_credible_interval_cannot_silently_fill_confidence_precision(self):
        c=contract()
        c['claims'][0]['value'].pop('ci_pct')
        c['claims'][0]['value']['interval_valid']=False
        self.assertIn('precision',research_plan(self.card,c)['criteria'][0]['missing_inputs'])
        c['claims'][0].update(kind='endpoint_proportion',
                             value=dict(endpoint='ORR',events=7,total=20))
        c['calculations']=[dict(id='bayes',operation='binary_single',status='calculated',
                              reproducible=True,evidence_class='reproducible_calculation',
                              input_claim_ids=['c1'],result=dict(status='calculated',estimates={
                              'posterior':dict(ci=[.18,.57],ci_level=.95,interval_type='credible_interval')}))]
        self.assertIn('precision',research_plan(self.card,c)['criteria'][0]['missing_inputs'])

    def test_mixed_endpoint_and_safety_inputs_do_not_fill_clinical_precision(self):
        c=contract()
        c['claims'][0].update(kind='endpoint_proportion',value=dict(endpoint='ORR',events=7,total=20))
        c['claims'].append(dict(deepcopy(c['claims'][0]),id='c2',population='different cohort'))
        c['calculations']=[dict(id='mixed',operation='binary_comparison',status='calculated',
                              reproducible=True,evidence_class='reproducible_calculation',
                              input_claim_ids=['c1','c2'],result=dict(status='calculated',estimates={
                              'risk_difference':dict(ci=[-.2,.3],ci_level=.95,interval_type='confidence_interval')}))]
        self.assertIn('precision',research_plan(self.card,c)['criteria'][0]['missing_inputs'])
        for claim in c['claims']:
            claim.update(kind='safety_counts',value=dict(endpoint='SAE',affected=7,at_risk=20))
        self.assertIn('precision',research_plan(self.card,c)['criteria'][0]['missing_inputs'])

    def test_month_precision_sources_use_conservative_last_day(self):
        c=contract(); c['claims'][0]['source']['date']='2026-01'
        self.assertEqual(research_plan(self.card,c)['accepted_claim_ids'],[])
        c['as_of']='2026-01-31'
        self.assertEqual(research_plan(self.card,c)['accepted_claim_ids'],['c1'])

    def test_score_only_payload_cannot_satisfy_any_requirement_kind(self):
        kinds={kind for criterion in requirements()['criteria'] for item in criterion['required_inputs']
                    for kind in item['accepted_claim_kinds']}
        for kind in kinds:
            c=contract();c['claims'][0].update(kind=kind,value={'score':70})
            result=research_plan(self.card,c)
            self.assertTrue(all(v['status']=='missing' for v in result['criteria']),kind)
        for criterion in requirements()['criteria']:
            for item in criterion['required_inputs']:
                self.assertIn('required_value_fields',item)

    def test_risk_of_bias_requires_domains_with_grounds_and_locators(self):
        c=contract();row=c['claims'][0];row.update(kind='risk_of_bias')
        domains=('randomization','deviations_from_intended_interventions','missing_outcome_data',
                 'outcome_measurement','selective_reporting')
        row['value']=dict(tool='RoB 2',overall_judgement='some_concerns',
                          domains={d:dict(judgement='some_concerns',rationale='synthetic test basis',
                                          source_locator='synthetic '+d) for d in domains})
        clinical=research_plan(self.card,c)['criteria'][0]
        self.assertNotIn('bias_assessment',clinical['missing_inputs'])
        row['value']['domains']['randomization'].pop('source_locator')
        self.assertIn('bias_assessment',research_plan(self.card,c)['criteria'][0]['missing_inputs'])
        row['value']['domains']={'total_score':70}
        self.assertIn('bias_assessment',research_plan(self.card,c)['criteria'][0]['missing_inputs'])

    def test_ru_market_access_requires_territory_and_consistent_counts(self):
        c=contract();row=c['claims'][0]
        row.update(kind='market_access',value=dict(territory='RU',population='synthetic population',
                   period='2025',eligible_denominator=100,treated_numerator=30))
        market=next(v for v in research_plan(self.card,c)['criteria'] if v['key']=='market')
        self.assertNotIn('access',market['missing_inputs'])
        row['value']['treated_numerator']=101
        self.assertIn('access',next(v for v in research_plan(self.card,c)['criteria']
                                   if v['key']=='market')['missing_inputs'])
        row['value']['treated_numerator']=30;row['value']['territory']='US'
        self.assertIn('access',next(v for v in research_plan(self.card,c)['criteria']
                                   if v['key']=='market')['missing_inputs'])

    def test_requirements_return_deep_copies(self):
        a=requirements(); a['criteria'][0]['required_inputs'][0]['id']='mutation'
        self.assertNotEqual(requirements()['criteria'][0]['required_inputs'][0]['id'],'mutation')

if __name__=='__main__':
    unittest.main()
