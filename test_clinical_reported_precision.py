"""Source-bound reported-CI tests. All fixtures are ENGINEERING SYNTHETIC data."""
from copy import deepcopy
import math
from statistics import NormalDist
import unittest

import clinical_intelligence as ci
import clinical_statistics as stats
from quality_check import digest


def precision_contract(overrides=None, removed=()):
    value = dict(
        measure="HR", estimate=1.0, ci_low=0.8, ci_high=1.25,
        ci_pct=95, interval_valid=True, endpoint="ENGINEERING_ENDPOINT",
        analysis_set="ENGINEERING_SET", timeframe="ENGINEERING_WINDOW",
        orientation="not_verified", method="published Cox model")
    value.update(overrides or {})
    for key in removed:
        value.pop(key, None)
    source = dict(
        url="https://example.org/engineering-ci-fixture",
        date="2026-01-01", public_by="2026-01-01", version="2026-01-01",
        locator="Synthetic precision control; NOT a clinical publication",
        source_type="engineering_fixture", source_sha256="e" * 64)
    contract = ci._base("ENGINEERING-CI-PRECISION", "2026-12-04")
    contract["claims"] = [ci._claim(contract["asset"], dict(
        kind="contrast", scope="candidate", study="ENGINEERING-CI-1",
        population="SYNTHETIC precision control; no clinical evidence",
        value=value, source=source))]
    return ci._finish(contract)


