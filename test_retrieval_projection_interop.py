"""Projection boundary regressions. All Page/Record fixtures are SYNTHETIC, not scientific evidence."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from retrieval_coverage.bridge import evidence_candidates, inventory_extension
from retrieval_coverage.engine import Retriever
from retrieval_coverage.models import Page, Query, Record, digest
from retrieval_coverage.national import NationalAccessAdapter
from retrieval_coverage.ranking import rank
import source_inventory


class SyntheticPages:
    """Controlled protocol data used only to exercise real module boundaries."""
    version = "SYNTHETIC-projection-1"

    def __init__(self, total=12):
        self.total = total

    def search(self, query, cursor=None):
        rows = [
            Record("fixture", str(i), "publication",
                   "SYNTHETIC " + title, "https://example.test/" + str(i),
                   identifiers={"pmid": [str(90000000 + i)]},
                   abstract="SYNTHETIC boundary fixture; no biomedical finding.",
                   metadata={"publication_types": types,
                             "snapshot": {"sha256": str(i) * 64, "status": 200}})
            for i, (title, types) in enumerate([
                ("olaparib breast cancer randomized trial", ["Randomized Controlled Trial"]),
                ("olaparib breast cancer review", ["Review"]),
                ("breast cancer clinical trial", ["Clinical Trial"]),
                ("olaparib breast cancer phase study", ["Clinical Trial"]),
                ("olaparib breast cancer controlled study", ["Clinical Trial"]),
                ("olaparib breast cancer followup", ["Clinical Trial"]),
            ], 1)
        ]
        return Page(rows, total=self.total, raw_count=7, excluded=1,
                    exclusion_reasons={"synthetic_exclusion": 1},
                    next_cursor="synthetic-next", exhausted=False,
                    warnings=["SYNTHETIC controlled adapter, not source coverage evidence"])


def engine_report(directory, total=12, restricted=False):
    adapters = {"fixture": SyntheticPages(total)}
    if restricted:
        # The real no-I/O access adapter must retain its honest access status.
        adapters["umin"] = NationalAccessAdapter("umin")
    return Retriever(adapters, directory).run(
        Query("olaparib breast cancer", page_size=6),
        max_pages_per_lane=1, expand=False, followup_limit=0,
        citation_limit=0, fulltext_limit=0, seconds=10)


def question_record(report):
    return {
        "id": "a" * 32, "items": [], "event_ledger": [],
        "params": {"countries": ["JP"], "end": "2026-12-04"},
        "coverage": [{"country": "JP", "loaded": 0, "total": None, "status": "unavailable"}],
        "source_coverage": [{"source": "legacy", "loaded": None, "status": "unavailable"}],
        "source_inventory": inventory_extension(report, {"existing_namespace": {"kept": True}}),
        "integration_research": {
            "status": report["status"], "requested_mode": "DEEP",
            "cache_hit": True, "network_requests": 0, "model_calls": 0,
            "report_sha256": digest(report),
            "limits": {"profile": {"pages": 1, "page_size": 6, "seconds": 10},
                       "remaining": deepcopy(report["enrichment"])},
        },
    }


class RetrievalProjectionInterop(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def report(self, **kwargs):
        return engine_report(self.root / "engine", **kwargs)

    def test_actual_engine_rank_is_joined_by_identity_without_reordering(self):
        report = self.report()
        before = deepcopy(report)
        bridge = evidence_candidates(report)
        by_id = {r["retrieval_id"]: r for r in report["ranking"]}
        self.assertEqual([r["candidate_id"] for r in bridge["candidates"]],
                         [r["retrieval_id"] for r in report["records"]])
        self.assertTrue(all(c.get("ranking") == by_id[c["candidate_id"]]
                            for c in bridge["candidates"]),
                        "The bridge must preserve the engine's full rank receipt by identity")
        self.assertEqual(report, before)
        self.assertTrue(all(c["clinical_claims"] == [] and
                            c["admission_state"] == "requires_source_and_scope_review"
                            for c in bridge["candidates"]))

    def test_rank_manifest_and_channels_are_preserved(self):
        report = self.report()
        bridge = evidence_candidates(report)
        provenance = bridge.get("ranking_provenance") or {}
        self.assertEqual(provenance.get("manifest"), report["manifest"])
        self.assertEqual(provenance.get("as_of"), report["updated_at"])
        first = bridge["candidates"][0]
        self.assertEqual(set((first.get("ranking") or {}).get("channels", {})),
                         {"bm25", "vocabulary_bm25", "character_similarity"})
        self.assertEqual(provenance.get("record_order"), "report_records_unchanged")

    def test_optional_vector_provenance_is_not_lost_or_treated_as_admission(self):
        report = self.report()
        # Explicit synthetic numerical vectors: no model is loaded or measured.
        vectors = {r["retrieval_id"]: [1.0, float(i + 1)]
                   for i, r in enumerate(report["records"])}
        model = {"fixture": "SYNTHETIC vectors, not neural execution", "sha256": "f" * 64}
        report["ranking"] = rank(report["records"], Query("olaparib breast cancer"),
                                 embeddings=vectors, query_vector=[1.0, 0.5],
                                 model_provenance=model)
        bridge = evidence_candidates(report)
        for candidate in bridge["candidates"]:
            projected = candidate.get("ranking") or {}
            self.assertEqual(projected.get("model_provenance"), model)
            self.assertIn("local_semantic", projected.get("channels", {}))
            self.assertEqual(candidate["clinical_claims"], [])

    def test_new_ranking_fields_are_detached_from_source_report(self):
        report = self.report()
        before = deepcopy(report)
        bridge = evidence_candidates(report)
        self.assertIsNotNone(bridge["candidates"][0].get("ranking"))
        bridge["candidates"][0]["ranking"]["channels"]["bm25"]["score"] = -999
        bridge["ranking_provenance"]["manifest"].clear()
        self.assertEqual(report, before)

    def test_legacy_report_without_ranking_does_not_invent_scores(self):
        report = self.report()
        report.pop("ranking")
        bridge = evidence_candidates(report)
        self.assertTrue(all(c.get("ranking") is None for c in bridge["candidates"]))
        self.assertTrue(all(c.get("ranking_status") == "unavailable" for c in bridge["candidates"]))
        self.assertEqual(len(bridge["candidates"]), len(report["records"]))

    def test_duplicate_rank_identity_is_explicitly_ambiguous(self):
        report = self.report()
        conflicting = deepcopy(report["ranking"][0])
        conflicting["rank"] += 1
        report["ranking"].append(conflicting)
        candidate = next(c for c in evidence_candidates(report)["candidates"]
                         if c["candidate_id"] == conflicting["retrieval_id"])
        self.assertIsNone(candidate.get("ranking"))
        self.assertEqual(candidate.get("ranking_status"), "ambiguous")
        self.assertEqual(len(candidate.get("ranking_observations", [])), 2)

    def test_primary_reading_priority_and_stable_ties_are_unchanged(self):
        from publication_evidence_runtime import enrich_query_record
        report = self.report()
        bridge = evidence_candidates(report)
        legacy = deepcopy(bridge)
        for candidate in legacy["candidates"]:
            for key in ("ranking", "ranking_status", "ranking_observations"):
                candidate.pop(key, None)
        compiled = {"status": "admitted", "interpretation_hash": "synthetic-scope",
                    "retrieval": {"products": ["olaparib"], "conditions": ["breast cancer"],
                                  "end": "2026-12-04", "clinical_qualifiers": []}}
        original = {"semantic_query": compiled, "items": [], "event_ledger": [],
                    "speed": "fast", "retrieval_evidence": legacy}
        after = deepcopy(original)
        after["retrieval_evidence"] = bridge
        a = enrich_query_record(original, network=False)["publication_evidence"]["acquisition"]
        b = enrich_query_record(after, network=False)["publication_evidence"]["acquisition"]
        self.assertEqual(a["selected_pmids"], b["selected_pmids"])
        self.assertEqual(a["deferred_pmids"], b["deferred_pmids"])
        self.assertEqual(a["reading_priority"], b["reading_priority"])
        self.assertEqual(b["selection_method"], "primary_source_reading_priority/1")
        self.assertEqual(b["network_requests"], 0)

    def test_engine_extension_preserves_actual_counts_and_queues(self):
        report = self.report()
        projection = inventory_extension(report)["retrieval_coverage"]
        for key in ("counts", "followups", "enrichment", "transport", "transport_scope", "limits"):
            self.assertEqual(projection.get(key), report[key], key)
        self.assertEqual(projection["unique_records"], report["counts"]["unique_records"])
        self.assertIsNone(projection["world_recall"])

    def test_query_view_projects_sources_and_lanes_without_legacy_conflation(self):
        report = self.report(restricted=True)
        question = question_record(report)
        view = source_inventory.query_view(question, None)
        projected = view.get("retrieval_coverage")
        self.assertIsInstance(projected, dict, "query_view currently drops saved retrieval coverage")
        self.assertEqual(projected["sources"], report["sources"])
        self.assertEqual(projected["streams"], report["coverage"])
        self.assertEqual(projected["counts"], report["counts"])
        self.assertEqual(projected["status"], report["status"])
        self.assertIsNone(projected["world_recall"])
        self.assertEqual(view["source_coverage"], question["source_coverage"])
        self.assertIsNone(view["coverage"][0]["loaded"])
        restricted = next(r for r in projected["streams"] if r["source"] == "umin")
        self.assertEqual(restricted["status"], "unavailable")
        self.assertEqual(restricted["errors"][0]["category"],
                         NationalAccessAdapter("umin").capabilities["mode"])
        self.assertFalse(restricted["complete"])
        self.assertIsNone(restricted["found"])
        self.assertIsNone(restricted["remaining"])
        self.assertNotIn("world_total", view)
        self.assertNotIn("integrated", restricted)

    def test_unknown_remaining_and_partial_exclusions_are_not_zero_filled(self):
        report = self.report(total=None)
        view = source_inventory.query_view(question_record(report), {})
        projected = view.get("retrieval_coverage")
        self.assertIsInstance(projected, dict)
        lane = projected["streams"][0]
        self.assertEqual((lane["processed"], lane["parsed"], lane["excluded"]), (7, 6, 1))
        self.assertIsNone(lane["found"])
        self.assertIsNone(lane["remaining"])
        self.assertFalse(lane["complete"])

    def test_saved_coverage_and_execution_budget_are_separate_detached_projections(self):
        report = self.report()
        question = question_record(report)
        before = deepcopy(question)
        view = source_inventory.query_view(question, {})
        execution = view.get("retrieval_execution")
        self.assertIsInstance(execution, dict)
        self.assertEqual(execution["limits"], question["integration_research"]["limits"])
        self.assertEqual(execution["report_sha256"], question["integration_research"]["report_sha256"])
        self.assertTrue(execution["cache_hit"])
        self.assertEqual(execution["network_requests"], 0)
        view["retrieval_coverage"]["streams"][0]["processed"] = 999
        execution["limits"]["profile"]["pages"] = 999
        self.assertEqual(question, before)

    def test_old_question_without_run_evidence_keeps_unknown_coverage(self):
        view = source_inventory.query_view(
            {"source_inventory": {"catalogue_url": "https://example.test/link-only"}}, None)
        self.assertIsNone(view.get("retrieval_coverage"))
        self.assertIsNone(view.get("retrieval_execution"))
        self.assertIsNone(view["unique_trials"])


if __name__ == "__main__":
    unittest.main()
