import unittest
from unittest.mock import patch
import cross14 as c
class CrossTest(unittest.TestCase):
 def test_feeds(self):
  r=dict(country='JP',id='x',date='2026-11-30',url='https://example.org')
  with patch('national14.fetch',return_value=dict(records=[r,r,dict(r,date='2026-11-29'),dict(r,country='CN')])),patch('cn14.fetch',side_effect=TimeoutError):
   a,b=c.sources(dict(start='2026-11-30',end='2026-12-02',countries=['JP','CN']))
   self.assertEqual(a['records'],[r]);self.assertEqual(b['status'],'unavailable')
 def test_selection(self):
  f=dict(code='a',text='t',action='act',severity='conflict')
  with patch('review14.review',return_value=dict(findings=[dict(f,severity='gap',code='b'),f],metrics={})),patch('cross14.rank',side_effect=[1,2,None]):
   a=dict(triage=dict(bucket='hold'))
   self.assertEqual(c.prioritize(a)['finding'],f)
   for _ in range(2):self.assertEqual(c.prioritize(a)['status'],'abstain')
 def test_condition(self):
  import query_engine as e,decision_geo
  for phrase,want in [('по раку молочной железы','Breast Cancer'),('при РМЖ','Breast Cancer'),('при раке лёгкого','Lung Cancer'),('против ВИЧ','HIV Infections')]:
   p=e.params('Найди новые данные в Японии '+phrase)
   condition=e.query_live.CONDITIONS[p['text']]
   self.assertEqual(decision_geo._params('JP','results',p['start'],p['end'],condition)['query.cond'],want)
