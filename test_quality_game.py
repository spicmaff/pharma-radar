import json
import random
import unittest
from quality_game import analyze, EXAMPLE, STRATEGIES


class QualityGameTests(unittest.TestCase):
    def check_duality(self, a):
        d = analyze(a,delta=0)
        eq = d['equilibrium']
        p,q=eq['player'],eq['opponent']
        self.assertAlmostEqual(sum(p),1)
        self.assertAlmostEqual(sum(q),1)
        self.assertGreaterEqual(min(p+q),0)
        self.assertLess(eq['gap'],1e-7)
        for col in zip(*a):
            self.assertGreaterEqual(sum(i*j for i,j in zip(p,col)),eq['value']-1e-7)
        for row in a:
            self.assertLessEqual(sum(i*j for i,j in zip(q,row)),eq['value']+1e-7)

    def test_example(self):
        d=analyze()
        self.assertEqual(d['minimax'],['Разработка'])
        self.assertEqual(d['maximin'],['Контракт'])
        self.assertEqual(d['best_regret'],6)
        self.assertEqual(d['guaranteed'],1)
        self.assertEqual(d['column_best'],[13,4,7])
        self.assertAlmostEqual(d['equilibrium']['value'],20/17)
        self.assertAlmostEqual(d['equilibrium']['player'][1],9/17)
        self.assertAlmostEqual(d['equilibrium']['player'][3],8/17)
        self.assertTrue(d['illustrative'])
        self.assertFalse(d['approval'])
        self.check_duality(EXAMPLE)

    def test_flat(self):
        d=analyze([[-2]*3]*5)
        self.assertEqual(d['maximin'],list(STRATEGIES))
        self.assertEqual(d['minimax'],list(STRATEGIES))
        self.assertEqual(d['equilibrium']['value'],-2)
        self.assertEqual(d['best_regret'],0)

    def test_outside_option(self):
        d=analyze([[-2,-3,-4]]*4+[[0,0,0]])
        self.assertEqual(d['maximin'],['Отказ'])
        self.assertEqual(d['minimax'],['Отказ'])
        self.assertEqual(d['equilibrium']['value'],0)

    def test_mixed_cyclic(self):
        # Rock-paper-scissors with two dominated alternatives.
        a=[[0,-1,1],[1,0,-1],[-1,1,0],[-3]*3,[-2]*3]
        self.check_duality(a)
        d=analyze(a)
        self.assertAlmostEqual(d['equilibrium']['value'],0)
        for v in d['equilibrium']['player'][:3]:
            self.assertAlmostEqual(v,1/3)

    def test_sensitivity(self):
        d=analyze()
        self.assertEqual(len(d['sensitivity']),30)
        self.assertEqual(d['changes'],5)
        for case in d['sensitivity']:
            a=[list(r) for r in EXAMPLE]
            a[d['strategies'].index(case['strategy'])][d['responses'].index(case['response'])]+=case['change']
            self.assertEqual(analyze(a,0)['minimax'],case['minimax'])

    def test_bad_input(self):
        for v in [None,float('inf'),float('nan'),True,'1',10**1200]:
            with self.assertRaises(ValueError):
                analyze([[v,0,0]]*5)
        for x in [{},[],[[]]*5,[[1,2,3]]*4]:
            with self.assertRaises(ValueError):
                analyze(x)
        with self.assertRaises(ValueError):
            analyze(delta=-1)

    def test_no_mutation(self):
        a=[list(r) for r in EXAMPLE]
        b=analyze(a)
        self.assertEqual(b['source'],'user')
        self.assertEqual(b,analyze(a))
        b['payoffs'][1][0]=67
        self.assertEqual(a,[list(r) for r in EXAMPLE])
        json.dumps(b,allow_nan=False)

    def test_affine_invariance(self):
        a=analyze()
        b=analyze([[3*v+10 for v in row] for row in EXAMPLE])
        self.assertEqual(a['minimax'],b['minimax'])
        self.assertEqual(a['maximin'],b['maximin'])
        self.assertAlmostEqual(b['equilibrium']['value'],3*a['equilibrium']['value']+10)

    def test_seeded_matrices(self):
        rng=random.Random(20261204)
        for _ in range(100):
            self.check_duality([[rng.randint(-200,200) for _ in range(3)] for _ in range(5)])


if __name__=='__main__':
    unittest.main()
