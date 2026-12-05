"""Summary-only regression: engineering XML, no network/model or scientific gate changes."""
from contextlib import ExitStack
from copy import deepcopy
import os
import unittest
from unittest.mock import patch
import uuid
import xml.etree.ElementTree as ET

import integration_research
import publication_evidence_runtime as publication
import query_engine
import store
import decision_hub
import test_publication_ordinary_hooks as hooks
from test_publication_evidence_runtime import xml


def held_record():
    return {"items": [], "summary": "old no-match message",
            "publication_evidence": {"accepted": [], "snapshots": [{"schema": "engineering-snapshot"}],
                "receipt": {"source_parser_invoked": True, "snapshot_count": 1},
                "held": [{"pmid": "900000001", "reason": "primary_uncorrected_trial_not_established",
                          "blocking_related_notices": [{"reference_type": "ErratumIn", "pmid": "900000002",
                                                        "note": "<script>untrusted note</script>"}]}]}}


class HeldSourceSummaryGuards(unittest.TestCase):
    def test_existing_correction_hold_is_described_without_claiming_changed_numbers(self):
        record = held_record()
        original = deepcopy(record)
        result = query_engine._held_publication_summary(record)
        self.assertTrue(result.startswith("Источники найдены, но не допущены"))
        self.assertIn("PMID:900000001", result)
        self.assertIn("PMID:900000002", result)
        self.assertIn("Содержание исправления и его влияние на результаты не установлены", result)
        self.assertNotIn("<script>", result)
        self.assertNotIn("числа изменены", result)
        self.assertEqual(record, original)

    def test_accepted_or_item_bearing_results_keep_existing_summary(self):
        for key in ("items", "accepted"):
            record = held_record()
            (record if key == "items" else record["publication_evidence"])[key] = [{"id": "accepted"}]
            self.assertIsNone(query_engine._held_publication_summary(record))

    def test_no_hits_or_requested_only_identifiers_are_not_found_articles(self):
        for reason in ("requested_article_not_returned", "unrequested_or_invalid_pmid"):
            record = held_record()
            record["publication_evidence"]["held"][0]["reason"] = reason
            self.assertIsNone(query_engine._held_publication_summary(record))
        self.assertIsNone(query_engine._held_publication_summary({"items": [], "summary": "no hits"}))

    def test_parser_and_saved_snapshot_are_required(self):
        for field, value in (("snapshots", []), ("receipt", {"source_parser_invoked": False, "snapshot_count": 1}),
                             ("receipt", {"source_parser_invoked": True, "snapshot_count": 0})):
            record = held_record()
            record["publication_evidence"][field] = value
            self.assertIsNone(query_engine._held_publication_summary(record))

    def test_malformed_cached_shapes_cannot_break_research_or_inject_text(self):
        rows = []
        for value in (1, "bad", [1]):
            record = held_record(); record["publication_evidence"] = value; rows.append(record)
            record = held_record(); record["publication_evidence"]["receipt"] = value; rows.append(record)
            record = held_record(); record["publication_evidence"]["held"] = value; rows.append(record)
            if not isinstance(value, str):
                record = held_record(); record["publication_evidence"]["held"][0]["reason"] = value; rows.append(record)
        record = held_record(); record["publication_evidence"]["held"][0]["reason"] = "<img src=x>"; rows.append(record)
        for record in rows:
            with self.subTest(record=record):
                self.assertIsNone(query_engine._held_publication_summary(record))
        record = held_record()
        record["publication_evidence"]["held"][0]["blocking_related_notices"] = 17
        self.assertIn("Пригодность публикации", query_engine._held_publication_summary(record))

    def test_non_correction_notice_is_not_reported_as_erratum(self):
        record = held_record()
        record["publication_evidence"]["held"][0]["blocking_related_notices"][0]["reference_type"] = "RetractionIn"
        result = query_engine._held_publication_summary(record)
        self.assertIn("связанное уведомление", result)
        self.assertNotIn("уведомление об исправлении", result)

    def test_unknown_structured_hold_code_remains_explicit_without_invention(self):
        record = held_record()
        record["publication_evidence"]["held"][0]["reason"] = "new_source_gate_unresolved"
        result = query_engine._held_publication_summary(record)
        self.assertIn("new_source_gate_unresolved", result)
        self.assertNotIn("уведомление об исправлении", result)


