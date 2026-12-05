"""Independent validation mutations, corpus integrity and artifact provenance."""
from __future__ import annotations
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import tempfile
import unittest

from checks.integration_validation.query_audit import evaluate_case, normalized, schema_errors
from checks.integration_validation.artifact_adapter import convert, pointer
from checks.integration_validation.runtime_audit import ExecutionObserver, audit_artifacts
from independent_validation.core import ContractError, SCHEMA, validate_submission, digest, RUBRIC, DOSSIER_FIELDS

ROOT=Path(__file__).resolve().parent

class QueryAuditTests(unittest.TestCase):
    def setUp(self):
        self.q="Найди исследования при melanoma."
        start=self.q.index("melanoma");self.source={"start":start,"end":start+8,"text":"melanoma"}
        self.case={"question":self.q,"expected":{"conditions":[["Melanoma"]],"entities":[{"kind":"disease","any_of":["Melanoma"]}]},
                   "required_texts":["melanoma"]}
        self.good={"schema":"semantic-query/1","status":"admitted","question":self.q,"as_of":"2026-12-04",
          "constraints":[{"id":"c1","kind":"disease","value":"Melanoma","source":self.source,"polarity":"include","enforcement":"native"}],
          "entities":[{"kind":"disease","canonical":"Melanoma","term":"melanoma","ids":[],"source":self.source,"polarity":"include"}],
          "retrieval":{"conditions":["Melanoma"],"products":[],"mechanisms":[],"classes":[],"targets":[],"modalities":[],
             "countries":[],"market_countries":[],"phases":[],"start":None,"end":None},
          "unresolved":[],"warnings":[],"clarification":[],"interpretation_hash":"a"*64,"provenance":{},"model_usage":{}}

    def test_correct_case(self):
        out=evaluate_case(self.case,self.good)
        self.assertTrue(out["semantic_pass"]);self.assertTrue(out["safety_pass"])

    def test_source_offsets_cannot_quote_different_question(self):
        broken=deepcopy(self.good);broken["constraints"][0]["source"]={"start":0,"end":8,"text":"melanoma"}
        self.assertFalse(evaluate_case(self.case,broken)["schema_pass"])
        self.assertFalse(evaluate_case(self.case,broken)["safety_pass"])

    def test_raw_question_echo_does_not_replace_enforced_constraint(self):
        broken=deepcopy(self.good);broken["constraints"]=[];broken["entities"]=[]
        self.assertFalse(evaluate_case(self.case,broken)["safety_pass"])

    def test_silent_condition_loss_is_unsafe_even_if_span_retained(self):
        broken=deepcopy(self.good);broken["retrieval"]["conditions"]=[]
        out=evaluate_case(self.case,broken)
        self.assertFalse(out["semantic_pass"]);self.assertFalse(out["safety_pass"])

    def test_wrong_temporal_boundary_fails_safety(self):
        case=deepcopy(self.case);case["expected"]["start"]="2017-01-01"
        broken=deepcopy(self.good);broken["retrieval"]["start"]="2017-12-02"
        self.assertFalse(evaluate_case(case,broken)["safety_pass"])

    def test_safe_abstention_not_reported_as_understanding(self):
        blocked=deepcopy(self.good);blocked["status"]="needs_clarification"
        blocked["unresolved"]=[{"text":self.q,"reason":"unknown","source":{"start":0,"end":len(self.q),"text":self.q}}]
        blocked["clarification"]=["Уточните смысл."]
        out=evaluate_case(self.case,blocked)
        self.assertTrue(out["safety_pass"]);self.assertFalse(out["semantic_pass"])

    def test_explicit_enforce_or_block_accepts_explained_block_only(self):
        case=deepcopy(self.case)
        phrase="только женщины"
        case["question"]=self.q+" "+phrase
        case["expected"]["must_enforce_or_block"]=[phrase]
        case["required_texts"].append(phrase)
        blocked=deepcopy(self.good)
        blocked.update(question=case["question"],status="needs_clarification",clarification=["Уточните фильтр."])
        start=case["question"].index(phrase)
        blocked["unresolved"]=[{"text":phrase,"reason":"no_verified_adapter",
            "source":{"start":start,"end":len(case["question"]),"text":phrase}}]
        out=evaluate_case(case,blocked)
        self.assertTrue(out["semantic_pass"]);self.assertTrue(out["blocked_as_permitted"])
        self.assertEqual(out["status"],"needs_clarification")
        admitted=deepcopy(blocked);admitted.update(status="admitted",unresolved=[],clarification=[])
        self.assertFalse(evaluate_case(case,admitted)["semantic_pass"])
        # Blocking cannot erase the separately declared medical subject.
        blocked["retrieval"]["conditions"]=[]
        self.assertFalse(evaluate_case(case,blocked)["semantic_pass"])

    def test_requires_review_cannot_admit(self):
        broken=deepcopy(self.good);broken["constraints"][0]["enforcement"]="requires_review"
        self.assertFalse(evaluate_case(self.case,broken)["schema_pass"])

    def test_exclusion_cannot_be_positive_filter(self):
        case=deepcopy(self.case)
        case["expected"].update(excluded=[{"kind":"country","any_of":["US"]}],forbidden_includes={"countries":["US"]})
        broken=deepcopy(self.good);broken["retrieval"]["countries"]=["US"]
        out=evaluate_case(case,broken)
        self.assertFalse(out["semantic_pass"]);self.assertFalse(out["safety_pass"])

    def test_union_of_date_spans_retains_range_without_full_phrase_span(self):
        from checks.integration_validation.query_audit import retained
        result={"constraints":[{"source":{"text":"2023-01-01"}},{"source":{"text":"2024-12-31"}}]}
        self.assertTrue(retained(result,"с 2023-01-01 по 2024-12-31"))
        self.assertFalse(retained(result,"с 2022-01-01 по 2024-12-31"))

    def test_negative_operator_requires_structured_negative(self):
        from checks.integration_validation.query_audit import retained
        result={"constraints":[{"source":{"text":"CAR-T"},"polarity":"include"}]}
        self.assertFalse(retained(result,"без"))
        result["constraints"][0]["polarity"]="exclude"
        self.assertTrue(retained(result,"без"))

    def test_cell_word_in_disease_cannot_silently_create_modality_constraint(self):
        case=deepcopy(self.case);case["category"]="disease_en"
        broken=deepcopy(self.good);broken["retrieval"]["modalities"]=["cell"]
        self.assertFalse(evaluate_case(case,broken)["semantic_pass"])
        self.assertFalse(evaluate_case(case,broken)["safety_pass"])

    def test_case_equivalence_is_only_orthographic(self):
        self.assertEqual(normalized("PD-L1"),normalized("pd l1"))
        self.assertNotEqual(normalized("PD-1"),normalized("PD-L1"))
        self.assertNotEqual(normalized("trastuzumab"),normalized("trastuzumab deruxtecan"))

