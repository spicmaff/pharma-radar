"""Offline consistency tests for the 4 December snapshot and browser assets."""
import json,unittest,hashlib,re
from pathlib import Path
ROOT=Path(__file__).resolve().parent
class AtlasIntegrity(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.raw=json.loads((ROOT/'atlas_data.json').read_text())
  cls.db=cls.raw['compact']
 def test_inventory(self):
  x=self.db['inventory']
  self.assertEqual(len({a['nct'] for a in x['records']}),x['n'])
  self.assertTrue(all(re.fullmatch('NCT[0-9]{8}',a['nct']) for a in x['records']))
  self.assertEqual(sum(all(a['fields'].values()) for a in x['records']),x['complete'])
  self.assertEqual(x['total'],x['n']*len(x['fields']))
  self.assertEqual(sum(f['count'] for f in x['fields']),x['filled'])
  for f in x['fields']:self.assertEqual(f['count'],sum(a['fields'][f['key']] for a in x['records']))
 def test_history(self):
  h=self.db['history']
  for kind in ['company','committee']:
   for rule,m in h['metrics'][kind].items():
    rows=h[kind]
    self.assertEqual(m['eligible'],len(rows))
    self.assertEqual(m['matched'],sum(a['predictions'][rule]==a['outcome'] for a in rows))
    self.assertEqual(m['scored'],sum(a['predictions'][rule]!=None for a in rows))
    self.assertEqual(m['abstained']+m['scored'],m['eligible'])
 def test_replays(self):
  r=self.db['runs']
  self.assertEqual(r['total'],len(r['rows']))
  self.assertEqual(r['requests'],sum(a['result']=='request_expert' for a in r['rows']))
  self.assertEqual(len({(a['name'],a['route'],a['policy'],a['cap']) for a in r['rows']}),240)
  self.assertTrue(all(a['supported']==['identity'] for a in r['rows']))
  self.assertEqual(self.db['replay']['matches'],r['total']*self.db['replay']['series'])
 def test_no_synthetic_reviews(self):
  self.assertEqual(self.db['panel']['paired'],0)
  self.assertEqual(self.raw['human']['counts']['blind_pairs'],0)
  self.assertTrue(all(not c['blind_eligible'] for c in self.raw['human']['cases']))
  for key,s in self.raw['forms'].items():
   rows=json.loads(s.split(',rows=')[1].split(',q=s=>')[0])
   self.assertEqual(len(rows),25)
   self.assertTrue(all(row[-2:]==['',''] for row in rows[1:]))
 def test_package(self):
  for f in ['atlas.js','theme.css','cases.js','history.js','economics.js','compare.js','atlas.css']:
   self.assertIn('/static/'+f,(ROOT/'static/index.html').read_text())
   self.assertTrue((ROOT/'static'/f).stat().st_size>500)
  self.assertNotIn('/static/atlas_data.json',(ROOT/'static/index.html').read_text())
