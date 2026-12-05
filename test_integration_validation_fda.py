"""Synthetic FDA source-chain regressions, never clinical reference evidence.

Public-source replay receipts are separate. These invented product names, BLA
numbers and PDF contents test provenance, dates, source identity and safe holds.
"""
from copy import deepcopy
from pathlib import Path
import csv,hashlib,io,json,tempfile,unittest
from unittest.mock import patch

from retrieval_coverage import fda_events as fda
from retrieval_coverage.models import Query,Record,SourceError,digest
from retrieval_coverage.transport import Response
from retrieval_coverage.registries import FDA_CBER_URL,FDACBERAdapter

CSV_URL="https://www.accessdata.fda.gov/drugsatfda_docs/PurpleBook/2026/purplebook-search-October-data-download.csv"
DETAIL="https://www.fda.gov/vaccines-blood-biologics/testava"
LETTER="https://www.fda.gov/media/900001/download"
REVIEW="https://www.fda.gov/media/900002/download"
IDENTITY={"bla":"123456","proper_name":"testacel","trade_name":"TESTAVA"}
LETTER_TEXT="""March 26, 2021
STN BL 123456/0
BLA APPROVAL

Dear Test Reviewer:

Testacel is a BCMA-directed genetically modified autologous CAR-T cell immunotherapy indicated for the treatment of synthetic malignancy after previous antibody therapy.

The review of this product was associated with the following National Clinical Trial (NCT) numbers: NCT00000001.

You may label your product with the proprietary name TESTAVA and market it in infusion bags containing CAR-positive T cells.

POSTMARKETING REQUIREMENTS
Additional future study NCT99999999.
"""
REVIEW_TEXT="""Summary Basis for Regulatory Action
March 26, 2021
BLA/STN 123456/0
Proper Name: testacel

A separate product is a CD19-directed antibody. TESTAVA (testacel) is an autologous T cell product expressing a chimeric antigen receptor (CAR) targeting BCMA. Other products contain allogeneic cells.

TESTAVA is not an allogeneic product.

Controlmab is a CD19-directed antibody.
"""

def text_pdf(text,sha="a"*64,url=LETTER):
    return {"url":url,"sha256":sha,"pages":[{"page":1,"text":text}],
            "receipt":{"url":url,"sha256":sha,"status":200}}

def minimal_pdf(text):
    """Small valid single-page ASCII PDF, no external files or PDF writer."""
    escaped=text.replace("\\","\\\\").replace("(","\\(").replace(")","\\)").replace("\n","\\n")
    stream=("BT /F1 8 Tf 20 780 Td ("+escaped+") Tj ET").encode()
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",
             b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
             b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream"]
    body=bytearray(b"%PDF-1.4\n");offsets=[0]
    for i,value in enumerate(objects,1):
        offsets.append(len(body));body.extend(str(i).encode()+b" 0 obj\n"+value+b"\nendobj\n")
    position=len(body);body.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets[1:]:body.extend(f"{offset:010d} 00000 n \n".encode())
    body.extend(f"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{position}\n%%EOF\n".encode())
    return bytes(body)

def purple(rows=None):
    rows=rows if rows is not None else [["Synthetic applicant","123456","TESTAVA","testacel","March 26, 2021","Original","0","CBER"]]
    buf=io.StringIO();writer=csv.writer(buf)
    writer.writerow(["Synthetic monthly change section"]);writer.writerow(fda.FIELDS)
    writer.writerow(["Monthly applicant","999999","OTHER","otheracel","January 1, 2026","Original","0","CBER"])
    writer.writerow(["Synthetic full database section"]);writer.writerow(fda.FIELDS);writer.writerows(rows)
    return buf.getvalue().encode()

def catalogue():
    return b'<table><tr><th>Product &amp; Trade Name</th><th>Manufacturer</th></tr><tr><td><a href="/vaccines-blood-biologics/testava">TESTAVA (testacel)</a></td><td>Synthetic applicant</td></tr></table>'

def detail():
    return ('<p>STN: 123456</p><p>Proper Name: testacel</p><p>Tradename: TESTAVA</p>'
            '<p>Manufacturer: Synthetic applicant</p><p>Indication: CURRENT EXPANDED INDICATION NEVER HISTORICAL</p>'
            '<h2>Product Information</h2><a href="'+LETTER+'">March 26, 2021 Approval Letter</a>'
            '<a href="'+REVIEW+'">March 26, 2021 Summary Basis for Regulatory Action</a>').encode()