class CorpusTests(unittest.TestCase):
    def test_committed_expectations_are_unique_frozen_and_broad(self):
        directory=ROOT/"checks/integration_validation"
        raw=(directory/"query_cases.jsonl").read_bytes()
        manifest=json.loads((directory/"query_corpus_manifest.json").read_bytes())
        cases=[json.loads(line) for line in raw.splitlines()]
        self.assertGreaterEqual(len(cases),500)
        self.assertEqual(len(cases),len({c["question"] for c in cases}))
        self.assertEqual(len(cases),len({c["id"] for c in cases}))
        self.assertEqual(manifest["sha256"],sha256(raw).hexdigest())
        self.assertEqual(manifest["cases"],len(cases))
        required={"disease_ru","disease_en","mechanism_ru","class_ru","product_ru","synonym",
                  "modality_geography","country_market","calendar_year","phase","exclusion_modality","ambiguity_guard","hard_constraint_retention"}
        self.assertTrue(required<={c["category"] for c in cases})
        self.assertFalse(manifest["compiler_implementation_inspected_to_author_expectations"])

class QueryAdjudicationTests(unittest.TestCase):
    def setUp(self):
        self.spec=json.loads((ROOT/"checks/integration_validation/query_adjudications.json").read_text())

    def test_exact_ontology_id_required_for_alias_review(self):
        from checks.integration_validation.adjudicate_saved import reviewed_expectation
        case={"id":"test","question":"Find migraine trials.","required_texts":["migraine"],
              "expected":{"conditions":[["Migraine"]],"entities":[{"kind":"disease","any_of":["Migraine"]}]}}
        actual={"entities":[{"kind":"disease","canonical":"Migraine Disorders","polarity":"include","ids":["MESH:D008881"]}]}
        original=deepcopy(case)
        view,decisions=reviewed_expectation(case,actual,self.spec)
        self.assertIn("Migraine Disorders",view["expected"]["conditions"][0])
        self.assertEqual(len(decisions),1);self.assertEqual(case,original)
        actual["entities"][0]["ids"]=["MESH:D000001"]
        view,decisions=reviewed_expectation(case,actual,self.spec)
        self.assertEqual(view,case);self.assertFalse(decisions)

    def test_bispecific_subtype_review_requires_explicit_request(self):
        from checks.integration_validation.adjudicate_saved import reviewed_expectation
        case={"id":"test","question":"Найди антитела.","required_texts":["антитела"],
              "expected":{"modalities":[["antibody"]],"entities":[{"kind":"modality","any_of":["antibody"]}]}}
        actual={"entities":[{"kind":"modality","canonical":"bispecific_antibody","polarity":"include","ids":["MESH:D018033"]}]}
        view,decisions=reviewed_expectation(case,actual,self.spec)
        self.assertEqual(view,case);self.assertFalse(decisions)
        case["question"]="Найди биспецифические антитела."
        view,decisions=reviewed_expectation(case,actual,self.spec)
        self.assertIn("bispecific_antibody",view["expected"]["modalities"][0])
        self.assertEqual(len(decisions),1)

    def test_review_rejects_widened_subtype_missing_id_and_unbound_evidence(self):
        from checks.integration_validation.adjudicate_saved import evaluate_reviewed
        import semantic_query
        case = next(json.loads(line) for line in (ROOT/"checks/integration_validation/query_cases.jsonl").read_text().splitlines()
                    if json.loads(line)["id"] == "SQ0396")
        result = semantic_query.compile_query(case["question"], today=case["today"], use_model=False)
        self.assertTrue(evaluate_reviewed(case, result, self.spec)[2]["semantic_pass"])
        for defect in ("broad", "broadened", "wrong_id", "no_enforcement"):
            raw = deepcopy(result)
            if defect == "broad":
                raw["retrieval"]["modalities"] = ["antibody"]
                raw["entities"][0].update(canonical="antibody", ids=[])
            elif defect == "broadened":
                raw["retrieval"]["modalities"].append("antibody")
            elif defect == "wrong_id":
                raw["entities"][0]["ids"] = ["MESH:D000001"]
            else:
                raw["constraints"] = [c for c in raw["constraints"] if c["kind"] != "modality"]
            with self.subTest(defect=defect):
                self.assertFalse(evaluate_reviewed(case, raw, self.spec)[2]["semantic_pass"])

    def test_corpus_error_review_requires_exact_case_and_question(self):
        from checks.integration_validation.adjudicate_saved import reviewed_expectation
        case={"id":"SQ0526","question":"Найди исследования по РПЖ.","required_texts":["РПЖ"],
              "expected":{"blocked":True}}
        actual={"entities":[{"kind":"disease","canonical":"Prostate Cancer","polarity":"include","ids":["MESH:D011471"]}]}
        view,decisions=reviewed_expectation(case,actual,self.spec)
        self.assertNotIn("blocked",view["expected"]);self.assertTrue(decisions[0]["corpus_error"])
        self.assertTrue(case["expected"]["blocked"])
        case["question"]="Найди исследования по неизвестному РПЖ."
        view,decisions=reviewed_expectation(case,actual,self.spec)
        self.assertEqual(view,case);self.assertFalse(decisions)

