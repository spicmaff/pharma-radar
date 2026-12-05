"""Saved presentation scope and optional clinical-owner policy regressions.

Public saved cards are unchanged fixture inputs. Negative cases are explicitly
synthetic corruptions, not new clinical observations or research executions.
The service tests isolate the binding boundary; existing transport tests cover
record membership, export policy, exact source archives and unchanged files.
"""
from copy import deepcopy
import gzip
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import result_dossier_contract as adapter
from result_dossier_admission import clinical_expected
import result_dossier_service as service


FIXTURES = Path(os.environ.get("RESULTS_DOSSIER_FIXTURES", os.environ.get("RESULT_DOSSIER_FIXTURES", str(
    Path(__file__).parent / "fixtures" / "results_dossier"))))
if (FIXTURES / "inputs").is_dir():
    FIXTURES = FIXTURES / "inputs"
RUN = "7" * 32


def load(name="olaparib-public-replay.json"):
    return json.loads(gzip.decompress((FIXTURES / (name + ".gz")).read_bytes()))


def clinical_rows(view):
    return [r for r in view["results"]
            if r["origin"]["path"].startswith("/clinical_intelligence/")]


def quarantine(view):
    return next(m for m in view["missing"]
                if m["field"] == "clinical_intelligence.typed_result_projection")


def project_for_contract_inspection(card, **kwargs):
    """Numerical projection unit scope, explicitly not candidate admission.

    Real clinical admission is exercised by the guarded HTTP controls. Historical
    CI fixtures here keep their original bytes and receive an archive label.
    """
    if type(card) is dict and clinical_expected(card):
        return adapter.build_archived_saved_projection(card, archive_id="contract-unit-inspection", **kwargs)
    return adapter.build_result_dossier(card, **kwargs)


