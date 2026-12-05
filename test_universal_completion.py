"""Focused release checks of the additive decision and recovery contour."""
import json,os,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from universal_review import intervals,calibrated
from universal_economics import calculate
from universal_scope import digest
from universal_engine import validate
from universal_index import continuation,selection_receipt
from universal_identity import resolve
from universal_rx_brand import lookup
from universal_site import path
import decision_policy_v2 as policy

CTX={"kind":"molecule","phase":"PHASE3","stopped":False}
def assumptions():
    return {'eligible_new_per_year':1000,'unmet_need_fraction':.5,'access_fraction':.6,'funding_fraction':1,'share_initial':.2,'share_peak':.2,'ramp_months':1,'net_price_rub':40000,'payer_price_rub':45000,'variable_cost_rub':10000,'units_per_patient_month':1,'treatment_months':6,'fixed_cost_monthly_rub':500000,'development_cost_monthly_rub':300000,'upfront_rub':30000000,'royalty_fraction':0,'annual_discount_rate':.12,'start_capacity_monthly':1000,'unit_capacity_monthly':1000,'launch_month':1,'horizon_months':60}
class ScenarioTests(unittest.TestCase):
    def test_unknown_not_point(self):
        r=intervals(CTX)
        self.assertEqual(len(r["metrics"]),12)
        self.assertTrue(all(x==[0.,100.] for x in r["metrics"].values()))
        self.assertEqual(len(r["routes"]),8)
        self.assertTrue(all(abs(x["low"])<1e-8 and abs(x["high"]-100)<1e-8 for x in r["routes"]))
        self.assertIsNone(r["robust_conditional_leader"])
    def test_exact_points_agree_with_original_policy(self):
        vals={k:float(i*8) for i,k in enumerate(policy.KEYS)}
        r=intervals(CTX,{k:[v,v] for k,v in vals.items()})
        base=policy.evaluate(vals,CTX)
        by={x["id"]:x["score"] for x in base["scenarios"]}
        for x in r["routes"]:
            self.assertAlmostEqual(x["low"],by[x["id"]],places=5)
            self.assertAlmostEqual(x["high"],by[x["id"]],places=5)
    def test_interval_reject_invalid(self):
        for v in ([80,20],[0,101],[False,20],[float("nan"),40]):
            with self.assertRaises(ValueError):intervals(CTX,{"clinical":v})
    def test_no_stopped_route_leader(self):
        self.assertIsNone(intervals(dict(CTX,stopped=True),{k:[100,100] for k in policy.KEYS})["robust_conditional_leader"])
    def test_threshold_recalculation(self):
        r=calculate({"id":"synthetic","name":"Synthetic","condition":"Explicit synthetic cohort","kind":"molecule","as_of":"2026-12-05"},assumptions(),"license_import","2027-01")
        t=r["thresholds"];self.assertEqual(t["status"],"conditional_break_even")
        self.assertAlmostEqual(t["minimum_price_rub"],30395.3451386,places=3)
        self.assertLess(abs(t["npv_at_threshold"]),.01)
        self.assertGreater(r["scenarios"][0]["result"]["finance"]["npv_rub"],0)
        self.assertFalse(r["scenarios"][0]["result"]["approval"])
    def test_missing_demand_does_not_get_threshold(self):
        v=assumptions();v.pop("eligible_new_per_year")
        r=calculate({"id":"synthetic","name":"Synthetic","condition":"Explicit synthetic cohort","kind":"molecule","as_of":"2026-12-05"},v,"license_import","2027-01")
        self.assertEqual(r["thresholds"]["status"],"insufficient_inputs")
    def test_path_guard_new_examples(self):
        self.assertEqual(path("ur-demo-select-v3").name,"ur-demo-select-v3")