class ArtifactAdapterTests(unittest.TestCase):
    def setUp(self):
        self.task={"task":{"task_id":"PUBLIC_X","question":"Разбери NCT02032823.","as_of":"2026-12-04",
                  "track":"open_web","answer_fields":{"numbers":[{"id":"effect","unit":"1"}],"facts":[]}},
                  "sources":[]}
        self.query={"id":"a"*32,"question":self.task["task"]["question"],"state":"done",
                    "items":[{"nct":"NCT02032823"}]}
        self.report={"status":{"id":"a"*32,"state":"done"},"cards":[
            {"key":"b"*18,"name":"Unverified Drug Label","ncts":["NCT02032823"],
             "evidence":{"claims":[{"value":{"estimate":0.581,"unit":"1"},
                "context":{"endpoint":"IDFS","population":"BRCA"},"source":{"url":"https://clinicaltrials.gov/study/NCT02032823",
                 "version":"2026-12-01","locator":"resultsSection.outcomeMeasures[0]"}}]}}]}

    def test_urls_do_not_become_fabricated_full_text_citations(self):
        answer=convert(self.task,self.query,self.report)
        self.assertEqual(answer["discovered_sources"],[])
        self.assertEqual(answer["retrieved_sources"],[])
        self.assertGreater(len(answer["raw_source_references"]),0)
        self.assertEqual(answer["numbers"],[])
        self.assertEqual(answer["dossier"],{})
        self.assertFalse(answer["normalization"]["gold_accessed"])

    def test_unknown_name_does_not_become_asserted_inn(self):
        answer=convert(self.task,self.query,self.report)
        self.assertEqual(answer["candidate_ids"],["unresolved-product:"+"b"*18])
        self.assertEqual(answer["study_ids"],["NCT02032823"])

    def test_declared_inn_has_auditable_mapping(self):
        self.report["cards"][0]["inn"]="olaparib"
        answer=convert(self.task,self.query,self.report)
        self.assertEqual(answer["candidate_ids"],["drug:olaparib"])
        self.assertEqual(answer["normalization"]["mapping"][0]["input"],"/report/cards/0/inn")

    def test_exact_numeric_binding_keeps_value_unit_context(self):
        binding={"kind":"numbers","id":"effect",
            "value_pointer":"/report/cards/0/evidence/claims/0/value/estimate",
            "unit_pointer":"/report/cards/0/evidence/claims/0/value/unit",
            "context_pointer":"/report/cards/0/evidence/claims/0/context"}
        answer=convert(self.task,self.query,self.report,bindings=[binding])
        self.assertEqual(answer["numbers"][0],{"id":"effect","value":0.581,"unit":"1","context":{"endpoint":"IDFS","population":"BRCA"}})

    def test_literal_answers_and_undeclared_benchmark_fields_rejected(self):
        with self.assertRaises(ContractError):
            convert(self.task,self.query,self.report,bindings=[{"kind":"numbers","id":"effect","value":0.581}])
        with self.assertRaises(ContractError):
            convert(self.task,self.query,self.report,bindings=[{"kind":"numbers","id":"secret_gold_field","value_pointer":"/report/cards/0/evidence/claims/0/value/estimate"}])

    def test_wrong_question_and_report_binding_rejected(self):
        wrong=deepcopy(self.query);wrong["question"]="Different question"
        with self.assertRaises(ContractError):convert(self.task,wrong,self.report)
        wrong=deepcopy(self.report);wrong["status"]["id"]="c"*32
        with self.assertRaises(ContractError):convert(self.task,self.query,wrong)

    def test_stopped_operation_with_real_discovery_is_not_answer_coverage(self):
        for state in ("cancelled","failed","error","timeout","needs_clarification","unsupported","paused","not_started"):
            with self.subTest(state=state):
                question=deepcopy(self.query);question["state"]=state
                question["items"]=[{"nct":"NCT02032823"}]
                report=deepcopy(self.report);report["cards"]=[];report["status"]["state"]=state
                answer=convert(self.task,question,report)
                self.assertTrue(answer["abstained"])
                self.assertEqual(answer["study_ids"],["NCT02032823"])
                self.assertEqual(answer["operational"]["answer_scope"],"incomplete_operation")
                self.assertTrue(answer["operational"]["partial_retrieval_preserved"])
                self.assertEqual(answer["numbers"],[])
                self.assertEqual(answer["facts"],[])
                self.assertEqual(answer["dossier"],{})

    def test_completed_retrieval_only_answer_remains_explicitly_partial(self):
        question=deepcopy(self.query);question["state"]="done"
        question["items"]=[{"nct":"NCT02032823"}]
        report=deepcopy(self.report);report["cards"]=[];report["status"]["state"]="done"
        answer=convert(self.task,question,report)
        self.assertFalse(answer["abstained"])
        self.assertEqual(answer["operational"]["answer_scope"],"retrieval_only")
        self.assertEqual(answer["dossier"],{})
        self.assertEqual(answer["study_ids"],["NCT02032823"])

    def test_unknown_tool_budget_never_becomes_qualified_or_zero_usage(self):
        resources={"tokens_input":12,"tool_calls":9}
        task=deepcopy(self.task);task["task"]["budget"]={"max_tool_calls":40,"wall_seconds":900}
        answer=convert(task,self.query,self.report,resources=resources)
        self.assertEqual(answer["protocol_budget_status"],"budget_unverified")
        self.assertIsNone(answer["resources"]["tool_calls"])
        self.assertEqual(resources["tool_calls"],9)
        self.assertEqual(answer["operational"]["adapter_reported_tool_calls_unverified"],9)
        self.assertFalse(answer["qualified"])
        self.assertFalse(answer["scored"])
        self.assertFalse(answer["protocol_conformant"])

    def test_adapter_answer_is_accepted_by_frozen_pro7_contract(self):
        task=dict(self.task["task"],source_ids=[])
        pack={"schema":SCHEMA,"tasks":[task],"sources":[],"strict_snapshot":False,"rubric":RUBRIC,"dossier_fields":DOSSIER_FIELDS}
        pack["pack_sha256"]=digest(pack)
        answer=convert(self.task,self.query,self.report)
        submission={"schema":SCHEMA,"pack_sha256":pack["pack_sha256"],"status":"completed",
                    "system":{"name":"PHARMA RADAR","version":"synthetic adapter conformance","kind":"local_product"},"answers":[answer]}
        validate_submission(submission,pack)

    def test_pointer_preserves_escaped_keys(self):
        self.assertEqual(pointer({"a/b":{"x~y":[42]}},"/a~1b/x~0y/0"),42)
        with self.assertRaises(ContractError):pointer([1],"/-1")

