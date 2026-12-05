"""Synthetic attribution controls for full historical names and INN substrings."""
import unittest

import clinical_intelligence as ci
import publication_evidence_runtime as p
import publication_observations as o
from test_publication_evidence_runtime import xml,compiled,admitted,card


class PublicationAliasSpans(unittest.TestCase):
    def test_full_controlled_alias_does_not_create_second_intervention(self):
        self.assertEqual(o.foreign_products('trastuzumab','Patients received rhuMAb HER2 alone.'),[])
        self.assertEqual(o.foreign_products('trastuzumab','Patients received rhuMAbHER2 alone.'),[])

    def test_bare_or_incomplete_fragment_is_not_a_global_alias(self):
        for text in ('Patients received rhuMAb alone.','Patients received rhuMAb CD20.',
                     'Patients received rhuMAb HER2x.','Patients received rhuMAb HER2 and rhuMAb CD20.'):
            with self.subTest(text=text):
                self.assertIn('rhuMAb',o.foreign_products('trastuzumab',text))

    def test_other_complete_product_and_adc_remain_foreign(self):
        self.assertIn('IDEC-C2B8',o.foreign_products('trastuzumab','Patients received IDEC-C2B8.'))
        self.assertIn('trastuzumab emtansine',o.foreign_products('trastuzumab','Patients received trastuzumab emtansine.'))

    def test_combination_keeps_other_arm_name(self):
        self.assertEqual(o.foreign_products('trastuzumab','Patients received rhuMAb HER2 plus Othermab.'),['Othermab'])
        self.assertEqual(o.foreign_products('trastuzumab','Patients received rhuMAb HER2 plus pertuzumab.'),['pertuzumab'])

    def test_literal_five_of_43_is_actually_calculated_and_source_replayed(self):
        c=compiled(products=['trastuzumab'])
        e=admitted(c,xml(title='rhuMAb HER2 in Example disease',
            methods='Patients with Example disease received rhuMAb HER2 alone.',
            results='Objective responses were seen in five of 43 assessable patients.'))
        a=card(c);a['name']='rhuMAb HER2'
        a['clinical_intelligence']=ci._finish(ci._base(a['key'],c['retrieval']['end']),a)
        out=p.attach_publications(a,e,c)
        claims=out['clinical_intelligence']['claims'];calcs=out['clinical_intelligence']['calculations']
        self.assertEqual([(v['value']['events'],v['value']['total']) for v in claims],[(5,43)])
        self.assertEqual([(v['operation'],v['status'],v['result']['status']) for v in calcs],[('binary_single','calculated','calculated')])
        self.assertAlmostEqual(calcs[0]['result']['estimates']['proportion']['value'],5/43)
        self.assertTrue(p.verify_attached(out)['valid'])

    def test_combination_other_or_ambiguous_product_does_not_gain_count(self):
        for treatment in ('rhuMAb HER2 plus Othermab','trastuzumab emtansine','rhuMAb alone'):
            with self.subTest(treatment=treatment):
                c=compiled(products=['trastuzumab'])
                e=admitted(c,xml(title='rhuMAb HER2 in Example disease',
                    methods='Patients with Example disease received '+treatment+'.',
                    results='Objective responses were seen in five of 43 assessable patients receiving '+treatment+'.'))
                self.assertEqual(e['accepted'][0]['observations'],[])
                self.assertTrue(e['accepted'][0]['held_observations'])

    def test_naked_name_inside_adc_never_proves_requested_intervention(self):
        for title,methods in (
                ('Trastuzumab emtansine in Example disease','Patients with Example disease received trastuzumab emtansine or placebo.'),
                ('A trial in Example disease','Patients with Example disease received trastuzumab emtansine or placebo.'),
                ('Trastuzumab emtansine in Example disease','Patients with Example disease received trastuzumab or placebo.')):
            with self.subTest(title=title,methods=methods):
                c=compiled(products=['trastuzumab'])
                evidence=admitted(c,xml(title=title,methods=methods,
                    results='Progression-free survival with trastuzumab emtansine versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.'))
                self.assertEqual(evidence['accepted'],[])
                a=card(c);a['name']='Trastuzumab'
                a['clinical_intelligence']=ci._finish(ci._base(a['key'],c['retrieval']['end']),a)
                out=p.attach_publications(a,evidence,c)
                self.assertEqual(out['clinical_intelligence']['claims'],[])
                self.assertEqual(out['clinical_intelligence']['calculations'],[])

    def test_previous_bare_mention_cannot_reassign_adc_ratio(self):
        c=compiled(products=['trastuzumab'])
        evidence=admitted(c,xml(title='Trastuzumab in Example disease',
            methods='Patients with Example disease received trastuzumab or placebo.',
            results='Trastuzumab was discussed. Progression-free survival with trastuzumab emtansine versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.'))
        self.assertEqual(len(evidence['accepted']),1)
        self.assertEqual(evidence['accepted'][0]['observations'],[])
        self.assertTrue(evidence['accepted'][0]['held_observations'])

    def test_full_adc_target_retains_its_own_source_ratio(self):
        c=compiled(products=['trastuzumab emtansine'])
        evidence=admitted(c,xml(title='Trastuzumab emtansine in Example disease',
            methods='Patients with Example disease received trastuzumab emtansine or placebo.',
            results='Progression-free survival with trastuzumab emtansine versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.'))
        self.assertEqual(len(evidence['accepted']),1)
        self.assertEqual(evidence['accepted'][0]['record']['name'],'Trastuzumab emtansine')
        a=card(c);a['name']='Trastuzumab emtansine'
        a['clinical_intelligence']=ci._finish(ci._base(a['key'],c['retrieval']['end']),a)
        out=p.attach_publications(a,evidence,c)
        self.assertEqual(len(out['clinical_intelligence']['claims']),1)
        self.assertEqual(out['clinical_intelligence']['calculations'][0]['status'],'calculated')
        self.assertTrue(p.verify_attached(out)['valid'])


if __name__=='__main__':unittest.main()
