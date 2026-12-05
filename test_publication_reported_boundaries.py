"""Independent-boundary regressions. All numerical inputs are engineering fixtures."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import publication_evidence_runtime as publication
import publication_reported_observations as reported
import unified_decision
from test_publication_evidence_runtime import compiled,card
from test_publication_reported_observations import paragraphs,bundle,METHODS,RESULTS


class TotalPopulationAndRoleBoundaries(unittest.TestCase):
    def setUp(self):
        self.guard=patch("socket.socket.connect",side_effect=AssertionError("network_disabled"))
        self.guard.start()
    def tearDown(self):self.guard.stop()

    def test_per_arm_range_each_group_counts_are_held_through_publication_contract(self):
        snippets=[
            "Between 60 and 80 patients were randomized per arm.",
            "80 patients were randomized in each treatment group.",
            "80 patients were randomized per arm.",
            "Between 60 and 80 patients were randomized.",
            "From 60 to 80 patients were randomized.",
            "At least 80 patients were randomized.",
            "About 80 patients were randomized.",
            "80 patients were randomized at each center.",
            "80 patients were randomized in the control group.",
            "The subgroup of 80 patients were randomized.",
            "60–80 patients were randomized.",
            "60 and 80 patients were randomized, respectively.",
        ]
        for sentence in snippets:
            for location in ("METHODS","RESULTS"):
                with self.subTest(sentence=sentence,location=location):
                    c=compiled()
                    methods="Patients with Example disease received Examplemab or placebo."
                    results="No numerical endpoint is projected."
                    if location=="METHODS":methods+=" "+sentence
                    else:results=sentence
                    e=bundle(c,methods=methods,results=results)
                    self.assertEqual(len(e["accepted"]),1)
                    self.assertEqual(e["accepted"][0]["observations"],[])
                    self.assertTrue(e["accepted"][0]["held_observations"])
                    a=publication.attach_publications(card(c),e,c)
                    self.assertEqual(a["clinical_intelligence"]["claims"],[])
                    self.assertEqual(a["clinical_intelligence"]["calculations"],[])
                    self.assertTrue(publication.verify_attached(a)["valid"])

    def test_exact_total_survives_without_summing_per_arm_counts(self):
        result="240 participants were randomly assigned. Within each treatment group, 80 patients were randomized."
        out=reported.extract_reported_observations(paragraphs("Patients received Examplemab or placebo.",result),"Examplemab")
        counts=[r["value"]["value"] for r in out["observations"]]
        self.assertEqual(counts,[240])
        self.assertEqual(len(out["held"]),1)
        self.assertEqual(out["observations"][0]["scope"],"study")
        self.assertIsNone(out["observations"][0]["value"]["denominator"])

    def test_number_fragments_and_multiple_randomized_totals_are_not_one_total(self):
        for result in ["1,200 patients were randomized.","1 200 patients were randomized.",
                       "60 patients were randomized and 80 patients were randomized."]:
            with self.subTest(result=result):
                out=reported.extract_reported_observations(paragraphs("Patients received Examplemab.",result),"Examplemab")
                self.assertEqual(out["observations"],[])

    def regimen_projection(self,roles):
        assignment="Patients received Backbone-A and Backbone-B with or without Addedmab."
        ps=paragraphs(assignment+" "+roles,
            "The addition of Addedmab increased the rate of clinical benefit from 25% to 45% and median overall survival from 6 months to 9 months.")
        scope={"status":"verified","passed":True,"checks":[{"kind":"regimen_components","status":"verified","passed":True,
            "value":["Backbone-A","Backbone-B"],"evidence":[{
            "relation":"backbone_with_optional_added_component","relation_method":"own-cohort-optional-component/1",
            "added_component":"Addedmab","backbone":["Backbone-A","Backbone-B"],
            "with_added_component_explicit":True,"without_added_component_explicit":True,
            "source_quote":assignment,"source_locator":"/Article/Abstract/1:0-"+str(len(assignment))}]}]}
        return reported.extract_reported_observations(ps,"Addedmab",scope_verification=scope)

    def test_semicolon_secondary_overall_survival_is_not_primary(self):
        out=self.regimen_projection("The primary end point was the rate of clinical benefit; secondary endpoints were overall survival.")
        roles={r["value"]["endpoint"]:r["value"]["endpoint_role"] for r in out["observations"]}
        self.assertEqual(roles,{"clinical_benefit_rate_composite":"primary","overall_survival":"secondary"})
        for row in out["observations"]:
            proof=[p for p in row["extraction"]["evidence"] if p["role"]=="endpoint_role_definition"]
            self.assertEqual(len(proof),1)
            if row["value"]["endpoint"]=="overall_survival":
                self.assertNotIn("primary",proof[0]["source_quote"].lower())

    def test_mixed_same_clause_roles_are_unknown_instead_of_carried_forward(self):
        for sentence in [
            "The primary endpoint was rate of clinical benefit and secondary endpoints were overall survival.",
            "The primary and secondary endpoints were rate of clinical benefit and overall survival.",
            "The primary endpoint was rate of clinical benefit and overall survival was a secondary endpoint.",
        ]:
            with self.subTest(sentence=sentence):
                out=self.regimen_projection(sentence)
                self.assertTrue(out["observations"])
                self.assertTrue(all(r["value"]["endpoint_role"]=="not_established" for r in out["observations"]))
                self.assertTrue(any(r["reason"]=="endpoint_role_ambiguous_mixed_categories" for r in out["held"]))

    def test_secondary_weight_does_not_inherit_primary_horizon_or_primary_analysis(self):
        methods=METHODS.replace("The primary endpoint was weight loss at week 24.",
            "The primary endpoint was the rate of clinical benefit; secondary endpoints were weight loss at week 24.")
        c=compiled();e=bundle(c,methods=methods,results=RESULTS)
        a=publication.attach_publications(card(c),e,c)
        values=[x["value"] for x in a["clinical_intelligence"]["claims"] if x["kind"]=="published_endpoint"]
        self.assertTrue(values)
        self.assertTrue(all(v["endpoint_role"]=="secondary" for v in values))
        self.assertTrue(all(v["analysis_set"] is None for v in values))
        self.assertTrue(all(v["timepoint"] is None for v in values))
        final=unified_decision.finalize_card(a)
        self.assertEqual(final["clinical_intelligence"]["calculations"],[])
        self.assertFalse(final["unified_decision"]["recommendation"]["implementation_allowed"])
        criteria={r["key"]:r for r in final["clinical_intelligence"]["criterion_research"]["criteria"]}
        self.assertEqual(criteria["clinical"]["status"],"partial")
        self.assertIn("precision",criteria["clinical"]["missing_inputs"])

    def test_parenthetical_secondary_component_does_not_relabel_primary_composite(self):
        out=self.regimen_projection("The primary endpoint was rate of clinical benefit (secondary exploratory overall survival was recorded); secondary endpoints were overall survival.")
        roles={r["value"]["endpoint"]:r["value"]["endpoint_role"] for r in out["observations"]}
        self.assertEqual(roles["clinical_benefit_rate_composite"],"primary")
        self.assertEqual(roles["overall_survival"],"secondary")


if __name__=="__main__":unittest.main()
