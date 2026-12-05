"""Synthetic structural fixtures verify adapters; they are not clinical evidence."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from retrieval_coverage.models import Query, SourceError
from retrieval_coverage.registries import (
    CTGOV_URL, FDA_URL, EMA_URL, PMDA_URL, ClinicalTrialsGovAdapter, OpenFDAAdapter,
    EMAAdapter, PMDAAdapter, FDACBERAdapter, registry_identifiers, _date_matches, _matcher)
from retrieval_coverage.national import OfficialExportAdapter, NationalAccessAdapter, source_capabilities, _phase_values


class Response:
    def __init__(self, value, headers=None):
        self.body = (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)).encode()
        self.headers = headers or {}
        self.receipt = {"fetched_at": "2026-12-04T10:00:00+00:00"}

    @property
    def text(self):
        return self.body.decode()

    def json(self):
        return json.loads(self.body)


class Transport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, **kwargs):
        self.calls.append((url, params, kwargs))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def trial(identifier="NCT01234567"):
    return {
        "protocolSection": {
            "identificationModule": {
                "nctId": identifier, "briefTitle": "Synthetic CAR-T registry fixture",
                "secondaryIdInfos": [{"id": "jRCT2090220384"}, {"id": "2018-001485-42"}],
                "orgStudyIdInfo": {"id": "Sponsor-01"}},
            "statusModule": {"overallStatus": "TERMINATED",
                             "lastUpdatePostDateStruct": {"date": "2026-12-01", "type": "ACTUAL"},
                             "studyFirstPostDateStruct": {"date": "2020-04-04", "type": "ACTUAL"}},
            "designModule": {"phases": ["EARLY_PHASE1"], "studyType": "INTERVENTIONAL"},
            "contactsLocationsModule": {"locations": [{"country": "China"}, {"country": "China"}]},
            "referencesModule": {"references": [{"pmid": "40993243", "type": "RESULT",
                                                "citation": "doi: 10.1038/s41591-025-03937-8."}]},
            "armsInterventionsModule": {"interventions": [{"name": "CAR-T", "type": "BIOLOGICAL"}]},
        },
        "derivedSection": {"miscInfoModule": {"versionHolder": "2026-12-03"}},
        "hasResults": False,
    }


def fda(app="NDA206162"):
    return {"application_number": app, "products": [{"brand_name": "LYNPARZA",
             "active_ingredients": [{"name": "OLAPARIB"}]}],
            "submissions": [{"submission_status": "AP", "submission_status_date": "20141219",
                             "application_docs": [{"type": "Letter", "url": "https://www.accessdata.fda.gov/example.pdf"}]}]}


def ema(name="Lynparza", ident="EMEA/H/C/003726", **kwargs):
    row = {"category": "Human", "name_of_medicine": name, "ema_product_number": ident,
           "international_non_proprietary_name_common_name": "olaparib",
           "active_substance": "olaparib", "medicine_status": "Authorised",
           "medicine_url": "https://www.ema.europa.eu/en/medicines/human/EPAR/" + name.lower(),
           "last_updated_date": "01/12/2026", "first_published_date": "10/01/2015",
           "marketing_authorisation_date": "16/12/2014", "european_commission_decision_date": "01/12/2026",
           "revision_number": "12"}
    row.update(kwargs)
    return row


def emapage(rows, stamp="2026-12-04T06:00:00Z"):
    return Response({"meta": {"total_records": len(rows), "timestamp": stamp}, "data": rows})


PMDA_HTML = """<html><table><tr><th>Brand Name</th><th>Non-proprietary Name</th><th>Approved In</th><th>English</th><th>Japanese</th></tr>
<tr><td>Abecma <sup>Initial Approval</sup></td><td>Idecabtagene vicleucel</td><td>January 2022</td><td><a href="/files/a.pdf">English</a></td><td><a href="/files/b.pdf">Japanese</a></td></tr>
<tr><td>HeartSheet</td><td>Human autologous cell sheet</td><td>September 2015 (Conditional and time-limited approval)</td><td><a href="/files/c.pdf">English</a></td><td><a href="/files/d.pdf">Japanese</a></td></tr>
<tr><td>HeartSheet</td><td>Human autologous cell sheet</td><td>Full approval was rejected (as of July 24, 2024).</td><td><a href="/files/e.pdf">English</a></td><td><a href="/files/f.pdf">Japanese</a></td></tr>
</table></html>"""


class RegistryAdapterTests(unittest.TestCase):
    def test_ctgov_paginates_even_empty_page_with_token(self):
        transport = Transport(Response({"studies": [], "totalCount": 1, "nextPageToken": "token"}))
        page = ClinicalTrialsGovAdapter(transport).search(Query("CAR-T"))
        self.assertFalse(page.exhausted)
        self.assertEqual(page.next_cursor, "token")
        self.assertEqual(page.raw_count, 0)

    def test_ctgov_early_phase_and_terminated_retained(self):
        t = Transport(Response({"studies": [trial()], "totalCount": 1}))
        page = ClinicalTrialsGovAdapter(t).search(Query("CAR-T", countries=["CN"], phases=["EARLY_PHASE1"],
                                                       since="2020-01-01", until="2026-12-04"))
        row = page.records[0]
        self.assertEqual(row.phases, ["EARLY_PHASE1"])
        self.assertEqual(row.metadata["status"], "TERMINATED")
        self.assertEqual(row.countries, ["China"])
        self.assertIn('AREA[LocationCountry]"China"', t.calls[0][1]["query.term"])
        self.assertIn("AREA[Phase]EARLY_PHASE1", t.calls[0][1]["query.term"])
        self.assertIn("LastUpdatePostDate", t.calls[0][1]["query.term"])
        self.assertNotIn("filter.overallStatus", t.calls[0][1])

    def test_ctgov_trial_publication_identity_is_not_collapsed(self):
        page = ClinicalTrialsGovAdapter(Transport(Response({"studies": [trial()], "totalCount": 1}))).search(Query("CAR-T"))
        row = page.records[0]
        self.assertEqual(row.identifiers["jrct"], ["jRCT2090220384"])
        self.assertEqual(row.identifiers["eudract"], ["2018-001485-42"])
        self.assertNotIn("pmid", row.identifiers)
        self.assertNotIn("doi", row.identifiers)
        self.assertTrue(any(x.get("identifier") == "40993243" for x in row.links))
        self.assertFalse(row.metadata["has_results"])
        self.assertIn("2026-12-01", row.source_version)

    def test_ctgov_invalid_record_counted_not_lost(self):
        page = ClinicalTrialsGovAdapter(Transport(Response({"studies": [trial(), {"bad": 1}], "totalCount": 2}))).search(Query("CAR-T"))
        self.assertEqual((len(page.records), page.excluded, page.raw_count), (1, 1, 2))
        self.assertEqual(page.exclusion_reasons, {"invalid_registry_record": 1})

    def test_ctgov_repeated_token_is_error(self):
        adapter = ClinicalTrialsGovAdapter(Transport(Response({"studies": [], "nextPageToken": "x"})))
        with self.assertRaises(SourceError):
            adapter.search(Query("CAR-T"), "x")

    def test_ctgov_bad_total_is_error(self):
        with self.assertRaises(SourceError):
            ClinicalTrialsGovAdapter(Transport(Response({"studies": [], "totalCount": "1"}))).search(Query("x"))

    def test_ctgov_phase_unknown_and_eu_not_silently_ignored(self):
        adapter = ClinicalTrialsGovAdapter(Transport())
        for q in [Query("x", phases=["phase 5"]), Query("x", countries=["EU"])]:
            with self.assertRaises(SourceError):
                adapter.search(q)

    def test_registry_identifier_families_do_not_confuse_ctis_eudract(self):
        ids = registry_identifiers("NCT05030779 jRCT2090220384 UMIN000033564 ChiCTR2300072200 "
                                   "2022-500045-25-00 2018-001485-42 CTR20210412")
        self.assertEqual(ids["ctis"], ["2022-500045-25-00"])
        self.assertEqual(ids["eudract"], ["2018-001485-42"])
        self.assertEqual(ids["chictr"], ["ChiCTR2300072200"])
        self.assertEqual(ids["cde"], ["CTR20210412"])

    def test_fda_link_search_after_and_record_docs(self):
        link = FDA_URL + "?search_after=opaque&limit=1"
        transport = Transport(Response({"meta": {"results": {"total": 2}}, "results": [fda()]},
                                       {"link": '<' + link + '>; rel="next"'}),
                              Response({"meta": {"results": {"total": 2}}, "results": [fda("NDA208558")]}))
        adapter = OpenFDAAdapter(transport)
        first = adapter.search(Query("olaparib", page_size=1))
        second = adapter.search(Query("olaparib", page_size=1), first.next_cursor)
        self.assertEqual(transport.calls[1][0], link)
        self.assertIsNone(transport.calls[1][1])
        self.assertTrue(second.exhausted)
        self.assertEqual(first.records[0].dates["approved"], "2014-12-19")
        self.assertEqual(first.records[0].links[0]["relation"], "regulatory_document")

    def test_fda_foreign_link_cursor_is_never_fetched(self):
        transport = Transport()
        with self.assertRaises(SourceError):
            OpenFDAAdapter(transport).search(Query("x"), {"url": "https://evil.invalid/drug/drugsfda.json", "loaded": 1})
        self.assertFalse(transport.calls)

    def test_fda_zero_result_requires_explicit_error_body(self):
        error = SourceError("HTTP 404", status=404)
        error.response_body = b'{"error":{"code":"NOT_FOUND","message":"No matches found!"}}'
        page = OpenFDAAdapter(Transport(error)).search(Query("nothing"))
        self.assertEqual(page.total, 0)
        self.assertTrue(page.exhausted)
        with self.assertRaises(SourceError):
            OpenFDAAdapter(Transport(SourceError("HTTP 404", status=404))).search(Query("nothing"))

    def test_fda_403_is_unavailable_not_zero(self):
        with self.assertRaises(SourceError) as ctx:
            OpenFDAAdapter(Transport(SourceError("HTTP 403", status=403))).search(Query("olaparib"))
        self.assertEqual(ctx.exception.status, 403)

    def test_fda_event_date_cannot_cross_submission_rows(self):
        row = fda()
        row["submissions"].append({"submission_status": "WD", "submission_status_date": "20260101"})
        adapter = OpenFDAAdapter(Transport(Response({"meta": {"results": {"total": 1}}, "results": [row]})))
        page = adapter.search(Query("olaparib", since="2026-01-01", date_field="approved"))
        self.assertEqual(page.excluded, 1)
        self.assertEqual(page.exclusion_reasons, {"date_not_same_submission": 1})

    def test_regulatory_site_filters_and_unsupported_dates_are_rejected(self):
        for cls in (OpenFDAAdapter, EMAAdapter, PMDAAdapter):
            with self.assertRaises(SourceError):
                cls(Transport()).search(Query("x", countries=["JP"]))
        for cls in (OpenFDAAdapter, PMDAAdapter):
            with self.assertRaises(SourceError):
                cls(Transport()).search(Query("x", since="2020-01-01", date_field="updated"))

    def test_ema_catalogue_accounting_is_conserved_over_pages(self):
        rows = [ema(), ema("LynparzaTwo", "EMEA/H/C/123"),
                ema("Other", active_substance="other", international_non_proprietary_name_common_name="other"),
                ema("Veterinary", category="Veterinary")]
        transport = Transport(emapage(rows), emapage(rows))
        adapter = EMAAdapter(transport)
        first = adapter.search(Query("olaparib", page_size=1))
        second = adapter.search(Query("olaparib", page_size=1), first.next_cursor)
        self.assertEqual(first.total, 4)
        self.assertEqual(first.raw_count + second.raw_count, 4)
        self.assertEqual(first.excluded, 2)
        self.assertEqual(second.excluded, 0)
        self.assertTrue(second.exhausted)
        self.assertEqual(first.records[0].metadata["regulatory_jurisdiction"], "EU")
        self.assertEqual(first.records[0].countries, [])

    def test_ema_distinguishes_approval_and_updated_dates(self):
        transport = Transport(emapage([ema()]), emapage([ema()]))
        adapter = EMAAdapter(transport)
        old = adapter.search(Query("olaparib", since="2026-01-01", date_field="approved"))
        new = adapter.search(Query("olaparib", since="2026-01-01", date_field="updated"))
        self.assertEqual(len(old.records), 0)
        self.assertEqual(old.exclusion_reasons, {"outside_date_interval": 1})
        self.assertEqual(len(new.records), 1)
        self.assertEqual(new.records[0].dates["approved"], "2014-12-16")

    def test_ema_resume_rejects_changed_snapshot(self):
        rows = [ema(), ema("LynparzaTwo", "EMEA/H/C/123")]
        adapter = EMAAdapter(Transport(emapage(rows), emapage(rows, "2026-12-05T06:00:00Z")))
        page = adapter.search(Query("olaparib", page_size=1))
        with self.assertRaises(SourceError) as ctx:
            adapter.search(Query("olaparib", page_size=1), page.next_cursor)
        self.assertEqual(ctx.exception.category, "snapshot_changed")

    def test_ema_declared_total_mismatch_fails_closed(self):
        payload = Response({"meta": {"total_records": 2}, "data": [ema()]})
        with self.assertRaises(SourceError):
            EMAAdapter(Transport(payload)).search(Query("olaparib"))

    def test_local_boolean_and_multilingual_matching(self):
        match = _matcher(Query('("CAR-T" OR "T细胞") AND (lupus OR "狼疮")'))
        self.assertTrue(match("T细胞 系统性红斑狼疮"))
        self.assertTrue(match("CAR-T therapy for lupus"))
        self.assertFalse(match("CAR-T therapy for lymphoma"))
        self.assertFalse(_matcher(Query("car"))("cardiac"))

    def test_partial_date_filter_preserves_uncertainty(self):
        q = Query("x", since="2022-01-15", until="2022-01-20", date_field="approved")
        self.assertTrue(_date_matches("2022-01", q))
        self.assertFalse(_date_matches("2021-12", q))
        self.assertIsNone(_date_matches("", q))

    def test_pmda_retains_rejected_reports_without_inventing_approval(self):
        page = PMDAAdapter(Transport(Response(PMDA_HTML))).search(Query("HeartSheet"))
        self.assertEqual(page.total, 3)
        self.assertEqual(len(page.records), 2)
        rejected = [x for x in page.records if x.metadata["event_type"] == "rejected"][0]
        self.assertNotIn("approved", rejected.dates)
        self.assertTrue(all(x["access"] == "linked_not_downloaded" for x in rejected.links))
        self.assertEqual(rejected.countries, [])

    def test_pmda_month_filter_and_source_scope(self):
        page = PMDAAdapter(Transport(Response(PMDA_HTML))).search(
            Query("Abecma", since="2022-01-15", until="2022-01-20", date_field="approved"))
        self.assertEqual(len(page.records), 1)
        self.assertEqual(page.records[0].dates["approved"], "2022-01")
        self.assertEqual(page.records[0].metadata["date_precision"], "month")
        self.assertIn("selected", page.warnings[0])

    def test_pmda_schema_error_does_not_claim_zero(self):
        with self.assertRaises(SourceError):
            PMDAAdapter(Transport(Response("<html>challenge</html>"))).search(Query("x"))


    def test_fda_cber_catalogue_counts_and_no_fabricated_approval_date(self):
        html = '<table><tr><th>Product &amp; Trade Name</th><th>Manufacturer</th></tr>' \
               '<tr><td><a href="/vaccines-blood-biologics/abecma">ABECMA (idecabtagene vicleucel)</a></td><td>Manufacturer A</td></tr>' \
               '<tr><td><a href="/vaccines-blood-biologics/lantidra">LANTIDRA (donislecel)</a></td><td>Manufacturer B</td></tr></table>'
        page = FDACBERAdapter(Transport(Response(html))).search(Query("donislecel"))
        self.assertEqual((page.total, page.raw_count, page.excluded, len(page.records)), (2, 2, 1, 1))
        self.assertEqual(page.records[0].dates, {})
        self.assertEqual(page.records[0].metadata["approval_date"], "not_reported_in_catalogue")
        self.assertEqual(page.records[0].links[0]["access"], "linked_not_downloaded")
        self.assertEqual(page.records[0].source, "fda_cber")

    def test_fda_cber_rejects_all_unavailable_per_product_dates(self):
        for semantic in ("updated", "published", "approved", "decision"):
            with self.assertRaises(SourceError):
                FDACBERAdapter(Transport()).search(Query("cells", since="2020-01-01", date_field=semantic))

    def test_fda_cber_schema_drift_is_not_zero(self):
        with self.assertRaises(SourceError):
            FDACBERAdapter(Transport(Response("<table><tr><td>challenge</td><td>blocked</td></tr></table>"))).search(Query("cells"))

    def test_fda_cber_no_link_rows_are_explicit_exclusions(self):
        html = '<table><tr><th>Product &amp; Trade Name</th><th>Manufacturer</th></tr>' \
               '<tr><td>Broken link</td><td>Manufacturer</td></tr></table>'
        page = FDACBERAdapter(Transport(Response(html))).search(Query("Broken"))
        self.assertEqual(page.total, 1)
        self.assertEqual(page.exclusion_reasons, {"invalid_fda_cber_record": 1})

    def test_import_early_phase_is_not_relabelled_as_phase_one(self):
        self.assertEqual(_phase_values("Early Phase 1"), ["EARLY_PHASE1"])
        self.assertEqual(_phase_values("Phase 1-2"), ["PHASE1", "PHASE2"])
        self.assertEqual(_phase_values("Phase I/II"), ["PHASE1", "PHASE2"])
        self.assertEqual(_phase_values("Ⅰ期"), ["PHASE1"])
        self.assertEqual(_phase_values("第Ⅱ相"), ["PHASE2"])

    def test_fda_repeated_cursor_is_explicit_error(self):
        link = FDA_URL + "?search_after=same"
        adapter = OpenFDAAdapter(Transport(Response({"meta": {"results": {"total": 3}}, "results": [fda()]},
                                                       {"link": '<' + link + '>; rel="next"'})))
        with self.assertRaises(SourceError) as ctx:
            adapter.search(Query("olaparib"), {"url": link, "loaded": 1})
        self.assertEqual(ctx.exception.category, "pagination_error")

    def test_unbalanced_local_query_quotes_rejected(self):
        with self.assertRaises(ValueError):
            _matcher(Query('"unfinished'))


class NationalExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def adapter(self, source, text, suffix=".csv", **kwargs):
        path = self.root / ("export" + suffix)
        path.write_text(text, encoding="utf-8")
        return OfficialExportAdapter(source, path, origin_url="https://example.org/official-export",
                                     captured_at="2026-12-04T10:00:00+00:00", **kwargs)

    def test_national_policy_inventory_does_not_misrepresent_integration(self):
        policies = {x["source"]: x for x in source_capabilities()}
        self.assertFalse(policies["jrct"]["implemented"])
        self.assertFalse(policies["who_ictrp"]["implemented"])
        self.assertIsNone(policies["chictr"]["found"])
        self.assertIsNone(policies["grls"]["remaining"])
        self.assertFalse(policies["ctis"]["coverage_observed"])
        with self.assertRaises(SourceError) as ctx:
            NationalAccessAdapter("jrct").search(Query("iPSC"))
        self.assertEqual(ctx.exception.category, "restricted_terms")

    def test_restricted_import_checks_permission_before_file_read(self):
        adapter = OfficialExportAdapter("umin", self.root / "missing.csv",
                                        origin_url="https://www.umin.ac.jp/ctr/csvdata.html",
                                        captured_at="2026-12-04T10:00:00+00:00")
        with self.assertRaises(SourceError) as ctx:
            adapter.search(Query("iPSC"))
        self.assertEqual(ctx.exception.category, "restricted_terms")

    def test_ctis_csv_scope_dates_and_multilingual_text(self):
        adapter = self.adapter("ctis",
            'Trial number,Title of the trial,Medical conditions,Last updated,Trial phase,Countries\n'
            '2022-500045-25-00,T细胞 系统性红斑狼疮,狼疮,2026-12-01,Phase 1,China\n'
            '2022-500046-25-00,Unrelated example,other,2026-12-01,Phase 3,Japan\n')
        page = adapter.search(Query("狼疮", countries=["CN"], phases=["PHASE1"], since="2026-01-01"))
        self.assertEqual((page.total, page.raw_count, page.excluded), (2, 2, 1))
        self.assertEqual(page.records[0].identifiers["ctis"], ["2022-500045-25-00"])
        self.assertEqual(page.records[0].metadata["coverage_scope"], "supplied_export_only")
        self.assertFalse(page.records[0].metadata["record_url_present"])

    def test_who_xml_with_permission_retains_primary_and_secondary_ids(self):
        text = '<trials><trial><TrialID>ChiCTR2300072200</TrialID><Scientific_title>Synthetic islet trial</Scientific_title>' \
               '<Secondary_IDs>NCT05030779</Secondary_IDs><Countries>China</Countries><Phase>Phase 1</Phase></trial></trials>'
        page = self.adapter("who_ictrp", text, ".xml", rights_authorized=True).search(Query("islet"))
        self.assertEqual(page.records[0].identifiers["chictr"], ["ChiCTR2300072200"])
        self.assertEqual(page.records[0].identifiers["nct"], ["NCT05030779"])
        self.assertEqual(page.records[0].phases, ["PHASE1"])

    def test_xml_entities_are_rejected(self):
        text = '<!DOCTYPE x [<!ENTITY x "x">]><trials><trial><TrialID>&x;</TrialID></trial></trials>'
        with self.assertRaises(SourceError) as ctx:
            self.adapter("who_ictrp", text, ".xml", rights_authorized=True).search(Query("x"))
        self.assertEqual(ctx.exception.category, "invalid_export")

    def test_unverified_national_schema_requires_mapping(self):
        adapter = self.adapter("chictr", "id,title\nChiCTR2300072200,Test\n")
        with self.assertRaises(SourceError) as ctx:
            adapter.search(Query("Test"))
        self.assertEqual(ctx.exception.category, "schema_mapping_required")

    def test_mapped_national_export_and_invalid_record_accounting(self):
        adapter = self.adapter("chictr", "id,title\nChiCTR2300072200,Test cells\n,Missing identifier\n",
                               field_map={"source_id": "id", "title": "title"})
        page = adapter.search(Query("cells"))
        self.assertEqual((page.total, len(page.records), page.excluded), (2, 1, 1))
        self.assertEqual(page.exclusion_reasons, {"invalid_export_record": 1})

    def test_export_snapshot_change_breaks_resume(self):
        text = 'Trial number,Title of the trial\n2022-500045-25-00,Test one\n2022-500046-25-00,Test two\n'
        adapter = self.adapter("ctis", text)
        first = adapter.search(Query("Test", page_size=1))
        adapter.path.write_text(text + "2022-500047-25-00,Test three\n", encoding="utf-8")
        with self.assertRaises(SourceError) as ctx:
            adapter.search(Query("Test", page_size=1), first.next_cursor)
        self.assertEqual(ctx.exception.category, "snapshot_changed")

    def test_missing_date_is_counted_as_unknown_not_ancient(self):
        page = self.adapter("ctis", "Trial number,Title of the trial\n2022-500045-25-00,Test\n").search(
            Query("Test", since="2020-01-01"))
        self.assertEqual(page.exclusion_reasons, {"date_missing": 1})
        self.assertEqual(page.excluded, 1)

    def test_export_country_is_not_inferred_from_registry(self):
        page = self.adapter("jrct", "id,title\njRCT2090220384,Test cells\n",
                            rights_authorized=True,
                            field_map={"source_id": "id", "title": "title"}).search(Query("cells", countries=["JP"]))
        self.assertEqual(page.exclusion_reasons, {"country_missing": 1})

    def test_capture_time_requires_timezone(self):
        with self.assertRaises(ValueError):
            OfficialExportAdapter("ctis", "x", origin_url="https://example.org/",
                                  captured_at="2026-12-04T10:00:00")

    def test_opaque_primary_id_is_preserved_in_source_namespace(self):
        page = self.adapter("umin", "id,title\nC000000123,Test cells\n",
                            rights_authorized=True,
                            field_map={"source_id": "id", "title": "title"}).search(Query("cells"))
        self.assertEqual(len(page.records), 1)
        self.assertEqual(page.records[0].identifiers, {"umin_record": ["C000000123"]})
        self.assertEqual(page.records[0].metadata["primary_id_format"], "opaque_source_specific")

    def test_registry_importer_cannot_misclassify_literature_export_as_trial(self):
        with self.assertRaises(ValueError):
            OfficialExportAdapter("pubmed", "x.csv", origin_url="https://pubmed.ncbi.nlm.nih.gov/",
                                  captured_at="2026-12-04T10:00:00+00:00")


    def test_plaintext_is_not_claimed_as_validated_euctr_format(self):
        adapter = self.adapter("euctr", "EudraCT number: 2018-001485-42", ".txt",
                               field_map={"source_id": "ID", "title": "Title"})
        with self.assertRaises(SourceError) as ctx:
            adapter.search(Query("test"))
        self.assertEqual(ctx.exception.category, "unsupported_format")


if __name__ == "__main__":
    unittest.main()
