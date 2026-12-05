"""Engineering projection controls from explicitly curated public source fields.

This file does not run scientific admission, clinical inference, model execution,
or a literature search. Minimal test carriers below copy the owner's structured
fixture fields into the same claim shapes as clinical_intelligence.analyze_case.
They are deliberately unverified and use only the isolated component projector;
they must never be treated as candidate API responses or new clinical results.
Synthetic corruptions and synthetic calculation rows are labelled in each test.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import unittest

import result_dossier_contract as adapter
from result_dossier_render import render_result_dossier


FIXTURE = Path(os.environ.get("RESULT_DOSSIER_CURATED_FIXTURE", str(
    Path(__file__).parent / "fixtures" / "clinical_intelligence_cases.json")))
FIXTURE_SHA256 = "bae6ab742dd2a8c05c85b42e832b3495822cc6fc830c2818bc0dc7c8ae4f8c2d"


def project_component(card):
    """Private projection boundary only; this deliberately grants no admission."""
    builder = adapter._Builder(adapter._json_copy(card), "engineering-curated-projection", "archived_demo")
    adapter._clinical_intelligence(builder)
    builder.view["candidate"] = dict(key=None, name="Инженерный контроль проекции опубликованных данных", kind=None, aliases=[])
    builder.view["metadata"].update(engineering_component_test=True, clinical_admission_performed=False)
    builder.view["limitations"].append("Изолированный инженерный контроль отображения курированных полей; научный допуск не выполнялся, новые клинические результаты не получены.")
    return adapter._finalize(builder)


class TypedClinicalProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = FIXTURE.read_bytes()
        if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256:
            raise AssertionError("Pinned curated fixture bytes changed; inspect the source before updating the hash")
        cls.fixture = json.loads(raw)
        cls.cases = {case["case_id"]: case for case in cls.fixture["cases"]}

    def case(self, prefix):
        return next(case for key, case in self.cases.items() if key.startswith(prefix))

    def claim(self, case, observation, kind, value, *, scope):
        record = self.fixture["sources"][observation["source_id"]]
        source = dict(url=record["url"], version=record["publication_date"],
                      source_sha256=record.get("snapshot", {}).get("sha256"),
                      locator=observation["source_locator"], title=record["title"],
                      verification="engineering_curated_projection_fixture_not_admitted")
        return dict(id=hashlib.sha256(json.dumps([case["case_id"], kind, value], sort_keys=True).encode()).hexdigest(),
                    kind=kind, scope=scope, study=case["nct_id"], population=case["population"],
                    value=deepcopy(value), source=source, status="engineering_projection_fixture",
                    validated=False, decision_eligible=False)

    def binary_claims(self, case):
        claims = []
        for outcome in case.get("binary_outcomes", []):
            if outcome.get("event_type") == "harm":
                continue
            for item in outcome["arms"]:
                value = dict(events=item["events"], total=item["total"], arm=item["arm_id"],
                             unit="participants", endpoint=outcome["endpoint"],
                             analysis_set=outcome["analysis_set"], timeframe=outcome["assessment_window"],
                             event_type=outcome["event_type"])
                scope = self.source_scope(case, item["arm_id"])
                claims.append(self.claim(case, outcome, "endpoint_proportion", value, scope=scope))
        return claims

    def source_scope(self, case, arm):
        # The owner's explicit analyze_case convention; not a new inference.
        own_scope = "regimen" if any(token in case.get("regimen_scope", "") for token in
                                     ("combination", "conditioning", "cell_product")) else "candidate"
        return own_scope if arm == case["arm_ids"][0] else "comparator"

    def published(self, case, *, endpoint=None, arm=None, metric=None):
        outcome = next(row for row in case["reported_outcomes"]
                       if (endpoint is None or row["endpoint"] == endpoint)
                       and (arm is None or row.get("arm_id") == arm)
                       and (metric is None or row.get("metric") == metric))
        value = deepcopy(outcome)
        value.update(arm=outcome.get("arm_id"), numeric_value=outcome.get("value"), timeframe=case.get("data_cutoff"))
        scope = self.source_scope(case, outcome.get("arm_id"))
        return self.claim(case, outcome, "published_endpoint", value, scope=scope)

    def card(self, claims, calculations=None):
        return dict(key="engineering-fixture", name="Engineering fixture; no clinical admission",
                    evidence=dict(as_of="2026-12-04"),
                    clinical_intelligence=dict(schema="clinical-intelligence/1", asset="engineering-fixture",
                                               as_of="2026-12-04", claims=deepcopy(claims),
                                               calculations=deepcopy(calculations or [])))

    def rows(self, view, metric):
        return [r for r in view["results"] if r["metric"] == metric]

    def published_row(self, claim):
        return self.rows(project_component(self.card([claim])), "published_endpoint")[0]

    def test_curated_orr_retains_exact_counts_and_two_separate_arms(self):
        claims = self.binary_claims(self.case("breast_"))
        card = self.card(claims)
        before = deepcopy(card)
        view = project_component(card)
        self.assertEqual(card, before)
        rows = self.rows(view, "endpoint_proportion")
        self.assertEqual(len(rows), 2)
        for row, arm, x, n, attribution in zip(rows, ("tdxd", "tdm1"), (206, 97), (261, 263), ("candidate", "comparator")):
            self.assertEqual(row["value"], x / n)
            self.assertEqual(row["scope"]["group_ids"], [arm])
            self.assertEqual(row["attributes"]["source_counts"], dict(events=x, total=n))
            self.assertEqual(row["attributes"]["denominator"]["value"], n)
            self.assertEqual(row["attributes"]["analysis_set"], "ITT")
            self.assertEqual(row["scope"]["analysis_set"], "ITT")
            self.assertEqual(row["attributes"]["arm"], arm)
            self.assertEqual(row["attributes"]["attribution_scope"], attribution)
            self.assertIsNone(row["uncertainty"])
            self.assertFalse(row["eligibility"]["decision_eligible"])
            self.assertFalse(row["attributes"]["source_flags"]["validated"])
        self.assertEqual(len(self.rows(view, "endpoint_participants")), 2)

    def test_curated_regimen_preserves_distinct_analysis_denominators(self):
        claims = self.binary_claims(self.case("cell_lifileucel_"))
        rows = self.rows(project_component(self.card(claims)), "endpoint_proportion")
        by_outcome = {r["scope"]["outcome"]: r for r in rows}
        self.assertEqual(by_outcome["ORR"]["attributes"]["source_counts"], dict(events=48, total=153))
        self.assertEqual(by_outcome["ORR"]["attributes"]["analysis_set"], "Full Analysis Set")
        self.assertEqual(by_outcome["INFUSION_FEASIBILITY"]["attributes"]["source_counts"], dict(events=156, total=189))
        self.assertEqual(by_outcome["INFUSION_FEASIBILITY"]["attributes"]["analysis_set"], "Tumor Harvest Set")
        self.assertTrue(all(r["attributes"]["attribution_scope"] == "regimen" for r in rows))
        self.assertTrue(all(r["scope"]["intervention"] is None for r in rows))

    def test_synthetic_distinct_analysis_sets_cannot_share_a_display_scope(self):
        claim = self.binary_claims(self.case("breast_"))[0]
        other = deepcopy(claim)
        other["id"] += "-engineering-alternate-analysis"
        other["value"]["analysis_set"] = "Engineering alternate analysis set"
        rows = self.rows(project_component(self.card([claim, other])), "endpoint_proportion")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["value"], rows[1]["value"])
        self.assertNotEqual(rows[0]["scope"], rows[1]["scope"])
        self.assertEqual(rows[0]["scope"]["analysis_set"], "ITT")
        self.assertEqual(rows[1]["scope"]["analysis_set"], "Engineering alternate analysis set")

    def test_synthetic_zero_and_invalid_counts_are_not_imputed(self):
        claim = self.binary_claims(self.case("breast_"))[0]
        for x, n, expected in ((0, 261, 0), (None, 261, None), (True, 261, None),
                               (1, False, None), (1.0, 261, None), (1, "261", None),
                               (-1, 261, None), (262, 261, None), (0, 0, None)):
            mutated = deepcopy(claim)
            mutated["value"].update(events=x, total=n)
            with self.subTest(events=x, total=n):
                row = self.rows(project_component(self.card([mutated])), "endpoint_proportion")[0]
                self.assertEqual(row["value"], expected)
                self.assertIsNone(row["uncertainty"])
                if expected is None:
                    self.assertTrue(row["missing"])

    def test_synthetic_missing_total_ignores_enrollment_and_neighbor_group(self):
        claims = self.binary_claims(self.case("breast_"))
        claims[0]["value"]["total"] = None
        claims[0]["value"]["enrollment"] = 9999
        card = self.card(claims)
        card["clinical"] = [dict(nct=claims[0]["study"], enrollment=9999)]
        rows = self.rows(project_component(card), "endpoint_proportion")
        self.assertIsNone(rows[0]["value"])
        self.assertIsNone(rows[0]["attributes"]["denominator"]["value"])
        self.assertEqual(rows[1]["value"], 97 / 263)

    def test_synthetic_event_unit_cannot_become_participant_fraction(self):
        claim = self.binary_claims(self.case("breast_"))[0]
        claim["value"]["unit"] = "events"
        row = self.rows(project_component(self.card([claim])), "endpoint_proportion")[0]
        self.assertIsNone(row["value"])
        self.assertEqual(row["attributes"]["numerator"]["unit"], "events")

    def test_synthetic_saved_calculation_preserves_its_linked_event_counts(self):
        claim = self.binary_claims(self.case("cell_lifileucel_"))[0]
        calculation = dict(status="calculated", operation="binary_single", input_claim_ids=[claim["id"]],
                           result=dict(schema="clinical-statistics/1", estimates=dict(proportion=dict(value=48 / 153))))
        view = project_component(self.card([claim], [calculation]))
        row = self.rows(view, "proportion")[0]
        self.assertEqual(row["attributes"]["input_count_units"], [dict(
            events=48, total=153, unit="participants", analysis_set="Full Analysis Set",
            arm="lifileucel_regimen", attribution_scope="regimen")])
        self.assertEqual(row["scope"]["group_ids"], ["lifileucel_regimen"])
        self.assertEqual(row["validation"]["status"], "saved_calculation_not_replayed")

    def test_curated_reported_ci_keeps_level_method_and_probability_unit(self):
        claim = self.published(self.case("breast_"), endpoint="ORR", arm="tdxd")
        row = self.published_row(claim)
        self.assertEqual(row["value"], .789)
        self.assertEqual(row["unit"], "probability")
        self.assertEqual(row["kind"], "observed")
        self.assertEqual(row["uncertainty"], dict(kind="confidence_interval", lower=.735, upper=.837,
                                                  level=.95, method="Clopper–Pearson", status="source_reported"))
        self.assertEqual(row["attributes"]["ci95"], [.735, .837])
        self.assertEqual(row["scope"]["group_ids"], ["tdxd"])
        self.assertEqual(row["attributes"]["analysis_set"], "ITT")

    def test_synthetic_explicit_confidence_level_is_not_overwritten_by_field_name(self):
        claim = self.published(self.case("breast_"), endpoint="ORR", arm="tdxd")
        claim["value"]["ci_level"] = .9
        row = self.published_row(claim)
        self.assertEqual(row["uncertainty"]["level"], .9)
        self.assertEqual(row["attributes"]["ci95"], [.735, .837])

    def test_curated_non_estimable_upper_limit_is_null_and_explicit(self):
        claim = self.published(self.case("breast_"), endpoint="OS", arm="tdxd", metric="median")
        row = self.published_row(claim)
        self.assertEqual(row["value"], 52.6)
        self.assertEqual(row["uncertainty"], dict(kind="confidence_interval", lower=48.7, upper=None,
                                                  level=.95, method="Kaplan–Meier", status="source_reported",
                                                  lower_status="reported", upper_status="not_estimable"))
        self.assertEqual(row["attributes"]["upper_ci_status"], "not_estimable")
        self.assertTrue(any("не оценима" in text for text in row["limitations"]))

    def test_curated_not_reached_value_and_upper_bound_are_distinct(self):
        claim = self.published(self.case("cell_lifileucel_"), endpoint="DOR", metric="median")
        row = self.published_row(claim)
        self.assertIsNone(row["value"])
        self.assertEqual(row["attributes"]["value_status"], "not_reached")
        self.assertEqual(row["uncertainty"]["lower"], 8.3)
        self.assertIsNone(row["uncertainty"]["upper"])
        self.assertEqual(row["uncertainty"]["upper_status"], "not_reached")
        self.assertEqual(row["attributes"]["analysis_set"], "Responders")
        self.assertTrue(any(m.get("source_status") == "not_reached" for m in row["missing"]))

    def test_curated_unknown_upper_does_not_inherit_value_status_or_prose(self):
        claim = self.published(self.case("melanoma_"), endpoint="DOR", arm="nivo_ipi", metric="median")
        row = self.published_row(claim)
        self.assertIsNone(row["value"])
        self.assertIsNone(row["uncertainty"])
        self.assertEqual(row["attributes"]["ci95"], [68.2, None])
        self.assertEqual(row["attributes"]["ci_level"], .95)
        self.assertIsNone(row["attributes"]["upper_ci_status"])
        self.assertTrue(row["attributes"]["qualifiers"])
        self.assertTrue(any(m["field"] == "uncertainty" for m in row["missing"]))

    def test_synthetic_malformed_or_untyped_intervals_never_become_numeric_ci(self):
        original = self.published(self.case("breast_"), endpoint="ORR", arm="tdxd")
        changes = [dict(ci95=[.735, .837], ci_level=None), dict(ci_level="0.95"), dict(ci_level=95),
                   dict(ci_level=True), dict(ci_level=0), dict(ci95=[.837, .735]),
                   dict(ci95=["0.735", .837]), dict(ci95=[False, .837]),
                   dict(ci95=[.735, "NE"], upper_ci_status="not_estimable"),
                   dict(ci95=[.735, None]), dict(ci95=[.735]), dict(ci95=None),
                   dict(ci95=[.735, .837], upper_ci_status="not_estimable"),
                   dict(ci95=[.735, None], upper_ci_status=["not_estimable"])]
        for change in changes:
            claim = deepcopy(original)
            claim["value"].update(change)
            with self.subTest(change=change):
                row = self.published_row(claim)
                self.assertIsNone(row["uncertainty"])
                self.assertEqual(row["attributes"]["ci95"], claim["value"]["ci95"])
                self.assertEqual(row["attributes"]["ci_level"], claim["value"]["ci_level"])

    def test_synthetic_interval_text_is_preserved_without_parsing(self):
        claim = self.published(self.case("cell_auto3_"), endpoint="OS")
        claim["value"]["qualifiers"] = ["Synthetic test: 95% CI 0.1 to 0.9"]
        row = self.published_row(claim)
        self.assertIsNone(row["uncertainty"])
        self.assertEqual(row["attributes"]["qualifiers"], claim["value"]["qualifiers"])

    def test_curated_reported_percentage_never_reconstructs_events(self):
        claim = self.published(self.case("bladder_"), endpoint="ORR", arm="ev_pembro")
        view = project_component(self.card([claim]))
        row = self.rows(view, "published_endpoint")[0]
        self.assertEqual(row["value"], .677)
        self.assertEqual(row["attributes"]["denominator"], 437)
        self.assertIsNone(row["attributes"]["events"])
        self.assertEqual(len(view["results"]), 1)
        self.assertEqual(row["attributes"]["analysis_set"], "Baseline measurable disease")

    def survival_claims(self):
        claims = []
        for case in (self.case("breast_"), self.case("bladder_")):
            for observation in case["survival_event_counts"]:
                value = dict(observation, censoring_accounted=False)
                scope = self.source_scope(case, observation["arm_id"])
                claims.append(self.claim(case, observation, "survival_event_accounting", value, scope=scope))
        return claims

    def test_curated_censored_counts_remain_accounting_without_binomial_risks(self):
        claims = self.survival_claims()
        card = self.card(claims)
        before = deepcopy(card)
        view = project_component(card)
        rows = self.rows(view, "survival_event_accounting")
        self.assertEqual(len(rows), 8)
        self.assertEqual(len(view["results"]), 8)
        for row, claim in zip(rows, claims):
            value = claim["value"]
            self.assertEqual(row["kind"], "observed")
            self.assertEqual(row["value"], value["events"])
            self.assertEqual(row["unit"], "events")
            self.assertEqual(row["attributes"]["reported_total"], value["total"])
            self.assertEqual(row["scope"]["group_ids"], [value["arm_id"]])
            self.assertIsNone(row["attributes"]["analysis_set"])
            self.assertNotIn("denominator", row["attributes"])
            self.assertIsNone(row["uncertainty"])
            self.assertFalse(row["attributes"]["censoring_accounted"])
        self.assertEqual(card, before)

    def test_synthetic_binary_calculation_cannot_use_censored_accounting_claim(self):
        claim = self.survival_claims()[0]
        for operation in ("binary_single", "binary_comparison"):
            calculation = dict(status="calculated", operation=operation, input_claim_ids=[claim["id"]],
                               result=dict(schema="clinical-statistics/1", estimates=dict(proportion=dict(value=.5))))
            with self.subTest(operation=operation):
                view = project_component(self.card([claim], [calculation]))
                self.assertEqual(len(view["results"]), 1)
                self.assertEqual(view["results"][0]["metric"], "survival_event_accounting")
                self.assertTrue(any("censored_event_accounting_not_binomial" in m.get("reason_codes", [])
                                    for m in view["missing"]))

    def test_partial_interval_validator_rejects_unspecified_and_contradictory_bounds(self):
        claim = self.published(self.case("breast_"), endpoint="OS", arm="tdxd", metric="median")
        original = project_component(self.card([claim]))
        changes = [dict(upper_status=None), dict(upper_status="unknown"), dict(upper_status=[]),
                   dict(lower_status=None), dict(kind="prediction_interval"), dict(status="computed"),
                   dict(level=None), dict(level=True), dict(upper=100)]
        for change in changes:
            view = deepcopy(original)
            view["results"][0]["uncertainty"].update(change)
            with self.subTest(change=change), self.assertRaises(adapter.ResultDossierValidationError):
                adapter.validate_result_dossier(view)

    def test_existing_renderer_handles_partial_interval_with_explanatory_note(self):
        claim = self.published(self.case("breast_"), endpoint="OS", arm="tdxd", metric="median")
        view = project_component(self.card([claim]))
        self.assertTrue(adapter.validate_result_dossier(view))
        html = render_result_dossier(view)
        self.assertIn("Верхняя граница интервала в источнике не оценима", html)
        self.assertTrue("48,7" in html, "Russian number rendering must preserve the reported lower bound")
        self.assertTrue("52,6" in html, "Russian number rendering must preserve the reported estimate")
        self.assertNotIn("Infinity", html)


if __name__ == "__main__":
    unittest.main()
