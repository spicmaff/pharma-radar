"""Numerical/contract tests. Artificial data below are NOT clinical evidence."""
import json
import math
import unittest
from unittest.mock import patch

import clinical_statistics as cs

BINARY_GATES = dict(independent=True, same_endpoint=True, same_population=True,
                    estimand_aligned=True, same_timeframe=True, randomized=True,
                    same_trial=True, fixed_horizon=True, complete_followup=True,
                    exposure_comparable=True)
META_GATES = dict(independent_studies=True, same_endpoint=True, same_population=True,
                  same_estimand=True, same_comparison=True, same_timeframe=True,
                  orientation_aligned=True)
SURVIVAL_GATES = dict(independent_censoring=True, common_time_origin=True,
                      independent_observations=True, event_codes_complete=True)
NETWORK_GATES = dict(META_GATES, transitivity_reviewed=True,
                     effect_modifiers_comparable=True, common_effect_assumption=True)


def studies(values=(.2, .5, .8), se=.1):
    return [dict(study_id="artificial_"+str(i), effect=x, standard_error=se,
                 metric="logHR") for i, x in enumerate(values)]


class BinaryTests(unittest.TestCase):
    def assertFiniteJSON(self, value):
        json.dumps(value, allow_nan=False)

    def test_wilson_matches_scipy_grid(self):
        try:
            from scipy.stats import binomtest
        except ImportError:
            self.skipTest("Independent SciPy verification requires optional dependency")
        for n in (1, 2, 5, 20, 100):
            for x in range(n+1):
                out = cs.binary_single(x, n)["estimates"]["proportion"]
                ref = binomtest(x, n).proportion_ci(method="wilson")
                self.assertAlmostEqual(out["ci"][0], ref.low, places=12)
                self.assertAlmostEqual(out["ci"][1], ref.high, places=12)

    def test_exact_zero_events_is_not_zero_risk_upper_bound(self):
        result = cs.binary_single(0, 20)
        if result["estimates"]["exact_proportion"]["status"] == "abstained":
            self.skipTest("SciPy unavailable")
        self.assertAlmostEqual(result["estimates"]["exact_proportion"]["ci"][1],
                               1-.025**(1/20), places=11)
        self.assertGreater(result["estimates"]["proportion"]["ci"][1], 0)

    def test_uniform_beta_posterior_closed_form(self):
        result = cs.binary_single(3, 10, prior={"alpha":1, "beta":1, "threshold":.5})
        if result.get("posterior", {}).get("status") == "abstained":
            self.skipTest("SciPy unavailable")
        self.assertEqual(result["posterior"]["alpha"], 4)
        self.assertEqual(result["posterior"]["beta"], 8)
        self.assertAlmostEqual(result["posterior"]["mean"], 1/3)
        self.assertEqual(result["posterior"]["interval_type"], "credible_interval")
        self.assertLess(result["posterior"]["probability_above_threshold"], .5)

    def test_invalid_counts_never_coerced(self):
        for x, n in [(True,10),(1.2,10),(2,1),(-1,4),(1,0),(1,float("inf"))]:
            self.assertEqual(cs.binary_single(x,n)["status"], "abstained")

    def test_newcombe_difference_is_antisymmetric(self):
        a = cs.binary_comparison(40,100,20,100,comparison=BINARY_GATES)
        b = cs.binary_comparison(20,100,40,100,comparison=BINARY_GATES)
        x, y = a["estimates"]["risk_difference"], b["estimates"]["risk_difference"]
        self.assertAlmostEqual(x["value"], .2)
        self.assertAlmostEqual(x["ci"][0], -y["ci"][1])
        self.assertAlmostEqual(x["ci"][1], -y["ci"][0])
        self.assertAlmostEqual(a["estimates"]["risk_ratio"]["value"], 2)
        self.assertAlmostEqual(a["estimates"]["odds_ratio"]["value"], 8/3)

    def test_nnt_orientation_and_harm(self):
        a = cs.binary_comparison(40,100,20,100,comparison=BINARY_GATES)
        h = cs.binary_comparison(40,100,20,100,event_type="harm",comparison=BINARY_GATES)
        self.assertAlmostEqual(a["estimates"]["number_needed"]["value"], 5)
        self.assertEqual(a["estimates"]["number_needed"]["kind"], "NNTB")
        self.assertEqual(h["estimates"]["number_needed"]["kind"], "NNTH")

    def test_nnt_ci_crossing_null_has_two_unbounded_branches(self):
        result = cs.binary_comparison(11,100,10,100,comparison=BINARY_GATES)
        nnt = result["estimates"]["number_needed"]
        self.assertEqual({x["kind"] for x in nnt["ci_branches"]}, {"NNTB","NNTH"})
        self.assertTrue(all(x["upper"] is None for x in nnt["ci_branches"]))
        self.assertFiniteJSON(result)

    def test_no_arbitrary_zero_cell_correction(self):
        result = cs.binary_comparison(0,10,2,10,comparison=BINARY_GATES)
        rr = result["estimates"]["risk_ratio"]
        self.assertEqual(rr["value"], 0)
        self.assertIsNone(rr["ci"])
        self.assertIn("zero_cell", rr["reason_codes"])
        self.assertFiniteJSON(result)

    def test_differing_followup_only_explicit_descriptive(self):
        gates = dict(BINARY_GATES, same_timeframe=False, complete_followup=False)
        self.assertEqual(cs.binary_comparison(10,100,20,100,comparison=gates)["status"],
                         "abstained")
        result = cs.binary_comparison(10,100,20,100,comparison=gates,allow_descriptive=True)
        self.assertEqual(result["interpretation"], "descriptive_observed_proportions")
        self.assertEqual(result["estimates"]["number_needed"]["status"], "abstained")

    def test_unknown_comparability_abstains(self):
        self.assertEqual(cs.binary_comparison(10,100,20,100,comparison={})["status"],
                         "abstained")

    def test_post_randomization_or_unfixed_window_blocks_nnt(self):
        gates = dict(BINARY_GATES, fixed_horizon=False)
        result = cs.binary_comparison(10,100,20,100,comparison=gates)
        self.assertEqual(result["estimates"]["number_needed"]["status"], "abstained")

    def test_safety_nnh_requires_exposure_or_fixed_calendar_estimand(self):
        gates=dict(BINARY_GATES,exposure_comparable=False)
        out=cs.binary_comparison(40,100,20,100,event_type="harm",comparison=gates)
        self.assertEqual(out["estimates"]["number_needed"]["status"],"abstained")
        self.assertEqual(out["interpretation"],"descriptive_observed_proportions")
        gates["safety_estimand"]="treatment_policy_fixed_horizon"
        out=cs.binary_comparison(40,100,20,100,event_type="harm",comparison=gates)
        self.assertEqual(out["estimates"]["number_needed"]["kind"],"NNTH")

    def test_scipy_unavailable_does_not_change_wilson(self):
        baseline = cs.binary_single(3,10)["estimates"]["proportion"]
        with patch.object(cs, "_scipy", return_value=None):
            result = cs.binary_single(3,10,prior={"alpha":1,"beta":1})
        self.assertEqual(result["estimates"]["proportion"], baseline)
        self.assertEqual(result["estimates"]["exact_proportion"]["status"], "abstained")
        self.assertEqual(result["posterior"]["status"], "abstained")


