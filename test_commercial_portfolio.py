"""Portfolio integration: all commercial quantities here are synthetic test data."""
from copy import deepcopy
import hashlib
import json
import unittest

import commercial_intelligence as ci
from commercial_examples import synthetic_case
from commercial_portfolio import portfolio_from_cases


def case(name, price=40000):
    c = synthetic_case()
    c["scope"].update(candidate_id=name, name="Synthetic "+name, cohort_id="cohort_"+name)
    return ci.set_parameter(c, "inputs.net_price_rub", price, "Synthetic price")


def entry(key, c=None, cost=10, resources=None, **extra):
    return {"id":key, "case":c if c is not None else case(key),
            "budget_cost_rub":cost, "resources":{} if resources is None else resources, **extra}


def observed_contract_case():
    """Type-admission fixture; no statement about a real source or real drug."""
    c = case("synthetic_observed_contract")
    c["sources"] = [{
        "id":"contract_test", "url":"local:synthetic-contract-test",
        "locator":"synthetic arithmetic witness; not real pharmaceutical data",
        "sha256":hashlib.sha256(b"synthetic arithmetic witness").hexdigest(),
        "document_date":"2026-01-01", "available_by":"2026-01-01", "retrieved_at":"2026-01-02"}]
    def typed(d):
        return {"value":deepcopy(d["value"]), "unit":d["unit"], "status":"observed",
                "source_ids":["contract_test"],
                "scope":dict(c["scope"], sku_id=c["sku"]["id"])}
    c["inputs"] = {k:typed(d) for k,d in c["inputs"].items()}
    c["gates"] = {k:typed(d) for k,d in c["gates"].items()}
    c["persistence"] = typed(c["persistence"])
    for channel in c["channels"]:
        channel["inputs"] = {k:typed(d) for k,d in channel["inputs"].items()}
    return c


def selected(r):
    return r["optimization"]["optimal"]["selected"]


