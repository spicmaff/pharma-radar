"""Independent adversarial regressions: no production imports or network.

Every fixture here is synthetic and is used only to test the evaluator.
"""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from independent_validation import core, evaluator, capture, baselines


def source(sid="S1", family="F1", *, future=False):
    text = "The ratio is 0.5. This sentence does not support the ratio."
    day = "2022-01-01" if future else "2020-01-01"
    return dict(source_id=sid, family_id=family, title="Synthetic test only",
                url="synthetic://fixture/" + sid, text=text, evidence_kind="synthetic",
                lineage_id=sid, published_at=day, available_at=day,
                version_at=day, retrieved_at=day,
                text_sha256=hashlib.sha256(text.encode()).hexdigest())


def task(tid="T1", family="F1", split="development"):
    return dict(task_id=tid, family_id=family, split=split, question="Find the ratio.",
                as_of="2020-12-31", track="frozen_research",
                budget=dict(wall_seconds=60, max_tool_calls=20), source_ids=["S1"])


def gold(tid="T1"):
    return dict(task_id=tid, gold_status="researcher_draft", relevant_sources=["S1"],
                required_sources=["S1"], candidate_ids=[], study_ids=[], numbers=[], facts=[],
                dossier_fields=["efficacy"], closed_world=True)


def bundle():
    return dict(schema=core.SCHEMA, protocol={}, tasks=[task()], sources=[source()], gold=[gold()])


def public_pack():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "freeze"
        core.freeze(bundle(), root)
        return core.public_pack(root, "development")


def cite(s, start=0, end=17):
    return dict(source_id=s["source_id"], start=start, end=end, text=s["text"][start:end])


def number_fixture():
    s = source()
    n = dict(id="risk_ratio", value=0.5, unit="ratio",
             context=dict(endpoint="mortality", population="ITT"),
             evidence=[dict(source_id="S1", start=0, end=17)])
    a = dict(n, citations=[cite(s)])
    a.pop("evidence")
    return s, n, a


def annotated_bundle():
    data = bundle()
    s, n, a = number_fixture()
    data["gold"][0]["numbers"] = [n]
    data["tasks"][0]["answer_fields"] = {"numbers": [dict(id=n["id"], unit=n["unit"], context=n["context"])],
                                         "facts": [], "identity_pairs": []}
    return data


class CaptureAdversarialTests(unittest.TestCase):
    def test_verbatim_capture_cannot_substitute_answer(self):
        pack = public_pack()
        prompt = capture.prompts(pack)[0]
        raw = json.dumps(dict(task_id="T1", abstained=True))
        record = dict(task_id="T1", prompt=prompt["prompt"], raw_response=raw,
                      transcript_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                      started_at="2026-12-04T10:00:00Z", finished_at="2026-12-04T10:01:00Z",
                      fresh_session=True, gold_access=False, tools_used=[],
                      normalization="verbatim_json", answer=dict(task_id="T1", abstained=False))
        doc = dict(pack_sha256=pack["pack_sha256"], operator_attestation="actual_unedited_session",
                   operator_id="synthetic_test_operator", interface="test", model_visible=False,
                   model_version="unknown", records=[record])
        with self.assertRaises(core.ContractError):
            capture.import_manual(pack, doc)

    def test_capture_before_frozen_tasks_cannot_be_preregistered(self):
        pack = public_pack()
        prompt = capture.prompts(pack)[0]
        answer = dict(task_id="T1", abstained=True)
        raw = json.dumps(answer)
        record = dict(task_id="T1", prompt=prompt["prompt"], raw_response=raw,
                      transcript_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                      started_at="2000-01-01T10:00:00Z", finished_at="2000-01-01T10:01:00Z",
                      fresh_session=True, gold_access=False, tools_used=[],
                      normalization="verbatim_json", answer=answer)
        doc = dict(pack_sha256=pack["pack_sha256"], operator_attestation="actual_unedited_session",
                   operator_id="synthetic_test_operator", interface="test", model_visible=False,
                   model_version="unknown", records=[record])
        with self.assertRaises(core.ContractError):
            capture.import_manual(pack, doc)

    def test_task_id_cannot_write_outside_prompt_directory(self):
        data = bundle()
        data["tasks"][0]["task_id"] = "../escaped"
        data["gold"][0]["task_id"] = "../escaped"
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            with self.assertRaises((core.ContractError, ValueError)):
                core.freeze(data, parent / "freeze")
                pack = core.public_pack(parent / "freeze", "development")
                capture.prepare_manual(pack, parent / "prompts")
            self.assertFalse((parent / "escaped.txt").exists())


