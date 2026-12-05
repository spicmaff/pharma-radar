from unittest import TestCase,mock
import quality_early as q


def record(n=1,phases=('PHASE1',),name='Sorafenib',country='Japan'):
    return {'protocolSection':dict(identificationModule=dict(nctId=f'NCT{n:08d}',briefTitle='Study'),
            contactsLocationsModule=dict(locations=[dict(country=country)]),
            armsInterventionsModule=dict(interventions=[dict(type='DRUG',name=name)]),
            statusModule=dict(overallStatus='COMPLETED',resultsFirstPostDateStruct=dict(date='2026-11-05'),
                              lastUpdatePostDateStruct=dict(date='2026-11-06')),
            designModule=dict(phases=list(phases)))}


def scan(**kw):
    return q.early('2026-11-05','2026-12-04',['JP'],['cell','molecule'],**kw)


class TestEarly(TestCase):
    def test_phase(self):
        rows=[record(),record(2,['PHASE2']),record(3,['PHASE1','PHASE2']),record(4,['PHASE2','PHASE3']),record(5,['EARLY_PHASE1'])]
        with mock.patch.object(q,'_page',return_value=dict(studies=rows,totalCount=len(rows))):
            self.assertEqual(scan()['matched'],5)
            self.assertEqual({r['phase'] for r in scan(phases=['PHASE2'])['items']},{'PHASE2','PHASE1 / PHASE2','PHASE2 / PHASE3'})
            self.assertEqual({r['phase'] for r in scan(phases='PHASE1')['items']},{'PHASE1','PHASE1 / PHASE2','EARLY_PHASE1'})
            with self.assertRaises(ValueError):scan(phases='PHASE3')

    def test_pages(self):
        def read(*args):
            n=int(args[-2] or 0)+1
            return dict(studies=[record(n)],totalCount=400,nextPageToken=str(n))
        with mock.patch.object(q,'_page',side_effect=read) as fn:
            x=scan()
            self.assertEqual({call.args[1] for call in fn.call_args_list},{'results','updates','first'})
            self.assertEqual(fn.call_count,3*q.MAX_PAGES)
            info=x['coverage'][0]
            self.assertTrue(info['truncated'])
            self.assertEqual(info['loaded'],q.MAX_PAGES)
            self.assertEqual(info['status'],'partial')
            self.assertEqual(x['matched'],q.MAX_PAGES)

    def test_failure_after_success(self):
        def read(*args):
            if args[1]=='updates' or args[-2]:
                raise TimeoutError
            return dict(studies=[record()],totalCount=2,nextPageToken='more')
        with mock.patch.object(q,'_page',side_effect=read):
            x=scan()
            self.assertEqual(x['matched'],1)
            self.assertEqual(x['coverage'][0]['status'],'partial')
            self.assertEqual(x['coverage'][0]['results_loaded'],1)

    def test_unavailable(self):
        with mock.patch.object(q,'_page',side_effect=TimeoutError):
            x=scan()
            self.assertEqual(x['coverage'][0]['status'],'unavailable')
            self.assertIsNone(x['coverage'][0]['total'])

    def test_unknown_and_cells(self):
        rows=[record(1,name='CAR-T cells'),record(2,name='ABC0001'),record(3,country='China')]
        with mock.patch.object(q,'_page',return_value=dict(studies=rows,totalCount=3)):
            x=scan()
            self.assertEqual(x['unknown_count'],1)
            self.assertEqual(x['items'][0]['kind'],'cell')
            self.assertEqual(x['matched'],1)
            self.assertEqual(x['coverage'][0]['invalid'],3)

    def test_private_text(self):
        with mock.patch.object(q,'_page',return_value=dict(studies=[record()],totalCount=1)) as read:
            self.assertFalse(scan(text='private query')['items'])
            self.assertNotIn('private',str(read.call_args_list))
            scan(text='онкология')
            self.assertEqual(read.call_args.args[4],'Cancer')

    def test_http_request(self):
        q._page.cache_clear()
        with mock.patch.object(q.httpx,'get') as get:
            get.return_value.content=b'{}'
            get.return_value.json.return_value=dict(studies=[],totalCount=0)
            self.assertEqual(scan(phases='PHASE2')['coverage'][0]['status'],'ok')
            params=get.call_args.kwargs['params']
            self.assertIn('AREA[Phase]"PHASE2"',params['query.term'])
            self.assertNotIn('AREA[Phase]"PHASE1"',params['query.term'])
            self.assertEqual(params['fields'],q.live.FIELDS+',LeadSponsorName,EnrollmentCount,EnrollmentType')
        q._page.cache_clear()

    def test_repeat_token(self):
        with mock.patch.object(q,'_page',return_value=dict(studies=[record()],totalCount=2,nextPageToken='again')) as read:
            x=scan()
            self.assertEqual(read.call_count,6)
            self.assertEqual(x['matched'],1)
            self.assertEqual(x['coverage'][0]['status'],'partial')
