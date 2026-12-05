"""Synthetic conformance tests; no historical outcomes or performance claims."""

import copy
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "historical_forecast.py"
SPEC = importlib.util.spec_from_file_location("historical_forecast_under_test", MODULE_PATH)
hf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hf)
NOW = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)


def packet():
    return {
        "schema_version": hf.PACKET_SCHEMA, "mode": "retrospective_reconstruction",
        "synthetic_example": True, "cutoff": "2001-12-31",
        "target": {
            "company_id": "company:example", "company_name": "Example Pharma",
            "asset_id": "drug:ax-1", "asset_name": "AX-1",
            "indication_id": "condition:demo", "indication_name": "demo disease",
            "action_scope": "regulatory_submission",
            "horizon": {"start": "2002-01-01", "end": "2002-12-31"},
        }, "sources": [], "evidence": [],
    }


def add_evidence(p, text, *, eid="E1", sid="S1", kind="company_plan", **fields):
    digest = hf.sha256_text(text)
    source = {
        "id": sid, "uri": "https://example.invalid/synthetic/" + sid,
        "published_at": "2001-12-01", "available_at": "2001-12-01",
        "captured_at": "2026-12-04T00:00:00Z", "historical_snapshot_verified": False,
        "source_type": "company_release" if kind == "company_plan" else "primary_publication",
        "issuer_id": "company:example", "text": text, "sha256": digest,
    }
    evidence = {
        "id": eid, "source_id": sid, "source_sha256": digest,
        "quote": {"start": 0, "end": len(text), "text": text},
        "kind": kind, "verification": "source_rule",
        "asset_id": "drug:ax-1", "asset_mention": "AX-1",
        "indication_id": "condition:demo", "indication_mention": "demo disease",
    }
    if kind == "company_plan":
        evidence.update({
            "company_id": "company:example", "actor_mention": "Example Pharma",
            "action": "advance", "action_type": "submit_application", "statement_status": "planned",
            "timeframe": {"text": "in 2002", "start": "2002-01-01", "end": "2002-12-31"},
            "condition": None,
        })
    else:
        evidence.update({"study_id": "study:AX101", "study_mention": "AX101", "observed_at": "2001-11-15", "value": "met"})
    evidence.update(fields)
    p["sources"].append(source)
    p["evidence"].append(evidence)
    return source, evidence


PLAN = "Example Pharma plans to submit a regulatory application for AX-1 for demo disease in 2002."


def good_packet():
    p = packet()
    add_evidence(p, PLAN)
    return p


def condition_packet(expected="met", observed=None):
    p = packet()
    phrase = "meets its primary endpoint" if expected == "met" else "does not meet its primary endpoint"
    condition = {"kind": "primary_endpoint", "study_id": "study:AX101", "study_mention": "AX101", "expected": expected, "evidence_id": "E2"}
    add_evidence(p, PLAN[:-1] + " if AX101 " + phrase + ".", condition=condition)
    if observed:
        verb = "met" if observed == "met" else "did not meet"
        add_evidence(p, f"AX101 {verb} its primary endpoint for AX-1 in demo disease.", eid="E2", sid="S2", kind="clinical_primary_endpoint", value=observed)
    return p