@unittest.skipUnless(os.environ.get("RADAR_REAL_ACCEPTANCE")=="1","Explicit immutable acceptance")
class RealTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=Path(os.environ["RADAR_ACCEPTANCE_DATA"])
        cls.select=json.loads((cls.root/"ur-demo-select-v3/report.json").read_text())
        cls.g=cls.select["cards"][0]
    def test_rxnorm_brand_single_not_multi(self):
        self.assertEqual(lookup("Xtandi","2026-12-05")["label"],"enzalutamide")
        self.assertEqual(resolve("Ozempic","molecule","2026-12-05")["canonical_id"],"RXNORM:1991302")
        self.assertIsNone(lookup("Augmentin","2026-12-05"))
        self.assertIsNone(lookup("Biktarvy","2026-12-05"))
        self.assertIsNone(lookup("Ozempic","2024-01-01"))
    def test_review_and_calibrated(self):
        g=self.g;m=next(x for x in g["decision_review"]["measurements"] if x["metric"]=="clinical" and x["unit"]=="HR")
        self.assertAlmostEqual(m["value"],.8)
        r=calibrated(g,{},{"clinical":{"measurement_id":m["id"],"bad":1.0,"good":.7,"orientation_confirmed":True}})
        self.assertAlmostEqual(r["calibrations"][0]["conditional_point"],66.6666667,places=5)
        self.assertAlmostEqual(r["metrics"]["clinical"][0],36.6666667,places=5)
        self.assertAlmostEqual(r["metrics"]["clinical"][1],93.3333333,places=5)
        self.assertFalse(r["approval"])
        self.assertFalse(r["calibrations"][0]["validated_preference_scale"])
        with self.assertRaises(ValueError):calibrated(g,{},{"clinical":{"measurement_id":m["id"],"bad":1.,"good":.7,"orientation_confirmed":False}})
    def test_gap_cycle_source_receipt(self):
        r=self.select;g=self.g
        self.assertTrue(validate(r)["valid"],validate(r))
        self.assertGreater(g["decision_review"]["strict_checklist"]["documented_inputs"],0)
        self.assertGreater(len(g["gap_cycle"]["actions"]),0)
        self.assertEqual(g["gap_cycle"]["closed_utility_metrics"],0)
        self.assertEqual(g["gap_cycle"]["receipt_sha256"],digest({k:x for k,x in g["gap_cycle"].items() if k!="receipt_sha256"}))
    def test_commercial_materials(self):
        c=self.g["commercial_recovery"]
        self.assertGreater(len(c["price_benchmarks"]),0)
        self.assertGreater(len(c["procurement_leads"]),0)
        self.assertFalse(c["procurement_leads"][0]["used_in_calculation"])
        self.assertIsNone(self.g["market"]["market"]["net_course_price_rub"])
        r=json.loads((self.root/"ur-demo-olaparib-v3/report.json").read_text())
        g=next(x for x in r["cards"] if x["name"].casefold()=="olaparib")
        self.assertGreater(len(g["commercial_recovery"]["physical_quantities"]),0)
        self.assertTrue(any(x.get("unit")=="дней на упаковку" and x["value"]==14 for x in g["commercial_recovery"]["physical_quantities"]))
    def test_frozen_continuation_disjoint(self):
        r=json.loads((self.root/"ur-demo-activity/report.json").read_text())
        p=self.root/"ur-demo-activity/retrieval/selection.json";s=selection_receipt(r["plan"],p)
        n=r["selection"]["projected"]
        self.assertGreater(len(s["all_selected"]),n)
        with tempfile.TemporaryDirectory() as tmp:
            d=continuation(r["plan"],tmp,p,n,10)
            try:
                self.assertEqual(len(d["records"]),10)
                self.assertFalse(set(d["records"])&set(s["projected_ids"]))
                self.assertEqual(d["selection_counts"]["selected"],len(s["all_selected"]))
                self.assertEqual(d["selection_counts"]["next_offset"],n+10)
                self.assertEqual(d["records"][next(iter(d["records"]))]["raw_page_sha256"],s["all_selected"][next(iter(d["records"]))]["sha"])
            finally:d["records"].close()
    def test_prostate_new_report(self):
        r=json.loads((self.root/"ur-demo-prostate-v3/report.json").read_text())
        self.assertTrue(validate(r)["valid"],validate(r))
        self.assertEqual(r["summary"]["raw_protocols"],734)
        self.assertGreater(r["summary"]["identity_verified_groups"],64)
        self.assertTrue(any(x["status"]=="non_medicinal_procedure" and x["name"].casefold()=="brachytherapy" for x in r["occurrences"]))
        self.assertGreater(r["summary"]["price_benchmark_groups"],0)
        self.assertTrue(all(x["score"] is None for g in r["cards"] for x in g["metrics_v1"]["rows"]))

if __name__=="__main__":unittest.main()
