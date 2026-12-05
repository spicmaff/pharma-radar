"""Synthetic engineering fixtures, never historical benchmark outcomes."""
from copy import deepcopy
import unittest
import publication_observations as o
import publication_context as pc
import publication_evidence_runtime as p
from test_publication_evidence_runtime import xml, snap, compiled, admitted, card


def extract(text, label="RESULTS"):
    return o.extract_counts([{"text": text, "label": label, "locator": "test/abstract"}],
                            product="Examplemab", own_intervention_verified=True)


class LiteralCounts(unittest.TestCase):
    def test_exact_explicit_count_and_spelled_number_preserve_assessable_cohort(self):
        rows, _ = extract("Objective responses were seen in five of 43 assessable patients, including one complete response.")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["value"]["events"], rows[0]["value"]["total"]), (5,43))
        self.assertEqual(rows[0]["value"]["analysis_set"], "assessable")
        self.assertIsNone(rows[0]["value"]["benefit"])

    def test_subgroup_denominator_never_expands_to_enrolled_number(self):
        rows, _ = extract("Eighty-three patients received treatment. Complete hematologic responses were observed in 53 of 54 patients treated with daily doses of 300 mg or more.")
        self.assertEqual(rows[0]["value"]["total"],54)
        self.assertIn("300 mg or more",rows[0]["value"]["cohort_quote"])

    def test_minor_response_is_not_objective_response(self):
        rows, _ = extract("Tumor regressions occurred in 6 of 15 patients (2 partial and 4 minor responses).")
        self.assertEqual(rows[0]["value"]["endpoint"],"tumor regression")
        self.assertNotEqual(rows[0]["value"]["endpoint"],"ORR")

    def test_percentages_and_case_reports_do_not_invent_denominators(self):
        self.assertEqual(extract("Responses occurred in 75 percent of patients; 180 participants were randomized.")[0],[])
        self.assertEqual(extract("We identified 24 selected patients with valvular disease.")[0],[])

    def test_control_prior_pooled_and_invalid_counts_are_held(self):
        for text in ["Objective responses were seen in 5 of 10 patients in the placebo group.",
                     "In a previous study objective responses were seen in 5 of 10 patients.",
                     "In pooled studies objective responses were seen in 5 of 10 patients.",
                     "Objective responses were seen in 11 of 10 patients."]:
            with self.subTest(text=text):
                rows,held=extract(text);self.assertEqual(rows,[]);self.assertTrue(held)

    def test_background_and_methods_are_not_observed_results(self):
        for label in ("BACKGROUND","METHODS","CONCLUSIONS"):
            self.assertEqual(extract("Objective responses were seen in 5 of 10 patients.",label)[0],[])

    def test_no_intervention_proof(self):
        self.assertEqual(o.extract_counts([{"text":"Objective responses were seen in 5 of 10 patients.","locator":"x"}],product="Examplemab"),([],[]))

    def test_real_calculation_and_replay_bind_source_bytes(self):
        c=compiled();ev=admitted(c,xml(results="Objective responses were seen in 5 of 43 assessable patients receiving Examplemab."))
        out=p.attach_publications(card(c),ev,c)
        claims=out["clinical_intelligence"]["claims"]
        self.assertEqual(len(claims),1);self.assertEqual(claims[0]["value"]["total"],43)
        calcs=out["clinical_intelligence"]["calculations"]
        self.assertEqual(calcs[0]["operation"],"binary_single")
        self.assertTrue(p.verify_attached(out)["valid"])
        out["clinical_intelligence"]["claims"][0]["value"]["total"]=46
        self.assertFalse(p.verify_attached(out)["valid"])

    def test_percent_word_ratio(self):
        ev=admitted(body=xml(results="Progression-free survival with Examplemab versus placebo (hazard ratio 0.62; 95 percent confidence interval, 0.41 to 0.93)."))
        self.assertEqual(ev["accepted"][0]["observations"][0]["value"]["estimate"],.62)

    def test_comparison_in_methods_supports_literal_ratio_without_orientation(self):
        ev=admitted(body=xml(results="Examplemab reduced sustained progression of disability (hazard ratio 0.58; 95 percent confidence interval, 0.43 to 0.77)."))
        obs=ev["accepted"][0]["observations"][0]
        self.assertEqual(obs["value"]["estimate"],.58)
        self.assertFalse(obs["value"]["comparison"]["orientation_verified"])
        self.assertTrue(obs["extraction"]["comparison_methods"])

    def test_product_only_query_retains_own_source_cohort(self):
        ev=admitted(compiled(conditions=[]))
        self.assertEqual(len(ev["accepted"]),1)
        self.assertIsNone(ev["accepted"][0]["population"]["requested_indication"])

    def test_literal_methods_can_identify_generic_title_but_not_other_asset(self):
        good=admitted(body=xml(title="A randomized trial in Example disease"))
        self.assertEqual(len(good["accepted"]),1)
        self.assertIn("Abstract",good["events"][0]["source_product_name_evidence"]["locator"])
        bad=admitted(body=xml(title="Othermab in Example disease"))
        self.assertEqual(bad["accepted"],[])

    def test_unmatched_indication_still_blocks(self):
        self.assertEqual(admitted(compiled(conditions=["Other disease"]))["accepted"],[])

    def test_other_active_arm_and_ambiguous_multiarm_counts_do_not_transfer(self):
        for text in ['Objective responses were seen in 5 of 10 patients receiving Othermab.',
                     'Objective responses were seen in 5 of 10 patients.']:
            ev=admitted(body=xml(methods='Patients received Examplemab or Othermab in a randomized trial.',results=text))
            self.assertEqual(ev['accepted'][0]['observations'],[])
            out=p.attach_publications(card(),ev,compiled())
            self.assertEqual(out['clinical_intelligence']['claims'],[])
            self.assertEqual(out['clinical_intelligence']['calculations'],[])

    def test_prior_exposure_title_never_establishes_trial_intervention(self):
        ev=admitted(body=xml(title='Othermab after failure of Examplemab in Example disease',
            methods='Patients with Example disease received Othermab.',
            results='Objective responses were seen in 5 of 10 patients.'))
        self.assertEqual(ev['accepted'],[])

    def test_conditional_counts_and_ratio_are_not_actual_observations(self):
        for text in ['If objective responses were seen in 5 of 10 patients, the trial would be successful.',
                     'If progression-free survival with Examplemab versus placebo had a hazard ratio 0.62 (95 percent confidence interval, 0.41 to 0.93), the trial would be successful.']:
            ev=admitted(body=xml(results=text))
            self.assertEqual(ev['accepted'][0]['observations'],[])
            self.assertEqual(ev['accepted'][0]['held_observations'][0]['reason'],'conditional_or_modelled_value_not_observed')

    def test_future_capture_timestamp_is_rejected(self):
        s=snap();s['captured_at']='2099-01-01T00:00:00+00:00'
        with self.assertRaises(ValueError):p.extract_publications([s],compiled())

    def test_historical_source_name_survives_normalization_and_effect_attachment(self):
        from test_publication_evidence_runtime import query
        import decision_context
        import normalization_runtime
        import clinical_intelligence as ci
        c=compiled(products=['rituximab'])
        body=xml(title='IDEC-C2B8 in Example disease',
            methods='Patients with Example disease received IDEC-C2B8 alone.',
            results='Tumor regressions occurred in 6 of 15 patients (2 partial and 4 minor responses).')
        record=p.enrich_query_record(query(c),acquire=lambda ids:body)
        self.assertEqual(record['items'][0]['name'],'IDEC-C2B8')
        q=decision_context.query(record,c['retrieval']['end'])
        normalized=normalization_runtime.normalize_query_items(record['items'],c['retrieval']['end'],q)
        self.assertEqual(normalized['groups'][0]['name'],'IDEC-C2B8')
        original=card(c);original['name']=normalized['groups'][0]['name']
        original['clinical_intelligence']=ci._finish(ci._base(original['key'],c['retrieval']['end']),original)
        result=p.attach_publications(original,record['publication_evidence'],c)
        self.assertEqual(len(result['clinical_intelligence']['claims']),1)
        self.assertEqual(result['clinical_intelligence']['claims'][0]['value']['total'],15)
        self.assertTrue(p.verify_attached(result)['valid'])
        # A search alias alone still cannot transfer the effect to another card.
        renamed=card(c);renamed['name']='rituximab'
        renamed['clinical_intelligence']=ci._finish(ci._base(renamed['key'],c['retrieval']['end']),renamed)
        held=p.attach_publications(renamed,record['publication_evidence'],c)
        self.assertEqual(held['clinical_intelligence']['claims'],[])