class ForecastContractTests(unittest.TestCase):
    def setUp(self):
        self.clock = patch.object(hf, "_utc_now", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def action(self, p):
        return hf.predict(p)["corporate_prediction"]["action"]

    def reasons(self, p):
        result = hf.predict(p)
        return set(result["corporate_prediction"]["reason_codes"]) | {code for item in result["validation"]["evidence_admission"] for code in item["reason_codes"]}

    def test_explicit_intention_has_direction_without_probability(self):
        result = hf.predict(good_packet())
        self.assertEqual(result["corporate_prediction"]["action"], "advance")
        self.assertIsNone(result["corporate_prediction"]["probability"])
        self.assertEqual(result["corporate_prediction"]["basis"], "explicit_company_intention_baseline")
        self.assertFalse(result["provenance"]["prospective_accuracy_validated"])

    def test_public_example_matches_contract(self):
        sample = json.loads((MODULE_PATH.parent / "docs/historical_forecast_sample_packet.json").read_text())
        self.assertEqual(self.action(sample), "advance")

    def test_actual_execution_timestamp_cannot_be_backdated(self):
        p = good_packet()
        self.assertEqual(hf.predict(p)["generated_at"], "2026-12-04T12:00:00Z")
        p["predicted_at"] = "2001-12-31T12:00:00Z"
        self.assertIsNone(self.action(p))
        self.assertIn("unknown_packet_fields", self.reasons(p))

    def test_missing_target_and_horizon_abstain_without_fiction(self):
        for field in ("company_id", "company_name", "asset_id", "indication_id", "action_scope", "horizon"):
            with self.subTest(field=field):
                p = good_packet()
                del p["target"][field]
                self.assertIsNone(self.action(p))
        self.assertEqual(hf.predict(None)["corporate_prediction"]["target"], {})

    def test_total_on_plain_malformed_json_inputs(self):
        values = [None, [], "query", 3, False, {}, {"mode": []}, {"target": []}, {"sources": 1}, {"evidence": [None]}, {"target": {"horizon": []}}]
        for value in values:
            with self.subTest(value=value):
                result = hf.predict(value)
                self.assertEqual(result["status"], "abstained")
                self.assertIsNone(result["corporate_prediction"]["action"])
                self.assertIsNone(result["corporate_prediction"]["probability"])
                json.dumps(result, allow_nan=False)

    def test_valid_packet_is_not_mutated(self):
        p = good_packet()
        before = copy.deepcopy(p)
        hf.validate(p)
        hf.predict(p)
        self.assertEqual(p, before)

    def test_no_evidence_is_valid_but_abstains(self):
        p = packet()
        self.assertTrue(hf.validate(p)["valid"])
        self.assertIsNone(self.action(p))
        self.assertIn("no_admissible_company_intention", self.reasons(p))

    def test_changed_source_bytes_and_changed_quote_both_rejected(self):
        p = good_packet()
        p["sources"][0]["text"] += " Modified."
        self.assertIn("source_text_digest_mismatch", self.reasons(p))
        p = good_packet()
        p["evidence"][0]["quote"]["end"] -= 1
        self.assertIn("quote_not_exact_source_span", self.reasons(p))

    def test_correct_quote_from_middle_of_source_uses_exact_offsets(self):
        p = good_packet()
        prefix = "Document heading: Δ\n\n"
        source = p["sources"][0]
        source["text"] = prefix + PLAN + "\nOther unrelated text."
        source["sha256"] = hf.sha256_text(source["text"])
        e = p["evidence"][0]
        e["source_sha256"] = source["sha256"]
        e["quote"]["start"], e["quote"]["end"] = len(prefix), len(prefix) + len(PLAN)
        self.assertEqual(self.action(p), "advance")

    def test_wrong_document_digest_cannot_rebind_quote(self):
        p = good_packet()
        p["evidence"][0]["source_sha256"] = "0" * 64
        self.assertIn("source_digest_mismatch", self.reasons(p))

    def test_exact_fragment_inside_negated_statement_is_not_semantic_proof(self):
        p = good_packet()
        prefix = "It is false that "
        s, e = p["sources"][0], p["evidence"][0]
        s["text"] = prefix + PLAN
        s["sha256"] = hf.sha256_text(s["text"])
        e["source_sha256"] = s["sha256"]
        e["quote"].update(start=len(prefix), end=len(prefix) + len(PLAN))
        self.assertIn("quote_is_embedded_or_truncated_fragment", self.reasons(p))

    def test_truncating_condition_from_source_cannot_make_unconditional_plan(self):
        p = good_packet()
        s, e = p["sources"][0], p["evidence"][0]
        s["text"] = PLAN[:-1] + " if AX101 meets its primary endpoint."
        s["sha256"] = hf.sha256_text(s["text"])
        e["source_sha256"] = s["sha256"]
        e["quote"].update(end=len(PLAN) - 1, text=PLAN[:-1])
        self.assertIn("quote_is_embedded_or_truncated_fragment", self.reasons(p))

    def test_soft_line_wrap_does_not_remove_negation_or_condition(self):
        for prefix in ("It is false that\n", "The analyst doubts that\n", "Only if the regulator agrees,\n"):
            p = good_packet()
            s, e = p["sources"][0], p["evidence"][0]
            s["text"] = prefix + PLAN
            s["sha256"] = hf.sha256_text(s["text"])
            e["source_sha256"] = s["sha256"]
            e["quote"].update(start=len(prefix), end=len(prefix) + len(PLAN))
            self.assertIn("quote_is_embedded_or_truncated_fragment", self.reasons(p))

    def test_malformed_field_matrix_is_total_and_serializable(self):
        base = good_packet()
        bad = [None, [], {}, True, False, 1, 0, 1.5, "", float("nan")]
        paths = [(key,) for key in ("mode", "cutoff", "target", "sources", "evidence")]
        paths.extend(("target", key) for key in base["target"])
        for part in ("sources", "evidence"):
            paths.extend((part, 0, key) for key in base[part][0])
        for path in paths:
            for value in bad:
                with self.subTest(path=path, value=repr(value)):
                    p = copy.deepcopy(base)
                    obj = p
                    for key in path[:-1]:
                        obj = obj[key]
                    obj[path[-1]] = value
                    json.dumps(hf.predict(p), allow_nan=False)

    def test_future_source_closes_packet_even_when_unused(self):
        p = good_packet()
        source = copy.deepcopy(p["sources"][0])
        source.update(id="FUTURE", published_at="2002-01-02", available_at="2002-01-02")
        p["sources"].append(source)
        self.assertIsNone(self.action(p))
        self.assertIn("source_not_demonstrably_available_by_cutoff", self.reasons(p))

    def test_available_date_required_independently_of_publication(self):
        p = good_packet()
        del p["sources"][0]["available_at"]
        self.assertIn("source_publication_and_availability_dates_required", self.reasons(p))

    def test_partial_date_conservatively_uses_upper_bound(self):
        p = good_packet()
        p["cutoff"] = "2001-06-30"
        p["sources"][0].update(published_at="2001", available_at="2001")
        self.assertIsNone(self.action(p))
        p["sources"][0].update(published_at="2001-05", available_at="2001-05")
        self.assertEqual(self.action(p), "advance")

    def test_future_capture_and_capture_before_availability_rejected(self):
        for captured in ("2027-01-01T00:00:00Z", "2000-01-01T00:00:00Z", "2026-12-04T00:00:00"):
            p = good_packet()
            p["sources"][0]["captured_at"] = captured
            self.assertIsNone(self.action(p))

    def test_old_current_capture_does_not_claim_verified_historical_snapshot(self):
        result = hf.predict(good_packet())
        self.assertFalse(result["provenance"]["strict_vintage_eligible"])
        self.assertFalse(result["provenance"]["source_authenticity_verified"])
        self.assertIn("historical_edition_not_verified", {x["code"] for x in result["validation"]["warnings"]})
        p = good_packet()
        p["sources"][0]["historical_snapshot_verified"] = True
        self.assertFalse(hf.predict(p)["provenance"]["strict_vintage_eligible"])

    def test_unverified_and_coincident_curator_labels_do_not_prove_intent(self):
        p = good_packet()
        p["evidence"][0]["verification"] = "unverified"
        self.assertIn("unverified_curated_statement", self.reasons(p))
        p = packet()
        add_evidence(p, "Example Pharma discussed AX-1 for demo disease; another company plans to submit a regulatory application in 2002.")
        self.assertIsNone(self.action(p))
        self.assertIn("literal_company_intention_rule_not_satisfied", self.reasons(p))

    def test_company_asset_indication_and_issuer_mismatches_hold(self):
        for field in ("company_id", "asset_id", "indication_id"):
            p = good_packet()
            p["evidence"][0][field] = "other"
            self.assertIsNone(self.action(p))
        p = good_packet()
        p["sources"][0]["issuer_id"] = "company:other"
        self.assertIn("source_issuer_target_mismatch", self.reasons(p))

    def test_regulator_approval_or_paper_not_company_intention(self):
        for source_type in ("regulator_document", "primary_publication"):
            p = good_packet()
            p["sources"][0]["source_type"] = source_type
            self.assertIsNone(self.action(p))
            self.assertIn("company_intention_requires_official_source", self.reasons(p))

    def test_explicit_alias_allowed_without_automatic_entity_invention(self):
        p = good_packet()
        p["target"]["asset_name"] = "example molecule"
        self.assertIsNone(self.action(p))
        p["target"]["asset_aliases"] = ["AX-1"]
        self.assertEqual(self.action(p), "advance")

    def test_different_action_object_in_same_sentence_cannot_pass(self):
        p = packet()
        add_evidence(p, "Example Pharma plans to submit a regulatory application for AX-2 and study AX-1 for demo disease in 2002.")
        self.assertIsNone(self.action(p))

    def test_negated_speculative_and_completed_plans_do_not_pass(self):
        for phrase in ("does not plan to", "may", "could", "has submitted", "is considering whether to"):
            p = packet()
            add_evidence(p, PLAN.replace("plans to submit", phrase + " submit"))
            self.assertIsNone(self.action(p))
        p = good_packet()
        p["evidence"][0]["statement_status"] = "completed"
        self.assertIn("completed_or_unclassified_action_not_forecast", self.reasons(p))

    def test_unrepresented_condition_cannot_be_dropped(self):
        p = packet()
        add_evidence(p, PLAN[:-1] + " if AX101 meets its primary endpoint.")
        self.assertIsNone(self.action(p))

    def test_typed_direction_cannot_override_literal_action(self):
        p = good_packet()
        p["evidence"][0]["action"] = "stop"
        self.assertIn("action_label_contradicts_source_rule", self.reasons(p))
        p = good_packet()
        p["evidence"][0]["action_type"] = "discontinue_development"
        p["target"]["action_scope"] = "development"
        p["evidence"][0]["action"] = "stop"
        self.assertIsNone(self.action(p))

    def test_company_stop_requires_explicit_stop_plan(self):
        p = packet()
        p["target"]["action_scope"] = "development"
        add_evidence(p, "Example Pharma will discontinue development of AX-1 for demo disease in 2002.", action="stop", action_type="discontinue_development")
        self.assertEqual(self.action(p), "stop")

    def test_scope_mismatch_does_not_turn_submission_into_license(self):
        p = good_packet()
        p["target"]["action_scope"] = "licensing"
        self.assertIn("action_scope_mismatch", self.reasons(p))

    def test_primary_endpoint_positive_or_negative_alone_is_not_corporate_forecast(self):
        for value, verb in (("met", "met"), ("not_met", "did not meet")):
            p = packet()
            add_evidence(p, f"AX101 {verb} its primary endpoint for AX-1 in demo disease.", kind="clinical_primary_endpoint", value=value)
            result = hf.predict(p)
            self.assertIsNone(result["corporate_prediction"]["action"])
            self.assertEqual(result["clinical_evidence"][0]["value"], value)
            if value == "not_met":
                self.assertIn("review_failed_primary_endpoint", {x["code"] for x in result["scientific_recommendations"]})

    def test_nonzero_response_does_not_imply_prespecified_endpoint_met(self):
        p = packet()
        add_evidence(p, "AX101 reported a response rate of 25% for AX-1 in demo disease.", kind="clinical_primary_endpoint", value="met")
        result = hf.predict(p)
        self.assertEqual(result["clinical_evidence"], [])
        self.assertIsNone(result["corporate_prediction"]["action"])

    def test_future_clinical_outcome_does_not_use_old_source_date(self):
        p = condition_packet(observed="met")
        p["evidence"][1]["observed_at"] = "2002-01-01"
        self.assertIsNone(self.action(p))
        self.assertIn("clinical_observation_date_missing_or_future", self.reasons(p))

    def test_partial_clinical_date_cannot_extend_beyond_source_availability(self):
        p = condition_packet(observed="met")
        p["evidence"][1]["observed_at"] = "2001-12"
        self.assertIsNone(self.action(p))
        self.assertIn("clinical_observation_after_source_availability", self.reasons(p))

    def test_clinical_and_company_targets_remain_distinct(self):
        p = good_packet()
        add_evidence(p, "AX101 did not meet its primary endpoint for AX-1 in demo disease.", eid="E2", sid="S2", kind="clinical_primary_endpoint", value="not_met")
        result = hf.predict(p)
        self.assertEqual(result["corporate_prediction"]["action"], "advance")
        self.assertIsNone(result["corporate_prediction"]["investment_recommendation"])
        self.assertIn("review_failed_primary_endpoint", {x["code"] for x in result["scientific_recommendations"]})

    def test_safety_signal_adds_review_but_never_manufactures_stop(self):
        p = packet()
        add_evidence(p, "AX101 reported serious adverse events for AX-1 in demo disease.", kind="clinical_safety_signal", value="present")
        result = hf.predict(p)
        self.assertIsNone(result["corporate_prediction"]["action"])
        self.assertIn("review_safety_signal", {x["code"] for x in result["scientific_recommendations"]})

    def test_conditional_plan_requires_bound_observed_condition(self):
        self.assertIsNone(self.action(condition_packet()))
        self.assertIsNone(self.action(condition_packet(observed="not_met")))
        self.assertEqual(self.action(condition_packet(observed="met")), "advance")
        p = condition_packet(observed="met")
        p["evidence"][1]["study_id"] = "study:OTHER"
        self.assertIsNone(self.action(p))

    def test_negative_condition_is_distinct_from_positive_condition(self):
        self.assertEqual(self.action(condition_packet(expected="not_met", observed="not_met")), "advance")
        self.assertIsNone(self.action(condition_packet(expected="not_met", observed="met")))

    def test_conflicting_clinical_records_cannot_cherry_pick_condition(self):
        p = condition_packet(observed="met")
        add_evidence(p, "AX101 did not meet its primary endpoint for AX-1 in demo disease.", eid="E3", sid="S3", kind="clinical_primary_endpoint", value="not_met")
        result = hf.predict(p)
        self.assertIsNone(result["corporate_prediction"]["action"])
        self.assertEqual(result["corporate_prediction"]["condition_status"][0]["status"], "conflicting_observations")

    def test_malformed_conditional_link_does_not_raise(self):
        p = condition_packet(observed="met")
        p["evidence"][0]["condition"]["evidence_id"] = []
        self.assertIsNone(self.action(p))
        self.assertIn("condition_evidence_id_invalid", self.reasons(p))

    def test_conflicting_company_plans_abstain_without_latest_selection(self):
        p = good_packet()
        add_evidence(p, "Example Pharma plans to withdraw its regulatory application for AX-1 for demo disease in 2002.", eid="E2", sid="S2", action="stop", action_type="withdraw_application")
        p["sources"][1].update(published_at="2001-12-20", available_at="2001-12-20")
        self.assertIsNone(self.action(p))
        self.assertIn("conflicting_company_intentions", self.reasons(p))

    def test_source_removal_is_measured_rule_sensitivity_not_probability(self):
        result = hf.predict(good_packet())
        scenario = result["scenario_sensitivity"]["scenarios"][0]
        self.assertEqual(scenario["type"], "evidence_removal")
        self.assertIsNone(scenario["action"])
        self.assertTrue(scenario["differs_from_baseline"])
        self.assertFalse(result["scenario_sensitivity"]["causal_identification_claimed"])

    def test_hypothetical_conditions_never_modify_baseline_observations(self):
        p = condition_packet()
        result = hf.predict(p)
        self.assertIsNone(result["corporate_prediction"]["action"])
        self.assertEqual(result["clinical_evidence"], [])
        scenarios = result["scenario_sensitivity"]["scenarios"]
        self.assertEqual([x["action"] for x in scenarios], ["advance", None])
        self.assertTrue(all(x["type"] == "hypothetical_condition_not_observed" for x in scenarios))

    def test_horizon_bounds_come_from_literal_time_expression(self):
        p = good_packet()
        p["evidence"][0]["timeframe"]["end"] = "2002-06-30"
        self.assertIn("timeframe_bounds_not_source_derived", self.reasons(p))
        p = good_packet()
        p["target"]["horizon"]["end"] = "2002-06-30"
        self.assertIn("plan_window_not_contained_in_target_horizon", self.reasons(p))

    def test_quarter_half_deadline_preserve_interval_not_exact_date(self):
        windows = [("in Q2 2002", "2002-04-01", "2002-06-30"), ("in the second half of 2002", "2002-07-01", "2002-12-31"), ("by 2002-06-30", "2002-01-01", "2002-06-30")]
        for phrase, start, end in windows:
            p = packet()
            add_evidence(p, PLAN.replace("in 2002", phrase), timeframe={"text": phrase, "start": start, "end": end})
            self.assertEqual(self.action(p), "advance")

    def test_past_window_and_prospective_relabelling_cannot_pass(self):
        p = good_packet()
        p["mode"] = "prospective"
        self.assertIn("prospective_window_already_started", self.reasons(p))
        p = good_packet()
        p["evidence"][0]["timeframe"] = {"text": "in 2001", "start": "2001-01-01", "end": "2001-12-31"}
        self.assertIn("plan_window_not_strictly_future_at_cutoff", self.reasons(p))

    def test_future_prospective_packet_keeps_unvalidated_status(self):
        p = good_packet()
        p["mode"], p["cutoff"] = "prospective", "2026-12-04"
        p["target"]["horizon"] = {"start": "2027-01-01", "end": "2027-12-31"}
        text = PLAN.replace("2002", "2027")
        p["sources"][0].update(text=text, sha256=hf.sha256_text(text), published_at="2026-12-01", available_at="2026-12-01")
        p["evidence"][0].update(source_sha256=hf.sha256_text(text), quote={"start": 0, "end": len(text), "text": text}, timeframe={"text": "in 2027", "start": "2027-01-01", "end": "2027-12-31"})
        result = hf.predict(p)
        self.assertEqual(result["corporate_prediction"]["action"], "advance")
        self.assertFalse(result["provenance"]["prospective_accuracy_validated"])

    def test_duplicate_ids_and_missing_sources_close_packet(self):
        p = good_packet()
        p["evidence"].append(copy.deepcopy(p["evidence"][0]))
        self.assertIn("duplicate_evidence_id", self.reasons(p))
        p = good_packet()
        p["sources"].append(copy.deepcopy(p["sources"][0]))
        self.assertIn("duplicate_source_id", self.reasons(p))
        p = good_packet()
        p["evidence"][0]["source_id"] = "missing"
        self.assertIn("evidence_source_missing", self.reasons(p))

    def test_policy_identity_is_reproducible_not_input_controlled(self):
        result = hf.predict(good_packet())
        self.assertEqual(result["policy_sha256"], hf.sha256_text(hf._canonical(hf.POLICY)))
        self.assertEqual(result["policy_version"], "announced-intent-baseline-1.0")


if __name__ == "__main__":
    unittest.main()
