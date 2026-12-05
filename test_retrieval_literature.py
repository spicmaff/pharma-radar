"""Deterministic adapter contract tests.

Responses below are deliberately small synthetic schema fixtures, not a clinical
benchmark or measured live coverage. Real controls/results are stored separately.
"""
import unittest

from retrieval_coverage.models import Query, Record, SourceError
from retrieval_coverage.literature import (
    EuropePMCAdapter, PubMedAdapter, CrossrefAdapter, OpenAlexAdapter,
    _registry, _pubmed_record, _xml, _openalex_record,
)


class Transport:
    def __init__(self, jsons=(), texts=()):
        self.jsons = list(jsons)
        self.texts = list(texts)
        self.calls = []

    def get_json(self, url, params=None, **kw):
        self.calls.append(("json", url, params, kw))
        return self.jsons.pop(0)

    def get_text(self, url, params=None, **kw):
        self.calls.append(("text", url, params, kw))
        return self.texts.pop(0)


def epmc(items, total=None, token=None):
    return dict(version="6.9", hitCount=len(items) if total is None else total,
                nextCursorMark=token, resultList=dict(result=items))


def medline(pmid="100", **overrides):
    record = dict(id=pmid, pmid=pmid, source="MED", title="Schema test record")
    record.update(overrides)
    return record


def pubmed_xml(pmid="100", abstract="Protocol NCT05030779"):
    return ('<PubmedArticleSet><PubmedArticle><MedlineCitation>'
            '<PMID Version="2">' + pmid + '</PMID><DateRevised><Year>2025</Year>'
            '<Month>10</Month><Day>12</Day></DateRevised><Article>'
            '<ArticleTitle>Schema test <i>record</i></ArticleTitle>'
            '<Journal><Title>Unit journal</Title><JournalIssue><PubDate><Year>2025</Year>'
            '<Month>Sep</Month></PubDate></JournalIssue></Journal>'
            '<Abstract><AbstractText Label="METHODS">' + abstract + '</AbstractText></Abstract>'
            '<PublicationTypeList><PublicationType>Journal Article</PublicationType>'
            '</PublicationTypeList><Language>jpn</Language></Article></MedlineCitation>'
            '<PubmedData><ArticleIdList><ArticleId IdType="doi">10.1234/TEST</ArticleId>'
            '<ArticleId IdType="pmc">PMC100</ArticleId></ArticleIdList></PubmedData>'
            '</PubmedArticle></PubmedArticleSet>')


def crossref(items, total=None, token=None):
    return {"message-version": "1.0.0", "message": {
        "items": items, "total-results": len(items) if total is None else total,
        "next-cursor": token}}


def work(identifier="W100", **extra):
    item = dict(id="https://openalex.org/" + identifier, display_name="Unit title",
                type="article", publication_date="2025-01-03")
    item.update(extra)
    return item


