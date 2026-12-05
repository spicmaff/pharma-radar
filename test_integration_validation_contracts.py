"""Independent mutations for publication/regulatory/native validation contracts.

Synthetic accounting and source envelopes test the audit, not scientific quality.
"""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys,unittest
from unittest.mock import patch
from checks.integration_validation.runtime_audit import ExecutionObserver,audit_artifacts,candidate_scope_errors,publication_checks,regulatory_projection_checks,digest
from checks.integration_validation.artifact_adapter import convert
ROOT=Path(__file__).parent

def native_card(receipts=None):
    rows=receipts if receipts is not None else [dict(measurement_level="model_call",measurement_id="call-1",
        input_tokens=100,output_tokens=20,invocation="current",reply_received=True,inference_performed=True)]
    return dict(key="a",orchestra={"mode":"DEEP","usage":{"measurement_level":"run_aggregate","measurement_id":"r:usage",
                "input_tokens":100,"output_tokens":20}},
        integration_research={"native":{"schema":"native-deep-continuation/1","run_id":"r","event_chain_valid":True,
            "full_contract_hash":"a"*64,"events_hash":"b"*64,"full_question_completed":False,
            "native_model_measurement_ids":["call-1"],"model_calls":1,"model_call_receipts":rows}})

class RuntimeContractMutations(unittest.TestCase):
    def test_defining_class_does_not_count_as_tool_execution(self):
        ns={"__name__":"clinical_statistics"}
        code=compile("class RegisteredOnly:\n def unused(self): return 42\n",str(ROOT/"clinical_statistics.py"),"exec")
        observer=ExecutionObserver(ROOT)
        with observer:exec(code,ns)
        self.assertFalse(observer.report(["clinical"])["valid"])
        self.assertEqual(observer.report(["clinical"])["families"]["clinical"]["calls"],0)

    def test_native_aggregate_and_duplicate_call_are_not_summed_twice(self):
        card=native_card()
        card["duplicate_view"]=deepcopy(card["integration_research"]["native"]["model_call_receipts"])
        result=audit_artifacts({"id":"x"},{"cards":[card]})
        self.assertTrue(result["valid"],result["errors"])
        self.assertEqual(result["tokens"],{"input":100,"output":20,
            "scope":"sum of measured persisted call rows; missing measurement remains null"})
        self.assertEqual(len(result["aggregate_token_receipts"]),1)
        self.assertEqual(sum(r["counted"] for r in result["model_calls"]),1)

    def test_conflicting_call_id_cannot_be_chosen_silently(self):
        card=native_card();card["duplicate_view"]=deepcopy(card["integration_research"]["native"]["model_call_receipts"])
        card["duplicate_view"][0]["input_tokens"]=101
        result=audit_artifacts({"id":"x"},{"cards":[card]})
        self.assertFalse(result["valid"]);self.assertIsNone(result["tokens"]["input"])
        self.assertTrue(any("conflicting duplicate" in e for e in result["errors"]))

    def test_unknown_timeout_or_missing_call_receipt_is_not_zero(self):
        for rows in [[],[dict(measurement_level="model_call",measurement_id="call-1",
            input_tokens=None,output_tokens=None,inference_performed="unknown",reply_received=False,invocation="current")]]:
            result=audit_artifacts({"id":"x"},{"cards":[native_card(rows)]})
            self.assertIsNone(result["tokens"]["input"])
            self.assertIsNone(result["tokens"]["output"])

    def test_cached_prior_call_is_retained_and_not_charged_as_new_inference(self):
        card=native_card();card["integration_research"]["native"]["model_call_receipts"][0]["invocation"]="cached_prior"
        card["integration_research"]["native"]["model_calls"]=0
        result=audit_artifacts({"id":"x"},{"cards":[card]})
        self.assertEqual(result["tokens"]["input"],0);self.assertEqual(result["tokens"]["output"],0)
        row=next(x for x in result["model_calls"] if x.get("counted"))
        self.assertEqual(row["input_tokens"],100);self.assertTrue(row["cached"])

    def test_explicit_preflight_not_executed_has_zero_current_charge(self):
        row=dict(measurement_level="model_call",measurement_id="call-1",input_tokens=None,output_tokens=None,
                 inference_performed=False,reply_received=False,invocation="current")
        result=audit_artifacts({"id":"x"},{"cards":[native_card([row])]})
        self.assertEqual(result["tokens"]["input"],0)

    def test_native_scientific_cached_receipt_needs_hashes(self):
        card=native_card();card["integration_research"]["native"]["scientific_tool_receipts"]=[
            {"tool":"science.execute","scientific_receipt":{"tool":"clinical.calculate","status":"cached","invoked":False}}]
        result=audit_artifacts({"id":"x"},{"cards":[card]})
        self.assertFalse(result["valid"])
        self.assertTrue(any("native invoked/cached" in e for e in result["errors"]))

    def test_new_candidate_contract_requires_target_qualifier_and_alternative_product(self):
        retrieval=dict(products=["A","B"],product_logic="any",targets=["BCMA"],modalities=["cell","car_t"],
                       clinical_qualifiers=[{"kind":"cell_origin","value":"autologous","polarity":"include"}])
        semantic={"status":"admitted","interpretation_hash":"bound","retrieval":retrieval}
        predicates=[("product_any",["A","B"]),("target","BCMA"),("modality",["car_t"]),("cell_origin","autologous")]
        checks=[dict(kind=k,value=v,polarity="include",passed=True,status="verified",source_path="source_intervention_records[0]",
                     index=0,evidence={"basis":"synthetic contract evidence only"}) for k,v in predicates]
        proof=dict(schema="semantic-candidate-scope/1",interpretation_hash="bound",status="verified",checks=checks,source_views=1,
            trial_topic_transferred_to_candidate=False,identity_assertion=False,clinical_claim_admission=False,effect_transfer_allowed=False)
        self.assertEqual(candidate_scope_errors(semantic,{"semantic_candidate_scope":proof}),[])
        proof["checks"].pop(1)
        self.assertTrue(candidate_scope_errors(semantic,{"semantic_candidate_scope":proof}))

    def test_orphan_publication_claim_is_rejected(self):
        card={"clinical_intelligence":{"claims":[{"study":"PMID:1","source":{"source_type":"primary_publication"}}]}}
        _,errors=publication_checks(card)
        self.assertIn("publication claims lack typed source envelope",errors)

    def test_publication_document_cannot_be_relabelled_trial_even_if_producer_flag_says_valid(self):
        article={"pmid":"1","article_sha256":"a"*64,"snapshot_sha256":"b"*64}
        binding=dict(schema="publication-claim-binding/1",pmid="1",article_sha256="a"*64,snapshot_sha256="b"*64,
                     interpretation_hash="c"*64)
        source=dict(source_type="primary_publication",source_sha256="b"*64,normalized_sha256="a"*64,
                    extraction_sha256="d"*64,locator="synthetic exact span",extraction={"text":"synthetic"})
        card={"publication_evidence":{"schema":"card-primary-publication-evidence/1","accepted":[article],"interpretation_hash":"c"*64},
              "clinical_intelligence":{"claims":[{"study":"NCT00000001","source":source,"publication_binding":binding}]}}
        replay=SimpleNamespace(verify_attached=lambda card:{"valid":True,"source_bytes_replayed":True})
        with patch.dict(sys.modules,{"publication_evidence_runtime":replay}):
            _,errors=publication_checks(card)
        self.assertIn("publication document identity changed or relabelled as trial",errors)

    def test_regulatory_display_keeps_exact_original_fact_and_literal_quote(self):
        evidence=dict(text="Original synthetic indication",locator="PDF page1 [0:29]",source_sha256="a"*64,source_url="https://www.fda.gov/example")
        event=dict(proper_name="testacel",trade_name="TESTAVA",bla="123456",approval_date="2021-03-26",
                   indication_evidence=[evidence],description_evidence=[],action_evidence=evidence)
        proof={"event":event};proof["proof_sha256"]=digest(proof)
        source=dict(event="regulatory",event_id="evt",source_regulatory_proof=proof)
        cite=dict(source_quote=evidence["text"],source_locator=evidence["locator"],
                  source_sha256=evidence["source_sha256"],source_url=evidence["source_url"])
        row=dict(source_event_id="evt",proper_name="testacel",brand="TESTAVA",bla="123456",
                 original_approval_date="2021-03-26",proof_sha256=proof["proof_sha256"],event_sha256=digest(source),
                 original_indication={"text":evidence["text"],"evidence":[cite]},original_action=cite,
                 own_product_descriptions=[],associated_ncts=[])
        envelope=dict(schema="card-regulatory-evidence/1",records=[row],clinical_effect_inferred=False,
                      manufacturing_equivalence=False,rights_inferred=False,historical_web_version_established=False)
        self.assertEqual(regulatory_projection_checks({"regulatory_evidence":envelope},{"items":[source]}),[])
        for mutation in ("date","indication","pdf_hash"):
            altered=deepcopy(envelope)
            if mutation=="date":altered["records"][0]["original_approval_date"]="2021-03-03"
            elif mutation=="indication":altered["records"][0]["original_indication"]["text"]="Changed indication"
            else:altered["records"][0]["original_indication"]["evidence"][0]["source_sha256"]="f"*64
            with self.subTest(mutation=mutation):
                self.assertTrue(regulatory_projection_checks({"regulatory_evidence":altered},{"items":[source]}))

