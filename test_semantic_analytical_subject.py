"""Synthetic query-scope tests. No identity, trial result or forecast is asserted."""
import socket
import unittest
from unittest.mock import patch
import semantic_query as sq


class AnalyticalSubjectTests(unittest.TestCase):
    def setUp(self):
        block=patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden'))
        block.start();self.addCleanup(block.stop)

    def compile(self,q):
        c=sq.compile_query(q,today='2026-12-04',use_model=False)
        self.assertTrue(sq.validate(c)['valid'])
        self.assertEqual(c['question'],q)
        return c

    def test_product_in_research_object_is_not_erased_by_analytical_sentence(self):
        q='Разбери исследование NCT03318523 при болезни Паркинсона. Проверь результаты и причину прекращения исследования cinpanemab.'
        c=self.compile(q)
        self.assertEqual(c['status'],'admitted',c['unresolved'])
        self.assertEqual(c['retrieval']['identifiers'],['NCT03318523'])
        self.assertEqual(c['retrieval']['products'],['cinpanemab'])
        product=next(x for x in c['constraints'] if x['kind']=='product')
        self.assertEqual(q[product['source']['start']:product['source']['end']],'cinpanemab')
        self.assertTrue(any(r['role']=='primary' and r['canonical']=='cinpanemab' for r in c['analysis']['asset_roles']))
        self.assertFalse(c['provenance']['identity_decision'])

    def test_same_rule_supports_other_literal_asset_without_dictionary_result(self):
        c=self.compile('Find trial NCT12345678. Evaluate safety of examplimab.')
        self.assertEqual(c['status'],'admitted',c['unresolved'])
        self.assertEqual(c['retrieval']['products'],['examplimab'])

    def test_unique_subject_can_bind_to_explicit_dossier(self):
        c=self.compile('Подготовьте досье при раке молочной железы. Оцените эффективность olaparib.')
        self.assertEqual(c['status'],'admitted',c['unresolved'])
        self.assertEqual(c['retrieval']['products'],['olaparib'])

    def test_prior_therapy_is_not_promoted_to_primary(self):
        c=self.compile('Разбери NCT12345678 при меланоме. Отделите предшествующий ipilimumab.')
        self.assertEqual(c['retrieval']['products'],[])
        self.assertTrue(any(r['role']=='prior_therapy' for r in c['analysis']['asset_roles']))

    def test_comparators_are_not_primary_trial_subjects(self):
        c=self.compile('Разбери NCT12345678 при меланоме. Сопоставьте результаты pembrolizumab и nivolumab.')
        self.assertEqual(c['retrieval']['products'],[])
        self.assertFalse(any(r['role']=='primary' for r in c['analysis']['asset_roles']))

    def test_explicit_context_is_not_promoted(self):
        for ending in ('для контекста','в качестве контекста','as context'):
            c=self.compile('Разбери NCT12345678. Оцените результаты olaparib '+ending+'.')
            self.assertEqual(c['retrieval']['products'],[])
            self.assertFalse(any(r['role']=='primary' for r in c['analysis']['asset_roles']))

    def test_multiple_possible_analytical_subjects_require_binding(self):
        for ending in ('Проверь результаты исследования cinpanemab и prasinezumab.',
                       'Проверь результаты cinpanemab. Оцените эффективность prasinezumab.'):
            c=self.compile('Разбери NCT12345678. '+ending)
            self.assertEqual(c['status'],'needs_clarification')
            self.assertTrue(any(r['reason']=='multiple_analytical_product_subjects_require_binding' for r in c['unresolved']))

    def test_two_trials_do_not_impute_product_binding(self):
        c=self.compile('Разбери NCT12345678 и NCT12345679. Проверь результаты cinpanemab.')
        self.assertEqual(c['status'],'needs_clarification')
        self.assertTrue(any('binding' in r['reason'] for r in c['unresolved']))

    def test_unbound_subject_does_not_create_broadened_discovery(self):
        c=self.compile('Найди исследования рака молочной железы. Оцените эффективность olaparib.')
        self.assertEqual(c['status'],'needs_clarification')
        self.assertTrue(any(r['reason']=='analytical_product_subject_requires_trial_or_dossier_binding' for r in c['unresolved']))

    def test_existing_named_primary_stays_primary(self):
        c=self.compile('Разбери olaparib при раке яичников. Сопоставьте результаты niraparib.')
        self.assertEqual(c['retrieval']['products'],['olaparib'])
        self.assertTrue(any(r['role']=='comparator' and r['canonical']=='niraparib' for r in c['analysis']['asset_roles']))

    def test_repeated_same_subject_is_not_multiple_drugs(self):
        c=self.compile('Разбери NCT12345678. Проверь результаты cinpanemab. Оцените безопасность cinpanemab.')
        self.assertEqual(c['status'],'admitted',c['unresolved'])
        self.assertEqual(c['retrieval']['products'],['cinpanemab'])
        self.assertEqual(len([r for r in c['analysis']['asset_roles'] if r['role']=='primary']),2)


if __name__=='__main__':unittest.main()
