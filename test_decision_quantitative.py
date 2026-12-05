"""FULL calculations retain scope, denominators, precision and the distinction between facts and scenarios."""
from copy import deepcopy
import unittest

import decision_clinic as dc
import decision_econ as econ
from decision_quantitative import analyze
from dossier_evidence import build
from test_candidate_arm_scope import trial
from test_decision_clinic import N, DATE


def packet(single=False):
    raw, outcome = trial()
    protocol = raw['protocolSection']
    protocol['conditionsModule'] = {'conditions':['Breast Cancer']}
    protocol['designModule']['designInfo'].update(interventionModel='SINGLE_GROUP' if single else 'PARALLEL')
    protocol['designModule']['enrollmentInfo'] = {'count':9 if single else 100,'type':'ACTUAL'}
    st = protocol['statusModule']
    st.update(overallStatus='ACTIVE_NOT_RECRUITING',primaryCompletionDateStruct={'date':'2024-06-11','type':'ACTUAL'},
              completionDateStruct={'date':'2028-07','type':'ESTIMATED'})
    safety = raw['resultsSection']['adverseEventsModule']
    outcome['analyses'][0]['groupIds'] = ['0','2']
    safety['eventGroups'] = [dict(id='E1',title='Candidate',seriousNumAffected=10,seriousNumAtRisk=50),
                             dict(id='E2',title='Placebo',seriousNumAffected=5,seriousNumAtRisk=50)]
    if single:
        interventions=protocol['armsInterventionsModule']
        interventions.update(armGroups=interventions['armGroups'][:1],interventions=interventions['interventions'][:1])
        st.pop('resultsFirstPostDateStruct',None);raw.pop('resultsSection',None)
    current=dc._parse(raw,N,DATE)
    current['source_sha256']='a'*64
    clinical = dict(dc.summarize(current,'Candidate'), nct=N,role='EXPERIMENTAL',conditions=current['conditions'],cohort_status='in_scope')
    card=dict(key='x',name='Candidate',clinical=[clinical],triage=dict(study=N,change_if='Проверить публикацию новой таблицы.'),
              research_scope={'cohort_status':{N:'in_scope'},'query':{'end':DATE}})
    card['evidence']=build(card,[clinical],{N:current},{},N,DATE)
    return card,{N:current}