class ClinicalCutoffProjection(unittest.TestCase):
    def test_real_saved_cards_keep_numeric_scopes_and_input_unchanged(self):
        expected = {"capivasertib-full.json": 24,
                    "olaparib-public-replay.json": 9,
                    "olaparib-ordinary-deep.json": 1270}
        for name, count in expected.items():
            card = load(name)
            original = deepcopy(card)
            view = project_for_contract_inspection(card)
            with self.subTest(name=name):
                self.assertEqual(len(view["results"]), count)
                self.assertEqual(card, original)
                self.assertFalse(any(m.get("projection_status") == "quarantined"
                                     for m in view["missing"]))
                for row in clinical_rows(view):
                    self.assertEqual(row["scope"]["time"]["as_of"], card["clinical_intelligence"]["as_of"])
                    self.assertFalse(row["eligibility"]["decision_eligible"])

    def test_only_mutated_clinical_cutoff_is_quarantined_in_both_real_cases(self):
        for name in ("olaparib-public-replay.json", "olaparib-ordinary-deep.json"):
            original = load(name)
            expected_date = original["clinical_intelligence"]["as_of"]
            for corrupted_date in ("1900-01-01", "2099-12-31"):
                card = deepcopy(original)
                card["clinical_intelligence"]["as_of"] = corrupted_date
                before = deepcopy(card)
                view = project_for_contract_inspection(card)
                with self.subTest(name=name, synthetic_cutoff=corrupted_date):
                    self.assertEqual(clinical_rows(view), [])
                    issue = quarantine(view)
                    self.assertEqual(issue["recorded_as_of"], corrupted_date)
                    self.assertEqual(issue["dossier_as_of"], expected_date)
                    self.assertIn("clinical_contract_scope_mismatch", issue["reason_codes"])
                    self.assertEqual(view["scope"]["time"]["as_of"], expected_date)
                    counts = view["metadata"]["projection_counts"]
                    self.assertEqual(counts["clinical_claim_records"], len(card["clinical_intelligence"]["claims"]))
                    self.assertEqual(counts["clinical_calculation_records"], len(card["clinical_intelligence"]["calculations"]))
                    self.assertEqual(card, before)
                    self.assertTrue(all(not r["eligibility"]["decision_eligible"] for r in view["results"]))

    def test_missing_or_malformed_clinical_cutoff_does_not_remove_other_sections(self):
        original = load()
        reference = project_for_contract_inspection(original)
        other_paths = [r["origin"]["path"] for r in reference["results"]
                       if not r["origin"]["path"].startswith("/clinical_intelligence/")]
        for value in (None, "", "2012-04", "not-a-date", 20120401):
            card = deepcopy(original)
            card["clinical_intelligence"]["as_of"] = value
            view = project_for_contract_inspection(card)
            with self.subTest(synthetic_cutoff=value):
                self.assertEqual(clinical_rows(view), [])
                self.assertIn("clinical_cutoff_missing_or_invalid", quarantine(view)["reason_codes"])
                self.assertEqual([r["origin"]["path"] for r in view["results"]], other_paths)
        card = deepcopy(original)
        del card["clinical_intelligence"]["as_of"]
        self.assertIn("clinical_cutoff_missing_or_invalid", quarantine(project_for_contract_inspection(card))["reason_codes"])

    def test_authoritative_cutoff_fallback_and_precedence_match_runtime(self):
        original = load()
        expected_date = original["clinical_intelligence"]["as_of"]
        for authority in ("evidence", "query", "economics"):
            card = deepcopy(original)
            card.setdefault("economics", {})["as_of"] = expected_date
            card.setdefault("quantitative_analysis", {})["as_of"] = "2099-12-31"
            if authority == "evidence":
                card["research_scope"]["query"]["end"] = "2000-01-01"
                card["economics"]["as_of"] = "2001-01-01"
            else:
                card["evidence"].pop("as_of", None)
                if authority == "query":
                    card["economics"]["as_of"] = "2001-01-01"
                else:
                    card["research_scope"]["query"].pop("end", None)
            view = project_for_contract_inspection(card)
            with self.subTest(authority=authority):
                self.assertTrue(clinical_rows(view))
                self.assertEqual(view["scope"]["time"]["as_of"], expected_date)
                self.assertTrue(all(r["scope"]["time"]["as_of"] == expected_date for r in clinical_rows(view)))

    def test_derived_quantitative_date_cannot_establish_clinical_binding(self):
        card = load()
        original_date = card["clinical_intelligence"]["as_of"]
        card["evidence"].pop("as_of", None)
        card["research_scope"]["query"].pop("end", None)
        card.setdefault("economics", {}).pop("as_of", None)
        card.setdefault("quantitative_analysis", {})["as_of"] = original_date
        view = project_for_contract_inspection(card)
        self.assertEqual(view["scope"]["time"]["as_of"], original_date)
        self.assertEqual(clinical_rows(view), [])
        self.assertIn("dossier_cutoff_missing_or_invalid", quarantine(view)["reason_codes"])
        card["quantitative_analysis"].pop("as_of")
        view = project_for_contract_inspection(card)
        self.assertIsNone(view["scope"]["time"]["as_of"])
        self.assertEqual(clinical_rows(view), [])


