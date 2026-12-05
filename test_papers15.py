import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
import decision_papers as dp

EMPTY = b'{"esearchresult":{"idlist":[],"count":"0"}}'
ONE = b'{"esearchresult":{"idlist":["1"],"count":"1"}}'
XML = b'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID></MedlineCitation></PubmedArticle></PubmedArticleSet>'


class LiteratureRecoveryTests(unittest.TestCase):
    def setUp(self):
        dp._records.cache_clear()
        self.addCleanup(dp._records.cache_clear)
        api = patch.object(dp, '_ncbi')
        self.api = api.start()
        self.addCleanup(api.stop)
        sleep = patch.object(dp.time, 'sleep')
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def search(self, term='Abemaciclib'):
        return dp.analyze(term, ['NCT06380751'], [], '2024-01-01')

    def test_temporary_error_then_verified_empty(self):
        self.api.side_effect = [URLError(TimeoutError()), EMPTY]
        self.assertEqual(self.search()['status'], 'empty')
        self.assertEqual(self.api.call_count, 2)
        self.sleep.assert_called_once_with(1)

    def test_retry_fetch_only(self):
        self.api.side_effect = [ONE, HTTPError('', 503, '', {'Retry-After':'2'}, None), XML]
        self.assertEqual(self.search()['status'], 'empty')
        self.assertEqual([c.args[0] for c in self.api.call_args_list], ['esearch', 'efetch', 'efetch'])
        self.sleep.assert_called_once_with(2)

    def test_persistent_failure_not_cached(self):
        self.api.side_effect = [TimeoutError('private'), TimeoutError('private'), EMPTY]
        result = self.search()
        self.assertEqual((result['status'], result['reason']), ('unavailable', 'timeout'))
        self.assertNotIn('private', str(result))
        self.assertEqual(self.api.call_count, 2)
        self.assertEqual(self.search()['status'], 'empty')

    def test_no_retry_on_long_backoff_permanent_error_or_invalid_response(self):
        bodies = [io.BytesIO(), io.BytesIO()]
        self.api.side_effect = [HTTPError('', 429, '', {'Retry-After':'60'}, bodies[0]),
                                HTTPError('', 400, '', {}, bodies[1]),
                                b'{"esearchresult":{"idlist":[],"count":"0","ERROR":"bad"}}']
        for reason in ('rate_limited', 'http_error', 'invalid_response'):
            r = self.search()
            self.assertEqual((r['status'], r['reason']), ('unavailable', reason))
        self.sleep.assert_not_called()
        self.assertTrue(all(body.closed for body in bodies))

    def test_regimen_terms_remain_invalid(self):
        for term in ('Adjuvant Chemotherapy Ovarian Function Suppression',
                     'Pertuzumab and Trastuzumab Injection Subcutaneous Injection',
                     'Ovarian Function Suppression Aromatase Inhibitor'):
            r = self.search(term)
            self.assertEqual((r['status'], r['reason']), ('invalid', 'product_name_too_long'))
            self.assertFalse(r['papers'])
        self.api.assert_not_called()
