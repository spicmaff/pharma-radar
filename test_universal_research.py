"""Additive universal-contour acceptance; fixtures and explicit real-snapshot tests."""
import json, tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
from universal_scope import compile_plan,validate_plan,digest
from universal_engine import validate
from universal_site import path,safe_cell
from universal_warehouse import ROOT,verify
from universal_index import index_status,discover
from universal_forecast import activity
from universal_canada import select
from universal_grls import query
from universal_structure_index import lookup
from universal_molecular import calculate

class PlanTests(unittest.TestCase):
    def plan(self,q):
        p=compile_plan(q,today="2026-12-05",use_model=False)
        self.assertEqual(p["status"],"admitted",p["issues"])
        validate_plan(p);return p
    def test_calendar_three_months(self):
        p=self.plan("Все препараты для лечения рака предстательной железы из трех реестров за последние три месяца")
        self.assertEqual(p["start"],"2026-09-05");self.assertEqual(p["registries"],["US","JP","CN"])
        self.assertEqual(set(p["modalities"]),{"molecule","cell"})
    def test_general_disease(self):
        p=self.plan("Все препараты для лечения диабета 2 типа за последние 24 месяца в реестре США")
        self.assertEqual(p["condition"],"Diabetes Mellitus, Type 2");self.assertEqual(p["start"],"2024-12-05")
    def test_nct(self):
        p=self.plan("Досье по клиническому исследованию NCT03574597")
        self.assertEqual(p["subject_type"],"study");self.assertEqual(p["identifiers"],["NCT03574597"]);self.assertEqual(p["start"],"1900-01-01")
    def test_all_registries(self):
        p=self.plan("Рак предстательной железы за последние 5 лет, все реестры")
        self.assertIn("CA",p["registries"]);self.assertIn("RU",p["registries"]);self.assertIn("AU",p["registries"])
    def test_hash_mutation(self):
        p=self.plan("Досье по клиническому исследованию NCT03574597");p["end"]="2020-01-01"
        with self.assertRaises(ValueError):validate_plan(p)
    def test_no_silent_predicate_drop(self):
        p=compile_plan("Все препараты для лечения рака предстательной железы с неясным вымышленным фильтром суперсиквел",today="2026-12-05")
        self.assertNotEqual(p["status"],"admitted")
    def test_path_guard(self):
        for v in ("../data","ur-../../private","ur-zzzz","/tmp/x",None):
            with self.assertRaises(ValueError):path(v)
    def test_zero_csv_and_injection(self):
        self.assertEqual(safe_cell(0),"0")
        self.assertTrue(safe_cell("=1+1").startswith("'"))
    def test_forecast_does_not_use_short_history(self):
        p=self.plan("Все препараты для лечения диабета 2 типа за последние 3 месяца в реестре США")
        self.assertEqual(activity(p,Path("/nonexistent"))["status"],"unavailable")
    def test_structure_lookup_input_guard(self):
        with self.assertRaises(ValueError):lookup("DROP TABLE structures")
    def test_molecular_execution(self):
        v=calculate({"op":"compare","smiles":"CCO","other_smiles":"CCO"})
        self.assertEqual(v["status"],"calculated",v)
        self.assertEqual(v["result"]["tanimoto"],1.0)
    def test_sequence_execution(self):
        v=calculate({"op":"sequence","sequence":"ACDEFG","other_sequence":"ACDEFG"})
        self.assertEqual(v["status"],"calculated",v)
        self.assertEqual(v["result"]["identity_fraction"],1.0)

@unittest.skipUnless(os.environ.get("RADAR_REAL_ACCEPTANCE")=="1","Explicit immutable warehouse acceptance")
class RealSnapshotTests(unittest.TestCase):
    def test_clinical_archive(self):
        r=index_status();self.assertEqual(r["status"],"indexed");self.assertEqual(r["invalid"],0);self.assertEqual(r["rows"],r["json_members"]);self.assertTrue(r["count_equal"])
    def test_grls_sources(self):
        for k in ("grls_drugs","grls_prices"):self.assertEqual(verify(k)[1]["status"],"captured")
        v=query("semaglutide",[],"2026-12-05")
        self.assertGreater(v["drugs"]["count"],0);self.assertGreater(v["prices"]["count"],0)
        self.assertIn("не равна",v["limit"])
        self.assertEqual(query("semaglutide",[],"2023-01-01")["status"],"after_cutoff")
    def test_structure_source(self):
        v=lookup("CHEMBL25")
        self.assertEqual(v["status"],"exact_structure_context");self.assertEqual(v["records"][0]["inchi_key"],"BSYNRYMUTXBXSQ-UHFFFAOYSA-N")
        self.assertEqual(lookup("CHEMBL25","2020-01-01")["status"],"after_cutoff")
    def test_canada(self):
        p=compile_plan("Рак предстательной железы, реестр Канады за последние 5 лет",today="2026-12-05")
        a=select(p)
        self.assertGreater(len(a["records"]),0)
        self.assertTrue(all(x["type"]=="nol_decision" for x in a["events"]))
        self.assertTrue(any(x["status"]=="unavailable_date_field" for x in a["coverage"]))
    def test_saved_reports(self):
        root=Path(os.environ["RADAR_ACCEPTANCE_DATA"])
        for d in ("ur-demo-prostate","ur-demo-bladder","ur-demo-select-ru","ur-demo-prostate-ru","ur-demo-activity"):
            with self.subTest(d=d):
                r=json.loads((root/d/"report.json").read_text())
                self.assertTrue(validate(r)["valid"],validate(r))
                for g in r["cards"]:
                    self.assertEqual(len(g["metrics_v1"]["rows"]),12)
                    self.assertEqual(len(g["metrics_v1"]["strategic_policy"]["scenarios"]),8)
                    self.assertTrue(all(x["score"] is None for x in g["metrics_v1"]["rows"]))
                    self.assertIsNone(g["market"]["market"]["net_course_price_rub"])
        r=json.loads((root/"ur-demo-prostate-ru/report.json").read_text())
        self.assertGreater(r["summary"]["russian_price_context_groups"],0)
        self.assertGreater(sum(x["source"]=="canada" for x in r["national"]["records"]),0)
    def test_forecast_backtest_and_rejection(self):
        root=Path(os.environ["RADAR_ACCEPTANCE_DATA"])
        r=json.loads((root/"ur-demo-activity/report.json").read_text())
        a=r["activity_forecast"]
        self.assertEqual(a["status"],"diagnostic_gate_failed");self.assertEqual(a["forecast"],[])
        self.assertGreaterEqual(a["rolling_folds"],6)
        self.assertEqual(a["history_sha256"],digest(a["history"]))
        self.assertGreater(r["selection"]["selected"],r["selection"]["projected"])
    def test_nct_exact_source(self):
        p=compile_plan("Досье по клиническому исследованию NCT03574597",today="2026-12-05")
        with tempfile.TemporaryDirectory() as d:
            s=discover(p,d,max_protocols=2)
            try:
                self.assertEqual(list(s["records"]),["NCT03574597"])
                r=s["records"]["NCT03574597"];self.assertIn("raw_page_sha256",r)
            finally:s["records"].close()

if __name__=="__main__":unittest.main()
