"""Integration and presentation boundaries using labelled engineering records."""
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import socket
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import result_dossier_service as service
from result_dossier_contract import build_result_dossier
from result_dossier_render import render_result_dossier
from dossier_information_render import render_information, render_search_coverage
import test_result_dossier_service as _boundary
RUN, KEY = _boundary.RUN, _boundary.KEY


class InformationDelivery(unittest.TestCase):
    setUp = _boundary.SavedRecordBoundary.setUp
    write = _boundary.SavedRecordBoundary.write
    load = _boundary.SavedRecordBoundary.load

    def request(self, operation):
        with patch("decision_audit.replay", side_effect=lambda card: card), \
             patch("decision_export.action_guide", return_value={}), \
             patch("decision_hub.ensure", side_effect=AssertionError("Must not start research")), \
             patch.object(socket.socket, "connect", side_effect=AssertionError("Must not use network")):
            return service.dispatch(operation, {"id": RUN, "key": KEY})

    def test_summary_is_bound_compact_and_does_not_change_saved_bytes(self):
        before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in self.root.rglob("*") if p.is_file()}
        result = self.request("summary")
        self.assertEqual(result["schema"], "result-dossier-information/1")
        self.assertEqual((result["question_id"], result["candidate_key"]), (RUN, KEY))
        self.assertTrue(result["read_only"])
        self.assertFalse(result["scientific_execution"])
        self.assertEqual(result["search_coverage"]["scope"], "whole_query_before_candidate_selection")
        self.assertEqual(result["search_coverage"]["question_sha256"],
                         result["record_sha256"]["question"])
        self.assertNotIn("results", result)
        self.assertIn("Сводка для разбора кандидата", result["html"])
        after = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_archive_contains_same_context_and_preserves_existing_result_rows(self):
        expected = build_result_dossier(self.card, run_id=RUN)
        pack = self.request("archive")
        import base64
        with ZipFile(BytesIO(base64.b64decode(pack["content"]))) as archive:
            view = json.loads(archive.read("results.json"))
            html = archive.read("index.html").decode()
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(len(view["results"]), len(expected["results"]))
            self.assertIn("search_coverage", view)
            self.assertIn("next_steps", view)
            self.assertEqual(view["search_coverage"]["question_sha256"], manifest["record_sha256"]["question"])
            self.assertEqual(hashlib.sha256(archive.read("index.html")).hexdigest(),
                             manifest["files"]["index.html"]["sha256"])
            self.assertIn("Что охватил поиск", html)
            self.assertNotIn("При создании этого досье модели не запускались", html)

    def test_summary_still_rejects_mismatched_question(self):
        self.card["research_scope"]["query"]["question"] = "Different context"
        self.write("card", self.card)
        with self.assertRaisesRegex(ValueError, "привязки"):
            self.request("summary")

    def test_summary_still_obeys_current_delivery_denial(self):
        from export_rights import deny_snapshot, DeliveryWithdrawn
        denied = hashlib.sha256(b"engineering withdrawn snapshot").hexdigest()
        self.card["export_source_hashes_v1"] = [denied]
        self.write("card", self.card)
        deny_snapshot(denied, "engineering test", "withdrawn fixture",
                      self.root / "export_policy.sqlite3")
        with self.assertRaises(DeliveryWithdrawn):
            self.request("summary")

    def test_summary_cannot_bypass_clinical_quarantine(self):
        with patch("scientific_source_export.clinical_status",
                   return_value={"present": True, "valid": False, "reason": "quarantined engineering fixture"}):
            with self.assertRaisesRegex(ValueError, "quarantined"):
                self.request("summary")

    def test_modified_question_after_projection_aborts_delivery(self):
        original = service._prepare
        def change(saved, **kwargs):
            result = original(saved, **kwargs)
            q = deepcopy(self.question)
            q["coverage"] = {"changed": True}
            self.write("question", q)
            return result
        with patch.object(service, "_prepare", side_effect=change):
            with self.assertRaisesRegex(ValueError, "изменился"):
                self.request("summary")


