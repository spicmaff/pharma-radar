import itertools
import json
import unittest
from decision_policy_v2 import evaluate
from prism_priority import priority


def card(metrics=None,**ctx):
    policy=evaluate(metrics or {},ctx)
    return dict(policy=policy,metrics=policy['metrics'],context=ctx,triage=dict(bucket='watch'))


def toy(v,ws):
    return dict(policy=dict(metrics=v,scenarios=[dict(id=i,title='Route '+i,weights=dict(zip(v,w))) for i,w in ws.items()]))


class PriorityTests(unittest.TestCase):
    def test_gate(self):
        for ctx,key in [({'stopped':True,'comparator':True},'stopped'),({'comparator':True},'control')]:
            result=priority(card(**ctx))
            self.assertEqual(result['status'],'gate')
            self.assertEqual(result['checks'][0]['key'],key)
            self.assertIsNone(result['checks'][0]['swing'])
        a=card()
        a['triage']['bucket']='resolve'
        self.assertEqual(priority(a)['checks'][0]['key'],'role')
        a=card()
        a['roles']={'n':'UNKNOWN'}
        self.assertEqual(priority(a)['status'],'gate')

    def test_common_values_and_joint(self):
        a=toy(dict(x=None,y=None,z=None),dict(A=[60,30,10],B=[10,30,60]))
        result=priority(a)
        self.assertEqual(result['pairs'],1)
        self.assertEqual([t['swing'] for t in result['checks']],[50,50,0])
        self.assertEqual(result['joint']['swing'],100)
        self.assertEqual(result['joint']['example']['start'],dict(x=0,z=100))

    def test_locked_pair(self):
        a=toy(dict(x=90,y=None),dict(A=[80,20],B=[60,40]))
        self.assertEqual(priority(a)['checks'][0]['swing'],20)
        a=toy(dict(x=100,y=0,z=None),dict(A=[70,10,20],B=[5,70,25]))
        out=priority(a)
        self.assertEqual(out['status'],'settled')
        self.assertEqual(out['excluded'],['B'])
        a=toy(dict(x=100,y=None),dict(A=[60,40],B=[40,60]))
        self.assertEqual(priority(a)['status'],'settled')

    def test_dominated_alternative_removed(self):
        a=toy(dict(x=100,y=0,z=None,t=None),dict(A=[45,5,40,10],B=[45,5,10,40],C=[0,70,0,30]))
        result=priority(a)
        self.assertEqual(result['excluded'],['C'])
        self.assertEqual(result['pairs'],1)
        self.assertEqual(result['checks'][0]['swing'],30)

    def test_witnesses_and_brute_force(self):
        a=card(dict(clinical=78,literature=15,safety=37,market=56,production=66,need=15,regulatory=80),phase='PHASE2',kind='cell')
        original=json.dumps(a)
        result=priority(a)
        self.assertEqual(json.dumps(a),original)
        weights={r['id']:r['weights'] for r in a['policy']['scenarios']}
        missing=result['missing']
        def gap(l,r,s):
            return sum((weights[l][k]-weights[r][k])*x/100 for k,x in s.items())
        candidates=[]
        excluded=set()
        for l,r in itertools.combinations(weights,2):
            gaps=[gap(l,r,{**a['metrics'],**dict(zip(missing,values))}) for values in itertools.product((0,100),repeat=len(missing))]
            if min(gaps)>1e-10:excluded.add(r)
            if max(gaps)<-1e-10:excluded.add(l)
            if min(gaps)<-1e-10 and max(gaps)>1e-10:candidates.append((l,r))
        candidates=[x for x in candidates if not excluded.intersection(x)]
        self.assertEqual(result['pairs'],len(candidates))
        for check in result['checks']+[result['joint']]:
            keys=check.get('keys') or [check['key']]
            best=max(sum(abs(weights[l][k]-weights[r][k]) for k in keys) for l,r in candidates)
            self.assertAlmostEqual(check['swing'],best)
            example=check['example']
            for key in ['start','end']:
                s={**a['metrics'],**example['fixed'],**example[key]}
                self.assertAlmostEqual(gap(check['left_id'],check['right_id'],s),example['gap_'+key])
            self.assertLess(example['gap_start'],0)
            self.assertGreater(example['gap_end'],0)
        json.dumps(result,allow_nan=False)

    def test_complete_invalid_and_empty_inputs(self):
        self.assertEqual(priority(toy(dict(x=0,y=90),dict(A=[20,80],B=[30,70])))['status'],'complete')
        self.assertEqual(priority({})['status'],'invalid')
        self.assertEqual(priority(toy(dict(x=None,y=10),dict(A=[1,1],B=[10,90])))['status'],'invalid')
        a=card()
        self.assertEqual(priority(a)['pairs'],28)
        a['policy']['reviewer']['passed']=False
        self.assertEqual(priority(a)['status'],'invalid')
