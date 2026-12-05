"""The same dossier can contain verified measurements and no calibrated strategy scores."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import decision_clinic
import decision_industry
from decision_metric_coverage import describe, summary
from decision_policy_v2 import KEYS, evaluate
from dossier_evidence import build
from review14 import review
from test_candidate_arm_scope import trial
from test_decision_clinic import N, DATE


def card(combination=False):
    raw, outcome = trial()
    protocol = raw['protocolSection']
    protocol['conditionsModule'] = {'conditions':['Breast Cancer']}
    protocol['eligibilityModule'] = {'sex':'ALL', 'minimumAge':'18 Years'}
    outcome['analyses'][0]['groupIds'] = ['0', '2']
    events = raw['resultsSection']['adverseEventsModule']
    events['eventGroups'].append(dict(id='E1', title='Candidate', seriousNumAffected=0, seriousNumAtRisk=11))
    if combination:
        ai = protocol['armsInterventionsModule']
        ai['interventions'].append(dict(name='Backbone', armGroupLabels=['Candidate']))
        ai['armGroups'][0]['interventionNames'].append('Drug: Backbone')
    study = decision_clinic._parse(raw,N,DATE)
    clinical = dict(decision_clinic.summarize(study,'Candidate'), nct=N, role='EXPERIMENTAL', conditions=study['conditions'])
    subject = {'key':'asset','name':'Candidate'}
    evidence = build(subject, [clinical], {N:study}, {}, N, DATE)
    paper = dict(pmid='3211', date=DATE, url='https://pubmed.ncbi.nlm.nih.gov/3211/', matched_ncts=[N])
    profile = dict(subject, triage=dict(study=N,combined=combination), clinical=[clinical], evidence=evidence,
                   papers={'papers':[paper], 'cutoff':DATE}, metrics=dict.fromkeys(KEYS))
    return profile, study


class Coverage(unittest.TestCase):
    def test_scoped_measurements_and_zero_utility_are_independent(self):
        a, _ = card()
        before = deepcopy(a)
        c = describe(a)
        self.assertEqual(a,before)
        self.assertEqual((c['candidate_contrasts'], c['candidate_safety_groups'], c['focus_papers']), (1,1,1))
        self.assertEqual((c['documented_criteria'], c['scored_count'], c['criteria_total']), (3,0,12))
        self.assertTrue(all(x['reason'] for x in c['criteria']))
        self.assertEqual({x['key'] for x in c['criteria'] if x['state']=='documented'}, {'clinical','safety','literature'})
        self.assertEqual({x['key'] for x in c['criteria']}, set(KEYS))
        self.assertEqual((c['registry_contrasts'], c['registry_safety_groups']), (1,2))
        observation = next(o for o in c['observations'] if o['kind']=='safety_counts' and o['scope']=='candidate')
        self.assertEqual((observation['value']['affected'],observation['value']['at_risk'],observation['value']['percent']), (0,11,0))
        observation = next(o for o in c['observations'] if o['kind']=='contrast')
        self.assertEqual((observation['value']['ratio_unit'],observation['value']['estimate']),('1',1.4))
        self.assertIn('outcomeMeasures[0]',observation['source']['locator'])
        self.assertNotIn('observations', summary(c))
        report = evaluate(a['metrics'], {}, evidence=a['evidence'])
        self.assertEqual(report['eligible_routes'], ['comparative_review'])
        self.assertTrue(all(row['score'] is None for row in report['scenarios']))
        self.assertIsNone(report['leader'])

    def test_regimen_other_population_and_paper_list_do_not_grade_candidate(self):
        a, _ = card(combination=True)
        a['papers']['papers'][0]['matched_ncts'] = ['NCT99999999']
        c = describe(a)
        self.assertEqual((c['regimen_contrasts'],c['regimen_safety_groups']), (1,1))
        self.assertEqual((c['candidate_contrasts'],c['candidate_safety_groups'],c['documented_criteria'],c['scored_count']), (0,0,0,0))
        self.assertEqual(next(r['state'] for r in c['criteria'] if r['key']=='literature'),'context')
        a, study = card()
        a['clinical'][0]['conditions'] = ['Another population']
        c = describe(a)
        self.assertEqual((c['candidate_contrasts'], c['candidate_safety_groups']), (0,0))
        e = build(a, a['clinical'], {N:study}, {}, N, DATE)
        self.assertEqual(e['claims'], [])
        self.assertEqual(e['studies'][0]['indications'], ['Breast Cancer'])
        a, study = card()
        a['clinical'][0]['cohort'] = {'sex':'FEMALE','minimumAge':'60 Years'}
        self.assertEqual(build(a, a['clinical'], {N:study}, {}, N, DATE)['claims'], [])

    def test_bibliography_deduplicates_an_article_and_requires_point_in_time(self):
        a, _ = card()
        p = a['papers']['papers'][0]
        a['papers']['papers'] += [dict(p), dict(p, pmid='234',url='https://pubmed.ncbi.nlm.nih.gov/234/',indexed='2099-01-01'),
                                  dict(p, pmid='54321',url='https://pubmed.ncbi.nlm.nih.gov/123/'),
                                  dict(p, url='https://example.com/3211/',pmid='12')]
        self.assertEqual((describe(a)['focus_papers'], describe(a)['papers_total']), (1,5))

    def test_unscoped_archive_scores_have_their_original_status_and_zero_is_known(self):
        a, _ = card()
        a.pop('evidence')
        a['clinical'][0].pop('registry_observations',None)
        a['metrics']['clinical'] = 0
        c = describe(a)
        self.assertFalse(c['scope_available'])
        self.assertIsNone(c['registry_contrasts'])
        self.assertEqual((c['legacy_score_count'],c['scored_count'],c['candidate_contrasts']), (1,1,0))
        self.assertEqual(next(r['state'] for r in c['criteria'] if r['key']=='clinical'), 'legacy_score')

    def test_supported_monotherapy_is_not_a_component_gap_in_another_arm(self):
        a,_ = card()
        a['triage']['combined'] = True
        finding = next(v for v in review(a)['findings'] if v['code']=='component')
        self.assertEqual(finding['severity'],'caution')
        self.assertIn('прямое сравнение',finding['text'])


class FDAIdentity(unittest.TestCase):
    def test_bound_salt_lookup_and_dated_regimens(self):
        good = ('218881','NDA','2025-09-25','Lilly','001','TABLET;ORAL','IMLUNESTRANT TOSYLATE')
        unrelated = ('000123','NDA','2022-05-01','Other','001','TABLET;ORAL','IMLUNESTRANT TOSYLATE')
        other_form = ('218881','NDA','2025-09-25','Lilly','002','INJECTION','IMLUNESTRANT TOSYLATE')
        index = {'imlunestrant tosylate':[good,unrelated,other_form]}
        with patch.object(decision_industry,'_get',side_effect=lambda key,fn:(index,'2026-12-02') if key=='da' else ({},None)):
            def report(name, date, disease='Breast Cancer'):
                return decision_industry.analyze(name,'molecule',[disease],[],date)
            before = report('imlunestrant','2025-09-24')['regulatory']
            self.assertEqual((before['metrics']['fda_matches'],before.get('documented_actions')), (0,None))
            original = report('imlunestrant','2025-09-25')
            self.assertEqual(original['regulatory']['metrics']['applications'], ['218881'])
            self.assertEqual(original['production']['metrics']['forms'], ['TABLET;ORAL'])
            first = original['regulatory']['documented_actions']
            self.assertEqual([x['regimen'] for x in first],[['imlunestrant']])
            self.assertEqual(first[0]['status'],'approved')
            current = report('imlunestrant','2026-09-18','Bladder Cancer')['regulatory']
            self.assertEqual(current['metrics']['fda_matches'],1)
            self.assertIsNone(current['metrics']['rf_registered'])
            self.assertEqual([x['submission'] for x in current['documented_actions']], ['ORIG','SUPPL'])
            self.assertEqual([x['regimen'] for x in current['documented_actions']],
                             [['imlunestrant'],['imlunestrant','abemaciclib']])
            for action in current['documented_actions']:
                self.assertIn('ESR1',action['population'])
                self.assertIn('молочной железы',action['population'])
                self.assertEqual(action['applicability'],'requires_cohort_and_regimen_review')
                self.assertTrue(action['source']['url'].startswith('https://www.fda.gov/'))
            for separate in ('imlunestrant + abemaciclib','imlunestrant sodium','imlunestrant 200 mg'):
                self.assertEqual(report(separate,'2026-10-01')['regulatory']['metrics']['fda_matches'],0)

    def test_archive_projection_keeps_the_saved_zero(self):
        a,_ = card()
        a.update(name='Imlunestrant',industry={'regulatory':{'metrics':{'fda_matches':0}}})
        a['evidence']['as_of']='2025-10-01'
        c = describe(a)
        self.assertEqual(len(c['regulatory_actions']),1)
        self.assertEqual(a['industry']['regulatory']['metrics']['fda_matches'],0)
        self.assertEqual(next(r['state'] for r in c['criteria'] if r['key']=='regulatory'), 'context')
        self.assertEqual(c['scored_count'],0)


if __name__ == '__main__':
    unittest.main()
