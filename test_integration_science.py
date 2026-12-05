"""Integration tests. All added observations and payoffs are SYNTHETIC.

These tests exercise actual guarded engines and the finalizer; they are not
clinical validation, market forecasts or comparisons with ChatGPT.
"""
from copy import deepcopy
import json
import math
import unittest
from unittest.mock import patch

import clinical_intelligence as clinical
import commercial_intelligence as commercial
from commercial_bridge import scope_for_card
from commercial_examples import synthetic_case
from quality_check import digest
import science_runtime as runtime
import unified_decision as unified
from test_clinical_intelligence import prepared, N
from test_clinical_statistics import BINARY_GATES, META_GATES, NETWORK_GATES, SURVIVAL_GATES
from test_commercial_evidence import course, price_payload


def prepared_card():
    a, s = prepared()
    clinical.attach(a, {N: s})
    return a


def request(card, tool, inputs, basis=False):
    r = dict(schema=runtime.SCHEMA, tool=tool, binding=runtime.request_binding(card), inputs=inputs)
    if basis:
        r["basis"] = dict(status="assumption", owner="synthetic_integration_test",
                          reason="Artificial numerical test, not drug evidence")
    return r


def bound_case(card):
    case = synthetic_case()
    case["scope"] = scope_for_card(card)
    return case


def expanded_scientific_card():
    """Import explicit synthetic, scoped observations through the public packet API."""
    card = prepared_card()
    population = card["clinical"][0]["conditions"]
    studies = [N, "NCT99999997", "NCT99999998"]
    for nct in studies[1:]:
        card["clinical"].append(dict(nct=nct, conditions=population, role="EXPERIMENTAL",
                                     cohort_status="in_scope"))
    source = deepcopy(card["clinical_intelligence"]["claims"][0]["source"])
    rows = []
    def add(kind, value, scope="candidate", nct=N):
        rows.append(dict(kind=kind, scope=scope, study=nct, population=population,
                         value=value, source=dict(source, locator="synthetic.integration." + str(len(rows)))))
    for arm, scope, events in (("T", "candidate", 12), ("C", "comparator", 4)):
        add("endpoint_proportion", dict(events=events, total=20, arm=arm, endpoint="ORR",
            event_type="benefit", timeframe="24 weeks", analysis_set="ITT", comparison=BINARY_GATES), scope)
    # This synthetic positive control declares its log-Wald construction in
    # the source value; a request flag alone cannot establish that method.
    add("contrast", dict(measure="HR", estimate=.5, ci_low=.4, ci_high=.625,
                        ci_pct=95, ci_method="log_wald", interval_valid=True, endpoint="OS"))
    for arm, scope, value in (("T", "candidate", .7), ("C", "comparator", .5)):
        add("published_endpoint", dict(metric="survival_probability", value=value, arm=arm,
            endpoint="OS", timeframe="12 months", timepoint_months=12, analysis_set="ITT",
            comparison=BINARY_GATES), scope)
    add("individual_time_to_event", dict(times=[1, 2, 2, 3], events=[1, 1, 0, 1]))
    add("individual_competing_risks", dict(times=[1, 2, 3, 4], event_codes=[1, 2, 1, 0]))
    for nct, value in zip(studies, (.2, .3, .4)):
        add("study_effect_estimate", dict(study_id=nct, effect=value, standard_error=.2, metric="logHR"), nct=nct)
    for nct, treatment, comparator, effect in ((studies[1], "A", "B", math.log(2)),
                                             (studies[2], "B", "C", math.log(3))):
        add("network_contrast", dict(study_id=nct, treatment=treatment, comparator=comparator,
                                     effect=effect, standard_error=.2, metric="logOR"), nct=nct)
    scope_hash = digest(card.get("research_scope") or dict(
        conditions=card.get("conditions"), clinical=[c.get("nct") for c in card["clinical"]]))
    packet = dict(schema="clinical-research-packet/1", curator="synthetic_integration_test",
                  public_sources_only=True, binding=dict(asset=card["key"], as_of=runtime.request_binding(card)["as_of"],
                  scope_hash=scope_hash), claims=rows)
    return clinical.apply_research_packet(card, packet)


