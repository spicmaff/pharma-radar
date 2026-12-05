"""Manufactured engineering inputs, never real evidence or reference answers."""
from collections import Counter
from copy import deepcopy
import json
import socket
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import publication_evidence_runtime as publication
import publication_reported_observations as reported
import scientific_source_export as export
import unified_decision
from biomedical_normalization.contract import digest
from test_publication_evidence_runtime import xml, compiled, card

METHODS = (
    "240 participants were randomly assigned to Examplemab [0.2 mg, 0.6 mg, 1.0 mg; starting at 0.1 mg per day] "
    "or Comparator-X [2 mg; starting at 0.5 mg] or placebo. "
    "All treatment doses were delivered once-daily subcutaneously. "
    "The primary endpoint was weight loss at week 24. "
    "The primary analysis used an intention-to-treat population."
)
RESULTS = (
    "Estimated mean weight loss was -1.2% for the placebo group versus -4.1% (0.2 mg), -6.3% (0.6 mg), "
    "and -7.2% (1.0 mg) for the Examplemab groups. "
    "Mean bodyweight reductions for Examplemab versus Comparator-X were reported "
    "(-7.2 to -6.3% versus -3.4%). "
    "Bodyweight data were available for 221 (92%) of 240 participants at week 24."
)


def paragraphs(methods=METHODS, results=RESULTS, *, category="RESULTS"):
    return [{"locator":"/Article/Abstract/1","label":"METHODS","nlm_category":"METHODS","text":methods},
            {"locator":"/Article/Abstract/2","label":category,"nlm_category":category,"text":results}]


def projected(methods=METHODS,results=RESULTS,**kwargs):
    return reported.extract_reported_observations(paragraphs(methods,results),"Examplemab",["Comparator-X"],**kwargs)


def rehash(row):
    row["observation_id"]=reported.digest({k:v for k,v in row.items() if k!="observation_id"})


def bundle(c=None, *, methods=METHODS,results=RESULTS,title="Examplemab for Example disease",policy=None):
    c=c or compiled()
    body=xml(title=title,methods="Patients with Example disease received Examplemab or placebo. "+methods,results=results)
    snaps=[publication.snapshot(body,["900000001"],captured_at="2026-12-04T20:00:00+00:00")]
    kwargs={} if policy is None else {"observation_policy":policy}
    e=publication.extract_publications(snaps,c,**kwargs);e["snapshots"]=snaps
    return e


def disjunction(products=("Subjectmab","LAB-9")):
    phrase="/".join(products)
    question="Identify "+phrase+" in Example disease"
    c=compiled(products=list(products),product_logic="any")
    c["question"]=question;c["constraints"]=[]
    roles=[]
    for i,name in enumerate(products):
        start=question.index(name);source={"start":start,"end":start+len(name),"text":name}
        c["constraints"].append(dict(id="p"+str(i),kind="product",value=name,source=source,
                                    polarity="include",enforcement="post_filter",ontology_ids=[]))
        roles.append(dict(canonical=name,role="primary",source=deepcopy(source),source_question=question))
    start=question.index(phrase)
    c["analysis"]={"asset_roles":roles,"obligations":[dict(id="identity",kind="identity",text=phrase,
        source={"start":start,"end":start+len(phrase),"text":phrase},source_question=question)],"intent":"dossier"}
    c["interpretation_hash"]=digest({k:v for k,v in c.items() if k!="interpretation_hash"})
    return c


