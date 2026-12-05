"""Independent regression examples for operator conservation, not benchmark gold."""
import socket
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import semantic_query
from semantic_enforcement import record_verdict


class OperatorConservationRepairTests(unittest.TestCase):
    def setUp(self):
        def forbidden(*args, **kwargs):
            raise AssertionError('Network forbidden in semantic operator regression')
        self.network = patch.object(socket.socket, 'connect', forbidden)
        self.network.start()
        self.addCleanup(self.network.stop)

    def compile(self, question):
        value = semantic_query.compile_query(question, today='2026-12-04', use_model=False)
        self.assertTrue(semantic_query.validate(value)['valid'])
        self.assertEqual(value['model_usage']['qwen']['calls'], 0)
        self.assertEqual(value['model_usage']['e5']['calls'], 0)
        return value

    @staticmethod
    def record(name='Olaparib', **updates):
        result = dict(name=name, date='2025-06-01', countries=['US'], phase='PHASE2',
                      event='trial_update', source_intervention_records=[dict(name=name, description='Study intervention')])
        result.update(updates)
        return result

    def test_unimplemented_disjunction_stops_before_query(self):
        for question in (
            'Find clinical trials of PARP inhibitors or PD-1 inhibitors in United States during 2025.',
            'Найди клинические исследования ингибиторов PARP или ингибиторов PD-1 в США за 2025 год.',
            'Find clinical trials of olaparib or statins in United States during 2025.',
            'Find clinical trials of olaparib or niraparib and statins in United States during 2025.',
        ):
            with self.subTest(question=question):
                value = self.compile(question)
                self.assertNotEqual(value['status'], 'admitted')
                self.assertTrue(any('boolean' in r['reason'] for r in value['unresolved']))

    def test_flat_modality_disjunction_uses_existing_union(self):
        for question in (
            'Find clinical trials of CAR-T or ADC in United States during 2025.',
            'Найди клинические исследования CAR-T или ADC в США за 2025 год.',
        ):
            with self.subTest(question=question):
                value = self.compile(question)
                self.assertEqual(value['status'], 'admitted', value['unresolved'])
                self.assertIn(' OR ', value['retrieval']['text'])
                self.assertNotIn(' AND ', value['retrieval']['text'])
                for name in ('CAR-T cells', 'antibody-drug conjugate'):
                    verdict = record_verdict(self.record(name), value)
                    self.assertTrue(verdict['passed'], verdict)

    def test_flat_product_disjunction_uses_existing_union(self):
        for question in (
            'Find clinical trials of olaparib or niraparib in United States during 2025.',
            'Найди клинические исследования olaparib или niraparib в США за 2025 год.',
        ):
            with self.subTest(question=question):
                value = self.compile(question)
                self.assertEqual(value['status'], 'admitted', value['unresolved'])
                self.assertEqual(value['retrieval']['product_logic'], 'any')
                self.assertIn(' OR ', value['retrieval']['text'])
                for name in ('Olaparib', 'Niraparib'):
                    self.assertTrue(record_verdict(self.record(name), value)['passed'])

    def test_supported_native_unions_survive(self):
        for question in (
            'Find clinical trials of olaparib in United States or Japan during 2025.',
            'Find clinical trials of olaparib phase II or III in United States during 2025.',
        ):
            with self.subTest(question=question):
                value = self.compile(question)
                self.assertEqual(value['status'], 'admitted', value['unresolved'])
                self.assertTrue(record_verdict(self.record(), value)['passed'])

    def test_negative_words_are_not_positive_selectors(self):
        for ending in ('with no statins', 'without statins', 'excluding statins', 'except statins', 'без статинов', 'не статины'):
            with self.subTest(ending=ending):
                value = self.compile('Find clinical trials of olaparib in United States during 2025 '+ending+'.')
                self.assertEqual(value['status'], 'admitted', value['unresolved'])
                self.assertNotIn('Statins', value['retrieval']['classes'])
                self.assertIn('Statins', [e['value'] for e in value['retrieval']['exclusions']])

    def test_ambiguous_operator_composition_blocks(self):
        for question in (
            'Find clinical trials of not only olaparib in United States during 2025.',
            'Найди клинические исследования не только olaparib в США за 2025 год.',
            'Find clinical trials of olaparib without (statins or PARP inhibitors) in United States during 2025.',
            'Find clinical trials of CAR-T and ADC in United States during 2025.',
        ):
            with self.subTest(question=question):
                value = self.compile(question)
                self.assertNotEqual(value['status'], 'admitted')
                self.assertTrue(any('boolean' in r['reason'] or 'negation' in r['reason'] for r in value['unresolved']))

    def test_missing_class_evidence_is_unknown_under_negation(self):
        value = self.compile('Find clinical trials of olaparib in United States during 2025 excluding statins.')
        verdict = record_verdict(self.record(), value)
        exclusion = next(c for c in verdict['checks'] if c['kind'] == 'exclude_pharmacological_class')
        self.assertFalse(verdict['passed'])
        self.assertFalse(exclusion['passed'])
        self.assertEqual(exclusion['status'], 'unknown')
        self.assertEqual(exclusion['source_verification']['status'], 'unavailable')

    def test_positive_class_proof_rejects_excluded_class(self):
        value = self.compile('Find clinical trials of olaparib in United States during 2025 excluding statins.')
        proof = dict(passed=True, status='verified', proofs=[dict(basis='source_reference')])
        with patch('semantic_source_verification.verify_source_concept', return_value=proof):
            verdict = record_verdict(self.record(), value)
        exclusion = next(c for c in verdict['checks'] if c['kind'] == 'exclude_pharmacological_class')
        self.assertFalse(verdict['passed'])
        self.assertEqual(exclusion['status'], 'rejected')
        self.assertEqual(exclusion['source_verification'], proof)

    def test_missing_structured_exclusion_field_is_unknown(self):
        for ending, updates, kind in (
            ('excluding phase III', dict(phase=''), 'exclude_phase'),
            ('excluding phase III', dict(phase='unknown'), 'exclude_phase'),
            ('excluding Japan', dict(countries=[]), 'exclude_country'),
            ('without trastuzumab', {}, 'exclude_product'),
            ('without CAR-T', {}, 'exclude_modality'),
        ):
            with self.subTest(ending=ending):
                value = self.compile('Find clinical trials of olaparib in United States during 2025 '+ending+'.')
                verdict = record_verdict(self.record(**updates), value)
                exclusion = next(c for c in verdict['checks'] if c['kind'] == kind)
                self.assertFalse(exclusion['passed'])
                self.assertEqual(exclusion['status'], 'unknown')

    def test_explicit_negative_union_preserves_both_exclusions(self):
        value=self.compile('Find clinical trials of olaparib in United States during 2025 without statins or antibodies.')
        self.assertEqual(value['status'],'admitted',value['unresolved'])
        self.assertEqual({e['kind'] for e in value['retrieval']['exclusions']},{'pharmacological_class','modality'})

    def test_known_disjoint_primary_product_can_prove_modality_exclusion(self):
        value=self.compile('Find CAR-T approvals in United States during 2025 excluding antibodies.')
        verdict=record_verdict(self.record('CAR-T cells',event='regulatory'),value)
        exclusion=next(c for c in verdict['checks'] if c['kind']=='exclude_modality')
        self.assertTrue(exclusion['passed'],exclusion)
        self.assertEqual(exclusion['status'],'verified')
        self.assertIn('car_t',exclusion['disjoint_modality_proof']['positive_modalities'])

    def test_followup_cannot_erase_an_unresolved_boolean_scope(self):
        parent=self.compile('Find clinical trials of PARP inhibitors or PD-1 inhibitors in United States during 2025.')
        value=semantic_query.compile_query('during 2024',today='2026-12-04',previous=parent,use_model=False)
        self.assertNotEqual(value['status'],'admitted')
        self.assertTrue(any(r['reason']=='inherited_boolean_scope_requires_explicit_subject_replacement' for r in value['unresolved']))
        replacement=semantic_query.compile_query('Find clinical trials of PARP inhibitors in United States during 2024.',today='2026-12-04',previous=parent,use_model=False)
        self.assertEqual(replacement['status'],'admitted',replacement['unresolved'])

    def test_unsupported_boolean_does_not_create_retrieval_transport(self):
        import integration_research
        value=self.compile('Find clinical trials of PARP inhibitors or PD-1 inhibitors in United States during 2025.')
        with tempfile.TemporaryDirectory(prefix='semantic-operator-') as directory:
            with patch('integration_research.HttpTransport',side_effect=AssertionError('Transport must not start')):
                result=integration_research.enrich_query(dict(semantic_query=value,question=value['question'],speed='fast',as_of=value['as_of'],params=semantic_query.legacy_params(value)),directory=Path(directory),network=False)
        self.assertEqual(result['integration_research']['status'],'blocked_scope')
        self.assertEqual(result['integration_research']['network_requests'],0)
        self.assertEqual(result['integration_research']['model_calls'],0)

    def test_modality_union_survives_two_followup_windows(self):
        value=self.compile('Find clinical trials of CAR-T or ADC in United States during 2025.')
        for question in ('during 2024','during 2023'):
            value=semantic_query.compile_query(question,today='2026-12-04',previous=value,use_model=False)
            self.assertEqual(value['status'],'admitted',value['unresolved'])
            self.assertIn(' OR ',value['retrieval']['text'])
            self.assertNotIn(' AND ',value['retrieval']['text'])
            self.assertTrue(record_verdict(self.record('CAR-T cells',date=value['retrieval']['start']),value)['passed'])

    def test_negative_phase_union_is_a_known_set_predicate(self):
        value=self.compile('Find clinical trials of olaparib in United States during 2025 excluding phase II or III.')
        self.assertEqual(value['status'],'admitted',value['unresolved'])
        self.assertFalse(record_verdict(self.record(phase='PHASE2'),value)['passed'])
        self.assertTrue(record_verdict(self.record(phase='PHASE1'),value)['passed'])

    def test_curated_abbreviation_is_not_attributed_to_mesh(self):
        import semantic_lexicon as lex
        row=next(r for r in lex.catalog() if r['label']=='Prostate Cancer')
        self.assertIn('MESH:D011471',row['ontology_ids'])
        self.assertEqual(row['alias_provenance']['РПЖ']['mapping_basis'],'curated_mapping')
        self.assertEqual(row['alias_provenance']['РПЖ']['ontology_ids'],[])
        self.assertNotEqual(row['mapping_basis'],'exact_pinned_mesh_entry')
        self.assertEqual(lex.alias_mapping_basis(row,'Prostatic Neoplasms'),'exact_pinned_mesh_entry')
        self.assertEqual(lex.alias_mapping_basis(row,'рак простаты'),'curated_mapping')

    def test_ambiguous_abbreviation_requires_full_disease_name(self):
        for question in ('Покажи исследования РПЖ в США за 2025 год.','Найди исследования по РПЖ.'):
            value=self.compile(question)
            self.assertEqual(value['question'],question)
            self.assertNotEqual(value['status'],'admitted')
            self.assertTrue(any(r['reason']=='ambiguous_abbreviation_requires_full_disease_name' for r in value['unresolved']))
            self.assertEqual(value['retrieval']['conditions'],[])
            self.assertIn('предстательной',' '.join(value['clarification']))
            self.assertIn('поджелудочной',' '.join(value['clarification']))

    def test_explicit_abbreviation_expansion_keeps_correct_localization(self):
        for full,canonical in (('рак поджелудочной железы','Pancreatic Cancer'),('рак предстательной железы','Prostate Cancer')):
            value=self.compile('Найди клинические исследования РПЖ ('+full+') в США за 2025 год.')
            self.assertEqual(value['status'],'admitted',value['unresolved'])
            self.assertEqual(value['retrieval']['conditions'],[canonical])
            abbreviation=next(e for e in value['entities'] if e['term']=='РПЖ')
            self.assertEqual(abbreviation['mapping_basis'],'explicit_query_expansion_not_ontology_alias')

    def test_abbreviation_clarification_persists_until_subject_is_replaced(self):
        value=self.compile('Покажи исследования РПЖ в США за 2025 год.')
        followup=semantic_query.compile_query('during 2024',today='2026-12-04',previous=value,use_model=False)
        self.assertNotEqual(followup['status'],'admitted')
        self.assertTrue(any('ambiguous_abbreviation' in r['reason'] for r in followup['unresolved']))
        replacement=semantic_query.compile_query('Найди исследования рака простаты.',today='2026-12-04',previous=followup,use_model=False)
        self.assertEqual(replacement['status'],'admitted',replacement['unresolved'])
        self.assertEqual(replacement['retrieval']['conditions'],['Prostate Cancer'])

    def test_negated_own_modality_cannot_supply_a_disjoint_exclusion_proof(self):
        value=self.compile('Find approvals of VX-101 in United States during 2025 excluding antibodies.')
        for description in ('This is not a cell therapy.','Это не клеточная терапия.'):
            record=self.record('VX-101',event='regulatory',source_intervention_records=[dict(name='VX-101',description=description)])
            verdict=record_verdict(record,value)
            exclusion=next(c for c in verdict['checks'] if c['kind']=='exclude_modality')
            self.assertFalse(verdict['passed'],verdict)
            self.assertFalse(exclusion['passed'])
            self.assertEqual(exclusion['status'],'unknown')
            self.assertNotIn('disjoint_modality_proof',exclusion)


if __name__ == '__main__':
    unittest.main()
