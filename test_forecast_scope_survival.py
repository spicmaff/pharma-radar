"""Synthetic source/target/scope controls; not historical forecast accuracy."""
from concurrent.futures import Future
from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import decision_export
import historical_forecast_runtime as bridge
import historical_forecast as policy
import query_engine
import semantic_query
import store
from test_historical_forecast_runtime import query, card
from test_forecast_ordinary_export import packet
import test_publication_ordinary_hooks as hooks


class ScopeSurvival(unittest.TestCase):
    def blocked(self, *, plan=True):
        q = query()
        q['semantic_query'].update(status='needs_clarification',
            constraints=[{'id':'c1','kind':'product','value':'AX-1','source':{'text':'AX-1'}}],
            inherited_constraints=[{'id':'previous','kind':'country','value':'US'}],
            unresolved=[{'text':'unresolved cohort','reason':'unmapped_constraint_or_term'}],
            analysis={'obligations':[{'id':'o1','kind':'safety','text':'Review safety separately'}]})
        if not plan:
            q['forecast_request']['sources'] = []
            q['forecast_request']['evidence'] = []
        return q

    def test_valid_typed_empty_request_keeps_target_and_explicit_refusal(self):
        q = self.blocked(plan=False)
        out = bridge.enrich_query(q)
        value = out['decision_forecast']
        self.assertEqual(out['forecast_request'], q['forecast_request'])
        self.assertEqual(value['corporate_prediction']['target'], q['forecast_request']['target'])
        self.assertTrue(value['validation']['valid'])
        self.assertEqual(value['status'], 'abstained')
        self.assertIn('no_admissible_company_intention', value['corporate_prediction']['reason_codes'])
        self.assertIn('semantic_query_not_admitted', value['corporate_prediction']['reason_codes'])
        self.assertTrue(bridge.verify_query(out)['valid'])

    def test_existing_plan_cannot_escape_unresolved_scope_via_scenarios(self):
        q = self.blocked()
        self.assertEqual(policy.predict(q['forecast_request'])['status'], 'predicted')
        out = bridge.enrich_query(q)['decision_forecast']
        self.assertEqual(out['status'], 'abstained')
        self.assertIsNone(out['corporate_prediction']['action'])
        self.assertIsNone(out['corporate_prediction']['probability'])
        self.assertEqual(out['corporate_prediction']['evidence_ids'], [])
        self.assertEqual(out['scenario_sensitivity']['scenarios'], [])
        self.assertEqual(out['supporting_sources'], [])
        self.assertEqual(out['clinical_evidence'], [])
        self.assertEqual(out['provenance']['input_sha256'], bridge._digest(q['forecast_request']))

    def test_original_obligations_and_inherited_scope_survive_without_mutation(self):
        q = self.blocked(); before = deepcopy(q)
        value = bridge.enrich_query(q)['decision_forecast']['ordinary_binding']
        self.assertEqual(q, before)
        self.assertEqual(value['scope_status'], 'blocked')
        ledger = value['scope_obligations']; compiled = q['semantic_query']
        for key in ('constraints','inherited_constraints','unresolved'):
            self.assertEqual(ledger[key], compiled[key])
        self.assertEqual(ledger['analysis_obligations'], compiled['analysis']['obligations'])

    def test_admitted_label_does_not_override_nonempty_unresolved(self):
        q = self.blocked(); q['semantic_query']['status'] = 'admitted'
        value = bridge.enrich_query(q)['decision_forecast']
        self.assertIsNone(value['corporate_prediction']['action'])
        self.assertIn('semantic_query_unresolved_obligations', value['ordinary_binding']['input_rejections'])

    def test_scope_mismatch_keeps_requested_target_but_cannot_issue_an_action(self):
        for change in ('asset','indication','cutoff'):
            q = query()
            if change == 'asset': q['semantic_query']['retrieval']['products'] = ['AX-10']
            elif change == 'indication': q['semantic_query']['retrieval']['conditions'] = ['Other disease']
            else: q['semantic_query']['retrieval']['end'] = '2000-12-31'
            with self.subTest(change=change):
                value = bridge.enrich_query(q)['decision_forecast']
                self.assertEqual(value['corporate_prediction']['target'], q['forecast_request']['target'])
                self.assertIsNone(value['corporate_prediction']['action'])
                self.assertEqual(value['supporting_sources'], [])

    def test_query_replay_rejects_forged_action_target_or_obligations(self):
        original = bridge.enrich_query(self.blocked())
        self.assertTrue(bridge.verify_query(original)['valid'])
        for change in ('action','target','ledger','request','compiler'):
            value = deepcopy(original)
            if change == 'action': value['decision_forecast']['corporate_prediction']['action'] = 'advance'
            elif change == 'target': value['decision_forecast']['corporate_prediction']['target']['asset_name'] = 'AX-10'
            elif change == 'ledger': value['decision_forecast']['ordinary_binding']['scope_obligations']['unresolved'] = []
            elif change == 'request': value.pop('forecast_request')
            else: value['semantic_query']['unresolved'] = []
            with self.subTest(change=change):
                self.assertFalse(bridge.verify_query(value)['valid'])

    def test_dossier_scope_refusal_retains_target_and_source_replay(self):
        q = query(); c = card(q); c['name'] = 'AX-10'
        out = bridge.attach_card(c, q)
        self.assertEqual(out['decision_forecast']['corporate_prediction']['target'], q['forecast_request']['target'])
        self.assertIsNone(out['decision_forecast']['corporate_prediction']['action'])
        self.assertTrue(bridge.verify_card(out)['valid'])
        out['decision_forecast']['ordinary_binding']['scope_status'] = 'verified'
        self.assertFalse(bridge.verify_card(out)['valid'])

    def test_real_invalid_compiler_hash_is_a_forecast_veto(self):
        q = {'question':'Olaparib при раке яичников по состоянию на 31.12.2012', 'forecast_request':packet()}
        q['semantic_query'] = semantic_query.compile_query(q['question'], today='2012-12-31', use_model=False, as_of_explicit=True)
        self.assertEqual(q['semantic_query']['status'], 'admitted')
        q['semantic_query']['interpretation_hash'] = 'forged'
        out = bridge.enrich_query(q)['decision_forecast']
        self.assertIsNone(out['corporate_prediction']['action'])
        self.assertIn('semantic_query_contract_invalid', out['ordinary_binding']['input_rejections'])

    def test_new_source_capture_prevents_reusing_earlier_forecast_timestamp(self):
        q = query()
        early = datetime.now(timezone.utc) - timedelta(seconds=3)
        with patch.object(policy, '_utc_now', return_value=early):
            first = bridge.enrich_query(q)
        first['publication_evidence'] = {'snapshots':[{'captured_at':(early+timedelta(seconds=1)).isoformat()}]}
        second = bridge.enrich_query(first)
        self.assertNotEqual(first['decision_forecast']['generated_at'], second['decision_forecast']['generated_at'])
        self.assertTrue(bridge.verify_query(second)['valid'])

    def commercial_question(self, company, months):
        question = ('По состоянию на 2012-12-31 исследуй программу Olaparib компании '
            + company + ' по направлению «рак яичников». Какое действие компании в следующие '
            + str(months) + ' месяца ожидать: продвижение программы либо прекращение?')
        compiled = semantic_query.compile_query(question,today='2012-12-31',use_model=False,as_of_explicit=True)
        self.assertEqual(compiled['status'],'admitted',compiled['unresolved'])
        self.assertTrue(semantic_query.validate(compiled)['valid'])
        return bridge.enrich_query({'question':question,'semantic_query':compiled,'forecast_request':packet()})

    def assert_commercial_binding_held(self, out, expected_text):
        value = out['decision_forecast']; binding = value['ordinary_binding']
        self.assertEqual(value['status'],'abstained')
        self.assertIsNone(value['corporate_prediction']['action'])
        self.assertEqual(binding['scope_status'],'blocked')
        self.assertFalse(binding['all_user_constraints_verified'])
        self.assertTrue(binding['pending_obligations'])
        self.assertTrue(all(o['status']=='not_verified' for o in binding['pending_obligations']))
        self.assertIn(expected_text,json.dumps(binding['pending_obligations'],ensure_ascii=False))
        self.assertTrue(bridge.verify_query(out)['valid'])

    def test_explicit_other_company_cannot_be_overridden_by_typed_target(self):
        out = self.commercial_question('Different Pharma',12)
        self.assertEqual(out['forecast_request']['target']['company_name'],'Example Pharma')
        self.assert_commercial_binding_held(out,'Different Pharma')

    def test_explicit_24_months_cannot_be_overridden_by_typed_12_months(self):
        out = self.commercial_question('Example Pharma',24)
        self.assertEqual(out['forecast_request']['target']['horizon']['end'],'2013-12-31')
        self.assert_commercial_binding_held(out,'24 месяца')

    def test_plausible_matching_commercial_text_is_not_claimed_verified(self):
        out = self.commercial_question('Example Pharma',12)
        self.assert_commercial_binding_held(out,'12 месяца')


