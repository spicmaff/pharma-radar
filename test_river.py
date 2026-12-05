import unittest,river
from datetime import date
class River(unittest.TestCase):
 def data(self,seq):
    return river.forecast(dict(points=[dict(year=2008+j,value=v) for j,v in enumerate(seq)]))
 def test_constant(self):
    f=self.data([10]*12)
    self.assertAlmostEqual(f['fit'][-1]['value'],10)
    self.assertEqual(f['cv5']['model'],0)
    self.assertEqual(f['cv5']['n'],4)
 def test_holdout(self):
    a=self.data(list(range(5,18)));b=self.data(list(range(5,17))+[200])
    self.assertEqual(a['audit'][-1]['model'],b['audit'][-1]['model'])
 def test_short(self):
    self.assertFalse(self.data([1,2,3])['available'])
    self.assertFalse(self.data([1,2,0,3])['available'])
    self.assertEqual(self.data([10]*6)['cv5']['n'],0)
 def test_tracks(self):
    for k in ('hiv','bc','gn'):
        rows=river.read(k)['events']
        self.assertGreater(len(rows),12)
        for r in rows:
            self.assertTrue(all(r[x] for x in ['group','asset','title','source','note','date','url']))
            self.assertTrue(r['url'].startswith('http'))
            self.assertLessEqual(date.fromisoformat(str(r['date'])+'-01-01' if len(str(r['date']))==4 else r['date']),date(2026,12,4))
 def test_market(self):
    m=river.market()
    self.assertGreaterEqual(len(m['companies']),3)
    for s in m['series']:
        if s['available']:
            self.assertAlmostEqual(sum(s['weights']),1)
            for v in s['fit']:
                self.assertTrue(v['low']-1e-6<=v['value']<=v['high']+1e-6)