class PublishedTests(unittest.TestCase):
    def test_published_hr_requires_known_ci_method_for_se(self):
        result = cs.published_ratio(.5,.4,.625,metric="HR")
        self.assertEqual(result["estimates"]["ratio"]["value"], .5)
        self.assertIsNone(result["standard_error"])
        known = cs.published_ratio(.5,.4,.625,metric="HR",ci_method="log_wald")
        self.assertGreater(known["standard_error"], 0)

    def test_asymmetric_profile_ci_is_not_wald_se(self):
        result = cs.published_ratio(.5,.1,.6,metric="HR",ci_method="log_wald")
        self.assertEqual(result["status"], "calculated")
        self.assertIsNone(result["standard_error"])
        self.assertIn("non_log_symmetric_interval", result["reason_codes"])

    def test_invalid_ratio_and_order_rejected(self):
        for point, low, high in [(0,.1,.5),(.5,.6,.7),(.5,.4,float("inf"))]:
            self.assertEqual(cs.published_ratio(point,low,high)["status"], "abstained")

    def test_landmark_never_uses_binomial_sample_size(self):
        result = cs.landmark_comparison(.676,.557,time_horizon="36 months",
                                         comparison=BINARY_GATES)
        self.assertAlmostEqual(result["estimates"]["survival_difference"]["value"], .119)
        self.assertIsNone(result["estimates"]["survival_difference"]["ci"])
        self.assertAlmostEqual(result["estimates"]["number_needed"]["value"], 1/.119)
        self.assertEqual(result["estimates"]["number_needed"]["status"], "estimate_only")

    def test_landmark_se_propagation(self):
        result = cs.landmark_comparison(.7,.5,time_horizon="12 months",
            comparison=BINARY_GATES,standard_error_treatment=.03,standard_error_control=.04)
        self.assertAlmostEqual(result["estimates"]["survival_difference"]["standard_error"], .05)


