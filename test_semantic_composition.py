"""Adversarial semantic/scope tests. All medical snippets are synthetic fixtures."""
from copy import deepcopy
from datetime import date
import unittest
import semantic_query as sq
from semantic_predicates import verify_record_scope,qualifier_verdict,publication_cohort_fragments
from semantic_candidate_scope import scope_groups

def compile(q,**kw):
    return sq.compile_query(q,today="2026-12-04",use_model=False,**kw)
def rehash(c):
    c["interpretation_hash"]=sq._hash({k:v for k,v in c.items() if k not in ("interpretation_hash","model_usage","delivery")})
    return c
def publication():
    return dict(name="olaparib",product_names=["olaparib"],event="publication",date="2012-03-27",nct="",countries=[],
        source_publication_date="2012-03-27",source_has_results=True,phase="PHASE2",
        source_title="Olaparib maintenance therapy in platinum-sensitive relapsed ovarian cancer",
        source_abstract="Patients with platinum-sensitive relapsed serous ovarian cancer were randomized to receive olaparib or placebo.",
        source_abstract_sections=[dict(label="METHODS",nlm_category="METHODS",text="Patients with platinum-sensitive relapsed serous ovarian cancer were randomized to receive olaparib or placebo.")])
HISTORICAL="На 01.04.2012 оцените olaparib как поддерживающую терапию платиночувствительного рецидивирующего серозного рака яичника. Воспроизведите сравнительный эффект и укажите ограничения."

