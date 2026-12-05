import json
import math
import random
import unittest
from copy import deepcopy
from decision_policy_v2 import KEYS,evaluate,_review


class TestDecisionPolicyV2(unittest.TestCase):
    def setUp(self):
        self.full={k:i*9 for i,k in enumerate(KEYS)}
        self.ctx={'phase':'PHASE3','kind':'cell','comparator':True,'stopped':False}

    def test_profiles_and_no_authorization(self):
        v=deepcopy(self.full);c=deepcopy(self.ctx)
        out=evaluate(v,c)
        self.assertEqual((v,c),(self.full,self.ctx))
        self.assertEqual(len(out['scenarios']),8)
        self.assertEqual(len({tuple(r['weights'].values()) for r in out['scenarios']}),8)
        self.assertFalse(out['implementation']['allowed'])
        self.assertEqual(out['leader'],out['scenarios'][0]['id'])
        self.assertTrue(out['reviewer']['passed'])
        self.assertFalse(out['reviewer']['human'])
        for r in out['scenarios']:
            self.assertAlmostEqual(sum(r['weights'].values()),100)
            self.assertAlmostEqual(r['coverage'],100)
            self.assertEqual(r['low'],r['high'])
            self.assertEqual(r['low'],r['score'])
            self.assertEqual(r['sensitivity']['n'],24)
            self.assertLessEqual(r['sensitivity']['low'],r['score'])
            self.assertGreaterEqual(r['sensitivity']['high'],r['score'])
        self.assertEqual(json.loads(json.dumps(out,allow_nan=False)),out)

    def test_empty_and_uniform(self):
        for v in ({},{'clinical':0},{k:100 for k in KEYS}):
            q=evaluate(v,{})
            self.assertIsNone(q['leader'])
            self.assertFalse(q['implementation']['allowed'])
            self.assertFalse(q['disagreement']['robust'])
        for r in evaluate({}, {})['scenarios']:
            self.assertEqual((r['score'],r['low'],r['high'],r['coverage'],r['rank']),(None,0,100,0,None))

    def test_unknown_not_zero(self):
        a=evaluate({'clinical':100,'safety':None},{})
        b=evaluate({'clinical':100,'safety':0},{})
        def first(q):return next(r for r in q['scenarios'] if r['id']=='license_import')
        x,y=first(a),first(b)
        self.assertEqual(x['score'],100)
        self.assertEqual(x['low'],y['low'])
        self.assertLess(y['high'],x['high'])
        self.assertGreater(y['coverage'],x['coverage'])
        self.assertLess(y['score'],x['score'])

    def test_stop_and_context(self):
        q=evaluate(self.full,dict(self.ctx,stopped=True))
        self.assertEqual(q['implementation']['status'],'hold')
        self.assertIsNone(q['leader'])
        self.assertIn('остановлено',q['review'])
        for kind in ('antibody','cell','molecule','unknown'):
            a=evaluate(self.full,dict(self.ctx,kind=kind,phase='PHASE1 / PHASE2',comparator=False))
            self.assertTrue({'clinical','safety','competition','literature'}<={m['key'] for m in a['modifiers']})
            self.assertNotEqual(a['scenarios'][0]['weights'],q['scenarios'][0]['weights'])

    def test_check_tamper(self):
        q=evaluate(self.full,self.ctx)
        q['scenarios'][0]['low']+=1
        self.assertFalse(_review(q['metrics'],q['context'],q['scenarios'])['passed'])

    def test_validation(self):
        for bad in (True,-1,101,'90',math.inf,math.nan,[]):
            with self.assertRaises(ValueError):evaluate({'safety':bad},{})
        for c in ({'kind':'nonsense'},{'phase':2},{'comparator':1},{'stopped':'false'}):
            with self.assertRaises(ValueError):evaluate({},c)
        with self.assertRaises(ValueError):evaluate({'rogue':2},{})

    def test_randomized_bounds_and_reversals(self):
        rng=random.Random(8204); flips=0
        for i in range(48):
            v={k:rng.choice([None,rng.randrange(101),rng.randrange(101)]) for k in KEYS}
            q=evaluate(v,self.ctx)
            self.assertTrue(q['reviewer']['passed'])
            flips+=q['disagreement']['sensitivity_flips'] or 0
            for r in q['scenarios']:
                self.assertAlmostEqual(r['high']-r['low'],100-r['coverage'],places=5)
                self.assertLessEqual(r['low'],r['score'])
                self.assertLessEqual(r['score'],r['high'])
                if r['robust']:
                    self.assertEqual(r['sensitivity']['wins'],24)
                    self.assertGreater(r['worst_gap'],0)
        self.assertGreater(flips,0)


if __name__=='__main__':
    unittest.main()
