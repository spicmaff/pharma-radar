"""Synthetic field-anchor regressions; no research-system scoring or gold data."""
import copy
import hashlib
import unittest

from .anchors import field_anchor
from .build_research_bundle import (numbers_for_case, anchor, PUBLIC_TEXT_OVERRIDES,
                                    candidate_alias_map, source_card)
from .core import ContractError
from .evaluator import numeric_score, fact_score


class FieldAnchorTests(unittest.TestCase):
    def setUp(self):
        self.quote = "The ITT efficacy risk ratio is 0.5 in the intervention-versus-control comparison."
        self.decoy = "The safety cohort risk ratio is also 0.5, but this is another endpoint."
        text = self.decoy + " " + self.quote + " Follow-up limitations remain."
        self.source = {"source_id": "SYNTHETIC_PRIVATE", "text": text,
                       "published_at": "2020-01-01", "available_at": "2020-01-01",
                       "version_at": "2020-01-01", "evidence_kind": "synthetic",
                       "lineage_id": "SYNTHETIC_PRIVATE",
                       "text_sha256": hashlib.sha256(text.encode()).hexdigest()}
        self.task = {"as_of": "2020-12-31", "source_ids": [self.source["source_id"]]}
        self.context = {"scope": "ITT efficacy"}
        self.expected = {"id": "risk_ratio", "value": .5, "unit": "ratio", "context": self.context,
                         "evidence": [field_anchor(self.source, "risk_ratio", explicit_quote=self.quote)]}

    def citation(self, quote, source=None):
        source = source or self.source
        start = source["text"].index(quote)
        return {"source_id": source["source_id"], "start": start,
                "end": start + len(quote), "text": quote}

    def test_short_exact_support_is_accepted_without_whole_card(self):
        observed = {"id": "risk_ratio", "value": .5, "unit": "ratio",
                    "context": self.context, "citations": [self.citation(self.quote)]}
        result = numeric_score([self.expected], [observed], self.task,
                               {self.source["source_id"]: self.source})
        self.assertEqual(result["correct"], 1)
        evidence = self.expected["evidence"][0]
        self.assertGreater(evidence["start"], 0)
        self.assertLess(evidence["end"], len(self.source["text"]))

    def test_matching_number_in_irrelevant_context_stays_rejected(self):
        observed = {"id": "risk_ratio", "value": .5, "unit": "ratio",
                    "context": self.context, "citations": [self.citation(self.decoy)]}
        result = numeric_score([self.expected], [observed], self.task,
                               {self.source["source_id"]: self.source})
        self.assertEqual(result["correct"], 0)
        self.assertIn("untraceable_number", result["rows"][0]["errors"])

    def test_builder_uses_private_declared_quote_and_does_not_publish_it(self):
        case = {"case_id": "SYNTHETIC_C", "split": "control", "numerical_gold": [
            {"key": "risk_ratio", "expected": .5, "unit": "ratio",
             "scope": "ITT efficacy", "absolute_tolerance": 0,
             "source_id": self.source["source_id"], "evidence_quote": self.quote}]}
        result = numbers_for_case(case, {self.source["source_id"]: self.source})
        self.assertEqual(result[0]["evidence"], self.expected["evidence"])
        self.assertNotIn("evidence_quote", result[0])
        missing = copy.deepcopy(case)
        missing["numerical_gold"][0].pop("evidence_quote")
        with self.assertRaises(ContractError):
            numbers_for_case(missing, {self.source["source_id"]: self.source})

    def test_absent_or_ambiguous_quote_requires_recuration(self):
        with self.assertRaises(ContractError):
            field_anchor(self.source, "risk_ratio", explicit_quote="A different sentence.")
        ambiguous = dict(self.source, text=self.quote + " " + self.quote)
        with self.assertRaises(ContractError):
            field_anchor(ambiguous, "risk_ratio", explicit_quote=self.quote)
        with self.assertRaises(ContractError):
            field_anchor(self.source, "risk_ratio")

    def test_development_override_anchor_is_field_specific(self):
        source = {"source_id": "SEMA_2018", "text": PUBLIC_TEXT_OVERRIDES["SEMA_2018"]}
        weight = anchor(source, "weight_change_high_dose")
        count = anchor(source, "n_randomized")
        self.assertNotEqual(weight, count)
        self.assertIn("52-й неделе", source["text"][weight["start"]:weight["end"]])
        self.assertNotIn("957", source["text"][weight["start"]:weight["end"]])
        self.assertLess(weight["end"] - weight["start"], len(source["text"]))
        with self.assertRaises(ContractError):
            anchor(source, "not_a_curated_field")

    def test_fact_short_support_and_irrelevant_support_are_distinct(self):
        quote = "Synthetic A and its alias Synthetic B identify the same asset."
        decoy = "Both synthetic products target the same protein."
        source = dict(self.source, text=decoy + " " + quote + " Synthetic fixture only.")
        expected = {"id": "identity_relation", "accepted_values": ["same_asset"],
                    "context": {}, "evidence": [field_anchor(source, "identity_relation", explicit_quote=quote)]}
        observed = {"id": "identity_relation", "value": "same_asset", "context": {},
                    "citations": [self.citation(quote, source)]}
        result = fact_score([expected], [observed], self.task, {source["source_id"]: source})
        self.assertEqual(result["correct"], 1)
        observed["citations"] = [self.citation(decoy, source)]
        result = fact_score([expected], [observed], self.task, {source["source_id"]: source})
        self.assertEqual(result["correct"], 0)

    def test_candidate_aliases_are_task_scoped_evaluator_data(self):
        history = {"cases": [
            {"canonical_entity_id": "drug:synthetic-a", "asset": "synthetic-a", "aliases": ["OLD-A", "FUTURE-BRAND-A"]},
            {"canonical_entity_id": "drug:synthetic-b", "asset": "synthetic-b", "aliases": ["PRIVATE-CONTROL-B"]}],
            "discovery_tasks": [{"expected_product_records": [
                {"entity": "drug:synthetic-a", "brand": "Brand A"}]}]}
        aliases = candidate_alias_map(history, ["drug:synthetic-a"])
        self.assertEqual(aliases["OLD-A"], "drug:synthetic-a")
        self.assertEqual(aliases["Brand A"], "drug:synthetic-a")
        self.assertNotIn("PRIVATE-CONTROL-B", aliases)
        self.assertNotIn("drug:synthetic-b", aliases.values())

    def test_unregistered_study_uses_public_report_identity_not_private_card_id(self):
        raw = {"source_id": "SYNTHETIC_CURATOR_INTERNAL_ID", "facts_ru": "A synthetic single study without registry ID.",
               "title": "Synthetic source", "url": "https://pubmed.ncbi.nlm.nih.gov/99999999/",
               "published": "2020-01-01", "reviewed_at": "2026-12-04", "source_kind": "primary_trial_publication"}
        card = source_card(raw, "synthetic_family", "development", ["drug:synthetic"])
        self.assertEqual(card["study_ids"], ["unregistered-study:PMID:99999999"])
        self.assertNotIn("SYNTHETIC_CURATOR_INTERNAL_ID", card["study_ids"][0])


if __name__ == "__main__":
    unittest.main()
