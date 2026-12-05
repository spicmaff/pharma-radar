import unittest
from copy import deepcopy
from review14 import review

N = 'NCT12345678'
OTHER = 'NCT87654321'


def sample():
    analysis = dict(groupIds=['a','b'],paramType='Hazard Ratio',paramValue='.8',
                    ciLowerLimit='.5',ciUpperLimit='1.1',ciPctValue='95',ciNumSides='TWO_SIDED')
    analysis['binding'] = dict(scope='product', candidate_group_id='a', other_group_id='b', candidate_arm='Product',
                               other_arm='Comparator', source_path='resultsSection.outcomeMeasuresModule.outcomeMeasures[0].analyses[0]')
    scope = dict(schema='ctgov-arm-v1', status='matched', candidate='Product', candidate_names=['product'], arms=[
        dict(name='Product', role='EXPERIMENTAL', members=['product'], attribution='product'),
        dict(name='Comparator', role='ACTIVE_COMPARATOR', members=['comparator'], attribution='other')])
    out = dict(title='Endpoint',reporting='POSTED',groups={'a':'Product','b':'Comparator'},analyses=[analysis])
    study = dict(nct=N,role='EXPERIMENTAL',metrics=dict(randomized=True,primary_planned=1),
                 primary=[out],sources=[dict(url='https://clinicaltrials.gov/study/'+N+'?tab=results')],
                 arm_scope=scope, safety=dict(groups=[dict(id='AE1', title='Product', scope='product', protocol_arm='Product',
                     seriousNumAffected=0, seriousNumAtRisk=8, source_path='resultsSection.adverseEventsModule.eventGroups[0]')]))
    paper = dict(pmid='123',date='2025-01-01',url='https://pubmed.ncbi.nlm.nih.gov/123/',matched_ncts=[N])
    return dict(triage=dict(study=N),clinical=[study],papers=dict(papers=[paper],cutoff='2025-01-02'),
                economics=dict(quality=dict(verified_funding=True,verified_market=True)),
                industry=dict(rights=dict(metrics=dict(rf_fto=True)),regulatory=dict(metrics=dict(rf_registered=True)),
                              production=dict(metrics=dict(site_confirmed=True,capacity_confirmed=True))))


def codes(a):
    return {r['code'] for r in review(a)['findings']}


class TestReview(unittest.TestCase):
    def setUp(self):
        self.a = sample()
        self.c = self.a['clinical'][0]
        self.o = self.c['primary'][0]
        self.z = self.o['analyses'][0]

    def test_no_inference_or_mutation(self):
        prior = deepcopy(self.a)
        r = review(self.a)
        self.assertEqual(self.a, prior)
        self.assertEqual(r,review(self.a))
        self.assertEqual(r['status'],'checked')
        self.assertFalse(r['authorized'] or r['product_inference'])
        self.assertEqual(r['metrics']['supported'],1)

    def test_no_borrowing(self):
        self.a['clinical'].append(dict(deepcopy(self.c),nct=OTHER))
        self.c['primary'] = []
        self.a['papers']['papers'][0]['matched_ncts'] = [OTHER]
        self.assertTrue({'effect','paper','incomplete'} <= codes(self.a))
        self.assertEqual(review(self.a)['metrics']['supported'],0)

    def test_p_only_combo(self):
        self.o['groups']['a'] = 'A + B'
        self.o['regimen_analyses'] = [dict(groupIds=['a','b'],pValue='.001')]
        self.o['analyses'] = []
        self.assertTrue({'component','effect'} <= codes(self.a))

    def test_repeated_id(self):
        self.z['groupIds'] = ['a','a']
        self.assertIn('arm_mapping',codes(self.a))
        self.assertEqual(review(self.a)['metrics']['paired'],0)

    def test_conflicts(self):
        self.z.update(ciLowerLimit=2)
        self.c['safety']['groups'][0]['seriousNumAffected'] = 9
        self.c['sources'][0]['url'] = 'https://clinicaltrials.gov/study/'+OTHER
        self.a['papers']['cutoff'] = '2024-12-31'
        self.assertTrue({'source_mismatch','sae_counts','cutoff','interval_order'} <= codes(self.a))
        self.assertEqual(review(self.a)['metrics']['conflicts'],4)
        self.assertEqual(review(self.a)['metrics']['linked'],0)

    def test_dedup(self):
        self.a['papers']['papers'] *= 2
        self.assertEqual(review(self.a)['metrics']['linked'],1)

    def test_local_gate(self):
        self.a['industry']['rights']['metrics']['rf_fto'] = None
        self.a['policy'] = dict(implementation=dict(allowed=True),leader='a',disagreement=dict(robust=False))
        self.assertTrue({'local','authorization','sensitivity'} <= codes(self.a))

    def test_incomplete(self):
        self.assertEqual(review({})['status'],'limited')
        self.z.update(paramValue='nan')
        self.assertIn('effect',codes(self.a))
        self.assertNotIn('interval_order',codes(self.a))

    def test_control(self):
        self.c['role'] = 'ACTIVE_COMPARATOR'
        self.assertIn('role',codes(self.a))
        self.a['roles'] = {N:'EXPERIMENTAL'}
        self.assertIn('mixed_roles',codes(self.a))


if __name__ == '__main__':
    unittest.main()