class ArtifactMappingMutations(unittest.TestCase):
    def test_publication_values_stay_raw_until_explicit_public_binding(self):
        task={"task":{"task_id":"SYNTHETIC","question":"Synthetic task, not a medical reference",
             "answer_fields":{"numbers":[{"id":"ratio"}],"facts":[{"id":"original_date"}]}}}
        question={"id":"x","question":task["task"]["question"],"state":"done",
                  "semantic_query":{"analysis":{"obligations":[{"id":"o1","kind":"comparative_effect","text":"Synthetic obligation"}]}}}
        article={"pmid":"123","observations":[{"kind":"ratio","value":0.65}],"snapshot_sha256":"a"*64}
        card={"key":"a","name":"Synthetic product","publication_evidence":{"accepted":[article]},
              "clinical_intelligence":{"claims":[{"study":"PMID:123","value":0.65,"publication_binding":{"pmid":"123"}}]}}
        answer=convert(task,question,{"status":{"id":"x","state":"done"},"cards":[card]})
        self.assertEqual(answer["study_ids"],[])
        self.assertEqual(answer["raw_publication_documents"][0]["document_id"],"PMID:123")
        self.assertEqual(answer["raw_publication_documents"][0]["claims"][0]["value"],0.65)
        self.assertEqual(answer["numbers"],[]);self.assertEqual(answer["facts"],[])
        self.assertEqual(len(answer["normalization"]["unmapped_public_answer_fields"]),2)
        self.assertEqual(answer["unmapped_constraints"]["analysis_obligations"][0]["id"],"o1")

if __name__=="__main__":unittest.main()
