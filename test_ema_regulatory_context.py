import hashlib
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from ema_regulatory_context import attach, append_summary
from retrieval_coverage.registries import EMA_URL
from retrieval_coverage.transport import Response


URL="https://www.ema.europa.eu/en/medicines/human/EPAR/example"
PDF="https://www.ema.europa.eu/en/documents/smop-initial/chmp-opinion-example_en.pdf"
RECORD={"name_of_medicine":"Example","ema_product_number":"EMEA/H/C/000999","category":"Human",
        "active_substance":"example ingredient","international_non_proprietary_name_common_name":"example ingredient",
        "medicine_url":URL,"opinion_adopted_date":"12/12/2019","marketing_authorisation_date":"12/02/2020",
        "european_commission_decision_date":"15/02/2024","medicine_status":"Authorised","opinion_status":"Positive"}
HTML=('<dt>Name of medicine</dt><dd>Example</dd><dt>EMA product number</dt><dd>EMEA/H/C/000999</dd>'
      '<dt>Active substance</dt><dd>example ingredient</dd><dt>Opinion adopted</dt><dd>12/12/2019</dd>'
      '<dt>Marketing authorisation issued</dt><dd>12/02/2020</dd>')


class Store:
    def __init__(self,records=None,html=HTML):
        self.bodies={EMA_URL:json.dumps({"meta":{"total_records":len(records) if records is not None else 1},
            "data":records if records is not None else [RECORD]}).encode(),URL:html.encode(),PDF:b"%PDF-synthetic"}
        self.calls=[];self.network_attempts=0

    def get(self,url,**kwargs):
        self.calls.append(url)
        body=self.bodies[url]
        return Response(body,{"content-type":"text/plain"},{"sha256":hashlib.sha256(body).hexdigest(),"fetched_at":"2026-12-01T00:00:00Z"})


def state(end):
    return dict(semantic_query={"retrieval":{"start":"1900-01-01","end":end,"countries":["EU"],
                "event_classes":["regulatory"],"products":["example ingredient"]}},
                source_coverage=[dict(country="EU",source="EMA",channel="regulatory",status="no_live_adapter")],
                notes=[],state="done",summary="Обзор.")


