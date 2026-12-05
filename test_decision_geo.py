from unittest import TestCase,mock
import decision_geo as d

def trial(n=1,sites=('Russia',),name='Sorafenib'):
    return {'protocolSection':dict(identificationModule=dict(nctId=f'NCT{n:08d}',briefTitle='Example'),
            contactsLocationsModule=dict(locations=[dict(country=c) for c in sites]),
            armsInterventionsModule=dict(interventions=[dict(name=name,type='DRUG')]),
            statusModule=dict(overallStatus='COMPLETED',resultsFirstPostDateStruct=dict(date='2026-11-05'),
                              lastUpdatePostDateStruct=dict(date='2026-11-06')),
            designModule=dict(phases=['PHASE3']))}

def run(cc=('RU',),fn=d.discover,**kw):
    return fn('2026-11-05','2026-12-04',cc,['molecule','cell'],**kw)

class Geo(TestCase):
    def test_no_shortlist(self):
        rows=[trial(n) for n in range(70)]
        with mock.patch.object(d,'_page',return_value=dict(studies=rows,totalCount=len(rows))):
            x=run()
            self.assertEqual(x['matched'],70)
            self.assertEqual(len(x['items']),70)
            self.assertEqual(x['coverage'][0]['loaded'],70)
            self.assertEqual(x['coverage'][0]['status'],'ok')
            self.assertEqual(x['items'][0]['event'],'trial_results')

    def test_eu27(self):
        rows=[trial(1,('Germany','France','Czech Republic','Czechia')),trial(2,('United Kingdom',)),trial(3,('Norway',))]
        with mock.patch.object(d,'_page',return_value=dict(studies=rows,totalCount=len(rows))):
            x=run(['EU'])
            self.assertEqual(x['matched'],1)
            self.assertEqual(x['items'][0]['site_countries'],['Czechia','France','Germany'])
            self.assertEqual(len(x['coverage'][0]['site_loaded']),27)
            self.assertEqual(x['coverage'][0]['site_loaded']['Czechia'],1)
            self.assertEqual(x['coverage'][0]['status'],'partial')

    def test_regular_and_combined(self):
        countries_before=dict(d.q.C)
        rows=[trial(n,('Russian Federation','Japan','China','United States','Italy')) for n in range(51)]
        with mock.patch.object(d,'_page',return_value=dict(studies=rows,totalCount=len(rows))):
            cc=['US','JP','CN']
            self.assertEqual(run(cc,d.regular)['matched'],51)
            x=run(cc+['EU','RU'],d.combined)
            self.assertEqual(len(x['items']),51)
            self.assertEqual(x['items'][0]['countries'],cc+['EU','RU'])
            self.assertEqual(x['items'][0]['geo_role'],'study_site')
            self.assertEqual(x['coverage'][-1]['site_loaded']['Russia'],51)
            self.assertEqual(d.q.C,countries_before)
            self.assertEqual({k:d.q.C[k] for k in ('US','JP','CN')},dict(US='United States',JP='Japan',CN='China'))

    def test_unsupported(self):
        with self.assertRaises(ValueError):run(['US'])
        with self.assertRaises(ValueError):run(['ZZ'],d.regular)
        with self.assertRaises(ValueError):run(['XX'],d.combined)

    def test_private(self):
        with mock.patch.object(d,'_page',return_value=dict(studies=[trial()],totalCount=1)) as page:
            self.assertFalse(run(text='Private Project 12')['items'])
            self.assertNotIn('private',str(page.call_args_list).lower())
            self.assertTrue(run(text='NCT00000001')['items'])
            run(text='Лимфома')
            self.assertEqual(page.call_args.args[4],'Lymphoma')

    def test_fail_after_first_page(self):
        def fetch(code,group,start,end,condition,token,bucket):
            if token or group!='updates':raise TimeoutError
            return dict(studies=[trial()],totalCount=200,nextPageToken='more')
        with mock.patch.object(d,'_page',side_effect=fetch):
            x=run()
            self.assertEqual(x['matched'],1)
            self.assertEqual(x['coverage'][0]['status'],'partial')
            self.assertTrue(x['coverage'][0]['truncated'])
            self.assertEqual(x['coverage'][0]['updates_loaded'],1)

    def test_no_connection(self):
        with mock.patch.object(d,'_page',side_effect=TimeoutError):
            x=run()
            self.assertIsNone(x['coverage'][0]['total'])
            self.assertEqual(x['coverage'][0]['status'],'unavailable')

    def test_cap(self):
        def fetch(code,group,start,end,condition,token,bucket):
            n=int(token or 0)+1
            return dict(studies=[trial(n)],totalCount=500,nextPageToken=str(n))
        with mock.patch.object(d,'_page',side_effect=fetch) as page:
            x=run()
            self.assertEqual(page.call_count,sum(d.LIMITS.values()))
            self.assertEqual(x['coverage'][0]['status'],'partial')
            self.assertTrue(x['coverage'][0]['truncated'])

    def test_date_and_unknown(self):
        rows=[trial(1,name='CAR-T cells'),trial(2,name='ABC234'),trial(3)]
        rows[-1]['protocolSection']['statusModule']={'resultsFirstPostDateStruct':{'date':'2026-11-07','type':'ESTIMATED'}}
        with mock.patch.object(d,'_page',return_value=dict(studies=rows,totalCount=3)):
            x=run()
            self.assertEqual(x['matched'],1)
            self.assertEqual(x['unknown_count'],1)
            self.assertEqual(x['items'][0]['kind'],'cell')

    def test_params(self):
        for code in ('EU','RU','US'):
            p=d._params(code,'results','2026-11-01','2026-12-01','')
            for name in d.REGIONS[code]:
                self.assertIn(f'AREA[LocationCountry]"{name}"',p['query.term'])
            if code!='US':
                self.assertNotIn('United States',p['query.term'])
            self.assertNotIn('United Kingdom',p['query.term'])