class IntegrationScientificExecution(unittest.TestCase):
    def setUp(self):
        runtime.clear_cache()

    def test_finalization_is_copy_and_does_not_make_network_or_model_calls(self):
        original, study = prepared()
        before = deepcopy(original)
        with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
            out = unified.finalize_card(original, {N: study})
        self.assertEqual(original, before)
        self.assertEqual(out["metrics"], original["metrics"])
        self.assertTrue(out["unified_decision"]["clinical"]["contract_valid"])
        self.assertEqual(out["science_runtime"]["model_calls"], 0)
        self.assertEqual(out["science_runtime"]["external_requests"], 0)
        self.assertTrue(any(e["tool"] == "commercial.evaluate" and e["invoked"]
                            for e in out["science_runtime"]["executions"]))
        json.dumps(out, allow_nan=False)


    def test_validation_execution_is_bound_on_cold_and_cached_paths(self):
        card = prepared_card()
        first = unified.finalize_card(card)
        second = unified.finalize_card(card)
        cold = next(e for e in first["science_runtime"]["executions"]
                    if e["tool"] == "clinical.validate_contract")
        warm = next(e for e in second["science_runtime"]["executions"]
                    if e["tool"] == "clinical.validate_contract")
        self.assertEqual(cold["status"], "invoked")
        self.assertEqual(warm["status"], "cached")
        self.assertTrue(cold["invoked"])
        self.assertFalse(warm["invoked"])
        self.assertEqual(cold["input_schema"], "clinical-validation-input/1")
        for field in ("input_sha256", "result_sha256", "method_manifest_sha256"):
            self.assertRegex(cold[field], r"^[0-9a-f]{64}$")
            self.assertEqual(cold[field], warm[field])
        for output in (first, second):
            for receipt in output["science_runtime"]["executions"]:
                if receipt["status"] in {"invoked", "cached"}:
                    for field in ("input_sha256", "result_sha256", "method_manifest_sha256"):
                        self.assertRegex(receipt[field], r"^[0-9a-f]{64}$", receipt["tool"])

    def test_validation_receipt_reconstructs_after_research_trace_sealing(self):
        from decision_hub import seal_research_trace, RESEARCH_TRACE_BINDING
        card = prepared_card()
        card.update(aliases=[card["name"]], inputs=[], industry={}, economics={}, checks=[])
        first = unified.finalize_card(card)
        sealed = seal_research_trace(deepcopy(first))
        self.assertIn(RESEARCH_TRACE_BINDING, sealed["evidence"])
        second = unified.finalize_card(sealed)
        cold = next(e for e in first["science_runtime"]["executions"]
                    if e["tool"] == "clinical.validate_contract")
        warm = next(e for e in second["science_runtime"]["executions"]
                    if e["tool"] == "clinical.validate_contract")
        self.assertEqual(warm["status"], "cached")
        self.assertEqual(cold["input_sha256"], warm["input_sha256"])
        self.assertEqual(cold["result_sha256"], warm["result_sha256"])
        self.assertEqual(warm["cache_scope"], "validation_only")

    def test_validation_binding_changes_and_rejects_changed_source_evidence(self):
        card = prepared_card()
        accepted = unified.finalize_card(card)
        altered = deepcopy(card)
        altered["evidence"]["claims"].clear()
        rejected = unified.finalize_card(altered)
        before = next(e for e in accepted["science_runtime"]["executions"]
                      if e["tool"] == "clinical.validate_contract")
        after = next(e for e in rejected["science_runtime"]["executions"]
                     if e["tool"] == "clinical.validate_contract")
        self.assertEqual(after["status"], "blocked")
        self.assertEqual(after["outcome"], "rejected")
        self.assertFalse(after["invoked"])
        self.assertNotEqual(before["input_sha256"], after["input_sha256"])
        self.assertNotEqual(before["result_sha256"], after["result_sha256"])
        self.assertFalse(rejected["unified_decision"]["clinical"]["contract_valid"])


    def test_provisional_identity_is_a_decision_gate_and_changes_request_binding(self):
        card, study = prepared()
        clinical.attach(card, {N: study})
        initial = runtime.request_binding(card)
        card["normalization"] = dict(identity_status="provisional_legacy_group", canonical_id=None,
                                     manifest={"fixture": True}, bundle_sha256="b" * 64,
                                     resolution_ids=["synthetic-resolution"], effect_transfer_allowed=False)
        self.assertNotEqual(initial, runtime.request_binding(card))
        self.assertFalse(runtime.verify_clinical(card)[0]["valid"])
        clinical.attach(card, {N: study})  # Explicit reconstruction binds the new identity context.
        out = unified.finalize_card(card)
        self.assertTrue(out["unified_decision"]["clinical"]["contract_valid"])
        self.assertTrue(all("normalization.canonical_identity_unresolved" in r["unresolved"]
                            for r in out["unified_decision"]["routes"]))
        self.assertIsNone(out["policy"].get("leader"))
        self.assertTrue(any(t["id"] == "normalization:identity" for t in out["unified_decision"]["research_tasks"]))
        card["normalization"].update(identity_status="resolved", canonical_id="synthetic-known-concept")
        self.assertFalse(runtime.verify_clinical(card)[0]["valid"])
        clinical.attach(card, {N: study})
        resolved = unified.finalize_card(card)
        self.assertTrue(resolved["unified_decision"]["clinical"]["contract_valid"])
        self.assertIsNone(resolved["unified_decision"]["identity"]["decision_gate"])
        self.assertFalse(resolved["unified_decision"]["identity"]["effect_transfer_allowed"])

    def test_requested_market_never_uses_an_implicit_russian_case(self):
        for markets in (["IT"], ["RU", "ES"], []):
            card = prepared_card()
            russian_case = bound_case(card)
            card.setdefault("research_scope", {}).setdefault("query", {})["semantic_query"] = {
                "retrieval": {"market_countries": markets, "countries": ["US"], "exclusions": []}}
            with patch("commercial_bridge.load_case", side_effect=AssertionError("RU defaults forbidden")):
                out = unified.finalize_card(card)
            self.assertNotIn("commercial", out)
            self.assertIsNone(out["unified_decision"]["economics"]["npv_rub"])
            self.assertFalse(out["unified_decision"]["market_scope"]["evaluation_allowed"])
            self.assertTrue(all("commercial.requested_market_inputs" in r["unresolved"]
                                for r in out["unified_decision"]["routes"]))
            with self.assertRaisesRegex(ValueError, "market_scope_not_supported"):
                scope_for_card(card)
            response = runtime.dispatch_request(card, request(card, "commercial.evaluate", {"case": russian_case}))
            self.assertFalse(response["ok"])
            self.assertEqual(response["receipt"]["status"], "blocked")
        card = prepared_card()
        card.setdefault("research_scope", {}).setdefault("query", {})["semantic_query"] = {
            "retrieval": {"market_countries": ["RU"], "countries": ["US"], "exclusions": [{"kind": "country", "value": "RU"}]}}
        self.assertTrue(runtime.market_scope(card)["evaluation_allowed"])
        for malformed in (None, {}, {"retrieval": []}):
            card["research_scope"]["query"]["semantic_query"] = malformed
            self.assertFalse(runtime.market_scope(card)["evaluation_allowed"])

    def test_existing_contract_cannot_be_overwritten_by_stale_studies(self):
        card = prepared_card()
        expected = deepcopy(card["clinical_intelligence"])
        with patch.object(clinical, "attach", side_effect=AssertionError("stale rebuild")):
            out = unified.finalize_card(card, {})
        self.assertEqual(out["clinical_intelligence"], expected)

    def test_changed_evidence_and_scope_do_not_reuse_old_contract(self):
        for field in ("evidence", "role", "cohort"):
            card = prepared_card()
            if field == "evidence":
                card["evidence"]["claims"].clear()
            elif field == "role":
                card["clinical"][0]["role"] = "ACTIVE_COMPARATOR"
            else:
                card["clinical"][0]["cohort_status"] = "mixed_indications"
            out = unified.finalize_card(card)
            self.assertFalse(out["unified_decision"]["clinical"]["contract_valid"], field)
            self.assertIsNone(out["policy"].get("leader"))

    def test_tampered_contract_saved_valid_flag_does_not_pass(self):
        card = prepared_card()
        card["clinical_intelligence"]["claims"][0]["value"]["forged"] = 1
        self.assertTrue(card["clinical_intelligence"]["evidence_validation"]["valid"])
        out = unified.finalize_card(card)
        self.assertFalse(out["unified_decision"]["clinical"]["contract_valid"])

    def test_deduplication_links_legacy_views_without_adding_evidence(self):
        card = prepared_card()
        base_id = card["evidence"]["claims"][0]["id"]
        card["quantitative_analysis"] = {"clinical": {"risks": [{"claim_id": base_id, "unit": "%"}],
            "design_scenarios": [{"study": N, "assumed_events": 0}]}}
        inventory = unified.observation_inventory(card, True)
        total_mentions = len(card["evidence"]["claims"]) + len(card["clinical_intelligence"]["claims"])
        self.assertLess(inventory["unique_observations"], total_mentions)
        self.assertTrue(any(len(o["views"]) == 2 for o in inventory["observations"]))
        self.assertEqual(inventory["quantitative_views"][0]["status"], "linked")
        self.assertFalse(inventory["quantitative_views"][0]["adds_independent_evidence"])
        self.assertFalse(inventory["design_scenarios"][0]["counted_as_observation"])

    def test_distinct_source_revisions_and_sparse_claims_are_not_merged(self):
        card = prepared_card()
        claim = deepcopy(card["evidence"]["claims"][0])
        count = unified.observation_inventory(card)["unique_observations"]
        claim["id"] = "distinct_revision"
        claim["source"]["version"] = "2026-01-01"
        card["evidence"]["claims"].append(claim)
        self.assertEqual(unified.observation_inventory(card)["unique_observations"], count + 1)
        sparse = {"study": N, "population": ["fixture"], "source": {}, "kind": "unknown", "value": {}}
        card["evidence"]["claims"].extend([dict(sparse, id="sparse1"), dict(sparse, id="sparse2")])
        self.assertEqual(unified.observation_inventory(card)["unique_observations"], count + 3)

    def test_clinical_blocker_wins_over_positive_economics_all_routes(self):
        card = prepared_card()
        card.setdefault("context", {})["stopped"] = True
        card["policy"] = {"leader": "own_development", "eligible_routes": ["own_development"],
            "text": "old favorable strategy", "scenarios": [{"id": "own_development", "robust": True,
            "admission": {"ready_for_review": True}}]}
        card["science_runtime"] = {"commercial_input": bound_case(card)}
        out = unified.finalize_card(card)
        self.assertGreater(out["commercial"]["finance"]["npv_rub"], 0)
        self.assertTrue(all(r["status"] == "blocked" for r in out["unified_decision"]["routes"]))
        self.assertIsNone(out["policy"]["leader"])
        self.assertEqual(out["policy"]["prior_text"], "old favorable strategy")
        self.assertFalse(out["policy"]["implementation"]["allowed"])

    def test_rights_and_other_route_financial_models_stay_distinct(self):
        card = prepared_card()
        case = bound_case(card)
        case = commercial.set_parameter(case, "gates.license_ru", False)
        card["science_runtime"] = {"commercial_input": case}
        out = unified.finalize_card(card)
        routes = {r["route"]: r for r in out["unified_decision"]["routes"]}
        self.assertIn("gate.license_ru", routes["license_import"]["blocked"])
        self.assertIn("commercial.own_route_case_required", routes["own_development"]["unresolved"])

    def test_empty_input_does_not_invent_npv_forecast_or_information_value(self):
        out = unified.finalize_card(prepared_card())
        self.assertIsNone(out["unified_decision"]["economics"]["npv_rub"])
        self.assertIsNone(out["unified_decision"]["forecast"]["success_probability"])
        self.assertFalse(out["unified_decision"]["forecast"]["validated"])
        self.assertIsNone(out["unified_decision"]["value_of_information"]["evsi_rub"])
        self.assertTrue(out["unified_decision"]["research_tasks"])
        self.assertTrue(all(t["expected_information_value_rub"] is None
                            for t in out["unified_decision"]["research_tasks"]))

    def test_advanced_tools_without_data_have_explicit_not_run_receipts(self):
        out = unified.finalize_card(prepared_card())
        rows = {r["tool"]: r for r in out["science_runtime"]["availability"]}
        for name in ("clinical.survival", "clinical.network_meta_analysis", "commercial.information_value"):
            self.assertFalse(rows[name]["invoked"])
            self.assertEqual(rows[name]["status"], "inapplicable")
            self.assertTrue(rows[name]["reason"])

    def test_scope_and_unknown_constraints_fail_closed(self):
        card = prepared_card()
        for change in ("scope", "input_field", "request_field"):
            r = request(card, "commercial.evaluate", {"case": bound_case(card)})
            if change == "scope":
                r["binding"]["as_of"] = "2025-01-01"
            elif change == "input_field":
                r["inputs"]["unrecognized_constraint"] = "must preserve"
            else:
                r["unrecognized_constraint"] = "must preserve"
            result = runtime.dispatch_request(card, r)
            self.assertFalse(result["ok"])
            self.assertEqual(result["receipt"]["status"], "blocked")

    def test_budget_and_invalid_batch_reject_without_silent_truncation(self):
        card = prepared_card()
        r = request(card, "commercial.uncertainty", {"case": bound_case(card), "parameters": {},
                    "n": runtime.MAX_MONTE_CARLO_DRAWS + 1, "seed": 1})
        from unittest.mock import patch
        with patch("commercial_intelligence.uncertainty") as calculator:
            response = runtime.dispatch_request(card, r)
            self.assertFalse(response["ok"])
            self.assertEqual(response["receipt"]["status"], "blocked")
            self.assertFalse(response["receipt"]["invoked"])
            calculator.assert_not_called()
        _, responses = runtime.execute_requests(card, [r] * (runtime.MAX_REQUESTS + 1))
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0]["receipt"]["tool"], "science.batch")
        card["science_requests"] = None
        self.assertEqual(unified.finalize_card(card)["scientific_tool_results"][0]["receipt"]["status"], "blocked")

    def test_incompatible_claims_abstain_inside_real_contract_dispatch(self):
        card = prepared_card()
        claim = card["clinical_intelligence"]["claims"][0]
        r = request(card, "clinical.survival", {"input_claim_ids": [claim["id"]], "parameters": {}})
        result = runtime.dispatch_request(card, r)
        self.assertTrue(result["ok"])
        self.assertEqual(result["receipt"]["status"], "invoked")
        self.assertEqual(result["receipt"]["outcome"], "abstained")
        self.assertIn("input_claim_kind_incompatible", result["result"]["calculation"]["result"]["reason_codes"])

    def test_all_nine_clinical_dispatches_execute_with_guarded_tagged_inputs(self):
        card = expanded_scientific_card()
        claims = card["clinical_intelligence"]["claims"]
        def ids(kind):
            return [c["id"] for c in claims if c["kind"] == kind and
                    str(c["source"]["locator"]).startswith("synthetic.integration.")]
        specs = {
            "binary_single": (ids("endpoint_proportion")[:1], {"ci_level": .9}),
            "binary_comparison": (ids("endpoint_proportion"), {"event_type": "benefit",
                "comparison": BINARY_GATES, "ci_level": .9}),
            "published_ratio": (ids("contrast"), {"metric": "HR", "ci_method": "log_wald"}),
            "landmark_comparison": (ids("published_endpoint"), {"time_horizon": "12 months",
                "comparison": BINARY_GATES, "standard_error_treatment": .03, "standard_error_control": .04}),
            "survival": (ids("individual_time_to_event"), {"horizons": [1, 2, 3], "tau": 3,
                "assumptions": SURVIVAL_GATES}),
            "competing_risks": (ids("individual_competing_risks"), {"event_of_interest": 1,
                "horizons": [3], "assumptions": SURVIVAL_GATES}),
            "meta_analysis": (ids("study_effect_estimate"), {"comparability": META_GATES}),
            "bayesian_meta_analysis": (ids("study_effect_estimate"), {"comparability": META_GATES,
                "mu_prior": {"mean": 0, "sd": 1}, "tau_prior_scale": .5}),
            "network_meta_analysis": (ids("network_contrast"), {"reference": "C", "assumptions": NETWORK_GATES}),
        }
        self.assertEqual(set(specs), set(runtime.CLINICAL_KINDS))
        for operation, (input_ids, parameters) in specs.items():
            with self.subTest(operation=operation):
                result = runtime.dispatch_request(card, request(card, "clinical." + operation,
                           dict(input_claim_ids=input_ids, parameters=parameters)))
                self.assertTrue(result["ok"], result["receipt"])
                self.assertTrue(result["receipt"]["invoked"])
                self.assertEqual(result["receipt"]["outcome"], "calculated", result["result"]["calculation"])
                self.assertTrue(clinical.validate_contract(result["result"]["contract"], recompute=True)["valid"])

    def test_all_thirteen_commercial_dispatches_reach_real_engines(self):
        card, case = prepared_card(), None
        case = bound_case(card)
        specs = {
            "evaluate": {"case": case},
            "sensitivity": {"case": case, "changes": {"inputs.net_price_rub": [30000]}},
            "uncertainty": {"case": case, "parameters": {"inputs.net_price_rub": {
                "distribution": "uniform", "low": 30000, "high": 40000, "unit": "RUB/unit"}}, "n": 8, "seed": 41},
            "range_scenarios": {"case": case, "ranges": {"inputs.net_price_rub": [30000, 40000]}},
            "information_value": {"states": {"good": .6, "bad": .4},
                "actions": {"invest": {"good": 100, "bad": -80}, "stop": {"good": 0, "bad": 0}},
                "signals": {"positive": {"good": .8, "bad": .2}, "negative": {"good": .2, "bad": .8}},
                "information_cost": 10, "payoff_unit": "RUB present value"},
            "real_option": {"tree": {"type": "decision", "month": 0, "cashflow": -5,
                "options": {"invest": {"type": "terminal", "month": 12, "cashflow": 20},
                            "stop": {"type": "terminal", "month": 0, "cashflow": 0}}},
                "annual_discount_rate": .1, "payoff_unit": "RUB", "valuation_month": 0},
            "portfolio": {"entries": [{"id": "synthetic-entry", "case": case, "budget_cost_rub": 10,
                "resources": {}, "requires": [], "exclusive_groups": [], "patient_group_ids": ["synthetic-cohort"]}],
                "budget": 20, "capacities": {}, "objective": "npv", "allow_conditional": True},
            "forecast_backtest": {"history": [{"period": i, "value": 10 + i * 2} for i in range(6)],
                "min_train": 3, "unit": "count", "observation_kind": "count"},
            "count_forecast": {"counts": [2, 4], "future_exposure": 2},
            "game": {"payoffs": {"ours": {"theirs": [10, 5]}}},
            "course_consumption": {"spec": course()},
            "price_terms": {"payload": price_payload(), "sku": "FIXTURE 56 tablets", "year": 2027},
            "population_funnel": {"base": 100, "conditional_factors": [
                {"label": "synthetic eligible", "denominator": "synthetic source population", "fraction": .2}]},
        }
        self.assertEqual(set(specs), set(runtime.COMMERCIAL_INPUTS))
        for operation, inputs in specs.items():
            with self.subTest(operation=operation):
                result = runtime.dispatch_request(card, request(card, "commercial." + operation, inputs,
                                                  basis="case" not in inputs))
                self.assertTrue(result["ok"], result["receipt"])
                self.assertTrue(result["receipt"]["invoked"])
                self.assertFalse(result["implementation_allowed"])
                self.assertEqual(result["evidence_class"], "conditional_computation_not_validated_forecast")
                result_status = result["result"].get("status") if isinstance(result["result"], dict) else None
                self.assertEqual(result["receipt"]["result_status"], result_status)
                self.assertEqual(result["receipt"]["outcome"], result_status or "evaluated")
                if operation == "information_value":
                    self.assertAlmostEqual(result["result"]["evsi"], 13.6)
                    self.assertAlmostEqual(result["result"]["enbs"], 3.6)

    def test_cache_is_method_and_request_bound_without_duplicate_claims(self):
        card = prepared_card()
        r = request(card, "commercial.evaluate", {"case": bound_case(card)})
        before = deepcopy(card)
        first = runtime.dispatch_request(card, r)
        second = runtime.dispatch_request(card, r)
        self.assertTrue(first["receipt"]["invoked"])
        self.assertFalse(second["receipt"]["invoked"])
        self.assertEqual(second["receipt"]["status"], "cached")
        self.assertEqual(first["result"], second["result"])
        self.assertEqual(card, before)
        calc = card["clinical_intelligence"]["calculations"][0]
        existing = runtime.dispatch_request(card, request(card, "clinical." + calc["operation"],
                   {"input_claim_ids": calc["input_claim_ids"], "parameters": calc["parameters"]}))
        self.assertTrue(existing["ok"])
        self.assertEqual(existing["receipt"]["status"], "retained")
        self.assertEqual(len(existing["result"]["contract"]["calculations"]),
                         len(card["clinical_intelligence"]["calculations"]))

    def test_voi_is_executed_when_inputs_present_and_never_uses_implicit_zero_cost(self):
        card = prepared_card()
        inputs = {"states": {"good": .6, "bad": .4},
            "actions": {"invest": {"good": 100, "bad": -80}, "stop": {"good": 0, "bad": 0}},
            "signals": {"positive": {"good": .8, "bad": .2}, "negative": {"good": .2, "bad": .8}},
            "information_cost": 10, "payoff_unit": "RUB present value"}
        r = request(card, "commercial.information_value", inputs, basis=True)
        card["science_requests"] = [r]
        out = unified.finalize_card(card)
        voi = out["unified_decision"]["value_of_information"]
        self.assertAlmostEqual(voi["evsi_rub"], 13.6)
        self.assertFalse(voi["validated_monetary_priority"])
        bad = deepcopy(r); del bad["inputs"]["information_cost"]
        self.assertFalse(runtime.dispatch_request(card, bad)["ok"])

    def test_future_sources_and_nan_basis_are_not_accepted(self):
        card = prepared_card()
        r = request(card, "commercial.count_forecast", {"counts": [2], "future_exposure": 1}, basis=True)
        r["basis"] = {"status": "observed", "owner": "synthetic", "reason": "test",
            "sources": [{"url": "https://example.invalid/synthetic", "locator": "row",
                "sha256": "a" * 64, "document_date": "2099-01-01",
                "available_by": "2099-01-01", "retrieved_at": "2099-01-01"}]}
        self.assertFalse(runtime.dispatch_request(card, r)["ok"])
        r = request(card, "commercial.count_forecast", {"counts": [float("nan")], "future_exposure": 1}, basis=True)
        self.assertFalse(runtime.dispatch_request(card, r)["ok"])

    def test_foreign_commercial_snapshot_is_quarantined(self):
        card = prepared_card()
        import commercial_bridge
        card = commercial_bridge.attach(card, bound_case(card))
        card["commercial"]["scope"]["cohort_id"] = "another"
        out = unified.finalize_card(card)
        self.assertNotIn("commercial", out)
        self.assertTrue(out["science_runtime"]["rejected_commercial_snapshot"])
        self.assertFalse(out["unified_decision"]["economics"]["case_replayed"])

    def test_export_escapes_user_controlled_text(self):
        out = unified.finalize_card(prepared_card())
        out["unified_decision"]["recommendation"]["text"] = "<script>alert(1)</script>"
        html = unified.render_html(out["unified_decision"])
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)