class OrdinaryScopeSurvival(unittest.TestCase):
    def setUp(self):
        self.outer_temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {'RADAR_DATA':self.outer_temp.name,
            'RADAR_SEMANTIC_MODELS':'0','RADAR_RESEARCH_NETWORK':'0','RADAR_AUTO_RUN':'0'})
        self.environment.start()
        hooks.PublicationOrdinaryHooks.setUp(self)

    def tearDown(self):
        hooks.PublicationOrdinaryHooks.tearDown(self)
        self.environment.stop(); self.outer_temp.cleanup()

    def submit(self, question):
        def synchronous(identifier, stage, payload, callback, **kwargs):
            future = Future(); future.set_result(callback(payload)); return future
        with ExitStack() as stack:
            stack.enter_context(patch('research_jobs.submit', side_effect=synchronous))
            stack.enter_context(patch.object(store, 'asset_list', return_value=[]))
            stack.enter_context(patch.object(query_engine, 'lookup', side_effect=hooks.controlled_lookup))
            stack.enter_context(patch('integration_research.enrich_query', side_effect=lambda r, **kw:deepcopy(r)))
            stack.enter_context(patch('quality_literature._ncbi', side_effect=AssertionError('No acquisition allowed')))
            response = query_engine.dispatch('submit', {'question':question,'speed':'fast','forecast_request':packet()})
        return query_engine.read(response['id'])

    def load_worker(self):
        stage = Path(__file__).parent
        candidates = [stage/'experiments/historical_forecast_repair_v1/replay_worker.py',
                      stage.parent/'experiment/replay_worker.py']
        path = next(p for p in candidates if p.is_file())
        spec = importlib.util.spec_from_file_location('synthetic_scope_worker', path)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        return module

    def test_real_submit_early_return_exports_verified_target_without_dossier(self):
        question = 'Olaparib при раке яичников по состоянию на 31.12.2012 в когорте UNKNOWN_SCOPE_CONTROL'
        out = self.submit(question)
        self.assertEqual(out['state'], 'done')
        self.assertEqual(out['semantic_query']['status'], 'needs_clarification')
        self.assertEqual(out['items'], [])
        self.assertEqual(out['decision_forecast']['status'], 'abstained')
        self.assertEqual(out['decision_forecast']['corporate_prediction']['target']['company_name'], 'Example Pharma')
        self.assertTrue(bridge.verify_query(out)['valid'])
        exported = decision_export.report(out['id'])
        self.assertEqual(exported['count'], 0)
        self.assertTrue(exported['query_level'])
        for text in ('Example Pharma','Olaparib','2013-01-01','UNKNOWN_SCOPE_CONTROL','Недостаточно оснований'):
            self.assertIn(text, exported['html'])
        out['decision_forecast']['corporate_prediction']['action'] = 'advance'
        query_engine.save(out)
        with self.assertRaises(ValueError): decision_export.report(out['id'])

    def test_typed_source_plan_can_predict_without_any_clinical_card(self):
        out = self.submit('Olaparib при раке яичников по состоянию на 31.12.2012')
        self.assertEqual(out['state'], 'done', out.get('summary'))
        self.assertEqual(out['items'], [])
        self.assertEqual(out['decision_forecast']['status'], 'predicted')
        self.assertEqual(out['decision_forecast']['corporate_prediction']['action'], 'advance')
        self.assertIsNone(out['decision_forecast']['corporate_prediction']['probability'])
        self.assertEqual(out['decision_forecast']['ordinary_binding']['scope_status'],'subject_and_cutoff_bound')
        self.assertFalse(out['decision_forecast']['ordinary_binding']['all_user_constraints_verified'])
        self.assertTrue(bridge.verify_query(out)['valid'])
        self.assertIn('Продолжение программы', decision_export.report(out['id'])['html'])

    def test_replay_early_return_uses_same_ordinary_scope_refusal(self):
        question = 'Olaparib при раке яичников по состоянию на 31.12.2012 в когорте UNKNOWN_SCOPE_CONTROL'
        ordinary = self.submit(question)
        worker = self.load_worker()
        destination = self.directory/'worker-blocked'
        out = worker.run_track({'id':'SYNTHETIC','cutoff':'2012-12-31','xml_sources':[]},
            question,'original_question',self.directory,destination,packet())
        self.assertEqual(out['status'],'question_requires_clarification')
        self.assertEqual(out['decision_forecast']['status'],'abstained')
        self.assertEqual(bridge.semantic_projection(out['decision_forecast']),
                         bridge.semantic_projection(ordinary['decision_forecast']))
        self.assertTrue(out['forecast_replay']['valid'])
        saved = json.loads((destination/'forecast-query.json').read_text())
        self.assertTrue(bridge.verify_query(saved)['valid'])
        self.assertEqual(out['model_boundary_calls'],0)
        self.assertEqual(out['card_count'],0)

    def test_replay_missing_clinical_packet_does_not_erase_typed_plan(self):
        worker = self.load_worker()
        out = worker.run_track({'id':'SYNTHETIC','cutoff':'2012-12-31','xml_sources':[]},
            'Olaparib при раке яичников по состоянию на 31.12.2012','original_question',
            self.directory,self.directory/'worker-no-clinical',packet())
        self.assertEqual(out['status'],'no_supported_publication_packet')
        self.assertEqual(out['decision_forecast']['status'],'predicted')
        self.assertEqual(out['corporate_forecast'],'advance')
        self.assertTrue(out['forecast_replay']['valid'])
        self.assertEqual(out['card_count'],0)


if __name__ == '__main__':
    unittest.main()
