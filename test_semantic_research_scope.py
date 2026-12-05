"""Independent compiler regressions; synthetic questions, never clinical results.

No benchmark outcome labels, forecast scores, model or network are used.  Names
exercise public alias provenance; altered scope and dates exercise invariants.
"""
import socket
import unittest
from unittest.mock import patch

import semantic_query as sq
import semantic_lexicon as lex


class ResearchScopeRepairTests(unittest.TestCase):
    def setUp(self):
        self.net = patch.object(socket.socket, 'connect', side_effect=AssertionError('network forbidden'))
        self.net.start()
        self.addCleanup(self.net.stop)

    def compile(self, q, cutoff='2006-03-07', **kwargs):
        value = sq.compile_query(q, today=cutoff, use_model=False, **kwargs)
        self.assertTrue(sq.validate(value)['valid'])
        self.assertEqual(value['question'], q)
        self.assertEqual(value['model_usage']['qwen']['calls'], 0)
        self.assertEqual(value['model_usage']['e5']['calls'], 0)
        for item in value['constraints']:
            span = item['source']
            self.assertEqual(q[span['start']:span['end']], span['text'])
        return value

    def test_russian_day_cutoff_is_not_a_calendar_month(self):
        value = self.compile('По состоянию на 7 марта 2006 оцените olaparib.', as_of_explicit=True)
        self.assertEqual(value['status'], 'admitted', value['unresolved'])
        self.assertEqual(value['as_of'], '2006-03-07')
        self.assertEqual((value['retrieval']['start'], value['retrieval']['end']), ('1900-01-01', '2006-03-07'))

    def test_cutoff_variants_keep_same_window(self):
        for prefix in ('На 7 марта 2006 года', 'По данным, доступным к 7 марта 2006 года,',
                       'По данным, опубликованным не позднее 7 марта 2006 года,', 'As of March 7, 2006'):
            with self.subTest(prefix=prefix):
                value = self.compile(prefix + ' оцените olaparib.', as_of_explicit=True)
                self.assertEqual(value['status'], 'admitted', value['unresolved'])
                self.assertEqual((value['retrieval']['start'], value['retrieval']['end']), ('1900-01-01', '2006-03-07'))

    def test_cutoff_and_event_window_have_separate_source_spans(self):
        value = self.compile('На 7 марта 2006 года найди olaparib с 1 января 2005 по 31 декабря 2005.', as_of_explicit=True)
        self.assertEqual(value['status'], 'admitted', value['unresolved'])
        self.assertEqual((value['retrieval']['start'], value['retrieval']['end']), ('2005-01-01', '2005-12-31'))
        self.assertTrue(any(c['kind'] == 'knowledge_cutoff' for c in value['constraints']))
        self.assertTrue(any(c['kind'] == 'period' for c in value['constraints']))

    def test_upper_bound_is_available_history_not_thirty_days(self):
        for ending in ('до 2006-03-07', 'through 2006-03-07', 'не позднее 7 марта 2006'):
            with self.subTest(ending=ending):
                value = self.compile('Найди olaparib ' + ending + '.')
                self.assertEqual(value['retrieval']['start'], '1900-01-01')
                self.assertEqual(value['retrieval']['end'], '2006-03-07')

    def test_english_before_is_exclusive(self):
        value = self.compile('Find olaparib before 2006-03-07.')
        self.assertEqual(value['retrieval']['end'], '2006-03-06')

    def test_invalid_future_conflicting_and_partial_cutoffs_block(self):
        for q in ('На 31 февраля 2006 оцените olaparib.', 'На 8 марта 2006 оцените olaparib.',
                  'На 6 марта 2006 оцените olaparib.', 'По состоянию на март 2006 оцените olaparib.',
                  'На 7 марта 2006 и по состоянию на 6 марта 2006 оцените olaparib.'):
            with self.subTest(q=q):
                value = self.compile(q, as_of_explicit=True)
                self.assertNotEqual(value['status'], 'admitted')
                self.assertTrue(value['unresolved'])

    def test_future_event_window_is_not_clipped_into_admission(self):
        value = self.compile('На 7 марта 2006 найди olaparib за 2007 год.', as_of_explicit=True)
        self.assertNotEqual(value['status'], 'admitted')
        self.assertTrue(any('Будущий' in issue['reason'] for issue in value['unresolved']))

    def test_decision_horizon_is_an_obligation_not_retroactive_window(self):
        value = self.compile('На 7 марта 2006 оцените olaparib. Какие условия продолжения разработки обоснованы в следующие 12 месяцев?', as_of_explicit=True)
        self.assertEqual(value['status'], 'admitted', value['unresolved'])
        self.assertEqual(value['retrieval']['start'], '1900-01-01')
        self.assertTrue(any('12 месяцев' in row['text'] for row in value['analysis']['obligations']))

    def test_pinned_product_aliases_have_exact_provenance(self):
        for alias, canonical in (('IDEC-C2B8', 'rituximab'), ('Tysabri', 'natalizumab'), ('Enbrel', 'etanercept')):
            with self.subTest(alias=alias):
                value = self.compile('Найди исследования ' + alias + '.')
                self.assertEqual(value['retrieval']['products'], [canonical])
                item = next(e for e in value['entities'] if e['kind'] == 'product' and e['term'] == alias)
                self.assertTrue(item['ids'])
                self.assertEqual(item['mapping_basis'], 'exact_pinned_mesh_entry')
                self.assertFalse(value['provenance']['identity_decision'])

    def test_curated_early_names_carry_primary_references(self):
        for alias, canonical in (('rhuMAb HER2', 'trastuzumab'), ('TNFR:Fc', 'etanercept'), ('cA2', 'infliximab')):
            with self.subTest(alias=alias):
                value = self.compile('Найди исследования ' + alias + '.')
                self.assertEqual(value['retrieval']['products'], [canonical])
                item = next(e for e in value['entities'] if e['kind'] == 'product' and e['term'] == alias)
                self.assertEqual(item['mapping_basis'], 'curated_primary_source_alias')
                row = next(r for r in lex.catalog() if r['kind'] == 'product' and r['label'] == canonical)
                self.assertTrue(row['alias_provenance'][alias]['references'])

    def test_morphology_preserves_disease_subject(self):
        for phrase, canonical in (('при рассеянном склерозе', 'Multiple Sclerosis'),
                                  ('при ревматоидном артрите', 'Rheumatoid Arthritis')):
            with self.subTest(phrase=phrase):
                value = self.compile('Найди natalizumab ' + phrase + '.')
                self.assertEqual(value['retrieval']['conditions'], [canonical])

    def test_low_grade_is_typed_and_never_ignored(self):
        for phrase in ('низкозлокачественной', 'низкой степени злокачественности', 'low-grade'):
            value = self.compile('Найди rituximab при B-cell lymphoma ' + phrase + '.')
            self.assertTrue(any(q['kind'] == 'histology' and q['value'] == 'low_grade' for q in value['retrieval']['clinical_qualifiers']))

    def test_low_grade_negation_survives(self):
        value = self.compile('Найди rituximab при B-cell lymphoma, исключая low-grade.')
        self.assertTrue(any(q['value'] == 'low_grade' and q['polarity'] == 'exclude' for q in value['retrieval']['clinical_qualifiers']))

    def test_unknown_population_inside_analysis_is_not_erased(self):
        for phrase in ('у пациентов с синдромом Зета', 'среди беременных', 'при редком синдроме Зета'):
            value = self.compile('Найди olaparib. Оцените эффективность ' + phrase + '.')
            self.assertNotEqual(value['status'], 'admitted', phrase)
            self.assertTrue(value['unresolved'])

    def test_analysis_keeps_known_geography(self):
        for phrase in ('в Германии', 'в германии', 'in Germany', 'in germany'):
            value = self.compile('Найди olaparib. Оцените эффективность ' + phrase + '.')
            self.assertEqual(value['status'], 'admitted', value['unresolved'])
            self.assertEqual(value['retrieval']['countries'], ['DE'])

    def test_analysis_keeps_geography_exclusions(self):
        for phrase in ('вне Германии', 'за пределами Германии', 'outside Germany', 'excluding Germany'):
            value = self.compile('Найди olaparib. Оцените эффективность ' + phrase + '.')
            self.assertEqual(value['status'], 'admitted', value['unresolved'])
            self.assertTrue(any(e['kind'] == 'country' and e['value'] == 'DE' for e in value['retrieval']['exclusions']))

    def test_analysis_unknown_geography_cannot_disappear(self):
        for phrase in ('в Атлантиде', 'in Atlantis', 'вне Атлантиды', 'в регионе альфа'):
            value = self.compile('Найди olaparib. Оцените эффективность ' + phrase + '.')
            self.assertNotEqual(value['status'], 'admitted', phrase)
            self.assertTrue(value['unresolved'])

    def test_analysis_dated_evidence_keeps_temporal_scope(self):
        value = self.compile('Найди olaparib. Оцените данные за 2005 год.')
        self.assertEqual(value['status'], 'admitted', value['unresolved'])
        self.assertEqual((value['retrieval']['start'],value['retrieval']['end']), ('2005-01-01','2005-12-31'))
        future = self.compile('Найди olaparib. Оцените данные за 2007 год.')
        self.assertNotEqual(future['status'], 'admitted')
        self.assertTrue(any('Будущий' in item['reason'] for item in future['unresolved']))

    def test_analysis_keeps_trial_design_and_phase(self):
        for phrase in ('в рандомизированных исследованиях', 'in randomized trials'):
            value = self.compile('Найди olaparib. Оцените эффективность ' + phrase + '.')
            self.assertEqual(value['status'], 'admitted', value['unresolved'])
            self.assertTrue(any(c['kind'] == 'trial_design' and c['value'] == 'randomized' for c in value['retrieval']['clinical_qualifiers']))
        for phrase in ('III фазы', 'phase 3'):
            value = self.compile('Найди olaparib. Оцените данные исследований ' + phrase + '.')
            self.assertEqual(value['status'], 'admitted', value['unresolved'])
            self.assertEqual(value['retrieval']['phases'], ['PHASE3'])

    def test_analytic_population_modifiers_are_never_masked(self):
        for phrase in ('с учетом пациентов с синдромом Зета', 'на пациентах с синдромом Зета',
                       'для пожилых больных', 'среди молодых пациентов с зетаплазмозом',
                       'in elderly patients', 'for elderly women', 'including patients with syndrome Zeta'):
            value = self.compile('Найди olaparib. Оцените эффект ' + phrase + '.')
            self.assertNotEqual(value['status'], 'admitted', phrase)
            self.assertTrue(value['unresolved'])

    def test_english_analysis_is_typed_without_erasing_population(self):
        plain = self.compile('Find olaparib. Evaluate efficacy and safety.')
        self.assertEqual(plain['status'], 'admitted', plain['unresolved'])
        narrowed = self.compile('Find olaparib. Evaluate efficacy in elderly patients.')
        self.assertNotEqual(narrowed['status'], 'admitted')
        self.assertTrue(any('elderly' in item['text'] for item in narrowed['unresolved']))

    def test_age_and_negation_inside_analysis_remain_constraints(self):
        for ending in ('у пациентов старше 70 лет', 'только у пациентов старше 70 лет', 'исключая беременных'):
            value = self.compile('Найди olaparib. Оцените эффективность ' + ending + '.')
            self.assertNotEqual(value['status'], 'admitted')
            self.assertTrue(any(c['enforcement'] == 'requires_review' for c in value['constraints']))

    def test_unknown_token_is_not_global_boilerplate(self):
        for question in ('Найди olaparib при зетаплазмозе.', 'Найди olaparib для пациентов QZX913.',
                         'Найди olaparib. Только когорты QZX913.', 'Найди olaparib с мутацией QZX913.'):
            value = self.compile(question)
            self.assertNotEqual(value['status'], 'admitted', question)

    def test_biomarker_boundary_does_not_match_company_suffix(self):
        value = self.compile('Оцените программу olaparib Warner-Lambert.')
        self.assertFalse(any(c['kind'] == 'hard_filter' and c['value'].casefold().startswith('er-') for c in value['constraints']))

    def test_analysis_qualifier_cannot_delete_negative_search_scope(self):
        value = self.compile('Найди olaparib. Оцените безопасность, исключая исследования в Японии.')
        self.assertTrue(any(e['kind'] == 'country' and e['value'] == 'JP' for e in value['retrieval']['exclusions']))

    def test_alias_does_not_impute_payload_identity(self):
        value = self.compile('Найди trastuzumab с неизвестным payload QZX913.')
        self.assertNotEqual(value['status'], 'admitted')
        self.assertTrue(any('QZX913' in r['text'] for r in value['unresolved']))

    def test_unknown_acronym_is_not_a_registry_identifier(self):
        value = self.compile('Найди клиническое исследование QZRK.')
        self.assertNotEqual(value['status'], 'admitted')
        self.assertEqual(value['retrieval']['identifiers'], [])

    def test_market_exclusion_does_not_negate_next_disease(self):
        value = self.compile('Оцените bevacizumab для лицензирования за пределами США для метастатического колоректального рака.')
        self.assertEqual(value['retrieval']['conditions'], ['Colorectal Cancer'])
        self.assertFalse(any(e['kind'] == 'disease' for e in value['retrieval']['exclusions']))
        self.assertTrue(any(e['kind'] == 'market_country' and e['value'] == 'US' for e in value['retrieval']['exclusions']))

    def test_contextual_descriptor_never_becomes_global_identity(self):
        unqualified = self.compile('Найди anti-p185HER2.')
        self.assertNotIn('trastuzumab', unqualified['retrieval']['products'])
        self.assertNotEqual(unqualified['status'], 'admitted')
        paired = self.compile('Найди anti-p185HER2 (rhuMAb HER2).')
        self.assertEqual(paired['retrieval']['products'], ['trastuzumab'])
        relation = next(e for e in paired['entities'] if e['term'] == 'anti-p185HER2')
        self.assertEqual(relation['mapping_basis'], 'explicit_query_alias_relation_not_identity')
        row = next(r for r in lex.catalog() if r['kind'] == 'product' and r['label'] == 'trastuzumab')
        self.assertNotIn('anti-p185HER2', row['aliases'])
        compared = self.compile('Сравни anti-p185HER2 и rhuMAb HER2.')
        self.assertNotEqual(compared['status'], 'admitted')

    def test_severity_band_retains_typed_disjunction(self):
        value = self.compile('Найди mibefradil при легкой или умеренной эссенциальной гипертензии.')
        self.assertEqual(value['status'], 'admitted', value['unresolved'])
        band = next(q for q in value['retrieval']['clinical_qualifiers'] if q['value'] == 'mild_to_moderate')
        self.assertIn('или', band['source']['text'])
        unrelated = self.compile('Найди mibefradil при легкой гипертензии или астме.')
        self.assertNotEqual(unrelated['status'], 'admitted')


if __name__ == '__main__':
    unittest.main()
