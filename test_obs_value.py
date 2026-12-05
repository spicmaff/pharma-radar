from obs_value import analyze
import unittest
base=dict(low=20,high=40,advance=30,prior=50,sensitivity=80,specificity=80,cost=1)
class Value(unittest.TestCase):
 def test_reference(self):
    a=analyze(base);self.assertEqual([a[k] for k in ('evpi','evsi','enbs','threshold')],[5,3,2,.5])
 def test_perfect(self):
    a=analyze(dict(base,sensitivity=100,specificity=100));self.assertEqual(a['evpi'],a['evsi'])
 def test_no_signal(self):
    a=analyze(dict(base,sensitivity=30,specificity=70));self.assertEqual(a['evsi'],0)
 def test_unreachable(self):
    a=analyze(dict(base,sensitivity=0,specificity=100));self.assertIsNone(a['branches'][1]['post'])
 def test_bounds(self):
    for p in (0,1,17,50,100):
     for j in (0,20,80,100):
      a=analyze(dict(base,prior=p,sensitivity=j));self.assertTrue(0<=a['evsi']<=a['evpi'])
 def test_invalid(self):
    for kw in [dict(cost=-1),dict(low=45),dict(prior=120),dict(prior=True),dict(high=float('nan'))]:
     with self.assertRaises(ValueError):analyze(dict(base,**kw))
