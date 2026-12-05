import unittest
from review12 import economic_check,review
from decision_policy_v2 import evaluate
from decision_econ import analyze
class ReviewTests(unittest.TestCase):
 def example(self):
    m={'clinical':45,'regulatory':80}
    ctx=dict(kind='molecule',phase='PHASE2',has_control=True,comparator=False,stopped=False)
    p=evaluate(m,ctx)
    return dict(key='a'*18,name='Example',roles={'NCT00000001':'EXPERIMENTAL'},inputs=[],trace={'hash':'abc'},modality='molecule',metrics=p['metrics'],context=ctx,policy=p,clinical=[],economics=analyze('Example',[],'molecule'),triage=dict(study='NCT00000001',bucket='watch',combined=False),papers={},industry={})
 def test_calc(self):
    a=self.example();e=a['economics']
    self.assertEqual(economic_check(e)['checked'],3)
    e['scenarios'][0]['revenue']+=1
    self.assertTrue(economic_check(e)['errors'])
 def test_reuse(self):
    a=self.example();b=review(a,'i')
    c=review(a,'i',dict(market=55),prior=b)
    self.assertFalse(c['allowed']);self.assertTrue(c['scenario'])
    self.assertEqual([t['id'] for t in c['tasks'] if not t['reused']],['sensitivity','verify','action'])
 def test_invalid(self):
    with self.assertRaises(ValueError):review(self.example(),'i',dict(market=110))
 def test_gate(self):
    a=self.example();a['triage']['bucket']='hold'
    self.assertFalse(review(a,'i')['allowed'])