class ReadingContext(unittest.TestCase):
    def test_case_report_is_visible_but_never_an_effect(self):
        s=snap(xml(pubtype="Case Reports"));c=compiled();parsed=p.extract_publications([s],c)
        self.assertEqual(parsed["accepted"],[])
        inventory=pc.build([s],c,parsed["accepted"])
        row=inventory["sources"][0]
        self.assertFalse(row["effect_admitted"])
        self.assertTrue(any("denominator" in x for x in row["limitations"]))
        self.assertEqual(inventory["scientific_effects_admitted_by_inventory"],0)

    def test_future_article_does_not_enter_reading_context(self):
        c=compiled(end="2011-12-31");inventory=pc.build([snap()],c)
        self.assertEqual(inventory["sources"],[])
        self.assertEqual(len(inventory["held"]),1)

    def test_missing_abstract_retains_title_and_unknowns(self):
        inventory=pc.build([snap(xml(pubtype="Letter",abstracts=False))],compiled())
        row=inventory["sources"][0];self.assertEqual(row["abstract"],"")
        self.assertTrue(any("unavailable" in x for x in row["limitations"]))

    def test_future_annotation_does_not_leak_into_reading_context(self):
        s=snap(xml(extra='<CommentsCorrectionsList><CommentsCorrections RefType="ExpressionOfConcernIn"><RefSource>Future trial failed SECRET</RefSource></CommentsCorrections></CommentsCorrectionsList>'))
        inventory=pc.build([s],compiled())
        self.assertNotIn("SECRET",str(inventory))
        self.assertTrue(inventory["sources"][0]["later_annotations_excluded"])


if __name__=="__main__":
    unittest.main()