class LiteratureTests(unittest.TestCase):
    def test_epmc_unrestricted_keeps_preprints_and_pmc_only(self):
        t = Transport([epmc([medline(), dict(id="PPR101", source="PPR", title="Preprint"),
                            dict(id="PMC102", source="PMC", title="PMC-only")])])
        p = EuropePMCAdapter(t).search(Query("cell therapy"))
        self.assertNotIn("SRC:MED", t.calls[0][2]["query"])
        self.assertEqual([r.kind for r in p.records], ["publication", "preprint", "publication"])
        self.assertEqual(p.records[2].identifiers["pmcid"], ["PMC102"])
        self.assertTrue(p.exhausted)

    def test_epmc_follows_short_page_when_cursor_and_count_remain(self):
        t = Transport([epmc([medline("100")], 3, "next"),
                       epmc([medline("101"), medline("102")], 3, "end")])
        a = EuropePMCAdapter(t)
        first = a.search(Query("cell therapy", page_size=2))
        self.assertFalse(first.exhausted)
        self.assertEqual(first.next_cursor, {"token": "next", "offset": 1})
        second = a.search(Query("cell therapy", page_size=2), first.next_cursor)
        self.assertTrue(second.exhausted)
        self.assertEqual(t.calls[1][2]["cursorMark"], "next")

    def test_epmc_does_not_claim_exhaustion_on_stalled_cursor(self):
        p = EuropePMCAdapter(Transport([epmc([medline()], 10, "same")])).search(
            Query("cells"), {"token": "same", "offset": 1})
        self.assertFalse(p.exhausted)
        self.assertIsNone(p.next_cursor)
        self.assertTrue(any("stalled" in w for w in p.warnings))

    def test_epmc_metadata_flags_are_not_trial_country_or_phase(self):
        item = medline(abstractText="ChiCTR2300072200 and jRCT2090220384 and UMIN000033564",
                       language="jpn", isRetracted="Y", firstPublicationDate="2025-04-16",
                       firstIndexDate="2025-04-18")
        t = Transport([epmc([item])])
        p = EuropePMCAdapter(t).search(Query("islets", countries=["Japan"], phases=["PHASE1"]))
        r = p.records[0]
        self.assertEqual(r.countries, [])
        self.assertEqual(r.phases, [])
        self.assertEqual(r.metadata["registry_identifiers"]["chictr"], ["ChiCTR2300072200"])
        self.assertNotIn("jrct", r.identifiers)
        self.assertTrue(r.metadata["retracted"])
        self.assertEqual(r.dates["indexed"], "2025-04-18")
        self.assertEqual(len(p.warnings), 2)

    def test_epmc_count_conservation_for_malformed_rows(self):
        p = EuropePMCAdapter(Transport([epmc([medline(), {"title": "No identity"}])])).search(Query("cells"))
        self.assertEqual(p.raw_count, 2)
        self.assertEqual(len(p.records), 1)
        self.assertEqual(p.excluded, 1)
        self.assertEqual(p.exclusion_reasons, {"malformed_record": 1})

    def test_epmc_date_and_preprint_and_synonym_queries_are_explicit(self):
        t = Transport([epmc([])])
        EuropePMCAdapter(t).search(Query("cell", since="2025-01-01", until="2025-12-31",
                                         options={"preprints_only": True, "synonyms": True}))
        params = t.calls[0][2]
        self.assertIn("UPDATE_DATE:[2025-01-01 TO 2025-12-31]", params["query"])
        self.assertIn("SRC:PPR", params["query"])
        self.assertEqual(params["synonym"], "true")

    def test_epmc_unknown_date_semantic_fails_before_network(self):
        t = Transport()
        with self.assertRaises(SourceError):
            EuropePMCAdapter(t).search(Query("cell", since="2025-01-01", date_field="registered"))
        self.assertEqual(t.calls, [])

    def test_identifiers_keep_non_us_registry_names(self):
        expected = {"nct": ["NCT05030779"], "jrct": ["jRCT2090220384"],
                    "umin": ["UMIN000033564"], "chictr": ["ChiCTR2300072200"]}
        self.assertEqual(_registry("NCT05030779 jRCT2090220384 UMIN000033564 ChiCTR2300072200"),
                         expected)

    def test_jrct_letter_prefixes_are_retained_and_normalized(self):
        identifiers = _registry("JRCTA050190117 jRCTs041230131 jRCT2090220384")
        self.assertEqual(set(identifiers["jrct"]),
                         {"jRCTa050190117", "jRCTs041230131", "jRCT2090220384"})

    def test_eu_ct_number_is_not_misclassified_as_eudract_prefix(self):
        ids = _registry("EU CT 2024-510272-24-00; EudraCT 2014-003438-26")
        self.assertEqual(ids["euct"], ["2024-510272-24-00"])
        self.assertEqual(ids["eudract"], ["2014-003438-26"])

    def test_epmc_reference_page_retains_unresolved_reference(self):
        seed = Record("pubmed", "100", "publication", "Seed", "", identifiers={"pmid": ["100"]})
        t = Transport([{"version": "6.9", "hitCount": 3, "referenceList": {"reference": [
            {"id": "101", "source": "MED", "title": "Resolved"},
            {"title": "Unresolved reference", "authorString": "A"}]}}])
        p = EuropePMCAdapter(t).references(seed, page=1, page_size=2)
        self.assertEqual(p.raw_count, 2)
        self.assertEqual(p.records[1].kind, "reference")
        self.assertEqual(p.records[0].links[-1]["relation"], "cited_by")
        self.assertEqual(p.next_cursor, {"page": 2, "direction": "references"})

    def test_fulltext_access_gate_and_full_body_are_distinct(self):
        record = Record("europe_pmc", "MED:100", "publication", "Title", "",
                        identifiers={"pmcid": ["PMC100"]}, metadata={"is_open_access": False})
        t = Transport()
        with self.assertRaises(SourceError):
            EuropePMCAdapter(t).fulltext(record)
        self.assertEqual(t.calls, [])
        record.metadata["is_open_access"] = True
        t.texts.append('<article><front><article-meta>'
                       '<article-id pub-id-type="pmcid">PMC100</article-id>'
                       '<permissions><license>CC BY</license></permissions>'
                       '</article-meta></front><body><sec><title>Methods</title>'
                       '<p>Registered jRCT2090220384 and UMIN000033564.</p></sec></body>'
                       '<back><ref-list><ref id="r1"><mixed-citation>'
                       '<pub-id pub-id-type="doi">10.1234/CITED</pub-id></mixed-citation>'
                       '</ref></ref-list></back></article>')
        full = EuropePMCAdapter(t).fulltext(record)
        self.assertTrue(full.metadata["fulltext_retrieved"])
        self.assertIn("jRCT2090220384", full.metadata["fulltext_body"])
        self.assertEqual(full.metadata["license_text"], "CC BY")
        self.assertIn({"relation": "references", "namespace": "doi",
                       "identifier": "10.1234/cited", "locator": "r1"}, full.links)
        self.assertEqual(full.identifiers, {"pmcid": ["PMC100"]})

    def test_fulltext_rejects_mismatched_identity_and_missing_body(self):
        record = Record("europe_pmc", "MED:100", "publication", "Title", "",
                        identifiers={"pmcid": ["PMC100"]}, metadata={"is_open_access": True})
        for payload in [
                '<article><front><article-meta><article-id pub-id-type="pmcid">PMC101</article-id>'
                '</article-meta></front><body><p>Wrong article</p></body></article>',
                '<article><front><article-meta/></front></article>']:
            with self.assertRaises(SourceError):
                EuropePMCAdapter(Transport(texts=[payload])).fulltext(record)

    def test_xml_entity_is_rejected(self):
        with self.assertRaises(SourceError):
            _xml('<!DOCTYPE article [<!ENTITY x "x">]><article>&x;</article>')

    def test_pubmed_paging_and_exact_efetch_ids(self):
        t = Transport(
            [{"esearchresult": {"count": "2", "idlist": ["100", "101"]}}],
            [pubmed_xml("100"), pubmed_xml("101")])
        a = PubMedAdapter(t)
        first = a.search(Query("cell", page_size=1))
        second = a.search(Query("cell", page_size=1), first.next_cursor)
        self.assertFalse(first.exhausted)
        self.assertEqual(first.next_cursor["offset"], 1)
        self.assertTrue(second.exhausted)
        self.assertEqual(t.calls[1][2]["id"], "100")
        self.assertEqual(t.calls[2][2]["id"], "101")
        self.assertEqual(sum("esearch" in call[1] for call in t.calls), 1)
        self.assertEqual(second.records[0].identifiers["doi"], ["10.1234/test"])

    def test_pubmed_cited_doi_is_relation_not_article_identity(self):
        from retrieval_coverage.identity import deduplicate
        references = ('<ReferenceList><Reference><Citation>Cited work</Citation>'
                      '<ArticleIdList><ArticleId IdType="doi">10.9999/REFERENCE</ArticleId>'
                      '<ArticleId IdType="pubmed">200</ArticleId></ArticleIdList>'
                      '</Reference></ReferenceList>')
        payload = pubmed_xml("100").replace('</PubmedData>', references + '</PubmedData>')
        citing = _pubmed_record(_xml(payload).find('PubmedArticle'))
        cited = _pubmed_record(_xml(pubmed_xml("200").replace('10.1234/TEST', '10.9999/REFERENCE')
                                   .replace('PMC100', 'PMC200')).find('PubmedArticle'))
        self.assertEqual(citing.identifiers['doi'], ['10.1234/test'])
        self.assertEqual(len(deduplicate([citing, cited])), 2)
        self.assertTrue(any(link.get('relation') == 'references' and
                            link.get('namespace') == 'doi' and
                            link.get('identifier') == '10.9999/reference'
                            for link in citing.links))
        self.assertTrue(any(link.get('relation') == 'references' and
                            link.get('namespace') == 'pmid' and link.get('identifier') == '200'
                            for link in citing.links))

    def test_pubmed_book_own_ids_do_not_include_references(self):
        payload = ('<PubmedBookArticle><BookDocument><PMID>300</PMID>'
                   '<ArticleTitle>Book chapter</ArticleTitle></BookDocument>'
                   '<PubmedBookData><ArticleIdList><ArticleId IdType="doi">10.1234/CHAPTER</ArticleId>'
                   '</ArticleIdList><ReferenceList><Reference><ArticleIdList>'
                   '<ArticleId IdType="doi">10.9999/REFERENCE</ArticleId></ArticleIdList>'
                   '</Reference></ReferenceList></PubmedBookData></PubmedBookArticle>')
        record = _pubmed_record(_xml(payload))
        self.assertEqual(record.identifiers['doi'], ['10.1234/chapter'])
        self.assertTrue(record.metadata['is_book'])

    def test_pubmed_uses_one_frozen_uid_snapshot_across_pages(self):
        t = Transport([{"esearchresult": {"count": "2", "idlist": ["100", "101"]}}],
                      [pubmed_xml("100"), pubmed_xml("101")])
        adapter = PubMedAdapter(t)
        first = adapter.search(Query("cell", page_size=1))
        second = adapter.search(Query("cell", page_size=1), first.next_cursor)
        searches = [call for call in t.calls if "esearch" in call[1]]
        self.assertEqual(len(searches), 1)
        self.assertEqual(searches[0][2]["retmax"], 10000)
        self.assertEqual(first.next_cursor["ids"], ["100", "101"])
        self.assertEqual(first.next_cursor["offset"], 1)
        self.assertTrue(first.next_cursor["id_set_sha"])
        self.assertEqual([r.source_id for r in second.records], ["101"])
        self.assertTrue(second.exhausted)

    def test_pubmed_cursor_without_frozen_snapshot_is_rejected_before_io(self):
        transport = Transport()
        with self.assertRaises(SourceError) as error:
            PubMedAdapter(transport).search(Query("cell"), {"offset": 10})
        self.assertEqual(error.exception.category, "invalid_cursor")
        self.assertEqual(transport.calls, [])

    def test_pubmed_frozen_cursor_rejects_tampering_and_query_change(self):
        from copy import deepcopy
        t = Transport([{"esearchresult": {"count": "2", "idlist": ["100", "101"]}}],
                      [pubmed_xml("100")])
        a = PubMedAdapter(t)
        cursor = a.search(Query("cell", page_size=1)).next_cursor
        cases = []
        bad = deepcopy(cursor); bad["ids"][1] = "102"; cases.append((Query("cell"), bad))
        bad = deepcopy(cursor); bad["offset"] = -1; cases.append((Query("cell"), bad))
        bad = deepcopy(cursor); bad["total"] = 3; cases.append((Query("cell"), bad))
        cases.append((Query("different disease"), cursor))
        call_count = len(t.calls)
        for query, state in cases:
            with self.assertRaises(SourceError) as error:
                a.search(query, state)
            self.assertEqual(error.exception.category, "invalid_cursor")
        self.assertEqual(len(t.calls), call_count)

    def test_pubmed_incomplete_initial_uid_list_fails_explicitly(self):
        t = Transport([{"esearchresult": {"count": "2", "idlist": ["100"]}}])
        with self.assertRaises(SourceError) as error:
            PubMedAdapter(t).search(Query("cell", page_size=1))
        self.assertEqual(error.exception.category, "invalid_response")
        self.assertEqual(len(t.calls), 1)

    def test_pubmed_partial_dates_and_languages_preserved(self):
        r = _pubmed_record(_xml(pubmed_xml()).find("PubmedArticle"))
        self.assertEqual(r.dates["published"], "2025-09")
        self.assertEqual(r.dates["updated"], "2025-10-12")
        self.assertEqual(r.metadata["language"], "jpn")
        self.assertEqual(r.title, "Schema test record")
        self.assertEqual(r.metadata["registry_identifiers"]["nct"], ["NCT05030779"])
        self.assertNotIn("nct", r.identifiers)

    def test_pubmed_missing_efetch_not_counted_as_complete(self):
        t = Transport([{"esearchresult": {"count": "2", "idlist": ["100", "101"]}}],
                      [pubmed_xml("100")])
        p = PubMedAdapter(t).search(Query("cell"))
        self.assertEqual(p.raw_count, 2)
        self.assertEqual(p.excluded, 1)
        self.assertFalse(p.exhausted)
        self.assertIsNone(p.next_cursor)
        self.assertIn("missing_or_malformed_efetch_record", p.exclusion_reasons)

    def test_pubmed_provider_window_is_not_exhaustion(self):
        ids = [str(n) for n in range(1, 10001)]
        t = Transport([{"esearchresult": {"count": "12000", "idlist": ids}}],
                      [pubmed_xml("1"), pubmed_xml("10000")])
        adapter = PubMedAdapter(t)
        first = adapter.search(Query("cell", page_size=1))
        cursor = dict(first.next_cursor, offset=9999)
        p = adapter.search(Query("cell", page_size=1), cursor)
        self.assertFalse(p.exhausted)
        self.assertIsNone(p.next_cursor)
        self.assertTrue(any("provider_window" in w for w in p.warnings))

    def test_pubmed_error_payload_cannot_be_an_empty_success(self):
        t = Transport([{"esearchresult": {"count": "0", "idlist": [],
                                       "errorlist": {"fieldsnotfound": ["bad"]}}}])
        with self.assertRaises(SourceError):
            PubMedAdapter(t).search(Query("bad"))

    def test_crossref_cursor_sort_date_and_relations(self):
        row = dict(DOI="10.1234/PAPER", title=["Title"], type="posted-content", subtype="preprint",
                   abstract="<jats:p>ChiCTR2300072200</jats:p>",
                   relation={"is-preprint-of": [{"id": "10.1234/PUBLISHED", "id-type": "doi"}]},
                   reference=[{"DOI": "10.1234/OTHER"}],
                   deposited={"date-time": "2025-01-02T03:04:05Z"})
        t = Transport([crossref([row], 2, "next"), crossref([], 2, "end")])
        a = CrossrefAdapter(t)
        p = a.search(Query("islets", page_size=1, since="2025-01-01"))
        self.assertEqual(t.calls[0][2]["sort"], "score")
        self.assertEqual(t.calls[0][2]["filter"], "from-update-date:2025-01-01")
        self.assertGreaterEqual(t.calls[0][3]["min_interval"], 1)
        self.assertEqual(p.records[0].kind, "preprint")
        self.assertEqual(p.records[0].identifiers["doi"], ["10.1234/paper"])
        self.assertTrue(any(x["relation"] == "is-preprint-of" for x in p.records[0].links))
        a.search(Query("islets", page_size=1, since="2025-01-01"), p.next_cursor)
        self.assertEqual(t.calls[1][2]["cursor"], "next")

    def test_crossref_doi_lookup_requires_exact_match(self):
        t = Transport([{"message": {"DOI": "10.1234/wrong", "title": ["Wrong"]}}])
        with self.assertRaises(SourceError):
            CrossrefAdapter(t).search(Query("", identifiers=["10.1234/wanted"]))

    def test_openalex_basic_paging_supported_max_and_budget(self):
        t = Transport([dict(meta=dict(count=300), results=[work()])])
        p = OpenAlexAdapter(t).search(Query("cells", page_size=1000))
        self.assertEqual(t.calls[0][2]["per_page"], 100)
        self.assertEqual(t.calls[0][2]["page"], 1)
        self.assertEqual(t.calls[0][2]["include_pulled"], "true")
        self.assertEqual(p.next_cursor, {"page": 2})
        self.assertNotIn("api_key", t.calls[0][2])
        self.assertNotIn("rerank", t.calls[0][2])

    def test_openalex_keyless_window_remains_partial(self):
        t = Transport([dict(meta=dict(count=12000), results=[work()])])
        p = OpenAlexAdapter(t).search(Query("cells", page_size=100), {"page": 100})
        self.assertFalse(p.exhausted)
        self.assertIsNone(p.next_cursor)
        self.assertTrue(any("provider_window" in x for x in p.warnings))

    def test_openalex_paid_update_filter_is_rejected_before_io(self):
        t = Transport()
        with self.assertRaises(SourceError) as err:
            OpenAlexAdapter(t).search(Query("cells", since="2025-01-01"))
        self.assertEqual(err.exception.category, "unsupported_date_filter")
        self.assertEqual(t.calls, [])

    def test_source_receipt_survives_cached_parse_and_openalex_id_lookup(self):
        import json
        from retrieval_coverage.transport import Response
        class Cached:
            def get(self, url, params=None, **kw):
                self.url = url
                return Response(json.dumps(work("W100")).encode(), {},
                                {"fetched_at": "2025-01-02T03:04:05Z", "url": url,
                                 "sha256": "a" * 64, "status": 200, "cache_hit": True})
        transport = Cached()
        p = OpenAlexAdapter(transport).search(Query("", identifiers=["W100"]))
        self.assertEqual(p.records[0].retrieved_at, "2025-01-02T03:04:05Z")
        self.assertTrue(transport.url.endswith("/W100"))
        self.assertEqual(p.records[0].metadata["snapshot"]["sha256"], "a" * 64)
        self.assertTrue(p.exhausted)

    def test_openalex_abstract_reconstruction_and_affiliation_semantics(self):
        r = _openalex_record(work(
            abstract_inverted_index={"ChiCTR2300072200": [1], "Trial": [0]},
            ids={"doi": "https://doi.org/10.1234/TEST", "pmid": "https://pubmed.ncbi.nlm.nih.gov/100"},
            is_retracted=True, authorships=[{"countries": ["CN"]}]))
        self.assertEqual(r.abstract, "Trial ChiCTR2300072200")
        self.assertEqual(r.identifiers["pmid"], ["100"])
        self.assertEqual(r.countries, [])
        self.assertTrue(r.metadata["is_retracted"])
        self.assertEqual(r.metadata["author_affiliation_countries"], ["CN"])


if __name__ == "__main__":
    unittest.main()
