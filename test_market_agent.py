import unittest,market_agent as m,river,copy
class MarketChecks(unittest.TestCase):
 def setUp(self):
    self.db=river.read('dsm');self.out=m.run(self.db)
 def test_inputs(self):
    self.assertEqual(sum(map(len,self.db['tables'])),240)
    for s in self.out:
     for r,obs in zip(s['raw'],s['obs']):
      for n,v,p in r:self.assertAlmostEqual(round(v/obs['total']*100,1),p)
 def test_sum(self):
    for s in self.out:
     for a,b,c in zip(*s['paths']):
      self.assertTrue(0<a['total']<b['total']<c['total'])
      for z in [a,b,c]:
       self.assertTrue(min(z['v'].values())>0 and sum(z['v'].values())<z['total'])
 def test_scope(self):
    self.assertEqual(self.out[0]['obs'][3]['v']['Биокад'],59335)
    self.assertEqual(self.out[2]['obs'][3]['v']['Герофарм'],6065)
    self.assertNotIn('Изварино Фарма',self.out[0]['paths'][1][0]['v'])
 def test_holdout(self):
    d=copy.deepcopy(self.db)
    for r in d['tables'][-3:]:
     for row in r:row[1]*=2
    for x,y in zip(m.run(d),self.out):
     self.assertEqual(x['trend'],y['trend']);self.assertEqual(x['cv'][0],y['cv'][0])
 def test_bounds(self):
    with self.assertRaises(ValueError):m.table([['x',10,.1]]*20)

class CensoredChecks(unittest.TestCase):
 def test_exact_bounds_against_independent_enumeration(self):
    from itertools import product
    # Piecewise-linear fractional loss has extrema at endpoints or kinks.
    for observed in (10,100):
     for error in (0,7,121,400):
      for forecasts in ([],[1],[2,3,9],[8,9,4,1],[0,5,5,5],[6,6,6]):
       cutoff=5
       lo,hi=m.wape_bounds(error,observed,forecasts,cutoff)
       vals=[100*(error+sum(abs(x-y) for x,y in zip(forecasts,missing)))/(observed+sum(missing))
             for missing in product(*(set([0,cutoff,min(x,cutoff)]) for x in forecasts))]
       self.assertAlmostEqual(lo,min(vals))
       self.assertAlmostEqual(hi,max(vals))
 def test_extreme_turnover(self):
    self.assertEqual(m.wape_bounds(0,0,[3,4],5),(0,None))
    self.assertEqual(m.wape_bounds(0,0,[0,0],5),(100,100))
    self.assertAlmostEqual(m.wape_bounds(0,0,[9,2],5)[0],100*4/7)
    with self.assertRaises(ValueError):m.wape_bounds(0,0,[],5)
 def test_missing_is_not_zero(self):
    lo,hi=m.wape_bounds(4,100,[12],10)
    self.assertAlmostEqual(lo,100*6/110);self.assertAlmostEqual(hi,16)
    self.assertLess(lo,hi)
 def test_no_exit(self):
    for n in (0,1,12345):
     lo,hi=m.wape_bounds(n,100,[],50)
     self.assertAlmostEqual(lo,n);self.assertAlmostEqual(hi,n)
 def test_disclosures_and_selection(self):
    db=river.read('dsm')
    for s,counts,check in zip(m.run(db),[(3,1),(1,2),(1,1)],['better','worse','better']):
     risk=s['cv'][0]['upper']
     self.assertEqual(s['trend'],risk['trend']<risk['fixed'])
     key='trend' if s['trend'] else 'fixed'
     self.assertEqual(s['cv'][1]['vs_last'][key],check)
     for k,(row,count) in enumerate(zip(s['cv'],counts),2):
      self.assertEqual(row['dropped'],count);self.assertEqual(row['entrants'],count)
      self.assertEqual(row['n']+count,20);self.assertEqual(row['origin_n'],20)
      actual=s['obs'][k]['v'];prior=s['obs'][k-1]['v']
      self.assertEqual(set(row['dropped_names']),prior.keys()-actual.keys())
      self.assertEqual(set(row['entrant_names']),actual.keys()-prior.keys())
      self.assertEqual(row['cutoff'],min(actual.values()))
      for method in ['trend','fixed','last']:
       self.assertLessEqual(row['lower'][method],row['upper'][method])
 def test_same_completion_comparison(self):
    from itertools import product
    for s in m.run(river.read('dsm')):
     for k,row in enumerate(s['cv'],2):
      truth=s['obs'][k]['v'];p=s['obs'][k-1]['v']
      for method in ('trend','fixed'):
       x=m.project(s['obs'][:k],1,momentum=method=='trend')['v']
       for ys in product((0,row['cutoff']/2,row['cutoff']),repeat=row['dropped']):
        actual={**truth,**dict(zip(row['dropped_names'],ys))}
        def error(pred):return 100*sum(abs(pred[n]-actual[n]) for n in p)/sum(actual[n] for n in p)
        a,b=error(x),error(p)
        self.assertTrue(row['lower'][method]-1e-8<=a<=row['upper'][method]+1e-8)
        if row['vs_last'][method]=='better':self.assertLess(a,b)
        if row['vs_last'][method]=='worse':self.assertGreater(a,b)
 def test_malformed_or_duplicate_rows(self):
    r=river.read('dsm')['tables'][0]
    for bad in [r+[r[-1]],r[:-1],[['X',100,0]]+r[1:],r[:-1]+[r[0]],r[:-1]+[['X',float('inf'),.2]]]:
     with self.assertRaises(ValueError):m.table(bad)
 def test_turnover_never_creates_trend_from_stale_observations(self):
    history=[dict(total=100,v={'a':90}),dict(total=100,v={'b':40}),dict(total=100,v={'a':20})]
    self.assertAlmostEqual(m.project(history,1)['v']['a'],20)
 def test_json_and_reordered_inputs(self):
    import json
    db=copy.deepcopy(river.read('dsm'))
    a=m.run(db);json.dumps(a,allow_nan=False)
    for t in db['tables']:t.reverse()
    for s,v in zip(a,m.run(db)):
     self.assertEqual(s['cv'],v['cv'])
     self.assertEqual(s['paths'],v['paths'])