class CompositionTests(unittest.TestCase):
    def test_legacy_sealed_compiler_contract_still_validates(self):
        from pathlib import Path
        import json
        old=json.loads((Path(__file__).parent/"fixtures/semantic_query/legacy-compiler-v1.0.json").read_text())
        self.assertEqual(old["provenance"]["compiler"],"semantic-compiler/1.0")
        self.assertTrue(sq.validate(old)["valid"],sq.validate(old))
    def test_followup_inherits_cutoff_without_requiring_api_to_repeat_it(self):
        parent=compile(HISTORICAL)
        child=sq.compile_query("Только в США.",previous=parent)
        self.assertEqual(child["as_of"],parent["as_of"])
        self.assertEqual(child["retrieval"]["end"],parent["retrieval"]["end"])
    def test_only_design_modifier_is_part_of_enforced_span(self):
        c=compile("Найди только двойные слепые исследования olaparib при раке яичников.")
        qualifier=c["retrieval"]["clinical_qualifiers"][0]
        self.assertEqual(qualifier["source"]["text"],"только двойные слепые исследования")
        r=publication();r.update(event="trial_results",countries=["US"],source_title="Olaparib ovarian cancer",source_design={"designInfo":{"maskingInfo":{"masking":"DOUBLE"}}})
        self.assertTrue(verify_record_scope(r,c)["passed"])
        r["source_design"]["designInfo"]["maskingInfo"]["masking"]="NONE"
        self.assertFalse(verify_record_scope(r,c)["passed"])
    def test_query_compiler_does_not_remove_unknown_population_filter(self):
        c=compile("Найди olaparib при раке яичников только для беременных.")
        self.assertEqual(c["status"],"needs_clarification")
        self.assertTrue(any("беремен" in r["source"]["text"] for r in c["constraints"]))
    def test_as_of_is_knowledge_cutoff(self):
        c=compile(HISTORICAL);self.assertEqual(c["status"],"admitted")
        self.assertEqual((c["as_of"],c["retrieval"]["start"],c["retrieval"]["end"]),("2012-04-01","1900-01-01","2012-04-01"))
        self.assertEqual(len(c["retrieval"]["clinical_qualifiers"]),4)
        self.assertTrue(c["analysis"]["obligations"])
    def test_explicit_clock_conflict_blocks(self):
        c=compile(HISTORICAL,as_of_explicit=True)
        self.assertEqual(c["status"],"needs_clarification")
        self.assertIn("knowledge_cutoff_conflicts_with_as_of",[v["reason"] for v in c["unresolved"]])
    def test_explicit_clock_agrees(self):
        c=sq.compile_query(HISTORICAL,today="2012-04-01",as_of_explicit=True)
        self.assertEqual(c["status"],"admitted")
    def test_cutoff_plus_separate_period(self):
        c=compile("По состоянию на 31.12.2018 найди olaparib при раке яичников за 2017 год.")
        self.assertEqual((c["retrieval"]["start"],c["retrieval"]["end"]),("2017-01-01","2017-12-31"))
        self.assertEqual(c["as_of"],"2018-12-31")
    def test_year_to_year(self):
        c=compile("Найди olaparib при раке яичников с 2020 по 2025.")
        self.assertEqual((c["retrieval"]["start"],c["retrieval"]["end"]),("2020-01-01","2025-12-31"))
    def test_named_subject_not_accidental_freshness(self):
        c=compile("Установите olaparib при раке яичников.")
        self.assertEqual(c["retrieval"]["start"],"1900-01-01")
    def test_output_obligation_not_lost(self):
        q="Разбери olaparib при раке яичников. Сопоставьте первичную статью и сообщение о сделке."
        c=compile(q);self.assertEqual(c["status"],"admitted")
        self.assertTrue(any("сообщение о сделке" in o["text"] for o in c["analysis"]["obligations"]))
        self.assertEqual(c["retrieval"]["products"],["olaparib"])
    def test_hard_filter_inside_requested_analysis_not_erased(self):
        c=compile("Разбери olaparib при раке яичников. Оцените эффективность только у пациентов старше 70 лет.")
        self.assertEqual(c["status"],"needs_clarification")
        self.assertTrue(any(v["kind"]=="hard_filter" and "70" in v["value"] for v in c["constraints"]))
    def test_prior_drug_is_not_primary_selector(self):
        c=compile("Разбери pembrolizumab при меланоме. Отделите предшествующий ipilimumab и сравнение выживаемости.")
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["products"],["pembrolizumab"])
        self.assertTrue(any(r["canonical"]=="ipilimumab" and r["role"]=="prior_therapy" for r in c["analysis"]["asset_roles"]))
    def test_comparator_role(self):
        c=compile("Оцените semaglutide для ожирения. Сопоставьте liraglutide и безопасность.")
        self.assertEqual(c["retrieval"]["products"],["semaglutide"])
        self.assertTrue(any(r["role"]=="comparator" for r in c["analysis"]["asset_roles"]))
    def test_regimen_not_renamed_to_single_component(self):
        c=compile("Разбери iniparib плюс gemcitabine/carboplatin при метастатическом TNBC.")
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["products"],["iniparib"])
        self.assertEqual({r["canonical"] for r in c["analysis"]["asset_roles"] if r["role"]=="regimen_component"},{"gemcitabine","carboplatin"})
    def test_explicit_comparison_uses_union_subjects(self):
        c=compile("Сравни pembrolizumab и nivolumab при melanoma.")
        self.assertEqual(c["status"],"admitted");self.assertEqual(c["retrieval"]["product_logic"],"any")
        self.assertIn(" OR ",c["retrieval"]["text"])
    def test_unqualified_multiple_names_still_block(self):
        c=compile("Найди pembrolizumab и nivolumab при melanoma.")
        self.assertEqual(c["status"],"needs_clarification")
    def test_alternative_names_are_unverified_identity_obligation(self):
        c=compile("Разбери LN-144/lifileucel при меланоме.")
        self.assertEqual(c["status"],"admitted");self.assertEqual(c["retrieval"]["product_logic"],"any")
        self.assertTrue(any(o["kind"]=="identity" for o in c["analysis"]["obligations"]))
        self.assertIs(c["provenance"]["identity_decision"],False)
    def test_market_looks_forward(self):
        c=compile("Разбери semaglutide при ожирении для российского рынка.")
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["countries"],["US","JP","CN"]);self.assertEqual(c["retrieval"]["market_countries"],["RU"])
    def test_missing_corpus_blocks_all_public_retrieval(self):
        c=compile("Найдите в корпусе olaparib при раке яичников.")
        self.assertEqual(c["status"],"needs_clarification");self.assertEqual(c["analysis"]["source_scope"],{"kind":"provided_corpus","available":False})
    def test_followup_preserves_qualifiers_and_obligations(self):
        c=compile(HISTORICAL);follow=sq.compile_query("Только в США.",today="2012-04-01",previous=c)
        self.assertEqual(follow["retrieval"]["clinical_qualifiers"],c["retrieval"]["clinical_qualifiers"])
        self.assertEqual(follow["analysis"]["obligations"],c["analysis"]["obligations"])
        self.assertTrue(sq.validate(follow)["valid"])
    def test_typed_span_tamper_fails_even_after_rehash(self):
        c=compile(HISTORICAL);c["retrieval"]["clinical_qualifiers"][0]["source"]["text"]="different"
        self.assertFalse(sq.validate(rehash(c))["valid"])
    def test_initial_gene_exception_not_parent_exclusion(self):
        c=compile("Найдите все первоначальные одобрения FDA CD19-направленных аутологичных CAR-T продуктов в 2017 году. Не включайте новые показания последующих лет, антитела или генотерапии другого типа.")
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["modalities"],["car_t"])
        self.assertEqual(c["retrieval"]["compound_exclusions"][0]["except_values"],["car_t"])
        self.assertNotIn("gene",[v["value"] for v in c["retrieval"]["exclusions"]])
    def test_initial_modifier_survives_intervening_regulator(self):
        c=compile("Initial FDA approval of cellular therapy in 2025.")
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["regulatory_action"],"initial_approval")
    def test_country_and_calendar_year_never_become_drug_code(self):
        c=compile("trastuzumab breast cancer clinical trials in USA 2000-01-01 to 2026-12-04")
        self.assertEqual(c["status"],"admitted")
        self.assertEqual(c["retrieval"]["products"],["trastuzumab"])
    def test_literal_names_are_not_generic_biochemistry(self):
        c=compile("Find nucleotide drugs.")
        self.assertEqual(c["retrieval"]["products"],[])
        self.assertEqual(c["status"],"needs_clarification")

