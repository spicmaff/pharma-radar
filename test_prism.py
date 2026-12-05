import unittest
import prism
def card():
 return {'papers':{'status':'ok','papers':[{'matched_ncts':['a']}]},'triage':{'study':'a'},'clinical':[dict(nct=k,role=r,status_trial='COMPLETED',metrics=dict(randomized=True,primary_numeric=1,comparative_analyses=1,safety_reported=True)) for k,r in [('a','EXPERIMENTAL'),('b','ACTIVE_COMPARATOR'),('c','SHARED')]]}
class Prism(unittest.TestCase):
 def test_separate(self):
    v=prism.contexts(card());self.assertEqual([x['task'] for x in v],['effect','control','identity']);self.assertEqual([x['linked'] for x in v],[1,0,0])
 def test_wait(self):
    a=card();a['clinical'][0]['metrics']={};self.assertEqual(prism.contexts(a)[0]['task'],'wait')
 def test_stop(self):
    a=card();a['clinical'][0]['status_trial']='TERMINATED';self.assertEqual(prism.contexts(a)[0]['task'],'stop')
 def test_skipped(self):
    a=card();a['papers']={'status':'skipped'};self.assertIsNone(prism.contexts(a)[0]['linked'])
 def test_safety(self):
    a=card();a['clinical'][0]['metrics']['safety_reported']=False;self.assertEqual(prism.contexts(a)[0]['task'],'safety')
 def test_bad_key(self):
    with self.assertRaises(ValueError):prism.get('a'*32,'')
 def test_full_is_not_repeated(self):
    from unittest.mock import patch
    with patch.object(prism,'get',return_value={'gate':{'deep':True}}),patch.object(prism.h,'make') as make:
        with self.assertRaises(ValueError):prism.deepen('a'*32,'a'*18)
        make.assert_not_called()