class SourceTransport:
    def __init__(self,root,*,body_overrides=None):
        self.root=Path(root);(self.root/"blobs").mkdir(parents=True,exist_ok=True)
        self.receipts=[];self.calls=[];self.fail={}
        self.bodies={FDA_CBER_URL:catalogue(),fda.DOWNLOADS:('<a href="'+CSV_URL+'">October</a>').encode(),
                     CSV_URL:purple(),DETAIL:detail(),LETTER:minimal_pdf(LETTER_TEXT),REVIEW:minimal_pdf(REVIEW_TEXT)}
        self.bodies.update(body_overrides or {})
    def get(self,url,**kwargs):
        self.calls.append(url)
        if url in self.fail:raise self.fail[url]
        body=self.bodies[url];sha=hashlib.sha256(body).hexdigest()
        receipt={"url":url,"sha256":sha,"status":200,"fetched_at":"2026-12-04T00:00:00Z",
                 "source":kwargs.get("source"),"headers":{"content-type":"application/octet-stream"},
                 "network_attempts":0,"fixture":"synthetic_no_clinical_evidence"}
        self.receipts.append(receipt);(self.root/"blobs"/(sha+".bin")).write_bytes(body)
        return Response(body,receipt["headers"],receipt)

def query(**kwargs):
    values=dict(text="BCMA",since="2021-03-01",until="2021-03-31",date_field="approved",page_size=10,
        options={"semantic_scope":{"regulatory_action":"initial_approval","products":[],"targets":["BCMA"],"cell_origin":"autologous","modalities":["car_t"]}})
    values.update(kwargs);return Query(**values)

def reseal(proof):
    value=deepcopy(proof);value.pop("proof_sha256",None);value["proof_sha256"]=digest(value);return value

