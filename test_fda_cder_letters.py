import unittest
from fda_cder_letters import _path,verify


class SignedLetters(unittest.TestCase):
    app={"type":"BLA","number":"123456","submission_type":"ORIG","submission_number":"1",
         "products":[{"brand":"Ostat","active_ingredient":"ostat-aaaa"}]}
    day="2023-01-06"
    signed="Signature Page 1 of 1 /s/ JAN DOE 01/06/2023 01:30:04 PM Reference ID: 100000"
    original="BLA 123456 BLA ACCELERATED APPROVAL Ostat (ostat-aaaa). Reference ID: 100000"

    def test_match_requires_signature_date_identity_and_reference(self):
        self.assertEqual(verify([self.original,self.signed],self.app,self.day,"letter")["pathway"],"accelerated")
        for original,signed in [(self.original.replace("123456","223456"),self.signed),
                                (self.original.replace("ostat-aaaa","other"),self.signed),
                                (self.original,self.signed.replace("01/06","01/07")),
                                (self.original,self.signed.replace("100000","200000"))]:
            self.assertIsNone(verify([original,signed],self.app,self.day,"letter"))

    def test_supplement_or_unrelated_cover_is_insufficient(self):
        app=dict(self.app,submission_type="SUPPL")
        head="BLA 123456/S-001 SUPPLEMENT APPROVAL Ostat (ostat-aaaa). Reference ID: 100000"
        fulfilled="SUBPART E FULFILLED We approved this BLA under the regulations at 21 CFR 601 Subpart E for Accelerated Approval of Biological Products. Approval of this supplement fulfills your commitments made under 21 CFR 601.41."
        self.assertIsNone(verify([head,self.signed],app,self.day,"letter")["pathway"])
        other=fulfilled+" Reference ID: 200000"
        self.assertIsNone(verify([other,head,self.signed],app,self.day,"letter")["pathway"])
        event=verify([other,head,fulfilled+" Reference ID: 100000",self.signed],app,self.day,"letter")
        self.assertEqual(event["pathway"],"accelerated_commitment_fulfilled")
        self.assertEqual(event["quotes"][0]["page"],3)

    def test_index_url_and_product_binding(self):
        doc=dict(role="letter",url="https://www.accessdata.fda.gov/drugsatfda_docs/appletter/2023/123456Orig1s000ltr.pdf")
        self.assertTrue(_path(doc,self.app))
        self.assertFalse(_path(dict(doc,url=doc["url"].replace("000ltr","001ltr")),self.app))
        self.assertFalse(_path(dict(doc,url=doc["url"].replace("www.accessdata.fda.gov","other.example")),self.app))
        self.assertFalse(_path(dict(doc,role="label"),self.app))
        label="Ostat (ostat-aaaa) injection, for intravenous use. Ostat is indicated for the treatment of a synthetic condition. Reference ID: 100000"
        self.assertEqual(verify([label,self.signed],self.app,self.day,"label")["route"],"injection, for intravenous use")
        self.assertIsNone(verify([label.replace("ostat-aaaa","other"),self.signed],self.app,self.day,"label"))


    def test_other_sources_and_physical_course_have_no_cber_notice(self):
        from regulatory_admission import append_regulatory_summary
        base=dict(state="done",semantic_query={"retrieval":{"countries":["US"],"event_classes":["regulatory"],"products":["Drug"]}},
                  regulatory_retrieval_admission={"examined":0},question="approval",summary="Портфельный разбор по каждому найденному вмешательству.")
        physical=dict(base,physical_course_note="4 цикла",summary="4 цикла")
        append_regulatory_summary(physical)
        self.assertEqual(physical["summary"],"4 цикла")
        covered=dict(base,items=[{"source":"FDA Drugs@FDA","fda_application":{"number":"123456"}}],
                     cder_historical_evidence={"events":[{}],"summaries":["Signed action"]})
        append_regulatory_summary(covered)
        self.assertEqual(covered["summary"],"Signed action")

    def test_patient_selection_stays_with_unique_signed_section_and_reference(self):
        label="Ostat (ostat-aaaa) injection, for intravenous use. Reference ID: 100000"
        text=("2 DOSAGE AND ADMINISTRATION 2.1 Patient Selection "
              "Confirm the documented eligibility before therapy. 2.2 Dosing Instructions "
              "See official regimen. Reference ID: 100000")
        hit=verify([label,text,self.signed],self.app,self.day,"label")["patient_selection"]
        self.assertEqual(hit,{"page":2,"locator":"2.1 Patient Selection","text":"Confirm the documented eligibility before therapy."})
        for paragraphs in ([text,text],[text.replace("100000","200000")],
                           [text.replace("2.2 Dosing Instructions","Missing next heading")]):
            self.assertNotIn("patient_selection",verify([label,*paragraphs,self.signed],self.app,self.day,"label"))
