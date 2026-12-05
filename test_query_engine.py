import datetime as dt,unittest
import query_engine as e
class AskTests(unittest.TestCase):
 def test_dates(self):
  p=e.params('США, Япония и Китай за последний месяц',dt.date(2026,12,4))
  self.assertEqual(p['start'],'2026-11-05');self.assertEqual(p['countries'],['US','JP','CN'])
 def test_range(self):
  p=e.params('Клеточные продукты в Японии 01.05.2025–31.05.2025')
  self.assertEqual((p['countries'],p['kinds'],p['end']),(['JP'],['cell'],'2025-05-31'))
 def test_invalid(self):
  for k in ['../data','',None,'0'*33]:
   with self.assertRaises(ValueError):e.path(k)
  with self.assertRaises(ValueError):e.dispatch('submit',{'question':' '})
 def test_name(self):
  a=[dict(id='capivasertib',name='Capivasertib',brand='Truqap')]
  for q in ['Перспективы капивасертиба','Truqap','CAPIVASERTIB?']:self.assertEqual(e.resolve(q,a),['capivasertib'])
 def test_followup(self):
  prev=e.params('Молекулы при диабете за 90 дней в США')
  p=e.refine('А только в Японии?',e.params('А только в Японии?'),dict(params=prev))
  self.assertEqual(p,dict(prev,countries=['JP']))
 def test_events(self):
  a=[dict(event='regulatory'),dict(event='trial_results',phase='PHASE3'),dict(event='trial_update')]
  self.assertEqual(e.narrow('только результаты III фазы',a),[a[1]])