class FdaSourceContractTests(unittest.TestCase):
    def test_full_database_section_is_used_not_monthly_change(self):
        rows=fda.parse_purplebook(purple())
        self.assertEqual([x["BLA Number"] for x in rows],["123456"])
        self.assertGreater(rows[0]["csv_row"],4)

    def test_csv_schema_drift_and_bad_identity_stop(self):
        for body in [purple().split(b"Synthetic full database section")[0],purple().replace(b"123456",b"1234"),purple().replace(b",CBER\r\n",b",CBER,extra\r\n")]:
            with self.subTest(body_sha=hashlib.sha256(body).hexdigest()),self.assertRaises(SourceError):
                fda.parse_purplebook(body)

    def test_only_latest_official_download_is_selected(self):
        html='<a href="'+CSV_URL+'">October</a><a href="https://evil.invalid/PurpleBook/2099/purplebook-search-December-data-download.csv">Bad</a><a href="https://www.accessdata.fda.gov/drugsatfda_docs/PurpleBook/2026/purplebook-search-January-data-download.csv">Old</a>'
        self.assertEqual(fda.choose_download(html),CSV_URL)

    def test_index_date_is_priority_only_and_does_not_discard(self):
        records=[Record(source="fda_cber",source_id="a",kind="regulatory_product",title="TESTAVA (testacel)",url=DETAIL)]
        rows=fda.parse_purplebook(purple());rows[0]["Approval Date"]="March 3, 2021"
        queued,excluded=fda.index_catalogue(records,rows,"2021-03-26","2021-03-26")
        self.assertEqual(len(queued),1);self.assertEqual(sum(excluded.values()),0)
        self.assertEqual(queued[0]["index_date"],"2021-03-03")

    def test_original_letter_rejects_supplement_wrong_bla_and_date(self):
        failures=[LETTER_TEXT.replace("/0","/1"),LETTER_TEXT.replace("BLA APPROVAL","SUPPLEMENT APPROVAL"),
                  LETTER_TEXT.replace("123456","999999"),LETTER_TEXT.replace("March 26","March 27")]
        for text in failures:
            with self.subTest(text_sha=hashlib.sha256(text.encode()).hexdigest()),self.assertRaises(SourceError):
                fda.verify_letter(text_pdf(text),IDENTITY,"2021-03-26")

    def test_original_indication_is_mandatory(self):
        with self.assertRaises(SourceError):
            fda.verify_letter(text_pdf(LETTER_TEXT.replace("indicated for","studied in")),IDENTITY,"2021-03-26")

    def test_associated_trials_are_not_postmarketing_or_efficacy_claims(self):
        event=fda.verify_letter(text_pdf(LETTER_TEXT),IDENTITY,"2021-03-26")
        self.assertEqual(event["associated_ncts"],["NCT00000001"])
        self.assertNotIn("clinical_effect",event)
        self.assertNotIn("antibody therapy"," ".join(x["text"] for x in event["description_evidence"]))

    def test_review_own_product_sentence_excludes_comparators_and_negation(self):
        event=fda.verify_letter(text_pdf(LETTER_TEXT),IDENTITY,"2021-03-26")
        descriptions=fda.review_descriptions(text_pdf(REVIEW_TEXT,url=REVIEW),event)
        joined=" ".join(x["text"] for x in descriptions)
        self.assertIn("targeting BCMA",joined);self.assertNotIn("CD19",joined);self.assertNotIn("allogeneic",joined)
        event["description_evidence"]=descriptions;props=fda.source_properties(event)
        self.assertEqual([x["value"] for x in props["targets"]],["BCMA"])
        self.assertEqual(props["cell_origin"]["value"],"autologous")

    def test_review_requires_original_bla_and_not_future_document(self):
        event=fda.verify_letter(text_pdf(LETTER_TEXT),IDENTITY,"2021-03-26")
        for text in [REVIEW_TEXT.replace("123456/0","123456/1"),REVIEW_TEXT.replace("March 26, 2021","March 27, 2021")]:
            with self.subTest(text_sha=hashlib.sha256(text.encode()).hexdigest()),self.assertRaises(SourceError):
                fda.review_descriptions(text_pdf(text,url=REVIEW),event)

    def test_missing_pdf_parser_abstains_instead_of_asserting_content(self):
        with patch.dict("sys.modules",{"pypdf":None}),self.assertRaises(SourceError) as caught:
            fda.extract_pdf(b"%PDF-synthetic",url=LETTER,receipt={})
        self.assertEqual(caught.exception.category,"pdf_parser_unavailable")

    def test_actual_pdf_parse_source_chain_reconstructs(self):
        with tempfile.TemporaryDirectory() as root:
            transport=SourceTransport(root);page=FDACBERAdapter(transport).search(query())
            self.assertEqual(len(page.records),1);self.assertTrue(page.exhausted)
            proof=page.records[0].metadata["regulatory_event"]
            result=fda.verify_saved_proof(proof,root)
            self.assertTrue(result["verified"]);self.assertEqual(result["event"]["approval_date"],"2021-03-26")
            self.assertNotIn("CURRENT EXPANDED",json.dumps(result["event"]))
            self.assertEqual(page.records[0].identifiers,{"fda_bla":["123456"]})

    def test_resealed_event_date_or_target_cannot_replace_primary_source(self):
        with tempfile.TemporaryDirectory() as root:
            proof=FDACBERAdapter(SourceTransport(root)).search(query()).records[0].metadata["regulatory_event"]
            for field,value in [("approval_date","2021-03-25"),("proper_name","otheracel")]:
                altered=deepcopy(proof);altered["event"][field]=value
                with self.subTest(field=field),self.assertRaises(SourceError):fda.verify_saved_proof(reseal(altered),root)
            altered=deepcopy(proof);altered["source_properties"]["targets"][0]["value"]="CD19"
            with self.assertRaises(SourceError):fda.verify_saved_proof(reseal(altered),root)

    def test_missing_or_changed_raw_bytes_are_not_resealed(self):
        with tempfile.TemporaryDirectory() as root:
            proof=FDACBERAdapter(SourceTransport(root)).search(query()).records[0].metadata["regulatory_event"]
            sha=next(x["sha256"] for x in proof["artifacts"] if x["role"]=="original_approval")
            (Path(root)/"blobs"/(sha+".bin")).write_bytes(b"changed")
            with self.assertRaises(SourceError):fda.verify_saved_proof(proof,root)

    def test_index_conflict_requires_original_review_and_keeps_both_dates(self):
        with tempfile.TemporaryDirectory() as root:
            transport=SourceTransport(root,body_overrides={CSV_URL:purple().replace(b"March 26, 2021",b"March 3, 2021")})
            page=FDACBERAdapter(transport).search(query(since="2021-03-26",until="2021-03-26"))
            self.assertEqual(len(page.records),1)
            proof=page.records[0].metadata["regulatory_event"];conflict=proof["index_date_conflict"]
            self.assertEqual(conflict["index"],"2021-03-03");self.assertEqual(conflict["original_letter"],"2021-03-26")
            self.assertTrue(fda.verify_saved_proof(proof,root)["verified"])
            missing=deepcopy(proof);missing["artifacts"]=[x for x in missing["artifacts"] if x["role"]!="original_review"]
            with self.assertRaises(SourceError):fda.verify_saved_proof(reseal(missing),root)

    def test_original_date_outside_window_is_accounted_exclusion(self):
        with tempfile.TemporaryDirectory() as root:
            page=FDACBERAdapter(SourceTransport(root)).search(query(since="2021-03-25",until="2021-03-25"))
            self.assertEqual(page.records,[]);self.assertTrue(page.exhausted)
            self.assertEqual(page.raw_count,1);self.assertEqual(page.excluded,1)
            self.assertEqual(page.exclusion_reasons,{"verified_original_approval_outside_period":1})

    def test_document_failure_is_retained_and_explicit_retry_reconstructs(self):
        with tempfile.TemporaryDirectory() as root:
            transport=SourceTransport(root);transport.fail[LETTER]=SourceError("synthetic transport stop","unavailable")
            held=FDACBERAdapter(transport).search(query())
            self.assertTrue(held.exhausted);self.assertIsNone(held.next_cursor)
            self.assertEqual(held.raw_count,1);self.assertEqual(held.excluded,0)
            self.assertEqual(held.records[0].kind,"regulatory_document_hold")
            self.assertEqual(held.records[0].dates,{})
            self.assertFalse(held.records[0].metadata["regulatory_hold"]["approval_event_verified"])
            transport.fail.clear();retried=FDACBERAdapter(transport).search(query())
            self.assertEqual(retried.records[0].kind,"regulatory_approval")
            self.assertEqual(retried.raw_count,1)

    def test_per_product_unavailable_is_a_hold_and_new_pass_can_recheck(self):
        with tempfile.TemporaryDirectory() as root:
            transport=SourceTransport(root);transport.fail[LETTER]=SourceError("synthetic transport stop","unavailable")
            stopped=FDACBERAdapter(transport).search(query())
            self.assertTrue(stopped.exhausted);self.assertEqual(stopped.raw_count,1)
            self.assertIsNone(stopped.next_cursor);self.assertEqual(stopped.excluded,0)
            self.assertEqual(stopped.records[0].kind,"regulatory_document_hold")
            self.assertEqual(stopped.records[0].dates,{})
            self.assertFalse(stopped.records[0].metadata["regulatory_hold"]["approval_event_verified"])
            self.assertNotIn("regulatory_event",stopped.records[0].metadata)
            transport.fail.clear();rechecked=FDACBERAdapter(transport).search(query())
            self.assertTrue(rechecked.exhausted);self.assertEqual(rechecked.raw_count,1)
            self.assertEqual(len(rechecked.records),1)
            self.assertEqual(rechecked.records[0].kind,"regulatory_approval")
            self.assertEqual(stopped.records[0].kind,"regulatory_document_hold")

    def test_no_external_source_for_unsupported_or_unbounded_scope(self):
        with tempfile.TemporaryDirectory() as root:
            transport=SourceTransport(root)
            for value in [query(since=None),query(date_field="updated"),query(countries=["Japan"]),query(phases=["PHASE3"]),query(options={})]:
                with self.subTest(query=value.to_dict()),self.assertRaises(SourceError):fda.search_initial_approvals(transport,value)
            self.assertEqual(transport.calls,[])

    def test_cancellation_checkpoint_interrupts_pdf_processing(self):
        body=minimal_pdf(LETTER_TEXT);receipt={"sha256":hashlib.sha256(body).hexdigest()}
        def cancel():raise SourceError("synthetic cancellation","cancelled")
        with self.assertRaises(SourceError) as caught:fda.extract_pdf(body,url=LETTER,receipt=receipt,control=cancel)
        self.assertEqual(caught.exception.category,"cancelled")

