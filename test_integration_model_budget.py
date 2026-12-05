"""Durable bounded inference admission, including competing scheduler instances."""
import concurrent.futures as cf
from pathlib import Path
import tempfile,unittest
from decision_depth import ModelBudget

class DurableAdaptiveBudget(unittest.TestCase):
 def test_two_instances_and_restart_share_exact_ceiling(self):
  with tempfile.TemporaryDirectory() as root:
   budgets=[ModelBudget(2,directory=root) for _ in range(12)]
   with cf.ThreadPoolExecutor(max_workers=12) as pool:
    accepted=list(pool.map(lambda value:value.take(),budgets))
   self.assertEqual(sum(accepted),2)
   self.assertFalse(ModelBudget(2,directory=root).take())
   self.assertTrue((Path(root)/'adaptive-model-budget.json').is_file())
 def test_restart_cannot_silently_increase_budget(self):
  with tempfile.TemporaryDirectory() as root:
   self.assertTrue(ModelBudget(2,directory=root).take())
   with self.assertRaises(ValueError):ModelBudget(20,directory=root).take()
 def test_legacy_in_memory_limit_remains_bounded(self):
  budget=ModelBudget(2)
  self.assertEqual([budget.take() for _ in range(4)],[True,True,False,False])

if __name__=='__main__':unittest.main()
