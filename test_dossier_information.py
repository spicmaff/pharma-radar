"""Offline contract checks for compact, non-admitting result information."""
from copy import deepcopy
import json
import socket
import unittest
from unittest.mock import patch

from dossier_information import build_information, MAX_GAPS
from result_dossier_contract import build_result_dossier, validate_result_dossier


def view(specs=()):
    data = build_result_dossier({
        "key": "fixture-candidate", "name": "Synthetic projection control",
        "research_scope": {"query": {"end": "2026-12-04"}},
    }, run_id="fixture-run")
    template = deepcopy(data["results"][0])
    rows = []
    for index, spec in enumerate(specs):
        row = deepcopy(template)
        row.update(id="result-control-" + str(index), metric="test_metric",
                   title="Recorded control", kind="observed", value=1, unit="ratio",
                   uncertainty=None, limitations=[], attributes={},
                   validation={"status": "source_reported", "metrics": {}, "protocol": {}, "limitations": []},
                   missing=[])
        spec = deepcopy(spec)
        scope_updates = spec.pop("scope_updates", {})
        row.update(spec)
        row["scope"].update(scope_updates)
        if row.get("value") is None and not row["missing"]:
            row["missing"] = [{"field": "value", "reason": "Control value not recorded"}]
        rows.append(row)
    data["results"] = rows
    data["sections"] = {key: [] for key in ("results", "models", "economy")}
    for row in rows:
        section = "models" if row["kind"] in ("forecast", "llm_assessment") else "economy" if row["kind"] == "scenario" else "results"
        data["sections"][section].append(row["id"])
    data.pop("section_summary", None)
    data["missing"] = []
    validate_result_dossier(data)
    return data


