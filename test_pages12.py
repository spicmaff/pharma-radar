import unittest
from unittest.mock import patch
import decision_geo as d

def page(code,group,start,end,condition,token,bucket):
    i=int(token or 0)+1
    st={'identificationModule':{'nctId':f'NCT{i:08d}'},
        'contactsLocationsModule':{'locations':[{'country':'Japan'}]},
        'statusModule':{'lastUpdatePostDateStruct':{'date':'2026-11-10'}},
        'armsInterventionsModule':{'interventions':[{'name':'Semaglutide','type':'DRUG'}]}}
    return dict(studies=[{'protocolSection':st}],totalCount=5,nextPageToken=str(i) if i<5 else None)

def search(full=False):
    return d.combined('2026-11-01','2026-11-30',['JP'],['molecule'],'semaglutide',full=full)

class Pages12(unittest.TestCase):
    def test_full_and_quick(self):
        with patch.object(d,'_page',side_effect=page):
            fast=search()
            deep=search(True)
        self.assertEqual(fast['matched'],3)
        self.assertEqual(fast['coverage'][0]['reasons']['updates'],['page_limit'])
        self.assertEqual(deep['matched'],5)
        self.assertEqual(deep['coverage'][0]['status'],'ok')
        self.assertEqual(deep['coverage'][0]['pages']['updates'],5)
        self.assertFalse(deep['coverage'][0]['reasons'])
        self.assertIn('AREA[InterventionName]"semaglutide"',d._params('JP','updates','2026-11-01','2026-11-30','semaglutide')['query.term'])
    def test_ceiling_and_deadline(self):
        with patch.object(d,'_page',side_effect=page) as call,patch.object(d,'FULL_PAGES',4):
            self.assertEqual(search(True)['coverage'][0]['reasons']['updates'],['page_limit'])
            groups=[entry.args[1] for entry in call.call_args_list]
            self.assertEqual({g:groups.count(g) for g in groups},{'results':4,'updates':4,'first':4})
        with patch.object(d,'_page') as call,patch.object(d,'FULL_SECONDS',0):
            self.assertEqual(search(True)['coverage'][0]['reasons']['updates'],['deadline'])
            call.assert_not_called()
    def test_cycle_and_bad_token(self):
        for token,reason in [('same','token_cycle'),(12,'bad_token'),(' ','bad_token')]:
            with patch.object(d,'_page',return_value=dict(studies=[],nextPageToken=token,totalCount=5)) as call:
                x=search(True)['coverage'][0]
                self.assertEqual(x['reasons']['updates'],[reason])
                groups=[entry.args[1] for entry in call.call_args_list]
                self.assertEqual(set(groups),{'results','updates','first'})
                self.assertTrue(all(groups.count(g)<=2 for g in set(groups)))
                self.assertEqual(x['status'],'partial')
    def test_counts(self):
        for response,reason in [(dict(studies=[]),'missing_total'),(dict(studies=[],totalCount=4),'count_mismatch')]:
            with patch.object(d,'_page',return_value=response):
                x=search(True)['coverage'][0]
                self.assertEqual(x['reasons']['updates'],[reason])
                self.assertEqual(x['status'],'partial')
    def test_retry_then_preserve(self):
        with patch.object(d,'_page',side_effect=[TimeoutError(),dict(studies=[{}],nextPageToken='go',totalCount=2),TimeoutError(),TimeoutError()]),patch.object(d.time,'sleep'):
            rows,meta=d._fetch('JP','updates','2026-11-01','2026-11-30','',0,True)
            self.assertEqual((len(rows),meta['retries'],meta['reasons']),(1,2,['timeout']))
            self.assertTrue(meta['truncated'])
    def test_duplicate_invalid(self):
        row=page('JP','updates','','','','',0)['studies'][0]
        with patch.object(d,'_page',return_value=dict(studies=[row,row,{}],totalCount=3)):
            result=search(True)
            self.assertEqual(result['coverage'][0]['reasons']['updates'],['duplicate','invalid_record'])
            self.assertEqual(result['matched'],1)
    def test_string_not_accepted(self):
        with self.assertRaises(ValueError):search('false')
