"""Numerical regression, workload and scope checks for bounded decision-policy calculations."""
from copy import deepcopy
import json
import unittest

from decision_lab import execute
from decision_policy import dispatch,example


class Precision(unittest.TestCase):
    def result(self,body):
        before=deepcopy(body)
        r=dispatch(body)
        self.assertEqual(r['status'],'conditional',r)
        self.assertFalse(r['commercial_release'])
        self.assertFalse(r['expert_signature_verified'])
        self.assertEqual(before,body)
        self.assertEqual(json.loads(json.dumps(r,allow_nan=False)),r)
        return r['result']

    def deny(self,body):
        r=dispatch(body)
        self.assertEqual(r['status'],'abstained',r)
        self.assertIsNone(r['result'])
        self.assertNotIn('receipt_sha256',r)
        return r['reason']

    def test_affine_utility_and_minimax(self):
        x=example('M16')
        for a,b in [(1,10**14),(.000000000000001,0),(1,-10**14)]:
            x['inputs']['utilities']={'A':[a*10+b,-2*a+b],'B':[3*a+b,3*a+b]}
            r=self.result(x)
            self.assertEqual(r['eu_actions'],['A'])
            self.assertEqual(r['maximin_actions'],['B'])
        x=example('M19')
        x['inputs']['utilities']={'A':[10**14,0],'B':[0,10**14+1]}
        self.assertEqual(self.result(x)['minimax_actions'],['B'])

    def test_decimal_tie_and_near_tie(self):
        x=example('M17')
        x['inputs'].update(criteria={'A':[.1,.3],'B':[.2,.2]},weight_bounds=[.5,.5])
        r=self.result(x)
        self.assertEqual(r['tie_probability'],1)
        self.assertEqual(r['rank1'],{'A':.5,'B':.5})
        x['inputs']['criteria']['A'][1]=.3000000000000001
        self.assertEqual(self.result(x)['rank1'],{'A':1,'B':0})
        x=example('M17')
        x['inputs']['criteria']={'A':[1e14,0],'B':[0,1e-12]}
        r=self.result(x)
        self.assertGreater(r['rank1']['B'],0)
        self.assertEqual(r['rank2']['A'],r['rank1']['B'])

    def test_partial_information_tie_exact(self):
        x=example('M18')
        x['inputs'].update(exercise=[.1,.3],abandon=[.2,.2])
        x['context']['information']=['same','same']
        r=self.result(x)
        self.assertEqual(r['policy'][0]['actions'],['exercise','abandon'])
        self.assertEqual(r['option_increment'],0)
        x['inputs']['probabilities']=[0,1]
        self.assertEqual(self.result(x)['policy'][0]['actions'],['exercise'])

    def test_uninformative_signal_large_shift(self):
        x=example('M20')
        x['inputs'].update(utilities={'A':[10**14,10**14],'B':[0,0]},
                           signals_given_state=[[.5,.50000000009]]*2,population=10**12)
        z=self.result(x)
        self.assertEqual((z['evpi'],z['evsi'],z['enbs']),(0,0,-6))
        x['inputs']['signals_given_state']=[[.5,.500001]]*2
        self.deny(x)
        x['inputs']['signals_given_state']=[[.5,.5],[1]]
        self.deny(x)

    def test_exact_decimal_probability_guard(self):
        x=example('M20')
        x['inputs']['signals_given_state']=[[1,1e-100],[0,1]]
        self.deny(x)
        x['inputs']['signals_given_state']=[[.9,.1],[.1,.9]]
        x['inputs']['probabilities']=[0,1]
        self.assertEqual(self.result(x)['evsi'],0)

    def test_joint_workload_guard_and_invalid_matrix(self):
        names=[str(i) for i in range(48)]
        x=example('M20')
        x['context']['allowed_actions']=names
        x['inputs'].update(utilities={i:[1]*128 for i in names},probabilities=[1/128]*128,
                           signals_given_state=[[1/128]*128]*128)
        self.assertIn('65 536',self.deny(x))
        x['inputs']['signals_given_state']=[[1]]*128
        self.assertEqual(self.result(x)['evsi'],0)
        x['inputs']['signals_given_state']=[[]]*128
        self.deny(x)
        result=execute('M16',dict(utilities={'A':[1],' A ':[2]},probabilities=[1]))
        self.assertEqual(result['status'],'abstained')

    def test_sequential_limits_and_tiny_gain(self):
        names=[str(i) for i in range(48)]
        b=dict(id='M20-sequential',inputs=dict(utilities={i:[1]*64 for i in names},probabilities=[1/64]*64,
            studies=[dict(id=str(i),cost=0,duration_days=1,signals=['a']*64) for i in range(6)],
            available_days=6,budget=0,population=1,policy_version='test',unit='u',perspective='company',
            allowed_actions=names,preferences_declared=True,common_currency_and_year=True))
        self.assertIn('65 536',self.deny(b))
        b['inputs'].update(allowed_actions=['A','B'],probabilities=[.5,.5],utilities={'A':[1e-12,-1e-12],'B':[0,0]},
                           studies=[dict(id='one',cost=0,duration_days=1,signals=['a','b'])])
        z=self.result(b)
        self.assertEqual(z['tree']['query'],'one')
        self.assertEqual(z['increment_vs_stop'],5e-13)
        b['inputs']['available_days']=0
        self.assertIsNone(self.result(b)['tree']['query'])