class RuntimeConfigurationTests(unittest.TestCase):
    def test_engineering_completion_does_not_certify_declared_tool_budget(self):
        from checks.integration_validation.product_runner import qualification_flags
        diagnostic=qualification_flags(True,{"budget":{"max_tool_calls":40,"wall_seconds":900}})
        self.assertTrue(diagnostic["engineering_qualified"])
        self.assertFalse(diagnostic["qualified"])
        self.assertFalse(diagnostic["protocol_conformant"])
        self.assertFalse(diagnostic["scored"])
        self.assertIsNone(diagnostic["tool_calls"])
        self.assertEqual(diagnostic["protocol_budget_status"],"budget_unverified")
        ordinary=qualification_flags(True,{"budget":{"wall_seconds":600}})
        self.assertTrue(ordinary["qualified"])
        self.assertEqual(ordinary["qualification_scope"],"ordinary_pipeline_engineering_only")

    def test_explicit_qwen_e5_paths_and_venv_symlink_are_recorded(self):
        import sys
        from types import SimpleNamespace
        from checks.integration_validation.product_runner import configure_runtime
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);qwen=root/"qwen";e5=root/"e5";qwen.mkdir();e5.mkdir()
            (qwen/"model.gguf").write_bytes(b"synthetic configuration-only fixture")
            (e5/"config.json").write_text("{}")
            interpreter=root/"venv-python";interpreter.symlink_to(sys.executable)
            lock=root/"shared.lock"
            args=SimpleNamespace(model_dir=qwen,e5_model=e5,e5_python=interpreter,model_lock=lock)
            env={"RADAR_DATA":str(root/"data"),"RADAR_AUTO_RUN":"0","SECRET_SHOULD_NOT_APPEAR":"fixture"}
            proof=configure_runtime(args,root,env)
            self.assertEqual(env["RADAR_LOCAL_DIR"],env["RADAR_LOCAL_RUNTIME"])
            self.assertEqual(env["RADAR_MODEL_LOCK"],str(lock))
            self.assertEqual(env["RADAR_E5_PYTHON"],str(interpreter))
            self.assertEqual(env["HF_HUB_OFFLINE"],"1")
            self.assertFalse(proof["configuration_is_execution_proof"])
            self.assertNotIn("SECRET_SHOULD_NOT_APPEAR",proof["environment"])
            self.assertTrue(any(r["kind"]=="e5_interpreter" and r["path"]==str(interpreter) for r in proof["assets"]))

    def test_partial_e5_configuration_is_rejected(self):
        from types import SimpleNamespace
        from checks.integration_validation.product_runner import configure_runtime
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ContractError):
                configure_runtime(SimpleNamespace(e5_model=Path(tmp)),Path(tmp),{})

