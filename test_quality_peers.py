from quality_peers import enrich
import unittest
def case(i):
 return dict(nct='NCT%08d'%i,name=str(i),sponsor=str(i),phase='PHASE2',interventions=['product'+str(i)],conditions=['A'],date='2026-02-01',kind='molecule',enrollment=i+1,basis='ACTUAL')
class Comparators(unittest.TestCase):
 def test_reference(self):
  a=[case(i) for i in range(6)];enrich(a);self.assertEqual(a[0]['size_reference']['median'],4);self.assertEqual(len(a[0]['comparators']),5)
 def test_no_transfer(self):
  a=[case(i) for i in range(7)]
  a[1]['kind']='cell';a[2]['sponsor']='0';a[3]['phase']='PHASE1';a[4]['conditions']=['B'];a[5]['date']='2026-03-01';a[6]['interventions']=['product0']
  enrich(a);self.assertFalse(a[0]['comparators']);self.assertNotIn('size_reference',a[0])
