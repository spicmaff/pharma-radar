"""Prepared public profile boundaries, cache invalidation and real query hook."""
from copy import deepcopy
from datetime import date
import json,os,sys,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
import company_research_profile as profile
import semantic_query

def question(text="Семаглутид при ожирении в США за последний год", today="2026-12-04"):
    compiled=semantic_query.compile_query(text,today=today,use_model=False)
    return {"question":text,"semantic_query":compiled,"params":semantic_query.legacy_params(compiled),
            "speed":"fast","as_of":compiled["as_of"]}

class CompanyProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.public=profile.load_profile("izvarino")
    def tearDown(self):
        self.temp.cleanup()
    def project(self,query=None,source=None,checked="2026-12-04"):
        return profile.enrich_query(query or question(),directory=self.root,
            profile=source or self.public,checked_on=checked)
    def test_strict_real_profile_and_unverified_company_status(self):
        self.assertEqual(len(self.public["areas"]),8)
        self.assertEqual(len(self.public["products"]),8)
        self.assertEqual(len(self.public["sources"]),18)
        liroktas=next(p for p in self.public["products"] if p["id"]=="liroktas")
        self.assertEqual(liroktas["inn"],["tacrolimus"])
        self.assertIn("пролонгирован",liroktas["dosage_form"])
        self.assertFalse(liroktas["clinical_equivalence_established"])
        self.assertFalse(liroktas["current_status_verified"])
    def test_full_question_scope_unchanged_and_no_medical_authority(self):
        x=question();before=deepcopy(x);out=self.project(x)
        self.assertEqual(x,before)
        self.assertEqual({k:v for k,v in out.items() if k!="company_context"},before)
        context=out["company_context"]
        self.assertEqual(context["status"],"prepared")
        self.assertIn("metabolism_obesity",{a["id"] for a in context["matched_areas"]})
        self.assertTrue(all(v is False for v in context["authority"].values()))
        self.assertEqual(context["receipt"]["network_calls"],0)
        self.assertEqual(context["receipt"]["model_calls"],0)
        self.assertEqual(context["receipt"]["queue_jobs_created"],0)
        self.assertEqual(context["input_sha256"],profile.digest(profile._input(x)))
    def test_cache_reuses_exact_prepared_context_and_changed_scope_misses(self):
        x=question();a=self.project(x);b=self.project(x)
        self.assertFalse(a["company_context"]["receipt"]["cache_hit"])
        self.assertTrue(b["company_context"]["receipt"]["cache_hit"])
        self.assertEqual(a["company_context"]["receipt"]["cache_key"],b["company_context"]["receipt"]["cache_key"])
        y=question("Семаглутид при ожирении в Японии за последний год")
        c=self.project(y)
        self.assertFalse(c["company_context"]["receipt"]["cache_hit"])
        self.assertNotEqual(b["company_context"]["receipt"]["cache_key"],c["company_context"]["receipt"]["cache_key"])
        self.assertEqual(y["semantic_query"]["retrieval"]["countries"],["JP"])
    def test_profile_source_change_invalidates_cache(self):
        a=self.project();p=deepcopy(self.public);p["sources"][0]["title"]+=" · новая версия"
        b=self.project(source=p)
        self.assertFalse(b["company_context"]["receipt"]["cache_hit"])
        self.assertNotEqual(a["company_context"]["profile_sha256"],b["company_context"]["profile_sha256"])
    def test_method_change_invalidates_cache(self):
        a=self.project()
        with patch.object(profile,"method_manifest",return_value={"changed":"a"*64}):
            b=self.project()
        self.assertNotEqual(a["company_context"]["receipt"]["cache_key"],b["company_context"]["receipt"]["cache_key"])
    def test_corrupted_cache_is_rejected_not_authority(self):
        a=self.project();ctx=a["company_context"];p=self.root/"company-context/izvarino"/(ctx["receipt"]["cache_key"]+".json")
        payload=json.loads(p.read_text());payload["context"]["authority"]["clinical_evidence"]=True
        p.write_text(json.dumps(payload))
        b=self.project()["company_context"]
        self.assertTrue(b["receipt"]["cache_rejected"]);self.assertFalse(b["receipt"]["cache_hit"])
        self.assertFalse(b["authority"]["clinical_evidence"])
    def test_disabled_profile_does_not_create_cache_or_change_query(self):
        x=question()
        with patch.dict(os.environ,{"RADAR_RESEARCH_PROFILE":""}):
            out=profile.enrich_query(x,directory=self.root)
        self.assertEqual(x,out);self.assertEqual(list(self.root.iterdir()),[])
    def test_unknown_profile_and_path_are_unavailable(self):
        for name in ("../../stage","unknown","izvarino/../other"):
            with patch.dict(os.environ,{"RADAR_RESEARCH_PROFILE":name}):
                out=profile.enrich_query(question(),directory=self.root)
            self.assertEqual(out["company_context"]["status"],"unavailable")
            self.assertNotIn("matched_areas",out["company_context"])
        self.assertEqual(list(self.root.iterdir()),[])
    def test_historical_query_never_receives_future_company_facts(self):
        out=self.project(question("Olaparib при раке яичников по состоянию на 31.12.2012"))["company_context"]
        self.assertEqual(out["status"],"profile_newer_than_query")
        self.assertEqual(out["matched_areas"],[]);self.assertEqual(out["products"],[]);self.assertEqual(out["sources"],[])
        self.assertNotIn("2024",json.dumps(out["unknowns"],ensure_ascii=False))
        self.assertNotIn("такролимус",json.dumps(out["unknowns"],ensure_ascii=False))
        self.assertEqual(len(out["unknowns"]),1)
    def test_unresolved_question_does_not_trigger_topic_expansion(self):
        out=self.project(question("изучить все препараты"))["company_context"]
        self.assertEqual(out["status"],"waiting_for_interpretation");self.assertEqual(out["matched_areas"],[])
    def test_prior_and_excluded_drugs_do_not_establish_company_overlap(self):
        x=question()
        x["semantic_query"]["retrieval"]["conditions"]=["Asthma"]
        x["semantic_query"]["retrieval"]["products"]=[]
        x["semantic_query"]["retrieval"]["excluded_products"]=["semaglutide"]
        x["semantic_query"]["analysis"]["asset_roles"]=[{"canonical":"semaglutide","role":"prior_therapy"}]
        out=self.project(x)["company_context"]
        self.assertEqual(out["matched_areas"],[])
    def test_actual_class_field_is_preserved_in_profile_matching(self):
        x=question();x["semantic_query"]["retrieval"]["products"]=[];x["semantic_query"]["retrieval"]["conditions"]=[]
        x["semantic_query"]["retrieval"]["classes"]=["peptide_hormone"]
        out=self.project(x)["company_context"]
        self.assertIn("delivery_formulation",{a["id"] for a in out["matched_areas"]})
    def test_stale_snapshot_is_explicit(self):
        out=self.project(checked="2027-04-04")["company_context"]
        self.assertEqual(out["status"],"stale_profile")
        self.assertGreater(out["freshness_days"],out["refresh_after_days"])
        self.assertFalse(out["authority"]["manufacturing_readiness"])
    def test_schema_rejects_unbound_sources_and_injected_clinical_facts(self):
        p=deepcopy(self.public);p["areas"][0]["source_ids"]=["not_present"]
        self.assertEqual(self.project(source=p)["company_context"]["status"],"unavailable")
        p=deepcopy(self.public);p["clinical_benefit"]=True
        self.assertEqual(self.project(source=p)["company_context"]["status"],"unavailable")
        p=deepcopy(self.public);p["sources"][0]["url"]="javascript:alert(1)"
        self.assertEqual(self.project(source=p)["company_context"]["status"],"unavailable")
    def test_source_published_after_capture_is_rejected(self):
        p=deepcopy(self.public);p["sources"][0]["published_on"]="2027-01-01"
        self.assertEqual(self.project(source=p)["company_context"]["status"],"unavailable")
    def test_symlink_parent_cannot_escape_private_data(self):
        with tempfile.TemporaryDirectory() as external:
            (self.root/"company-context").symlink_to(external,target_is_directory=True)
            out=self.project()
            self.assertEqual(out["company_context"]["status"],"unavailable")
            self.assertEqual(list(Path(external).iterdir()),[])
    def test_company_source_lookup_is_limited_to_literal_positive_terms_and_sources(self):
        import source_company_kb
        x=question();src=next(s for s in self.public["sources"] if s["id"]=="endocrinology")
        reply={"schema":"company-source-search/1","status":"matched","results":[{"source_id":"endocrinology","url":src["url"],
               "clinical_authority":False,"text":"Семаглутид","raw_sha256":"a"*64,"chunk_sha256":"b"*64}],
               "clinical_authority":False,"network_calls":0,"model_calls":0,"fallback_search_performed":False,
               "index_sha256":"c"*64,"sourcepack_manifest_sha256":"d"*64}
        with patch.dict(os.environ,{"RADAR_COMPANY_KB_INDEX":"/test/known/index.sqlite"}),patch.object(source_company_kb,"search",return_value=reply) as seen:
            out=self.project(x)["company_context"]
        args,kw=seen.call_args
        self.assertIn("Семаглутид",args[1]);self.assertIn("semaglutide",args[1])
        self.assertEqual(kw["limit"],4);self.assertLessEqual(len(args[1]),12)
        self.assertEqual(set(kw["source_ids"]),{s["id"] for s in out["sources"]})
        self.assertEqual(out["local_sources"]["results"][0]["title"],src["title"])
        self.assertEqual(x["semantic_query"]["retrieval"]["countries"],["US"])
    def test_company_source_reader_cannot_change_url_or_authority(self):
        import source_company_kb
        base={"schema":"company-source-search/1","status":"matched","results":[],
              "clinical_authority":False,"network_calls":0,"model_calls":0,"fallback_search_performed":False}
        for change in ({"clinical_authority":True},{"fallback_search_performed":True},
                       {"results":[{"source_id":"endocrinology","url":"https://unrelated.invalid/","clinical_authority":False}]}):
            reply=deepcopy(base);reply.update(change)
            with patch.dict(os.environ,{"RADAR_COMPANY_KB_INDEX":"/test/known/index.sqlite"}),patch.object(source_company_kb,"search",return_value=reply):
                out=self.project()["company_context"]["local_sources"]
            self.assertEqual(out["status"],"unavailable");self.assertEqual(out["results"],[])
    def test_historical_and_unresolved_questions_do_not_read_current_source_index(self):
        import source_company_kb
        for x in (question("Olaparib при раке яичников по состоянию на 31.12.2012"),question("изучить все препараты")):
            with patch.dict(os.environ,{"RADAR_COMPANY_KB_INDEX":"/test/known/index.sqlite"}),patch.object(source_company_kb,"search",side_effect=AssertionError("not allowed")) as seen:
                out=self.project(x)["company_context"]
            self.assertEqual(seen.call_count,0);self.assertEqual(out["local_sources"]["status"],"not_applicable")
    def test_changed_source_index_invalidates_prepared_context(self):
        import source_company_kb
        def result(h):
            return {"schema":"company-source-search/1","status":"no_match","results":[],"clinical_authority":False,
                    "network_calls":0,"model_calls":0,"fallback_search_performed":False,
                    "index_sha256":h*64,"sourcepack_manifest_sha256":"c"*64}
        with patch.dict(os.environ,{"RADAR_COMPANY_KB_INDEX":"/test/known/index.sqlite"}),patch.object(source_company_kb,"search",side_effect=[result("a"),result("b")]):
            a=self.project()["company_context"];b=self.project()["company_context"]
        self.assertNotEqual(a["receipt"]["cache_key"],b["receipt"]["cache_key"])
        self.assertFalse(b["receipt"]["cache_hit"])

    def test_admitted_ordinary_query_uses_the_prepared_document_reader(self):
        import query_engine,integration_research,source_company_kb
        from test_publication_ordinary_hooks import PublicationOrdinaryHooks
        setup=PublicationOrdinaryHooks();setup.setUp()
        try:
            src=next(s for s in self.public["sources"] if s["id"]=="endocrinology")
            reply={"schema":"company-source-search/1","status":"matched",
                "results":[{"source_id":"endocrinology","url":src["url"],"text":"Семаглутид","clinical_authority":False}],
                "clinical_authority":False,"network_calls":0,"model_calls":0,"fallback_search_performed":False}
            item={"id":uuid.uuid4().hex,"question":"Семаглутид при ожирении в США за последний год",
                  "speed":"fast","created":"2026-12-04T20:00:00Z","as_of":"2026-12-04","state":"start"}
            def no_candidates(record,*a,**kw):
                record.update(items=[],notes=[],source_coverage=[],summary="Explicit engineering source boundary.")
            with patch.dict(os.environ,{"RADAR_RESEARCH_PROFILE":"izvarino","RADAR_COMPANY_KB_INDEX":"/test/known/index.sqlite",
                                         "RADAR_SEMANTIC_MODELS":"0","RADAR_RESEARCH_NETWORK":"0"}),\
                 patch.object(query_engine,"lookup",side_effect=no_candidates),\
                 patch.object(integration_research,"enrich_query",side_effect=lambda record,**kw:deepcopy(record)),\
                 patch.object(source_company_kb,"search",return_value=reply) as seen:
                query_engine.research(item)
            self.assertEqual(item["state"],"done",item.get("summary"))
            self.assertEqual(item["semantic_query"]["status"],"admitted")
            self.assertEqual(seen.call_count,1)
            self.assertEqual(len(item["company_context"]["local_sources"]["results"]),1)
            self.assertEqual(item["items"],[])
            self.assertNotIn("clinical_intelligence",item)
            self.assertFalse(item["company_context"]["authority"]["clinical_evidence"])
        finally:
            setup.tearDown()

    def test_ordinary_compiler_stage_invokes_profile_without_network_or_expansion(self):
        import query_engine,store
        from test_publication_ordinary_hooks import PublicationOrdinaryHooks
        # The existing private fixture redirects every persistence location.
        setup=PublicationOrdinaryHooks()
        setup.setUp()
        try:
            item={"id":uuid.uuid4().hex,"question":"изучить все препараты","speed":"fast",
                  "created":"2026-12-04T20:00:00Z","as_of":"2026-12-04","state":"start"}
            calls=[]
            original=profile.enrich_query
            def invoked(*a,**kw):
                result=original(*a,**kw);calls.append(result.get("company_context"));return result
            with patch.dict(os.environ,{"RADAR_RESEARCH_PROFILE":"izvarino","RADAR_SEMANTIC_MODELS":"0"}),\
                 patch.object(profile,"enrich_query",side_effect=invoked),\
                 patch.object(query_engine,"lookup",side_effect=AssertionError("clarification must not search")):
                query_engine.research(item)
            self.assertEqual(len(calls),1)
            self.assertEqual(item["state"],"done");self.assertTrue(item["clarify"])
            self.assertEqual(item["company_context"]["status"],"waiting_for_interpretation")
            self.assertEqual(item["company_context"]["receipt"]["network_calls"],0)
        finally:
            setup.tearDown()

if __name__=="__main__":unittest.main()
