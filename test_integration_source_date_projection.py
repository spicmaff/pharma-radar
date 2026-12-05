"""Actual PubMed adapter + synthetic frozen transport, never live source evidence."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import integration_research as bridge
from retrieval_coverage.literature import PubMedAdapter

XML='''<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID Version="1">12345678</PMID>
<DateRevised><Year>2026</Year><Month>01</Month><Day>01</Day></DateRevised>
<Article><ArticleTitle>SYNTHETIC olaparib trial</ArticleTitle><Journal><JournalIssue><PubDate><Year>2010</Year><Month>03</Month><Day>01</Day></PubDate></JournalIssue><Title>Fixture Journal</Title></Journal>
<Abstract><AbstractText Label="METHODS">Synthetic historical publication fixture only.</AbstractText></Abstract></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>'''


class FrozenSearchTransport:
    def __init__(self):self.calls=[]
    def get_json(self,url,params,**kwargs):
        self.calls.append((url,deepcopy(params)))
        # The primary article was published before cutoff but revised after it.
        ids=['12345678'] if params['datetype']=='pdat' else []
        return {'esearchresult':{'count':str(len(ids)),'idlist':ids}}
    def get_text(self,url,params,**kwargs):
        self.calls.append((url,deepcopy(params)));return XML


class SourceDateProjection(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='literature-date-');self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)
    def record(self):
        return dict(id='historical-source-fixture',speed='fast',question='Private original text',
            semantic_query=dict(status='admitted',constraints=[],retrieval=dict(text='olaparib',
                countries=['US'],market_countries=['RU'],phases=[],identifiers=[],conditions=[],products=['olaparib'],
                mechanisms=[],classes=[],targets=[],modalities=[],event_classes=['clinical'],
                start='1900-01-01',end='2012-12-31',date_field='last_update',date_field_explicit=False,
                exclusions=[],require_results=False)))
    def execute(self,record):
        transport=FrozenSearchTransport();adapter=PubMedAdapter(transport)
        result=bridge.enrich_query(record,directory=self.directory,adapters={'pubmed':adapter},network=False)
        return result,transport

    def test_primary_article_before_cutoff_survives_later_metadata_revision(self):
        record=self.record();before=deepcopy(record)
        result,transport=self.execute(record)
        self.assertEqual(transport.calls[0][1]['datetype'],'pdat')
        self.assertEqual(transport.calls[0][1]['maxdate'],'2012/12/31')
        self.assertEqual(record,before)
        self.assertEqual(result['semantic_query'],before['semantic_query'])
        self.assertEqual(result['retrieval_evidence']['scope_review']['compiler_constraints'],before['semantic_query']['retrieval'])
        self.assertEqual(len(result['retrieval_evidence']['candidates']),1)
        self.assertEqual(result['retrieval_evidence']['candidates'][0]['clinical_claims'],[])
        import json
        report=json.loads(Path(result['integration_research']['report_path']).read_text())
        self.assertEqual(report['query']['date_field'],'updated')
        self.assertEqual(report['query']['options']['semantic_scope'],before['semantic_query']['retrieval'])
        row=report['records'][0]
        self.assertEqual(row['dates']['published'],'2010-03-01')
        self.assertEqual(row['dates']['updated'],'2026-01-01')
        self.assertEqual(row['metadata']['date_scope_projection']['provider_date_field'],'published')

    def test_explicit_updated_filter_is_never_reinterpreted_as_publication(self):
        record=self.record();record['semantic_query']['retrieval']['date_field_explicit']=True
        result,transport=self.execute(record)
        self.assertEqual(transport.calls[0][1]['datetype'],'mdat')
        self.assertEqual(result['retrieval_evidence']['candidates'],[])

    def test_native_or_inherited_date_constraint_overrides_missing_projection_flag(self):
        for inherited in (False,True):
            with self.subTest(inherited=inherited):
                record=self.record();constraint=dict(kind='date_field',value='last_update')
                if inherited:record['semantic_query']['inherited_constraints']=[dict(status='inherited',constraint=constraint)]
                else:record['semantic_query']['constraints']=[constraint]
                self.assertTrue(bridge._explicit_date_field(record,record['semantic_query']['retrieval']))

    def test_malformed_date_flag_stops_before_source(self):
        record=self.record();record['semantic_query']['retrieval']['date_field_explicit']='true'
        result,transport=self.execute(record)
        self.assertEqual(result['integration_research']['status'],'blocked_scope')
        self.assertEqual(transport.calls,[])

    def test_regulatory_only_starts_with_original_FDA_source_without_clinical_search(self):
        sources=bridge.selected_sources(dict(event_classes=['regulatory'],countries=['US'],market_countries=['RU']),'FAST')
        self.assertEqual(sources[:2],['fda_cber','openfda'])
        self.assertFalse(set(sources)&{'ctgov','pubmed','europe_pmc','jrct','umin','chictr'})
        mixed=bridge.selected_sources(dict(event_classes=['clinical','regulatory'],countries=['US']),'FULL')
        self.assertEqual(mixed[:3],['ctgov','pubmed','europe_pmc'])


if __name__=='__main__':unittest.main()
