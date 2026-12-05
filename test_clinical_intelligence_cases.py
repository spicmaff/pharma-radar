"""Clinical source regression and evidence-boundary tests; no network or live DB."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from checks.clinical_intelligence_cases import (load_fixture, validate_fixture, published_ci_checks,
                                                 exercise_research_packet, summarize_contract)
import clinical_intelligence as intelligence
import clinical_statistics as stats


class ClinicalIntelligenceRealCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = load_fixture()
        cls.by_study = {c["study_id"]: c for c in cls.fixture["cases"]}

    def test_curated_data_have_provenance_and_valid_denominators(self):
        self.assertEqual(validate_fixture(self.fixture), [])
        self.assertEqual(len(self.fixture["cases"]), 5)

    def test_survival_event_totals_cannot_be_binary_inputs(self):
        fixture = deepcopy(self.fixture)
        case = fixture["cases"][0]
        case["binary_outcomes"][0]["endpoint"] = "OS"
        self.assertTrue(any("censored_survival_is_not_binary" in e
                            for e in validate_fixture(fixture)))

    def test_inconsistent_exact_count_is_rejected(self):
        fixture = deepcopy(self.fixture)
        fixture["cases"][0]["binary_outcomes"][0]["arms"][0]["events"] = 999
        self.assertTrue(any("invalid_exact_counts" in e for e in validate_fixture(fixture)))

    def test_exact_intervals_match_primary_publications_rounding(self):
        checks = published_ci_checks(self.fixture)
        self.assertEqual(len(checks), 3)
        self.assertFalse([x for x in checks if x["status"] == "failed"])
        if all(x["status"] == "skipped" for x in checks):
            self.skipTest("Exact beta quantiles require the optional SciPy backend")
        self.assertTrue(all(x["status"] == "passed" for x in checks))

    def test_zero_severe_crs_has_nonzero_upper_uncertainty(self):
        row = self.by_study["AMELIA"]["binary_outcomes"][2]["arms"][0]
        result = stats.binary_single(row["events"], row["total"])
        est = result["estimates"]["proportion"]
        self.assertEqual(est["value"], 0)
        self.assertGreater(est["ci"][1], 0.20)
        self.assertLess(est["ci"][1], 0.30)

    def test_unequal_safety_exposure_does_not_authorize_nnh(self):
        outcome = self.by_study["EV-302"]["binary_outcomes"][0]
        a, c = outcome["arms"]
        result = stats.binary_comparison(a["events"], a["total"], c["events"], c["total"],
                                         comparison=outcome["comparability"],
                                         event_type="harm", allow_descriptive=True)
        self.assertEqual(result["status"], "calculated")
        self.assertAlmostEqual(result["estimates"]["risk_treatment"]["value"], 321/440)
        self.assertAlmostEqual(result["estimates"]["risk_control"]["value"], 341/433)
        needed = result["estimates"].get("number_needed", {})
        self.assertIsNone(needed.get("value"))
        self.assertTrue(needed.get("status") in {"not_estimable", "blocked", "abstained"}
                        or result.get("reason_codes"))

    def test_breast_response_contrast_preserves_orientation(self):
        outcome = self.by_study["DESTINY-Breast03"]["binary_outcomes"][0]
        a, c = outcome["arms"]
        result = stats.binary_comparison(a["events"], a["total"], c["events"], c["total"],
                                         comparison=outcome["comparability"],
                                         event_type="benefit", allow_descriptive=True)
        self.assertEqual(result["status"], "calculated")
        self.assertAlmostEqual(result["estimates"]["risk_ratio"]["value"], (206/261)/(97/263))
        self.assertAlmostEqual(result["estimates"]["risk_difference"]["value"], 206/261-97/263)

    def test_case_contracts_recompute_and_preserve_sources(self):
        for case in self.fixture["cases"]:
            with self.subTest(case=case["case_id"]):
                contract = intelligence.analyze_case(case, self.fixture["sources"], as_of="2026-12-04")
                self.assertTrue(contract["claims"])
                self.assertTrue(intelligence.validate_contract(contract, recompute=True)["valid"])
                self.assertTrue(all(c["source"]["locator"] for c in contract["claims"]))
                self.assertTrue(all(c["evidence_class"] == "reproducible_calculation"
                                    for c in contract["calculations"]))
                json.dumps(contract, allow_nan=False)

    def test_future_publication_cannot_enter_historical_dossier(self):
        case = self.by_study["DESTINY-Breast03"]
        contract = intelligence.analyze_case(case, self.fixture["sources"], as_of="2023-12-31")
        self.assertEqual(contract["claims"], [])
        self.assertEqual(contract["calculations"], [])
        self.assertIn("source_not_admissible", contract["gap_codes"])

    def test_single_arm_has_no_comparative_or_number_needed_calculation(self):
        for name in ("C-144-01", "AMELIA"):
            with self.subTest(study=name):
                contract = intelligence.analyze_case(self.by_study[name], self.fixture["sources"],
                                                      as_of="2026-12-04")
                self.assertFalse([x for x in contract["calculations"]
                                  if x["operation"] in {"binary_comparison", "landmark_comparison"}])
                self.assertTrue(any(x["operation"] == "binary_single"
                                    for x in contract["calculations"]))

    def test_case_adapter_executes_requested_descriptive_contrast(self):
        contract = intelligence.analyze_case(self.by_study["DESTINY-Breast03"],
                                              self.fixture["sources"], as_of="2026-12-04")
        claim_by_id = {x["id"]: x for x in contract["claims"]}
        contrasts = [x for x in contract["calculations"]
                     if x["operation"] == "binary_comparison"
                     and claim_by_id[x["input_claim_ids"][0]]["value"]["endpoint"] == "ORR"]
        self.assertEqual(len(contrasts), 1)
        self.assertEqual(contrasts[0]["status"], "calculated")
        self.assertAlmostEqual(contrasts[0]["result"]["estimates"]["risk_ratio"]["value"],
                               (206/261)/(97/263))
        self.assertIsNone(contrasts[0]["result"]["estimates"]["number_needed"].get("value"))

    def test_km_landmark_has_point_estimate_and_no_invented_interval(self):
        contract = intelligence.analyze_case(self.by_study["DESTINY-Breast03"],
                                              self.fixture["sources"], as_of="2026-12-04")
        landmarks = [x for x in contract["calculations"] if x["operation"] == "landmark_comparison"]
        self.assertEqual(len(landmarks), 2)
        claims = {c["id"]: c for c in contract["claims"]}
        expected = {"OS": 0.119, "PFS": 0.333}
        self.assertEqual({claims[x["input_claim_ids"][0]]["value"]["endpoint"]
                          for x in landmarks}, set(expected))
        for calculation in landmarks:
            endpoint = claims[calculation["input_claim_ids"][0]]["value"]["endpoint"]
            with self.subTest(endpoint=endpoint):
                self.assertEqual(calculation["status"], "calculated")
                est = calculation["result"]["estimates"]
                self.assertAlmostEqual(est["survival_difference"]["value"], expected[endpoint])
                self.assertAlmostEqual(est["number_needed"]["value"], 1/expected[endpoint])
                self.assertIsNone(est["survival_difference"]["ci"])
                self.assertIsNone(est["number_needed"]["ci"])
                self.assertIn("published_km_uncertainty_missing", calculation["result"]["reason_codes"])

    def test_comparator_survival_events_keep_comparator_scope(self):
        contract = intelligence.analyze_case(self.by_study["DESTINY-Breast03"],
                                              self.fixture["sources"], as_of="2026-12-04")
        counts = [c for c in contract["claims"] if c["kind"] == "survival_event_accounting"
                  and c["value"]["arm_id"] == "tdm1"]
        self.assertEqual(len(counts), 2)
        self.assertTrue(all(c["scope"] == "comparator" for c in counts))

    def test_cohort_similarity_does_not_authorize_pooling(self):
        cm, cell = self.by_study["CheckMate-067"], self.by_study["C-144-01"]
        comparison = intelligence.compare_cohorts(cm, cell)
        self.assertFalse(comparison["eligible_for_pooling"])
        self.assertFalse(comparison["effect_transferred"])
        self.assertIn("line_of_therapy", comparison["differences"])
        duplicate = intelligence.compare_cohorts(cm, deepcopy(cm))
        self.assertTrue(duplicate["repeated_trial"])
        self.assertFalse(duplicate["eligible_for_pooling"])

    def test_research_packet_preserves_calculation_inventory_and_policy(self):
        case = self.by_study["DESTINY-Breast03"]
        contract = intelligence.analyze_case(case, self.fixture["sources"], as_of="2026-12-04")
        replay = exercise_research_packet(case, self.fixture["sources"], "2026-12-04", contract)
        self.assertTrue(replay["validation"]["valid"])
        self.assertTrue(replay["source_card_unchanged"])
        self.assertTrue(replay["existing_policy_preserved"])
        self.assertEqual(replay["summary"]["calculation_counts_by_operation"],
                         summarize_contract(contract)["calculation_counts_by_operation"])

    def test_attach_keeps_existing_policy_and_admits_no_missing_evidence(self):
        card = {"key": "no-evidence-candidate", "name": "No evidence candidate",
                "policy": {"score": 17, "route": "research"}, "clinical": []}
        result = intelligence.attach(card, {})
        self.assertEqual(card["policy"]["score"], 17)
        self.assertEqual(card["policy"]["route"], "research")
        self.assertIs(card["clinical_intelligence"], result)
        self.assertEqual(result["claims"], [])
        self.assertEqual(card["policy"]["scientific_evidence"]["status"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
