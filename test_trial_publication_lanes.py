"""Synthetic controls for separately scoped source documents and PubMed locators."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from integration_research import LiteratureDateAdapter
from publication_evidence_runtime import extract_publications
from retrieval_coverage.models import Query
from test_publication_evidence_runtime import compiled, snap, xml
from trial_publication_lanes import linked_alias, pairs


class TrialReportSources(unittest.TestCase):
    def test_mean_followup_and_treatment_exposure_are_distinct_and_bound_to_the_primary_result(self):
        from publication_evidence_runtime import _paired_mean_durations
        event = "primary outcome occurred in both arms"
        sentence = ("The mean (±SD) duration of exposure to Example or placebo was 3.1±1.2 months, "
                    "and the mean duration of follow-up was 4.2±1.1 months. A " + event)
        section = dict(label="RESULTS", text=sentence)
        self.assertEqual(_paired_mean_durations([section], {"source_quote": event}, "Example"),
                         ("3.1", "months", "4.2", "months"))
        for wrong in (dict(section, label="BACKGROUND"),
                      dict(section, text=sentence.replace("Example", "Other")),
                      dict(section, text=sentence.replace("A " + event, "A subgroup was examined. A " + event))):
            self.assertIsNone(_paired_mean_durations([wrong], {"source_quote": event}, "Example"))

    def test_public_summary_orients_only_a_source_bound_primary_composite_hr(self):
        from copy import deepcopy
        from publication_evidence_runtime import reported_primary_summary
        from xml.sax.saxutils import escape

        components = "renal failure or hospitalization"
        methods = ("Patients with Example disease were randomly assigned to receive Examplemab or placebo. "
                   f"The primary end point was a composite of {components} in a time-to-first-event analysis.")
        results = ("A total of 200 patients were enrolled; 100 were assigned to receive Examplemab and 100 to receive placebo. "
                   "A primary end-point event occurred in 8 of the 100 patients in the Examplemab group "
                   "and in 12 of the 100 patients in the placebo group (hazard ratio, 0.75; "
                   "95% confidence interval, 0.64 to 0.88).")
        conclusion = "Examplemab was superior to placebo in reducing the incidence of " + components + "."

        def record(result=results, authors=conclusion, category="CONCLUSIONS"):
            body = xml(methods=methods, results=result).replace(
                b"</Abstract>", f'<AbstractText Label="{category}">{escape(authors)}</AbstractText></Abstract>'.encode())
            scope = compiled()
            data = extract_publications([snap(body)], scope)
            return dict(semantic_query=scope, publication_evidence=data, items=data["events"])

        full = record()
        summary = reported_primary_summary(full)
        self.assertIn("на 25% ниже, чем в группе плацебо", summary)
        self.assertIn("интенсивность возникновения первого события", summary)
        self.assertNotIn("абсолютн", summary)
        self.assertFalse(full["publication_evidence"]["accepted"][0]["observations"][0]["value"]["comparison"]["orientation_verified"])
        tampered = deepcopy(full)
        tampered["publication_evidence"]["accepted"][0]["observations"][0]["value"]["estimate"] = .7
        for label, case in [
                ("no conclusion", record(authors="The effects remain uncertain.")),
                ("reversed", record(authors=conclusion.replace("Examplemab was superior to placebo", "Placebo was superior to Examplemab"))),
                ("negated", record(authors=conclusion.replace("was superior", "was not superior"))),
                ("different endpoint", record(authors=conclusion.replace(components, "stroke"))),
                ("only subgroup", record(authors="In a subgroup, " + conclusion)),
                ("unbound population", record(authors="In patients with renal disease, " + conclusion)),
                ("background", record(category="BACKGROUND")),
                ("mismatched enrollment", record(result=results.replace("100 were assigned", "90 were assigned"))),
                ("reverse label", record(result=results.replace("hazard ratio,", "hazard ratio for placebo,"))),
                ("interval includes one", record(result=results.replace("0.88", "1.12"))),
                ("other metric", record(result=results.replace("hazard ratio", "odds ratio"))),
                ("changed value", tampered)]:
            with self.subTest(label=label):
                self.assertNotIn("интенсивность возникновения", reported_primary_summary(case))
                self.assertIn("требует отдельной проверки", reported_primary_summary(case))

    def test_primary_report_requires_own_outcome_and_matching_registry_and_population(self):
        from trial_publication_lanes import primary_report
        article = {"pmid":"123","record":{"source_ncts":["NCT12345678"],"source_paired_trial":"PHOTON","name":"Examplemab"},
                   "scope_verification":{"passed":True},"observations":[]}
        self.assertFalse(primary_report(article,"NCT12345678",100))
        article["observations"]=[{"kind":"contrast","extraction":{"endpoint_definition_source":"methods"},
            "value":{"source_reported_arm_counts":{"candidate":{"total":52},"comparator":{"total":48}}}}]
        self.assertTrue(primary_report(article,"NCT12345678",100))
        self.assertFalse(primary_report(article,"NCT87654321",100))
        self.assertFalse(primary_report(article,"NCT12345678",120))
        article["scope_verification"]["passed"]=False
        self.assertFalse(primary_report(article,"NCT12345678",100))

    def test_registry_links_are_only_bounded_discovery_candidates(self):
        from trial_publication_lanes import linked_reports
        refs = [{"type":kind,"pmid":str(i),"citation":f"Example J. {title}. Journal {year}."}
                for i,kind,title,year in [(111,"DERIVED","Examplemab trial",2020),(112,"RESULT","Examplemab subgroup",2020),
                    (113,"BACKGROUND","Examplemab trial",2020),(114,"RESULT","Other drug",2020),(115,"RESULT","Examplemab trial",2025)]]
        p={"statusModule":{"primaryCompletionDateStruct":{"type":"ACTUAL","date":"2020-07-23"}},
           "referencesModule":{"references":refs}}
        self.assertEqual([r["pmid"] for r in linked_reports(p,["Examplemab"],"2024-09-01")],["111"])
        p["statusModule"]["primaryCompletionDateStruct"]["type"]="ESTIMATED"
        self.assertFalse(linked_reports(p,["Examplemab"],"2024-09-01"))

    def test_title_and_si_do_not_depend_on_literal_enrollment_in_pubmed(self):
        scope={"products":["Examplemab"],"trial_names":["PHOTON"],"end":"2012-12-31"}
        locator={"nct":"NCT12345678","enrollment":12345,"randomized":True}
        base=Mock()
        base.transport=None
        base.search.return_value=SimpleNamespace(records=[],warnings=[])
        adapter=LiteratureDateAdapter("pubmed",base,scope,trial_locators=[locator])
        adapter.search(Query("PHOTON",options={"semantic_scope":scope}))
        term=base.search.call_args.args[0].text
        self.assertIn('"NCT12345678"[si]',term)
        self.assertIn('"Examplemab"[Title]',term)
        self.assertNotIn("12345"+'"[Title/Abstract]',term)

    def test_article_must_contain_the_requested_registration_even_when_the_title_matches(self):
        c=compiled(trial_names=["PHOTON"])
        body=xml(title="Examplemab maintenance in Example disease (PHOTON)",
                 methods="Patients with Example disease received Examplemab or placebo in a randomized trial. Trial registration NCT12345678.")
        self.assertEqual(len(extract_publications([snap(body)],c,required_nct="NCT12345678")["accepted"]),1)
        mismatch=extract_publications([snap(body)],c,required_nct="NCT99999999")
        self.assertFalse(mismatch["accepted"])
        self.assertEqual(mismatch["held"][0]["reason"],"article_registration_mismatch")

    def test_cooccurring_drugs_are_alternatives_until_a_source_binds_them(self):
        c=compiled(products=["Askaban","Getaban"],product_logic="any",trial_names=["NORTH","SOUTH"])
        c["analysis"]={"intent":"comparison"}
        self.assertEqual(pairs(c),{"NORTH":["Askaban","Getaban"],"SOUTH":["Askaban","Getaban"]})
        self.assertEqual(pairs(c,literal_only=True),{})
        p={"locator":"fixture","text":"Askaban (AX) was discussed. Patients were randomly assigned to receive BY or TPC."}
        self.assertIsNone(linked_alias("Askaban",[p]))
        p["text"]=p["text"].replace("BY or","AX or")
        self.assertEqual(linked_alias("Askaban",[p])["control"],"TPC")


class ExactRegistrationFallback(unittest.TestCase):
    def test_empty_first_search_changes_only_registration_locator_and_resumes_same_cursor(self):
        from retrieval_coverage.models import Page
        scope={"identifiers":["NCT12345678"],"products":[],"trial_names":[],"end":"2012-12-31"}
        locator={"nct":"NCT12345678","enrollment":150,"randomized":True}
        base=Mock()
        base.transport=None
        base.search.side_effect=[Page([],total=0,exhausted=True),
            Page([],total=3,next_cursor={"offset":2}),Page([],total=3,exhausted=True)]
        adapter=LiteratureDateAdapter("pubmed",base,scope,trial_locators=[locator])
        q=Query("NCT12345678",since="2010-01-01",until="2012-12-31",options={"semantic_scope":scope})
        first=adapter.search(q)
        self.assertIn("150",base.search.call_args_list[0].args[0].text)
        fallback=base.search.call_args_list[1].args[0]
        self.assertEqual(fallback.text,'("NCT12345678"[si] AND "Randomized Controlled Trial"[Publication Type])')
        self.assertEqual(fallback.until,q.until)
        adapter.search(q,cursor=first.next_cursor)
        self.assertEqual(base.search.call_args.kwargs["cursor"],{"offset":2})
        self.assertEqual(base.search.call_args.args[0].text,fallback.text)

    def test_nonempty_uncertain_or_failed_response_does_not_trigger_fallback(self):
        from retrieval_coverage.models import Page
        scope={"identifiers":["NCT12345678"],"products":[],"trial_names":[]}
        for page in [Page([],total=None,exhausted=False),Page([],total=1,exhausted=False)]:
            base=Mock();base.transport=None;base.search.return_value=page
            adapter=LiteratureDateAdapter("pubmed",base,scope)
            adapter.search(Query("test"))
            self.assertEqual(base.search.call_count,1)

    def test_exact_id_rejects_disagreement_between_text_and_structured_index(self):
        c=compiled(identifiers=["NCT12345678"])
        body=xml(methods="Patients with Example disease were randomly assigned to receive Examplemab or placebo. NCT12345678.").replace(
            b"</Article>",b"<DataBankList><DataBank><DataBankName>ClinicalTrials.gov</DataBankName><AccessionNumberList>"
            b"<AccessionNumber>NCT98765432</AccessionNumber></AccessionNumberList></DataBank></DataBankList></Article>")
        v=extract_publications([snap(body)],c)
        self.assertEqual(v["accepted"],[])
        self.assertEqual(v["held"][0]["reason"],"conflicting_article_trial_registrations")

    def test_aggregate_arm_and_reported_interval_precision_survive_source_parsing(self):
        import publication_evidence_runtime as p
        c=compiled()
        methods="We randomly assigned patients to receive Examplemab or placebo. The primary composite outcome was one or more relapses or death."
        results=("A total of 120 patients were treated (median observation time, 2.4 years). The primary outcome occurred in "
                 "4 of 80 patients (5%) in the pooled Examplemab group and in 5 of 40 patients (12.5%) in the placebo group "
                 "(hazard ratio in the Examplemab group, 0.70; 95.03% confidence interval, 0.41 to 0.93).")
        v=extract_publications([snap(xml(methods=methods,results=results))],c)["accepted"][0]["observations"][0]["value"]
        self.assertEqual(v["ci_pct"],95.03)
        counts=v["source_reported_arm_counts"]
        self.assertEqual((counts["source_cohort"]["total"],counts["reported_follow_up"]["value"]),(120,2.4))
        self.assertEqual(counts["candidate"]["arm"],"pooled Examplemab")

class UnavailableRegistrySources(unittest.TestCase):
    def test_exact_name_binding_survives_a_protocol_outage_without_clinical_attributes(self):
        from trial_publication_lanes import registry_lanes, registration_discovery
        c=compiled(products=["Askaban","Getaban"],product_logic="any",trial_names=["NORTH","SOUTH"])
        c["analysis"]={"intent":"comparison"}
        def named(name,nct,status="single_exact_trial_name_and_intervention"):
            return {"trial_name":name,"identifiers":[nct],"status":status,"scientific_admission":False,"source":"ClinicalTrials.gov"}
        record={"semantic_query":c,"direct_registry":{"unavailable":["NCT12345678"]},
                "trial_name_lookup":{"lanes":[named("NORTH","NCT12345678"),named("SOUTH","NCT87654321")]}}
        lanes=registry_lanes(record)
        self.assertEqual(lanes["NORTH"],{"nct":"NCT12345678","scientific_admission":False})
        text=registration_discovery("europe_pmc",[lane["nct"] for lane in lanes.values()],pairs(c))
        self.assertIn('"NCT12345678" OR "NCT87654321"',text)
        self.assertIn('TITLE:"Askaban"',text)
        record["trial_name_lookup"]["lanes"][0]["status"]="ambiguous_acronym"
        self.assertNotIn("NORTH",registry_lanes(record))

    def test_canonical_single_study_checks_the_returned_registration(self):
        import query_registry_id as registry
        from unittest.mock import patch
        response=Mock(content=b"raw official response")
        response.json.return_value={"protocolSection":{"identificationModule":{"nctId":"NCT87654321"}}}
        with patch.object(registry.httpx,"get",return_value=response):
            with self.assertRaises(ValueError):registry._single_study("NCT12345678")

class ReportedPrimarySyntax(unittest.TestCase):
    methods = ("Patients were assigned Examplemab or placebo. The primary outcome was "
               "sustained response above 2.5 units or a second relapse.")
    results = ("During a median of 7.5 months, a primary-outcome event occurred in "
               "11 of 61 participants in the Examplemab group and 17 of 63 participants in "
               "the placebo group (hazard ratio, 0.67; 95% CI, 0.51 to 0.89).")

    def contrasts(self, result):
        from publication_evidence_runtime import _ratios
        return _ratios([{"label":"METHODS", "locator":"m", "text":self.methods},
                        {"label":"RESULTS", "locator":"r", "text":result}], "Examplemab")[0]

    def test_explicit_arms_and_complete_definition(self):
        for separator in ("and", "and in"):
            with self.subTest(separator=separator):
                row, = self.contrasts(self.results.replace("and 17", separator+" 17"))
                value = row["value"]
                counts = value["source_reported_arm_counts"]
                self.assertEqual(value["endpoint"], "sustained response above 2.5 units or a second relapse")
                self.assertEqual((counts["candidate"]["events"], counts["candidate"]["total"]), (11,61))
                self.assertEqual((counts["comparator"]["events"], counts["comparator"]["total"]), (17,63))
                self.assertEqual(counts["reported_follow_up"]["value"], 7.5)
                self.assertEqual(row["extraction"]["endpoint_definition_source"]["locator"], "m")

    def test_missing_arm_or_secondary_result_never_gets_primary_counts(self):
        for result in (self.results.replace("the placebo group", "another group"),
                       self.results.replace("primary-outcome", "secondary-outcome"),
                       self.results.replace("the Examplemab group", "the comparison group")):
            self.assertFalse(any("source_reported_arm_counts" in row["value"] for row in self.contrasts(result)))
