"""Request -> saved candidate -> commercial recalculation -> export, without live I/O."""
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import commercial_bridge as bridge
from commercial_examples import synthetic_case
import decision_export
import decision_audit
import decision_hub as hub
import query_engine
import store
from test_research_context import example, registry, industry, literature


class CommercialWorkflow(unittest.TestCase):
    def setUp(self):
        # Runtime may catch a transport/model exception. The cleanup assertions
        # still fail this workflow if any external acquisition or inference was
        # attempted outside the explicitly supplied source fixtures.
        for boundary in ('socket.getaddrinfo', 'socket.create_connection',
                         'socket.socket.connect', 'semantic_models.propose', 'query_engine.model'):
            guard = self.enterContext(patch(boundary, side_effect=AssertionError(
                'Commercial workflow unit attempted external acquisition or model inference')))
            self.addCleanup(guard.assert_not_called)

    def test_scoped_run_recalculation_export_and_immutable_saved_card(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(store, 'DATA', root), patch.object(hub, 'ROOT', root/'decisions-v5'):
                query = dict(example(), id='7'*32)
                # The integrated commercial evaluator is explicitly RU scoped.
                # This workflow fixture declares that market through the real
                # compiler; missing/foreign market is covered by science gates.
                from semantic_query import compile_query
                query['question'] = ('Найди исследования при bladder cancer в США для рынка России '
                    f"с {query['params']['start']} по {query['params']['end']}.")
                query['semantic_query'] = compile_query(query['question'], today=query['params']['end'], use_model=False)
                self.assertEqual(query['semantic_query']['status'], 'admitted')
                self.assertEqual(query['semantic_query']['retrieval']['market_countries'], ['RU'])
                query_engine.save(query)
                # FULL performs an additional EMA check independently of the
                # industry adapter. Withhold its catalogue at the acquisition
                # boundary; keep the real assess/depth logic and unknown counts.
                # No snapshot is not a verified zero-match catalogue.
                with patch.object(hub, 'getstudy', side_effect=registry), \
                     patch('decision_papers.analyze', side_effect=literature), \
                     patch('decision_industry.analyze', side_effect=industry), \
                     patch('decision_eu_registry._catalogue', return_value=(None, {})) as ema_catalogue:
                    hub.dispatch('status', {'id': query['id']})
                    hub.JOBS[query['id']].result(timeout=30)
                    ema_catalogue.assert_called_once_with(query['params']['end'])
                response = hub.dispatch('report', {'id': query['id']})
                self.assertEqual(response['status']['state'], 'done')
                self.assertEqual(response['status']['runtime']['model_calls'], 0)
                candidate = response['cards'][0]
                eu = candidate['industry']['eu_regulatory']
                self.assertEqual(eu['status'], 'unavailable_as_of')
                self.assertEqual(eu['records'], [])
                for metric in ('matches', 'scanned', 'source_records', 'snapshot', 'snapshot_sha256'):
                    self.assertIsNone(eu['metrics'][metric])
                self.assertIn('commercial', candidate)
                self.assertEqual(candidate['lab_runtime']['registered_count'],55)
                self.assertEqual(candidate['lab_runtime']['actual_invocations'],0)
                bad=deepcopy(candidate)
                bad['lab_runtime']['actual_invocations']=55
                with self.assertRaises(ValueError):
                    decision_audit.replay(bad)
                self.assertIsNone(candidate['commercial']['finance']['npv_rub'])
                from test_release_trace_v56 import frozen_trace, BASELINE
                self.assertEqual(candidate['trace'], frozen_trace(BASELINE)(candidate))
                self.assertNotIn('commercial', {n['id'] for n in candidate['trace']['nodes']})
                self.assertIn('commercial', {n['id'] for n in candidate['research_trace']['nodes']})
                self.assertEqual(candidate['research_trace']['nodes'],
                                 candidate['evidence']['research_trace_binding']['nodes'])
                for dependency in ('commercial_intelligence.py', 'economics_ledger.py', 'price_bridge.py'):
                    self.assertIn(dependency, hub.method_manifest()['files'])
                saved = hub.ledger(query['id'])/(candidate['key']+'.json')
                before = saved.read_bytes()
                template = hub.dispatch('commercial_template', {'id': query['id'], 'key': candidate['key']})
                self.assertEqual(template['scope'], bridge.scope_for_card(candidate))
                case = synthetic_case()
                case['scope'] = template['scope']
                result = hub.dispatch('commercial', {'id': query['id'], 'key': candidate['key'], 'case': case,
                                                     'changes': {'inputs.net_price_rub': 30000}})
                self.assertLess(result['comparison']['delta']['npv_rub'], 0)
                self.assertEqual(result['lab_runtime']['actual_invocations'],2)
                self.assertFalse(result['persisted'])
                self.assertFalse(result['policy']['implementation']['allowed'])
                self.assertEqual(saved.read_bytes(), before)
                # MCDA edits must preserve the same snapshot's commercial veto.
                optimistic = dict(candidate['policy'], leader='license_import', eligible_routes=['license_import'])
                optimistic.pop('commercial_decision', None)
                with patch('decision_policy_v2.evaluate', return_value=optimistic):
                    changed = hub.dispatch('scenario', {'id': query['id'], 'key': candidate['key'], 'values': {}})
                self.assertIsNone(changed['leader'])
                self.assertEqual(changed['commercial_decision']['case_hash'], candidate['commercial']['case_hash'])
                with patch('review12.evaluate', return_value=optimistic):
                    reviewed = hub.dispatch('whatif12', {'id': query['id'], 'key': candidate['key'], 'values': {}})
                self.assertIsNone(reviewed['policy']['leader'])
                self.assertIsNone(reviewed['work']['leader'])
                self.assertFalse(reviewed['work']['allowed'])
                self.assertEqual(saved.read_bytes(), before)
                legacy = deepcopy(candidate)
                legacy['context'].pop('has_control', None)
                # This deliberate projection fixture requires a complete new
                # binding; changing only its core leaves an invalid archive.
                with self.assertRaises(ValueError):
                    decision_audit.replay(legacy)
                hub.seal_research_trace(legacy)
                with patch('decision_audit._cached', return_value=optimistic):
                    replayed = decision_audit.replay(legacy)
                self.assertIn('policy_view', replayed)
                self.assertIsNone(replayed['policy']['leader'])
                self.assertEqual(replayed['policy']['commercial_decision']['case_hash'], candidate['commercial']['case_hash'])
                self.assertEqual(replayed['trace'], hub.trace(replayed))
                self.assertEqual(saved.read_bytes(), before)
                local_input = root/'commercial-inputs'/bridge.input_filename(case['scope'])
                local_input.parent.mkdir()
                local_input.write_text(json.dumps(case))
                local_before = hub.dispatch('commercial', {'id': query['id'], 'key': candidate['key']})
                case['inputs']['net_price_rub']['value'] = 30000
                local_input.write_text(json.dumps(case))
                local_after = hub.dispatch('commercial', {'id': query['id'], 'key': candidate['key']})
                self.assertNotEqual(local_before['commercial']['case_hash'], local_after['commercial']['case_hash'])
                self.assertGreater(local_before['commercial']['finance']['npv_rub'], local_after['commercial']['finance']['npv_rub'])
                self.assertEqual(saved.read_bytes(), before)
                html = decision_export.card(candidate)
                self.assertIn('Коммерческое досье РФ', html)
                self.assertIn('Научная лаборатория · 55 методов · вызовов 0', html)
                self.assertIn('Прогноз продаж не валидирован', html)
                with self.assertRaises(ValueError):
                    hub.dispatch('commercial', {'id': query['id'], 'key': candidate['key'], 'case': dict(case, scope=dict(case['scope'], cohort_id='wrong'))})


if __name__ == '__main__':
    unittest.main()
