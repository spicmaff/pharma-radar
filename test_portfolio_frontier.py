"""Independent integer-mask and corner oracles for the interactive portfolio analysis."""
from copy import deepcopy
from itertools import product
import json
import random
import unittest

from portfolio_frontier import analyze,example


def option(i,v,c=1,b=1,**kwargs):
    return dict(id=i,low=v,base=v,high=v,capacity=c,budget=b,eligible=True)|kwargs


def inputs(*projects,**kwargs):
    return dict(projects=list(projects),capacity=8,budget=100,baseline=[],scenario='base',assume_additive=True)|kwargs


def reference(body):
    """Binary-mask oracle, independent of the implementation and its helpers."""
    out=[]
    opts=body['projects']
    for mask in range(1<<len(opts)):
        items=[item for j,item in enumerate(opts) if mask & 1<<j]
        if not all(x['eligible'] for x in items):continue
        if any(a.get('asset',a['id'])==b.get('asset',b['id']) or
               set(a.get('exclusion_groups',[])) & set(b.get('exclusion_groups',[]))
               for j,a in enumerate(items) for b in items[j+1:]):continue
        ids=tuple(sorted(x['id'] for x in items))
        out.append(dict(ids=ids,**{k:sum(row[k] for row in items)
                                    for k in ('budget','capacity','low','base','high')}))
    return out


def fits(rows,b,c):
    return [r for r in rows if r['budget']<=b and r['capacity']<=c]


def choose(rows,k):
    return sorted(rows,key=lambda r:(-r[k],r['budget'],r['capacity'],len(r['ids']),r['ids']))[0]