class ReportedProjection(unittest.TestCase):
    def setUp(self):
        self.network=patch("socket.socket.connect",side_effect=AssertionError("network_disabled"))
        self.network.start()
    def tearDown(self):
        self.network.stop()

    def test_generic_means_keep_own_dose_arm_and_actual_projection_receipt(self):
        out=projected()
        self.assertEqual(len(out["observations"]),7)
        own=[r for r in out["observations"] if r["scope"]=="candidate"]
        self.assertEqual([(r["value"]["value"],r["value"]["dose"]["value"]) for r in own],
                         [(-4.1,.2),(-6.3,.6),(-7.2,1)])
        for row in own:
            self.assertEqual(row["value"]["dose"]["frequency"],"once_daily")
            self.assertEqual(row["value"]["dose"]["route"],"subcutaneous")
            self.assertEqual(row["value"]["timepoint"],{"value":24,"unit":"weeks"})
            self.assertEqual(row["value"]["endpoint_role"],"primary")
        receipt=out["execution_receipt"]
        self.assertEqual(receipt["result_sha256"],reported.digest({k:v for k,v in out.items() if k!="execution_receipt"}))
        self.assertTrue(receipt["invoked"])
        self.assertEqual(receipt["outcome"],"source_projection")
        self.assertEqual(receipt["calculations_performed"],0)

    def test_population_and_followup_are_never_candidate_response_denominators(self):
        out=projected()
        study=[r for r in out["observations"] if r["kind"]=="study_population"]
        self.assertEqual({r["value"]["endpoint"] for r in study},{"body_weight_followup","randomized_population"})
        follow=next(r for r in study if r["value"]["endpoint"]=="body_weight_followup")
        self.assertEqual(follow["scope"],"study")
        self.assertEqual((follow["value"]["value"],follow["value"]["denominator"],follow["value"]["reported_percent"]),(221,240,92))
        for row in out["observations"]:
            if row["kind"]=="published_endpoint":
                self.assertIsNone(row["value"]["denominator"])
                self.assertIsNone(row["value"]["reported_percent"])
        self.assertTrue(all(r["value"]["analysis_set"] is None for r in study))

    def test_no_statistics_called_from_descriptive_projection(self):
        c=compiled();e=bundle(c);a=card(c)
        with patch.object(ci,"_dispatch",side_effect=AssertionError("no_inferential_math")):
            out=publication.attach_publications(a,e,c)
        self.assertEqual(out["clinical_intelligence"]["calculations"],[])
        self.assertFalse(out["clinical_intelligence"]["decision_projection"]["candidate_benefit_established"])
        self.assertTrue(publication.verify_attached(out)["valid"])

    def test_duplicate_or_unknown_dose_vector_is_held(self):
        for result in [RESULTS.replace("-6.3% (0.6 mg)","-6.3% (0.2 mg)"),
                       RESULTS.replace("-6.3% (0.6 mg)","-6.3% (9 mg)")]:
            out=projected(results=result)
            self.assertEqual([r for r in out["observations"] if r["scope"]=="candidate"],[])
            self.assertTrue(out["held"])

    def test_global_admin_conflict_or_missing_is_not_inferred(self):
        for methods in [METHODS.replace("All treatment doses were delivered once-daily subcutaneously. ",""),
                        METHODS+" All treatment doses were administered once-weekly orally."]:
            out=projected(methods=methods)
            self.assertEqual([r for r in out["observations"] if r["kind"]=="published_endpoint"],[])

    def test_per_kg_and_titration_dose_are_not_absolute_target(self):
        for methods in [METHODS.replace("0.2 mg, 0.6 mg, 1.0 mg","0.2 mg/kg, 0.6 mg/kg, 1.0 mg/kg"),
                        METHODS.replace("0.2 mg, 0.6 mg, 1.0 mg; starting at 0.1 mg per day","starting at 0.2 mg, 0.6 mg, 1.0 mg per day")]:
            out=projected(methods=methods)
            self.assertEqual([r for r in out["observations"] if r["scope"]=="candidate"],[])

    def test_comparator_range_is_not_new_active_estimate_or_interval(self):
        out=projected()
        values=[r["value"] for r in out["observations"] if r["kind"]=="published_endpoint"]
        self.assertEqual(len(values),5)
        self.assertEqual(len([v for v in values if v["arm"]=="Comparator-X"]),1)
        self.assertTrue(all(v["ci95"] is None and v["standard_error"] is None and v["benefit"] is None for v in values))

    def test_background_prior_study_and_unlabelled_number_are_not_outcomes(self):
        out=reported.extract_reported_observations(paragraphs(category="BACKGROUND"),"Examplemab",["Comparator-X"])
        self.assertEqual([r for r in out["observations"] if r["kind"]=="published_endpoint"],[])
        out=projected(results="Previous studies reported: "+RESULTS.split(". Bodyweight")[0])
        self.assertEqual([r for r in out["observations"] if r["scope"]=="candidate"],[])
        self.assertEqual(projected(results="There were 87 and 41 values, with a large improvement.")["observations"][0]["kind"],"study_population")

    def test_single_arm_reduction_magnitude_and_horizon_are_not_difference(self):
        methods="Patients received once-weekly subcutaneous Examplemab, dose-escalated to 2 mg, over 16 weeks treatment."
        result="Examplemab led to a reduction from baseline in mean bodyweight of 3.8 kg."
        out=projected(methods=methods,results=result)
        self.assertEqual(len(out["observations"]),1)
        v=out["observations"][0]["value"]
        self.assertEqual(v["value"],3.8)
        self.assertEqual(v["direction"],"decrease_magnitude")
        self.assertEqual(v["dose"]["frequency"],"once_weekly")
        self.assertEqual(v["timepoint"],{"value":16,"unit":"weeks"})

    def test_source_spans_and_unsupported_precision_reject_even_rehashed_row(self):
        for key,value in [("standard_error",.2),("benefit",True),("denominator",240),
                          ("unit","USD"),("timepoint",{"value":999,"unit":"months"})]:
            out=projected();out.pop("execution_receipt")
            row=next(r for r in out["observations"] if r["scope"]=="candidate")
            row["value"][key]=value;rehash(row)
            with self.subTest(key=key),self.assertRaises(ValueError):reported.validate_result(out,paragraphs())
        out=projected();out.pop("execution_receipt");row=out["observations"][0]
        row["extraction"]["source_quote"]="Invented";rehash(row)
        with self.assertRaisesRegex(ValueError,"literal"):reported.validate_result(out,paragraphs())

    def test_population_cannot_be_relabelled_as_effect(self):
        out=projected();out.pop("execution_receipt")
        row=next(r for r in out["observations"] if r["kind"]=="study_population")
        row["kind"]="published_endpoint";row["scope"]="candidate";rehash(row)
        with self.assertRaisesRegex(ValueError,"population"):reported.validate_result(out,paragraphs())

    def regimen(self,*,proof=True):
        sentence="We assigned 120 patients to Backbone-A and Backbone-B with or without Addedmab in an open-label phase 2 trial."
        methods=sentence+" The primary end points were the rate of clinical benefit (objective response plus stable disease) and safety. Additional end points included the rate of objective response, progression-free survival, and overall survival. 120 patients were randomly assigned."
        results="The addition of Addedmab increased the rate of clinical benefit from 25% to 45% and the rate of overall response from 20% to 40%. The addition of Addedmab increased median progression-free survival from 2.5 months to 4.5 months and median overall survival from 6 months to 9 months."
        ev={"relation":"backbone_with_optional_added_component","relation_method":"own-cohort-optional-component/1",
            "added_component":"Addedmab","backbone":["Backbone-A","Backbone-B"],
            "with_added_component_explicit":True,"without_added_component_explicit":True,
            "source_quote":sentence,"source_locator":"/Article/Abstract/1:0-"+str(len(sentence))}
        scope={"status":"verified","passed":True,"checks":[{"kind":"regimen_components","status":"verified","passed":True,
            "value":["Backbone-A","Backbone-B"],"evidence":[ev] if proof else []}]}
        ps=paragraphs(methods,results)
        return reported.extract_reported_observations(ps,"Addedmab",scope_verification=scope),ps

    def test_regimen_percent_and_medians_require_methods_assignment(self):
        out,ps=self.regimen()
        own=[r for r in out["observations"] if r["scope"]=="regimen"]
        self.assertEqual(len(own),4)
        self.assertTrue(all(r["value"]["arm"]=="Addedmab + Backbone-A / Backbone-B" for r in own))
        self.assertEqual({r["value"]["endpoint"]:r["value"]["endpoint_role"] for r in own},
             {"clinical_benefit_rate_composite":"primary","objective_response_rate":"additional",
              "progression_free_survival":"additional","overall_survival":"additional"})
        self.assertTrue(all(r["value"]["denominator"] is None for r in own))
        self.assertTrue(all(any(e["role"]=="assigned_backbone_with_or_without_added_component" for e in r["extraction"]["evidence"]) for r in own))
        no,_=self.regimen(proof=False)
        self.assertEqual([r for r in no["observations"] if r["kind"]=="published_endpoint"],[])

    def test_current_source_has_new_rows_archived_policy_stays_unchanged(self):
        c=compiled();old=bundle(c,policy=publication.LEGACY_OBSERVATION_POLICY)
        archived=publication.attach_publications(card(c),old,c)
        archived["publication_evidence"].pop("observation_policy")
        before=digest(archived)
        self.assertTrue(publication.verify_attached(archived)["valid"])
        self.assertEqual(archived["clinical_intelligence"]["claims"],[])
        export.render_html(archived);export.render_markdown(archived)
        self.assertEqual(digest(archived),before)
        new=bundle(c)
        self.assertEqual(new["observation_policy"],publication.OBSERVATION_POLICY)
        self.assertNotEqual(new["receipt"]["methods_sha256"],old["receipt"]["methods_sha256"])
        self.assertGreater(len(new["accepted"][0]["observations"]),0)

    def test_foreign_policy_and_changed_source_claims_rejected(self):
        c=compiled();e=bundle(c);a=publication.attach_publications(card(c),e,c)
        a["publication_evidence"]["observation_policy"]="arbitrary-unversioned"
        self.assertFalse(publication.verify_attached(a)["valid"])
        a=publication.attach_publications(card(c),e,c)
        a["clinical_intelligence"]["claims"][0]["value"]["value"]=999
        self.assertFalse(publication.verify_attached(a)["valid"])

    def test_finalizer_does_not_close_comparative_or_implementation_gates(self):
        c=compiled();a=publication.attach_publications(card(c),bundle(c),c)
        final=unified_decision.finalize_card(a)
        clinical=final["clinical_intelligence"]
        self.assertEqual(clinical["calculations"],[])
        self.assertFalse(clinical["decision_projection"]["candidate_benefit_established"])
        self.assertFalse(final["unified_decision"]["recommendation"]["implementation_allowed"])
        criteria={r["key"]:r for r in clinical["criterion_research"]["criteria"]}
        self.assertTrue(all(r["numeric_score"] is None for r in criteria.values()))
        self.assertTrue(clinical["criterion_research"]["tasks"])
        missing={t["missing_input"] for t in clinical["criterion_research"]["tasks"]}
        self.assertIn("precision",missing)
        self.assertEqual(criteria["clinical"]["status"],"partial")
        self.assertIn("clinical_importance",criteria["clinical"]["missing_inputs"])
        self.assertEqual(criteria["safety"]["status"],"missing")
        self.assertIsNone(final.get("commercial",{}).get("finance",{}).get("npv_rub"))
        self.assertFalse(final["publication_evidence"]["receipt"]["inferential_comparison_completed"])

    def test_export_retains_source_exact_values_arms_and_escapes_payload(self):
        c=compiled();c["analysis"]={"asset_roles":[{"canonical":"Comparator-X","role":"comparator"}]}
        c["interpretation_hash"]=digest({k:v for k,v in c.items() if k!="interpretation_hash"})
        e=bundle(c,title='Examplemab for Example disease <script>alert("x")</script>')
        a=publication.attach_publications(card(c),e,c)
        html=export.render_html(a);md=export.render_markdown(a)
        self.assertNotIn("<script>",html)
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("<script>",md)
        for text in [html,md]:
            self.assertIn("Comparator",text)
            self.assertIn("0.2",text.replace(chr(92),""))
            self.assertIn("24 weeks",text)
            self.assertIn("частич",text)
            self.assertIn(e["snapshots"][0]["sha256"],text)


