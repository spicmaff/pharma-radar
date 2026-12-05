"""Synthetic unit fixtures for pool contracts; no claimed research outcomes."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from independent_validation import core
from independent_validation.pool import apply_pool, blind_pool_candidates, POOL_SCHEMA


BENCHMARK = "a" * 64


def source(sid="NEW", *, day="2020-06-01", text="The risk ratio is 0.65."):
    return dict(source_id=sid, title="Unit-test source", url="https://example.org/study/" + sid,
                text=text, evidence_kind="curated_fact_card", lineage_id=sid,
                published_at=day, available_at=day, version_at=day, retrieved_at="2026-12-04",
                text_sha256=hashlib.sha256(text.encode()).hexdigest(), family_id="F")


def inputs():
    old = source("OLD")
    task = dict(task_id="T", family_id="F", track="open_web", split="development",
                question="Find all relevant evidence.", as_of="2020-12-31", source_ids=["OLD"],
                budget=dict(wall_seconds=60, max_tool_calls=20),
                answer_fields=dict(numbers=[dict(id="risk_ratio", unit="ratio", context=dict(endpoint="mortality"))], facts=[]))
    gold = dict(task_id="T", gold_status="researcher_draft", relevant_sources=["OLD"],
                required_sources=["OLD"], source_relevance={"OLD": 2},
                numbers=[dict(id="risk_ratio", value=.65, unit="ratio", context=dict(endpoint="mortality"),
                              evidence=[dict(source_id="OLD", start=0, end=23)])], facts=[])
    return task, gold, {"OLD": old}


def pool(**changes):
    entry = dict(task_id="T", source=source(), relevance=3,
                 reviewer_ids=["reviewer-a", "reviewer-b"], blinded=True, independence_attested=True,
                 accepted_field_anchors=[dict(field_kind="numbers", field_id="risk_ratio", source_id="NEW", start=0, end=23)])
    entry.update(changes)
    return dict(schema=POOL_SCHEMA, benchmark_sha256=BENCHMARK, frozen_at="2026-12-04T20:00:00Z", entries=[entry])


def pack():
    task, gold, sources = inputs()
    bundle = dict(schema=core.SCHEMA, protocol={}, tasks=[task], gold=[gold], sources=list(sources.values()))
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "frozen"
        core.freeze(bundle, root)
        return core.public_pack(root, "development")


class ApplyPoolTests(unittest.TestCase):
    def test_shared_pool_adds_same_source_and_anchor_for_both_systems(self):
        task, gold, sources = inputs()
        p = pool()
        a = apply_pool(task, gold, sources, p, BENCHMARK)
        b = apply_pool(task, gold, sources, copy.deepcopy(p), BENCHMARK)
        self.assertEqual(a, b)
        self.assertIn("NEW", a[0]["source_ids"])
        self.assertIn("NEW", a[1]["relevant_sources"])
        self.assertEqual(a[1]["source_relevance"]["NEW"], 3)
        self.assertEqual(a[1]["numbers"][0]["evidence"][-1]["source_id"], "NEW")
        self.assertEqual(a[3]["pool_sha256"], core.digest(p))
        self.assertEqual(a[3]["frozen_at"], p["frozen_at"])

    def test_inputs_never_change(self):
        args = (*inputs(), pool(), BENCHMARK)
        before = copy.deepcopy(args)
        result = apply_pool(*args)
        result[0]["source_ids"].append("after-return")
        result[1]["numbers"][0]["evidence"].clear()
        result[2]["OLD"]["text"] = "altered"
        self.assertEqual(args, before)

    def test_pending_evidence_is_neither_admitted_nor_false(self):
        p = pool(pending=True, reviewer_ids=["one"], relevance=None, blinded=False)
        task, gold, sources, report = apply_pool(*inputs(), p, BENCHMARK)
        self.assertEqual(report["pending_source_ids"], ["NEW"])
        self.assertEqual(report["status"], "partially_adjudicated")
        self.assertNotIn("NEW", task["source_ids"])
        self.assertNotIn("NEW", gold["source_relevance"])
        self.assertNotIn("NEW", sources)
        self.assertEqual(report["pending_field_anchors"][0]["field_id"], "risk_ratio")

    def test_future_rejected_even_with_two_approvals(self):
        for pending in (False, True):
            with self.subTest(pending=pending), self.assertRaises(core.ContractError):
                apply_pool(*inputs(), pool(source=source(day="2021-01-01"), pending=pending), BENCHMARK)

    def test_source_hash_tamper_and_existing_id_replacement_rejected(self):
        broken = source()
        broken["text"] = "changed after hash"
        for replacement in (broken, source("OLD", text="a different document")):
            p = pool(source=replacement, accepted_field_anchors=[])
            with self.subTest(source_id=replacement["source_id"]), self.assertRaises(core.ContractError):
                apply_pool(*inputs(), p, BENCHMARK)

    def test_one_rater_or_unblinded_cannot_admit(self):
        for changes in (dict(reviewer_ids=["one"]), dict(reviewer_ids=["rater", " RATER "]),
                        dict(blinded=False), dict(independence_attested=False)):
            with self.subTest(changes=changes), self.assertRaises(core.ContractError):
                apply_pool(*inputs(), pool(**changes), BENCHMARK)

    def test_unknown_field_or_wrong_source_anchor_rejected(self):
        for change in (dict(field_id="invented"), dict(source_id="not-the-reviewed-source"),
                       dict(start=True), dict(end=999)):
            p = pool()
            p["entries"][0]["accepted_field_anchors"][0].update(change)
            with self.subTest(change=change), self.assertRaises(core.ContractError):
                apply_pool(*inputs(), p, BENCHMARK)

    def test_irrelevant_adjudication_is_eligible_but_not_relevant(self):
        task, gold, sources, report = apply_pool(*inputs(), pool(relevance=0, accepted_field_anchors=[]), BENCHMARK)
        self.assertIn("NEW", task["source_ids"])
        self.assertNotIn("NEW", gold["relevant_sources"])
        self.assertEqual(gold["source_relevance"]["NEW"], 0)
        self.assertEqual(report["adjudicated_irrelevant_source_ids"], ["NEW"])

    def test_wrong_track_benchmark_or_freeze_rejected(self):
        task, gold, sources = inputs()
        with self.assertRaises(core.ContractError):
            apply_pool(dict(task, track="frozen_research"), gold, sources, pool(), BENCHMARK)
        with self.assertRaises(core.ContractError):
            apply_pool(task, gold, sources, pool(), "b" * 64)
        for frozen in ("2026-12-04T20:00:00", "2025-01-01T00:00:00Z"):
            p = pool(); p["frozen_at"] = frozen
            with self.subTest(frozen=frozen), self.assertRaises(core.ContractError):
                apply_pool(task, gold, sources, p, BENCHMARK)

    def test_grade_boolean_and_conflicting_repeated_entry_rejected(self):
        with self.assertRaises(core.ContractError):
            apply_pool(*inputs(), pool(relevance=True), BENCHMARK)
        p = pool(); p["entries"].append(dict(copy.deepcopy(p["entries"][0]), relevance=2))
        with self.assertRaises(core.ContractError):
            apply_pool(*inputs(), p, BENCHMARK)

    def test_existing_publication_cannot_be_double_counted_under_alias(self):
        task, gold, sources = inputs()
        alias = dict(copy.deepcopy(sources["OLD"]), source_id="NEW")
        with self.assertRaises(core.ContractError):
            apply_pool(task, gold, sources, pool(source=alias), BENCHMARK)


class BlindCandidateTests(unittest.TestCase):
    def submission(self, p, system, new):
        return dict(pack_sha256=p["pack_sha256"], system=dict(name=system),
                    answers=[dict(task_id="T", discovered_sources=[new])])

    def test_two_systems_same_source_become_one_anonymous_candidate(self):
        p = pack()
        s = source()
        submissions = [self.submission(p, "HIDDEN_SYSTEM_A", s), self.submission(p, "HIDDEN_SYSTEM_B", copy.deepcopy(s))]
        before = copy.deepcopy(submissions)
        result = blind_pool_candidates(p, submissions)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result, blind_pool_candidates(p, submissions[::-1]))
        rendered = json.dumps(result)
        self.assertNotIn("HIDDEN_SYSTEM", rendered)
        self.assertNotIn(s["text"], rendered)
        self.assertEqual(result["candidates"][0]["status"], "pending_adjudication")
        self.assertEqual(submissions, before)

    def test_same_bytes_url_version_different_ids_deduplicated(self):
        p = pack(); s = source()
        alias = dict(copy.deepcopy(s), source_id="SYSTEM_PREFIX_alias")
        result = blind_pool_candidates(p, [self.submission(p, "a", s), self.submission(p, "b", alias)])
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(len(result["candidates"][0]["source_id_hashes"]), 2)
        self.assertNotIn("SYSTEM_PREFIX", json.dumps(result))

    def test_click_tracking_cannot_reveal_system_label(self):
        p = pack(); s = source()
        s["url"] += "?id=17&utm_source=HIDDEN_SYSTEM_A#section"
        second = dict(copy.deepcopy(s), url=source()["url"] + "?id=17&utm_source=HIDDEN_SYSTEM_B")
        result = blind_pool_candidates(p, [self.submission(p, "a", s), self.submission(p, "b", second)])
        self.assertEqual(len(result["candidates"]), 1)
        self.assertNotIn("HIDDEN_SYSTEM", json.dumps(result))
        self.assertTrue(result["candidates"][0]["canonical_ref"].endswith("?id=17"))

    def test_future_flagged_per_task_and_never_admitted(self):
        p = pack()
        result = blind_pool_candidates(p, [self.submission(p, "a", source(day="2021-01-01"))])
        item = result["candidates"][0]
        self.assertFalse(item["temporal_eligible"])
        self.assertEqual(item["status"], "future_ineligible")

    def test_conflicting_reuse_of_source_id_flagged(self):
        p = pack()
        items = [source(text="first content"), source(text="different content")]
        result = blind_pool_candidates(p, [self.submission(p, str(i), item) for i, item in enumerate(items)])
        self.assertEqual(len(result["candidates"]), 2)
        self.assertTrue(all(c["source_id_conflict"] for c in result["candidates"]))

    def test_invalid_hash_and_wrong_pack_rejected(self):
        p = pack(); s = source(); s["text_sha256"] = "0" * 64
        with self.assertRaises(core.ContractError):
            blind_pool_candidates(p, [self.submission(p, "a", s)])
        submission = self.submission(p, "a", source()); submission["pack_sha256"] = "0" * 64
        with self.assertRaises(core.ContractError):
            blind_pool_candidates(p, [submission])


if __name__ == "__main__":
    unittest.main()
