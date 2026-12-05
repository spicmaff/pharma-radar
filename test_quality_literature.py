import io
import json
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch
import quality_literature as q

NCT='NCT04305496'


def row(i, **changes):
    value=dict(source='MED',id=str(i),title='A <b>paper</b>',abstractText='Study ('+NCT+').',
               firstPublicationDate='2022-01-01',firstIndexDate='2022-01-02')
    value.update(changes)
    return value


class TestLiterature(unittest.TestCase):
    def setUp(self):
        for fn in [q._catalog,q._pubmed]:
            fn.cache_clear()
            self.addCleanup(fn.cache_clear)
        q._fetch.cache_clear()
        self.addCleanup(q._fetch.cache_clear)
        mock=patch.object(q,'build_opener')
        self.client=mock.start().return_value.open
        self.addCleanup(mock.stop)

    def data(self, *rows):
        self.client.return_value=io.BytesIO(json.dumps(dict(hitCount=len(rows),resultList=dict(result=rows))).encode())

    def test_privacy(self):
        for nct,cutoff in [(NCT+' patient',None),('NCT１２３４５６７８',None),(NCT,'2025-02-29'),(NCT,{}),(None,None)]:
            self.assertEqual(q.lookup(nct,cutoff)['status'],'invalid')
        self.client.assert_not_called()

    def test_exact_date_cache_and_link(self):
        self.data(row(1),row(1),row(2,abstractText=NCT+'9'),row(3,abstractText='x'+NCT),
                  row(4,firstIndexDate=None),row(5,firstPublicationDate='2022-01-03'),
                  row(6,source='other'),row(7,id='1/redirect'))
        self.assertEqual(q.lookup(NCT,'2022-01-01')['status'],'empty')
        result=q.lookup(NCT.lower(),'2022-01-02')
        self.assertEqual(result['status'],'ok')
        self.assertEqual([x['url'] for x in result['papers']],['https://pubmed.ncbi.nlm.nih.gov/1/'])
        self.assertEqual(result['papers'][0]['title'],'A paper')
        req=self.client.call_args.args[0]
        self.assertEqual(urlparse(req.full_url).hostname,'www.ebi.ac.uk')
        self.assertEqual(parse_qs(urlparse(req.full_url).query)['query'],[f'TITLE_ABS:"{NCT}" AND SRC:MED sort_date:y'])
        self.client.assert_called_once()

    def test_http_errors_release_europe_pmc_and_pubmed_responses(self):
        bodies = [io.BytesIO(), io.BytesIO()]
        self.client.side_effect = [HTTPError("", 503, "", {}, body) for body in bodies]
        self.assertEqual(q.lookup(NCT)["status"], "unavailable")
        self.assertTrue(all(body.closed for body in bodies))

    def test_bounds(self):
        self.data(*(row(i) for i in range(1,30)))
        result=q.lookup(NCT)
        self.assertEqual(len(result['papers']),5)
        self.assertTrue(all(int(x['pmid'])<=20 for x in result['papers']))
        self.assertIn('неполный',result['notes'][-1])

    @patch.object(q,'_ncbi',side_effect=TimeoutError())
    def test_failure(self, _):
        for bad in [b'{}',b'not json',b'x'*(q._MAX_BYTES+1)]:
            self.client.return_value=io.BytesIO(bad)
            self.assertEqual(q.lookup(NCT)['status'],'unavailable')
        self.client.side_effect=TimeoutError('private detail')
        self.assertNotIn('private detail',str(q.lookup(NCT)))

    @patch.object(q,'_ncbi')
    def test_fallback(self, ncbi):
        self.client.side_effect=TimeoutError()
        ncbi.side_effect=[b'{"esearchresult":{"idlist":["1"],"count":"1"}}',
        b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID>
        <ArticleTitle>Test</ArticleTitle><AbstractText>NCT04305496</AbstractText>
        <JournalIssue><PubDate><Year>2023</Year><Month>Jun</Month><Day>01</Day></PubDate></JournalIssue>
        </MedlineCitation><PubMedPubDate PubStatus="pubmed"><Year>2023</Year><Month>5</Month><Day>31</Day></PubMedPubDate>
        </PubmedArticle></PubmedArticleSet>"""]
        self.assertEqual(q.lookup(NCT,'2023-05-31')['status'],'empty')
        r=q.lookup(NCT,'2023-06-01')
        self.assertEqual(r['provider'],'PubMed')
        self.assertEqual(r['papers'][0]['date'],'2023-06-01')
        self.client.assert_called_once()

    def test_empty(self):
        self.data()
        self.assertEqual(q.lookup(NCT)['status'],'empty')
