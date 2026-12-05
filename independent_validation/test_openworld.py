"""Synthetic checks: unjudged identities are not false clinical discoveries."""
import copy
from pathlib import Path
import tempfile
import unittest

from independent_validation import core, evaluator
from independent_validation.test_pool_integration import test_bundle, reference


class OpenWorldIdentityTests(unittest.TestCase):
    def test_dated_alias_maps_without_requiring_future_inn_from_solver(self):
        reference = {"candidate_ids": ["drug:pembrolizumab"],
                     "candidate_aliases": {"lambrolizumab": "drug:pembrolizumab"}}
        self.assertEqual(evaluator.canonical_candidate_ids(["drug:LAMBROLIZUMAB"], reference),
                         ["drug:pembrolizumab"])

    def test_shared_target_never_merges_distinct_cell_products(self):
        reference = {"candidate_ids": ["drug:tisagenlecleucel", "drug:axicabtagene-ciloleucel"]}
        self.assertEqual(evaluator.canonical_candidate_ids(["tisagenlecleucel", "axicabtagene ciloleucel"], reference),
                         reference["candidate_ids"])

    def test_ambiguous_declared_alias_is_a_reference_error(self):
        reference = {"candidate_ids": ["drug:a", "drug:b"],
                     "candidate_aliases": {"Alias X": "drug:a", "alias-x": "drug:b"}}
        with self.assertRaises(core.ContractError):
            evaluator.canonical_candidate_ids(["alias x"], reference)

    def test_new_study_does_not_create_primary_false_positive(self):
        value = evaluator.open_identity_metrics(["NCT00000001", "NCT00000002"],
                                                 ["NCT00000001"], kind="study")
        self.assertEqual(value["recall"], 1)
        self.assertEqual(value["unjudged_ids"], ["NCT00000002"])
        for field in ("precision", "f1", "ap_at_k"):
            self.assertIsNone(value[field])
        self.assertEqual(value["closed_pool_precision"], .5)

    def test_explicit_closed_world_retains_precision(self):
        value = evaluator.open_identity_metrics(["A", "B"], ["A"], closed_world=True)
        self.assertEqual(value["precision"], .5)
        self.assertEqual(value["unjudged_ids"], [])

    def test_new_candidate_and_trial_block_paired_claim_until_review(self):
        data = test_bundle()
        data["gold"][0]["candidate_ids"] = ["ASSET_A"]
        data["gold"][0]["study_ids"] = ["NCT00000001"]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)/"frozen"
            core.freeze(data, root)
            pack = core.public_pack(root, "development")
            answer = dict(task_id="WEB1", abstained=False, retrieved_sources=[reference()["source_id"]],
                          candidate_ids=["ASSET_A", "NEW_ASSET"],
                          study_ids=["NCT00000001", "NCT00000002"], resources={})
            sub = dict(schema=core.SCHEMA, pack_sha256=pack["pack_sha256"], status="completed",
                       system=dict(name="synthetic-test", version="1", kind="unit-test"), answers=[answer])
            report = evaluator.evaluate(root, "development", sub)
            self.assertTrue(report["gates"]["source_pool_complete"])
            self.assertFalse(report["gates"]["identity_pool_complete"])
            row = report["rows"][0]
            self.assertEqual(row["judgment_status"], "incomplete_identity_pool")
            self.assertEqual(row["studies"]["unjudged_ids"], ["NCT00000002"])
            self.assertEqual(row["candidates"]["unjudged_ids"], ["drug:new-asset"])
            self.assertIsNone(row["retrieval"]["f1"])
            self.assertIsNone(row["retrieval"]["ap_at_k"])
            self.assertIsNone(row["retrieval"]["ndcg"])
            compared = evaluator.compare_reports(report, copy.deepcopy(report))
            self.assertEqual(compared["reason"], "identity_pool_adjudication_pending")


if __name__ == "__main__":
    unittest.main()
