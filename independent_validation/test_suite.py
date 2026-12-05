import copy
import json
import tempfile
import unittest
from pathlib import Path

from .core import (ContractError, digest, freeze, public_pack, verify_freeze, validate_bundle,
                   load_json, write_json, blank_submission, participant_task_pack, source_eligible)
from .conformance import synthetic_bundle, oracle_submission
from .evaluator import evaluate, compare_reports
from .baselines import run_baseline, stable_answer_hash, temporal_prevalence
from .capture import prepare_manual
from .stability import ranking_stability, evaluate_variants, forecast_report


class FrozenEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "frozen"
        self.bundle = synthetic_bundle()
        freeze(self.bundle, self.root)
        self.pack = public_pack(self.root, "conformance")

    def test_exact_oracle_is_only_synthetic_and_pending_experts(self):
        submission = oracle_submission(self.pack, self.bundle["gold"])
        report = evaluate(self.root, "conformance", submission)
        self.assertEqual(report["summary"]["numeric_accuracy_macro"], 1)
        self.assertEqual(report["summary"]["fact_accuracy_macro"], 1)
        self.assertFalse(report["gates"]["clinical_validity_established"])
        self.assertFalse(report["gates"]["expert_review_complete"])
        self.assertEqual(report["system"]["kind"], "synthetic_fixture")

    def test_wrong_unit_and_arm_reduce_score_and_block_clean_gate(self):
        sub = oracle_submission(self.pack, self.bundle["gold"])
        sub["answers"][0]["numbers"][0]["unit"] = "percent"
        sub["answers"][0]["numbers"][1]["context"]["scope"] = "B versus A; overall survival"
        result = evaluate(self.root, "conformance", sub)
        self.assertEqual(result["rows"][0]["numbers"]["correct"], 1)
        self.assertFalse(result["gates"]["no_critical_errors"])

    def test_omitted_task_remains_denominator(self):
        sub = oracle_submission(self.pack, self.bundle["gold"])
        sub["answers"].pop()
        result = evaluate(self.root, "conformance", sub)
        self.assertEqual(result["summary"]["tasks"], 8)
        self.assertEqual(result["summary"]["answered"], 7)
        self.assertEqual(result["summary"]["coverage"], 7/8)

    def test_unknown_run_has_no_invented_scores(self):
        result = evaluate(self.root, "conformance", blank_submission(self.pack))
        self.assertEqual(result["status"], "not_run")
        self.assertIsNone(result["metrics"])
        self.assertEqual(compare_reports(result, result)["status"], "not_comparable")

    def test_gold_and_manifest_mutation_detected(self):
        gold = load_json(self.root / "conformance/gold.json")
        gold[0]["numbers"][0]["value"] = 1.2
        write_json(self.root / "conformance/gold.json", gold)
        with self.assertRaises(ContractError): verify_freeze(self.root)

    def test_manifest_cannot_omit_a_protected_file(self):
        m = load_json(self.root / "manifest.json")
        del m["files"]["conformance/gold.json"]
        write_json(self.root / "manifest.json", m)
        with self.assertRaises(ContractError): verify_freeze(self.root)

    def test_refreeze_refuses_existing_dir(self):
        with self.assertRaises(FileExistsError): freeze(self.bundle, self.root)

    def test_sourcecard_and_synthetic_not_historical_primary_snapshot(self):
        pack = public_pack(self.root, "conformance", strict_snapshot=True)
        self.assertEqual(pack["sources"], [])
        self.assertTrue(all(not t["source_ids"] for t in pack["tasks"]))

    def test_baseline_replay_ignores_only_resources(self):
        a = run_baseline(self.pack)
        b = run_baseline(self.pack)
        self.assertEqual(stable_answer_hash(a), stable_answer_hash(b))
        b["answers"][0]["candidate_ids"] = ["invented"]
        self.assertNotEqual(stable_answer_hash(a), stable_answer_hash(b))

    def test_prompts_never_contain_gold_or_other_cutoff_future(self):
        target = Path(self.tmp.name) / "manual"
        info = prepare_manual(self.pack, target)
        self.assertEqual(info["status"], "prepared_not_executed")
        self.assertNotIn("accepted_values", (target / "S01.txt").read_text())
        t = participant_task_pack(self.pack, "S01")
        self.assertEqual(t["task"]["task_id"], "S01")
        self.assertTrue(all(source_eligible(s, t["task"]["as_of"]) for s in t["sources"]))

    def test_future_version_not_rescued_by_old_publication_date(self):
        bad = copy.deepcopy(self.bundle)
        bad["sources"][0]["version_at"] = "2021-01-01"
        with self.assertRaises(ContractError): validate_bundle(bad)

    def test_nonfinite_json_and_duplicate_json_keys(self):
        p = Path(self.tmp.name) / "bad.json"
        for value in ('{"x":NaN}', '{"x":1,"x":2}'):
            p.write_text(value)
            with self.assertRaises(ContractError): load_json(p)