class SavedClinicalBindingPolicy(unittest.TestCase):
    def binding_policy(self, saved, owner):
        # This is solely the pure typed-binding compatibility policy. It is not
        # sufficient candidate admission; actual common verification is tested
        # in test_result_dossier_admission and the real guarded HTTP suite.
        with patch.object(service, "import_module", return_value=owner):
            return service._clinical_binding_status(saved["raw_card"])

    def saved(self):
        raw = load()
        return {"id": RUN, "raw_card": raw, "card": deepcopy(raw),
                "record_sha256": {"card": hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()}}

    def test_legacy_public_fixture_is_explicitly_saved_trace_only(self):
        saved = self.saved()
        policy = self.binding_policy(saved, SimpleNamespace())
        self.assertEqual(policy["status"], "legacy_saved_trace_only")
        self.assertFalse(policy["binding_checked"])
        self.assertFalse(policy["scientific_recalculation"])

    def test_absent_clinical_block_needs_no_owner_import(self):
        with patch.object(service, "import_module", side_effect=AssertionError("No clinical module needed")):
            self.assertEqual(service._clinical_binding_status({})["status"], "not_applicable")

    def test_typed_binding_cannot_fall_back_to_legacy_when_validator_absent(self):
        for binding in (None, {}, {"schema": "clinical-dossier-binding/1"}):
            saved = self.saved()
            saved["raw_card"]["clinical_intelligence"]["dossier_binding"] = binding
            with self.subTest(binding=binding), self.assertRaisesRegex(ValueError, "clinical_dossier_binding_unsupported"):
                self.binding_policy(saved, SimpleNamespace())

    def test_valid_owner_policy_checks_original_saved_context_without_recalculation(self):
        saved = self.saved()
        original = deepcopy(saved["raw_card"])
        # Deliberately different presentation-only context: the owner must see
        # the integrity-checked raw record, not enriched/resealed display data.
        saved["card"]["identity_evidence"] = {"synthetic_presentation_enrichment": True}
        verdict = dict(valid=True, errors=[], requires_rebuild=False, append_only_extension=False)
        validator = Mock(return_value=verdict)
        owner = SimpleNamespace(validate_dossier_binding=validator,
                                validate_contract=Mock(side_effect=AssertionError("No recalculation")),
                                clinical_status=Mock(side_effect=AssertionError("No scientific_status replay")))
        policy = self.binding_policy(saved, owner)
        validator.assert_called_once_with(saved["raw_card"]["clinical_intelligence"], saved["raw_card"], allow_append=False)
        self.assertIs(validator.call_args.args[1], saved["raw_card"])
        self.assertEqual(saved["raw_card"], original)
        owner.validate_contract.assert_not_called()
        owner.clinical_status.assert_not_called()
        self.assertEqual(policy["status"], "validated_saved_context")

    def test_invalid_incomplete_or_conflicting_binding_verdicts_are_rejected(self):
        verdicts = [None, [], {}, True, {"valid": True},
                    dict(valid=False, errors=["clinical_dossier_context_changed"], requires_rebuild=True),
                    dict(valid=True, errors=[], requires_rebuild=False),
                    dict(valid=True, errors=None, requires_rebuild=False, append_only_extension=False),
                    dict(valid=True, errors=["contradiction"], requires_rebuild=False, append_only_extension=False),
                    dict(valid=True, errors=[], requires_rebuild=True, append_only_extension=False),
                    dict(valid=True, errors=[], requires_rebuild=False, append_only_extension=True),
                    dict(valid=1, errors=[], requires_rebuild=False, append_only_extension=False)]
        for verdict in verdicts:
            with self.subTest(verdict=verdict), \
                 self.assertRaisesRegex(ValueError, "clinical_dossier_binding_rejected"):
                self.binding_policy(self.saved(), SimpleNamespace(validate_dossier_binding=Mock(return_value=verdict)))

    def test_owner_error_is_fail_closed_and_never_uses_legacy(self):
        with self.assertRaisesRegex(ValueError, "clinical_dossier_binding_validation_failed"):
            self.binding_policy(self.saved(), SimpleNamespace(validate_dossier_binding=Mock(side_effect=RuntimeError("fixture failure"))))
        for invalid in (None, "not callable", False):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "clinical_dossier_binding_validator_invalid"):
                self.binding_policy(self.saved(), SimpleNamespace(validate_dossier_binding=invalid))

    def test_missing_owner_is_legacy_but_broken_dependency_is_not(self):
        raw = self.saved()["raw_card"]
        with patch.object(service, "import_module", side_effect=ModuleNotFoundError("missing", name="clinical_intelligence")):
            self.assertEqual(service._clinical_binding_status(raw)["status"], "legacy_saved_trace_only")
        with patch.object(service, "import_module", side_effect=ModuleNotFoundError("missing dependency", name="clinical_statistics")), \
             self.assertRaisesRegex(ValueError, "clinical_dossier_binding_validator_unavailable"):
            service._clinical_binding_status(raw)

    def test_present_malformed_clinical_block_is_not_not_applicable(self):
        for block in (None, [], {}, "stripped"):
            with self.subTest(block=block), self.assertRaisesRegex(ValueError, "clinical_dossier_contract_malformed"):
                service._clinical_binding_status({"clinical_intelligence": block})


if __name__ == "__main__":
    unittest.main()