class EMAContextTests(unittest.TestCase):
    def test_individual_dates_source_binding_and_no_current_status_leak(self):
        s=state("2019-12-31");t=Store();attach(s,".",transport=t)
        ctx=s["eu_regulatory_context"];events=ctx["records"][0]["events"]
        self.assertEqual([(x["date"],x["kind"]) for x in events],[("2019-12-12","chmp_opinion")])
        self.assertIsNone(events[0]["direction"])
        self.assertEqual(s["source_coverage"][0]["confirmed_dated_events"],1)
        self.assertNotIn("2020-02-12",json.dumps(ctx))
        self.assertNotIn("Authorised",json.dumps(ctx))
        self.assertFalse(ctx["historical_status_verified"])
        self.assertFalse(ctx["clinical_claims_admitted"])
        attach(s,".",transport=t);append_summary(s);append_summary(s)
        self.assertEqual(len(s["source_coverage"]),1)
        self.assertEqual(len(s["notes"]),1)
        self.assertEqual(s["summary"].count(ctx["summary"]),1)
        self.assertEqual(set(t.calls),{EMA_URL,URL})

    def test_initial_authorisation_is_not_latest_commission_decision(self):
        s=state("2026-01-01");attach(s,".",transport=Store())
        events=s["eu_regulatory_context"]["records"][0]["events"]
        self.assertEqual([(v["kind"],v["date"]) for v in events],
                         [("chmp_opinion","2019-12-12"),("eu_marketing_authorisation","2020-02-12")])

    def test_foreign_identity_inconsistent_dates_and_cutoff(self):
        for html,end in [(HTML.replace("EMEA/H/C/000999","EMEA/H/C/000111"),"2021-01-01"),
                         (HTML.replace("12/12/2019","12/11/2019"),"2019-12-31"),
                         (HTML,"2019-01-01")]:
            s=state(end);attach(s,".",transport=Store(html=html))
            self.assertEqual(s["eu_regulatory_context"]["records"][0]["events"],[])

    def test_opinion_direction_requires_same_dated_original_document(self):
        class TextPage:
            def __init__(self,text):self.text=text
            def extract_text(self,**kwargs):return self.text
        class PDFDoc:
            def __init__(self,text):self.pages=[TextPage(text)]
        html=HTML+'<a href="/en/documents/smop-initial/chmp-opinion-example_en.pdf">Opinion</a>'
        prefix="On 12 December 2019, the Committee for Medicinal Products for Human Use (CHMP) adopted a "
        for text,direction in [(prefix+"positive opinion recommending the medicinal product Example.","positive"),
                               (prefix+"positive opinion recommending Otherdrug.",None),
                               ("No conclusion for Example.",None)]:
            with patch("pypdf.PdfReader",return_value=PDFDoc(text)):
                s=state("2019-12-31");attach(s,".",transport=Store(html=html))
                event=s["eu_regulatory_context"]["records"][0]["events"][0]
                self.assertEqual(event["direction"],direction)

    def test_qualified_detail_requires_positive_identity_bound_opinion_and_cutoff(self):
        class Page:
            def __init__(self, text): self.text = text
            def extract_text(self, **kwargs): return self.text
        from types import SimpleNamespace
        html=HTML+'<a href="/en/documents/smop-initial/chmp-opinion-example_en.pdf">Opinion</a>'
        template=("On 12 December 2019, the Committee for Medicinal Products for Human Use "
                  "(CHMP) adopted a {} opinion, recommending authorisation for the medicinal product {}. "
                  "The applicant for this medicinal product is Example Therapeutics.")
        for sign, name, end in [("negative","Example","2019-12-31"),("positive","Other, compared with Example","2019-12-31"),
                                ("positive","Example","2019-12-11")]:
            transport=Store(html=html)
            with patch("pypdf.PdfReader",return_value=SimpleNamespace(pages=[Page(template.format(sign,name))])):
                record=state(end);attach(record,".",transport=transport)
                self.assertNotIn("Example Therapeutics",json.dumps(record["eu_regulatory_context"]))
                if end=="2019-12-11":self.assertNotIn(PDF,transport.calls)

    def test_non_identical_product_not_matched_by_indication_and_no_unrelated_call(self):
        wrong=dict(deepcopy(RECORD),name_of_medicine="Other",active_substance="foreign",
                   international_non_proprietary_name_common_name="foreign",therapeutic_indication="example ingredient")
        s=state("2019-12-31");attach(s,".",transport=Store(records=[wrong]))
        self.assertIn("no_exact_catalogue_product",s["eu_regulatory_context"]["gaps"])
        t=Store();s=state("2019-12-31");s["semantic_query"]["retrieval"]["countries"]=["US"]
        attach(s,".",transport=t)
        self.assertEqual(t.calls,[])

class DatedOpinionContent(unittest.TestCase):
    def test_requires_a_unique_full_section_for_same_document_and_product(self):
        from ema_regulatory_context import _opinion_details
        first=("EMA/CHMP/123/2019 The applicant for this medicinal product is Example Therapeutics Ltd. "
               "The active substance of Example is example ingredient, a medicine.")
        full=("Example EMA/CHMP/123/2019 Page 2/2 The full indication is: "
              "Example is indicated for condition A in adults aged 25 years and older. "
              "Example is indicated for condition B only after evaluation. "
              "Detailed recommendations for the use of this product will be described later.")
        details=_opinion_details([first,full], "Example", ["example ingredient"])
        self.assertEqual(details["applicant"]["text"],"Example Therapeutics Ltd")
        self.assertEqual(details["active_substance"]["text"],"example ingredient")
        self.assertNotIn("active_substance",_opinion_details([first,full], "Example", ["unrelated"]))
        entry=details["recommended_indications"]
        self.assertEqual(entry["page"],2)
        self.assertIn(entry["text"],full)
        self.assertIn("only after evaluation.",entry["text"])
        for pages in ([first,full,full],[first,full.replace("123/2019","999/2019")],
                      [first,full.replace("Example is indicated for condition B","Other is indicated for condition B")]):
            self.assertNotIn("recommended_indications",_opinion_details(pages, "Example", []))
