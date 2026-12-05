"""Independent candidate retrieval / metric regression tests (stdlib unittest).

Synthetic strings and entities below are test fixtures, not clinical evidence.
Full resolver challenge cases live in the frozen challenge.json artifact.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from biomedical_normalization.retrieval import (
    LexicalIndex, LocalEmbeddingIndex, embedding_availability,
    propose, propose_graph, retrieval_key,
)
from checks.biomedical_normalization.benchmark import (
    DEFAULT_CORPUS, pair_summary, ratio, summarise, validate_corpus,
    retrieval_record, summarise_retrieval,
)


def entity(entity_id, label, aliases=()):
    return {"id": entity_id, "kind": "molecule", "label": label,
            "aliases": [{"text": a, "relation": "exact"} for a in aliases]}


class CandidateRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.entities = [
            entity("a", "Testamine", ["тестамин", "FX-101"]),
            entity("b", "Testamine hydrochloride", ["тестамина гидрохлорид"]),
            entity("c", "Testamine + Testazole", ["тестамин + тестазол"]),
            entity("d", "Testazole", ["тестазол"]),
        ]

    def test_exact_name_stays_a_candidate_without_identity_decision(self):
        result = propose("Testamine", self.entities)
        self.assertEqual(result[0]["entity_id"], "a")
        self.assertAlmostEqual(result[0]["score"], 1.0)
        self.assertIn("candidate_only", result[0]["reasons"])
        self.assertIn("score_is_not_identity_confidence", result[0]["reasons"])
        self.assertNotIn("canonical_id", result[0])
        self.assertNotIn("status", result[0])

    def test_aliases_are_ranked_once_per_entity(self):
        result = propose("тестамин", self.entities)
        self.assertEqual(result[0]["entity_id"], "a")
        self.assertEqual(len(result), len({r["entity_id"] for r in result}))

    def test_ambiguous_alias_does_not_collapse_entities(self):
        values = [entity("sponsor-b", "Compound B", ["FX-101"]),
                  entity("sponsor-a", "Compound A", ["FX-101"])]
        result = propose("FX-101", values)
        self.assertEqual([x["entity_id"] for x in result], ["sponsor-a", "sponsor-b"])
        self.assertEqual(result[0]["score"], result[1]["score"])

    def test_related_and_unverified_aliases_are_candidates_only(self):
        values = [{"id": "candidate", "kind": "molecule", "label": "KnownName",
                   "aliases": [{"text": "PossibleAlias", "relation": "unverified"}]}]
        result = propose("PossibleAlias", values)
        self.assertIn("matched:alias:unverified", result[0]["reasons"])
        self.assertIn("candidate_only", result[0]["reasons"])

    def test_proposal_uses_matching_alias_provenance(self):
        values = [{"id": "candidate", "kind": "molecule", "label": "KnownName",
                   "source_ids": ["label-source"],
                   "aliases": [{"text": "PossibleAlias", "relation": "related",
                                "source_ids": ["alias-source"]}]}]
        result = propose("PossibleAlias", values)
        self.assertEqual(result[0]["matched_text"], "PossibleAlias")
        self.assertEqual(result[0]["name_source_ids"], ["alias-source"])

    def test_duplicate_normalized_names_keep_all_provenance(self):
        values = [{"id": "candidate", "kind": "molecule", "label": "Name",
                   "source_ids": ["label-source"],
                   "aliases": [{"text": " NAME ", "relation": "exact",
                                "source_ids": ["alias-source"]}]}]
        result = propose("Name", values)
        self.assertEqual(result[0]["name_source_ids"], ["alias-source", "label-source"])

    def test_unknown_text_can_abstain_without_forced_candidate(self):
        self.assertEqual(propose("ЖЩЦЮЯ", [entity("a", "abc")]), [])

    def test_salt_and_combination_are_distinct_candidates(self):
        result = propose("Testamine", self.entities)
        self.assertEqual({r["entity_id"] for r in result}, {"a", "b", "c", "d"})

    def test_research_code_digit_difference_is_retained(self):
        index = LexicalIndex([entity("x", "FX-101"), entity("y", "FX-102")])
        self.assertEqual(index.propose("FX-102")[0]["entity_id"], "y")
        self.assertNotEqual(retrieval_key("FX-101"), retrieval_key("FX-102"))

    def test_no_cross_script_transliteration(self):
        self.assertNotEqual(retrieval_key("FX-101"), retrieval_key("FХ-101"))
        self.assertNotEqual(retrieval_key("β-catenin"), retrieval_key("В-catenin"))

    def test_whitespace_unicode_dash_and_case(self):
        self.assertEqual(retrieval_key("\u00a0FX\u2011101  "), "fx-101")
        self.assertEqual(retrieval_key("Β-CATENIN"), "β-catenin")

    def test_positive_negative_and_composition_symbols_are_not_stripped(self):
        self.assertNotEqual(retrieval_key("HER2+"), retrieval_key("HER2-"))
        self.assertNotEqual(retrieval_key("A+B"), retrieval_key("AB"))
        self.assertNotEqual(retrieval_key("CD19/CD22"), retrieval_key("CD19CD22"))

    def test_bm25_retrieves_exact_tokens(self):
        result = LexicalIndex(self.entities).propose_bm25("hydrochloride")
        self.assertEqual(result[0]["entity_id"], "b")
        self.assertIn("score_is_not_identity_confidence", result[0]["reasons"])

    def test_duplicate_entity_id_is_rejected(self):
        with self.assertRaises(ValueError):
            propose("A", [entity("same", "A"), entity("same", "B")])

    def test_limit_and_empty_query(self):
        self.assertEqual(propose("", self.entities), [])
        self.assertEqual(propose("Testamine", self.entities, limit=0), [])
        self.assertEqual(len(propose("Testamine", self.entities, limit=1)), 1)
        for limit in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                propose("Testamine", self.entities, limit=limit)

    def test_stable_ranking_and_no_input_mutation(self):
        before = deepcopy(self.entities)
        first = propose("Testamine", self.entities)
        second = propose("Testamine", list(reversed(self.entities)))
        self.assertEqual(first, second)
        self.assertEqual(self.entities, before)

    def test_lexical_and_graph_paths_never_open_socket(self):
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            self.assertTrue(propose("Testamine", self.entities))
            self.assertTrue(propose_graph(["a"], self.entities,
                [{"subject": "b", "predicate": "is_salt_of", "object": "a"}]))

    def test_graph_is_one_hop_and_keeps_predicate_and_direction(self):
        relations = [
            {"subject": "a", "predicate": "skos:closeMatch", "object": "b"},
            {"subject": "b", "predicate": "skos:exactMatch", "object": "c"},
        ]
        result = propose_graph(["a"], self.entities, relations)
        self.assertEqual([r["entity_id"] for r in result], ["b"])
        self.assertIn("graph_relation:skos:closeMatch", result[0]["reasons"])
        self.assertIn("graph_direction:forward", result[0]["reasons"])
        self.assertIn("no_transitive_closure", result[0]["reasons"])

    def test_graph_salt_relation_is_not_equivalence(self):
        result = propose_graph(["a"], self.entities,
            [{"subject": "b", "predicate": "is_salt_of", "object": "a"}])
        self.assertIn("graph_relation:is_salt_of", result[0]["reasons"])
        self.assertIn("graph_direction:reverse", result[0]["reasons"])
        self.assertNotIn("canonical_id", result[0])

    def test_graph_preserves_relation_provenance_without_shared_mutation(self):
        relation = {"subject": "b", "predicate": "is_salt_of", "object": "a",
                    "source_ids": ["fixture:relation"], "version": "test-v1"}
        result = propose_graph(["a"], self.entities, [relation])
        self.assertEqual(result[0]["supporting_relations"], [relation])
        result[0]["supporting_relations"][0]["source_ids"].append("different")
        self.assertEqual(relation["source_ids"], ["fixture:relation"])

    def test_nonlocal_model_reference_rejected_before_loading(self):
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            with self.assertRaises(ValueError):
                LocalEmbeddingIndex("https://huggingface.co/BAAI/bge-m3", self.entities)

    def test_dense_ablation_removes_aliases_and_encodes_query_once(self):
        class Scores:
            def tolist(self):
                return [0.2, 0.9, 0.8]
        class Vectors:
            def __matmul__(self, _query):
                return Scores()
        index = object.__new__(LocalEmbeddingIndex)
        index.family = "sapbert"
        index.rows = [
            {"entity_id": "A", "text": "first", "origin": "preferred_label"},
            {"entity_id": "A", "text": "shared", "origin": "alias:exact"},
            {"entity_id": "B", "text": "second", "origin": "preferred_label"},
        ]
        index.vectors = Vectors()
        with patch.object(index, "_encode", return_value=[[1.0]]) as encode:
            results = index.propose_modes("shared", 2)
        encode.assert_called_once_with(["shared"], query=True)
        self.assertEqual(results["all_names"][0]["entity_id"], "A")
        self.assertEqual(results["preferred_labels"][0]["entity_id"], "B")
        self.assertTrue(all("canonical_id" not in candidate
                            for candidates in results.values() for candidate in candidates))

    def test_model_availability_never_claims_an_unrun_experiment(self):
        result = embedding_availability()
        self.assertEqual(result["status"], "not_run")
        self.assertFalse(result["network_used"])
        self.assertIn("torch", result["dependencies"])


class BenchmarkMetricTests(unittest.TestCase):
    def row(self, gold_kind="unique", accepted="A", correct=True, rank=1, status="resolved"):
        return {"gold_kind": gold_kind, "accepted_id": accepted, "correct_accepted": correct,
                "gold_rank": rank, "status": status, "input_mutated": False,
                "expected_behavior_pass": True, "latency_ms": 1.0}

    def test_ambiguous_alternative_is_not_a_correct_link(self):
        rows = [self.row(), self.row(gold_kind="ambiguous", correct=False),
                self.row(accepted=None, correct=False, rank=3, status="unresolved")]
        result = summarise(rows)
        self.assertEqual(result["accepted_precision"], ratio(1, 2))
        self.assertEqual(result["identity_recall"], ratio(1, 2))
        self.assertEqual(result["ambiguous_unsafe_acceptance"], ratio(1, 1))
        self.assertEqual(result["retrieval_recall_at_1"], ratio(1, 2))
        self.assertEqual(result["retrieval_recall_at_5"], ratio(2, 2))

    def test_eligible_candidate_recall_does_not_count_future_sources(self):
        current = self.row()
        current.update(candidate_rows=1, candidate_source_eligibility_known=True, eligible_gold_rank=1)
        future = self.row(accepted=None, correct=False, status="unresolved")
        future.update(candidate_rows=1, candidate_source_eligibility_known=True, eligible_gold_rank=None)
        result = summarise([current, future])
        self.assertEqual(result["retrieval_recall_at_1"], ratio(2, 2))
        self.assertEqual(result["eligible_retrieval_recall_at_1"], ratio(1, 2))
        self.assertIsNone(summarise([self.row()])["eligible_retrieval_recall_at_1"])

    def test_text_retrieval_keeps_identifier_only_cases_in_main_denominator(self):
        records = [
            {"gold_kind": "unique", "has_text": True, "gold_rank": 1, "eligible_gold_rank": 1},
            {"gold_kind": "unique", "has_text": False, "gold_rank": None, "eligible_gold_rank": None},
            {"gold_kind": "nil", "has_text": True, "gold_rank": None, "eligible_gold_rank": None},
        ]
        result = summarise_retrieval(records)
        self.assertEqual(result["raw_recall"]["1"], ratio(1, 2))
        self.assertEqual(result["raw_recall_nonempty_text"]["1"], ratio(1, 1))
        self.assertEqual(result["identity_decisions"], 0)

    def test_dense_candidate_future_alias_is_not_source_eligible(self):
        data = json.loads(DEFAULT_CORPUS.read_text())
        record = deepcopy(data["catalog"]["entities"][0])
        source = deepcopy(data["catalog"]["sources"][0])
        source["id"], source["available_at"] = "fixture:now", "2020-01-01"
        future = {**source, "id": "fixture:later", "available_at": "9999-12-31"}
        record["source_ids"] = ["fixture:now"]
        case = deepcopy(data["cases"][0])
        case.update(gold_kind="unique", gold_ids=[record["id"]], as_of="2026-12-04")
        proposals = [{"entity_id": record["id"], "name_source_ids": ["fixture:later"],
                      "score": 1.0, "method": "test_dense", "reasons": ["candidate_only"]}]
        result = retrieval_record(case, proposals, {record["id"]: record},
                                  {source["id"]: source, future["id"]: future}, "2026-12-04")
        self.assertEqual(result["gold_rank"], 1)
        self.assertIsNone(result["eligible_gold_rank"])
        self.assertIn("source_not_known_by_cutoff", result["candidates"][0]["reasons"])
        self.assertNotIn("source_eligible", proposals[0])

    def test_empty_denominator_is_undefined_not_perfect(self):
        result = summarise([self.row(accepted=None, correct=False, rank=None, status="unresolved")])
        self.assertIsNone(result["accepted_precision"]["value"])
        self.assertEqual(result["identity_recall"]["value"], 0)
        self.assertIsNone(result["f1"])
        self.assertIsNone(ratio(0, 0)["value"])

    def test_zero_precision_and_recall_produce_zero_f1(self):
        result = summarise([self.row(accepted="wrong", correct=False, rank=None)])
        self.assertEqual(result["f1"], 0)

    def test_underdetermined_pair_is_not_claimed_distinct(self):
        records = [
            {"gold_same": False, "relationship": "undetermined", "decision": "same"},
            {"gold_same": False, "relationship": "distinct", "decision": "different"},
            {"gold_same": True, "relationship": "same", "decision": "same"},
        ]
        result = pair_summary(records)
        self.assertEqual(result["forbidden_auto_merge_rate"], ratio(1, 2))
        self.assertEqual(result["known_distinct_false_merge_rate"], ratio(0, 1))
        self.assertEqual(result["underqualified_auto_merge_rate"], ratio(1, 1))
        self.assertEqual(result["merge_precision"], ratio(1, 2))

    def test_frozen_corpus_integrity_and_family_split(self):
        raw = DEFAULT_CORPUS.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "8e2d557263152b1ec9093a10189d897323483e3f169ecd193c0e6d4f1a0a5db9")
        data = json.loads(raw)
        validate_corpus(data)
        self.assertEqual(len(data["cases"]), 218)
        self.assertEqual(len(data["pair_assertions"]), 54)
        self.assertTrue(all(source.get("synthetic") for source in data["catalog"]["sources"]))

    def test_leaking_family_split_is_rejected(self):
        data = json.loads(DEFAULT_CORPUS.read_text())
        data["cases"].append({**data["cases"][0], "id": "leak", "split": "other"})
        with self.assertRaisesRegex(ValueError, "leaked"):
            validate_corpus(data)


class ServiceBoundaryAuditTests(unittest.TestCase):
    """Post-freeze invariant probes; these do not alter challenge labels/scores."""

    @classmethod
    def setUpClass(cls):
        from biomedical_normalization.service import NormalizationService
        cls.catalog = json.loads(DEFAULT_CORPUS.read_text())["catalog"]
        cls.entities = {e["id"]: e for e in cls.catalog["entities"]}
        cls.service = NormalizationService(cls.catalog, allow_synthetic=True)

    def mention(self, entity_id, *, text=None, attributes=None, identifiers=None):
        value = self.entities[entity_id]
        return {"text": value["label"] if text is None else text, "kind": value["kind"],
                "attributes": deepcopy(value["attributes"] if attributes is None else attributes),
                "identifiers": identifiers or [], "context": {}}

    def assert_abstains(self, mention, *, as_of="2026-12-04"):
        result = self.service.resolve(mention, as_of=as_of)
        self.assertNotEqual(result["status"], "resolved", result)
        self.assertIsNone(result["canonical_id"])

    def test_cell_alias_cannot_hide_missing_identity_qualifiers(self):
        self.assert_abstains(self.mention("FIX:cell19-22-tandem",
            text="Фиктивный тандем CD19/CD22", attributes={}))

    def test_antibody_drug_conjugate_construct_is_not_cell_modality(self):
        for entity_id in ("FIX:trastuzumab-deruxtecan", "FIX:trastuzumab-emtansine"):
            with self.subTest(entity_id=entity_id):
                result = self.service.resolve(self.mention(entity_id), as_of="2026-12-04")
                self.assertEqual(result["status"], "resolved", result)
                self.assertEqual(result["canonical_id"], entity_id)
                self.assertFalse(any("cell_identity" in reason for reason in result["reasons"]))

    def test_small_molecule_generation_does_not_imply_cell_product(self):
        from biomedical_normalization.service import NormalizationService
        kinase = {"id": "FIX:synthetic-kinase-generation-two", "kind": "molecule",
                  "label": "Synthetic kinase inhibitor generation two",
                  "aliases": [], "identifiers": [], "source_ids": ["fixture:curation"],
                  "attributes": {"generation": "2", "modality": "small_molecule"}}
        catalog = {"schema_version": self.catalog["schema_version"], "entities": [kinase],
                   "sources": [deepcopy(self.catalog["sources"][0])], "relations": []}
        service = NormalizationService(catalog, allow_synthetic=True)
        result = service.resolve({"text": kinase["label"], "kind": "molecule",
                                  "attributes": deepcopy(kinase["attributes"])}, as_of="2026-12-04")
        self.assertEqual(result["status"], "resolved", result)
        self.assertEqual(result["canonical_id"], kinase["id"])

    def test_stereochemistry_descriptor_case_is_material(self):
        self.assert_abstains(self.mention("FIX:testol-R", attributes={"stereochemistry": "r"}))

    def test_name_casefold_does_not_merge_absolute_and_pseudoasymmetric_stereo(self):
        self.assert_abstains(self.mention("FIX:testol-R", text="(r)-Testol", attributes={}))

    def test_species_conflict_is_material(self):
        self.assert_abstains(self.mention("FIX:erbb2-protein",
            attributes={"molecular_type": "protein", "species": "Mus musculus"}))

    def test_opaque_local_scope_preserves_case(self):
        self.assert_abstains(self.mention("FIX:olaparib", text="", attributes={},
            identifiers=[{"namespace": "LOCAL", "value": "olaparib",
                          "scope": "CHALLENGE-v1", "status": "verified"}]))

    def test_component_entity_ids_preserve_case(self):
        self.assert_abstains(self.mention("FIX:testamine-testazole",
            attributes={"components": ["fix:testamine", "FIX:testazole"]}))

    def test_local_arm_id_preserves_case(self):
        self.assert_abstains(self.mention("FIX:arm-alpha-A",
            attributes={"protocol_id": "FIX:trial-alpha", "cohort_id": "C1", "arm_id": "a"}))

    def test_explicitly_obsolete_input_identifier_is_not_accepted(self):
        self.assert_abstains(self.mention("FIX:olaparib", text="", attributes={},
            identifiers=[{"namespace": "LOCAL", "value": "olaparib",
                          "scope": "challenge-v1", "status": "obsolete"}]))

    def test_default_cutoff_does_not_accept_future_evidence(self):
        from biomedical_normalization.service import NormalizationService
        catalog = deepcopy(self.catalog)
        for source in catalog["sources"]:
            if source["id"] == "fixture:future":
                source["available_at"] = "9999-12-31"
        service = NormalizationService(catalog, allow_synthetic=True)
        result = service.resolve(self.mention("FIX:future"))
        self.assertNotEqual(result["status"], "resolved", result)
        self.assertIsNone(result["canonical_id"])

    def test_future_exact_alias_keeps_its_own_candidate_source_gate(self):
        from biomedical_normalization.service import NormalizationService
        catalog = deepcopy(self.catalog)
        for entity in catalog["entities"]:
            if entity["id"] == "FIX:olaparib":
                entity["aliases"].append({"text": "Future only alias", "language": "en",
                    "relation": "exact", "source_ids": ["fixture:future"]})
        service = NormalizationService(catalog, allow_synthetic=True)
        result = service.resolve(self.mention("FIX:olaparib", text="Future only alias"),
                                 as_of="2026-12-04")
        self.assertNotEqual(result["status"], "resolved", result)
        candidate = next(c for c in result["candidates"] if c["entity_id"] == "FIX:olaparib")
        self.assertFalse(candidate["source_eligible"])
        self.assertIn("source_not_known_by_cutoff", candidate["reasons"])

    def test_search_expansion_requires_eligible_entity_provenance(self):
        from biomedical_normalization.service import NormalizationService
        catalog = deepcopy(self.catalog)
        for entity in catalog["entities"]:
            if entity["id"] == "FIX:future":
                entity["aliases"].append({"text": "Early alias on an ineligible entity",
                    "language": "en", "relation": "exact", "source_ids": ["fixture:curation"]})
        service = NormalizationService(catalog, allow_synthetic=True)
        result = service.expand_query(self.mention("FIX:future"), as_of="2026-12-04")
        self.assertFalse(any(term["entity_id"] == "FIX:future" for term in result["terms"]))

    def test_fuzzy_candidates_keep_temporal_and_verification_gates(self):
        result = self.service.resolve(self.mention("FIX:future",
            text="Fixture futur candidate"), as_of="2026-12-04")
        by_id = {c["entity_id"]: c for c in result["candidates"]}
        # Exclusion or explicit provenance reasons both prevent silent eligibility.
        future = by_id.get("FIX:future")
        unverified = by_id.get("FIX:unverified")
        if future is not None:
            self.assertIn("source_not_known_by_cutoff", future["reasons"])
            self.assertFalse(future.get("identity_accepted", False))
        if unverified is not None:
            self.assertIn("source_not_verified", unverified["reasons"])
            self.assertFalse(unverified.get("identity_accepted", False))


if __name__ == "__main__":
    unittest.main()