class ScenarioTests(unittest.TestCase):
    def test_prevalence_does_not_pool_different_forecast_horizons(self):
        rows = [dict(case_id="A", split="development", target="approval", outcome=1,
                     outcome_available_at="2019-01-01", horizon_days=365),
                dict(case_id="B", split="development", target="approval", outcome=0,
                     outcome_available_at="2019-01-01", horizon_days=730)]
        result = temporal_prevalence(rows, "2020-01-01", "approval", horizon_days=365)
        self.assertEqual(result["training_ids"], ["A"])
        self.assertEqual(result["probability"], 1)
        empty = temporal_prevalence(rows, "2020-01-01", "approval", horizon_days=180)
        self.assertIsNone(empty["probability"])

    def test_ranking_drop_and_inversion(self):
        result = ranking_stability(["a", "b", "c"], ["b", "a", "d"], k=2)
        self.assertEqual(result["kendall_tau_common"], -1)
        self.assertEqual(result["top_k_jaccard"], 1)
        self.assertEqual(result["dropped"], ["c"])

    def test_invariance_is_different_from_explained_scenario_change(self):
        ref = {"ranking": ["a", "b"], "clinical_facts": ["fact"], "decision": "review"}
        changed = dict(ref, decision="defer", change_reason="Below declared contribution threshold")
        result = evaluate_variants(ref, [{"perturbation_id": "price_minus_25", "answer": changed},
                                          {"perturbation_id": "document_order", "answer": changed}])
        self.assertEqual(result["violations"], 1)
        self.assertFalse(result["forecast_validation"])

    def test_forecast_endpoint_horizon_strata_and_censoring(self):
        labels = [{"case_id": "a", "as_of": "2020-01-01", "target": "approval", "horizon_day": 365, "event_day": None, "followup_day": 180},
                  {"case_id": "b", "as_of": "2020-01-01", "target": "approval", "horizon_day": 365, "event_day": 90, "followup_day": 100}]
        pred = [{"case_id": c, "target": "approval", "horizon_day": 365, "probability": .7, "locked_at": "2026-12-04"} for c in ("a", "b")]
        report = forecast_report(pred, labels)
        self.assertEqual(report["interpretation"], "retrospective_reconstruction")
        self.assertFalse(report["external_calibration_established"])
        bad = copy.deepcopy(pred); bad[0]["target"] = "profit"
        with self.assertRaises(ContractError): forecast_report(bad, labels)

    def test_prevalence_excludes_future_training_outcomes(self):
        training = [{"case_id": "a", "split": "development", "target": "approval", "outcome": 1, "outcome_available_at": "2020-02-01"}]
        self.assertIsNone(temporal_prevalence(training, "2020-01-01", "approval")["probability"])
        self.assertEqual(temporal_prevalence(training, "2020-03-01", "approval")["probability"], 1)
        with self.assertRaises(ContractError): temporal_prevalence(training*2, "2020-03-01", "approval")


if __name__ == "__main__":
    unittest.main()