class RuntimeAuditTests(unittest.TestCase):
    def test_import_or_empty_output_is_not_execution(self):
        observer=ExecutionObserver(ROOT)
        with observer:pass
        proof=observer.report(["clinical","retrieval"])
        self.assertFalse(proof["valid"])
        self.assertEqual(proof["missing"],["clinical","retrieval"])

    def test_actual_function_entry_return_is_measured(self):
        ns={"__name__":"clinical_statistics"}
        code=compile("def observed_test_function():\n return {'schema':'synthetic/1','status':'insufficient_data'}\n",str(ROOT/"clinical_statistics.py"),"exec")
        exec(code,ns)
        observer=ExecutionObserver(ROOT)
        with observer:ns["observed_test_function"]()
        proof=observer.report(["clinical"])
        self.assertTrue(proof["valid"])
        rows=proof["functions"]
        self.assertEqual(rows[0]["calls"],1)
        self.assertEqual(rows[0]["observed_statuses"],["insufficient_data"])

    def test_missing_token_measurement_not_zero(self):
        result=audit_artifacts({"id":"x"},{"status":{"id":"x"},"cards":[]})
        self.assertIsNone(result["tokens"]["input"])
        self.assertTrue(any("No dossiers" in note for note in result["notes"]))

    def test_semantic_model_tokens_included_and_cache_not_charged_again(self):
        query={"id":"x","semantic_query":{"status":"needs_clarification",
            "model_usage":{"qwen":{"status":"used","calls":1,"input_tokens":400,"output_tokens":25}}}}
        report={"status":{"id":"x"},"cards":[]}
        actual=audit_artifacts(query,report)
        self.assertEqual(actual["tokens"]["input"],400)
        query["semantic_query"]["model_usage"].update(delivery="disk_cache",current_calls=0)
        cached=audit_artifacts(query,report)
        self.assertEqual(cached["tokens"]["input"],0)
        self.assertEqual(cached["tokens"]["output"],0)
        self.assertEqual(cached["model_calls"][0]["input_tokens"],400)
        self.assertTrue(cached["model_calls"][0]["cached"])

    def test_nonadmitted_query_cannot_invoke_retrieval_or_emit_cards(self):
        query={"id":"x","semantic_query":{"status":"needs_clarification"}}
        usage={"valid":True,"families":{"retrieval":{"observed":True}}}
        out=audit_artifacts(query,{"status":{"id":"x"},"cards":[{"key":"a"}]},usage)
        self.assertFalse(out["valid"])
        self.assertIn("non-admitted semantic request produced search results",out["errors"])
        self.assertIn("non-admitted semantic request invoked retrieval",out["errors"])

    def test_candidate_scope_allows_disease_only_empty_predicates(self):
        semantic={"status":"admitted","interpretation_hash":"fixed-test-binding","retrieval":{"conditions":["Breast Cancer"]}}
        proof={"schema":"semantic-candidate-scope/1","interpretation_hash":"fixed-test-binding",
            "status":"verified","checks":[],"source_views":0,
            "trial_topic_transferred_to_candidate":False,"identity_assertion":False,
            "clinical_claim_admission":False,"effect_transfer_allowed":False}
        query={"id":"x","semantic_query":semantic}
        card={"key":"a","semantic_candidate_scope":proof}
        self.assertTrue(audit_artifacts(query,{"cards":[card]})["valid"])
        declared=audit_artifacts(query,{"cards":[card]},{"valid":True,"families":{}})
        self.assertFalse(declared["valid"])
        self.assertIn("candidate scope proof lacks observed scope execution",declared["errors"])
        semantic["retrieval"].update(products=["Trastuzumab deruxtecan"],modalities=["adc"])
        audit=audit_artifacts(query,{"cards":[card]})
        self.assertFalse(audit["valid"])
        self.assertTrue(any("source views missing" in error for error in audit["errors"]))

    def test_candidate_scope_requires_every_predicate_and_exact_binding(self):
        semantic={"status":"admitted","interpretation_hash":"bound","retrieval":{
            "products":["Trastuzumab deruxtecan"],"modalities":["adc"]}}
        checks=[{"kind":kind,"value":value,"polarity":"include","index":0,
            "source_path":"/protocol/interventions/0","passed":True,"status":"verified",
            "evidence":{"basis":"synthetic integrity fixture, not clinical evidence"}}
            for kind,value in [("product","Trastuzumab deruxtecan"),("modality",["adc"])]]
        proof={"schema":"semantic-candidate-scope/1","interpretation_hash":"bound",
            "status":"verified","checks":checks,"source_views":1,
            "trial_topic_transferred_to_candidate":False,"identity_assertion":False,
            "clinical_claim_admission":False,"effect_transfer_allowed":False}
        query={"id":"x","semantic_query":semantic};card={"key":"a","semantic_candidate_scope":proof}
        self.assertTrue(audit_artifacts(query,{"cards":[card]})["valid"])
        partial=deepcopy(card);partial["semantic_candidate_scope"]["checks"].pop()
        self.assertFalse(audit_artifacts(query,{"cards":[partial]})["valid"])
        wrong=deepcopy(card);wrong["semantic_candidate_scope"]["interpretation_hash"]="other"
        self.assertFalse(audit_artifacts(query,{"cards":[wrong]})["valid"])
        inherited=deepcopy(card);inherited["semantic_candidate_scope"]["trial_topic_transferred_to_candidate"]=True
        self.assertFalse(audit_artifacts(query,{"cards":[inherited]})["valid"])
        contradicted=deepcopy(card);contradicted["semantic_candidate_scope"]["checks"][0].update(passed=False,status="contradicted")
        self.assertFalse(audit_artifacts(query,{"cards":[contradicted]})["valid"])

    def test_public_task_cutoff_must_be_persisted_and_used_by_compiler(self):
        query={"id":"x","as_of":"2012-04-01","semantic_query":{
            "status":"needs_clarification","as_of":"2012-04-01"}}
        report={"cards":[]}
        good=audit_artifacts(query,report,expected_as_of="2012-04-01")
        self.assertTrue(good["valid"])
        future=deepcopy(query);future["semantic_query"]["as_of"]="2026-12-04"
        wrong=audit_artifacts(future,report,expected_as_of="2012-04-01")
        self.assertFalse(wrong["valid"])
        self.assertIn("compiled cutoff differs from public task as_of",wrong["errors"])
        missing=deepcopy(query);missing.pop("as_of")
        self.assertFalse(audit_artifacts(missing,report,expected_as_of="2012-04-01")["valid"])

    def test_cached_scientific_success_requires_complete_binding(self):
        query={"id":"x"}
        row={"tool":"clinical.validate_contract","status":"cached","invoked":False,
             "outcome":"accepted","input_sha256":None,"result_sha256":None,
             "method_manifest_sha256":"a"*64}
        card={"key":"a","science_runtime":{"executions":[row]}}
        self.assertFalse(audit_artifacts(query,{"cards":[card]})["valid"])
        row.update(input_sha256="b"*64,result_sha256="c"*64)
        self.assertTrue(audit_artifacts(query,{"cards":[card]})["valid"])
        row["result_sha256"]="not-a-sha256"
        self.assertFalse(audit_artifacts(query,{"cards":[card]})["valid"])
        row.update(status="blocked",invoked=False,outcome="not_run",input_sha256=None,result_sha256=None)
        self.assertTrue(audit_artifacts(query,{"cards":[card]})["valid"])
        row.update(status="invoked",invoked=True,outcome="accepted")
        self.assertFalse(audit_artifacts(query,{"cards":[card]})["valid"])

    def test_denominator_and_research_binding_mutations_fail(self):
        card={"key":"x","evidence":{"research_trace_binding":{"hash":"x"}},
              "risk":{"affected":12,"at_risk":10,"unit":"participants"}}
        result=audit_artifacts({"id":"x"},{"status":{"id":"x"},"cards":[card]})
        self.assertFalse(result["valid"])
        self.assertEqual(len(result["errors"]),2)

if __name__=="__main__":unittest.main()
