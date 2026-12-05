"""Open-web integration guards with artificial, nonmedical unit-test records.

Source objects use the production evidence schema solely to exercise contracts.
No result in this file is an empirical claim about a medicine or either system.
"""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from independent_validation import core, evaluator, capture, baselines
from independent_validation.pool import POOL_SCHEMA


HIDDEN_ID = "HIDDEN_REFERENCE_SOURCE_CANARY"
LINEAGE = "single-test-publication"


def reference():
    text = "Curator test paraphrase: the ratio is 0.65. Hidden source content canary."
    return dict(source_id=HIDDEN_ID, family_id="F", title="Artificial fixture, not medical evidence",
                url="https://example.org/unit-test/card", text=text,
                evidence_kind="curated_fact_card", lineage_id=LINEAGE,
                published_at="2020-01-01", available_at="2020-01-01",
                version_at="2020-01-01", retrieved_at="2026-12-04",
                text_sha256=hashlib.sha256(text.encode()).hexdigest())


def discovered(sid="DISCOVERED_ORIGINAL", *, future=False):
    text = "Artificial original test document: the ratio is 0.65."
    day = "2021-01-01" if future else "2020-01-01"
    return dict(source_id=sid, title="Artificial original, not medical evidence",
                url="https://example.org/unit-test/original", text=text,
                evidence_kind="primary_snapshot", lineage_id=LINEAGE,
                published_at=day, available_at=day, version_at=day, retrieved_at="2026-12-04",
                text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                snapshot_sha256=hashlib.sha256(text.encode()).hexdigest())


def citation(source):
    return dict(source_id=source["source_id"], start=0, end=len(source["text"]), text=source["text"])


def test_bundle(require_all=False):
    old = reference()
    context = dict(endpoint="artificial_ratio", population="artificial_cohort")
    task = dict(task_id="WEB1", family_id="F", split="development", track="open_web",
                as_of="2020-12-31", question="Independently locate the artificial ratio's original evidence.",
                budget=dict(wall_seconds=60, max_tool_calls=20),
                answer_fields=dict(numbers=[dict(id="ratio", unit="ratio", context=context)], facts=[]))
    anchors = [dict(source_id=HIDDEN_ID, start=0, end=len(old["text"]))]
    if require_all:
        anchors.append(dict(source_id=HIDDEN_ID, start=0, end=20))
    number = dict(id="ratio", value=.65, unit="ratio", context=context, evidence=anchors)
    if require_all:
        number["require_all_evidence"] = True
    gold = dict(task_id="WEB1", gold_status="researcher_draft", relevant_sources=[HIDDEN_ID],
                required_sources=[HIDDEN_ID], source_relevance={HIDDEN_ID: 3}, numbers=[number], facts=[],
                candidate_ids=[], study_ids=[], dossier_fields=["efficacy"], closed_world=False)
    return dict(schema=core.SCHEMA, protocol={}, tasks=[task], gold=[gold], sources=[old])


class OpenWebPoolIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "frozen"
        core.freeze(test_bundle(), self.root)
        self.pack = core.public_pack(self.root, "development")

    def answer(self, source=None, retrieved=None):
        source = source or discovered()
        quote = citation(source)
        return dict(task_id="WEB1", abstained=False,
                    retrieved_sources=retrieved if retrieved is not None else [source["source_id"]],
                    candidate_ids=[], study_ids=[],
                    numbers=[dict(id="ratio", value=.65, unit="ratio",
                                  context=dict(endpoint="artificial_ratio", population="artificial_cohort"),
                                  citations=[quote])],
                    facts=[], claims=[dict(text="The artificial ratio is 0.65.", citations=[quote])],
                    dossier=dict(efficacy=dict(status="supported", text="Artificial ratio 0.65.", citations=[quote])),
                    decision=dict(action="needs_review"), resources={})

    def submission(self, *, source=None, name="unit-test-system", top=False, both=False, retrieved=None):
        source = source or discovered()
        answer = self.answer(source, retrieved)
        result = dict(schema=core.SCHEMA, pack_sha256=self.pack["pack_sha256"], status="completed",
                      system=dict(name=name, version="test-only", kind="unit-test"), answers=[answer])
        if not top or both:
            answer["discovered_sources"] = [copy.deepcopy(source)]
        if top or both:
            result["discovered_sources"] = [dict(task_id="WEB1", source=copy.deepcopy(source))]
        return result

    def pool(self, grade=3):
        source = discovered()
        return dict(schema=POOL_SCHEMA, benchmark_sha256=self.pack["benchmark_sha256"],
                    frozen_at="2026-12-04T23:59:00Z", entries=[
                        dict(task_id="WEB1", source=source, relevance=grade,
                             reviewer_ids=["rater-one", "rater-two"], blinded=True, independence_attested=True,
                             accepted_field_anchors=[dict(field_kind="numbers", field_id="ratio",
                                                         source_id=source["source_id"], start=0, end=len(source["text"]))])])

    def evaluate(self, submission, pool=None):
        return evaluator.evaluate(self.root, "development", submission, pool=pool)

    def test_pending_primary_source_gives_no_false_critical_or_confirmed_credit(self):
        report = self.evaluate(self.submission())
        row = report["rows"][0]
        self.assertEqual(row["critical_errors"], [])
        self.assertEqual(row["numbers"]["correct"], 0)
        self.assertIn("unreviewed_evidence", row["numbers"]["rows"][0]["errors"])
        self.assertEqual(row["traceability"]["claims_with_valid_spans"], 0)
        self.assertEqual(row["dossier"]["traceable"], 0)
        self.assertFalse(report["gates"]["source_pool_complete"])
        compared = evaluator.compare_reports(report, report)
        self.assertEqual(compared["status"], "not_comparable")
        self.assertEqual(compared["reason"], "source_pool_adjudication_pending")

    def test_pending_cannot_claim_known_lineage_recall_ap_or_ndcg(self):
        report = self.evaluate(self.submission())
        retrieval = report["rows"][0]["retrieval"]
        self.assertEqual(retrieval["hits"], 0)
        self.assertEqual(retrieval["recall"], 0)
        self.assertEqual(retrieval["closed_pool_ap_at_k"], 0)
        self.assertEqual(retrieval["closed_pool_ndcg"]["ndcg"], 0)
        self.assertEqual(retrieval["unjudged_source_ids"], ["DISCOVERED_ORIGINAL"])

    def test_approved_shared_pool_counts_one_lineage_and_accepts_numeric_anchor(self):
        pool = self.pool()
        a = self.evaluate(self.submission(name="A", retrieved=[HIDDEN_ID, "DISCOVERED_ORIGINAL"]), pool)
        b = self.evaluate(self.submission(name="B", top=True, retrieved=[HIDDEN_ID, "DISCOVERED_ORIGINAL"]), pool)
        self.assertEqual(a["pool_sha256"], b["pool_sha256"])
        self.assertTrue(a["gates"]["source_pool_complete"])
        self.assertTrue(b["gates"]["source_pool_complete"])
        for report in (a, b):
            row = report["rows"][0]
            self.assertEqual(row["numbers"]["correct"], 1)
            self.assertEqual(row["retrieval"]["n_relevant"], 1)
            self.assertEqual(row["retrieval"]["hits"], 1)
            self.assertEqual(row["retrieval"]["duplicates"], 1)
            self.assertEqual(row["critical_errors"], [])
        compared = evaluator.compare_reports(a, b, "retrieval", "recall")
        self.assertEqual(compared["a_minus_b"]["delta"], 0)

    def test_different_pool_hash_prevents_paired_comparison(self):
        a = self.evaluate(self.submission(name="A"), self.pool(3))
        b = self.evaluate(self.submission(name="B"), self.pool(2))
        with self.assertRaises(core.ContractError):
            evaluator.compare_reports(a, b)

    def test_openweb_baselines_cannot_read_evaluator_reference_sources(self):
        for method in ("bm25", "all_eligible", "phase_recency", "abstain"):
            with self.subTest(method=method), self.assertRaises((core.ContractError, ValueError)):
                baselines.run_baseline(self.pack, method)

    def test_participant_pack_and_capture_prompt_reveal_no_reference_source_ids(self):
        exported = core.participant_task_pack(self.pack, "WEB1")
        self.assertEqual(exported["sources"], [])
        self.assertEqual(exported["task"]["source_ids"], [])
        prompt = capture.prompts(self.pack)[0]["prompt"]
        self.assertNotIn(HIDDEN_ID, prompt)
        self.assertNotIn(reference()["text"], prompt)
        self.assertNotIn(self.pack["instructions"], prompt)
        self.assertIn("independent search", prompt)

    def test_answer_and_top_level_discoveries_never_mutate_submission(self):
        for approved in (False, True):
            submission = self.submission(both=True)
            initial = copy.deepcopy(submission)
            original_hash = core.digest(submission)
            report = self.evaluate(submission, self.pool() if approved else None)
            self.assertEqual(submission, initial)
            self.assertEqual(report["submission_sha256"], original_hash)
            self.assertEqual(len(submission["answers"][0]["discovered_sources"]), 1)

    def test_future_invalid_id_cannot_impersonate_gold_lineage(self):
        future = discovered(LINEAGE, future=True)
        report = self.evaluate(self.submission(source=future))
        row = report["rows"][0]
        self.assertTrue(row["critical_errors"])
        self.assertEqual(row["retrieval"]["hits"], 0)
        self.assertEqual(row["retrieval"]["closed_pool_ndcg"]["ndcg"], 0)

    def test_pool_alternative_does_not_break_original_require_all_evidence(self):
        self.root = Path(self.temporary.name) / "frozen-and"
        core.freeze(test_bundle(require_all=True), self.root)
        self.pack = core.public_pack(self.root, "development")
        p = self.pool()
        original_answer = self.answer(reference())
        original = dict(schema=core.SCHEMA, pack_sha256=self.pack["pack_sha256"], status="completed",
                        system=dict(name="original-citations", version="test-only", kind="unit-test"),
                        answers=[original_answer])
        original_report = self.evaluate(original, p)
        alternative_report = self.evaluate(self.submission(), p)
        self.assertEqual(original_report["rows"][0]["numbers"]["correct"], 1)
        self.assertEqual(alternative_report["rows"][0]["numbers"]["correct"], 1)


if __name__ == "__main__":
    unittest.main()