class MetaTests(unittest.TestCase):
    def test_missing_comparability_blocks_pooling(self):
        self.assertEqual(cs.meta_analysis(studies())["status"], "abstained")

    def test_repeated_trial_or_shared_control_rejected(self):
        rows = studies()
        rows[1]["study_id"] = rows[0]["study_id"]
        self.assertEqual(cs.meta_analysis(rows,comparability=META_GATES)["status"], "abstained")
        rows = studies()
        rows[0]["shared_control"] = True
        self.assertEqual(cs.meta_analysis(rows,comparability=META_GATES)["status"], "abstained")

    def test_metrics_and_orientation_cannot_mix(self):
        rows = studies()
        rows[1]["metric"] = "logRR"
        self.assertEqual(cs.meta_analysis(rows,comparability=META_GATES)["status"], "abstained")
        gates = dict(META_GATES,orientation_aligned=False)
        self.assertEqual(cs.meta_analysis(studies(),comparability=gates)["status"], "abstained")

    def test_equal_variance_reml_has_closed_form(self):
        result = cs.meta_analysis(studies(),comparability=META_GATES)
        if result["status"] == "abstained" and "scipy_unavailable" in result["reason_codes"]:
            self.skipTest("SciPy unavailable")
        self.assertEqual(result["status"], "calculated", result)
        self.assertAlmostEqual(result["heterogeneity"]["tau_squared"], .08, places=7)
        self.assertAlmostEqual(result["estimates"]["pooled"]["value"], .5, places=10)
        self.assertEqual(result["estimates"]["pooled"]["method"], "modified_HKSJ")
        self.assertIsNotNone(result["estimates"]["prediction_interval"])

    def test_homogeneous_identical_effects_tau_zero(self):
        result = cs.meta_analysis(studies((.3,.3,.3)),comparability=META_GATES)
        if result["status"] == "abstained":
            self.skipTest("SciPy unavailable")
        self.assertEqual(result["heterogeneity"]["tau_squared"], 0)
        self.assertAlmostEqual(result["estimates"]["pooled"]["value"], .3)

    def test_fixed_effects_works_without_scipy(self):
        with patch.object(cs,"_scipy",return_value=None):
            result = cs.meta_analysis(studies(),comparability=META_GATES,method="fixed")
        self.assertEqual(result["status"], "calculated")
        self.assertAlmostEqual(result["estimates"]["pooled"]["standard_error"], .1/math.sqrt(3))
        self.assertIsNone(result["heterogeneity"]["q_p_value"])

    def test_two_studies_prediction_interval_is_not_reported(self):
        result = cs.meta_analysis(studies((.2,.8)),comparability=META_GATES)
        if result["status"] == "abstained":
            self.skipTest("SciPy unavailable")
        self.assertIsNone(result["estimates"]["prediction_interval"])

    def test_bayesian_requires_explicit_prior(self):
        result = cs.bayesian_meta_analysis(studies(),comparability=META_GATES)
        self.assertEqual(result["status"], "abstained")

    def test_bayesian_symmetry_and_prior_sensitivity(self):
        if cs._scipy() is None:
            self.skipTest("SciPy unavailable")
        result = cs.bayesian_meta_analysis(studies((-.5,0,.5)),comparability=META_GATES,
            mu_prior={"mean":0,"sd":2},tau_prior_scale=.5)
        self.assertEqual(result["status"],"calculated",result)
        self.assertAlmostEqual(result["posterior"]["mu_mean"],0,places=7)
        self.assertAlmostEqual(result["posterior"]["probability_mu_below_zero"],.5,places=6)
        ci=result["posterior"]["mu_credible_interval"]
        self.assertAlmostEqual(ci[0],-ci[1],places=5)
        self.assertLess(result["diagnostics"]["relative_quadrature_error"],1e-5)
        json.dumps(result,allow_nan=False)

    def test_bayesian_near_fixed_tau_matches_conjugate_solution(self):
        if cs._scipy() is None:
            self.skipTest("SciPy unavailable")
        result = cs.bayesian_meta_analysis(studies((.2,.3,.4),se=.2),comparability=META_GATES,
            mu_prior={"mean":0,"sd":1},tau_prior_scale=1e-6)
        self.assertEqual(result["status"],"calculated",result)
        self.assertAlmostEqual(result["posterior"]["mu_mean"],22.5/76,places=7)
        self.assertAlmostEqual(result["posterior"]["mu_sd"],math.sqrt(1/76),places=7)
        self.assertEqual(result["estimates"]["ratio"]["summary_type"],"exp_posterior_mean_log_effect")