def receipt_main(destination):
    """Run the same suite and preserve actual dispatcher receipts for qualification."""
    from pathlib import Path
    import sys
    calls = []
    real_dispatch = runtime.dispatch_request
    def recorded(card, req):
        result = real_dispatch(card, req)
        calls.append(deepcopy(result["receipt"]))
        return result
    runtime.dispatch_request = recorded
    try:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(IntegrationScientificExecution)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    finally:
        runtime.dispatch_request = real_dispatch
    unusable = {"rejected", "unknown", "insufficient_inputs", "no_admissible_cases", "exact_solver_limit_exceeded", "abstained"}
    successful = sorted({r["tool"] for r in calls
                         if r["invoked"] and r["outcome"] not in unusable})
    calculated = sorted({r["tool"] for r in calls
                         if r["invoked"] and r["tool"].startswith("clinical.") and r["outcome"] == "calculated"})
    outcomes = {tool: sorted({r["outcome"] for r in calls if r["tool"] == tool and r["invoked"]})
                for tool in sorted({r["tool"] for r in calls})}
    expected = sorted(t["tool"] for t in runtime.tool_catalog()["tools"])
    payload = {"schema": "integration-science-validation/2",
               "evidence_class": "synthetic_engine_and_contract_integration_NOT_clinical_validation",
               "tests": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
               "expected_tools": expected, "clinical_calculated_tools": calculated,
               "invoked_tools_with_usable_fixture_outputs": successful, "outcomes_by_tool": outcomes,
               "all_22_tools_invoked_with_usable_fixture_outputs": successful == expected,
               "dispatcher_calls": calls, "method_manifest": runtime.method_manifest(),
               "test_sha256": __import__("hashlib").sha256(Path(__file__).read_bytes()).hexdigest(),
               "model_calls": 0, "external_requests": 0}
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 0 if result.wasSuccessful() and successful == expected else 1


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "--receipt":
        raise SystemExit(receipt_main(sys.argv[2]))
    unittest.main()
