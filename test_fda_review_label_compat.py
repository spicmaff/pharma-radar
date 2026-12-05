"""Synthetic FDA review label compatibility; never clinical gold."""
from copy import deepcopy
import tempfile
import unittest

from retrieval_coverage import fda_events as fda
from retrieval_coverage.models import SourceError
from retrieval_coverage.registries import FDACBERAdapter
import test_integration_validation_fda as fixture

NEW_LABELS=("BLA Number:123456","BLA No:123456","BLA No.:123456")

def strict_review_text(label):
    return fixture.REVIEW_TEXT.replace(
        "March 26, 2021\nBLA/STN 123456/0",
        "Date: March 26, 2021\n"+label+"\nRecommended Action: Approval")

class FdaReviewLabelCompatTests(unittest.TestCase):
    def setUp(self):
        self.event=fda.verify_letter(fixture.text_pdf(fixture.LETTER_TEXT),fixture.IDENTITY,"2021-03-26")
        self.detail=fda.parse_detail(fixture.detail().decode(),fixture.DETAIL)

    def test_strict_parent_labels_preserve_both_bindings(self):
        for label in NEW_LABELS+("BLA #:123456","BLA:123456"):
            with self.subTest(label=label):
                pdf=fixture.text_pdf(strict_review_text(label),sha="b"*64,url=fixture.REVIEW)
                identity=fda.review_identity(pdf,self.event)
                self.assertEqual(identity["basis"],"paired_original_letter_and_codated_sbra")
                self.assertFalse(identity["approval_action_inferred_from_review"])
                self.assertNotIn("123456/0",identity["review_header_evidence"]["text"])
                self.assertIn("123456/0",identity["original_action_evidence"]["text"])
                rows=fda.review_descriptions(pdf,self.event,detail=self.detail)
                self.assertTrue(rows)
                for row in rows:
                    binding=row["review_original_event_binding"]
                    self.assertEqual(binding["review_bla_evidence"]["text"],label)
                    self.assertEqual(binding["original_bla_evidence"],self.event["bla_evidence"])
                    self.assertEqual(binding["product_detail_url"],fixture.DETAIL)

    def test_identity_only_controls_do_not_bypass_strict_admission(self):
        for label in ("BLA STN:123456","BLA 123456"):
            with self.subTest(label=label):
                pdf=fixture.text_pdf(strict_review_text(label),url=fixture.REVIEW)
                self.assertEqual(fda.review_identity(pdf,self.event)["basis"],"paired_original_letter_and_codated_sbra")
                with self.assertRaises(SourceError):
                    fda.review_descriptions(pdf,self.event,detail=self.detail)
        pdf=fixture.text_pdf(fixture.REVIEW_TEXT,url=fixture.REVIEW)
        self.assertEqual(fda.review_identity(pdf,self.event)["basis"],"explicit_review_bla_zero")
        self.assertTrue(fda.review_descriptions(pdf,self.event))

    def test_new_labels_require_complete_original_and_page_proof(self):
        for label in NEW_LABELS:
            text=strict_review_text(label)
            invalid_texts=[
                text.replace("March 26, 2021","March 25, 2021"),
                text.replace("March 26, 2021","March 27, 2021"),
                text.replace("123456","654321"),
                text.replace(label,label+"/1"),
                text.replace("123456","12345"),
                text.replace("123456","1234567"),
                text.replace("Proper Name: testacel","Proper Name: wrongcel"),
                text.replace("Summary Basis for Regulatory Action","Supplement Summary Basis for Regulatory Action"),
                text.replace("Recommended Action: Approval","Recommended Action: Complete response"),
                text.replace("Date: March 26, 2021","March 26, 2021"),
            ]
            for bad in invalid_texts:
                with self.subTest(label=label,header=bad[:140]),self.assertRaises(SourceError):
                    fda.review_descriptions(fixture.text_pdf(bad,url=fixture.REVIEW),self.event,detail=self.detail)
            pdf=fixture.text_pdf(text,url=fixture.REVIEW)
            bad_details=[None,dict(self.detail,bla="654321"),dict(self.detail,proper_name="wrongcel"),
                         dict(self.detail,trade_name="WRONG"),dict(self.detail,reviews=[]),
                         dict(self.detail,source_url="https://example.invalid/product")]
            shifted=deepcopy(self.detail);shifted["reviews"][0]["label"]="March 25, 2021 Summary Basis for Regulatory Action"
            bad_details.append(shifted)
            for detail in bad_details:
                with self.subTest(label=label,detail=detail),self.assertRaises(SourceError):
                    fda.review_descriptions(pdf,self.event,detail=detail)
            for field in ("action_evidence","bla_evidence"):
                incomplete=deepcopy(self.event);incomplete[field]={}
                with self.subTest(label=label,missing=field),self.assertRaises(SourceError):
                    fda.review_descriptions(pdf,incomplete,detail=self.detail)

    def test_new_labels_reconstruct_through_real_adapter_without_network(self):
        letter=fixture.LETTER_TEXT.replace("CAR-T cell immunotherapy","T cell immunotherapy")
        letter=letter.replace("CAR-positive T cells","viable T cells")
        for label in NEW_LABELS:
            with self.subTest(label=label),tempfile.TemporaryDirectory() as root:
                transport=fixture.SourceTransport(root,body_overrides={
                    fixture.LETTER:fixture.minimal_pdf(letter),
                    fixture.REVIEW:fixture.minimal_pdf(strict_review_text(label))})
                page=FDACBERAdapter(transport).search(fixture.query())
                self.assertEqual(len(page.records),1)
                self.assertEqual(page.records[0].kind,"regulatory_approval")
                proof=page.records[0].metadata["regulatory_event"]
                self.assertFalse(proof["original_review_binding"]["approval_action_inferred_from_review"])
                self.assertTrue(fda.verify_saved_proof(proof,root)["verified"])
                tampered=deepcopy(proof)
                tampered["original_review_binding"]["review_date"]="2021-03-25"
                with self.assertRaises(SourceError):
                    fda.verify_saved_proof(fixture.reseal(tampered),root)

if __name__=="__main__":
    unittest.main()
