"""Deterministic fault/identity tests. Mock records are not clinical observations."""
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

from retrieval_coverage.models import Query, Record, Page, SourceError
from retrieval_coverage.transport import HttpTransport
from retrieval_coverage.engine import Retriever
from retrieval_coverage.identity import deduplicate, extract_identifiers
from retrieval_coverage.ranking import rank
from retrieval_coverage.bridge import evidence_candidates, known_item_recall


def rec(identifier="NCT00000001", *, source="mock", kind="trial", ids=None, **kw):
    return Record(source, identifier, kind, "Synthetic test record " + identifier,
                  "https://clinicaltrials.gov/study/" + identifier,
                  identifiers=ids or {"nct": [identifier]}, **kw)


class FakeAdapter:
    version = "fixture/1"
    def __init__(self, pages):
        self.pages = pages
        self.calls = []
    def search(self, query, cursor=None):
        self.calls.append(cursor)
        value = self.pages[cursor]
        if isinstance(value, Exception):
            raise value
        # The engine is allowed to annotate records; fixtures must stay immutable.
        value = json.loads(json.dumps(value.to_dict()))
        value["records"] = [Record(**r) for r in value["records"]]
        return Page(**value)


class Response:
    def __init__(self, body=b'{"ok":true}', headers=None):
        self.body = body
        self.headers = headers or {"Content-Type": "application/json", "ETag": "test-version"}
        self.status = 200
    def read(self, n):
        return self.body[:n]
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


class RetrievalCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
    def tearDown(self):
        self.tmp.cleanup()
    def engine(self, adapter):
        return Retriever({"mock": adapter}, self.root / "run")

    def test_resume_restarts_from_next_page_and_completion_no_requests(self):
        a = FakeAdapter({None: Page([rec()], 2, next_cursor="2"),
                         "2": Page([rec("NCT00000002")], 2, exhausted=True)})
        first = self.engine(a).run(Query("test"), max_pages_per_lane=1)
        self.assertEqual((first["counts"]["unique_records"], first["coverage"][0]["remaining"]), (1, 1))
        second = self.engine(a).run(Query("test"), max_pages_per_lane=1)
        self.assertEqual(a.calls, [None, "2"])
        self.assertEqual(second["status"], "complete_for_scheduled_queries")
        self.engine(a).run(Query("test"), max_pages_per_lane=2)
        self.assertEqual(a.calls, [None, "2"])

    def test_inconsistent_exhaustion_cannot_become_complete_on_resume(self):
        a = FakeAdapter({None: Page([rec()], 2, exhausted=True)})
        first = self.engine(a).run(Query("test"))
        second = self.engine(a).run(Query("test"))
        self.assertEqual(first["status"], "partial")
        self.assertEqual(second["status"], "partial")
        self.assertEqual(a.calls, [None])

    def test_overlapping_pages_not_full_coverage(self):
        a = FakeAdapter({None: Page([rec()], 2, next_cursor="2"),
                         "2": Page([rec()], 2, exhausted=True)})
        result = self.engine(a).run(Query("test"))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["counts"]["unique_records"], 1)
        self.assertGreaterEqual(result["coverage"][0]["duplicate_hits"], 1)

    def test_total_drift_not_full_coverage(self):
        a = FakeAdapter({None: Page([rec()], 3, next_cursor="2"),
                         "2": Page([rec("NCT00000002")], 2, exhausted=True)})
        result = self.engine(a).run(Query("test"))
        self.assertEqual(result["status"], "partial")
        self.assertIsNone(result["coverage"][0]["remaining"])

    def test_repeated_cursor_stops(self):
        a = FakeAdapter({None: Page([rec()], 9, next_cursor="2"),
                         "2": Page([rec("NCT00000002")], 9, next_cursor="2")})
        result = self.engine(a).run(Query("test"), max_pages_per_lane=10)
        self.assertEqual(result["coverage"][0]["status"], "cursor_loop")
        self.assertEqual(len(a.calls), 2)

    def test_failed_page_is_not_zero_results_and_can_resume(self):
        a = FakeAdapter({None: SourceError("temporary", retryable=True)})
        result = self.engine(a).run(Query("test"))
        self.assertEqual(result["coverage"][0]["status"], "unavailable")
        self.assertIsNone(result["coverage"][0]["found"])
        a.pages[None] = Page([rec()], 1, exhausted=True)
        result = self.engine(a).run(Query("test"))
        self.assertEqual(result["status"], "complete_for_scheduled_queries")

    def test_checkpoint_rejects_changed_query(self):
        a = FakeAdapter({None: Page([], 0, exhausted=True)})
        self.engine(a).run(Query("first"))
        with self.assertRaises(ValueError):
            self.engine(a).run(Query("different"))

    def test_corrupted_page_rejected(self):
        a = FakeAdapter({None: Page([rec()], 1, exhausted=True)})
        self.engine(a).run(Query("test"))
        page = next((self.root / "run/pages").glob("*.json"))
        page.write_text("{}")
        with self.assertRaises(SourceError):
            self.engine(a).run(Query("test"))

    def test_trial_and_publication_mentions_are_distinct(self):
        rows = [rec(), rec("PMID1", source="pubmed", kind="publication",
                          ids={"pmid": ["1"], "nct": ["NCT00000001"]}),
                rec("PMID2", source="pubmed", kind="publication",
                    ids={"pmid": ["2"], "nct": ["NCT00000001"]})]
        self.assertEqual(len(deduplicate(rows)), 3)

    def test_transitive_exact_dedup_keeps_provenance(self):
        rows = [rec("a", source="pubmed", kind="publication", ids={"pmid": ["1"]}),
                rec("b", source="europe_pmc", kind="publication", ids={"pmid": ["1"], "doi": ["https://doi.org/10.1234/ABC"]}),
                rec("c", source="crossref", kind="publication", ids={"doi": ["10.1234/abc"]})]
        merged = deduplicate(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(len(merged[0]["provenance"]), 3)

    def test_different_trials_same_molecule_not_merged(self):
        rows = [rec(), rec("NCT00000002")]
        rows[1].title = rows[0].title
        self.assertEqual(len(deduplicate(rows)), 2)

    def test_registry_identifier_families(self):
        ids = extract_identifiers("NCT05030779, UMIN000033564, jRCT2090220384, ChiCTR2300072200")
        self.assertEqual(set(ids), {"nct", "umin", "jrct", "chictr"})

    def test_handoff_does_not_create_clinical_claims(self):
        report = {"records": deduplicate([rec()]), "coverage": []}
        row = evidence_candidates(report)["candidates"][0]
        self.assertEqual(row["clinical_claims"], [])
        self.assertEqual(row["effect_estimates"], [])
        self.assertFalse(row["regulatory_decision_verified"])

    def test_known_items_have_explicit_denominator(self):
        result = known_item_recall({"records": deduplicate([rec()])},
                                   [{"namespace": "nct", "id": "NCT00000001"}, {"namespace": "nct", "id": "NCT00000002"}])
        self.assertEqual(result["recall"], 0.5)

    def test_ranking_identifier_priority_and_no_clinical_score(self):
        rows = deduplicate([rec(), rec("NCT00000002")])
        result = rank(rows, Query("test", identifiers=["NCT00000002"]))
        self.assertTrue(result[0]["exact_identifier"])
        self.assertNotIn("clinical_score", result[0])

    def test_semantic_vectors_require_provenance(self):
        rows = deduplicate([rec()])
        with self.assertRaises(ValueError):
            rank(rows, Query("test"), embeddings={}, query_vector=[1.0])

    def test_cache_replay_retains_source_capture_time(self):
        calls = []
        def opener(*args, **kwargs):
            calls.append(1)
            return Response()
        tr = HttpTransport(self.root / "cache", opener=opener)
        first = tr.get("https://api.crossref.org/works", source="crossref", min_interval=0)
        offline = HttpTransport(self.root / "cache", offline=True)
        second = offline.get("https://api.crossref.org/works", source="crossref", min_interval=0)
        self.assertEqual(first.receipt["fetched_at"], second.receipt["fetched_at"])
        self.assertTrue(second.receipt["cache_hit"])
        self.assertEqual(len(calls), 1)

    def test_corrupt_cached_body_is_not_silently_trusted(self):
        tr = HttpTransport(self.root / "cache", opener=lambda *a, **k: Response())
        tr.get("https://api.crossref.org/works", source="crossref", min_interval=0)
        next((self.root / "cache/blobs").glob("*.bin")).write_bytes(b"corrupt")
        with self.assertRaises(SourceError):
            tr.get("https://api.crossref.org/works", source="crossref", min_interval=0)

    def test_retry_429_and_count_attempts(self):
        calls = []
        def opener(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise urllib.error.HTTPError(a[0].full_url, 429, "slow", {"Retry-After": "0"}, io.BytesIO(b"rate"))
            return Response()
        tr = HttpTransport(self.root / "cache", opener=opener, sleeper=lambda s: None)
        tr.get("https://api.crossref.org/works", source="crossref", min_interval=0)
        self.assertEqual(tr.metrics()["network_calls"], 2)
        self.assertEqual(tr.metrics()["failed_requests"], 1)

    def test_403_is_not_retried_or_cached_as_empty(self):
        calls = []
        def opener(*a, **k):
            calls.append(1)
            raise urllib.error.HTTPError(a[0].full_url, 403, "denied", {}, io.BytesIO(b"denied"))
        tr = HttpTransport(self.root / "cache", opener=opener)
        with self.assertRaises(SourceError) as caught:
            tr.get("https://api.fda.gov/drug/drugsfda.json", source="openfda", min_interval=0)
        self.assertEqual(caught.exception.category, "access_denied")
        self.assertEqual(len(calls), 1)
        self.assertEqual(list((self.root / "cache/responses").glob("*")), [])

    def test_private_url_rejected_before_network(self):
        tr = HttpTransport(self.root / "cache", opener=lambda *a, **k: self.fail("network"))
        with self.assertRaises(SourceError):
            tr.get("http://127.0.0.1:8926/", source="invalid")

    def test_offline_miss_never_networks(self):
        tr = HttpTransport(self.root / "cache", offline=True, opener=lambda *a, **k: self.fail("network"))
        with self.assertRaises(SourceError):
            tr.get("https://api.crossref.org/works", source="crossref")

    def test_response_byte_budget(self):
        tr = HttpTransport(self.root / "cache", max_bytes=3, opener=lambda *a, **k: Response())
        with self.assertRaises(SourceError):
            tr.get("https://api.crossref.org/works", source="crossref", min_interval=0)


    def test_expansion_preserves_concept_intersection_and_context(self):
        from retrieval_coverage.planner import plan
        stages = plan(Query("iPSC Parkinson"))
        expanded = next(x["query"]["text"] for x in stages if x["stage"] == "synonyms")
        self.assertIn(" AND ", expanded)
        named = next(x["query"]["text"] for x in plan(Query("olaparib breast cancer")) if x["stage"] == "synonyms")
        self.assertIn("AND (breast cancer)", named)

    def test_short_synonyms_are_word_bounded(self):
        from retrieval_coverage.planner import expansion_terms
        terms, _ = expansion_terms(Query("selected therapy"))
        self.assertNotIn("systemic lupus erythematosus", terms)

    def test_date_partitions_are_disjoint_and_cover_original(self):
        from retrieval_coverage.planner import split_date_query
        queries = split_date_query(Query("test", since="2020-01-01", until="2020-01-04", date_field="published"))
        self.assertEqual([(q.since, q.until) for q in queries], [("2020-01-01", "2020-01-02"), ("2020-01-03", "2020-01-04")])

    def test_jrct_letter_prefixes(self):
        ids = extract_identifiers("jRCTa050190117 jRCTs041230001")
        self.assertEqual(len(ids["jrct"]), 2)

    def test_followup_queue_advances_to_unscheduled_identifiers(self):
        class Adapter:
            version = "fixture/1"
            def __init__(self):
                self.calls = []
            def search(self, query, cursor=None):
                identifier = query.identifiers[0] if query.identifiers else query.text
                self.calls.append(identifier)
                rows = [rec(source="ctgov"), rec("NCT00000002", source="ctgov")] if query.text == "seed" else [rec(identifier, source="ctgov")]
                return Page(rows, len(rows), exhausted=True)
        a = Adapter()
        engine = Retriever({"ctgov": a}, self.root / "run")
        first = engine.run(Query("seed"), followup_limit=1)
        second = engine.run(Query("seed"), followup_limit=1)
        self.assertEqual(first["followups"]["remaining_identifiers"], 1)
        self.assertEqual(second["followups"]["remaining_identifiers"], 0)
        self.assertEqual(a.calls, ["seed", "NCT00000001", "NCT00000002"])

    def test_citation_cursor_dict_and_seed_key_are_stable(self):
        class Adapter:
            version = "fixture/1"
            def __init__(self):
                self.ref_calls = []
            def search(self, query, cursor=None):
                return Page([rec("MED:1", source="europe_pmc", kind="publication", ids={"pmid": ["1"]})], 1, exhausted=True)
            def references(self, seed, page=1, page_size=100, direction="references"):
                self.ref_calls.append((direction, page))
                if direction == "citations":
                    return Page([], 0, exhausted=True)
                if page == 1:
                    return Page([rec("MED:2", source="europe_pmc", kind="publication", ids={"pmid": ["2"]})], 2, next_cursor={"page": 2, "direction": direction})
                self.assert_integer = isinstance(page, int)
                return Page([rec("MED:3", source="europe_pmc", kind="publication", ids={"pmid": ["3"]})], 2, exhausted=True)
        a = Adapter()
        engine = Retriever({"europe_pmc": a}, self.root / "run")
        first = engine.run(Query("seed"), citation_limit=1, max_pages_per_lane=1)
        second = engine.run(Query("seed"), citation_limit=0, max_pages_per_lane=1)
        self.assertTrue(a.assert_integer)
        self.assertEqual(a.ref_calls.count(("references", 1)), 1)
        self.assertEqual(a.ref_calls.count(("references", 2)), 1)
        self.assertEqual(second["counts"]["unique_records"], 3)

    def test_explicit_exclusions_count_without_false_missing(self):
        a = FakeAdapter({None: Page([rec()], 2, exhausted=True, raw_count=2, excluded=1, exclusion_reasons={"unparseable": 1})})
        report = self.engine(a).run(Query("test"))
        self.assertEqual(report["coverage"][0]["processed"], 2)
        self.assertEqual(report["coverage"][0]["excluded"], 1)
        self.assertEqual(report["coverage"][0]["remaining"], 0)
        self.assertEqual(report["status"], "complete_for_scheduled_queries")

    def test_exact_identifier_lane_has_no_restrictive_keyword_clause(self):
        from retrieval_coverage.planner import plan
        stages = plan(Query("40240591", identifiers=["40240591"]))
        direct = next(x for x in stages if x["stage"] == "identifier")
        self.assertEqual(direct["query"]["text"], "")
        self.assertEqual(direct["query"]["identifiers"], ["40240591"])

    def test_native_field_query_is_not_automatically_rewritten(self):
        from retrieval_coverage.planner import plan
        stages = plan(Query('"Parkinson Disease"[MeSH Terms] AND iPSC'))
        self.assertFalse(any(x["stage"] == "synonyms" for x in stages))
        self.assertEqual(stages[0]["expansion_status"], "native_syntax_preserved_no_automatic_rewrite")


    def test_ctis_and_euct_namespace_aliases_match_same_trial(self):
        rows = [rec("a", source="ctis", ids={"ctis": ["2024-510272-24-00"]}),
                rec("b", source="ctgov", ids={"euct": ["2024-510272-24-00"]})]
        merged = deduplicate(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["identifiers"]["euct"], ["2024-510272-24-00"])


if __name__ == "__main__":
    unittest.main()
