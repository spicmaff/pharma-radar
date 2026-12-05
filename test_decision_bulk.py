import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import decision_bulk as b

A=dict(key='a',name='Capivasertib',ncts=['NCT04305496'],conditions=['Breast Cancer'])
B=dict(key='b',name='Donanemab',ncts=['NCT04437511'],conditions=['Alzheimer Disease'])


def row(i,**extra):
    data=dict(id=str(i),source='MED',firstPublicationDate='2023-02-01',firstIndexDate='2023-02-02',title='Capivasertib in breast cancer',
              abstractText='Overall survival NCT04305496',pubTypeList={'pubType':['Clinical Trial']})
    data.update(extra)
    return data


class Bulk(unittest.TestCase):
    def setUp(self):
        for fn in (b._pubmed,b._catalog):
            fn.cache_clear()
            self.addCleanup(fn.cache_clear)
        ncbi=patch.object(b.dp,'_ncbi',side_effect=TimeoutError())
        self.ncbi=ncbi.start()
        self.addCleanup(ncbi.stop)
        b._search.cache_clear()
        self.addCleanup(b._search.cache_clear)
        m=patch.object(b,'build_opener')
        self.api=m.start().return_value.open
        self.addCleanup(m.stop)

    def data(self,*rows):
        self.api.return_value=io.BytesIO(json.dumps(dict(hitCount=len(rows),resultList=dict(result=rows))).encode())

    def test_single_request_and_cache(self):
        self.data(row(1),row(2,title="Donanemab in Alzheimer's disease",abstractText='CDR-SB',pubTypeList={'pubType':['Review']}))
        out=b.batch([A,B],'2023-02-02')
        self.assertEqual(out['a']['metrics']['linked'],1)
        self.assertEqual(out['b']['metrics']['reviews'],1)
        self.assertEqual(out['b']['papers'][0]['topics'],['шкала CDR-SB'])
        self.assertEqual(out['a']['sources'][0]['url'],'https://pubmed.ncbi.nlm.nih.gov/1/')
        self.assertEqual(b.batch([B,A],'2023-02-02'),out)
        self.api.assert_called_once()
        self.assertNotIn('Breast',self.api.call_args.args[0].full_url)

    def test_boundaries(self):
        self.data(row(1,title='Nocapivasertib despite breast cancer'),row(2,firstIndexDate='2023-02-03'),
                  row(3,firstPublicationDate=None),row(4,isRetracted='Y'),row(5,abstractText='NCT043054961'))
        out=b.batch([A,B],'2023-02-02')
        self.assertEqual(out['a']['metrics']['papers'],1)
        self.assertEqual(out['a']['metrics']['linked'],0)
        self.assertEqual(out['b']['status'],'empty')

    def test_exact_name_required_even_for_matched_nct(self):
        self.data(row(1,title='Donanemab in breast cancer',abstractText='NCT04305496'))
        r=b.batch([A,B])
        self.assertEqual([p['status'] for p in r.values()],['empty','empty'])

    def test_error_and_invalid(self):
        self.api.side_effect=TimeoutError('secret detail')
        result=b.batch([A,dict(B,name='invalid [query]')])
        self.assertEqual(result['a']['status'],'unavailable')
        self.assertEqual(result['b']['status'],'invalid')
        self.assertNotIn('secret detail',str(result))

    @patch.object(b,'_fetch_xml')
    def test_pubmed_primary(self, fetch):
        self.ncbi.side_effect=None
        self.ncbi.return_value=b'{"esearchresult":{"idlist":["1"],"count":"1"}}'
        fetch.return_value=b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID>
        <ArticleTitle>Capivasertib in breast cancer</ArticleTitle><AbstractText>NCT04305496</AbstractText>
        <JournalIssue><PubDate><Year>2023</Year><Month>Jun</Month><Day>01</Day></PubDate></JournalIssue>
        </MedlineCitation><PubMedPubDate PubStatus="pubmed"><Year>2023</Year><Month>5</Month><Day>31</Day></PubMedPubDate>
        </PubmedArticle></PubmedArticleSet>"""
        result=b.batch([A,B])
        self.assertEqual(result['a']['metrics']['linked'],1)
        self.assertEqual(result['a']['provider'],'PubMed')
        self.assertEqual(result['b']['status'],'empty')
        self.ncbi.assert_called_once()
        fetch.assert_called_once()
        self.api.assert_not_called()

    def test_http_errors_release_batch_xml_and_fallback_responses(self):
        self.ncbi.side_effect = None
        self.ncbi.return_value = b'{"esearchresult":{"idlist":["1"],"count":"1"}}'
        bodies = [io.BytesIO(), io.BytesIO()]
        self.api.side_effect = [HTTPError("", 503, "", {}, body) for body in bodies]
        self.assertEqual(b.batch([A], '2023-02-02')['a']['status'], 'unavailable')
        self.assertTrue(all(body.closed for body in bodies))

    def test_no_call(self):
        self.assertEqual(b.batch([]),{})
        self.assertEqual(b.batch([A],'2024-04-31')['a']['status'],'invalid')
        self.assertEqual(b.batch([A]*13)['a']['status'],'invalid')
        self.api.assert_not_called()
