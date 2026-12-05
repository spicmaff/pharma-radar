import unittest,tempfile,store,work_review as w
from pathlib import Path
from unittest.mock import patch
class WorkTests(unittest.TestCase):
 def setUp(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
  p=patch.object(store,'DATA',Path(tmp.name));p.start();self.addCleanup(p.stop)
  m=patch.object(w,'packet',return_value=dict(fingerprint='z',sources=[dict(id='source')]));m.start();self.addCleanup(m.stop)
  self.b=dict(id='test',fingerprint='z')
  self.v=dict(**self.b,note=dict(summary='Итог',questions=['Вопрос?'],source_ids=['source']))
 def test_lifecycle(self):
  self.assertEqual(w.dispatch('read',self.b)['status'],'empty')
  for x in range(2):self.assertEqual(w.dispatch('ask',self.b)['status'],'pending')
  self.assertEqual(len(w.dispatch('pending',{})),1)
  for x in range(2):self.assertTrue(w.dispatch('save',self.v)['advisory_only'])
  self.assertFalse(w.dispatch('pending',{}))
  self.v['note']['summary']='замена'
  with self.assertRaises(ValueError): w.dispatch('save',self.v)
 def test_reject(self):
  with self.assertRaises(ValueError):w.dispatch('save',self.v)
  with self.assertRaises(ValueError):w.dispatch('ask',dict(self.b,fingerprint='bad'))
  w.dispatch('ask',self.b)
  with self.assertRaises(ValueError):w.dispatch('save',dict(self.v,decision='approved'))
  self.v['note']['source_ids']=['foreign']
  with self.assertRaises(ValueError):w.dispatch('save',self.v)
