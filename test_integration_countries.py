"""Offline country and full-record contracts; every registry response is synthetic."""
import copy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import decision_geo
import quality_early
import query_live
import query_registry_id
import query_scan
import semantic_query
from test_decision_geo import trial
import test_query_scan as archive_fixtures


class CountryProjection(unittest.TestCase):
    def test_every_compiler_country_reaches_registry_query(self):
        for code in semantic_query.COUNTRIES:
            with self.subTest(country=code):
                for factory in (query_live._params, decision_geo._params):
                    params=factory(code,"updates","2026-01-01","2026-12-04","Melanoma")
                    for name in query_live.country_names(code):
                        self.assertIn('AREA[LocationCountry]"'+name+'"',params["query.term"])
                    if code!="US":
                        self.assertNotIn('AREA[LocationCountry]"United States"',params["query.term"])

    def test_eu27_does_not_include_nonmembers_and_aliases_remain_precise(self):
        self.assertEqual(len(query_live.country_names("EU")),27)
        self.assertEqual(query_live.project_countries(["United Kingdom","Switzerland","Norway"],["EU"]),[])
        self.assertEqual(query_live.project_countries(["Germany"],["DE","FR","EU"]),["DE","EU"])
        self.assertEqual(query_live.project_countries(["Russian Federation","Republic of Korea","Czech Republic"],["RU","KR","CZ","EU"]),["RU","KR","CZ","EU"])
        with self.assertRaises(ValueError):query_live.country_codes(["US","ZZ"])

    def test_live_extractor_keeps_foreign_country_and_full_interventions(self):
        row=trial(41,("Canada",))
        row["protocolSection"]["armsInterventionsModule"]["interventions"][0].update(description="Synthetic drug description",otherNames=["SYN-41"],armGroupLabels=["Experimental"])
        item=list(query_live._extract(row,"2026-01-01","2026-12-04",["CA"],["molecule"]))[0]
        self.assertEqual(item["countries"],["CA"])
        self.assertEqual(item["source_intervention_records"],row["protocolSection"]["armsInterventionsModule"]["interventions"])
        item["source_intervention_records"][0]["otherNames"].append("changed")
        self.assertEqual(row["protocolSection"]["armsInterventionsModule"]["interventions"][0]["otherNames"],["SYN-41"])

    def test_unknown_country_never_silently_disappears_before_network(self):
        with patch.object(query_live,"_read") as read:
            with self.assertRaises(ValueError):
                query_live.live("2026-01-01","2026-12-04",["US","ZZ"],["molecule"])
            read.assert_not_called()

    def test_archive_brazil_and_eu_membership(self):
        fixture=archive_fixtures.TestScan();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.add(loc=("Brazil","Germany","United Kingdom"),name="Sorafenib")
        for code in ("BR","DE","EU","GB"):
            report=fixture.run_scan(countries=[code])
            self.assertTrue(report["items"])
            self.assertEqual(report["items"][0]["countries"],[code])
        self.assertEqual(fixture.run_scan(countries=["FR"])["items"],[])

    def test_regular_country_aliases_reach_normal_pipeline(self):
        rows=[trial(41,("Republic of Korea",))]
        with patch.object(decision_geo,"_page",return_value=dict(studies=rows,totalCount=1)):
            report=decision_geo.combined("2026-01-01","2026-12-04",["KR"],["molecule"])
        self.assertEqual(report["matched"],1)
        self.assertEqual(report["items"][0]["countries"],["KR"])
        self.assertEqual(report["coverage"][0]["status"],"ok")

    def test_early_country_aliases_and_raw_source_context(self):
        row=trial(41,("Korea, Republic of",))
        row["protocolSection"]["designModule"]["phases"]=["PHASE2"]
        row["protocolSection"]["conditionsModule"]={"conditions":["Melanoma"],"keywords":["Synthetic marker"]}
        with patch.object(quality_early,"_page",return_value=dict(studies=[row],totalCount=1)):
            report=quality_early.early("2026-01-01","2026-12-04",["KR"],["molecule"],phases=["PHASE2"])
        self.assertEqual(report["matched"],1)
        self.assertEqual(report["items"][0]["source_keywords"],["Synthetic marker"])
        self.assertEqual(report["items"][0]["source_intervention_records"],row["protocolSection"]["armsInterventionsModule"]["interventions"])

    def test_compiled_exact_nct_scope_overrides_legacy_defaults(self):
        question="NCT00000042 melanoma clinical trials in Canada"
        compiled=semantic_query.compile_query(question,today="2026-12-04",use_model=False)
        self.assertEqual(compiled["status"],"admitted")
        row=trial(42,("Canada",))
        protocol=row["protocolSection"]
        protocol["conditionsModule"]={"conditions":["Melanoma"],"keywords":["Synthetic keyword"]}
        protocol["statusModule"]["lastUpdatePostDateStruct"]["date"]="2010-02-01"
        protocol["statusModule"]["resultsFirstPostDateStruct"]["date"]="2010-01-01"
        record={"question":question,"phases":["PHASE1"],"semantic_query":compiled}
        wrong={"start":"2026-11-01","end":"2026-12-04","countries":["JP"],"kinds":["molecule","cell"],"text":"not the indication"}
        with patch.object(query_registry_id,"_fetch",return_value=[row]):
            query_registry_id.lookup(record,wrong,["NCT00000042"])
        self.assertEqual(record["params"]["start"],"1900-01-01")
        self.assertEqual(record["params"]["countries"],["CA"])
        self.assertEqual(record["params"]["text"],"Melanoma")
        self.assertEqual(record["query_spec"]["phases"],[])
        self.assertTrue(record["items"])
        self.assertEqual(record["items"][0]["source_keywords"],["Synthetic keyword"])

    def test_compiled_country_filter_is_not_removed_by_exact_id(self):
        compiled=semantic_query.compile_query("NCT00000042 melanoma clinical trials in Canada",today="2026-12-04",use_model=False)
        row=trial(42,("Japan",));row["protocolSection"]["conditionsModule"]={"conditions":["Melanoma"]}
        record={"question":compiled["question"],"semantic_query":compiled}
        with patch.object(query_registry_id,"_fetch",return_value=[row]):
            query_registry_id.lookup(record,{"kinds":["molecule","cell"]},["NCT00000042"])
        self.assertEqual(record["direct_registry"]["excluded"],{"NCT00000042":"country"})
        self.assertEqual(record["items"],[])

    def test_legacy_exact_nct_without_geography_remains_unfiltered(self):
        row=trial(42,("Canada",))
        record={"question":"Покажи NCT00000042"}
        params={"start":"2026-11-01","end":"2026-12-04","countries":["US","JP","CN"],"kinds":["molecule","cell"],"text":""}
        with patch.object(query_registry_id,"_fetch",return_value=[row]):
            query_registry_id.lookup(record,params,["NCT00000042"])
        self.assertEqual(record["params"]["countries"],[])
        self.assertTrue(record["items"])

    def test_failed_small_batch_rechecks_each_source_and_retains_individual_failures(self):
        import httpx
        record = {"question": "Покажи NCT00000042 и NCT00000043"}
        params = {"start":"2026-01-01", "end":"2026-12-04", "countries":[],
                  "kinds":["molecule"], "text":""}
        data = trial(42, ("Canada",))
        with patch.object(query_registry_id, "_fetch", side_effect=httpx.ReadTimeout("busy")), \
             patch.object(query_registry_id, "_single_study", side_effect=[(data, "a"*64), ValueError("mismatched record")]):
            query_registry_id.lookup(record, params, ["NCT00000042","NCT00000043"])
        status = record["direct_registry"]
        self.assertEqual(status["unavailable"], ["NCT00000043"])
        self.assertEqual(status["missing"], [])
        self.assertEqual([entry["status"] for entry in status["individual_requests"]], ["retrieved","unavailable"])
        self.assertEqual(status["individual_requests"][0]["source_sha256"], "a"*64)

    def test_exact_fetch_retains_complete_source_record(self):
        row=trial(42);row["protocolSection"]["conditionsModule"]={"keywords":["PARP inhibitor"]}
        response=SimpleNamespace(content=json.dumps({"studies":[row],"totalCount":1}).encode(),raise_for_status=lambda:None,json=lambda:{"studies":[row],"totalCount":1})
        with patch.object(query_registry_id.httpx,"get",return_value=response) as get:
            result=query_registry_id._fetch(["NCT00000042"])
        self.assertNotIn("fields",get.call_args.kwargs["params"])
        self.assertEqual(get.call_args.kwargs["params"]["filter.ids"],"NCT00000042")
        self.assertEqual(result[0]["protocolSection"]["conditionsModule"]["keywords"],["PARP inhibitor"])

    def test_result_availability_is_not_inferred_without_dated_source(self):
        row=trial(42);row["hasResults"]=True
        p=row["protocolSection"]
        p["statusModule"].pop("resultsFirstPostDateStruct")
        a=list(decision_geo.study_rows(p,"NCT00000042","2026-01-01","2026-12-04",["RU"],["Russia"],["molecule"],"",record=row))[0]
        self.assertIsNone(a["source_has_results"])
        p["statusModule"]["resultsFirstPostDateStruct"]={"date":"2026-11-05"}
        a=list(decision_geo.study_rows(p,"NCT00000042","2026-01-01","2026-12-04",["RU"],["Russia"],["molecule"],"",record=row))[0]
        self.assertTrue(a["source_has_results"])
        self.assertEqual(a["source_result_posted"],"2026-11-05")
        self.assertNotIn("effect_estimate",a)


if __name__=="__main__":
    unittest.main()
