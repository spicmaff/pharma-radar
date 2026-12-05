"""Dossier context invariants. Inputs are synthetic engineering fixtures only."""
from copy import deepcopy
import json
from pathlib import Path
import socket
import sqlite3
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import science_runtime as runtime
import scientific_source_export as export
from quality_check import digest
from test_clinical_intelligence import prepared, N


def bound_card():
    card, study = prepared()
    ci.attach(card, {N: study})
    return card


def packet_for(card):
    scope_hash = digest(card.get("research_scope") or dict(
        conditions=card.get("conditions"), clinical=[c.get("nct") for c in card["clinical"]]))
    return dict(schema="clinical-research-packet/1", curator="synthetic regression",
                public_sources_only=True, binding=dict(asset=card["key"],
                as_of=card["clinical_intelligence"]["as_of"], scope_hash=scope_hash), claims=[])


class DossierContextBinding(unittest.TestCase):
    def setUp(self):
        runtime.clear_cache()
        for target in ("socket.socket.connect", "sqlite3.connect"):
            guard = patch(target, side_effect=AssertionError("No network or database in context tests"))
            guard.start()
            self.addCleanup(guard.stop)

    def test_unchanged_contract_is_bound_on_cold_and_cached_paths(self):
        card = bound_card()
        self.assertTrue("dossier_binding" in card["clinical_intelligence"])
        first, cached_first = runtime.verify_clinical(card)
        second, cached_second = runtime.verify_clinical(card)
        self.assertTrue(first["valid"])
        self.assertTrue(second["valid"])
        self.assertFalse(cached_first)
        self.assertTrue(cached_second)
        self.assertIs(export.clinical_contract_for_export(card), card["clinical_intelligence"])

    def test_changed_dossier_context_is_rejected_before_cache_reuse(self):
        def mutate(card, kind):
            if kind == "missing_rows":
                card["clinical"] = []
            elif kind == "population":
                card["clinical"][0]["conditions"] = ["Melanoma"]
                card["conditions"] = ["Melanoma"]
            elif kind == "cohort":
                card["clinical"][0]["cohort"] = {"sex": "MALE", "minimumAge": "80 Years"}
            elif kind == "identity":
                card["name"] = "A different product"
            elif kind == "normalization":
                card["normalization"] = dict(identity_status="provisional_legacy_group",
                                              canonical_id=None, effect_transfer_allowed=False)
            elif kind == "source_version":
                card["evidence"]["studies"][0]["source_version"] = "2024-01-01"
            elif kind == "duplicate_row":
                card["clinical"].append(deepcopy(card["clinical"][0]))
        for warm in (False, True):
            for kind in ("missing_rows", "population", "cohort", "identity", "normalization", "source_version", "duplicate_row"):
                with self.subTest(warm=warm, kind=kind):
                    runtime.clear_cache()
                    card = bound_card()
                    if warm:
                        self.assertTrue(runtime.verify_clinical(card)[0]["valid"])
                    mutate(card, kind)
                    verdict, cached = runtime.verify_clinical(card)
                    self.assertFalse(verdict["valid"])
                    self.assertFalse(cached)
                    self.assertIsNone(export.clinical_contract_for_export(card))

    def test_export_obeys_same_scope_verdict_as_runtime(self):
        for kind in ("role", "cutoff"):
            with self.subTest(kind=kind):
                card = bound_card()
                if kind == "role":
                    card["clinical"][0]["role"] = "ACTIVE_COMPARATOR"
                else:
                    card["evidence"]["as_of"] = "2026-12-03"
                self.assertFalse(runtime.verify_clinical(card)[0]["valid"])
                self.assertIsNone(export.clinical_contract_for_export(card))
                shown = export.render_html(card)
                self.assertIn("Контекст клинического досье не прошёл", shown)

    def test_invalid_context_exports_omit_saved_recommendation_and_numbers(self):
        from test_publication_evidence_runtime import admitted, card, compiled
        from publication_evidence_runtime import attach_publications
        from test_scientific_source_export import regulatory_projection
        from unified_decision import VERSION
        scope = compiled()
        current = attach_publications(card(scope), admitted(scope), scope)
        recommendation = "SAVED ENGINEERING RECOMMENDATION: benefit 73.41 percent"
        current["unified_decision"] = dict(schema=VERSION, recommendation=dict(
            text=recommendation, implementation_allowed=False))
        current["regulatory_evidence"] = regulatory_projection()
        valid_markdown = export.render_markdown(current)
        self.assertIn(export._md(recommendation), valid_markdown)
        self.assertIn(export._md("HR 0.62"), valid_markdown)
        valid_html = export.render_html(current)
        self.assertIn(recommendation, valid_html)
        self.assertIn("HR 0.62", valid_html)
        self.assertIn("Engineering product", valid_html)
        legacy = dict(unified_decision=current["unified_decision"],
                      regulatory_evidence=current["regulatory_evidence"])
        self.assertIn(recommendation, export.render_html(legacy))
        self.assertIn("Engineering product", export.render_html(legacy))
        current["conditions"] = ["Unrelated disease"]
        self.assertFalse(runtime.verify_clinical(current)[0]["valid"])
        invalid_markdown = export.render_markdown(current)
        self.assertIn("Контекст клинического досье не прошёл", invalid_markdown)
        self.assertNotIn("SAVED ENGINEERING RECOMMENDATION", invalid_markdown)
        self.assertNotIn(export._md("73.41"), invalid_markdown)
        self.assertNotIn(export._md("HR 0.62"), invalid_markdown)
        self.assertNotIn("Исследовательское решение", invalid_markdown)
        self.assertNotIn("Первичные публикации", invalid_markdown)
        self.assertNotIn("Engineering product", invalid_markdown)
        for include_unified in (False, True):
            with self.subTest(include_unified=include_unified):
                invalid_html = export.render_html(current, include_unified=include_unified)
                self.assertIn("Контекст клинического досье не прошёл", invalid_html)
                for stale in (recommendation, "73.41", "HR 0.62", "Engineering product",
                              "Единое исследовательское решение", "Первичные публикации",
                              "Оригинальные решения FDA"):
                    self.assertNotIn(stale, invalid_html)

    def test_malformed_contract_cannot_reopen_legacy_export(self):
        from decision_export import card as dossier_html, research_depth
        from unified_decision import VERSION
        for malformed in ("corrupted contract", "", ["corrupted"], [], 42, False):
            with self.subTest(malformed=malformed):
                current = bound_card()
                current["unified_decision"] = dict(schema=VERSION, recommendation=dict(
                    text="SAVED ENGINEERING RECOMMENDATION", implementation_allowed=False))
                current["clinical_intelligence"] = malformed
                status = export.clinical_status(current)
                self.assertTrue(status["present"])
                self.assertFalse(status["valid"])
                self.assertIn("clinical_contract_malformed", status["errors"])
                for renderer in (export.render_html, export.render_markdown, dossier_html, research_depth):
                    shown = renderer(current)
                    self.assertIn("Контекст клинического досье не прошёл", shown)
                    self.assertNotIn("SAVED ENGINEERING RECOMMENDATION", shown)

    def test_removed_contract_with_saved_trace_cannot_reopen_legacy_export(self):
        from decision_export import card as dossier_html, research_depth
        from unified_decision import VERSION
        recommendation = "SAVED ENGINEERING RECOMMENDATION"
        base = bound_card()
        base["unified_decision"] = dict(schema=VERSION, recommendation=dict(
            text=recommendation, implementation_allowed=False))
        expected = dict(nodes=[dict(id="clinical_intelligence", hash=digest(base["clinical_intelligence"]))])
        for anchor in ("research_trace", "evidence_binding", "inline_trace"):
            for null_value in (False, True):
                with self.subTest(anchor=anchor, null_value=null_value):
                    current = deepcopy(base)
                    if anchor == "research_trace":
                        current["research_trace"] = deepcopy(expected)
                    elif anchor == "evidence_binding":
                        current["evidence"]["research_trace_binding"] = deepcopy(expected)
                    else:
                        current["trace"] = deepcopy(expected)
                    current.pop("clinical_intelligence")
                    if null_value:
                        current["clinical_intelligence"] = None
                    status = export.clinical_status(current)
                    self.assertTrue(status["present"])
                    self.assertFalse(status["valid"])
                    self.assertIn("clinical_contract_missing", status["errors"])
                    for renderer in (export.render_html, export.render_markdown, dossier_html, research_depth):
                        shown = renderer(current)
                        self.assertIn("Контекст клинического досье не прошёл", shown)
                        self.assertNotIn(recommendation, shown)
        for null_value in (False, True):
            legacy = dict(name="Synthetic legacy", unified_decision=base["unified_decision"],
                          research_trace=dict(nodes=[dict(id="commercial")]))
            if null_value:
                legacy["clinical_intelligence"] = None
            self.assertFalse(export.clinical_status(legacy)["present"])
            self.assertIn(recommendation, export.render_html(legacy))
            self.assertIn(recommendation, export.render_markdown(legacy))

    def test_historical_contract_without_binding_requires_explicit_rebuild(self):
        card = bound_card()
        contract = card["clinical_intelligence"]
        contract.pop("dossier_binding", None)
        contract["contract_hash"] = digest(ci._content(contract))
        self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])
        verdict, _ = runtime.verify_clinical(card)
        self.assertFalse(verdict["valid"])
        self.assertIn("clinical_dossier_binding_missing", verdict["errors"])
        self.assertIsNone(export.clinical_contract_for_export(card))
        self.assertNotIn("dossier_binding", contract)  # No implicit migration by rendering.

    def test_binding_metadata_is_covered_by_contract_validation(self):
        card = bound_card()
        contract = card["clinical_intelligence"]
        self.assertTrue("dossier_binding" in contract)
        contract["dossier_binding"]["context_sha256"] = "0" * 64
        contract["contract_hash"] = digest(ci._content(contract))
        self.assertFalse(ci.validate_contract(contract)["valid"])

    def test_stale_context_cannot_be_resealed_by_empty_research_packet(self):
        card = bound_card()
        card["clinical"][0]["conditions"] = ["Another cohort"]
        with self.assertRaises(ValueError):
            ci.apply_research_packet(card, packet_for(card))

    def test_explicit_append_only_research_packet_preserves_existing_context(self):
        from test_integration_science import expanded_scientific_card
        card = expanded_scientific_card()
        self.assertEqual(len(card["clinical"]), 3)
        self.assertTrue(runtime.verify_clinical(card)[0]["valid"])
        contract = card["clinical_intelligence"]
        calculation = next(c for c in contract["calculations"] if c["operation"] == "binary_single")
        extended = ci.calculate_request(contract, calculation["operation"],
                                        calculation["input_claim_ids"], calculation["parameters"])
        self.assertEqual(extended["dossier_binding"], contract["dossier_binding"])

    def test_publication_only_card_remains_valid_and_has_no_registry_row_requirement(self):
        from test_publication_evidence_runtime import admitted, card, compiled
        from publication_evidence_runtime import attach_publications
        scope = compiled()
        publication_card = attach_publications(card(scope), admitted(scope), scope)
        self.assertEqual(publication_card["clinical"], [])
        self.assertTrue(runtime.verify_clinical(publication_card)[0]["valid"])
        self.assertIsNotNone(export.clinical_contract_for_export(publication_card))
        publication_card["conditions"] = ["Unrelated disease"]
        self.assertFalse(runtime.verify_clinical(publication_card)[0]["valid"])
        self.assertIsNone(export.clinical_contract_for_export(publication_card))

    def test_standalone_curated_cases_keep_structural_replay_and_explicit_import(self):
        from checks.clinical_intelligence_cases import exercise_research_packet
        fixture = json.loads((Path(__file__).parent / "fixtures/clinical_intelligence_cases.json").read_text())
        case = fixture["cases"][0]
        contract = ci.analyze_case(case, fixture["sources"])
        self.assertNotIn("dossier_binding", contract)
        self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])
        imported = exercise_research_packet(case, fixture["sources"], "2026-12-04", contract)
        self.assertTrue(imported["validation"]["valid"])
        self.assertTrue(imported["source_card_unchanged"])

    def test_benchmark_cannot_gain_dossier_admission_via_empty_packet(self):
        fixture = json.loads((Path(__file__).parent / "fixtures/clinical_intelligence_cases.json").read_text())
        case = fixture["cases"][0]
        contract = ci.analyze_case(case, fixture["sources"])
        card = dict(key=case["case_id"], name="UNRELATED PRODUCT",
                    conditions=[case["indication"]], economics={"as_of": "2026-12-04"},
                    clinical=[dict(nct=case["nct_id"], role="EXPERIMENTAL", cohort_status="in_scope",
                                   conditions=deepcopy(case["population"]),
                                   cohort={"minimumAge": "80 Years", "sex": "MALE"})],
                    clinical_intelligence=contract)
        enriched = ci.apply_research_packet(card, packet_for(card))
        self.assertTrue(ci.validate_contract(enriched["clinical_intelligence"], recompute=True)["valid"])
        verdict, _ = runtime.verify_clinical(enriched)
        self.assertFalse(verdict["valid"])
        self.assertIn("standalone_benchmark_not_dossier", verdict["errors"])
        self.assertIsNone(export.clinical_contract_for_export(enriched))

    def test_missing_trial_ids_do_not_establish_repeated_trial(self):
        self.assertFalse(ci.compare_cohorts({}, {})["repeated_trial"])
        self.assertFalse(ci.compare_cohorts({"nct_id": ""}, {"nct_id": ""})["repeated_trial"])
        self.assertTrue(ci.compare_cohorts({"nct_id": N}, {"nct_id": N})["repeated_trial"])
        self.assertFalse(ci.compare_cohorts({"nct_id": N}, {"nct_id": "NCT99999998"})["repeated_trial"])


if __name__ == "__main__":
    unittest.main()
