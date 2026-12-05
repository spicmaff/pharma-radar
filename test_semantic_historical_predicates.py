"""Synthetic source-scope regressions, not trial results or forecast evidence.

These tests call the real compiler and full verify_record_scope. They assert
literal cohort eligibility without granting identity or effect admission.
"""
import socket
import unittest
from unittest.mock import patch

import semantic_query as sq
from semantic_predicates import verify_record_scope


def publication(product, title, methods, background=''):
    sections=[]
    if background:
        sections.append(dict(label='BACKGROUND',nlm_category='BACKGROUND',text=background))
    sections.append(dict(label='METHODS',nlm_category='METHODS',text=methods))
    return dict(name=product,product_names=[product],event='publication',date='2000-01-01',
                source_publication_date='2000-01-01',source_has_results=True,countries=[],nct='',
                source_title=title,source_abstract=' '.join(s['text'] for s in sections),
                source_abstract_sections=sections)


class HistoricalPredicateRepairTests(unittest.TestCase):

    def test_current_bispecific_intervention_rejects_prior_negative_and_nonspecific_mentions(self):
        question = "Найди исследования: биспецифические антитела; страна проведения — Италия."
        compiled = sq.compile_query(question, today="2026-12-04", use_model=False)
        def verdict(title, **extra):
            record = dict(event="trial_first", source_title=title, date="2026-11-25", countries=["IT"])
            return verify_record_scope(dict(record, **extra), compiled)
        for title in ("Study of a monoclonal antibody", "Trial excludes bispecific antibodies",
                      "Monoclonal antibody treatment after prior bispecific antibody therapy",
                      "Investigation in bispecific antibody-naive patients",
                      "Trial in patients without prior bispecific antibodies",
                      "Исследование у пациентов, ранее получавших биспецифические антитела"):
            with self.subTest(title=title):
                self.assertFalse(verdict(title)["passed"])
        decision = verdict("New treatment", source_intervention_records=[
            {"name": "Investigational product", "description": "A bispecific antibody."}])
        self.assertTrue(decision["passed"])
        proof = next(c["source_evidence"] for c in decision["checks"] if c["kind"]=="modality")
        self.assertEqual(proof["source_locator"], "source_intervention_records[0].description")
        self.assertTrue(verdict("Patients with prior systemic therapy were then assigned to bispecific antibodies")["passed"])
        self.assertFalse(verdict("Study of chemotherapy", source_keywords=["bispecific antibodies"])["passed"])

    def setUp(self):
        self.net=patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden'))
        self.net.start();self.addCleanup(self.net.stop)

    def compile(self, question):
        compiled=sq.compile_query(question,today='2006-03-07',use_model=False)
        self.assertEqual(compiled['status'],'admitted',compiled['unresolved'])
        self.assertTrue(sq.validate(compiled)['valid'])
        return compiled

    def verify(self, record, compiled, kind, value, expected):
        proof=verify_record_scope(record,compiled)
        qualifier=next(c for c in proof['checks'] if c['kind']==kind and c['value']==value)
        self.assertEqual(qualifier['passed'],expected,qualifier)
        self.assertEqual(proof['passed'],expected,proof)
        self.assertFalse(proof['identity_assertion'])
        self.assertFalse(proof['clinical_effect_admission'])
        if expected:
            self.assertTrue(qualifier['evidence'])
            for row in qualifier['evidence']:
                self.assertTrue(row['source_locator'])
                self.assertTrue(row['source_quote'])
                self.assertFalse(row['negative'])
        return proof

    def test_literal_her2_overexpressing_title_is_cohort_predicate(self):
        c=self.compile('Найди trastuzumab при HER2-положительном раке молочной железы.')
        for phrase in ('HER2/neu-overexpressing metastatic breast cancer',
                       'HER2-overexpressing breast cancer'):
            with self.subTest(phrase=phrase):
                r=publication('trastuzumab','Trastuzumab for '+phrase,
                              'We enrolled patients with breast cancer and administered trastuzumab.')
                self.verify(r,c,'biomarker','HER2_positive',True)

    def test_her2_overexpressed_in_current_methods_is_cohort_predicate(self):
        c=self.compile('Найди trastuzumab при HER2-положительном раке молочной железы.')
        r=publication('trastuzumab','Trastuzumab in breast cancer',
                      'We enrolled patients with breast carcinomas that overexpressed HER2 and administered trastuzumab.')
        self.verify(r,c,'biomarker','HER2_positive',True)

    def test_negated_or_low_her2_expression_does_not_satisfy_positive(self):
        c=self.compile('Найди trastuzumab при HER2-положительном раке молочной железы.')
        for phrase in ('HER2 was not overexpressed', 'carcinomas did not overexpress HER2',
                       'non-HER2-overexpressing breast cancer', 'HER2-low breast cancer',
                       'HER2-negative breast cancer'):
            with self.subTest(phrase=phrase):
                r=publication('trastuzumab','Trastuzumab in breast cancer',
                              'We enrolled patients with breast cancer; '+phrase+'. Patients received trastuzumab.')
                self.verify(r,c,'biomarker','HER2_positive',False)

    def test_her2_prior_background_cannot_supply_current_cohort(self):
        c=self.compile('Найди trastuzumab при HER2-положительном раке молочной железы.')
        r=publication('trastuzumab','Trastuzumab in breast cancer',
                      'We enrolled patients with breast cancer and administered trastuzumab.',
                      'Earlier trials enrolled patients with carcinomas that overexpressed HER2.')
        self.verify(r,c,'biomarker','HER2_positive',False)
        r['source_abstract_sections'][1]['text']+=' Previous studies enrolled patients with HER2/neu-overexpressing breast cancer.'
        self.verify(r,c,'biomarker','HER2_positive',False)

    def test_her2_control_only_property_does_not_transfer(self):
        c=self.compile('Найди trastuzumab при HER2-положительном раке молочной железы.')
        r=publication('trastuzumab','Trastuzumab in breast cancer',
                      'The control arm enrolled patients with HER2/neu-overexpressing breast cancer. Patients received trastuzumab in the treatment arm.')
        self.verify(r,c,'biomarker','HER2_positive',False)

    def test_transfected_cells_do_not_define_patient_her2_cohort(self):
        c=self.compile('Найди trastuzumab при HER2-положительном раке молочной железы.')
        r=publication('trastuzumab','Trastuzumab in breast cancer',
                      'We enrolled patients with breast cancer and administered trastuzumab. Transfected cells that overexpressed HER2 were used for assay calibration.')
        self.verify(r,c,'biomarker','HER2_positive',False)

    def test_relapsing_ms_is_recurrent_course(self):
        c=self.compile('Найди natalizumab при рецидивирующем рассеянном склерозе.')
        r=publication('natalizumab','Natalizumab for relapsing multiple sclerosis',
                      'We enrolled patients with relapsing multiple sclerosis and administered natalizumab.')
        self.verify(r,c,'disease_course','recurrent',True)

    def test_progressive_or_nonrelapsing_ms_does_not_satisfy_recurrent(self):
        c=self.compile('Найди natalizumab при рецидивирующем рассеянном склерозе.')
        for phrase in ('primary progressive multiple sclerosis', 'non-relapsing multiple sclerosis',
                       'nonrelapsing multiple sclerosis', 'not relapsing multiple sclerosis'):
            with self.subTest(phrase=phrase):
                r=publication('natalizumab','Natalizumab in multiple sclerosis',
                              'We enrolled patients with '+phrase+' and administered natalizumab.')
                self.verify(r,c,'disease_course','recurrent',False)

    def test_relapsing_ms_background_is_not_current_cohort(self):
        c=self.compile('Найди natalizumab при рецидивирующем рассеянном склерозе.')
        r=publication('natalizumab','Natalizumab in multiple sclerosis',
                      'We enrolled patients with primary progressive multiple sclerosis and administered natalizumab.',
                      'Earlier trials enrolled patients with relapsing multiple sclerosis.')
        self.verify(r,c,'disease_course','recurrent',False)

    def test_explicit_interferon_failure_in_current_cohort(self):
        c=self.compile('Найди imatinib после неудачи интерферона.')
        for phrase in ('in whom treatment with interferon alfa had failed',
                       'in whom treatment with interferon-alpha had failed'):
            with self.subTest(phrase=phrase):
                r=publication('imatinib','Imatinib in leukemia',
                              'We enrolled patients with leukemia '+phrase+'. Patients received imatinib.')
                self.verify(r,c,'previous_therapy','interferon_failure',True)

    def test_no_interferon_failure_is_not_failed_prior_therapy(self):
        c=self.compile('Найди imatinib после неудачи интерферона.')
        for phrase in ('in whom treatment with interferon alfa had not failed',
                       'in whom treatment with interferon alfa had never failed',
                       'who had received interferon alfa',
                       'who were intolerant of interferon alfa'):
            with self.subTest(phrase=phrase):
                r=publication('imatinib','Imatinib in leukemia',
                              'We enrolled patients with leukemia '+phrase+'. Patients received imatinib.')
                self.verify(r,c,'previous_therapy','interferon_failure',False)

    def test_interferon_failure_in_prior_study_cannot_transfer(self):
        c=self.compile('Найди imatinib после неудачи интерферона.')
        r=publication('imatinib','Imatinib in leukemia',
                      'We enrolled previously untreated patients with leukemia and administered imatinib.',
                      'Previous studies enrolled patients in whom treatment with interferon alfa had failed.')
        self.verify(r,c,'previous_therapy','interferon_failure',False)

    def test_interferon_failure_control_only_does_not_transfer(self):
        c=self.compile('Найди imatinib после неудачи интерферона.')
        r=publication('imatinib','Imatinib in leukemia',
                      'The control arm included patients in whom treatment with interferon alfa had failed. Patients received imatinib in the treatment arm.')
        self.verify(r,c,'previous_therapy','interferon_failure',False)


if __name__=='__main__':
    unittest.main()
