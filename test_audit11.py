import unittest
from decision_audit import design,strategy
from decision_policy_v2 import evaluate
import decision_geo
class TestAudit(unittest.TestCase):
 def test_role_independent(self):
    for control in (True,False,None):
     p=evaluate({'clinical':40},{'comparator':False,'has_control':control})
     self.assertEqual('competition' in [v['key'] for v in p['modifiers']],control is False)
     self.assertTrue(strategy(p)['passed']);self.assertFalse(p['implementation']['allowed'])
 def test_role_restricted(self):
    p=evaluate({'clinical':40,'market':65},{'comparator':True,'has_control':True})
    self.assertIsNone(p['leader'])
    self.assertFalse(p['disagreement']['robust'])
 def test_missing(self):
    c=[dict(metrics={'comparator':True},nct='1')]
    self.assertIsNone(design(c,'2'));self.assertTrue(design(c,'1'))
 def test_intervention(self):
    for name in ['semaglutide','private case']:
     s=decision_geo._params('US','updates','2026-11-05','2026-12-04',name)
     self.assertEqual('AREA[InterventionName]' in s['query.term'],name=='semaglutide')
     self.assertNotIn('private case',str(s))
 def test_trace_replay(self):
    import decision_hub as h
    from decision_audit import replay
    import copy
    p=evaluate({'clinical':30},{'comparator':False})
    p['method']='MCDA-v2'
    a=dict(aliases=['x'],inputs=[],clinical=[dict(nct='a',metrics=dict(comparator=True))],triage=dict(study='a'),metrics=p['metrics'],policy=p,context=dict(comparator=False),industry={'regulatory':{}},economics={},papers={},checks=[])
    a['trace']=h.trace(a);orig=copy.deepcopy(a)
    b=replay(a);self.assertEqual(a,orig);self.assertTrue(b['policy_view']['changed_weights'])
    self.assertEqual(b['trace'],h.trace(b));self.assertNotIn(['strategy','decision'],b['trace']['edges'])
    a['clinical'][0]['metrics']['comparator']=False
    with self.assertRaises(ValueError):replay(a)
 def test_no_hidden_dates(self):
    import datetime, query_engine as qe
    today=datetime.date(2026,12,4)
    p=qe.params('Найди исследования в РФ за ноябрь 2025 года',today)
    self.assertEqual((p['start'],p['end'],p['countries']),('2025-11-01','2025-11-30',['RU']))
    self.assertEqual(qe.params('на 01.01.2025',today)['end'],'2025-01-01')
