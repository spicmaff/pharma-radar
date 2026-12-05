"""Registry reading hints and limited-budget failover remain separate from evidence."""
import io
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit
from query_registry_id import _single_trial_reference_hints
from integration_research import _add_registry_reference_candidates
from retrieval_coverage.models import SourceError
from retrieval_coverage.transport import HttpTransport
from test_retrieval_core import Response

class ReadingHints(unittest.TestCase):
    def test_verified_exact_protocol_and_candidate_only(self):
        nct='NCT12345678'
        protocol={'identificationModule':{'nctId':nct},'statusModule':{'primaryCompletionDateStruct':{'type':'ACTUAL','date':'2012-01-01'}},
                  'armsInterventionsModule':{'armGroups':[{'type':'EXPERIMENTAL','label':'A'}],
                    'interventions':[{'name':'Examplemab','type':'DRUG','armGroupLabels':['A']}]},
                  'referencesModule':{'references':[{'pmid':'900000001','type':'DERIVED','citation':'Doe J. Examplemab in Example disease. J Clin. 2012.'},
                    {'pmid':'900000002','type':'BACKGROUND','citation':'Doe J. Examplemab in Example disease. J Clin. 2012.'}]}}
        hints=_single_trial_reference_hints(protocol,nct,'2012-06-20','2012-12-31')
        self.assertEqual([v['pmid'] for v in hints],['900000001'])
        self.assertEqual(_single_trial_reference_hints(protocol,nct,'2013-01-01','2012-12-31'),[])
        self.assertEqual(_single_trial_reference_hints(protocol,'NCT99999999','2012-06-20','2012-12-31'),[])
        direct={'reference_hints':hints,'requested':[nct],'records':[{'nct':nct}]}
        result={'candidates':[]}
        _add_registry_reference_candidates(result,direct,nct)
        row,=result['candidates']
        self.assertFalse(row['effect_estimates'])
        self.assertFalse(row['provenance'][0]['scientific_admission'])
        _add_registry_reference_candidates(result,direct,nct)
        self.assertEqual(len(result['candidates']),1)
        other={'candidates':[]}
        _add_registry_reference_candidates(other,{**direct,'records':[]},nct)
        self.assertFalse(other['candidates'])

    def test_429_releases_bounded_budget_to_independent_provider(self):
        attempts=[]
        def open_url(req, **kwargs):
            host=urlsplit(req.full_url).hostname
            attempts.append(host)
            if host=='eutils.ncbi.nlm.nih.gov':
                raise HTTPError(req.full_url,429,'limit',{},io.BytesIO(b'limit'))
            return Response()
        with tempfile.TemporaryDirectory() as tmp:
            t=HttpTransport(tmp,max_requests=2,retries=2,defer_rate_limited_hosts=True,opener=open_url)
            for path in ('/first','/second'):
                with self.assertRaises(SourceError) as fail:
                    t.get('https://eutils.ncbi.nlm.nih.gov'+path,source='pubmed',min_interval=0)
                self.assertEqual(fail.exception.status,429)
            t.get('https://www.ebi.ac.uk/test',source='europe_pmc',min_interval=0)
            self.assertEqual(attempts,['eutils.ncbi.nlm.nih.gov','www.ebi.ac.uk'])