class FdaOrdinaryAdmissionTests(unittest.TestCase):
    def record(self,root,target="BCMA",suffix=""):
        import semantic_query
        compiled=semantic_query.compile_query(
            "Найди первоначальные одобрения FDA "+target+"-направленных аутологичных CAR-T продуктов в марте 2021 года."+suffix,
            today="2021-12-31",use_model=False)
        self.assertEqual(compiled["status"],"admitted")
        cache=Path(root)/"integrated-research/http-cache"
        proof=FDACBERAdapter(SourceTransport(cache)).search(query()).records[0].metadata["regulatory_event"]
        candidate={"candidate_id":"synthetic-fda","record_type":"regulatory_approval",
                   "identifier_conflicts":[],"provenance":[{"metadata":{"regulatory_event":proof}}]}
        return dict(question=compiled["question"],semantic_query=compiled,
                    params=semantic_query.legacy_params(compiled),phases=[],
                    items=[],event_ledger=[],notes=[],retrieval_evidence={"candidates":[candidate]})

    def test_actual_compiler_queue_and_candidate_scope_use_bound_product(self):
        import regulatory_admission,normalization_runtime,semantic_candidate_scope
        with tempfile.TemporaryDirectory() as root:
            original=self.record(root);saved=deepcopy(original)
            admitted=regulatory_admission.admit_regulatory_events(original,directory=root)
            self.assertEqual(original,saved)
            self.assertEqual(len(admitted["items"]),1)
            item=admitted["items"][0]
            self.assertEqual(item["event"],"regulatory");self.assertEqual(item["nct"],"")
            self.assertEqual(item["source_associated_ncts"],["NCT00000001"])
            self.assertFalse(item["clinical_claims_admitted"]);self.assertFalse(item["effect_transfer_allowed"])
            self.assertEqual(item["product_names"],["testacel"])
            import decision_context
            scope=decision_context.query(admitted,admitted["semantic_query"]["retrieval"]["end"])
            result=normalization_runtime.normalize_query_items(admitted["items"],scope["end"],query=scope)
            scoped=semantic_candidate_scope.scope_groups(result["groups"],admitted["items"],admitted["semantic_query"])
            self.assertEqual(len(scoped["groups"]),1)
            self.assertTrue(all(x["passed"] for x in scoped["groups"][0]["semantic_candidate_scope"]["checks"]))

    def test_prior_antibody_in_original_indication_is_not_product_modality(self):
        import regulatory_admission,semantic_enforcement,semantic_candidate_scope,normalization_runtime,decision_context
        with tempfile.TemporaryDirectory() as root:
            original=self.record(root,suffix=" Не включай антитела.")
            admitted=regulatory_admission.admit_regulatory_events(original,directory=root)
            self.assertEqual(len(admitted["items"]),1)
            item=admitted["items"][0]
            self.assertIn("previous antibody therapy",item["source_text"])
            self.assertNotIn("previous antibody therapy",item["source_intervention_records"][0]["description"])
            self.assertTrue(semantic_enforcement.record_verdict(item,original["semantic_query"])["passed"])
            scope=decision_context.query(admitted,original["semantic_query"]["retrieval"]["end"])
            grouped=normalization_runtime.normalize_query_items(admitted["items"],scope["end"],query=scope)
            scoped=semantic_candidate_scope.scope_groups(grouped["groups"],admitted["items"],original["semantic_query"])
            self.assertEqual(len(scoped["groups"]),1)
            different=deepcopy(item)
            different["source_intervention_records"][0]["description"]="Testacel is a BCMA-directed antibody."
            self.assertFalse(semantic_enforcement.record_verdict(different,original["semantic_query"])["passed"])

    def test_repeated_admission_does_not_duplicate_source_events(self):
        import regulatory_admission
        with tempfile.TemporaryDirectory() as root:
            original=self.record(root)
            first=regulatory_admission.admit_regulatory_events(original,directory=root)
            again=regulatory_admission.admit_regulatory_events(first,directory=root)
            self.assertEqual(len(first["items"]),1);self.assertEqual(again["items"],first["items"])
            self.assertEqual(len(again["event_ledger"]),1)
            self.assertEqual(again["regulatory_retrieval_admission"]["added_events"],0)

    def test_wrong_requested_target_is_held_without_new_clinical_outcome(self):
        import regulatory_admission
        with tempfile.TemporaryDirectory() as root:
            result=regulatory_admission.admit_regulatory_events(self.record(root,"CD19"),directory=root)
            self.assertEqual(result["items"],[])
            self.assertEqual(result["regulatory_retrieval_admission"]["held"][0]["reason"],"source_scope_not_verified")
            self.assertFalse(result["regulatory_retrieval_admission"]["clinical_outcomes_created"])

    def test_tampered_resealed_proof_is_held_before_queue(self):
        import regulatory_admission
        with tempfile.TemporaryDirectory() as root:
            original=self.record(root)
            metadata=original["retrieval_evidence"]["candidates"][0]["provenance"][0]["metadata"]
            metadata["regulatory_event"]["event"]["approval_date"]="2021-03-25"
            metadata["regulatory_event"]=reseal(metadata["regulatory_event"])
            result=regulatory_admission.admit_regulatory_events(original,directory=root)
            self.assertEqual(result["items"],[])
            self.assertEqual(result["regulatory_retrieval_admission"]["held"][0]["reason"],"regulatory_source_reconstruction_failed")

    def test_identifier_conflict_is_held_and_cancellation_interrupts(self):
        import regulatory_admission,research_jobs
        with tempfile.TemporaryDirectory() as root:
            original=self.record(root)
            with self.assertRaises(research_jobs.Cancelled):
                regulatory_admission.admit_regulatory_events(original,directory=root,cancelled=lambda:True)
            original["retrieval_evidence"]["candidates"][0]["identifier_conflicts"]=["synthetic conflict"]
            result=regulatory_admission.admit_regulatory_events(original,directory=root)
            self.assertEqual(result["items"],[])
            self.assertEqual(result["regulatory_retrieval_admission"]["held"][0]["reason"],"retrieval_identifier_conflicts")

    def test_display_projection_keeps_original_facts_and_qualifications(self):
        import regulatory_admission
        with tempfile.TemporaryDirectory() as root:
            admitted=regulatory_admission.admit_regulatory_events(self.record(root),directory=root)
            rows=admitted["items"];before=deepcopy(rows)
            projected=regulatory_admission.project_regulatory_events(rows,coverage={"status":"partial","world_recall":None})
            self.assertEqual(rows,before);self.assertEqual(len(projected["records"]),1)
            item=projected["records"][0]
            self.assertEqual(item["proper_name"],"testacel");self.assertEqual(item["brand"],"TESTAVA")
            self.assertEqual(item["bla"],"123456");self.assertEqual(item["original_approval_date"],"2021-03-26")
            self.assertIn("synthetic malignancy",item["original_indication"]["text"])
            self.assertEqual(item["associated_ncts"][0]["nct"],"NCT00000001")
            self.assertFalse(item["associated_ncts"][0]["clinical_effect_attribution"])
            self.assertFalse(projected["clinical_effect_inferred"])
            self.assertFalse(projected["receipt"]["source_bytes_replayed_now"])
            self.assertEqual(projected["coverage"]["status"],"partial")
            self.assertNotIn("inn",item)

    def test_display_projection_rejects_changed_product_or_unadmitted_row(self):
        import regulatory_admission
        with tempfile.TemporaryDirectory() as root:
            rows=regulatory_admission.admit_regulatory_events(self.record(root),directory=root)["items"]
            for key,value in [("brand","OTHER"),("date","2021-03-25"),("semantic_scope",{"passed":False})]:
                altered=deepcopy(rows);altered[0][key]=value
                projected=regulatory_admission.project_regulatory_events(altered)
                self.assertEqual(projected["records"],[]);self.assertEqual(len(projected["held"]),1)

    def test_current_catalogue_candidate_is_not_an_original_approval(self):
        import regulatory_admission
        with tempfile.TemporaryDirectory() as root:
            original=self.record(root)
            original["retrieval_evidence"]["candidates"][0]["record_type"]="regulatory_product"
            result=regulatory_admission.admit_regulatory_events(original,directory=root)
            self.assertEqual(result["items"],[])
            self.assertEqual(result["regulatory_retrieval_admission"]["examined"],0)

if __name__=="__main__":unittest.main()