class SurvivalTests(unittest.TestCase):
    def test_km_ties_and_rmst_closed_form(self):
        result = cs.survival([1,2,2,3],[1,1,0,1],horizons=[1,2,3],tau=3,
                             assumptions=SURVIVAL_GATES)
        self.assertEqual(result["status"],"calculated",result)
        self.assertEqual([x["survival"] for x in result["estimates"]["landmarks"]],[.75,.5,0])
        self.assertEqual(result["estimates"]["median"]["value"],2)
        self.assertEqual(result["estimates"]["rmst"]["value"],2.25)
        self.assertAlmostEqual(result["estimates"]["rmst"]["variance"],.171875)
        json.dumps(result,allow_nan=False)

    def test_no_survival_extrapolation(self):
        result = cs.survival([1,2],[1,0],horizons=[3],tau=3,assumptions=SURVIVAL_GATES)
        self.assertEqual(result["status"],"abstained")

    def test_unreached_median_null_and_no_event_uncertainty_not_zero(self):
        result=cs.survival([1,2,3],[0,0,0],horizons=[2],tau=2,assumptions=SURVIVAL_GATES)
        self.assertIsNone(result["estimates"]["median"]["value"])
        self.assertIsNone(result["estimates"]["rmst"]["ci"])
        self.assertIsNone(result["estimates"]["landmarks"][0]["ci"])
        json.dumps(result,allow_nan=False)

    def test_survival_assumptions_not_invented(self):
        self.assertEqual(cs.survival([1,2],[1,0],horizons=[1],tau=1)["status"],"abstained")

    def test_competing_event_is_not_censoring(self):
        result=cs.competing_risks([1,2,3,4],[1,2,1,0],event_of_interest=1,horizons=[3],
                                  assumptions=SURVIVAL_GATES)
        self.assertEqual(result["status"],"calculated",result)
        self.assertEqual(result["estimates"]["landmarks"][0]["cumulative_incidence"],.5)
        row=result["curve"][-1]
        self.assertAlmostEqual(row["survival"]+sum(row["cumulative_incidence"].values()),1)
        naive=cs.survival([1,2,3,4],[1,0,1,0],horizons=[3],tau=3,assumptions=SURVIVAL_GATES)
        self.assertGreater(1-naive["estimates"]["landmarks"][0]["survival"],.5)

    def test_aj_bootstrap_is_reproducible(self):
        kwargs=dict(event_of_interest=1,horizons=[1],assumptions=SURVIVAL_GATES,
                    bootstrap_samples=200,seed=41)
        a=cs.competing_risks([1,2,3,4],[1,2,1,0],**kwargs)
        b=cs.competing_risks([1,2,3,4],[1,2,1,0],**kwargs)
        self.assertEqual(a,b)
        self.assertIsNotNone(a["estimates"]["landmarks"][0]["ci"])


