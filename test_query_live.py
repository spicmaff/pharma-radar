from unittest import TestCase,mock
import query_live as q
def trial(n=7,substance='Sorafenib',typ='DRUG',when='2026-11-05',state='COMPLETED'):
 return {'protocolSection':dict(identificationModule=dict(nctId=f'NCT{n:08d}',briefTitle='Study'),contactsLocationsModule=dict(locations=[dict(country='Japan'),dict(country='United States')]),armsInterventionsModule=dict(interventions=[dict(type=typ,name=substance),dict(type='DRUG',name='Placebo')]),statusModule=dict(overallStatus=state,resultsFirstPostDateStruct=dict(date=when),lastUpdatePostDateStruct=dict(date=when)),designModule=dict(phases=['PHASE3']))}
def search(*a):
 return q.live('2026-11-05','2026-12-04',['US','JP','CN'],['molecule','cell'],*a)
class Search(TestCase):
 def test_interventions(self):
  rows=[trial(),trial(8,'CAR-T cells','BIOLOGICAL'),trial(9,'DD1234','BIOLOGICAL'),trial(10,'placebo'),trial(11,'Nivolumab','BIOLOGICAL','2026-12-04','TERMINATED'),trial(12,when='2026-11-04')]
  with mock.patch.object(q,'_read',return_value={'totalCount':42,'studies':rows}):
   x=search();self.assertEqual(x['matched'],3);self.assertEqual(x['unknown_count'],1)
   self.assertEqual(x['items'][0]['priority'],1);self.assertEqual(x['items'][-1]['priority'],3)
   self.assertEqual(x['items'][0]['countries'],['US','JP']);self.assertEqual({v['kind'] for v in x['items']},{'cell','molecule'})
 def test_provider_unavailable(self):
  with mock.patch.object(q,'_read',side_effect=TimeoutError):
   self.assertTrue(all(v['status']=='unavailable' and v['total']==None for v in search()['coverage']))
 def test_never_send_input(self):
  with mock.patch.object(q,'_read',return_value={'totalCount':1,'studies':[trial()]}) as read:
   x=search('Private account name');self.assertFalse(x['items']);self.assertNotIn('private',str(read.call_args_list).lower())
 def test_known_filter(self):
  with mock.patch.object(q,'_read',return_value={'totalCount':1,'studies':[trial()]}) as read:
   search('Онкология');self.assertEqual(read.call_args.args[4],'Cancer')
 def test_split_update_events(self):
  obj=trial();status=obj['protocolSection']['statusModule'];del status['resultsFirstPostDateStruct']
  with mock.patch.object(q,'_read',return_value={'totalCount':1,'studies':[obj]}):
   self.assertEqual(search()['items'][0]['event'],'trial_update');status.update(studyFirstPostDateStruct={'date':'2026-11-06'})
   self.assertEqual(search()['items'][0]['event'],'trial_first')
