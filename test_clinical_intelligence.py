"""Scientific-contract admission tests. All numbers here are SYNTHETIC test data."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import decision_clinic as dc
from dossier_evidence import build
from quality_check import digest
from test_candidate_arm_scope import trial
from test_decision_clinic import N, DATE
from test_decision_metric_coverage import card


def prepared():
    profile, study = card()
    study['source_sha256'] = 'a' * 64
    clinical = profile['clinical']
    profile['evidence'] = build(profile, clinical, {N: study}, {}, N, DATE)
    return profile, study


def secondary_raw():
    raw, primary = trial()
    primary['analyses'][0]['groupIds'] = ['0', '2']
    raw['protocolSection']['conditionsModule'] = {'conditions': ['Breast Cancer']}
    endpoint = dict(type='SECONDARY', title='Objective Response Rate',
                    timeFrame='24 weeks', reportingStatus='POSTED',
                    unitOfMeasure='Participants', paramType='COUNT_OF_PARTICIPANTS',
                    groups=[dict(id='G1', title='Candidate'),dict(id='G2', title='Placebo')],
                    denoms=[dict(units='Participants',counts=[dict(groupId='G1',value='20'),
                                                           dict(groupId='G2',value='20')])],
                    classes=[dict(categories=[dict(measurements=[dict(groupId='G1',value='12'),
                                                               dict(groupId='G2',value='4')])])])
    raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'].append(endpoint)
    return raw


def from_raw(raw):
    study = dc._parse(raw,N,DATE)
    study['source_sha256'] = digest(raw)
    c = dict(dc.summarize(study,'Candidate'),nct=N,role='EXPERIMENTAL',
             conditions=study['conditions'],phase=study.get('phase'))
    a = dict(key='synthetic',name='Candidate',kind='molecule',clinical=[c],
             triage={'study':N},metrics={},context={},conditions=study['conditions'])
    a['evidence'] = build(a,[c],{N:study},{},N,DATE)
    return a,study


class ScientificContract(unittest.TestCase):
    def test_scoped_counts_recomputed_and_contract_replays(self):
        a,s = prepared()
        before = deepcopy(a)
        result = ci.analyze(a,{N:s})
        self.assertEqual(a,before)
        self.assertTrue(result['evidence_validation']['valid'])
        self.assertTrue(any(x['operation']=='binary_single' and x['status']=='calculated'
                            for x in result['calculations']))
        self.assertTrue(ci.validate_contract(result,recompute=True)['valid'])
        self.assertFalse(result['decision_projection']['changes_strategy_scores'])
        self.assertTrue(all(x['numeric_score'] is None for x in result['criterion_research']['criteria']))

    def test_no_study_snapshot_no_recomputed_science(self):
        a,_ = prepared()
        result = ci.analyze(a,{})
        self.assertFalse(any(c['status']=='calculated' for c in result['calculations']))
        self.assertIn('normalized_study_snapshot_required',result['gap_codes'])

    def test_tampered_source_version_and_claim_payload_are_not_admitted(self):
        a,s = prepared()
        for change in ('value','date','population'):
            b=deepcopy(a)
            claim=b['evidence']['claims'][0]
            if change=='value':claim['value']['estimate']='0.01'
            if change=='date':claim['source']['date']='2099-01-01'
            if change=='population':claim['population']=['Other disease']
            claim['id']=digest([b['key'],{k:v for k,v in claim.items() if k!='id'}])
            result=ci.analyze(b,{N:s})
            self.assertIn('dossier_evidence_mismatch',result['gap_codes'])
            self.assertNotIn(claim['id'],[c.get('origin_claim_id') for c in result['claims']])

    def test_out_of_scope_cohort_and_comparator_do_not_gain_evidence(self):
        for state in ('mixed_indications','cohort_unverified','registry_unavailable'):
            a,s=prepared()
            a['clinical'][0]['cohort_status']=state
            result=ci.analyze(a,{N:s})
            self.assertEqual(result['claims'],[])
        a,s=prepared()
        a['clinical'][0]['role']='ACTIVE_COMPARATOR'
        self.assertEqual(ci.analyze(a,{N:s})['claims'],[])

    def test_secondary_counts_reach_science_without_reconstructing_percent(self):
        raw=secondary_raw()
        a,s=from_raw(raw)
        result=ci.analyze(a,{N:s})
        selected=[c for c in result['claims'] if c['kind']=='endpoint_proportion']
        self.assertEqual(len(selected),2)
        self.assertEqual({c['value']['events'] for c in selected},{12,4})
        self.assertTrue(all(c['value']['endpoint_type']=='SECONDARY' for c in selected))
        self.assertFalse(any(x.get('number_needed_authorized') for x in result['calculations']))
        for endpoint in [raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][-1]]:
            endpoint.update(paramType='NUMBER',unitOfMeasure='Percentage')
            endpoint['classes'][0]['categories'][0]['measurements'][0]['value']='60'
        a,s=from_raw(raw)
        self.assertFalse(any(c['kind']=='endpoint_proportion' for c in ci.analyze(a,{N:s})['claims']))

    def test_regimen_not_credited_to_component_and_hr_orientation_unknown(self):
        a,s=card(combination=True)
        s['source_sha256']='a'*64
        a['evidence']=build(a,a['clinical'],{N:s},{},N,DATE)
        result=ci.analyze(a,{N:s})
        self.assertTrue(any(c['scope']=='regimen' for c in result['claims']))
        self.assertFalse(result['decision_projection']['candidate_benefit_established'])
        for c in result['claims']:
            if c['kind']=='contrast':
                self.assertEqual(c['value']['orientation'],'not_verified')
        self.assertFalse(any(x.get('benefit_established') for x in result['calculations']))

    def test_zero_safety_not_zero_risk_and_no_enrollment_surrogate(self):
        a,s=prepared()
        result=ci.analyze(a,{N:s})
        one=next(c for c in result['calculations'] if c['operation']=='binary_single')
        self.assertGreater(one['result']['estimates']['proportion']['ci'][1],0)
        a,s=from_raw(secondary_raw())
        s['safety']={}
        s['scientific_results']['adverse_events']={}
        a['clinical'][0]=dict(dc.summarize(s,'Candidate'),nct=N,role='EXPERIMENTAL',conditions=s['conditions'])
        a['evidence']=build(a,a['clinical'],{N:s},{},N,DATE)
        result=ci.analyze(a,{N:s})
        self.assertFalse(any(c['kind']=='safety_counts' for c in result['claims']))

    def test_dangling_and_modified_results_fail_contract(self):
        a,s=prepared()
        result=ci.analyze(a,{N:s})
        result['claims'].clear()
        self.assertFalse(ci.validate_contract(result,recompute=True)['valid'])
        result=ci.analyze(a,{N:s})
        row=next(c for c in result['calculations'] if c['status']=='calculated')
        row['result']['estimates']['forged']=999
        self.assertFalse(ci.validate_contract(result,recompute=True)['valid'])

    def test_stopped_trial_retains_facts_but_blocks_decision(self):
        a,s=prepared()
        s['status']='TERMINATED';s['why_stopped']='Synthetic futility control'
        a['clinical'][0]['status_trial']='TERMINATED'
        a['context']={'stopped':True}
        a['evidence']=build(a,a['clinical'],{N:s},{},N,DATE)
        result=ci.analyze(a,{N:s})
        self.assertTrue(result['claims'])
        self.assertFalse(result['decision_projection']['implementation_allowed'])
        self.assertIn('stopped_protocol',result['gap_codes'])

    def test_finite_json_and_html_has_source_and_research_tasks(self):
        a,s=prepared()
        result=ci.analyze(a,{N:s})
        json.dumps(result,allow_nan=False)
        from clinical_intelligence_report import render
        html=render(result)
        self.assertIn('clinicaltrials.gov',html)
        self.assertIn('Научный',html)
        self.assertIn('12',html)



class AdditionalScientificGuards(unittest.TestCase):
    def test_nonresponse_category_and_subgroup_do_not_become_total_response(self):
        for kind in ('nonresponse','subgroup'):
            raw=secondary_raw()
            endpoint=raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][-1]
            if kind=='nonresponse':
                endpoint['classes'][0]['categories'][0]['title']='No response'
            else:
                endpoint['classes'][0]['title']='Age over 65 years'
            a,s=from_raw(raw)
            result=ci.analyze(a,{N:s})
            self.assertFalse(any(c['kind']=='endpoint_proportion' for c in result['claims']))
            self.assertTrue(any(c['kind']=='published_endpoint' for c in result['claims']))

    def test_policy_rejects_rehashed_calculation_and_other_asset(self):
        from decision_policy_v2 import evaluate
        a,s=prepared()
        contract=ci.analyze(a,{N:s})
        result=evaluate(a['metrics'],{},evidence=a['evidence'],scientific_evidence=contract)
        self.assertIn('scientific_evidence',result)
        self.assertIsNone(result['leader'])
        changed=deepcopy(contract)
        row=next(c for c in changed['calculations'] if c['operation']=='binary_single')
        row['parameters']['ci_level']=.9
        row['id']=digest([changed['asset'],{k:v for k,v in row.items() if k!='id'}])
        changed['contract_hash']=digest({k:v for k,v in changed.items() if k not in {'contract_hash','evidence_validation'}})
        with self.assertRaises(ValueError):
            evaluate(a['metrics'],{},evidence=a['evidence'],scientific_evidence=changed)
        other=dict(a['evidence'],asset='other-asset')
        with self.assertRaises(ValueError):
            evaluate(a['metrics'],{},evidence=other,scientific_evidence=contract)

    def test_research_packet_is_bound_to_cohort_and_source_revision(self):
        a,s=prepared()
        ci.attach(a,{N:s})
        population=a['clinical'][0]['conditions']
        source=deepcopy(a['clinical_intelligence']['claims'][0]['source'])
        template=dict(kind='risk_of_bias',scope='candidate',study=N,population=population,
                      value={'assessment':'SYNTHETIC TEST; not an actual review'},source=source)
        packet=dict(schema='clinical-research-packet/1',
                    binding=dict(asset=a['key'],as_of=DATE,scope_hash=digest(dict(
                        conditions=a.get('conditions'),clinical=[N]))),
                    curator='synthetic-test',public_sources_only=True,claims=[template])
        result=ci.apply_research_packet(a,packet)
        self.assertEqual(a['metrics'],result['metrics'])
        self.assertFalse(result['clinical_intelligence']['criterion_research']['scores_generated'])
        for mutation in ('population','source_version','asset'):
            b=deepcopy(packet)
            if mutation=='population':b['claims'][0]['population']=['Different cancer']
            elif mutation=='source_version':b['claims'][0]['source']['version']='2099-01-01'
            else:b['binding']['asset']='other'
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                ci.apply_research_packet(a,b)

    def test_published_hr_strings_normalize_without_claiming_wald_precision(self):
        a,s=prepared()
        result=ci.analyze(a,{N:s})
        ratios=[c for c in result['calculations'] if c['operation']=='published_ratio']
        self.assertTrue(ratios)
        self.assertTrue(all(c['status']=='calculated' for c in ratios))
        self.assertTrue(all(c['result']['standard_error'] is None for c in ratios))
        self.assertTrue(all('ci_construction_unknown' in c['result']['reason_codes'] for c in ratios))


class ContractSemanticGuards(unittest.TestCase):
    def test_censored_event_accounting_cannot_request_binomial_calculation(self):
        from pathlib import Path
        fixture=json.loads((Path(__file__).parent/'fixtures/clinical_intelligence_cases.json').read_text())
        case=next(c for c in fixture['cases'] if c['study_id']=='EV-302')
        contract=ci.analyze_case(case,fixture['sources'])
        observed=next(c for c in contract['claims'] if c['kind']=='survival_event_accounting')
        result=ci.calculate_request(contract,'binary_single',[observed['id']],{})
        calculation=result['calculations'][-1]
        self.assertEqual(calculation['status'],'abstained')
        self.assertIn('input_claim_kind_incompatible',calculation['result']['reason_codes'])

    def test_render_rechecks_saved_valid_flag_and_interval_semantics(self):
        from clinical_intelligence_report import render,_interval
        a,s=prepared()
        contract=ci.analyze(a,{N:s})
        contract['claims'][0]['value']['injected']=123456789
        self.assertTrue(contract['evidence_validation']['valid'])
        output=render(contract)
        self.assertIn('не прошёл проверку',output)
        self.assertNotIn('123456789',output)
        interval=_interval({'ci':[.1,.2],'ci_level':.99,'interval_type':'credible_interval'},True,'п.п.')
        self.assertIn('99 %',interval)
        self.assertIn('Байесовский',interval)
        self.assertIn('п.п.',interval)
        self.assertNotIn('ДИ',interval)

    def test_packet_cannot_use_population_from_another_study_or_excluded_trial(self):
        a,s=prepared()
        ci.attach(a,{N:s})
        second='NCT99999998'
        a['clinical'].append(dict(nct=second,conditions=['Different disease'],
                                  role='EXPERIMENTAL',cohort_status='mixed_indications'))
        source=deepcopy(a['clinical_intelligence']['claims'][0]['source'])
        packet=dict(schema='clinical-research-packet/1',
                    binding=dict(asset=a['key'],as_of=DATE,scope_hash=digest(dict(
                        conditions=a.get('conditions'),clinical=[N,second]))),
                    curator='synthetic-test',public_sources_only=True,
                    claims=[dict(kind='risk_of_bias',scope='candidate',study=second,
                                 population=a['clinical'][0]['conditions'],
                                 value={'assessment':'SYNTHETIC'},source=source)])
        with self.assertRaises(ValueError):
            ci.apply_research_packet(a,packet)
        a['clinical'][-1]['cohort_status']='in_scope'
        with self.assertRaises(ValueError):
            ci.apply_research_packet(a,packet)


class ScientificInputMeaning(unittest.TestCase):
    @staticmethod
    def real_contract():
        from pathlib import Path
        fixture=json.loads((Path(__file__).parent/'fixtures/clinical_intelligence_cases.json').read_text())
        case=next(c for c in fixture['cases'] if c['study_id']=='EV-302')
        return ci.analyze_case(case,fixture['sources'])

    def test_safety_cannot_be_relabelled_benefit_by_calculation_parameters(self):
        contract=self.real_contract()
        original=next(c for c in contract['calculations'] if c['operation']=='binary_comparison')
        params=dict(original['parameters'],event_type='benefit')
        result=ci.calculate_request(contract,'binary_comparison',original['input_claim_ids'],params)
        self.assertEqual(result['calculations'][-1]['status'],'abstained')
        self.assertIn('event_direction_mismatch',result['calculations'][-1]['result']['reason_codes'])

    def test_same_arm_cannot_be_its_independent_control(self):
        contract=self.real_contract()
        original=next(c for c in contract['calculations'] if c['operation']=='binary_comparison')
        claim_id=original['input_claim_ids'][0]
        result=ci.calculate_request(contract,'binary_comparison',[claim_id,claim_id],original['parameters'])
        self.assertEqual(result['calculations'][-1]['status'],'abstained')
        self.assertIn('duplicate_input_claim',result['calculations'][-1]['result']['reason_codes'])

    def test_two_publications_from_one_trial_cannot_shrink_meta_uncertainty(self):
        a,s=prepared()
        contract=ci.analyze(a,{N:s})
        source=deepcopy(contract['claims'][0]['source'])
        rows=[]
        for i in range(2):
            rows.append(ci._claim(contract['asset'],dict(kind='study_effect_estimate',scope='candidate',
                study=N,population=s['conditions'],source=dict(source,locator='synthetic.table.'+str(i)),
                value=dict(study_id='paper_'+str(i),effect=.1,se=.1,endpoint='OS',estimand='log_HR'))))
        contract['claims'].extend(rows)
        contract=ci._finish(contract,a)
        result=ci.calculate_request(contract,'meta_analysis',[c['id'] for c in rows],{})
        self.assertEqual(result['calculations'][-1]['status'],'abstained')
        self.assertIn('independent_study_identity_not_verified',result['calculations'][-1]['result']['reason_codes'])


if __name__=='__main__':
    unittest.main()