class DossierInformationTests(unittest.TestCase):
    def test_existing_adapter_view_no_mutation_or_shared_output(self):
        raw = {
            "key": "fixture", "name": "Source-bound shape control",
            "research_scope": {"query": {"end": "2026-12-04"}},
            "clinical": [{"nct": "NCT00000001", "registry_observations": {
                "schema": "ctgov-published-groups/1", "source_url": "https://clinicaltrials.gov/study/NCT00000001",
                "source_sha256": "a" * 64, "record_version": "control", "as_of": "2026-12-04",
                "safety_groups": [{"group_id": "G1", "affected": 2, "at_risk": 10,
                    "unit": "participants", "timeframe": "12 weeks", "population": "control population"}]}}],
        }
        data = build_result_dossier(raw, run_id="fixture-run")
        validate_result_dossier(data)
        before = deepcopy(data)
        result = build_information(data)
        self.assertEqual(data, before)
        risk = next(r for r in result["key_results"] if r["metric"] == "single_group_proportion")
        self.assertEqual(risk["value"], .2)
        self.assertEqual(risk["context"]["denominator"]["value"], 10)
        self.assertEqual(risk["scope"]["time"]["period"], "12 weeks")
        risk["scope"]["time"]["period"] = "mutated output"
        self.assertEqual(data, before)
        self.assertFalse(result["recalculated"])
        self.assertFalse(result["decision_eligibility_changed"])
        self.assertFalse(result["scientific_validation"])

    def test_kind_counts_preserve_null_zero_and_boolean(self):
        data = view([
            {"kind": "observed", "value": 0},
            {"kind": "derived", "value": None},
            {"kind": "scenario", "value": 2},
            {"kind": "forecast", "value": 3},
            {"kind": "llm_assessment", "value": "A model suggestion"},
            {"kind": "observed", "value": False, "unit": None},
        ])
        result = build_information(data)
        self.assertEqual(result["overview"]["result_rows"], 6)
        self.assertEqual(result["overview"]["available_values"], 5)
        self.assertEqual(result["overview"]["missing_values"], 1)
        self.assertEqual(result["overview"]["numeric_values"], 3)
        self.assertEqual(set(result["overview"]["by_kind"]), {"observed", "derived", "scenario", "forecast", "llm_assessment"})
        self.assertIn(0, [r["value"] for r in result["key_results"]])
        self.assertTrue(all(type(r["value"]) in (int, float) for r in result["key_results"]))

    def test_effects_and_harm_precede_enrollment_without_effect_ranking(self):
        specs = [{"metric": "enrollment", "value": 10000, "unit": "participants"}]
        specs += [{"metric": "reported_contrast", "value": v,
                   "scope_updates": {"outcome": "Outcome " + str(i)}} for i, v in enumerate([8, .01, 3, 4, 5, 6, 7])]
        specs += [{"metric": "single_group_proportion", "kind": "derived", "value": .3,
                   "scope_updates": {"outcome": "participants_with_serious_adverse_events"}}]
        result = build_information(view(specs))
        self.assertEqual(len(result["key_results"]), 6)
        self.assertEqual(result["key_results"][0]["value"], 8)  # Original order, not strongest effect.
        self.assertEqual(result["key_results"][1]["metric"], "single_group_proportion")
        self.assertNotIn("enrollment", [r["metric"] for r in result["key_results"]])
        self.assertEqual(result["key_results_label"], "Показатели для чтения")

    def test_scope_and_interval_are_preserved_not_pooled(self):
        interval = {"kind": "credible_interval", "lower": .4, "upper": 2.4, "level": .9, "method": "recorded"}
        data = view([
            {"metric": "risk_ratio", "value": .8, "uncertainty": interval, "limitations": ["Unverified orientation"],
             "scope_updates": {"population": "Adults", "time": {"as_of": "2026-12-04", "period": "4 weeks"}}},
            {"metric": "risk_ratio", "value": 1.8, "uncertainty": interval, "limitations": ["Different follow-up"],
             "scope_updates": {"population": "Children", "time": {"as_of": "2026-12-04", "period": "1 year"}}},
        ])
        result = build_information(data)
        self.assertEqual(result["overview"]["scope_groups"], 2)
        for actual, source in zip(result["key_results"], data["results"]):
            self.assertEqual(actual["scope"], source["scope"])
            self.assertEqual(actual["uncertainty"], source["uncertainty"])
            self.assertEqual(actual["limitations"], source["limitations"])
            self.assertEqual(actual["eligibility"], source["eligibility"])
            self.assertEqual(actual["provenance"], source["provenance"])

    def test_control_endpoint_keeps_its_arm_without_candidate_attribution(self):
        data = view([{"metric": "published_endpoint", "value": 20,
            "title": "Recorded response", "unit": "percent",
            "scope_updates": {"group_ids": ["CG"], "intervention": None, "comparator": None},
            "attributes": {"arm": "Active comparator", "analysis_set": "Comparator ITT",
                "category": "CONTROL", "estimand": "source-reported", "time_origin": "randomization",
                "source_flags": {"decision_eligible": False}}}])
        row = build_information(data)["key_results"][0]
        self.assertEqual(row["context"]["arm"], "Active comparator")
        self.assertEqual(row["context"]["analysis_set"], "Comparator ITT")
        self.assertEqual(row["context"]["category"], "CONTROL")
        self.assertEqual(row["context"]["time_origin"], "randomization")
        self.assertIsNone(row["scope"]["intervention"])
        self.assertFalse(row["context"]["source_flags"]["decision_eligible"])

    def test_clinical_calculation_preserves_group_count_units_and_claims(self):
        counts = [{"affected": 3, "at_risk": 40, "unit": "participants"},
                  {"affected": 7, "at_risk": 36, "unit": "participants"}]
        data = view([{"metric": "risk_ratio", "kind": "derived", "value": .386,
            "attributes": {"input_count_units": counts, "input_claim_ids": ["claim-a", "claim-b"],
                "input_scope_binding": "all_recorded", "input_scopes": [{"population": "A"}, {"population": "B"}]}}])
        context = build_information(data)["key_results"][0]["context"]
        self.assertEqual(context["input_count_units"], counts)
        self.assertEqual(context["input_claim_ids"], ["claim-a", "claim-b"])
        self.assertEqual(context["input_scopes"], data["results"][0]["attributes"]["input_scopes"])

    def test_generic_response_proportion_does_not_take_explicit_harm_slot(self):
        specs = [{"metric": "reported_contrast", "value": 1.2,
                  "scope_updates": {"outcome": "Efficacy " + str(i)}} for i in range(8)]
        specs += [{"metric": "proportion", "kind": "derived", "value": .8,
                   "scope_updates": {"outcome": "Overall response rate"}},
                  {"metric": "single_group_proportion", "kind": "derived", "value": .3,
                   "scope_updates": {"outcome": "participants_with_serious_adverse_events"}}]
        result = build_information(view(specs))
        self.assertEqual(result["key_results"][1]["scope"]["outcome"], "participants_with_serious_adverse_events")
        self.assertEqual(result["key_results"][1]["value"], .3)
        self.assertEqual(result["key_results"][0]["metric"], "reported_contrast")

    def test_missing_interval_is_not_created(self):
        data = view([{"metric": "risk_ratio", "value": 1.4, "unit": None,
                      "missing": [{"field": "unit", "reason": "No recorded unit"},
                                  {"field": "uncertainty", "reason": "No recorded interval"}]}])
        result = build_information(data)
        self.assertIsNone(result["key_results"][0]["uncertainty"])
        self.assertIsNone(result["key_results"][0]["unit"])
        self.assertEqual(result["overview"]["uncertainty_rows"], 0)
        self.assertEqual(result["gaps_total"], 2)

    def test_execution_uses_receipts_not_result_count_or_catalog(self):
        data = view([{"metric": "risk_ratio", "value": .9}])
        data["execution"]["saved_summary"] = {
            "schema": "execution-summary/1", "state": "partial", "summary": "Recorded technical execution",
            "counts": {"known": True, "required": 2, "completed": 1, "open": 1, "by_status": {"completed": 1, "missing_inputs": 1}},
            "items": [
                {"id": "c1", "kind": "calculation", "required": True, "status": "completed", "label": "Calculated"},
                {"id": "c2", "kind": "calculation", "required": True, "status": "missing_inputs", "reason": "No denominator"},
                {"id": "native:model:0", "kind": "model_review", "status": "reply_received"},
                {"id": "native:model:1", "kind": "model_review", "status": "reused", "reason": "No new model call"},
            ],
        }
        result = build_information(data)
        self.assertEqual(result["execution"]["counts"]["required"], 2)
        self.assertEqual(result["execution"]["counts"]["completed"], 1)
        self.assertEqual(result["execution"]["items"][0]["id"], "c2")
        self.assertEqual(result["execution"]["model_records_total"], 2)
        self.assertEqual(result["execution"]["model_records"][1]["status"], "reused")
        self.assertEqual(result["overview"]["result_rows"], 1)

    def test_native_model_attempt_without_prediction_is_not_called_absent(self):
        data = view([])
        data["execution"]["model"] = {"status": "replaced_by_native", "model_calls": 3}
        data["execution"]["native"] = {"status": "completed", "model_calls": 3}
        result = build_information(data)
        self.assertEqual(result["execution"]["native"]["model_calls"], 3)
        self.assertEqual(result["execution"]["model_status"], "replaced_by_native")
        self.assertEqual(result["execution"]["native_status"], "completed")
        self.assertEqual(result["execution"]["status"], "unknown")
        self.assertIsNone(result["execution"]["counts"]["completed"])
        self.assertEqual(result["overview"]["by_kind"]["forecast"]["rows"], 0)
        self.assertEqual(result["key_results"], [])

    def test_unknown_execution_stays_unknown(self):
        result = build_information(view([]))
        self.assertEqual(result["execution"]["status"], "unknown")
        self.assertEqual(result["execution"]["model_status"], "unknown")
        self.assertIsNone(result["execution"]["items_total"])
        self.assertEqual(result["execution"]["counts"]["required"], None)
        self.assertFalse(result["coverage"]["present"])
        self.assertIsNone(result["coverage"]["source_count"])

    def test_actionable_next_steps_are_preserved_with_limits(self):
        data = view([])
        tasks = [dict(id=str(i), domain="clinical", question="Check endpoint", action="Read source",
                      missing_input="Group denominator", acceptance=["Exact group", "Same timepoint"],
                      target_sources=["source-a"], priority_basis="saved requirement",
                      provenance={"source_path": "/unified_decision/tasks/" + str(i)},
                      automatic_external_action=False) for i in range(9)]
        data["next_steps"] = {"schema": "dossier-next-steps/1", "status": "recorded",
                              "total_recorded": 9, "items": tasks, "truncated": False, "limitations": []}
        result = build_information(data)
        self.assertEqual(len(result["next_steps"]), 6)
        for key in ("question", "action", "missing_input", "acceptance", "target_sources", "provenance"):
            self.assertEqual(result["next_steps"][0][key], tasks[0][key])
        self.assertEqual(result["next_steps_meta"]["total_recorded"], 9)
        self.assertTrue(result["next_steps_meta"]["truncated"])
        self.assertFalse(result["next_steps"][0]["automatic_external_action"])

    def test_upstream_task_missing_and_truncation_markers_survive(self):
        data = view([])
        data["next_steps"] = {"status": "partial", "total_recorded": 2, "truncated": True,
            "withheld": [{"source_index": 1, "reason": "Incomplete saved task"}],
            "items": [{"id": "partial-task", "question": "Q" * 1100, "acceptance": [],
                       "target_sources": ["recorded source"], "missing_fields": ["acceptance"],
                       "truncated_fields": ["target_sources"], "source": {"path": "unified_decision.research_tasks", "index": 0}}]}
        result = build_information(data)
        item = result["next_steps"][0]
        self.assertEqual(item["acceptance"], [])
        self.assertEqual(item["missing_fields"], ["acceptance"])
        self.assertEqual(set(item["truncated_fields"]), {"target_sources", "question"})
        self.assertEqual(result["next_steps_meta"]["withheld"][0]["source_index"], 1)
        self.assertTrue(result["next_steps_meta"]["truncated"])

    def test_coverage_rows_not_integrated_databases_or_world_recall(self):
        data = view([])
        data["search_coverage"] = {"schema": "dossier-search-coverage/1", "status": "recorded",
            "scope": "whole_query_before_candidate_selection", "recorded_status": "partial",
            "sources": [{"source": "ctgov"}, {"source": "ctgov"}], "lanes": [{}, {}, {}],
            "projection": {"truncated": True}, "world_recall": None}
        result = build_information(data)["coverage"]
        self.assertTrue(result["present"])
        self.assertEqual(result["source_record_rows"], 2)
        self.assertEqual(result["lane_rows"], 3)
        self.assertIsNone(result["source_count"])
        self.assertTrue(result["truncated"])
        data["search_coverage"]["status"] = "not_recorded"
        self.assertFalse(build_information(data)["coverage"]["present"])

    def test_gap_dedup_never_merges_different_result_scopes(self):
        specs = [{"value": None, "scope_updates": {"population": "P" + str(i)},
                  "missing": [{"field": "value", "reason": "Not recorded"}]} for i in range(12)]
        result = build_information(view(specs))
        self.assertEqual(result["gaps_total"], 12)
        self.assertEqual(len(result["gaps"]), MAX_GAPS)
        self.assertTrue(result["gaps_truncated"])
        self.assertEqual(len({r["result_id"] for r in result["gaps"]}), MAX_GAPS)

    def test_large_numeric_context_uses_reference_not_dangerous_truncation(self):
        data = view([{"metric": "risk_ratio", "value": .5, "scope_updates": {"population": "P" * 17000}}])
        result = build_information(data)
        self.assertEqual(result["key_results"], [])
        self.assertEqual(result["limits"]["oversized_result_refs"], ["result-control-0"])
        self.assertFalse(result["limits"]["result_context_truncated"])

    def test_input_rejection_does_not_promote_or_coerce(self):
        for mutation in (
                lambda d: d.update(schema_version="raw-card"),
                lambda d: d["results"][0].update(value=float("nan")),
                lambda d: d["results"][0]["eligibility"].update(decision_eligible=True),
                lambda d: d["results"][0]["provenance"][0].update(source_id="foreign"),
                lambda d: d["results"].append(deepcopy(d["results"][0]))):
            data = view([{}])
            mutation(data)
            with self.assertRaises(ValueError):
                build_information(data)
        data = view([])
        data["cycle"] = data
        with self.assertRaises(ValueError):
            build_information(data)

    def test_depth_and_result_preview_bounds(self):
        data = view([{}])
        for bad in (-1, 7, True, 1.0):
            with self.assertRaises(ValueError):
                build_information(data, max_results=bad)
        self.assertEqual(build_information(data, max_results=0)["key_results"], [])
        nested = {}
        data["nested"] = nested
        for _ in range(50):
            nested["more"] = {}
            nested = nested["more"]
        with self.assertRaises(ValueError):
            build_information(data)

    def test_no_files_network_or_scientific_execution_and_deterministic(self):
        data = view([{"metric": "reported_contrast", "value": 1.2}])
        with patch("builtins.open", side_effect=AssertionError("file access")), \
             patch.object(socket, "socket", side_effect=AssertionError("network access")):
            first = build_information(data)
            second = build_information(deepcopy(data))
        self.assertEqual(first, second)
        self.assertEqual(json.loads(json.dumps(first, ensure_ascii=False)), first)
        self.assertNotIn("quality_score", first)
        self.assertNotIn("benefit", first)

    def test_text_preview_truncation_is_explicit_with_original_reference(self):
        data = view([])
        data["next_steps"] = {"status": "recorded", "total_recorded": 1,
                              "items": [{"id": "long", "question": "Q" * 1100, "source_path": "/tasks/0"}]}
        result = build_information(data)
        self.assertEqual(result["next_steps"][0]["source_path"], "/tasks/0")
        self.assertIn("question", result["next_steps"][0]["truncated_fields"])


if __name__ == "__main__":
    unittest.main()