class SourceSubject(unittest.TestCase):
    def parse(self,c,title="Subjectmab for Example disease",extra="",methods=None):
        body=xml(title=title,methods=methods or "Patients with Example disease received Subjectmab or placebo.",
                 results="No numerical results admitted.",extra=extra)
        snaps=[publication.snapshot(body,["900000001"],captured_at="2026-12-04T20:00:00+00:00")]
        return publication.extract_publications(snaps,c)

    def test_unique_literal_primary_subject_selected_full_identity_contract_retained(self):
        c=disjunction();before=digest(c);out=self.parse(c)
        self.assertEqual(len(out["accepted"]),1)
        record=out["accepted"][0]["record"]
        self.assertEqual(record["name"],"Subjectmab")
        self.assertEqual(record["source_subject_selection"]["requested_products"],["Subjectmab","LAB-9"])
        self.assertFalse(record["source_subject_selection"]["identity_equivalence_established"])
        self.assertEqual(digest(c),before)
        self.assertEqual(out["accepted"][0]["scope_verification"]["interpretation_hash"],c["interpretation_hash"])

    def test_no_identity_obligation_invalid_source_span_or_nonprimary_role_is_held(self):
        for mutate in [lambda c:c["analysis"].update(obligations=[]),
                       lambda c:c["analysis"]["asset_roles"][1].update(role="prior_therapy"),
                       lambda c:c["analysis"]["obligations"][0]["source"].update(end=999)]:
            c=disjunction();mutate(c)
            self.assertEqual(self.parse(c)["accepted"],[])

    def test_ambiguous_titles_large_lists_and_all_logic_held(self):
        self.assertEqual(self.parse(disjunction(),title="Subjectmab and LAB-9 for Example disease")["accepted"],[])
        self.assertEqual(self.parse(disjunction(("Subjectmab","LAB-9","Other-1","Other-2")))["accepted"],[])
        c=disjunction();c["retrieval"]["product_logic"]="all"
        self.assertEqual(self.parse(c)["accepted"],[])

    def test_partial_names_and_derivative_suffixes_are_never_complete_subjects(self):
        for title in ["notSubjectmabXYZ for Example disease","Subjectmabderivative for Example disease",
                      "prefixSubjectmab for Example disease","LAB-99 for Example disease"]:
            with self.subTest(title=title):
                self.assertEqual(self.parse(disjunction(),title=title)["accepted"],[])
        c=compiled()
        for title in ["notExamplemabXYZ for Example disease","Examplemabderivative for Example disease"]:
            product,match,selection,reason=publication._source_subject(title,c,publication.OBSERVATION_POLICY)
            self.assertIsNone(product);self.assertIsNone(match)
            self.assertEqual(reason,"complete_named_molecule_not_explicit_in_primary_title")

    def test_prior_drug_is_never_selected_as_current_subject(self):
        self.assertEqual(self.parse(disjunction(),title="PriorDrug for Example disease")["accepted"],[])

    def test_identity_selection_does_not_bypass_mechanism_and_cohort_gates(self):
        c=disjunction();c["retrieval"]["mechanisms"]=["PD-1 inhibition"]
        self.assertEqual(self.parse(c)["accepted"],[])
        c=disjunction();c["retrieval"]["clinical_qualifiers"]=[dict(kind="sensitivity",value="platinum_sensitive",polarity="include",
            source=dict(start=0,end=1,text="x"),source_question="x")]
        self.assertEqual(self.parse(c,methods="Patients with platinum-resistant Example disease received Subjectmab.")["accepted"],[])

    def test_future_correction_notice_still_blocks_current_primary_bytes(self):
        extra='<CommentsCorrectionsList><CommentsCorrections RefType="ErratumIn"><RefSource>Journal 2025</RefSource><PMID>900000002</PMID></CommentsCorrections></CommentsCorrectionsList>'
        out=self.parse(disjunction(),extra=extra)
        self.assertEqual(out["accepted"],[])
        self.assertEqual(out["held"][0]["reason"],"primary_uncorrected_trial_not_established")


if __name__=="__main__":
    unittest.main()
