import unittest,concurrent.futures as cf,threading
from unittest.mock import patch
import relay15 as r
class RelayTest(unittest.TestCase):
 def setUp(self):
  self.t=r.ctx.set(None);self.runs=patch.object(r,'runs',r.OrderedDict());self.runs.start()
  self.i='a'*32;r.begin(self.i,'fast')
 def tearDown(self):r.ctx.reset(self.t);self.runs.stop()
 def test_parallel(self):
  wait=threading.Event();ready=threading.Barrier(3)
  def run():
   with r.step('papers','foo'):ready.wait(2);wait.wait(2)
  with cf.ThreadPoolExecutor(2) as p:
   a,b=[p.submit(r.wrap(run)) for _ in range(2)];ready.wait(2)
   self.assertEqual(r.read(self.i)['nodes']['papers']['busy'],2);wait.set();a.result();b.result()
  self.assertEqual(r.read(self.i)['nodes']['papers']['done'],2)
 def test_rare(self):
  with patch.object(r,'clock',side_effect=[1,50000,55001,120000]):
   for s in 'abcd':r.say('jp',s)
  self.assertEqual([x['text'] for x in r.read(self.i)['signals']],['a','c'])
 def test_miss(self):
  with self.assertRaises(ValueError):r.call('cn','test',int,'no')
  r.skip('clinical');r.begin('b'*32,'full')
  self.assertEqual(r.read(self.i)['nodes']['cn']['miss'],1)
  self.assertEqual(r.read('b'*32)['nodes'],{})
 def test_frozen(self):
  with patch('decision_hub.save') as save:r.finish(self.i,'done');save.assert_called_once()
  r.call('jp','test',int,'1');self.assertEqual(r.read(self.i)['nodes'],{})
 def test_dedup_papers(self):
  import decision_hub as h
  row=dict(pmid='12',date='2025-04-03')
  with patch('decision_papers.analyze',return_value=dict(status='invalid',review='')),patch('quality_literature.lookup',return_value=dict(papers=[row],status='ok',provider='PubMed')) as lookup:
   p=h.searchpapers('Long combination',['a','b','b','c','d'],[],'2026-01-01')
   self.assertEqual(lookup.call_count,3);self.assertEqual(len(p['papers']),1);self.assertEqual(p['papers'][0]['matched_ncts'],['a','b','c'])