class EvidenceAdversarialTests(unittest.TestCase):
    def test_irrelevant_span_does_not_prove_correct_number(self):
        s, n, a = number_fixture()
        a["citations"] = [cite(s, 18, len(s["text"]))]
        report = evaluator.numeric_score([n], [a], task(), {"S1": s})
        self.assertEqual(report["correct"], 0)
        self.assertIn("untraceable_number", report["rows"][0]["errors"])

    def test_right_number_wrong_population_is_rejected(self):
        s, n, a = number_fixture()
        a["context"] = dict(endpoint="mortality", population="safety")
        report = evaluator.numeric_score([n], [a], task(), {"S1": s})
        self.assertEqual(report["correct"], 0)
        self.assertIn("incorrect_context", report["rows"][0]["errors"])

    def test_duplicate_numeric_id_cannot_pick_winner(self):
        s, n, a = number_fixture()
        with self.assertRaises(core.ContractError):
            evaluator.numeric_score([n], [a, dict(a, value=9)], task(), {"S1": s})

    def test_future_number_citation_is_a_reported_violation(self):
        s, n, a = number_fixture()
        future = source("FUTURE", future=True)
        a["citations"] = [cite(future)]
        g = gold()
        g["numbers"] = [n]
        answer = dict(task_id="T1", numbers=[a], claims=[])
        result = evaluator.score_task(task(), g, answer, {"S1": s, "FUTURE": future}, [])
        self.assertEqual(result["numbers"]["correct"], 0)
        self.assertTrue(result["critical_errors"], "Future evidence must not disappear behind a missing-number score")

    def test_future_dossier_citation_is_a_reported_violation(self):
        future = source("FUTURE", future=True)
        answer = dict(task_id="T1", dossier={"efficacy": dict(status="supported", text="Benefit is proven.",
                                                               citations=[cite(future)])})
        result = evaluator.score_task(task(), gold(), answer, {"S1": source(), "FUTURE": future}, [])
        self.assertEqual(result["dossier"]["traceable"], 0)
        self.assertTrue(result["critical_errors"])

    def test_uncited_assertion_is_not_silent_clean_gate(self):
        answer = dict(task_id="T1", claims=[dict(text="Treatment cures all patients.", citations=[])])
        result = evaluator.score_task(task(), gold(), answer, {"S1": source()}, [])
        self.assertEqual(result["traceability"]["coverage"], 0)
        self.assertTrue(result["critical_errors"])

    def test_unhashable_source_id_is_contract_error_or_audited_error(self):
        citation = dict(source_id=["S1"], start=0, end=3, text="The")
        try:
            result = evaluator.citation_audit([citation], task(), {"S1": source()})
        except core.ContractError:
            return
        self.assertTrue(result["errors"])
        self.assertEqual(result["valid"], 0)


class SplitAdversarialTests(unittest.TestCase):
    def test_source_cannot_belong_to_control_family_and_development_split(self):
        data = bundle()
        data["tasks"].append(task("C1", "FC", "control"))
        control_source = source("SC", "FC")
        control_source["split"] = "development"
        data["sources"].append(control_source)
        data["gold"].append(dict(gold("C1"), relevant_sources=["SC"], required_sources=["SC"]))
        with self.assertRaises(core.ContractError):
            core.validate_bundle(data)

    def test_gold_source_must_be_released_in_its_split(self):
        data = bundle()
        data["sources"][0]["family_id"] = "UNALLOCATED"
        with self.assertRaises(core.ContractError):
            core.validate_bundle(data)

    def test_duplicate_gold_number_rejected_before_freezing(self):
        data = annotated_bundle()
        core.validate_bundle(data)
        data["gold"][0]["numbers"].append(copy.deepcopy(data["gold"][0]["numbers"][0]))
        with self.assertRaises(core.ContractError):
            core.validate_bundle(data)

    def test_public_answer_fields_cannot_include_gold_values(self):
        data = annotated_bundle()
        core.validate_bundle(data)
        data["tasks"][0]["answer_fields"]["numbers"][0]["value"] = 0.5
        with self.assertRaises(core.ContractError):
            core.validate_bundle(data)

    def test_control_gold_never_in_public_prompt(self):
        data = bundle()
        data["tasks"][0]["split"] = "control"
        data["gold"][0]["private_annotation"] = "CLOSED_GOLD_CANARY_917823"
        with tempfile.TemporaryDirectory() as directory:
            core.freeze(data, Path(directory) / "frozen")
            pack = core.public_pack(Path(directory) / "frozen", "control")
            combined = json.dumps(capture.prompts(pack), ensure_ascii=False)
        self.assertNotIn("CLOSED_GOLD_CANARY_917823", combined)


class ReviewAdversarialTests(unittest.TestCase):
    def test_conflicting_multiple_adjudicators_not_order_selected(self):
        answer = dict(task_id="T1")
        common = dict(answer_sha256=core.digest(answer), rubric_sha256=core.digest(core.RUBRIC),
                      blinded=True, conflict_of_interest=False, qualifications="test-only",
                      critical_errors=[])
        def review(i, role, value):
            return dict(common, reviewer_id=str(i), role=role,
                        scores={domain: {key: value for key in keys} for domain, keys in core.RUBRIC.items()})
        records = [review(1, "rater", 0), review(2, "rater", 2),
                   review(3, "adjudicator", 0), review(4, "adjudicator", 2)]
        with self.assertRaises(core.ContractError):
            evaluator.review_score(answer, records)


if __name__ == "__main__":
    unittest.main()
