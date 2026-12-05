"""Engineering admission-boundary tests, not scientific acceptance results.

Controlled verifier responses test ordering and grant handling only. Real
common-verifier public controls belong to the separate guarded HTTP suite.
Historical projection of exact public bytes is explicitly unverified archive.
"""
from copy import deepcopy
import gzip
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import result_dossier_admission as admission
import result_dossier_contract as contract
import result_dossier_service as service


def engineering_card():
    return dict(key="8" * 18, name="Engineering boundary fixture, no clinical findings",
                evidence={"as_of": "2020-01-01"}, clinical=[],
                clinical_intelligence=dict(schema="clinical-intelligence/1", asset="8" * 18,
                    as_of="2020-01-01", claims=[], calculations=[]),
                action_guide={"label": "must not leak before admission"},
                quantitative_analysis={"as_of": "2020-01-01"})


class AdmissionBoundary(unittest.TestCase):
    def issue(self, card, *, cached=False, verdict=None):
        verifier = Mock(return_value=(dict(valid=True, errors=[], recomputed=True)
                                     if verdict is None else verdict, cached))
        modules = {"clinical_intelligence": SimpleNamespace(),
                   "science_runtime": SimpleNamespace(verify_clinical=verifier,
                       method_manifest=lambda: {"engineering-verifier-stub.py": "f" * 64})}
        with patch.object(admission, "import_module", side_effect=lambda name: modules[name]):
            context = admission.verify_saved_clinical(card)
        return context, verifier

    def test_candidate_with_clinical_block_needs_opaque_admission_before_any_projection(self):
        for forged in (None, {}, {"valid": True}, {"status": "verified_saved_calculations"}):
            with self.subTest(forged=forged), patch.object(contract, "_Builder") as builder, \
                 self.assertRaisesRegex(ValueError, "verified_clinical_context_required"):
                contract.build_result_dossier(engineering_card(), admission=forged)
            builder.assert_not_called()

    def test_stripped_clinical_trace_is_not_legacy_absence(self):
        node = {"nodes": [{"id": "clinical_intelligence", "hash": "a" * 64}]}
        for card in ({"trace": node}, {"research_trace": node},
                     {"evidence": {"research_trace_binding": node}}):
            with self.subTest(card=card), self.assertRaisesRegex(ValueError, "clinical_contract_missing_or_malformed"):
                admission.verify_saved_clinical(card)
            with self.assertRaisesRegex(ValueError, "verified_clinical_context_required"):
                contract.build_result_dossier(card)

    def test_malformed_and_standalone_clinical_blocks_fail_before_common_verifier(self):
        for bad in (None, {}, [], "invalid"):
            with patch.object(admission, "import_module") as importer, self.assertRaises(ValueError):
                admission.verify_saved_clinical(dict(clinical_intelligence=bad))
            importer.assert_not_called()
        card = engineering_card()
        card["clinical_intelligence"]["assessments"] = {"extraction_mode": "frozen_publication_benchmark"}
        with patch.object(admission, "import_module") as importer, \
             self.assertRaisesRegex(ValueError, "standalone_benchmark_not_dossier"):
            admission.verify_saved_clinical(card)
        importer.assert_not_called()

    def test_no_contract_and_no_trace_has_explicit_legacy_policy_without_verifier(self):
        with patch.object(admission, "import_module", side_effect=AssertionError("No verifier needed")):
            context = admission.verify_saved_clinical({"key": "legacy"})
            view = contract.build_result_dossier({"key": "legacy"}, admission=context)
        report = view["metadata"]["clinical_admission"]
        self.assertEqual(report["status"], "not_applicable")
        self.assertEqual(report["verification_basis"], "no_clinical_contract_or_trace")
        self.assertFalse(report["saved_calculation_verification"])

    def test_negative_common_verdict_preserves_error_and_never_issues_grant(self):
        for reason in ("calculation_replay_mismatch", "dossier_evidence_changed", "clinical_population_changed"):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.issue(engineering_card(), verdict=dict(valid=False, errors=[reason], recomputed=True))

    def test_malformed_or_structure_only_success_cannot_downgrade_verification(self):
        for result in ({"valid": True}, dict(valid=1, errors=[], recomputed=True),
                       dict(valid=True, errors=["contradiction"], recomputed=True),
                       dict(valid=True, errors=[], recomputed=False)):
            with self.subTest(result=result), self.assertRaises(ValueError):
                self.issue(engineering_card(), verdict=result)

    def test_grant_is_bound_to_exact_input_and_verifier_sees_a_copy(self):
        card = engineering_card()
        before = deepcopy(card)
        context, verifier = self.issue(card)
        verifier.assert_called_once()
        self.assertEqual(verifier.call_args.args[0], card)
        self.assertIsNot(verifier.call_args.args[0], card)
        self.assertEqual(card, before)
        for key in ("name", "evidence", "quantitative_analysis"):
            changed = deepcopy(card); changed[key] = {"engineering_change": True}
            with self.subTest(key=key), patch.object(contract, "_Builder") as builder, \
                 self.assertRaisesRegex(ValueError, "verified_clinical_context_input_changed"):
                contract.build_result_dossier(changed, admission=context)
            builder.assert_not_called()

    def test_stable_projection_and_actual_transport_receipts_distinguish_cache(self):
        card = engineering_card()
        cold, _ = self.issue(card, cached=False)
        warm, _ = self.issue(card, cached=True)
        self.assertEqual(admission.require_admission(card, cold), admission.require_admission(card, warm))
        self.assertTrue(admission.verification_receipt(cold)["replay_executed_this_request"])
        self.assertFalse(admission.verification_receipt(warm)["replay_executed_this_request"])
        self.assertTrue(admission.verification_receipt(warm)["cache_hit"])
        self.assertEqual(contract.build_result_dossier(card, admission=cold),
                         contract.build_result_dossier(card, admission=warm))

    def test_generated_guide_is_separate_from_saved_source_provenance(self):
        card = engineering_card(); card.pop("action_guide")
        context, _ = self.issue(card)
        view = contract.build_result_dossier(card, admission=context, action_guide={"label": "Engineering policy projection"})
        self.assertNotIn("action_guide", card)
        self.assertEqual(view["executive"]["origin"]["type"], "read_only_policy_projection")
        self.assertEqual(view["executive"]["provenance"][0]["input_path"], "/")
        self.assertEqual(view["executive"]["provenance"][0]["projection_method"], "decision_export.action_guide")

    def test_whole_service_stops_before_guide_prepare_or_zip_on_common_rejection(self):
        card = engineering_card(); run = "7" * 32
        records = [({"id": run}, "a"), ({"state": "done", "rows": [{"key": card["key"]}]}, "b"), (card, "c")]
        guide = Mock(side_effect=AssertionError("Recommendation executed before admission"))
        modules = {"store": SimpleNamespace(DATA=Path("/engineering/unused")),
                   "decision_audit": SimpleNamespace(replay=lambda value: value),
                   "decision_export": SimpleNamespace(action_guide=guide)}
        verifier_modules = {"clinical_intelligence": SimpleNamespace(), "science_runtime": SimpleNamespace(
            verify_clinical=lambda value: (dict(valid=False, errors=["dossier_evidence_changed"], recomputed=False), False))}
        for operation in ("view", "archive"):
            with self.subTest(operation=operation), patch.dict("sys.modules", modules), \
                 patch.object(service, "_read_record", side_effect=records), \
                 patch.object(service, "_verify_input_binding", return_value="2020-01-01"), \
                 patch.object(admission, "import_module", side_effect=lambda name: verifier_modules[name]), \
                 patch.object(service, "_prepare") as prepare, patch.object(service, "_zip") as archive, \
                 self.assertRaisesRegex(ValueError, "dossier_evidence_changed"):
                service.dispatch(operation, {"id": run, "key": card["key"]})
            prepare.assert_not_called(); archive.assert_not_called(); guide.assert_not_called()

    def test_exact_public_ordinary_can_only_be_archival_without_admission(self):
        root = Path(os.environ.get("RESULTS_DOSSIER_FIXTURES", str(
            Path(__file__).parent / "fixtures" / "results_dossier")))
        if (root / "inputs").is_dir():
            root = root / "inputs"
        card = json.loads(gzip.decompress((root / "olaparib-ordinary-deep.json.gz").read_bytes()))
        with self.assertRaisesRegex(ValueError, "verified_clinical_context_required"):
            contract.build_result_dossier(card)
        with patch.object(admission, "import_module", side_effect=AssertionError("Archive must stay pure")):
            view = contract.build_archived_saved_projection(card, archive_id="explicit-public-history-audit")
        self.assertEqual(view["view_type"], "archived_demo")
        self.assertIsNone(view["candidate"]["key"])
        self.assertEqual(len(view["results"]), 1270)
        self.assertIsNone(view["executive"]["next"])
        self.assertEqual(view["execution"]["status"], "archived_unverified")
        self.assertEqual(view["metadata"]["clinical_admission"]["status"], "not_verified_historical_projection")
        self.assertTrue(all(not row["eligibility"]["decision_eligible"] for row in view["results"]))


if __name__ == "__main__":
    unittest.main()