class Quantitative(unittest.TestCase):
    def test_paired_risks_and_newcombe_interval(self):
        card,studies=packet()
        prior=deepcopy(card); q=analyze(card,studies); self.assertEqual(card,prior)
        r=q['clinical']['risks']; self.assertEqual([(v['scope'],v['affected'],v['at_risk']) for v in r],[('candidate',10,50),('comparator',5,50)])
        self.assertAlmostEqual(r[0]['ci95'][0],11.243751,places=5)
        self.assertEqual(r[0]['source']['source_sha256'],'a'*64)
        d,=q['clinical']['differences']; self.assertEqual(d['difference_pp'],10)
        self.assertAlmostEqual(d['ci95_pp'][0],-4.343178591209202,places=10)
        self.assertAlmostEqual(d['ci95_pp'][1],24.209715781408725,places=10)
        self.assertEqual(len(set(d['claim_ids'])),2)
        self.assertFalse(q['affects_strategy_scores'] or q['clinical']['pooled'])
        self.assertEqual(q['clinical']['reported_effects'][0]['value']['ratio_unit'],'1')

    def test_without_parallel_common_source_and_matching_scope_omit_difference(self):
        for kind in ('crossover','foreign_version','unverified','mixed','missing','protocol_integrity','no_provenance'):
            card,studies=packet()
            if kind=='crossover': studies[N]['design']='CROSSOVER'
            if kind=='foreign_version': studies[N]['source_sha256']='b'*64
            if kind=='unverified': studies[N]['protocol_integrity']={'reason':'verification required'}
            if kind=='mixed': card['research_scope']['cohort_status'][N]='mixed_indications'
            if kind=='missing': card['evidence']['claims']=[c for c in card['evidence']['claims'] if c['scope']!='comparator']
            if kind=='protocol_integrity': card['research_scope']['cohort_status'][N]='protocol_verification'
            if kind=='no_provenance': del studies[N]['source_sha256']
            with self.subTest(kind=kind):
                q=analyze(card,studies); self.assertEqual(q['clinical']['differences'],[])
                if kind in ('mixed','unverified','protocol_integrity'):
                    self.assertFalse(q['clinical']['risks'])
                if kind in ('unverified','protocol_integrity'):
                    self.assertEqual(q['clinical']['protocols'],[])
                    self.assertIsNone(q['revisit']['milestone'])

    def test_all_trials_keep_their_own_numbers(self):
        card,studies=packet()
        card['triage']['study']='NCT99999999'
        q=analyze(card,studies)
        self.assertEqual(len(q['clinical']['risks']),2)
        self.assertTrue(all(v['study']==N for v in q['clinical']['risks']))

    def test_actual_enrollment_is_not_observed_safety_denominator(self):
        card,studies=packet(True)
        q=analyze(card,studies); self.assertEqual(q['clinical']['risks'],[])
        item,=q['clinical']['design_scenarios']
        self.assertEqual((item['observed_events'],item['assumed_events'],item['assumed_evaluable']), (None,0,9))
        self.assertAlmostEqual(item['upper95_percent'],100*(1-.05**(1/9)))
        self.assertEqual(q['revisit']['milestone']['date'],'2028-07')
        self.assertEqual(q['revisit']['milestone']['precision'],'month')
        self.assertIn('primary_results_missing',q['gap_codes'])
        card['research_scope']['cohort_status'][N]='mixed_indications'
        q=analyze(card,studies)
        self.assertEqual(q['clinical']['design_scenarios'],[])
        self.assertEqual(q['clinical']['protocols'][0]['enrollment_scope'],'whole_protocol')

    def test_future_actual_and_invalid_calendar_dates_are_withheld(self):
        for day,basis,eligible in [('2028-06-22','ESTIMATED',True),('2028-06','ESTIMATED',True),('2028-06-22','ACTUAL',False),
            ('2026-02-31','ACTUAL',False),('2026-13','ESTIMATED',False),('2028-06','',False)]:
            x=dc._milestone({'completionDateStruct':{'date':day,'type':basis}},'completionDateStruct','2026-12-01')
            with self.subTest(day=day,basis=basis):
                self.assertEqual(x is not None,eligible)
                if x: self.assertEqual(x['date'],day)


class ConditionalEconomics(unittest.TestCase):
    @staticmethod
    def report(name='Olaparib', nct='NCT01081951', cutoff='2026-12-04', settings=None):
        return econ.analyze(name,['Ovarian Cancer'],'molecule',settings,[nct],cutoff)['conditional_analysis']

    def test_dated_form_quantities_and_horizons_without_cash_forecast(self):
        x=self.report()
        measured,=x['quantities']
        self.assertEqual(measured['value'],14)
        self.assertIn('locator',measured['source'])
        self.assertIn('поддерживающей',measured['population'])
        self.assertEqual([(r['duration_days'],r['value']) for r in x['scenarios']],[(28,2),(56,4),(84,6)])
        self.assertIsNone(x['forecast']['revenue_rub'])
        self.assertFalse(x['teaching_defaults_used'])
        for other in (self.report(name='Carboplatin'),self.report(nct='NCT02032823'),self.report(cutoff='2020-01-01')):
            self.assertEqual(other['quantities'],[])
            self.assertEqual(other['scenarios'],[])

    def test_no_default_inputs_leak_into_operator_scenarios(self):
        partial=self.report(name='Other',settings={'BASE':{'price':100}})
        self.assertEqual(partial['scenarios'],[])
        inputs=dict(eligible=12,access=1,share=1,launch=1,duration=1,packsPerMonth=1,price=100,
                    unitCost=30,fixed=10,upfront=120)
        x=self.report(name='Other',settings={'BASE':inputs})
        self.assertEqual([r['value'] for r in x['scenarios']],[12,1200,50])
        self.assertEqual(x['scenarios'][1]['sensitivity']['revenue_rub'],[1080,1320])
        self.assertIsNone(x['forecast']['revenue_rub'])
        for row in x['scenarios']:
            self.assertEqual(row['sources'][0]['kind'],'operator_assumption')


if __name__=='__main__':
    unittest.main()
