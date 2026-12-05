from copy import deepcopy
import unittest

from competition_change import compare, example
from economics_ext import economic_case
from economics_ledger import integrated_ledger, ledger_example


class MatchedCompetition(unittest.TestCase):
    def setUp(self):
        self.payload = example()

    def test_isolated_monthly_and_horizon_balances(self):
        result = compare(self.payload)
        rows = result["monthly"]
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(v["delta"] in (0, None) for row in rows[:3] for v in row["metrics"].values()))
        self.assertEqual([r["metrics"]["candidate_new"]["with_event"] for r in rows], [20]*3+[15]*9)
        self.assertEqual(rows[3]["metrics"]["candidate_continuers"], {"without":40,"with_event":40,"delta":0})
        self.assertEqual([r["metrics"]["candidate_active"]["delta"] for r in rows[3:7]], [-5,-10,-15,-15])
        self.assertEqual(rows[3]["metrics"]["other_new"]["delta"], 5)
        self.assertEqual(rows[3]["metrics"]["collections_rub"]["delta"], 0)
        self.assertEqual(rows[4]["metrics"]["collections_rub"]["delta"], -500)
        totals = result["summary"]["metrics"]
        for field, expected in {"candidate_new":-45,"other_new":45,"planned_packs":-120,"sales_packs":-120,
                                "revenue_rub":-12000,"collections_rub":-10500,"cashflow_rub":-8100,
                                "receivables_at_horizon_rub":-1500,"npv_rub":-8100}.items():
            self.assertEqual(totals[field]["delta"], expected, field)
        self.assertEqual(result["summary"]["first_assignment_change"], 4)
        self.assertEqual(result["summary"]["first_sales_change"], 4)
        self.assertEqual(rows[3]["source_id"], self.payload["event"]["source_id"])
        self.assertEqual(result["inputs"], self.payload)
        self.assertFalse(any(row["event_active"] for row in rows[:3]))
        self.assertTrue(rows[3]["event_active"])

    def test_fixed_orders_separate_dispatch_from_consumption(self):
        self.payload["base_assumptions"]["procurement"] = {
            "orders_packs":[100]*12, "opening_customer_stock_packs":0, "delivery_lag_months":0,
            "opening_due_packs":[0]*12,"capacity_packs":[100]*12,"order_basis":"firm_orders",
            "evidence_ref":"synthetic-firm-order"}
        r = compare(self.payload)
        metrics = r["summary"]["metrics"]
        self.assertEqual(metrics["sales_packs"], {"without":1200,"with_event":1200,"delta":0})
        self.assertEqual(metrics["fulfilled_packs"]["delta"], -120)
        self.assertEqual(metrics["closing_inventory_packs"]["delta"], 120)
        self.assertEqual(r["monthly"][3]["metrics"]["orders_packs"]["with_event"], 100)
        self.assertEqual(r["monthly"][3]["metrics"]["delivery_packs"]["delta"], 0)
        self.assertEqual(r["lineage"]["order_source_id"], "synthetic-firm-order")
        self.assertIsNone(r["summary"]["first_sales_change"])
        for field in ("revenue_rub","collections_rub","cashflow_rub","npv_rub"):
            self.assertEqual(metrics[field]["delta"], 0)

    def test_bounded_capacity_preserves_actual_starts(self):
        self.payload["base_assumptions"]["start_capacity_monthly"] = 10
        result = compare(self.payload)
        self.assertEqual(result["summary"]["first_changed_month"], 4)
        self.assertIsNone(result["summary"]["first_assignment_change"])
        self.assertEqual(result["monthly"][3]["metrics"]["realized_candidate_share"]["with_event"], .1)

    def test_staggered_entry_no_future_leak(self):
        event = self.payload["event"]
        del event["entry_month"], event["post_entry_multiplier"]
        event.update(entry_date="2027-03-16", share_multipliers=[1]*3+[.81,.73,.60]+[.4]*6)
        result = compare(self.payload)
        self.assertEqual(result["event"]["model_entry_month"], 4)
        self.assertEqual(result["summary"]["first_changed_month"], 4)
        for actual, expected in zip(result["monthly"][3:7], [16.2,14.6,12,8]):
            self.assertAlmostEqual(actual["metrics"]["candidate_new"]["with_event"], expected)
        event.update(entry_date="2027-04-01")
        self.assertEqual(compare(self.payload)["summary"], result["summary"])
        event["share_multipliers"][0]=.8
        with self.assertRaises(ValueError):
            compare(self.payload)

    def test_no_unknown_economics_replaced_with_preset(self):
        self.payload["base_assumptions"]["price"] = None
        r = compare(self.payload)
        self.assertEqual(r["summary"]["metrics"]["sales_packs"]["delta"], -120)
        for key in ("revenue_rub", "collections_rub", "npv_rub", "rnpv_rub"):
            self.assertEqual(r["summary"]["metrics"][key], dict(without=None, with_event=None, delta=None))
        del self.payload["base_assumptions"]["price"]
        self.payload["base_assumptions"]["pricing"] = None
        with self.assertRaises(ValueError):
            compare(self.payload)

    def test_direct_and_scoped_price_hashes_unchanged(self):
        b = self.payload["base_assumptions"]
        del b["price"]
        b["pricing"] = ledger_example(horizon=12, duration=3)["pricing"]
        b["scenario"] = "LOW"
        before = deepcopy(self.payload)
        result = compare(self.payload)
        self.assertEqual(self.payload, before)
        inv = result["invariants"]
        self.assertEqual(inv["without_clinical_sha256"], inv["with_clinical_sha256"])
        self.assertEqual(inv["without_price_sha256"], inv["with_price_sha256"])
        self.assertTrue(inv["same_price"])
        self.assertEqual(result["lineage"],compare(self.payload)["lineage"])
        self.payload["event"]["post_entry_multiplier"] = 1
        neutral = compare(self.payload)
        self.assertIsNone(neutral["summary"]["first_changed_month"])
        self.assertEqual(result["lineage"]["without_run"],neutral["lineage"]["without_run"])
        self.assertNotEqual(result["lineage"]["with_event_run"],neutral["lineage"]["with_event_run"])

    def test_monthly_override_replaces_legacy_scalar(self):
        base = self.payload["base_assumptions"]
        flow = base["patient_flow"]
        flow.update(competitor_month=3, post_entry_share_multiplier=.5)
        regular = economic_case(base)
        self.assertEqual(regular["ledger"]["monthly"][3]["patient"]["candidate_new"], 10)
        ramp = integrated_ledger(regular["inputs"], regular["finance"], regular, regular["price_trace"], flow,
                                 None, None, candidate_share_multipliers=[1]*3+[.75]*9)
        self.assertEqual(ramp["monthly"][2]["patient"]["candidate_new"], 20)
        self.assertEqual(ramp["monthly"][3]["patient"]["candidate_new"], 15)

    def test_joint_changes_and_scope_rejected(self):
        for path, key, value in [((), "comparison_scenario", "HIGH"), ((), "alternative_assumptions", {}),
                  (("event",),"new_price",90), (("event",),"mechanism","upstream"),
                  (("event",),"scope",{"territory":"US"}), (("scope",),"line","1L"),
                  (("event",),"source_basis","documented_event"), ((),"as_of","2026-11-30"),
                  (("base_assumptions","patient_flow"),"competitor_month",2),
                  (("event",),"post_entry_multiplier",-1), (("event",),"share_multipliers",[1]*12),
                  (("event",),"entry_month",True)]:
            p = deepcopy(self.payload)
            where = p
            for part in path:
                where=where[part]
            where[key]=value
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                compare(p)
        self.payload["event"].update(source_basis="documented_event", source_territory="RU")
        self.assertEqual(compare(self.payload)["lineage"]["event_source_verification"], "input_reference_only")

    def test_example_and_boundary_months(self):
        demo = compare({"example":True})
        self.assertEqual(demo["inputs"],self.payload)
        self.payload["event"]["entry_month"] = 13
        after_end = compare(self.payload)
        self.assertIsNone(after_end["summary"]["first_changed_month"])
        self.payload["event"].update(entry_month=1,post_entry_multiplier=0)
        result = compare(self.payload)
        self.assertEqual(result["summary"]["metrics"]["candidate_new"]["with_event"],0)
        self.assertEqual(result["summary"]["metrics"]["other_new"]["with_event"],1200)
        self.assertEqual(result["summary"]["first_assignment_change"],1)


if __name__ == "__main__":
    unittest.main()
