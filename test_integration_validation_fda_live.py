"""FDA parser/continuation regressions using invented fixtures, never gold answers."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest

from retrieval_coverage import fda_events as fda
from retrieval_coverage.models import Record,SourceError
from retrieval_coverage.registries import FDA_CBER_URL,FDACBERAdapter
import test_integration_validation_fda as fixture

def three_product_transport(root):
    products=[("ALPHA","alphacel","123451"),("BETA","betacel","123452"),("GAMMA","gammacel","123453")]
    html='<table><tr><th>Product &amp; Trade Name</th><th>Manufacturer</th></tr>'
    for brand,proper,bla in products:
        html+='<tr><td><a href="/vaccines-blood-biologics/'+brand.lower()+'">'+brand+' ('+proper+')</a></td><td>Synthetic</td></tr>'
    html+='</table>'
    rows=[["Synthetic",bla,brand,proper,"March 26, 2021","Original","0","CBER"] for brand,proper,bla in products]
    return fixture.SourceTransport(root,body_overrides={FDA_CBER_URL:html.encode(),fixture.CSV_URL:fixture.purple(rows)})

def fake_verified(candidate):
    row=candidate["product"]
    return Record(source="fda_cber",source_id="synthetic:"+row["source_id"],kind="regulatory_approval",
                  title=row["title"],url=row["url"],dates={"approved":"2021-03-26"},
                  metadata={"synthetic_cursor_test_only":True})

class FdaLiveContractTests(unittest.TestCase):
    def test_bl_bla_and_bare_stn_are_same_explicit_identity(self):
        for prefix in ("","BL ","BLA ","bl"):
            html=fixture.detail().decode().replace("STN: 123456","STN: "+prefix+"123456")
            parsed=fda.parse_detail(html,fixture.DETAIL)
            self.assertEqual(parsed["bla"],"123456")
            self.assertEqual(parsed["proper_name"],"testacel")
        for text in ("STN: BXX 123456","STN: BL 12345","STN: BL 1234567"):
            with self.subTest(text=text),self.assertRaises(SourceError):
                fda.parse_detail(fixture.detail().decode().replace("STN: 123456",text),fixture.DETAIL)

    def test_conflicting_stn_values_are_held(self):
        html=fixture.detail().decode()+"<p>STN: BL 987654</p>"
        with self.assertRaises(SourceError):
            fda.parse_detail(html,fixture.DETAIL)

    def test_document_hold_advances_without_loop_or_scientific_exclusion(self):
        with tempfile.TemporaryDirectory() as root:
            transport=three_product_transport(root);calls=[]
            def acquire(transport,candidate,*unused):
                calls.append(candidate["product"]["title"])
                if candidate["product"]["title"].startswith("ALPHA"):
                    raise SourceError("synthetic original identity unresolved","unverified_identity")
                return fake_verified(candidate)
            with patch.object(fda,"acquire_product",side_effect=acquire):
                first=FDACBERAdapter(transport).search(fixture.query(page_size=1))
                second=FDACBERAdapter(transport).search(fixture.query(page_size=1),first.next_cursor)
                third=FDACBERAdapter(transport).search(fixture.query(page_size=1),second.next_cursor)
            self.assertEqual(first.next_cursor["offset"],1)
            self.assertEqual(second.next_cursor["offset"],2)
            self.assertTrue(third.exhausted)
            self.assertEqual(calls,["ALPHA (alphacel)","BETA (betacel)","GAMMA (gammacel)"])
            self.assertEqual(sum(p.raw_count for p in (first,second,third)),3)
            self.assertEqual(sum(p.excluded for p in (first,second,third)),0)
            hold=first.records[0]
            self.assertEqual(hold.kind,"regulatory_document_hold")
            self.assertEqual(hold.dates,{})
            self.assertNotIn("regulatory_event",hold.metadata)
            self.assertFalse(hold.metadata["regulatory_hold"]["approval_event_verified"])
            self.assertEqual(hold.metadata["regulatory_hold"]["source_id"],"/vaccines-blood-biologics/alpha")

    def test_budget_retains_pending_offset_then_resume_accounts_once(self):
        with tempfile.TemporaryDirectory() as root:
            transport=three_product_transport(root);blocked=True
            def acquire(transport,candidate,*unused):
                if candidate["product"]["title"].startswith("BETA") and blocked:
                    raise SourceError("synthetic global budget","request_budget")
                return fake_verified(candidate)
            with patch.object(fda,"acquire_product",side_effect=acquire):
                first=FDACBERAdapter(transport).search(fixture.query())
                self.assertEqual(first.raw_count,1);self.assertEqual(first.next_cursor["offset"],1)
                self.assertEqual(first.records[0].kind,"regulatory_approval")
                with self.assertRaises(SourceError):
                    FDACBERAdapter(transport).search(fixture.query(until="2021-03-30"),first.next_cursor)
                blocked=False
                rest=FDACBERAdapter(transport).search(fixture.query(),first.next_cursor)
            self.assertEqual(rest.raw_count,2);self.assertTrue(rest.exhausted)
            self.assertEqual(len({r.source_id for r in first.records+rest.records}),3)

    def test_empty_budget_and_cancel_propagate_instead_of_returning_cursor(self):
        for category in ("time_budget","request_budget","cancelled"):
            with tempfile.TemporaryDirectory() as root:
                transport=three_product_transport(root)
                with patch.object(fda,"acquire_product",side_effect=SourceError("synthetic stop",category)):
                    with self.assertRaises(SourceError) as caught:FDACBERAdapter(transport).search(fixture.query())
                self.assertEqual(caught.exception.category,category)

    def test_hold_is_visible_in_admission_and_never_queued(self):
        import regulatory_admission,semantic_query
        with tempfile.TemporaryDirectory() as root:
            transport=three_product_transport(root)
            with patch.object(fda,"acquire_product",side_effect=SourceError("synthetic unknown identity","unverified_identity")):
                record=FDACBERAdapter(transport).search(fixture.query(page_size=1)).records[0]
            compiled=semantic_query.compile_query(
                "Найди первоначальные одобрения FDA CAR-T продуктов в марте 2021 года.",
                today="2021-12-31",use_model=False)
            packet={"semantic_query":compiled,"question":compiled["question"],"items":[],
                    "retrieval_evidence":{"candidates":[{"record_type":record.kind,"candidate_id":"synthetic-hold",
                     "provenance":[{"metadata":record.metadata}]}]}}
            with patch("query_engine._queue_rows") as queue:
                result=regulatory_admission.admit_regulatory_events(packet,directory=root)
            queue.assert_not_called()
            self.assertEqual(result["items"],[])
            held=result["regulatory_retrieval_admission"]["held"]
            self.assertEqual(held[0]["reason"],"unverified_regulatory_document")
            self.assertFalse(held[0]["approval_event_created"])
            self.assertEqual(held[0]["source_holds"][0]["error"]["category"],"unverified_identity")

    def test_codated_sbra_pairs_with_verified_original_letter_without_inventing_review_zero(self):
        event=fda.verify_letter(fixture.text_pdf(fixture.LETTER_TEXT),fixture.IDENTITY,"2021-03-26")
        text=fixture.REVIEW_TEXT.replace("BLA/STN 123456/0","BLA #:123456")
        pdf=fixture.text_pdf(text,sha="b"*64,url=fixture.REVIEW)
        binding=fda.review_identity(pdf,event)
        self.assertEqual(binding["basis"],"paired_original_letter_and_codated_sbra")
        self.assertFalse(binding["approval_action_inferred_from_review"])
        self.assertNotIn("123456/0",binding["review_header_evidence"]["text"])
        self.assertIn("123456/0",binding["original_action_evidence"]["text"])
        # Identity alone is insufficient for admitting bare-BLA product properties.
        with self.assertRaises(SourceError) as incomplete:
            fda.review_descriptions(pdf,event)
        self.assertEqual(incomplete.exception.category,"unverified_document")
        strict_text=fixture.REVIEW_TEXT.replace(
            "March 26, 2021\nBLA/STN 123456/0",
            "Date: March 26, 2021\nBLA #:123456\nRecommended Action: Approval")
        strict_pdf=fixture.text_pdf(strict_text,sha="c"*64,url=fixture.REVIEW)
        detail=fda.parse_detail(fixture.detail().decode(),fixture.DETAIL)
        rows=fda.review_descriptions(strict_pdf,event,detail=detail)
        self.assertTrue(rows)
        for row in rows:
            proof=row["review_original_event_binding"]
            self.assertEqual(proof["product_detail_url"],fixture.DETAIL)
            self.assertEqual(proof["original_bla_evidence"],event["bla_evidence"])
            self.assertEqual(proof["review_bla_evidence"]["text"],"BLA #:123456")
            self.assertEqual(proof["review_date_evidence"]["text"],"Date: March 26, 2021")

    def test_codated_review_rejects_future_supplement_mismatch_and_missing_letter(self):
        event=fda.verify_letter(fixture.text_pdf(fixture.LETTER_TEXT),fixture.IDENTITY,"2021-03-26")
        text=fixture.REVIEW_TEXT.replace("BLA/STN 123456/0","BLA #:123456")
        for altered in [text.replace("March 26, 2021","March 27, 2021"),
                        text.replace("BLA #:123456","BLA #:123456/1"),
                        text.replace("BLA #:123456","BLA #:123457"),
                        text.replace("Proper Name: testacel","Proper Name: wrongcel"),
                        text.replace("Summary Basis for Regulatory Action","Supplement Summary Basis for Regulatory Action")]:
            with self.subTest(altered=altered[:150]),self.assertRaises(SourceError):
                fda.review_identity(fixture.text_pdf(altered),event)
        missing=deepcopy(event);missing["action_evidence"]={}
        with self.assertRaises(SourceError):fda.review_identity(fixture.text_pdf(text),missing)
        with tempfile.TemporaryDirectory() as root:
            no_car=fixture.LETTER_TEXT.replace("autologous CAR-T cell","autologous T cell").replace("CAR-positive T cells","T cells")
            transport=fixture.SourceTransport(root,body_overrides={fixture.LETTER:fixture.minimal_pdf(no_car),fixture.REVIEW:fixture.minimal_pdf(text)})
            held=FDACBERAdapter(transport).search(fixture.query()).records[0]
            self.assertEqual(held.kind,"regulatory_document_hold")
            self.assertNotIn("regulatory_event",held.metadata)
            self.assertEqual(held.metadata["regulatory_hold"]["error"]["category"],"unverified_document")
            strict_text=fixture.REVIEW_TEXT.replace(
                "March 26, 2021\nBLA/STN 123456/0",
                "Date: March 26, 2021\nBLA #:123456\nRecommended Action: Approval")
            transport=fixture.SourceTransport(root,body_overrides={
                fixture.LETTER:fixture.minimal_pdf(no_car),fixture.REVIEW:fixture.minimal_pdf(strict_text)})
            record=FDACBERAdapter(transport).search(fixture.query()).records[0]
            self.assertEqual(record.kind,"regulatory_approval")
            proof=record.metadata["regulatory_event"]
            self.assertFalse(proof["original_review_binding"]["approval_action_inferred_from_review"])
            self.assertTrue(fda.verify_saved_proof(proof,root)["verified"])
            altered=deepcopy(proof);altered["original_review_binding"]["review_date"]="2021-03-25"
            with self.assertRaises(SourceError):fda.verify_saved_proof(fixture.reseal(altered),root)

    def test_upstream_properties_do_not_call_any_car_a_t_cell_product(self):
        positive=[
            "testacel is a BCMA-directed autologous CAR-T cell product.",
            "testacel contains CAR-positive viable T cells.",
            "testacel contains chimeric antigen receptor-modified T cells.",
            "testacel contains human autologous T cells transduced with a retroviral vector containing a chimeric antigen receptor directed to BCMA.",
        ]
        negative=[
            "testacel contains a chimeric antigen receptor.",
            "testacel contains CAR-positive NK cells.",
            "testacel contains natural killer cells transduced with a retroviral vector containing a chimeric antigen receptor.",
            "testacel is a BCMA-directed autologous CAR-NK cell product.",
            "testacel contains CAR-negative viable T cells.",
            "testacel contains genetically modified viable T cells.",
            "testacel is not a CAR-T cell product.",
            "testacel does not contain CAR-positive T cells.",
            "testacel is a CAR-NK product; prior CAR-T treatment is described.",
        ]
        for text,wanted in [(x,True) for x in positive]+[(x,False) for x in negative]:
            with self.subTest(text=text):
                event=fda.verify_letter(fixture.text_pdf(fixture.LETTER_TEXT),fixture.IDENTITY,"2021-03-26")
                event["description_evidence"]=[dict(text=text,source_sha256="b"*64,source_url=fixture.LETTER,locator="synthetic own-product paragraph",page=1)]
                props=fda.source_properties(event)
                self.assertEqual("car_t" in {x["value"] for x in props.get("modalities",[])},wanted)
                self.assertEqual(fda._need_review(event,{"modalities":["car_t"]}),not wanted)

    def test_viable_car_positive_alias_is_bound_and_car_negative_is_not_accepted(self):
        import regulatory_admission,semantic_query
        compiled=semantic_query.compile_query(
            "Найди первоначальные одобрения FDA BCMA-направленных аутологичных CAR-T продуктов в марте 2021 года.",
            today="2021-12-31",use_model=False)
        self.assertEqual(compiled["status"],"admitted")
        for phrase,wanted in (("CAR-positive viable T cells",1),
                              ("CAR-negative viable T cells",0),
                              ("CAR-positive NK cells",0),
                              ("human autologous natural killer cells transduced with a retroviral vector containing a chimeric antigen receptor",0),
                              ("genetically modified viable T cells",0),
                              ("human autologous T cells transduced with a retroviral vector containing a chimeric antigen receptor",1),
                              ("human autologous CAR-negative T cells transduced with a retroviral vector containing a chimeric antigen receptor",0),
                              ("human autologous T cells transduced with a retroviral vector targeting CD19",0)):
            with self.subTest(phrase=phrase),tempfile.TemporaryDirectory() as root:
                cache=Path(root)/"integrated-research/http-cache"
                text=fixture.LETTER_TEXT.replace("autologous CAR-T cell","autologous T cell").replace("CAR-positive T cells",phrase)
                html=fixture.detail().decode().replace('<a href="'+fixture.REVIEW+'">March 26, 2021 Summary Basis for Regulatory Action</a>',"")
                transport=fixture.SourceTransport(cache,body_overrides={fixture.LETTER:fixture.minimal_pdf(text),fixture.DETAIL:html.encode()})
                proof=FDACBERAdapter(transport).search(fixture.query()).records[0].metadata["regulatory_event"]
                packet={"semantic_query":compiled,"question":compiled["question"],"items":[],"event_ledger":[],
                    "params":semantic_query.legacy_params(compiled),"phases":[],"notes":[],
                    "retrieval_evidence":{"candidates":[{"record_type":"regulatory_approval","candidate_id":"synthetic-product",
                        "identifier_conflicts":[],"provenance":[{"metadata":{"regulatory_event":proof}}]}]}}
                result=regulatory_admission.admit_regulatory_events(packet,directory=root)
                self.assertEqual(len(result["items"]),wanted)
                self.assertNotIn(fixture.REVIEW,transport.calls)
                if wanted:
                    self.assertIn(phrase,result["items"][0]["source_intervention_records"][0]["description"])
                else:
                    self.assertEqual(result["regulatory_retrieval_admission"]["held"][0]["reason"],"source_scope_not_verified")

if __name__=="__main__":unittest.main()