class HeldSourceSummaryOrdinaryResearch(unittest.TestCase):
    def setUp(self):
        self.fixture = hooks.PublicationOrdinaryHooks(methodName="runTest")
        self.fixture.setUp()

    def tearDown(self):
        self.fixture.tearDown()

    def run_case(self, *, found=True, corrected=False):
        item = {"id": uuid.uuid4().hex, "question": "Olaparib при раке яичников по состоянию на 31.12.2012",
                "speed": "fast", "created": "2026-12-04T20:00:00Z", "as_of": "2026-12-04", "state": "start"}
        body = xml(title="Olaparib maintenance in ovarian cancer",
                   methods="Patients with ovarian cancer received olaparib or placebo.",
                   results="Progression-free survival with olaparib versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.")
        if corrected:
            tree = ET.fromstring(body)
            citation = tree.find(".//MedlineCitation")
            notices = ET.SubElement(citation, "CommentsCorrectionsList")
            notice = ET.SubElement(notices, "CommentsCorrections", {"RefType": "ErratumIn"})
            ET.SubElement(notice, "PMID").text = "900000002"
            body = ET.tostring(tree, encoding="utf-8")
        def lookup(record, params):
            hooks.controlled_lookup(record, params)
            record["summary"] = "Точного текстового совпадения в загруженных записях нет."
        def retrieval(record, **kwargs):
            result = hooks.controlled_retrieval(record, **kwargs)
            if not found:
                result["retrieval_evidence"]["candidates"] = []
            return result
        with ExitStack() as stack:
            stack.enter_context(patch.object(store, "asset_list", return_value=[]))
            stack.enter_context(patch.object(query_engine, "lookup", side_effect=lookup))
            stack.enter_context(patch.object(integration_research, "enrich_query", side_effect=retrieval))
            fetched = stack.enter_context(patch("quality_literature._ncbi", return_value=body))
            ensured = stack.enter_context(patch.object(decision_hub, "ensure", return_value={}))
            stack.enter_context(patch("ask_runtime.infer", side_effect=AssertionError("model forbidden")))
            stack.enter_context(patch.dict(os.environ, {"RADAR_RESEARCH_NETWORK": "1", "RADAR_SEMANTIC_MODELS": "0",
                                                       "RADAR_RESEARCH_PROFILE": ""}))
            query_engine.research(item)
        self.assertEqual(item["state"], "done", item.get("summary"))
        return item, fetched.call_count, ensured.call_count

    def test_ordinary_found_held_gets_new_summary_and_zero_admission(self):
        item, fetched, ensured = self.run_case(corrected=True)
        self.assertEqual((fetched, ensured), (1, 0))
        self.assertEqual(item["items"], [])
        self.assertEqual(item["publication_evidence"]["accepted"], [])
        self.assertEqual(item["publication_evidence"]["receipt"]["held_articles"], 1)
        self.assertEqual(item["publication_evidence"]["receipt"]["reported_ratio_observations"], 0)
        self.assertTrue(item["summary"].startswith("Источники найдены, но не допущены"))
        self.assertIn("PMID:900000002", item["summary"])

    def test_ordinary_genuine_no_hits_preserves_original_summary(self):
        item, fetched, ensured = self.run_case(found=False)
        self.assertEqual((fetched, ensured), (0, 0))
        self.assertEqual(item["publication_evidence"]["receipt"]["snapshot_count"], 0)
        self.assertEqual(item["summary"], "Точного текстового совпадения в загруженных записях нет.")

    def test_ordinary_accepted_publication_reports_its_scoped_endpoint_and_estimate(self):
        item, fetched, ensured = self.run_case()
        self.assertEqual((fetched, ensured), (1, 1))
        self.assertEqual(len(item["items"]), 1)
        self.assertIn("Olaparib (PMID 900000001)", item["summary"])
        self.assertIn("PFS", item["summary"])
        self.assertIn("HR 0,62, 95% ДИ 0,41–0,93", item["summary"])
        self.assertNotIn("не допущены", item["summary"])


if __name__ == "__main__":
    unittest.main()