class PortfolioCaseIntegration(unittest.TestCase):
    def call(self, entries, budget=10, capacities=None, **kwargs):
        return portfolio_from_cases(entries, budget, {} if capacities is None else capacities,
                                    objective=kwargs.pop("objective", "npv"), **kwargs)

    def test_default_does_not_promote_assumptions(self):
        r = self.call([entry("A")])
        self.assertEqual(selected(r), [])
        self.assertEqual(r["status"], "no_admissible_cases")
        codes = {x["code"] for x in r["excluded"][0]["exclusion_reasons"]}
        self.assertIn("assumed_gates_not_admitted", codes)
        self.assertIn("conditional_financial_inputs_not_admitted", codes)
        self.assertFalse(r["implementation_allowed"])
        conditional = self.call([entry("A")], allow_conditional=True)
        self.assertEqual(selected(conditional), ["A"])
        self.assertEqual(conditional["status"], "conditional")
        self.assertFalse(conditional["implementation_allowed"])

    def test_observed_type_contract_admits_but_never_validates_forecast(self):
        c = observed_contract_case()
        self.assertTrue(ci.evaluate_case(c)["source_backed_inputs"])
        r = self.call([entry("A", c)])
        self.assertEqual(selected(r), ["A"])
        self.assertEqual(r["admission_mode"], "source_backed_inputs_only")
        self.assertEqual(r["forecast_status"], "not_validated")
        self.assertFalse(r["implementation_allowed"])
        mixed = deepcopy(c)
        mixed["investment"] = [{"month":1,"amount":ci.assumption(1,"RUB","synthetic CAPEX")}]
        self.assertEqual(selected(self.call([entry("A", mixed)])), [])

    def test_price_rights_and_capacity_change_portfolio_via_actual_core(self):
        a, b = case("A",40000), case("B",38000)
        # Keep the opening cohort fixed while changing capacity later.
        a["opening_cohorts"] = [{"channel_id":"synthetic_payer", "age_months":0,
                                 "patients":ci.assumption(50,"patients","synthetic opening cohort")}]
        base = [entry("A", a),entry("B", b)]
        before = deepcopy(base)
        r = self.call(base, allow_conditional=True)
        self.assertEqual(selected(r),["A"])
        low = deepcopy(base)
        low[0]["case"] = ci.set_parameter(a,"inputs.net_price_rub",20000)
        self.assertEqual(selected(self.call(low,allow_conditional=True)),["B"])
        rights = deepcopy(base)
        rights[0]["case"] = ci.set_parameter(a,"gates.license_ru",False)
        denied = self.call(rights,allow_conditional=True)
        self.assertEqual(selected(denied),["B"])
        self.assertTrue(any(x["code"] == "route_gate_false"
                            for x in denied["excluded"][0]["exclusion_reasons"]))
        capacity = deepcopy(base)
        capacity[0]["case"] = ci.set_parameter(a,"inputs.unit_capacity_monthly",1)
        limited = self.call(capacity,allow_conditional=True)
        self.assertEqual(selected(limited),["B"])
        self.assertTrue(any(x["code"] == "delivery_shortfall"
                            for x in limited["excluded"][0]["exclusion_reasons"]))
        self.assertEqual(base,before)

    def test_unknown_and_false_gates_never_become_conditional_permission(self):
        for state in ("unknown","false","clinical"):
            c = case("A")
            if state == "unknown":
                c["gates"]["license_ru"] = ci.unknown("boolean")
            elif state == "false":
                c = ci.set_parameter(c,"gates.license_ru",False)
            else:
                c = ci.set_parameter(c,"gates.clinical_benefit_risk",False)
            with self.subTest(state=state):
                self.assertEqual(selected(self.call([entry("A",c)],allow_conditional=True)),[])
        c = case("A")
        c["inputs"]["net_price_rub"] = ci.unknown("RUB/unit")
        r = self.call([entry("A",c)],allow_conditional=True)
        self.assertEqual(selected(r),[])
        self.assertTrue(any(x["code"]=="unknown_npv" for x in r["excluded"][0]["exclusion_reasons"]))

    def test_budget_and_resource_requests_must_be_explicit(self):
        for missing in ("budget_cost_rub","resources"):
            e = entry("A")
            del e[missing]
            r = self.call([e],allow_conditional=True)
            self.assertEqual(selected(r),[])
            self.assertEqual(r["admitted_count"],0)
        e = entry("A",resources={"sterile_hours":2})
        r = self.call([e],capacities={"sterile_hours":1},allow_conditional=True)
        self.assertEqual(selected(r),[])
        self.assertEqual(r["optimization"]["rejection_counts"]["capacity"],1)
        e = entry("A",cost=10,resources={"sterile_hours":2})
        r = self.call([e],capacities={"sterile_hours":2},allow_conditional=True)
        self.assertTrue(r["active_constraints"]["budget_binding"])
        self.assertEqual(r["active_constraints"]["capacity_binding"],["sterile_hours"])

    def test_same_candidate_cohort_routes_and_shared_patients_are_exclusive(self):
        c = case("A")
        other = deepcopy(c)
        other["sku"]["id"] = "different_synthetic_form"
        other["model"]["route"] = "license_local_manufacture"
        r = self.call([entry("import",c,cost=1),entry("local",other,cost=1)],
                      budget=2,allow_conditional=True)
        self.assertEqual(len(selected(r)),1)
        self.assertTrue(r["active_constraints"]["exclusive_alternatives"])
        entries = [entry("A",case("A"),cost=1,patient_group_ids=["same_RU_patients"]),
                   entry("B",case("B"),cost=1,patient_group_ids=["same_RU_patients"])]
        r = self.call(entries,budget=2,allow_conditional=True)
        self.assertEqual(len(selected(r)),1)
        self.assertIn("patient_pool:same_RU_patients",
                      r["active_constraints"]["exclusive_alternatives"])

    def test_prerequisite_exclusion_propagates_and_cycles_reject(self):
        c = case("A")
        c["gates"]["license_ru"] = ci.unknown("boolean")
        entries = [entry("A",c,cost=1),entry("B",cost=1,requires=["A"]),
                   entry("C",cost=1,requires=["B"])]
        r = self.call(entries,allow_conditional=True)
        self.assertEqual(selected(r),[])
        for review in r["excluded"][1:]:
            self.assertTrue(any(x["code"]=="excluded_prerequisite" for x in review["exclusion_reasons"]))
        with self.assertRaises(ValueError):
            self.call([entry("A",requires=["B"]),entry("B",requires=["A"])],allow_conditional=True)

    def test_selected_metric_is_explicit_and_no_rnpv_imputation(self):
        with self.assertRaises(TypeError):
            portfolio_from_cases([entry("A")],10,{})
        r = self.call([entry("A")],objective="rnpv",allow_conditional=True)
        self.assertEqual(selected(r),[])
        c = case("A")
        c["risk_paths"] = {"mutually_exclusive_exhaustive":True,"paths":[
            {"id":"success","probability":ci.assumption(.25,"fraction","synthetic probability"),
             "uses_operating_ledger":True,"stage_flows":[]},
            {"id":"failure","probability":ci.assumption(.75,"fraction","synthetic probability"),
             "uses_operating_ledger":False,"stage_flows":[
                 {"id":"failure_closeout","basis":"incremental_to_operating_and_upfront","month":12,"amount":ci.assumption(-1000000,"RUB","synthetic failure cost")}]}]}
        self.assertEqual(selected(self.call([entry("A",c)],objective="npv",allow_conditional=True)),["A"])
        r = self.call([entry("A",c)],objective="rnpv",allow_conditional=True)
        self.assertLess(r["cases"][0]["value_rub"],0)
        self.assertEqual(r["cases"][0]["evaluation_decision_metric"],"rnpv")
        self.assertEqual(r["cases"][0]["decision_metric_override"]["from"],"npv")
        self.assertEqual(c["model"]["decision_metric"],"npv")
        self.assertEqual(selected(r),[])

    def test_exact_optimizer_connected_and_greedy_baseline_retained(self):
        entries = [entry("A",case("A",40000),cost=6),
                   entry("B",case("B",38000),cost=5),
                   entry("C",case("C",38000),cost=5)]
        r = self.call(entries,budget=10,allow_conditional=True)
        self.assertEqual(selected(r),["B","C"])
        self.assertEqual(r["optimization"]["greedy_baseline"]["selected"],["A"])
        self.assertGreater(r["optimization"]["optimal_minus_greedy"],0)
        self.assertEqual(r,self.call(list(reversed(entries)),budget=10,allow_conditional=True))

    def test_horizon_or_valuation_basis_cannot_be_mixed(self):
        a,b = case("A"),case("B")
        b["model"]["horizon_months"] = 48
        with self.assertRaises(ValueError):
            self.call([entry("A",a),entry("B",b)],budget=20,allow_conditional=True)


    def test_invalid_individual_case_is_audited_without_hiding_valid_cases(self):
        broken = case("A")
        broken["inputs"]["net_price_rub"]["value"] = float("nan")
        r = self.call([entry("A",broken),entry("B")],allow_conditional=True)
        self.assertEqual(selected(r),["B"])
        self.assertEqual(r["excluded"][0]["exclusion_reasons"][0]["code"],"invalid_case")
        json.dumps(r,allow_nan=False)
        bad_budget = entry("A",cost=float("nan"))
        r = self.call([bad_budget,entry("B")],allow_conditional=True)
        self.assertEqual(selected(r),["B"])
        json.dumps(r,allow_nan=False)

    def test_risk_probabilities_do_not_become_source_backed_by_having_numbers(self):
        c = observed_contract_case()
        c["risk_paths"] = {"mutually_exclusive_exhaustive":True,"paths":[
            {"id":"success","probability":ci.assumption(1,"fraction","synthetic uncalibrated probability"),
             "uses_operating_ledger":True,"stage_flows":[]}]}
        r = self.call([entry("A",c)],objective="rnpv")
        self.assertEqual(selected(r),[])
        self.assertTrue(any(x["code"]=="conditional_risk_inputs_not_admitted"
                            for x in r["excluded"][0]["exclusion_reasons"]))

    def test_no_silent_shortlist_at_solver_limit(self):
        rows = [entry(str(i),case(str(i)),cost=1) for i in range(19)]
        r = self.call(rows,budget=19,allow_conditional=True)
        self.assertEqual(r["status"],"exact_solver_limit_exceeded")
        self.assertEqual(r["admitted_count"],19)
        self.assertIsNone(r["optimization"])
        self.assertFalse(r["implementation_allowed"])


if __name__ == "__main__":
    unittest.main()
