"""Date-wrapper capability regression; all records are synthetic engineering fixtures.

The discovery date projection must retain only explicitly supported follow-up
capabilities. No medical conclusion, live model or external request is tested.
Adapted from the retrieval-coverage audit at 1b7dc3f.
"""
import copy
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from integration_research import LiteratureDateAdapter, enrich_query
from retrieval_coverage.models import Query
from test_publication_evidence_runtime import compiled


class EuropePMCSpy:
    """Two deterministic pages and explicit enrichment capabilities."""
    version = 'SYNTHETIC_OFFLINE_AUDIT_1'
    capabilities = ['search', 'cursor_pagination', 'references', 'fulltext']
    def __init__(self):
        self.calls = {'search': [], 'references': [], 'fulltext': []}

    def search(self, query, cursor=None):
        from retrieval_coverage.models import Record, Page
        index = 0 if cursor is None else cursor
        self.calls['search'].append({'cursor': cursor, 'date_field': query.date_field})
        pmid = str(900000001 + index)
        row = Record('europe_pmc', 'MED:' + pmid, 'publication',
                     'ENGINEERING FIXTURE Examplemab primary trial ' + pmid,
                     'https://europepmc.org/article/MED/' + pmid,
                     identifiers={'pmid': [pmid], 'pmcid': ['PMC' + pmid]},
                     abstract='ENGINEERING FIXTURE ONLY. Not real medical evidence.',
                     metadata={'is_open_access': True}, dates={'published': '2012-06-01'})
        return Page([row], total=2, next_cursor=1 if index == 0 else None,
                    exhausted=index == 1)

    def references(self, record, page=1, page_size=100, direction='references'):
        from retrieval_coverage.models import Record, Page
        self.calls['references'].append({'direction': direction, 'seed': record.source_id,
                                        'page': page, 'page_size': page_size})
        pmid = '900000101' if direction == 'references' else '900000102'
        row = Record('europe_pmc', 'MED:' + pmid, 'publication',
                     'ENGINEERING FIXTURE related document ' + pmid,
                     'https://europepmc.org/article/MED/' + pmid,
                     identifiers={'pmid': [pmid]},
                     abstract='ENGINEERING FIXTURE ONLY. Not real medical evidence.')
        return Page([row], total=1, exhausted=True)

    def fulltext(self, record):
        from retrieval_coverage.models import Record
        self.calls['fulltext'].append({'seed': record.source_id})
        return Record('europe_pmc', 'PMC900000001', 'fulltext',
                      'ENGINEERING FIXTURE article full text',
                      'https://europepmc.org/articles/PMC900000001',
                      identifiers={'pmcid': ['PMC900000001']},
                      metadata={'extraction_scope': 'fixture', 'no_claim_validation': True})

class DateCapabilityBoundary(unittest.TestCase):
    def setUp(self):
        data = os.environ.get("RADAR_DATA")
        if not data:
            raise RuntimeError("An explicit isolated RADAR_DATA is required")
        Path(data).mkdir(parents=True, exist_ok=True)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        def deny(*args, **kwargs):
            raise AssertionError("External calls are forbidden in adapter contract tests")
        for target in ("socket.socket.connect", "socket.socket.connect_ex",
                       "socket.create_connection", "socket.getaddrinfo"):
            self.stack.enter_context(patch(target, side_effect=deny))
        self.directory = Path(self.stack.enter_context(
            tempfile.TemporaryDirectory(prefix="date-capability-", dir=data)))
        self.adapter = EuropePMCSpy()
        self.wrapper = LiteratureDateAdapter("europe_pmc", self.adapter, {})

    def test_preserves_reference_capability(self):
        self.assertTrue(hasattr(self.wrapper, "references"))
        self.assertEqual(self.wrapper.references, self.adapter.references)

    def test_preserves_open_fulltext_capability(self):
        self.assertTrue(hasattr(self.wrapper, "fulltext"))
        self.assertEqual(self.wrapper.fulltext, self.adapter.fulltext)

    def test_preserves_declared_capabilities(self):
        self.assertEqual(getattr(self.wrapper, "capabilities", None), self.adapter.capabilities)

    def test_does_not_invent_optional_capabilities(self):
        class SearchOnly:
            version = "SYNTHETIC_SEARCH_ONLY"
            def search(self, query, cursor=None):
                raise AssertionError("search is not required by this test")
        wrapped = LiteratureDateAdapter("pubmed", SearchOnly(), {})
        for name in ("references", "fulltext", "capabilities"):
            self.assertFalse(hasattr(wrapped, name), name)

    def test_does_not_expose_unrelated_underlying_attributes(self):
        self.adapter.internal_secret = "engineering_marker"
        self.assertFalse(hasattr(self.wrapper, "internal_secret"))

    def test_date_projection_retains_original_query_and_scope(self):
        scope = {"date_field": "updated", "countries": ["US"], "until": "2012-12-31"}
        original_scope = copy.deepcopy(scope)
        self.wrapper = LiteratureDateAdapter("europe_pmc", self.adapter, scope)
        query = Query("Examplemab", date_field="updated", since="2010-01-01", until="2012-12-31")
        original = copy.deepcopy(query.to_dict())
        page = self.wrapper.search(query)
        self.assertEqual(query.to_dict(), original)
        self.assertEqual(scope, original_scope)
        self.assertEqual(self.wrapper.original_scope, original_scope)
        self.assertEqual(self.adapter.calls["search"][0]["date_field"], "published")
        self.assertEqual(page.records[0].identifiers["pmid"], ["900000001"])
        explicit = LiteratureDateAdapter("europe_pmc", self.adapter, scope, explicit=True)
        explicit.search(query)
        self.assertEqual(self.adapter.calls["search"][-1]["date_field"], "updated")
        self.assertEqual(explicit.projections, [])

    def test_ordinary_deep_invokes_both_enrichment_operations(self):
        c = compiled()
        c["retrieval"]["text"] = "Examplemab Example disease"
        record = {"id": "e" * 32, "speed": "deep", "question": "ENGINEERING FIXTURE ONLY",
                  "semantic_query": c, "items": [], "event_ledger": []}
        output = enrich_query(record, directory=self.directory / "ordinary",
                              adapters={"europe_pmc": self.adapter}, network=False)
        self.assertEqual(len(self.adapter.calls["references"]), 2)
        self.assertEqual({row["direction"] for row in self.adapter.calls["references"]},
                         {"references", "citations"})
        self.assertEqual(len(self.adapter.calls["fulltext"]), 1)
        self.assertEqual(output["integration_research"]["network_requests"], 0)
        self.assertTrue(all(not row["clinical_claims"] for row in output["retrieval_evidence"]["candidates"]))


if __name__ == "__main__":
    unittest.main()