class SourceBoundReportedPrecision(unittest.TestCase):
    def request(self, contract, **parameters):
        requested = dict(metric="HR", **parameters)
        original = deepcopy(contract)
        parameter_copy = deepcopy(requested)
        out = ci.calculate_request(
            contract, "published_ratio", [contract["claims"][0]["id"]], requested)
        self.assertEqual(contract, original)
        self.assertEqual(requested, parameter_copy)
        self.assertEqual(out["claims"], original["claims"])
        self.assertTrue(ci.validate_contract(out, recompute=True)["valid"])
        return out["calculations"][-1]["result"]

    def test_matching_reported_interval_preserves_bounds_without_se(self):
        out = self.request(precision_contract(), ci_level=.95)
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["estimates"]["ratio"]["ci"], [.8, 1.25])
        self.assertEqual(out["estimates"]["ratio"]["ci_level"], .95)
        self.assertIsNone(out["standard_error"])
        self.assertIn("ci_construction_unknown", out["reason_codes"])

    def test_omitted_level_inherits_source_not_calculator_default(self):
        out = self.request(precision_contract({"ci_pct": 99}))
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["estimates"]["ratio"]["ci_level"], .99)
        self.assertEqual(out["estimates"]["ratio"]["ci"], [.8, 1.25])
        self.assertIsNone(out["standard_error"])

    def test_fractional_string_source_confidence_is_preserved(self):
        out = self.request(precision_contract({"ci_pct": "99.5"}), ci_level=.995)
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["estimates"]["ratio"]["ci_level"], .995)

    def test_request_cannot_relabel_source_level(self):
        for requested in (.9, .99, True, None, "0.95"):
            with self.subTest(requested=requested):
                out = self.request(precision_contract(), ci_level=requested)
                self.assertEqual(out["status"], "abstained")
                self.assertIn("reported_ci_level_mismatch", out["reason_codes"])
                self.assertEqual(out["estimates"], {})

    def test_unknown_invalid_source_confidence_has_no_95_default(self):
        for declared in (None, "unknown", "NaN", "inf", "", True, 0, 100, -1, 101):
            with self.subTest(declared=declared):
                out = self.request(precision_contract({"ci_pct": declared}))
                self.assertEqual(out["status"], "abstained")
                self.assertIn("reported_ci_level_missing_or_invalid", out["reason_codes"])
        out = self.request(precision_contract(removed=("ci_pct",)), ci_level=.95)
        self.assertEqual(out["status"], "abstained")
        self.assertIn("reported_ci_level_missing_or_invalid", out["reason_codes"])

    def test_requested_wald_does_not_establish_unknown_source_method(self):
        for declared in (None, "unknown", "reported", "profile_likelihood",
                         "published Cox model", ""):
            with self.subTest(declared=declared):
                out = self.request(precision_contract({"ci_method": declared}),
                                   ci_level=.95, ci_method="log_wald")
                self.assertEqual(out["status"], "abstained")
                self.assertIn("reported_ci_method_not_source_verified", out["reason_codes"])
                self.assertEqual(out["estimates"], {})
        out = self.request(precision_contract(), ci_level=.95, ci_method="log_wald")
        self.assertEqual(out["status"], "abstained")
        self.assertIn("reported_ci_method_not_source_verified", out["reason_codes"])

    def test_declared_other_method_can_preserve_reported_interval(self):
        out = self.request(precision_contract({"ci_method": "profile_likelihood"}),
                           ci_level=.95, ci_method="reported")
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["estimates"]["ratio"]["ci"], [.8, 1.25])
        self.assertIsNone(out["standard_error"])

    def test_source_wald_and_matching_level_allow_conditional_se(self):
        for source_pct in (95, 99):
            with self.subTest(source_pct=source_pct):
                out = self.request(precision_contract(
                    {"ci_method": "log_wald", "ci_pct": source_pct}),
                    ci_level=source_pct / 100, ci_method="log_wald")
                self.assertEqual(out["status"], "calculated")
                expected = (math.log(1.25) - math.log(.8)) / (
                    2 * NormalDist().inv_cdf((1 + source_pct / 100) / 2))
                self.assertAlmostEqual(out["standard_error"], expected, places=14)
                self.assertEqual(out["se_basis"], "reconstructed_from_declared_log_Wald_CI")

    def test_source_wald_does_not_auto_enable_reconstruction(self):
        out = self.request(precision_contract({"ci_method": "log_wald"}))
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["estimates"]["ratio"]["method"], "reported")
        self.assertIsNone(out["standard_error"])

    def test_declared_wald_still_requires_log_symmetry(self):
        out = self.request(precision_contract({
            "estimate": .5, "ci_low": .1, "ci_high": .6, "ci_method": "log_wald"}),
            ci_level=.95, ci_method="log_wald")
        self.assertEqual(out["status"], "calculated")
        self.assertIsNone(out["standard_error"])
        self.assertIn("non_log_symmetric_interval", out["reason_codes"])

    def test_unsupported_requested_method_remains_unsupported(self):
        out = self.request(precision_contract(), ci_level=.95,
                           ci_method="profile_likelihood")
        self.assertEqual(out["status"], "abstained")
        self.assertIn("unsupported_ci_method", out["reason_codes"])

    def test_automatic_observations_keep_original_source_precision(self):
        for source_pct in (95, 99, "99.5"):
            with self.subTest(source_pct=source_pct):
                contract = precision_contract({"ci_pct": source_pct})
                original_claims = deepcopy(contract["claims"])
                ci._compute_observations(contract)
                contract = ci._finish(contract)
                self.assertEqual(contract["claims"], original_claims)
                self.assertTrue(ci.validate_contract(contract, recompute=True)["valid"])
                result = contract["calculations"][-1]["result"]
                self.assertEqual(result["status"], "calculated")
                self.assertEqual(result["estimates"]["ratio"]["ci_level"],
                                 float(source_pct) / 100)
                self.assertIsNone(result["standard_error"])

    def test_fully_rehashed_old_precision_override_fails_semantic_replay(self):
        original = precision_contract()
        for bad_parameters in (
                {"metric": "HR", "ci_level": .99},
                {"metric": "HR", "ci_level": .95, "ci_method": "log_wald"}):
            with self.subTest(parameters=bad_parameters):
                out = ci.calculate_request(
                    original, "published_ratio", [original["claims"][0]["id"]],
                    {"metric": "HR", "ci_level": .95})
                row = out["calculations"][-1]
                row["parameters"] = bad_parameters
                row["result"] = stats.published_ratio(1., .8, 1.25, **bad_parameters)
                row["id"] = digest([out["asset"], {k: v for k, v in row.items() if k != "id"}])
                out["contract_hash"] = digest(ci._content(out))
                self.assertTrue(ci.validate_contract(out)["valid"])
                validation = ci.validate_contract(out, recompute=True)
                self.assertFalse(validation["valid"])
                self.assertIn("calculation_replay_mismatch", validation["errors"])


if __name__ == "__main__":
    unittest.main()
