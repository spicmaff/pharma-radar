from decision_hub import *
import unittest
class TestHub(unittest.TestCase):
 def test_id(self):
  z,sk,l=identify([dict(interventions=['X','drug: X','placebos','Pemetrexed/Cisplatin'],kind='molecule')])
  self.assertEqual(len(z),3);self.assertEqual(len(sk),1);self.assertEqual(len(l),4)
 def test_cell(self):
  self.assertEqual(components('CD19/CD22-CAR T cells','cell'),['CD19/CD22-CAR T cells'])
 def test_geo(self):
  self.assertEqual(query_engine.params('в США, Японии, России, Европе и Китае за последнюю неделю')['countries'],['US','JP','CN','RU','EU'])
  self.assertEqual(query_engine.params('в США для производства в России.')['countries'],['US'])
 def test_no_control(self):
  c,m,t=judge(dict(aliases=['A']),[dict(status='COMPLETED',event='trial_results')],[],dict(metrics={}),dict(regulatory=dict(metrics={})),{},'molecule',{'n':'ACTIVE_COMPARATOR'},{})
  self.assertTrue(c['comparator']);self.assertEqual(t['bucket'],'hold');self.assertIsNone(m['clinical'])
 def test_partial(self):
  with self.assertRaises(ValueError):ledger('../foo')