class PortfolioFrontier(unittest.TestCase):
    def test_at_port_exhaustive_reference(self):
        body=inputs(option('A',110,6),option('B',80,4),option('C',75,4),baseline=['A'])
        d=analyze(body)
        self.assertEqual(d['counts']['total'],8)
        self.assertEqual(d['counts']['feasible'],5)
        self.assertEqual(d['optimal']['selected'],['B','C'])
        self.assertEqual(d['optimal']['binding'],['capacity'])
        self.assertEqual((d['optimal']['value'],d['delta']),(155,45))
        self.assertEqual(d['runner_up_gap'],45)
        self.assertEqual(d['alternatives'][0]['selected'],[])
        self.assertEqual(d['alternatives'][0]['opportunity_cost'],155)
        self.assertEqual(d['status'],'conditional')
        self.assertEqual(analyze(dict(body,capacity=6))['optimal']['selected'],['A'])

    def test_example_deltas_and_receipt(self):
        d=analyze({'demo':True})
        self.assertEqual(d['status'],'illustrative')
        self.assertEqual(len(d['inputs']['projects']),6)
        self.assertEqual(d['counts']['total'],64)
        self.assertEqual([s['optimal']['value'] for s in d['scenarios']],[63,195,338])
        self.assertEqual([s['regret'] for s in d['scenarios']],[39,0,37])
        self.assertEqual(d['delta'],31)
        self.assertEqual(sum(r['delta'] for r in d['contributions']),31)
        self.assertEqual({r['change'] for r in d['contributions']},{'kept','added','removed'})
        self.assertEqual(sum(r['budget_delta'] for r in d['contributions']),10)
        self.assertEqual(sum(r['capacity_delta'] for r in d['contributions']),1)
        b=deepcopy(d['inputs'])
        b['baseline'].reverse()
        b['projects'].reverse()
        untouched=deepcopy(b)
        self.assertEqual(analyze(b),d)
        self.assertEqual(b,untouched)
        self.assertNotEqual(analyze({'demo':True,'budget':99})['receipt'],d['receipt'])
        self.assertEqual(json.loads(json.dumps(d,allow_nan=False)),d)

    def test_zero_negative_and_tied(self):
        for b in (inputs(),inputs(option('A',-1)),inputs(option('A',9),capacity=0),
                  inputs(option('A',9),budget=0)):
            d=analyze(b)
            self.assertEqual(d['optimal']['selected'],[])
            self.assertEqual(d['optimal']['value'],0)
        d=analyze(inputs(option('B',1),option('A',1),capacity=1))
        self.assertEqual(d['optimal']['selected'],['A'])
        self.assertEqual(d['optimal_ties'],[['A'],['B']])
        self.assertEqual(d['runner_up_gap'],0)
        self.assertEqual(len(d['frontier']),3)
        self.assertTrue(d['robustness']['box_guaranteed'])
        self.assertEqual(d['robustness']['optimal_in'],3)
        self.assertEqual(analyze(inputs(option('A',8,0,0),budget=0,capacity=0))['optimal']['value'],8)

    def test_fixed_point_resource_boundary(self):
        d=analyze(inputs(option('A',.1,.1,.2),option('B',.2,.2,.1),budget=.3,capacity=.3))
        self.assertEqual(d['optimal']['value'],.3)
        self.assertEqual(d['optimal']['slack'],dict(budget=0,capacity=0))
        self.assertEqual(d['optimal']['binding'],['budget','capacity'])
        self.assertEqual(analyze(inputs(option('A',1,0,.300001),budget=.3))['optimal']['value'],0)

    def test_unknown_or_inconsistent_never_imputed(self):
        b=inputs(option('A',1))
        for bad in (None,{},dict(demo=True,projects=[]),dict(demo=False),dict(b,scenario='MID'),
                    dict(b,baseline=['A','A']),dict(b,baseline=['Z']),dict(b,budget=-1),
                    dict(b,capacity=True),dict(b,assume_additive=False),dict(b,basis='validated'),
                    dict(b,projects=[option('A',1)]*2),dict(b,projects=[option(str(i),1) for i in range(13)])):
            with self.assertRaises(ValueError):analyze(bad)
        for key,value in [('low',2),('high',0),('eligible',None),('capacity',-1),('budget',float('nan')),
                          ('budget',1e-7),('base',float('inf')),('base',True),('base',None),('base','123'),
                          ('exclusion_groups',['a','a']),('asset',''),('currency','USD')]:
            with self.assertRaises(ValueError):analyze(inputs(option('A',1,**{key:value})))
        for key in ('low','base','high','capacity','budget','eligible','id'):
            row=option('A',1)
            del row[key]
            with self.assertRaises(ValueError):analyze(inputs(row))

    def test_blockers_and_noncomparable_baseline(self):
        b=inputs(option('A',10,asset='x'),option('B',9,asset='x',exclusion_groups=['z']),
                 option('C',8,exclusion_groups=['z']),option('D',50,eligible=False),
                 budget=2,capacity=2,baseline=['A','B','C','D'])
        d=analyze(b)
        self.assertFalse(d['comparable'])
        self.assertEqual(set(d['baseline']['reasons']),{'budget','capacity','same_asset','mutual_exclusion','ineligible'})
        self.assertEqual(d['optimal']['selected'],['A','C'])
        self.assertTrue(all(a['opportunity_cost'] is None for a in d['alternatives'] if not a['feasible']))
        self.assertIsNone(d['sensitivity'][-1]['inclusion_threshold'])
        self.assertIsNone(d['sensitivity'][-1]['force_in_cost'])

    def test_shared_decision_cancels_in_box_regret(self):
        b=inputs(option('A',100,low=10,high=1200),option('B',9,low=7,high=10),
                 option('C',8,low=6,high=9),capacity=2)
        r=analyze(b)['robustness']
        self.assertTrue(r['stable'])
        self.assertFalse(r['box_guaranteed'])
        self.assertEqual(r['box_max_regret'],2)
        self.assertEqual(r['box_challenger']['selected'],['A','C'])

    def test_independent_masks_grid_pareto_perturbation_and_minimax(self):
        rng=random.Random(873)
        for t in range(32):
            opts=[]
            for j in range(6):
                values=sorted(rng.randint(-12,32) for _ in range(3))
                opts.append(option(str(j),values[1],rng.randrange(6),rng.randrange(6),low=values[0],high=values[2],
                                   asset=str(rng.randrange(5)),eligible=rng.random()>.1,
                                   exclusion_groups=['X'] if rng.random()<.25 else []))
            s=('low','base','high')[t%3]
            b=inputs(*opts,capacity=rng.randrange(12),budget=rng.randrange(12),scenario=s)
            d=analyze(b)
            rows=reference(b)
            valid=fits(rows,b['budget'],b['capacity'])
            desired=choose(valid,s)
            self.assertEqual(d['counts']['feasible'],len(valid))
            self.assertEqual(tuple(d['optimal']['selected']),desired['ids'])
            for a in d['grid']:
                best=choose(fits(rows,a['budget_limit'],a['capacity_limit']),s)
                self.assertEqual((tuple(a['selected']),a['value']),(best['ids'],best[s]))
            def dominates(a,r):
                return a['budget']<=r['budget'] and a['capacity']<=r['capacity'] and a[s]>=r[s] and (
                    a['budget']<r['budget'] or a['capacity']<r['capacity'] or a[s]>r[s])
            pareto={r['ids'] for r in valid if not any(dominates(a,r) for a in valid)}
            self.assertEqual(pareto,{tuple(a['selected']) for a in d['frontier']})
            regret=min(max(max(x[k] for x in valid)-r[k] for k in ('low','base','high')) for r in valid)
            self.assertEqual(d['robustness']['minimax_regret'],regret)
            for row in d['sensitivity']:
                i=row['id']
                for end in ('low','high'):
                    altered=deepcopy(b)
                    altered['projects'][int(i)][s]=opts[int(i)][end]
                    alt=choose(fits(reference(altered),b['budget'],b['capacity']),s)
                    self.assertEqual((tuple(row[end]['selected']),row[end]['value']),(alt['ids'],alt[s]))
            # Enumerate every endpoint independently, not just the three joint scenarios.
            worst=0
            for corner in product(('low','high'),repeat=len(opts)):
                def value(r):return sum(opts[int(i)][corner[int(i)]] for i in r['ids'])
                worst=max(worst,max(map(value,valid))-value(desired))
            self.assertEqual(d['robustness']['box_max_regret'],worst)

    def test_upper_limit_and_tie_preservation(self):
        d=analyze(inputs(*(option(str(i),0,0,0) for i in range(12))))
        self.assertEqual(d['counts']['total'],4096)
        self.assertEqual(d['counts']['optimal_ties'],4096)
        self.assertEqual(d['optimal']['selected'],[])
        self.assertEqual(d['counts']['frontier'],4096)

if __name__=='__main__':
    unittest.main()
