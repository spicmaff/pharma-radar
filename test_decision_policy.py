from copy import deepcopy
from itertools import product
from unittest import TestCase
from decision_policy import example, dispatch
def joint():
 return dict(id='M20-sequential',inputs=dict(utilities={'defer':[0]*4,'proceed':[-40,-40,-40,60]},probabilities=[.25]*4,
   studies=[dict(id='left',signals=['n','n','y','y'],cost=6,duration_days=1),dict(id='right',signals=['n','y','n','y'],cost=6,duration_days=1)],
   available_days=2,budget=12,population=1,policy_version='unit/1',unit='test',perspective='company',allowed_actions=['defer','proceed'],preferences_declared=True,common_currency_and_year=True))
class Policy(TestCase):
 def result(self,x):
  v=dispatch(x);self.assertEqual(v['status'],'conditional',v);self.assertFalse(v['commercial_release']);self.assertEqual(len(v['receipt_sha256']),64);return v['result']
 def no(self,x):
  v=dispatch(x);self.assertEqual(v['status'],'abstained',v);self.assertIsNone(v['result'])
 def test_mandatory(self):
  for x in [*dispatch({})['examples'].values(),joint()]:
   self.assertEqual(self.result(x),self.result(deepcopy(x)))
   for key in ('inputs','context'):
    for name in x.get(key,{}):
     c=deepcopy(x);c[key].pop(name);self.no(c)
   c=deepcopy(x);c.get('context',c['inputs'])['preferences_declared']=False;self.no(c)
   c=deepcopy(x);c.get('context',c['inputs'])['allowed_actions']=[];self.no(c)
 def test_m16(self):
  for a,b in product([.5,1,2,5],[-30,0,5,20]):
   x=example('M16');x['inputs']['utilities']={k:[a*v+b for v in row] for k,row in x['inputs']['utilities'].items()}
   v=self.result(x);self.assertEqual(v['scenario_selection'],['A']);self.assertEqual(v['expected'],{'A':4*a+b,'B':3*a+b})
   x['inputs']['probabilities']=None;self.no(x);x['context']['rule']='maximin'
   self.assertEqual(self.result(x)['scenario_selection'],['B'])
   x['context']['allowed_actions']=['A'];self.assertEqual(self.result(x)['scenario_selection'],['A'])
 def test_m17(self):
  for bounds,answer in [([0,1],.5),([.5,1],1),([.5,.5],.5),([0,.5],0),([.25,1],2/3)]:
   x=example('M17');x['inputs']['weight_bounds']=bounds;v=self.result(x)
   self.assertAlmostEqual(v['rank1']['A'],answer)
   for k in ('A','B'):self.assertAlmostEqual(v['rank1'][k]+v['rank2'][k],1)
   for k in ('rank1','rank2'):self.assertAlmostEqual(sum(v[k].values()),1)
   self.assertIsNone(v['mcse']);self.assertIsNone(v['seed'])
  x['context']['weight_law']='unknown';self.no(x)
 def test_m18(self):
  x=example('M18');v=self.result(x);self.assertEqual((v['flexible'],v['committed']),(5,2))
  x['context']['signal_date']='2027-04-01';self.assertEqual(self.result(x)['flexible'],2)
  x['context']['information']=['same']*2;x['context']['signal_date']='2027-01-01';self.assertEqual(self.result(x)['flexible'],2)
  x['context']['exercise_date']='2028-01-01';self.no(x)
  for u,v in product(range(-4,5),repeat=2):
   x=example('M18');x['inputs']['exercise']=[u,v]
   answer=self.result(x)
   self.assertEqual(answer['flexible'],max((a*u+b*v)/2 for a,b in product([0,1],repeat=2)))
   self.assertGreaterEqual(answer['option_increment'],0)
 def test_m19(self):
  x=example('M19');r=self.result(x);self.assertEqual(r['worst_regret'],{'A':6,'B':4});self.assertEqual(r['robust_actions'],[])
  self.assertEqual(r['last_acceptable_level'],{'A':0,'B':None})
  for a,b in product([-100000,0,100000],repeat=2):
   y=deepcopy(x);y['inputs']['utilities']['A'].append(a);y['inputs']['utilities']['B'].append(b);y['context']['nested_sets'].append([0,1,2])
   v=self.result(y)
   self.assertEqual(v['worst_regret'],{'A':max(6,b-a),'B':max(4,a-b)})
  x['context']['nested_sets']=[[0],[1]];self.no(x)
  x=example('M19');x['context']['scenario_coverage']=False;self.no(x)
 def test_m20(self):
  x=example('M20');r=self.result(x);self.assertEqual((r['evpi'],r['evsi'],r['enbs']),(5,5,-1));self.assertFalse(r['global_stop_proven'])
  x['inputs']['study_cost']=0
  for i,j in product(range(11),repeat=2):
   x['inputs']['signals_given_state']=[[i/10,1-i/10],[j/10,1-j/10]]
   r=self.result(x);self.assertAlmostEqual(r['evsi'],abs(i-j)/2);self.assertGreaterEqual(r['evsi'],-1e-10);self.assertLessEqual(r['evsi'],r['evpi']+1e-10)
  x['context']['duration_days']=10;self.no(x)
 def test_joint(self):
  x=joint();r=self.result(x);self.assertEqual(r['expected_net'],6);self.assertEqual(r['tree']['query'],'left')
  self.assertEqual(r['tree']['available_query_gain'],{'left':6,'right':6})
  self.assertFalse(r['scientific_sufficiency'])
  x['inputs']['budget']=11;self.assertEqual(self.result(x)['expected_net'],0)
  x=joint();x['inputs']['available_days']=1;self.assertIsNone(self.result(x)['tree']['query'])
  x=joint();x['inputs']['studies'][1]['signals']=['n','n','y','y'];self.assertEqual(self.result(x)['increment_vs_stop'],0)
  x=joint();x['inputs']['studies'][0]['duration_days']=0;self.no(x)