class BootstrapSupportTests(unittest.TestCase):
    def test_unobserved_cause_does_not_get_zero_width_interval(self):
        for codes in ([2,2,2],[1,1,1]):
            out=cs.competing_risks([1,2,3],list(codes),event_of_interest=1,horizons=[3],
                assumptions=SURVIVAL_GATES,bootstrap_samples=200,seed=41)
            self.assertIsNone(out["estimates"]["landmarks"][0]["ci"])
            self.assertIn("degenerate_empirical_variance",out["bootstrap"]["reason_codes"])

    def test_lost_horizon_support_never_extrapolates_ci(self):
        out=cs.competing_risks([1,2,3,4],[1,2,0,0],event_of_interest=1,horizons=[4],
            assumptions=SURVIVAL_GATES,bootstrap_samples=200,seed=41)
        self.assertEqual(out["bootstrap"]["status"],"abstained")
        self.assertIsNone(out["estimates"]["landmarks"][0]["ci"])


class NetworkTests(unittest.TestCase):
    def contrasts(self):
        return [
            dict(study_id="artificial_ab",treatment="A",comparator="B",
                 effect=math.log(2),standard_error=.1,metric="logOR"),
            dict(study_id="artificial_bc",treatment="B",comparator="C",
                 effect=math.log(3),standard_error=.2,metric="logOR")]

    def test_connected_chain_matches_independent_indirect_contrast(self):
        result=cs.network_meta_analysis(self.contrasts(),reference="C",assumptions=NETWORK_GATES)
        if result["status"]=="abstained" and "scipy_unavailable" in result["reason_codes"]:
            self.skipTest("SciPy unavailable")
        self.assertEqual(result["status"],"calculated",result)
        a=next(x for x in result["estimates"]["vs_reference"] if x["treatment"]=="A")
        self.assertAlmostEqual(a["value"],math.log(6))
        self.assertAlmostEqual(a["standard_error"],math.sqrt(.05))
        self.assertFalse(result["diagnostics"]["closed_loop_available"])

    def test_transitivity_missing_blocks_network(self):
        gates=dict(NETWORK_GATES,transitivity_reviewed=False)
        self.assertEqual(cs.network_meta_analysis(self.contrasts(),reference="C",
            assumptions=gates)["status"],"abstained")

    def test_disconnected_and_multiarm_rejected(self):
        rows=self.contrasts()
        rows[1]["treatment"],rows[1]["comparator"]="D","C"
        self.assertEqual(cs.network_meta_analysis(rows,reference="C",
            assumptions=NETWORK_GATES)["status"],"abstained")
        rows=self.contrasts()
        rows[1]["study_id"]=rows[0]["study_id"]
        self.assertEqual(cs.network_meta_analysis(rows,reference="C",
            assumptions=NETWORK_GATES)["status"],"abstained")

    def test_network_dependency_missing_abstains(self):
        with patch.object(cs,"_scipy",return_value=None):
            result=cs.network_meta_analysis(self.contrasts(),reference="C",assumptions=NETWORK_GATES)
        self.assertEqual(result["status"],"abstained")
        self.assertIn("scipy_unavailable",result["reason_codes"])


if __name__ == "__main__":
    unittest.main()
