"""Regression fixtures copied byte-for-byte from 04_market_economics_cmc/examples/."""
import csv
import json
import math
from pathlib import Path
import unittest

from economics_ext import economic_case, portfolio_case


def fixture(name):
    with (Path(__file__).parent / "fixtures" / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class EconomicCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.projections = {s: economic_case({"case_id": "B", "scenario": s}) for s in ("LOW", "BASE", "HIGH")}

    def test_exact_archived_scenarios(self):
        for row in fixture("economics_scenarios.csv"):
            p = self.projections[row["scenario"]]
            for field, column in (("starts_y1", "starts_y1"), ("packs_y1", "packs_y1"), ("revenue_y1_rub", "net_revenue_y1_rub")):
                self.assertEqual(p["summary"][field], float(row[column]))
                comparison = next(x for x in p["scenarios"] if x["scenario"] == row["scenario"])
                self.assertEqual(comparison["summary"][field], p["summary"][field])

    def test_every_archived_calendar(self):
        for row in fixture("economics_monthly.csv"):
            line = self.projections[row["scenario"]]["monthly"][int(row["month"]) - 1]
            for field, column in (("starts", "starts"), ("packs", "packs"), ("revenue_rub", "conditional_revenue_rub")):
                self.assertEqual(line[field], float(row[column]))

    def test_every_archived_cohort_cell(self):
        for row in fixture("cohort_calendar.csv"):
            matrix = self.projections[row["scenario"]]["cohort_matrix"]
            actual = matrix[int(row["start_month"])-1][int(row["calendar_month_from_y1_start"])-1]
            self.assertEqual(actual, float(row["packs"]))

    def test_every_archived_launch_price_cell(self):
        p = economic_case()
        grid = {(line["launch"], line["price"]): line for line in p["two_way"]}
        for row in fixture("launch_price_sensitivity.csv"):
            line = grid[int(row["launch_month"]), int(row["net_rub_per_pack"])]
            self.assertEqual(line["packs_y1"], float(row["packs_y1"]))
            self.assertEqual(line["revenue_y1_rub"], float(row["conditional_revenue_y1_rub"]))

    def test_base_carry_and_july(self):
        p = economic_case()
        self.assertEqual(p["summary"]["course_packs"], 720)
        self.assertEqual(p["summary"]["carry_packs"], 150)
        self.assertEqual(p["launch_stress"]["summary"]["starts_y1"], 60)
        self.assertEqual(p["launch_stress"]["summary"]["packs_y1"], 210)
        self.assertEqual(p["launch_stress"]["summary"]["revenue_y1_rub"], 8400000)
        self.assertEqual(p["summary"]["npv_rub"], None)
        self.assertTrue(p["missing_finance_inputs"])

    def test_share_one_way_does_not_change_coherent_low_or_high(self):
        p = economic_case({"case_id": "B", "share": 0.1})
        values = {f["scenario"]: f["summary"]["packs_y1"] for f in p["scenarios"]}
        self.assertEqual(values, {"LOW": 54., "BASE": 285., "HIGH": 1360.})
        rows = self.projections["BASE"]["tornado"]
        self.assertEqual([x["spread"] for x in rows], sorted((x["spread"] for x in rows), reverse=True))
        share = next(x for x in rows if x["field"] == "share")
        self.assertAlmostEqual(share["low_value"], 17100000)
        self.assertAlmostEqual(share["high_value"], 28500000)

    def test_units_start_capacity_and_readiness_gates(self):
        p = economic_case(dict(reimbursement_ready_month=6, supply_ready_month=8,
                               start_capacity_monthly=3, units_per_pack=12, unit_label="таблетки"))
        s = p["summary"]
        self.assertEqual(s["effective_launch_month"], 8)
        self.assertEqual((s["starts_y1"], s["unmet_starts_after_gate"]), (15, 35))
        self.assertEqual(s["physical_units_y1"], s["packs_y1"] * 12)
        self.assertTrue(all(r["starts"] == r["packs"] == 0 for r in p["monthly"][:7]))
        self.assertEqual(sum(sum(row) for row in p["cohort_matrix"]), s["course_packs"])

    def test_nonlaunch_and_one_time(self):
        for key in ("launch", "supply_ready_month", "reimbursement_ready_month"):
            p = economic_case({key: 13, "finance": "illustrative"})
            s = p["summary"]
            self.assertEqual((s["packs_y1"], s["carry_packs"], s["revenue_y1_rub"]), (0, 0, 0))
            self.assertIsNone(s["break_even_net_price_rub"])
            self.assertLess(s["npv_rub"], 0)
        s = economic_case(dict(duration=1))["summary"]
        self.assertEqual((s["starts_y1"], s["packs_y1"], s["carry_packs"]), (120, 120, 0))

    def test_unknown_price_absence_and_partial_finance(self):
        p = economic_case({"price": None, "finance": {"upfront_rub": 27}})
        self.assertIsNone(p["summary"]["revenue_y1_rub"])
        self.assertIsNone(p["summary"]["npv_rub"])
        self.assertEqual(p["summary"]["packs_y1"], 570)
        self.assertEqual(p["summary"]["cashflow_time_zero_rub"], -27)
        self.assertEqual(p["tornado"][0]["metric"], "packs_y1")
        self.assertEqual(p["two_way"], [])
        self.assertIsNone(p["monthly"][0]["collections_rub"])

    def test_lag_and_cashflow_against_independent_sum(self):
        terms = dict(unit_cost_rub=5, monthly_fixed_rub=17, upfront_rub=13, annual_discount=.12, collection_lag_months=2)
        p = economic_case(dict(finance=terms, horizon_months=12))
        s, months = p["summary"], p["monthly"]
        self.assertEqual(months[0]["revenue_rub"], 400000)
        self.assertEqual(months[0]["collections_rub"], 0)
        self.assertEqual(months[2]["collections_rub"], 400000)
        self.assertEqual(s["receivables_at_horizon_rub"], 4800000)
        self.assertEqual(s["packs_after_horizon"], 150)
        expected = -13
        for t, m in enumerate(months, 1):
            receipts = months[t-3]["revenue_rub"] if t > 2 else 0
            expected += (receipts - 5*m["packs"] - 17) / 1.12**(t/12)
        self.assertAlmostEqual(expected, s["npv_rub"])
        self.assertAlmostEqual(s["max_upfront_rub"] - 13, s["npv_rub"])
        at_break_even = economic_case(dict(finance=terms, horizon_months=12, price=s["break_even_net_price_rub"]))
        self.assertAlmostEqual(at_break_even["summary"]["npv_rub"], 0, places=7)
        self.assertEqual(months[0]["month_end"], "2027-01-31")

    def test_identification_propagation_and_negative_margins(self):
        fin = dict(unit_cost_rub=2, monthly_fixed_rub=0, upfront_rub=0, annual_discount=0, collection_lag_months=0)
        p = economic_case(dict(case_id="C", price=1, finance=fin))
        ident = p["identification"]
        self.assertEqual(ident["eligible_bounds"], [150, 650])
        self.assertEqual(ident["bounds"]["starts_y1"], [18, 78])
        self.assertEqual(ident["bounds"]["packs_y1"], [85.5, 370.5])
        self.assertEqual(ident["bounds"]["npv_rub"], [-468, -108])
        self.assertIsNone(p["summary"]["npv_rub"])
        self.assertIsNone(p["inputs"]["eligible"])
        self.assertEqual(ident["endpoints"][0]["summary"]["npv_rub"], -108)
        self.assertEqual(p["monthly"], [])

    def test_identification_degenerate_zero_and_capped(self):
        p = economic_case(dict(case_id="C", tested=1000, positive=200))
        self.assertEqual(p["identification"]["eligible_bounds"], [200, 200])
        self.assertEqual(p["summary"]["tam"], 200)
        zero = economic_case(dict(case_id="C", positive=0, tested=1000))
        self.assertEqual(zero["summary"]["packs_y1"], 0)
        cap = economic_case(dict(case_id="C", start_capacity_monthly=1.5))
        self.assertEqual(cap["identification"]["bounds"]["packs_y1"], [85.5, 85.5])

    def test_invalid_inputs(self):
        for bad in (dict(access=float("nan")), dict(eligible=-1), dict(duration=1.5),
                    dict(launch=True), dict(price=float("inf")), dict(unknown=0),
                    dict(case_id="C", positive=501), dict(case_id="C", eligible=10),
                    dict(units_per_pack=10), dict(finance={"collection_lag_months": -1})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                economic_case(bad)

    def test_reproducibility_and_json(self):
        for case in ("A", "B", "C"):
            p = {"case_id": case, "finance": "illustrative"}
            self.assertEqual(json.dumps(economic_case(p), allow_nan=False),
                             json.dumps(economic_case(p), allow_nan=False))


class PortfolioCases(unittest.TestCase):
    def test_every_archived_combination_and_best(self):
        p = portfolio_case()
        rows = {r["id"]: r for r in p["alternatives"]}
        self.assertEqual(len(rows), 8)
        for ref in fixture("portfolio_combinations.csv"):
            row = rows[ref["portfolio"]]
            self.assertEqual((row["value"], row["used"], row["feasible"]),
                             (float(ref["npv_million_rub"]), float(ref["resource_units"]), ref["feasible_capacity_8"] == "True"))
        self.assertEqual(p["selected"], ["B", "C"])
        self.assertEqual(p["improvement_over_best_single"], 45)
        self.assertEqual([r["id"] for r in p["frontier"]], ["NONE", "B", "A", "B+C"])

    def test_alternative_routes_group_and_ineligible(self):
        p = portfolio_case(dict(projects=[
            dict(id="1", asset="same", value=5, resource=3, exclusion_groups=["g"]),
            dict(id="2", asset="same", value=6, resource=3),
            dict(id="3", asset="other", value=9, resource=2, exclusion_groups=["g"]),
            dict(id="4", value=500, resource=0, eligible=False)]))
        reasons = {r["id"]: r["reasons"] for r in p["alternatives"]}
        self.assertIn("same_asset", reasons["1+2"])
        self.assertIn("mutual_exclusion", reasons["1+3"])
        self.assertIn("ineligible", reasons["4"])
        self.assertEqual(p["selected"], ["2", "3"])

    def test_none_negative_capacity_and_ties(self):
        self.assertEqual(portfolio_case({"capacity": 0})["selected"], [])
        self.assertEqual(portfolio_case({"projects": []})["value"], 0)
        projects = [dict(id="bad", value=-10, resource=0), dict(id="A", value=3, resource=1),
                    dict(id="B", value=3, resource=1), dict(id="less", value=3, resource=2)]
        p = portfolio_case(dict(capacity=1, projects=projects))
        self.assertEqual(p["optimal_ties"], ["A", "B"])
        self.assertEqual({r["id"] for r in p["frontier"]}, {"NONE", "A", "B"})
        self.assertEqual(portfolio_case(dict(projects=projects[:1]))["selected"], [])

    def test_archived_eighty_one_route_bundles(self):
        p = portfolio_case({"case_id": "routes81"})
        self.assertEqual((len(p["alternatives"]), p["feasible_count"], p["risk_count"]), (81, 21, 6))
        self.assertEqual({(r["low"], r["base"]) for r in p["frontier"]}, {(50,207), (79,192)})
        rows = {r["id"]: r for r in p["alternatives"]}
        for ref in fixture("portfolio_all.csv"):
            r = rows[ref["portfolio"]]
            for k in ("low","base","high","cap_y1","cap_y2","budget","demand_ab","demand_bc"):
                self.assertEqual(r[k], int(ref[k]))
            for k in ("risk_ok","feasible","rights_ok"):
                self.assertEqual(r[k], ref[k]=="True")
            self.assertEqual(r["nondominated"], ref["pareto_low_base"]=="True")
        self.assertIsNone(portfolio_case({"case_id": "routes81", "min_low": 900})["value"])

    def test_bad_portfolio(self):
        bad_examples = [{"capacity": -1}, {"projects": [dict(id="a", resource=1, value=2)]*13},
                        {"projects": [dict(id="a", resource=1, value=2)]*2},
                        {"projects": [dict(id="a", resource=math.inf, value=2)]},
                        {"projects": [dict(id="a", asset=" ", resource=0, value=2)]}]
        for bad in bad_examples:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                portfolio_case(bad)



class AdvancedLedger(unittest.TestCase):
    def example(self, **kw):
        from economics_ledger import ledger_example
        return ledger_example(**kw)

    def test_explicit_gross_to_net_and_double_count_rejected(self):
        pricing=self.example()["pricing"]
        r=economic_case({"pricing":pricing})
        self.assertAlmostEqual(r["price_trace"]["net_rub_per_pack"],40000)
        self.assertAlmostEqual(r["price_trace"]["ex_vat_rub"],50000)
        self.assertEqual(r["ledger"]["summary"]["revenue_y1_rub"],22800000)
        self.assertIsNone(r["ledger"]["summary"]["npv_rub"])
        self.assertEqual(r["price_trace"]["evidence_ref"],pricing["evidence_ref"])
        for bad in (dict(pricing, basis="net"),dict(pricing,price_year=2025),dict(pricing,includes_vat=False)):
            with self.assertRaises(ValueError):
                economic_case({"pricing":bad})
        with self.assertRaises(ValueError):
            economic_case({"pricing":pricing,"price":40000})
        unknown=economic_case({"pricing":dict(pricing, unit_price_rub=None)})
        self.assertIsNone(unknown["ledger"]["summary"]["revenue_y1_rub"])

    def test_projection_patient_and_inventory_conservation(self):
        params=self.example()
        r=economic_case(dict(**params,finance="illustrative"))["ledger"]
        for row in r["monthly"]:
            p,s=row["patient"],row["inventory"]
            self.assertAlmostEqual(p["opening_living"]+p["eligible_inflow"],p["closing_living"]+p["exits"])
            self.assertAlmostEqual(p["candidate_active"],p["candidate_new"]+p["candidate_switches"]+p["candidate_continuers"])
            self.assertAlmostEqual(s["opening_inventory_packs"]+s["delivery_packs"],s["fulfilled_packs"]+s["closing_inventory_packs"])
            self.assertAlmostEqual(p["planned_packs"],s["fulfilled_packs"]+s["unmet_packs"])
            self.assertLessEqual(s["delivery_packs"], params["procurement"]["capacity_packs"][row["month"]-1])
        self.assertGreater(r["summary"]["switches_to_candidate_y1"],0)
        self.assertLess(r["checks"]["max_patient_balance_error"],1e-10)
        self.assertEqual(r["checks"]["max_inventory_balance_error"],0)
        self.assertEqual(r["monthly"][0]["patient"]["candidate_continuers"],6)
        self.assertLess(r["monthly"][6]["patient"]["candidate_share_among_accessible"],
                        r["monthly"][5]["patient"]["candidate_share_among_accessible"])
        self.assertEqual(r["monthly"][0]["inventory"]["delivery_packs"],0)
        self.assertGreater(r["monthly"][0]["inventory"]["orders_packs"],0)
        self.assertEqual(r["monthly"][1]["inventory"]["delivery_packs"],55)
        self.assertGreater(r["summary"]["unfulfilled_packs"],0)
        self.assertEqual(r["summary"]["revenue_y1_rub"],r["summary"]["sold_packs_y1"]*40000)
        self.assertNotEqual(r["summary"]["sold_packs_y1"],r["summary"]["fulfilled_packs_y1"])
        self.assertEqual(r["monthly"][1]["collections_rub"],0)
        self.assertEqual(r["monthly"][3]["collections_rub"],2200000)

    def test_three_regimen_branches_and_budget_conservation(self):
        base=self.example()["patient_flow"]
        params=dict(base, direct_line2_fraction=1,opening_line1=0,opening_other_line2=0,
                    opening_candidate_remaining=[0]*6, other_switch_to_candidate=0, candidate_exit_to_other=0,
                    candidate_discontinuation=0, competitor_month=None)
        r=economic_case({"patient_flow":params})["ledger"]
        self.assertEqual(r["summary"]["new_candidate_starts_y1"],120)
        self.assertEqual(r["summary"]["planned_packs_y1"],570)
        prior=None
        for row in r["monthly"]:
            p=row["patient"]
            if prior is not None:self.assertAlmostEqual(prior,p["opening_living"])
            prior=p["closing_living"]
        with self.assertRaises(ValueError):
            economic_case({"patient_flow":dict(base,line1_progression=.99,line1_exit=.2)})

    def test_no_launch_respects_supply_gates_and_preserves_outstanding_firm_orders(self):
        r=economic_case(dict(launch=30,ledger_preset="illustrative",finance="illustrative"))["ledger"]
        self.assertEqual(r["summary"]["sold_packs_y1"],0)
        self.assertEqual(r["summary"]["new_candidate_starts_y1"],0)
        self.assertGreater(r["monthly"][-1]["inventory"]["backordered_packs"],0)
        self.assertGreater(r["monthly"][0]["fulfilled_packs"],0) # opening treated, opening inventory
        bad=self.example()["procurement"]
        with self.assertRaises(ValueError):
            economic_case({"procurement":dict(bad,order_basis="tender_notice")})

    def test_risk_tree_known_absent_unjustified_and_zero_probability(self):
        risk=dict(paths=[dict(id="market",probability=.2,uses_operating_ledger=True,stage_flows=[]),
                         dict(id="failure",probability=.8,uses_operating_ledger=False,
                              stage_flows=[dict(id="failure_spend",month=12,amount_rub=-2000)])],
                  probabilities_justified=True,joint_exhaustive=True,evidence_ref="synthetic joint tree")
        fin=dict(unit_cost_rub=35000,monthly_fixed_rub=0,upfront_rub=1000,annual_discount=0,collection_lag_months=0)
        d=economic_case(dict(finance=fin,risk_paths=risk))["ledger"]
        pv_market=720*5000-1000
        self.assertEqual(d["summary"]["npv_rub"],pv_market)
        self.assertAlmostEqual(d["risk"]["rnpv_rub"],.2*pv_market+.8*(-3000))
        self.assertEqual(d["risk"]["conditional_bounds_rub"],[-3000,pv_market])
        for condition in (dict(probabilities_justified=False),dict(joint_exhaustive=False),
                          dict(paths=[dict(i,probability=None) for i in risk["paths"]])):
            result=economic_case(dict(finance=fin,risk_paths=dict(risk,**condition)))["ledger"]["risk"]
            self.assertIsNone(result["rnpv_rub"])
            self.assertEqual(result["conditional_bounds_rub"],[-3000,pv_market])
        missing=economic_case(dict(finance=dict(fin,unit_cost_rub=None),risk_paths=risk))["ledger"]
        self.assertIsNone(missing["summary"]["npv_rub"])
        self.assertEqual(missing["risk"]["paths"][1]["conditional_npv_rub"],-3000)
        self.assertIsNone(missing["risk"]["rnpv_rub"])
        zero_market=dict(risk,paths=[dict(risk["paths"][0],probability=0),dict(risk["paths"][1],probability=1)])
        zero=economic_case(dict(finance=dict(fin,unit_cost_rub=None),risk_paths=zero_market))["ledger"]["risk"]
        self.assertEqual(zero["rnpv_rub"],-3000)
        self.assertIsNone(zero["conditional_bounds_rub"])
        subset=dict(risk,paths=[dict(risk["paths"][0],probability=.4)],joint_exhaustive=False)
        self.assertIsNone(economic_case(dict(finance=fin,risk_paths=subset))["ledger"]["risk"]["rnpv_rub"])
        bad=dict(risk,paths=[dict(risk["paths"][0],probability=.4)])
        with self.assertRaises(ValueError):
            economic_case(dict(finance=fin,risk_paths=bad))
        duplicate=dict(risk["paths"][1],stage_flows=[dict(id="upfront",month=0,amount_rub=-1000)])
        with self.assertRaises(ValueError):
            economic_case(dict(finance=fin,risk_paths=dict(risk,paths=[risk["paths"][0],duplicate])))

    def test_risk_downside_and_scenario_c(self):
        fin=dict(unit_cost_rub=12000,monthly_fixed_rub=0,upfront_rub=20000000,annual_discount=0,collection_lag_months=0)
        p=economic_case(dict(case_id="C",finance=fin,ledger_preset="illustrative"))
        self.assertIsNone(p["ledger"])
        self.assertTrue(p["identification"]["advanced_scope"])
        for e in p["identification"]["endpoints"]:
            self.assertIsNotNone(e["ledger"])
            self.assertLess(e["ledger"]["risk"]["conditional_bounds_rub"][0],0)
        self.assertEqual(economic_case()["ledger"],None)

    def test_independent_observed_cashflow_with_unknown_discount_or_upfront(self):
        fin=dict(unit_cost_rub=100,monthly_fixed_rub=125,collection_lag_months=0)
        plain=economic_case({"finance":fin})
        self.assertEqual(plain["monthly"][0]["cashflow_rub"],398875)
        self.assertIsNone(plain["monthly"][0]["discounted_cashflow_rub"])
        self.assertIsNone(plain["summary"]["npv_rub"])


if __name__ == "__main__":
    unittest.main()
