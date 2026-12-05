"""Regression tests for literal questions and source-level admission."""
import unittest
from copy import deepcopy

from integration_research import _public_spec
from query_live import _extract
from semantic_enforcement import record_verdict
from semantic_query import compile_query, validate


def compile_(q, **kwargs):
    return compile_query(q, today="2025-01-01", **kwargs)


def registry():
    return {"event":"trial_update","date":"2024-01-01","countries":["US"],
            "phase":"PHASE2","nct":"NCT12345678","source_title":"Heart failure study",
            "name":"empagliflozin","source_conditions":["Heart Failure"],
            "source_has_results":False,"source_intervention_records":[]}


class LiteralQuestionTests(unittest.TestCase):
    def test_cutoff_output_and_unknown_selector(self):
        q="NCT12345678: какой препарат и режим исследовали, каковы конечная точка и длительность наблюдения? Используй первичную публикацию и данные, доступные по 31.12.2023."
        c=compile_(q)
        self.assertEqual(c["status"],"admitted")
        self.assertEqual((c["retrieval"]["start"],c["as_of"]),("1900-01-01","2023-12-31"))
        self.assertEqual(c["retrieval"]["identifiers"],["NCT12345678"])
        self.assertIn("primary_sources",{v["kind"] for v in c["analysis"]["obligations"]})
        self.assertEqual(compile_(q+" Только сигма-оговорка.")["status"],"needs_clarification")

    def test_followup_comparison_keeps_sides_and_new_subject_clears(self):
        first=compile_("Проверь NCT12345678.")
        second=compile_("Сравни с NCT98765432.",previous=first)
        self.assertEqual(second["status"],"admitted")
        self.assertEqual(second["retrieval"]["identifiers"],["NCT12345678","NCT98765432"])
        self.assertEqual(second["analysis"]["intent"],"comparison")
        third=compile_("Собери досье на olaparib.",previous=second)
        self.assertEqual(third["retrieval"]["identifiers"],[])
        self.assertEqual(third["retrieval"]["products"],["olaparib"])
        self.assertTrue(validate(third)["valid"])

    def test_names_go_to_public_search_and_require_matching_source(self):
        c=compile_("Empagliflozin: найди ALPHA-Reduced, установи NCT, режим и популяцию.")
        self.assertEqual(c["status"],"admitted")
        self.assertIn("ALPHA-Reduced",_public_spec({"semantic_query":c})["text"])
        row=registry()
        self.assertFalse(record_verdict(row,c)["passed"])
        row["source_acronym"]="ALPHA-Reduced"
        self.assertTrue(record_verdict(row,c)["passed"])
        row.update(source_acronym="OTHER",source_title="Review of ALPHA-Reduced")
        self.assertFalse(record_verdict(row,c)["passed"])

    def test_separate_search_receipts_and_comparison(self):
        from query_registry_id import named_trial_lanes
        from semantic_enforcement import trial_comparison
        c=compile_("ALPHA-HF и BETA-Reduced: можно ли на основании этих двух исследований заключить, что дапаглифлозин превосходит эмпаглифлозин, и вычислить NNT одного препарата относительно другого?")
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["trial_names"],["ALPHA-HF","BETA-Reduced"])
        self.assertIn(" OR ",_public_spec({"semantic_query":c})["text"])
        looked=[]
        def get(url,*,params,**kwargs):
            import httpx
            name=params["query.term"].split('"')[1];looked.append(name)
            info={"acronym":name,"nctId":"NCT12345678" if name=="ALPHA-HF" else "NCT98765432"}
            return httpx.Response(200,request=httpx.Request("GET",url),
                json={"totalCount":1,"studies":[{"protocolSection":{"identificationModule":info}}]})
        lanes=named_trial_lanes(c["retrieval"]["trial_names"],get=get)
        self.assertEqual(looked,["ALPHA-HF","BETA-Reduced"])
        self.assertEqual(len({r["response_sha256"] for r in lanes}),2)
        self.assertTrue(all(r["scientific_admission"] is False for r in lanes))
        rows=[]
        for lane in lanes:
            row=dict(registry(),source_acronym=lane["trial_name"],nct=lane["identifiers"][0])
            row["semantic_scope"]=record_verdict(row,c);rows.append(row)
        result=trial_comparison({"semantic_query":c,"items":rows})
        self.assertEqual(result["covered_subjects"],2)
        self.assertEqual([v["source_verified_protocols"] for v in result["lanes"]],
                         [["NCT12345678"],["NCT98765432"]])
        self.assertIsNone(result["between_study_nnt"])
        self.assertIsNone(result["head_to_head_superiority"])
        self.assertIsNone(result["investment_ranking"])

    def test_ambiguous_modern_acronym_is_not_bound(self):
        from query_registry_id import named_trial_lanes
        import httpx
        info=[{"protocolSection":{"identificationModule":{"acronym":"FOCUS","nctId":n}}}
              for n in ("NCT11111111","NCT22222222")]
        def get(url,**_):
            return httpx.Response(200,request=httpx.Request("GET",url),json={"totalCount":2,"studies":info})
        result=named_trial_lanes(["FOCUS"],get=get)[0]
        self.assertEqual(result["status"],"ambiguous_acronym")
        self.assertEqual(result["identifiers"],[])

    def test_query_stated_values_are_unverified_and_study_product_bindings_separate(self):
        q=("В OMEGA у alphafoo/Alfamed медиана общей выживаемости 9,5 месяца, "
           "а в GAMMA у betabar/Betamed — 8,8 месяца для всех рандомизированных пациентов. "
           "Значит ли это, что alphafoo эффективнее? Проверь первичные сведения, популяции и контрольные группы.")
        c=compile_(q)
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["clinical_qualifiers"],[])
        self.assertTrue(any("9,5" in v["text"] for v in c["analysis"]["obligations"]))
        own=dict(registry(),name="alphafoo",source_acronym="OMEGA",source_intervention_records=[{"name":"alphafoo"}])
        self.assertTrue(record_verdict(own,c)["passed"])
        self.assertFalse(record_verdict(dict(own,source_acronym="GAMMA"),c)["passed"])

    def test_study_dose_cannot_come_from_other_intervention(self):
        c=compile_("Empagliflozin 2,4 мг: найди ALPHA, установи NCT, режим и популяцию.")
        self.assertEqual(c["status"],"admitted")
        row=dict(registry(),source_acronym="ALPHA",source_intervention_records=[
            {"name":"Empagliflozin 12.4 mg"},{"name":"Placebo 2.4 mg"}])
        self.assertFalse(record_verdict(row,c)["passed"])
        row["source_intervention_records"][0]["name"]="Empagliflozin 2.4 mg"
        self.assertTrue(record_verdict(row,c)["passed"])

    def test_trial_projection_carries_registry_name(self):
        raw={"protocolSection":{"identificationModule":{"nctId":"NCT12345678","briefTitle":"Heart failure study",
             "acronym":"ALPHA","officialTitle":"Trial ALPHA"},"statusModule":{
             "lastUpdatePostDateStruct":{"date":"2024-01-01"}},"armsInterventionsModule":{
             "interventions":[{"type":"DRUG","name":"Empagliflozin"}]},
             "contactsLocationsModule":{"locations":[{"country":"United States"}]}}}
        rows=list(_extract(raw,"2020-01-01","2025-01-01",["US"],["molecule"]))
        self.assertEqual(rows[0]["source_acronym"],"ALPHA")

    def test_required_results_have_independent_posting_date(self):
        c=compile_("Find trials for heart failure with results.")
        row=registry()
        self.assertFalse(record_verdict(row,c)["passed"])
        row.update(date="2024-12-22",source_has_results=True,source_result_posted="2024-12-21")
        self.assertTrue(record_verdict(row,c)["passed"])
        row["source_result_posted"]=None
        self.assertFalse(record_verdict(row,c)["passed"])
        row.update(event="trial_results",source_has_results=False)
        self.assertFalse(record_verdict(row,c)["passed"])

    def test_scope_literals_and_polarity(self):
        for q in ('Find trials for prostate cancer with "trials".',
                  "Find trials for prostate cancer ≠","Find trials for prostate cancer with $."):
            self.assertEqual(compile_(q)["status"],"needs_clarification")
        c=compile_("Find trials for HFpEF in USA and Japan in phase II only.")
        row=dict(registry(),date="2024-12-22",source_conditions=["Heart Failure","HFpEF"],countries=["US","JP"])
        self.assertTrue(record_verdict(row,c)["passed"])
        for fields in (dict(countries=["US"]),dict(phase="PHASE1 / PHASE2"),dict(source_conditions=["HFrEF"])):
            changed=deepcopy(row);changed.update(fields)
            self.assertFalse(record_verdict(changed,c)["passed"])


if __name__=="__main__":
    unittest.main()