class InformationHTML(unittest.TestCase):
    def info(self):
        return {"schema": "radar.dossier-information/1", "overview": {
            "by_kind": {"observed": 1}, "missing_values": 0},
            "key_results": [{"result_id": "record", "title": "Engineering measure",
                "kind": "observed", "kind_label": "Сообщённые данные", "value": 0,
                "unit": "ratio", "scope": {"population": "Fixture population",
                    "comparator": "Fixture comparison", "time": {"horizon": "Fixture horizon"}},
                "uncertainty": {"kind": "confidence_interval", "lower": 0, "upper": 1, "level": .95},
                "validation_status": "source_reported", "eligibility_status": "context_only",
                "limitations": ["Engineering record; not clinical evidence"], "missing": [],
                "provenance": [{"source_id": "engineering", "input_path": "/fixture", "locator": "/results/0"}]}],
            "execution": {}, "gaps": [], "next_steps": []}

    def test_value_zero_interval_scope_and_limit_survive(self):
        html = render_information(self.info(), anchors={"record": "result-1"})
        for value in ("Fixture population", "Fixture comparison", "Fixture horizon",
                      "Доверительный интервал 95%", "0 — 1", "Engineering record",
                      'href="#result-1"', "Исследовательский контекст"):
            self.assertIn(value, html)
        self.assertIn('ri-value">0 отношение', html)

    def test_all_untrusted_text_is_escaped_and_links_are_local(self):
        info = self.info()
        malicious = '<img src=x onerror="alert(1)">'
        info["key_results"][0]["title"] = malicious
        info["key_results"][0]["scope"]["population"] = malicious
        html = render_information(info, anchors={"record": "javascript:alert(1)"})
        self.assertNotIn("<img", html)
        self.assertNotIn("javascript:", html)
        self.assertIn("&lt;img", html)

    def test_source_unknown_and_zero_are_not_conflated(self):
        html = render_search_coverage({"status": "recorded", "lanes": [
            {"source": "Engineering source", "stage": "screen", "found": 0,
             "processed": None, "excluded": None, "remaining": 0}]})
        self.assertIn("<td>0</td>", html)
        self.assertIn("<td>Не установлено</td>", html)
        self.assertIn("ко всему запросу", html)

    def test_next_tasks_show_acceptance_and_sources_as_lists(self):
        html = render_information(self.info(), next_steps={"items": [
            {"question": "Engineering next action", "missing_input": "Required datum",
             "acceptance": ["First criterion", "Second criterion"],
             "target_sources": ["First source"]}]})
        for value in ("Engineering next action", "Required datum", "Критерий выполнения",
                      "<li>First criterion</li>", "<li>Second criterion</li>", "Где искать"):
            self.assertIn(value, html)

    def test_more_than_eighty_saved_lanes_are_not_silently_lost(self):
        lanes = [{"source": "Source " + str(i), "stage": "screen", "found": i,
                  "processed": None, "excluded": None, "remaining": None} for i in range(100)]
        html = render_search_coverage({"status": "recorded", "lanes": lanes})
        self.assertEqual(html.count('<th scope="row">'), 100)
        self.assertIn("Source 99", html)

    def test_unknown_unit_and_partial_tasks_remain_explicit(self):
        info = self.info()
        info["key_results"][0]["unit"] = None
        html = render_information(info, next_steps={"items": [{"question": "Partial task",
            "acceptance": [], "target_sources": [], "missing_fields": ["acceptance"]}]})
        self.assertIn("единица не установлена", html)
        self.assertIn("Не сохранено", html)
        self.assertIn("Пробелы или сокращения", html)

    def test_long_context_is_not_presented_as_complete(self):
        info = self.info()
        info["key_results"][0]["scope"]["population"] = list(range(35))
        html = render_information(info)
        self.assertIn("Показано 30 из 35", html)

    def test_saved_pair_and_denominator_are_visible_without_inferred_direction(self):
        info = self.info()
        info["key_results"][0]["context"] = {"candidate_arm": "Engineering drug",
            "other_arm": "Engineering control", "orientation": None,
            "denominator": {"value": 20, "unit": "participants"}}
        html = render_information(info)
        self.assertIn("Engineering drug", html)
        self.assertIn("Engineering control", html)
        self.assertIn("Знаменатель: 20 участников", html)
        self.assertIn("Направление отношения: Не установлено", html)

    def test_control_group_is_not_assigned_to_candidate(self):
        info = self.info()
        info["key_results"][0]["context"] = {"arm": "Comparator engineering arm"}
        html = render_information(info)
        self.assertIn("Группа / схема:", html)
        self.assertIn("Comparator engineering arm", html)
        self.assertIn("Исход:", html)

    def test_missing_model_text_does_not_claim_no_calls(self):
        card = {"key": "fixture", "name": "Engineering fixture",
                "integration_research": {"model_review": {"status": "replaced_by_native",
                    "model_calls": 5}, "native": {"status": "model_error", "model_calls": 5}}}
        html = render_result_dossier(build_result_dossier(card))
        self.assertNotIn("модели не запускались", html)
        self.assertIn("Фактические вызовы и ошибки", html)


if __name__ == "__main__":
    unittest.main()