class SourceScopeTests(unittest.TestCase):
    def setUp(self):
        self.c=compile(HISTORICAL);self.record=publication()
    def test_primary_cohort_passes_without_invented_sites(self):
        proof=verify_record_scope(self.record,self.c)
        self.assertTrue(proof["passed"],proof)
        self.assertFalse(proof["identity_assertion"]);self.assertFalse(proof["clinical_effect_admission"])
    def test_known_source_after_cutoff_fails(self):
        self.record["date"]="2013-01-01";self.assertFalse(verify_record_scope(self.record,self.c)["passed"])
    def test_explicit_geography_cannot_use_affiliation(self):
        c=compile(HISTORICAL.replace("рака яичника","рака яичника в США"))
        self.record["affiliation"]="Boston, USA"
        self.assertFalse(verify_record_scope(self.record,c)["passed"])
    def test_excluded_unknown_country_is_held(self):
        c=compile("На 01.04.2012 найди olaparib при раке яичников, исключая США.")
        self.assertFalse(verify_record_scope(self.record,c)["passed"])
    def test_background_cannot_supply_missing_histology(self):
        self.record["source_abstract_sections"]=[
            dict(label="BACKGROUND",nlm_category="BACKGROUND",text="Previous trials in serous ovarian cancer were successful."),
            dict(label="METHODS",nlm_category="METHODS",text="Patients with platinum-sensitive relapsed ovarian cancer were randomized to olaparib or placebo.")]
        self.record["source_abstract"]="Patients with serous ovarian cancer received treatment in earlier trials."
        self.record["source_text"]=self.record["source_abstract"]
        proof=verify_record_scope(self.record,self.c)
        self.assertFalse(proof["passed"])
        self.assertFalse(next(x for x in proof["checks"] if x["kind"]=="histology")["passed"])
    def test_unstructured_historical_clause_does_not_create_cohort(self):
        self.record.pop("source_abstract_sections")
        self.record["source_abstract"]="Earlier trials enrolled patients with serous ovarian cancer."
        self.assertFalse(verify_record_scope(self.record,self.c)["passed"])
    def test_negated_eligibility_does_not_satisfy_inclusion(self):
        qual=self.c["retrieval"]["clinical_qualifiers"][1]
        r={"event":"trial_results","source_title":"Olaparib ovarian cancer","source_eligibility":{"eligibilityCriteria":"Exclusion criteria:\nPatients with platinum-sensitive ovarian cancer."}}
        self.assertFalse(qualifier_verdict(r,qual)["passed"])
    def test_heterogeneous_sensitivity_held(self):
        self.record["source_abstract_sections"][0]["text"]+=" Patients with platinum-resistant disease were also enrolled."
        self.assertFalse(verify_record_scope(self.record,self.c)["passed"])
    def test_other_arm_cannot_supply_maintenance(self):
        qual=self.c["retrieval"]["clinical_qualifiers"][0]
        r={"event":"trial_results","source_title":"Olaparib induction versus nivolumab maintenance",
           "source_intervention_records":[{"name":"olaparib","description":"Induction treatment."},{"name":"nivolumab","description":"Maintenance therapy."}]}
        self.assertFalse(qualifier_verdict(r,qual,["olaparib"])["passed"])
        self.assertTrue(qualifier_verdict(r,qual,["nivolumab"])["passed"])
    def test_title_does_not_transfer_across_placebo_conjunction(self):
        qual=self.c["retrieval"]["clinical_qualifiers"][0]
        record={"event":"trial_results","source_title":"Maintenance therapy with placebo and olaparib induction in Ovarian Cancer",
                "source_intervention_records":[{"name":"olaparib","description":"Induction","armGroupLabels":["A"]},{"name":"placebo","description":"Maintenance","armGroupLabels":["B"]}]}
        self.assertFalse(qualifier_verdict(record,qual,["olaparib"])["passed"])
    def test_separate_methods_cohorts_cannot_supply_a_joint_population(self):
        self.record["source_title"]="Olaparib maintenance in ovarian cancer"
        self.record["source_abstract_sections"]=[dict(label="METHODS",nlm_category="METHODS",
            text="We enrolled platinum-sensitive relapsed serous ovarian cancer patients in cohort A for placebo. Cohort B patients received olaparib maintenance therapy.")]
        proof=verify_record_scope(self.record,self.c)
        self.assertFalse(proof["passed"])
        self.assertTrue(any(x["kind"]=="cohort_binding" and not x["passed"] for x in proof["checks"]))
    def test_cohort_methods_do_not_use_control_only_property(self):
        self.record["source_title"]="Olaparib in platinum-sensitive relapsed ovarian cancer"
        self.record["source_abstract_sections"][0]["text"]="The control arm received maintenance therapy. Patients with serous ovarian cancer were enrolled."
        self.assertFalse(verify_record_scope(self.record,self.c)["passed"])
    def test_scope_record_hash_is_stable_under_recheck(self):
        p=verify_record_scope(self.record,self.c)
        r=dict(self.record,semantic_scope=p)
        self.assertEqual(p["source_record_sha256"],verify_record_scope(r,self.c)["source_record_sha256"])
    def test_publication_not_registry_results_date(self):
        c=compile("Результаты опубликованы с 01.03.2012 по 01.04.2012 для olaparib при раке яичников.")
        self.assertEqual(c["retrieval"]["date_field"],"result_posted")
        self.assertFalse(verify_record_scope(self.record,c)["passed"])
    def test_regulatory_prior_therapy_does_not_change_product_target_or_modality(self):
        c=compile("Найди одобрения FDA аутологичных CD19 CAR-T продуктов в 2017 году, исключая антитела.")
        record=dict(name="Example T product",product_names=["Example T product"],kind="cell",event="regulatory",
                    countries=["US"],date="2017-06-01",source_text="Initial indication: prior anti-CD38 monoclonal antibody and allogeneic transplant.",
                    source_intervention_records=[dict(name="Example T product",description="Autologous CD19-directed CAR-positive T cells.")],
                    source_interventions=["Example T product"],interventions=["Example T product"])
        self.assertEqual(c["status"],"admitted")
        self.assertTrue(verify_record_scope(record,c)["passed"])
        groups=[dict(key="cell",name="Example T product",aliases=["Example T product"],kind="cell",indices=[0])]
        self.assertEqual(len(scope_groups(groups,[record],c)["groups"]),1)
        other=compile("Найди одобрения FDA CD38 CAR-T продуктов в 2017 году.")
        self.assertFalse(verify_record_scope(record,other)["passed"])
        self.assertEqual(len(scope_groups(groups,[record],other)["groups"]),0)
    def test_initial_approval_requires_real_sha(self):
        c=compile("Найди первые одобрения FDA olaparib в 2014 году.")
        text="BLA APPROVAL\n125555/0\nolaparib"
        r=dict(name="olaparib",event="regulatory",date="2014-12-01",countries=["US"],source_text=text,
               source_regulatory_action="initial_approval",source_action_evidence={"verified":True,"source_quote":text,"source_locator":"letter:p1","source_sha256":None})
        self.assertFalse(verify_record_scope(r,c)["passed"])
        r["source_action_evidence"]["source_sha256"]="a"*64;r["source_documents"]=[{"sha256":"a"*64}]
        self.assertTrue(verify_record_scope(r,c)["passed"])
        r["source_action_evidence"]["source_sha256"]="b"*64
        self.assertFalse(verify_record_scope(r,c)["passed"])
    def test_regimen_separate_arms_do_not_satisfy_coadministration(self):
        c=compile("Разбери iniparib плюс gemcitabine/carboplatin при TNBC.")
        r=dict(name="iniparib",event="publication",date="2020-01-01",source_title="Iniparib in triple-negative breast cancer",countries=[],
            source_intervention_records=[{"name":"iniparib","armGroupLabels":["A"]},{"name":"gemcitabine","armGroupLabels":["B"]},{"name":"carboplatin","armGroupLabels":["B"]}])
        self.assertFalse(verify_record_scope(r,c)["passed"])
        r["source_intervention_records"][0]["armGroupLabels"]=["B"]
        self.assertTrue(verify_record_scope(r,c)["passed"])
    def test_unstructured_native_node_uses_current_cohort_only(self):
        self.record["source_abstract_sections"]=[dict(label="",nlm_category="",text=self.record["source_abstract"])]
        self.assertTrue(verify_record_scope(self.record,self.c)["passed"])
        self.record["source_abstract"]="Previous trials enrolled patients with serous ovarian cancer."
        self.assertFalse(verify_record_scope(self.record,self.c)["passed"])
    def test_randomization_native_allocation_gate(self):
        c=compile("randomized breast cancer trials in USA 2000-01-01 to 2026-12-04")
        self.assertEqual(c["status"],"admitted")
        r=dict(name="olaparib",event="trial_results",date="2025-01-01",countries=["US"],
               source_conditions=["Breast Cancer"],source_title="Breast cancer trial",
               source_design={"designInfo":{"allocation":"RANDOMIZED"}})
        self.assertTrue(verify_record_scope(r,c)["passed"])
        r["source_design"]["designInfo"]["allocation"]="NON_RANDOMIZED"
        self.assertFalse(verify_record_scope(r,c)["passed"])
        r["source_design"]={}
        self.assertFalse(verify_record_scope(r,c)["passed"])
    def test_candidate_cell_origin_cannot_transfer(self):
        c=compile("Найди аутологичные CAR-T продукты за 2025 год.")
        events=[dict(name="A / B",event="trial_results",date="2025-12-01",source_title="Cell products",
             source_interventions=["A","B"],interventions=["A","B"],source_intervention_records=[
               {"name":"A","description":"Autologous CAR-T cells."},{"name":"B","description":"Allogeneic CAR-T cells."}])]
        groups=[dict(key="a",name="A",aliases=["A"],kind="cell",indices=[0]),dict(key="b",name="B",aliases=["B"],kind="cell",indices=[0])]
        out=scope_groups(groups,events,c)
        self.assertEqual([x["name"] for x in out["groups"]],["A"])
        self.assertEqual([x["name"] for x in out["excluded"]],["B"])

if __name__=="__main__":unittest.main()
