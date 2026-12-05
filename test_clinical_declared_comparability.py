"""Source-bound comparability controls; all fixtures are SYNTHETIC ENGINEERING data."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import clinical_statistics as stats
from quality_check import digest


PAIRED_GATES = dict(
    independent=True, same_endpoint=True, same_population=True,
    estimand_aligned=True, same_timeframe=True, randomized=True,
    same_trial=True, fixed_horizon=True, complete_followup=True,
    exposure_comparable=True)
META_GATES = dict(
    independent_studies=True, same_endpoint=True, same_population=True,
    same_estimand=True, same_comparison=True, same_timeframe=True,
    orientation_aligned=True, transitivity_reviewed=True,
    effect_modifiers_comparable=True, common_effect_assumption=True)
POOLING = ("meta_analysis", "bayesian_meta_analysis", "network_meta_analysis")
PAIRED = ("binary_comparison", "landmark_comparison")


def comparison_contract(operation, second=None, remove=(), different_population=False):
    contract = ci._base("ENGINEERING-COMPARABILITY", "2026-12-04")
    source = dict(
        url="https://example.org/engineering-comparability-fixture",
        date="2026-01-01", public_by="2026-01-01", version="2026-01-01",
        locator="Synthetic comparability control; NOT a clinical publication",
        source_type="engineering_fixture", source_sha256="e" * 64)
    for i in range(2):
        value = dict(
            estimand="treatment_policy", time_origin="randomization",
            intercurrent_strategy="treatment_policy", endpoint="ORR",
            analysis_set="ENGINEERING_SET", timeframe="12 months",
            unit="participants", arm="T" if i == 0 else "C")
        study, scope = "ENGINEERING-TRIAL-1", "candidate" if i == 0 else "comparator"
        if operation == "binary_comparison":
            kind = "endpoint_proportion"
            value.update(events=40 if i == 0 else 20, total=100,
                         event_type="benefit", comparison=deepcopy(PAIRED_GATES))
        elif operation == "landmark_comparison":
            kind = "published_endpoint"
            value.update(endpoint="OS", metric="survival_probability",
                         value=.8 if i == 0 else .6, timepoint_months=12,
                         unit="proportion", comparison=deepcopy(PAIRED_GATES))
        else:
            kind = "network_contrast" if operation == "network_meta_analysis" else "study_effect_estimate"
            study, scope = "ENGINEERING-TRIAL-" + str(i + 1), "candidate"
            value.update(study_id=study, metric="logHR", endpoint="OS",
                         unit="dimensionless", effect=-.2 if i == 0 else -.5,
                         standard_error=.1, treatment="B" if i == 0 else "C",
                         comparator="A")
        for key in remove:
            value.pop(key, None)
        if i == 1:
            value.update(deepcopy(second or {}))
        population = "SYNTHETIC test cohort; no clinical evidence"
        if i == 1 and different_population:
            population = "Another literal description of the synthetic study population"
        contract["claims"].append(ci._claim(contract["asset"], dict(
            kind=kind, scope=scope, study=study, population=population,
            value=value, source=source)))
    if operation == "binary_comparison":
        parameters = dict(event_type="benefit", comparison=deepcopy(PAIRED_GATES))
    elif operation == "landmark_comparison":
        parameters = dict(time_horizon="12 months", comparison=deepcopy(PAIRED_GATES))
    else:
        parameters = dict(comparability=deepcopy(META_GATES))
        if operation == "meta_analysis":
            parameters["method"] = "fixed"
    return ci._finish(contract), parameters


class DeclaredComparability(unittest.TestCase):
    def request(self, operation, second=None, remove=(), different_population=False):
        contract, parameters = comparison_contract(
            operation, second, remove, different_population)
        original, params = deepcopy(contract), deepcopy(parameters)
        result = ci.calculate_request(
            contract, operation, [c["id"] for c in contract["claims"]], parameters)
        self.assertEqual(contract, original)
        self.assertEqual(parameters, params)
        self.assertEqual(result["claims"], original["claims"])
        self.assertTrue(ci.validate_contract(result, recompute=True)["valid"])
        return result

    def assertConflict(self, operation, second, expected_paths):
        out = self.request(operation, second)
        calculation = out["calculations"][-1]
        result = calculation["result"]
        self.assertEqual(calculation["status"], "abstained")
        self.assertFalse(calculation["number_needed_authorized"])
        self.assertEqual(result["estimates"], {})
        self.assertIn("source_comparability_conflict", result["reason_codes"])
        actual = {tuple(c["input_path"]) for c in result["conflicting_input_fields"]}
        self.assertEqual(actual, {("value",) + tuple(p) for p in expected_paths})
        ids = [c["id"] for c in out["claims"]]
        for conflict in result["conflicting_input_fields"]:
            self.assertEqual(conflict["input_claim_ids"], ids)

    def test_paired_literal_conflicts_override_true_flags(self):
        for operation in PAIRED:
            for field, second in (
                    ("estimand", "while_on_treatment"),
                    ("time_origin", "first_treatment"),
                    ("intercurrent_strategy", "hypothetical"),
                    ("unit", "incompatible_unit")):
                with self.subTest(operation=operation, field=field):
                    self.assertConflict(operation, {field: second}, [(field,)])

    def test_multiple_conflicts_are_addressable_and_no_nnt_authorized(self):
        self.assertConflict("binary_comparison",
            {"estimand": "while_on_treatment", "unit": "events"},
            [("estimand",), ("unit",)])

    def test_matching_labels_preserve_existing_conditional_calculation(self):
        for operation in PAIRED:
            with self.subTest(operation=operation):
                out = self.request(operation)
                self.assertEqual(out["calculations"][-1]["status"], "calculated")
                self.assertNotIn("conflicting_input_fields",
                                 out["calculations"][-1]["result"])
                self.assertFalse(out["calculations"][-1]["benefit_established"])

    def test_unknown_labels_do_not_become_explicit_conflicts_or_new_evidence(self):
        for operation in PAIRED:
            for unknown in (None, "", "unknown", "not_reported", "N/A", False):
                with self.subTest(operation=operation, unknown=unknown):
                    out = self.request(operation, dict(
                        estimand=unknown, time_origin=unknown,
                        intercurrent_strategy=unknown, unit=unknown))
                    self.assertEqual(out["calculations"][-1]["status"], "calculated")
                    self.assertFalse(out["calculations"][-1]["benefit_established"])
        out = self.request("binary_comparison",
            remove=("estimand", "time_origin", "intercurrent_strategy", "unit"))
        self.assertEqual(out["calculations"][-1]["status"], "calculated")

    def test_unit_case_is_not_normalized_into_false_equivalence(self):
        contract, parameters = comparison_contract("binary_comparison")
        rows = deepcopy(contract["claims"])
        rows[0]["value"]["unit"], rows[1]["value"]["unit"] = "mM", "MM"
        contract["claims"] = [ci._claim(contract["asset"], c) for c in rows]
        contract = ci._finish(contract)
        out = ci.calculate_request(contract, "binary_comparison",
            [c["id"] for c in contract["claims"]], parameters)
        self.assertEqual(out["calculations"][-1]["status"], "abstained")
        self.assertIn("source_comparability_conflict",
                      out["calculations"][-1]["result"]["reason_codes"])

    def test_whitespace_normalization_does_not_change_source_claims(self):
        out = self.request("binary_comparison", {"estimand": "  treatment_policy  "})
        self.assertEqual(out["calculations"][-1]["status"], "calculated")
        self.assertEqual(out["claims"][1]["value"]["estimand"], "  treatment_policy  ")

    def test_nested_known_conflict_is_auditable_but_missing_leaf_is_unknown(self):
        contract, parameters = comparison_contract("binary_comparison")
        rows = deepcopy(contract["claims"])
        rows[0]["value"]["estimand"] = {"strategy": "treatment_policy", "target": None}
        rows[1]["value"]["estimand"] = {"strategy": "hypothetical"}
        contract["claims"] = [ci._claim(contract["asset"], c) for c in rows]
        contract = ci._finish(contract)
        out = ci.calculate_request(contract, "binary_comparison",
            [c["id"] for c in contract["claims"]], parameters)
        result = out["calculations"][-1]["result"]
        self.assertEqual(result["status"], "abstained")
        self.assertEqual(result["conflicting_input_fields"][0]["input_path"],
                         ["value", "estimand", "strategy"])
        rows[1]["value"]["estimand"] = {"strategy": "treatment_policy", "target": "known"}
        contract["claims"] = [ci._claim(contract["asset"], c) for c in rows]
        contract["calculations"] = []
        contract = ci._finish(contract)
        out = ci.calculate_request(contract, "binary_comparison",
            [c["id"] for c in contract["claims"]], parameters)
        self.assertEqual(out["calculations"][-1]["status"], "calculated")

    def test_pooling_conflicts_stop_all_three_dispatches_before_numerics(self):
        for operation in POOLING:
            for field, second in (
                    ("endpoint", "PFS"), ("estimand", "while_on_treatment"),
                    ("time_origin", "first_treatment"),
                    ("intercurrent_strategy", "hypothetical"),
                    ("timeframe", "24 months"), ("unit", "incompatible_unit")):
                with self.subTest(operation=operation, field=field):
                    with patch.object(stats, operation,
                            side_effect=AssertionError("Must reject before statistical model")):
                        self.assertConflict(operation, {field: second}, [(field,)])

    def test_md_units_require_explicit_harmonization_without_auto_conversion(self):
        contract, parameters = comparison_contract('meta_analysis')
        rows = deepcopy(contract['claims'])
        for row, unit in zip(rows, ('mg', 'microgram')):
            row['value'].update(metric='MD', unit=unit)
        contract['claims'] = [ci._claim(contract['asset'], c) for c in rows]
        contract = ci._finish(contract)
        original = deepcopy(contract)
        with patch.object(stats, 'meta_analysis',
                side_effect=AssertionError('Incompatible MD units must not reach pooling')):
            out = ci.calculate_request(contract, 'meta_analysis',
                [c['id'] for c in contract['claims']], parameters)
        self.assertEqual(contract, original)
        self.assertEqual(out['claims'], original['claims'])
        result = out['calculations'][-1]['result']
        self.assertEqual(result['status'], 'abstained')
        self.assertIn('source_comparability_conflict', result['reason_codes'])
        self.assertEqual(result['conflicting_input_fields'][0]['input_path'], ['value', 'unit'])

    def test_missing_pooling_metadata_and_raw_population_strings_not_harmonized(self):
        # Dispatch seam only: these sentinels do not validate model assumptions.
        for operation in POOLING:
            for remove in ((), ("endpoint", "estimand", "time_origin",
                                "intercurrent_strategy", "timeframe", "unit")):
                with self.subTest(operation=operation, remove=remove):
                    sentinel = dict(schema="clinical-statistics/1", status="calculated",
                        method_id=operation, estimates={}, reason_codes=[],
                        limitations=["ENGINEERING DISPATCH SENTINEL; no numerical evidence"])
                    with patch.object(stats, operation, return_value=sentinel) as called:
                        out = self.request(operation, remove=remove, different_population=True)
                        self.assertTrue(called.called)
                        self.assertEqual(out["calculations"][-1]["status"], "calculated")
                        self.assertFalse(out["calculations"][-1]["benefit_established"])

    def test_rehashed_old_contradictory_calculation_fails_replay(self):
        contract, parameters = comparison_contract(
            "binary_comparison", {"time_origin": "first_treatment"})
        out = ci.calculate_request(contract, "binary_comparison",
            [c["id"] for c in contract["claims"]], parameters)
        row = out["calculations"][-1]
        row.update(status="calculated",
                   result=stats.binary_comparison(40,100,20,100,**parameters),
                   number_needed_authorized=True)
        row["id"] = digest([out["asset"], {k: v for k, v in row.items() if k != "id"}])
        out["contract_hash"] = digest(ci._content(out))
        self.assertTrue(ci.validate_contract(out)["valid"])
        validation = ci.validate_contract(out, recompute=True)
        self.assertFalse(validation["valid"])
        self.assertIn("calculation_replay_mismatch", validation["errors"])


if __name__ == "__main__":
    unittest.main()
