"""Known real-source acceptance, not synthetic model-performance calibration."""
from __future__ import annotations

from copy import deepcopy
import gzip
import hashlib
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('agent_real_cases', ROOT/'checks/agent_capabilities/real_cases.py')
real = importlib.util.module_from_spec(spec)
spec.loader.exec_module(real)
ORACLE_SHA = '51cdc94b1c235159590f7f4d9158bc3bb57c8c42b4c6c3d12ce21b1ecb531c23'


class FrozenPrimarySourceControls(unittest.TestCase):
    def test_expectations_and_all_public_sources_are_pinned(self):
        self.assertEqual(hashlib.sha256(real.ORACLES.read_bytes()).hexdigest(), ORACLE_SHA)
        data = real.load_oracles()
        self.assertEqual(len(data['cases']), 6)
        for case in data['cases']:
            with self.subTest(case=case['id']):
                raw, provenance = real.source_bytes(case)
                self.assertTrue(raw)
                self.assertEqual(provenance['sha256'], case['source_sha256'])
                if 'fixture_path' in case:
                    self.assertTrue(real.fixture(case))

    def test_changed_source_is_rejected_before_an_agent_can_run(self):
        case = deepcopy(real.load_oracles()['cases'][0])
        with tempfile.TemporaryDirectory(prefix='agent-real-source-corruption-') as name:
            base = Path(name)
            path = base/case['source_path']
            path.parent.mkdir(parents=True)
            path.write_bytes(gzip.compress(b'{"changed":true}'))
            with self.assertRaisesRegex(ValueError, 'Primary-source hash mismatch'):
                real.source_bytes(case, root=base)

    def test_bundled_sources_do_not_require_sibling_worktrees(self):
        for case in real.load_oracles()['cases']:
            if case.get('source_path_base') == 'cycles':
                with self.subTest(case=case['id']):
                    raw, provenance = real.source_bytes(case, cycles_root=Path('/nonexistent/source-cycles'))
                    self.assertTrue(raw)
                    self.assertIn('checks/agent_capabilities/sources', provenance['path'])


class RealCaseAgentIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get('RADAR_DATA'):
            raise RuntimeError('Run real agent acceptance with an explicit isolated RADAR_DATA')
        import store
        if store.DATA.resolve() == (ROOT/'var').resolve():
            raise RuntimeError('The source worktree var directory is not an acceptance data directory')
        data = real.load_oracles()
        cls.results = []
        with real.offline_guard() as attempts:
            for case in data['cases']:
                result = real.native_case(case, data['as_of'])
                cls.results.append(real.exercise_agents(case, result))
        cls.network_attempts = attempts
        cls.by_id = {r['id']: r for r in cls.results}

    def assert_case_checks(self, name):
        result = self.by_id[name]
        failures = [{k: c[k] for k in ('name', 'actual', 'expected')} for c in result['checks'] if not c['passed']]
        self.assertFalse(failures, failures)

    def test_real_olympia_denominators_ci_and_actual_tool_calls(self):
        self.assert_case_checks('olympia_registry')
        attempts = self.by_id['olympia_registry']['agent_attempts']
        self.assertEqual(sum(a['receipt']['invoked'] for a in attempts), 2)
        self.assertFalse(next(a for a in attempts if a['label'] == 'existing_calculation_replay')['receipt']['invoked'])

    def test_real_published_tdxd_does_not_authorize_nnt(self):
        self.assert_case_checks('tdxd_primary_publication')
        result = self.by_id['tdxd_primary_publication']
        self.assertTrue(result['card']['unified_decision']['clinical']['contract_valid'])
        self.assertTrue(result['agent_attempts'][0]['receipt']['invoked'])

    def test_real_publication_uses_curated_packet_without_promoting_benchmark(self):
        import clinical_intelligence as ci
        import science_runtime
        result = self.by_id['tdxd_primary_publication']
        card = result['card']
        receipt = result['curated_publication_import']
        oracle = next(c for c in real.load_oracles()['cases'] if c['id'] == result['id'])
        data = real.fixture(oracle)
        public = next(c for c in data['cases'] if c['case_id'] == oracle['fixture_case_id'])
        benchmark = ci.analyze_case(public, data['sources'], as_of=card['clinical_intelligence']['as_of'])
        self.assertTrue(ci.validate_contract(benchmark, recompute=True)['valid'])
        self.assertEqual(receipt['fixture_case_id'], oracle['fixture_case_id'])
        self.assertEqual(receipt['standalone_asset'], oracle['fixture_case_id'])
        self.assertEqual(receipt['standalone_contract_hash'], benchmark['contract_hash'])
        self.assertEqual(receipt['curation_payload_sha256'], real.digest(public))
        self.assertEqual(receipt['standalone_before_sha256'], real.digest(benchmark))
        self.assertEqual(receipt['standalone_before_sha256'], receipt['standalone_after_sha256'])
        self.assertEqual(receipt['source_sha256'], result['source']['sha256'])
        self.assertEqual(receipt['fixture_sha256'], oracle['fixture_sha256'])
        self.assertTrue(receipt['primary_source_bytes_verified'])
        self.assertTrue(receipt['fixture_sha256_verified'])
        self.assertEqual(receipt['candidate_arm_mapping']['arm_id'], public['arm_ids'][0])
        self.assertEqual(receipt['candidate_arm_mapping']['candidate_name'], card['name'])
        self.assertEqual(receipt['study_context'], public['context'])
        self.assertEqual(receipt['data_gaps'], public['data_gaps'])
        self.assertFalse(receipt['independent_review'])
        self.assertFalse(receipt['live_acquisition'])
        self.assertFalse(receipt['model_inference'])
        self.assertEqual(card['clinical'][0]['conditions'], public['population'])
        self.assertEqual(receipt['packet_binding']['scope_hash'], real.digest(card['research_scope']))
        self.assertEqual(card['clinical_intelligence']['asset'], card['key'])
        self.assertTrue(ci.validate_dossier_binding(card['clinical_intelligence'], card)['valid'])
        self.assertTrue(science_runtime.verify_clinical(card)[0]['valid'])
        self.assertNotEqual(card['clinical_intelligence']['assessments'].get('extraction_mode'),
                            'frozen_publication_benchmark')
        def observation(claim):
            copy = deepcopy(claim)
            copy.pop('id', None)
            for field in ('verification', 'curator'):
                copy['source'].pop(field, None)
            return real.digest(copy)
        self.assertEqual(sorted(map(observation, benchmark['claims'])),
                         sorted(map(observation, card['clinical_intelligence']['claims'])))
        for claim in card['clinical_intelligence']['claims']:
            self.assertEqual(claim['source']['verification'], 'explicit_curated_source_import')
            self.assertFalse(claim['source']['independent_review'])
            self.assertEqual(claim['source']['source_sha256'], result['source']['sha256'])
        for calculation in card['clinical_intelligence']['calculations']:
            if calculation['operation'] == 'binary_comparison':
                self.assertIsNone(calculation['result']['estimates']['number_needed'].get('value'))
        self.assertFalse(card['policy']['implementation']['allowed'])
        self.assertGreater(card['agent_research']['completion']['open_required'], 0)
        transplanted = deepcopy(card)
        transplanted['clinical_intelligence'] = benchmark
        denied, _ = science_runtime.verify_clinical(transplanted)
        self.assertFalse(denied['valid'])
        self.assertIn('standalone_benchmark_not_dossier', denied['errors'])

    def test_absent_results_and_actual_failed_trial_remain_open(self):
        self.assert_case_checks('til_no_registry_results')
        self.assert_case_checks('spark_actual_termination')
        til = self.by_id['til_no_registry_results']
        self.assertFalse(til['agent_attempts'][0]['ok'])
        self.assertEqual(til['card']['clinical_intelligence']['claims'], [])
        self.assertEqual(self.by_id['spark_actual_termination']['card']['triage']['bucket'], 'hold')

    def test_real_label_quantity_is_computed_without_invented_finance(self):
        for name, packs in [('olaparib_label_quantity', '5'), ('tdxd_label_vials', '16')]:
            with self.subTest(case=name):
                self.assert_case_checks(name)
                result = self.by_id[name]
                self.assertEqual(result['course_result']['packs'], packs)
                self.assertIsNone(result['course_result']['cost_rub'])
                self.assertIsNone(result['card']['commercial']['finance']['npv_rub'])
                self.assertFalse(result['card']['commercial']['approval'])

    def test_tools_and_context_cannot_cross_specialist_or_dossier(self):
        attempts = self.by_id['olaparib_label_quantity']['agent_attempts']
        denied = [a for a in attempts if a['label'] in {'wrong_specialist', 'foreign_dossier_binding'}]
        self.assertEqual(len(denied), 2)
        for attempt in denied:
            self.assertFalse(attempt['ok'])
            self.assertFalse(attempt['receipt']['invoked'])
            self.assertFalse(attempt['receipt']['permission_granted'])

    def test_unclosed_questions_block_completion_and_replan_every_case(self):
        for result in self.results:
            with self.subTest(case=result['id']):
                ledger = result['card']['agent_research']
                self.assertGreater(ledger['completion']['open_required'], 0)
                self.assertFalse(ledger['completion']['scientifically_complete'])
                self.assertEqual(len(ledger['replanning']['queue']), ledger['completion']['open_required'])
                self.assertFalse(result['card']['policy']['implementation']['allowed'])

    def test_no_network_no_simulated_messages_and_observed_receipts(self):
        self.assertEqual(self.network_attempts, [])
        for result in self.results:
            for entry in result['calls']:
                self.assertEqual(entry['invocation'], 'actual_local_python_call')
                self.assertEqual(entry['status'], 'returned')
                for key in ('input_sha256', 'output_sha256', 'code_sha256'):
                    self.assertEqual(len(entry[key]), 64)
            for session in result['card']['agent_research']['sessions']:
                self.assertEqual(session['model_calls'], 0)
                self.assertEqual(session['external_requests'], 0)

    def test_metrics_keep_known_case_checks_separate_from_model_quality(self):
        summary = real.summarize(self.results)
        self.assertEqual(summary['failed'], 0)
        self.assertEqual(summary['cases'], 6)
        self.assertEqual(summary['agent_dispatch_attempts'], 12)
        self.assertEqual(summary['successful_backend_invocations'], 7)
        self.assertEqual(summary['numerical_results'], 5)
        self.assertEqual(summary['successful_unknown_economic_reports'], 2)
        self.assertEqual(summary['agent_dispatch_invoked_rejections'], 1)
        self.assertEqual(summary['agent_dispatch_preexecution_rejections'], 2)
        self.assertFalse(summary['validated_sales_forecast_claim'])
        for result in self.results:
            self.assertFalse(result['obligation_metrics']['model_quality_measured'])
            self.assertIsNone(result['obligation_metrics']['model_unsupported_conclusion_rate'])


if __name__ == '__main__':
    unittest.main()
