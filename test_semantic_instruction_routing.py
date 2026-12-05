"""Instruction routing regressions, not historical predictions or clinical data.

Unrelated known subjects test generic grammar. No drug aliases or outcome labels
are supplied by this suite. Unknown scope must remain gated.
"""
from copy import deepcopy
import socket
import unittest
from unittest.mock import patch

import semantic_query as sq
from semantic_predicates import verify_record_scope


class InstructionRoutingTests(unittest.TestCase):
    SUBJECTS=(('olaparib','раке яичников'),('semaglutide','ожирении'),('pembrolizumab','меланоме'))
    def setUp(self):
        blocker=patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden'))
        blocker.start();self.addCleanup(blocker.stop)

    def compile(self,q):
        c=sq.compile_query(q,today='2026-12-04',use_model=False)
        self.assertTrue(sq.validate(c)['valid'])
        self.assertEqual(c['question'],q)
        self.assertEqual(c['model_usage']['qwen']['calls'],0)
        for o in c['analysis']['obligations']:
            self.assertEqual(q[o['source']['start']:o['source']['end']],o['text'])
            self.assertEqual(o['source_question'],q)
        return c

    def base(self,drug='olaparib',condition='раке яичников'):
        return 'По состоянию на 2025-01-01 разбери '+drug+' при '+condition+'.'

    def assert_neutral_instruction(self,instruction):
        for drug,condition in self.SUBJECTS:
            with self.subTest(drug=drug,instruction=instruction):
                base=self.compile(self.base(drug,condition))
                c=self.compile(self.base(drug,condition)+' '+instruction)
                self.assertEqual(base['status'],'admitted',base['unresolved'])
                self.assertEqual(c['status'],'admitted',c['unresolved'])
                self.assertEqual(c['retrieval'],base['retrieval'])
                self.assertTrue(c['analysis']['obligations'])

    def test_outcome_alternatives_are_not_medical_boolean_selectors(self):
        for instruction in (
            'Какое дальнейшее действие обоснованно ожидать: продолжение программы или прекращение?',
            'Какое направление первого существенного действия компании в следующие 24 месяца обоснованно ожидать: продвижение программы (лицензирование, регуляторная подача или запуск) либо прекращение/вывод?',
            'Какое решение компании прогнозировать: продолжение разработки либо прекращение разработки?',
        ):
            self.assert_neutral_instruction(instruction)

    def test_abstention_is_retained_response_policy(self):
        for instruction in ('Если документальных оснований недостаточно, воздержись от прогноза.',
                            'Если данных недостаточно, воздержитесь от прогноза.',
                            'If evidence is insufficient, abstain from a prediction.'):
            self.assert_neutral_instruction(instruction)

    def test_calibration_policy_never_invents_probability(self):
        for instruction in ('Не превращай оценку привлекательности в вероятность.',
                            'Не превращайте рейтинг в вероятность.',
                            'Do not convert an attractiveness score into a probability.'):
            self.assert_neutral_instruction(instruction)

    def test_preservation_and_output_instructions_keep_scope(self):
        for instruction in ('Сохрани дату и клиническую область, выдели безопасность и необходимые уточнения.',
                            'Сохраните клиническую область и дату. Выделите безопасность.',
                            'Preserve the date and clinical scope. Highlight safety and necessary clarifications.'):
            self.assert_neutral_instruction(instruction)

    def test_source_cutoff_anaphor_requires_explicit_single_date(self):
        self.assert_neutral_instruction('Используй только сведения, опубликованные не позднее этой даты.')
        instruction='Используй только сведения, опубликованные не позднее этой даты.'
        for base in ('Разбери olaparib при раке яичников.',self.base()+' Покажи данные до 2024-01-01.'):
            c=self.compile(base+' '+instruction)
            self.assertEqual(c['status'],'needs_clarification')
            self.assertTrue(any(v['reason']=='source_cutoff_reference_requires_one_explicit_date' for v in c['unresolved']))

    def test_explicit_source_cutoff_keeps_date_relation(self):
        c=self.compile('Найди клинические исследования olaparib при раке яичников, опубликованные не позднее 2024-02-29.')
        self.assertEqual(c['status'],'admitted',c['unresolved'])
        self.assertEqual((c['retrieval']['start'],c['retrieval']['end']),('1900-01-01','2024-02-29'))
        self.assertTrue(any(v['kind']=='knowledge_cutoff' and 'не позднее' in v['text'] for v in c['analysis']['obligations']))
        for bad in ('2031-01-01','2024-02-30'):
            d=self.compile('Найди клинические исследования olaparib, опубликованные не позднее '+bad+'.')
            self.assertEqual(d['status'],'needs_clarification')

    def test_company_frame_has_raw_context_but_no_identity_assertion(self):
        for drug,condition in self.SUBJECTS:
            q='По состоянию на 2025-01-01 исследуй программу '+drug+' компании Example Pharmaceuticals (альянс с Sample Therapeutics и Test Biology) по направлению «'+condition+'».'
            c=self.compile(q)
            self.assertEqual(c['status'],'admitted',c['unresolved'])
            self.assertEqual(c['retrieval']['products'],[drug])
            self.assertFalse(c['provenance']['identity_decision'])
            context=[o for o in c['analysis']['obligations'] if o['kind']=='commercial_assumptions']
            self.assertTrue(any('Example Pharmaceuticals' in o['text'] and 'Test Biology' in o['text'] for o in context))

    def test_unknown_asset_is_not_silently_discarded(self):
        q='По состоянию на 2025-01-01 исследуй программу mysterycompound компании Example Pharmaceuticals по направлению «рак яичников».'
        c=self.compile(q)
        self.assertEqual(c['status'],'needs_clarification')
        self.assertTrue(any(v['text']=='mysterycompound' for v in c['unresolved']))

    def test_company_context_cannot_swallow_population_or_geography(self):
        for context in ('Example Pharmaceuticals для пациентов с синдромом Зета',
                        'Example Pharmaceuticals в Германии',
                        'Example Pharmaceuticals только для пожилых'):
            c=self.compile('Исследуй программу olaparib компании '+context+' по направлению «рак яичников».')
            self.assertEqual(c['status'],'needs_clarification',context)

    def test_unknown_modifiers_are_not_general_output_boilerplate(self):
        for tail in ('Сохрани дату и клиническую область с особым синдромом Зета.',
                     'Выдели безопасность при синдроме Зета.',
                     'Не превращай рейтинг в вероятность для пациентов старше 70 лет.',
                     'Если данных недостаточно, воздержись от прогноза у пациентов с неизвестным биомаркером.',
                     'Какое действие ожидать: продолжение либо прекращение только у женщин?'):
            c=self.compile(self.base()+' '+tail)
            self.assertEqual(c['status'],'needs_clarification',tail)
            self.assertTrue(c['unresolved'])

    def test_clinical_or_prior_treatment_and_population_remain_gated(self):
        policy=' Если данных недостаточно, воздержись от прогноза.'
        for body in ('Найди olaparib при раке яичников или раке молочной железы.',
                     'Найди olaparib при раке яичников после предшествующей системной терапии.',
                     'Найди olaparib у женщин с диарейным или чередующимся стулом.',
                     'Найди ингибиторы PARP или PD-1 при раке яичников.',
                     'Найди olaparib без (статинов или ингибиторов PARP).'):
            c=self.compile(body+policy)
            self.assertEqual(c['status'],'needs_clarification',body)

    def test_medical_boolean_alternatives_inside_outcome_question_stay_gated(self):
        for body in ('Какое действие ожидать: olaparib или niraparib?',
                     'Какое действие ожидать: продолжение при раке яичников или при меланоме?',
                     'Какое действие ожидать: продолжение в Германии либо прекращение в США?'):
            c=self.compile(self.base()+' '+body)
            self.assertEqual(c['status'],'needs_clarification',body)

    def test_geography_and_negative_scope_in_instruction_tail_are_enforced(self):
        for tail,positive,negative in (('Выдели безопасность в Германии.',['DE'],[]),
                                       ('Выдели безопасность вне Германии.',['US','JP','CN'],['DE'])):
            c=self.compile(self.base()+' '+tail)
            self.assertEqual(c['status'],'admitted',c['unresolved'])
            self.assertEqual(c['retrieval']['countries'],positive)
            self.assertEqual([v['value'] for v in c['retrieval']['exclusions'] if v['kind']=='country'],negative)
        unknown=self.compile(self.base()+' Выдели безопасность в Квазиландии.')
        self.assertEqual(unknown['status'],'needs_clarification')

    def test_bound_instructions_do_not_bypass_actual_source_gate(self):
        c=self.compile(self.base()+' Используй только сведения, опубликованные не позднее этой даты. Выдели безопасность в Германии.')
        self.assertEqual(c['status'],'admitted',c['unresolved'])
        row=dict(event='trial_update',date='2024-06-01',countries=['DE'],source_conditions=['Ovarian Cancer'],name='olaparib')
        self.assertTrue(verify_record_scope(row,c)['passed'])
        for changes in ({'date':'2025-01-02'},{'countries':['US']},{'name':'niraparib'},{'source_conditions':['Melanoma']}):
            v=verify_record_scope(dict(row,**changes),c)
            self.assertFalse(v['passed'],changes)
            self.assertFalse(v['identity_assertion'])

    def test_followup_keeps_instruction_ledger_and_hard_scope(self):
        original=self.compile(self.base()+' Если данных недостаточно, воздержись от прогноза. Выдели безопасность в Германии.')
        follow=sq.compile_query('Сохрани дату и клиническую область.',today='2025-01-01',previous=original,use_model=False)
        self.assertEqual(follow['status'],'admitted',follow['unresolved'])
        self.assertEqual(follow['retrieval']['products'],['olaparib'])
        self.assertEqual(follow['retrieval']['countries'],['DE'])
        self.assertTrue(any('воздержись' in o['text'] for o in follow['analysis']['obligations']))


if __name__=='__main__':unittest.main()
