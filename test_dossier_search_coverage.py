"""Offline tests of a pure saved-query projection; no acquisition or clinical math."""
import ast
import copy
import hashlib
import inspect
import json
from pathlib import Path
import tarfile
import unittest

import dossier_search_coverage as coverage

DENOMINATOR = 'Provider query hits; overlapping lanes are not additive'


def lane(**values):
    return dict(id='fixture-lane', source='europe_pmc', stage='primary', status='partial_error',
                found=12, processed=5, parsed=4, unique_parsed=4, duplicate_hits=0,
                excluded=1, remaining=7, pages=1, complete=False, next_cursor='PRIVATE_CURSOR',
                denominator=DENOMINATOR, query={'text': 'PRIVATE_SEARCH_TEXT'}, warnings=[],
                exclusion_reasons={'invalid_document': 1},
                errors=[dict(category='network_error', message='Fixture timeout', retryable=True)],
                **values)


def query():
    return dict(id='fixture-query', question='PRIVATE_USER_QUESTION', speed='deep',
                query_spec={'end': '2026-12-04'},
                integration_research=dict(schema='integrated-research/1', status='partial',
                    requested_mode='DEEP', world_recall=1.0,
                    counts=dict(records_observed=5, unique_records=4, duplicates_collapsed=1, kinds={'publication': 4}),
                    coverage=[lane()],
                    sources=[dict(source='europe_pmc', unique_records=4, observed_record_versions=5,
                        lanes=1, raw_processed=5, excluded=1, pages=1, unknown_total_lanes=0,
                        complete_lanes=0, remaining_known_query_hits=7, states={'partial_error': 1})],
                    limits=dict(profile=dict(pages=3, page_size=50, seconds=60, requests=18,
                                             followups=2, citations=1, fulltexts=1),
                                remaining=dict(citation_seeds_available=4, citation_seeds_scheduled=1,
                                    remaining_citation_seeds=3, open_fulltext_seeds_available=2,
                                    open_fulltext_seeds_scheduled=1, remaining_open_fulltext_seeds=1))),
                source_inventory=dict(retrieval_coverage=dict(schema='retrieval-coverage/1', as_of='2026-12-04T17:56:49Z')))


class SearchCoverageProjectionTests(unittest.TestCase):
    def test_exact_saved_ordinary_receipt_preserves_overlap_and_unknown(self):
        archive = Path(__file__).parent / 'fixtures/results_dossier/ordinary-data.tar.gz'
        with tarfile.open(archive, 'r:gz') as saved:
            raw = saved.extractfile('questions/5ed06da5f6b841be99203a9f3c7d5b0e.json').read()
        original = json.loads(raw)
        digest = hashlib.sha256(raw).hexdigest()
        result = coverage.build_search_coverage(original, question_sha256=digest)
        self.assertEqual(result['schema'], 'dossier-search-coverage/1')
        self.assertEqual(result['scope'], 'whole_query_before_candidate_selection')
        self.assertEqual(result['question_sha256'], digest)
        self.assertEqual(result['counts']['unique_records'], 133)
        self.assertEqual(len(result['lanes']), 28)
        epmc = next(x for x in result['sources'] if x['source'] == 'europe_pmc')
        self.assertEqual((epmc['unique_records'], epmc['raw_processed']), (131, 231))
        self.assertIsNone(epmc['found'])
        self.assertIsNone(epmc['remaining'])
        rows = [x for x in result['lanes'] if x['source'] == 'europe_pmc']
        self.assertTrue(any(x['stage'] == 'primary' and x['remaining'] == 0 for x in rows))
        self.assertTrue(any(x['stage'] == 'identifier' and x['remaining'] == 31 for x in rows))
        jrct = next(x for x in result['lanes'] if x['source'] == 'jrct' and x['stage'] == 'primary')
        self.assertIsNone(jrct['found'])
        self.assertEqual(jrct['errors'][0]['category'], 'restricted_terms')
        self.assertEqual(result['enrichment']['remaining_citation_seeds'], 131)
        self.assertIsNone(result['world_recall'])
        self.assertIsNone(result['candidate_coverage'])
        self.assertEqual(result['publication_screening']['selected_identifier_count'], 8)
        self.assertEqual(result['publication_screening']['deferred_identifier_count'], 124)
        self.assertEqual(json.loads(raw), original)

    def test_input_immutable_no_private_query_cursor_or_raw_body_projection(self):
        original = query()
        before = copy.deepcopy(original)
        original['integration_research']['coverage'][0]['raw_body'] = 'PRIVATE_SOURCE_BODY'
        before = copy.deepcopy(original)
        result = coverage.build_search_coverage(original)
        payload = json.dumps(result)
        for text in ['PRIVATE_USER_QUESTION', 'PRIVATE_SEARCH_TEXT', 'PRIVATE_CURSOR', 'PRIVATE_SOURCE_BODY']:
            self.assertNotIn(text, payload)
        self.assertEqual(original, before)
        result['lanes'][0]['warnings'].append('changed output')
        self.assertEqual(original, before)

    def test_known_counter_semantics_and_error_are_retained_without_claiming_completeness(self):
        result = coverage.build_search_coverage(query())
        row = result['lanes'][0]
        self.assertEqual([row[k] for k in ['found', 'processed', 'parsed', 'excluded', 'remaining']], [12, 5, 4, 1, 7])
        self.assertEqual(row['errors'][0]['category'], 'network_error')
        self.assertTrue(row['errors'][0]['retryable'])
        self.assertEqual(result['recorded_status'], 'partial')
        self.assertFalse(row['complete'])
        self.assertEqual(result['limits']['requests'], 18)
        self.assertEqual(result['as_of'], '2026-12-04T17:56:49Z')
        self.assertEqual(result['cutoff'], '2026-12-04')
        self.assertFalse(result['independent_source_check_performed'])

    def test_duplicate_saved_projections_are_not_concatenated(self):
        value = query()
        value['source_inventory']['retrieval_coverage']['streams'] = copy.deepcopy(value['integration_research']['coverage'])
        value['retrieval_evidence'] = dict(schema='retrieval-evidence-candidates/1', retrieval_schema='retrieval-coverage/1',
                                           coverage=copy.deepcopy(value['integration_research']['coverage']))
        result = coverage.build_search_coverage(value)
        self.assertEqual(len(result['lanes']), 1)
        self.assertEqual(result['lanes'][0]['provenance']['input_path'], '/integration_research/coverage/0')
        self.assertTrue(result['warnings'])

    def test_supported_inventory_fallback_keeps_recorded_shape(self):
        value = query()
        integrated = value.pop('integration_research')
        inventory = value['source_inventory']['retrieval_coverage']
        inventory.update(streams=integrated['coverage'], sources=integrated['sources'],
                         unique_records=4, status='partial')
        result = coverage.build_search_coverage(value)
        self.assertEqual(result['counts']['unique_records'], 4)
        self.assertIsNone(result['counts']['records_observed'])
        self.assertEqual(result['lanes'][0]['provenance']['input_path'], '/source_inventory/retrieval_coverage/streams/0')

    def test_unknown_denominator_does_not_relabel_native_numbers(self):
        value = query()
        value['integration_research']['coverage'][0]['denominator'] = 'catalog URLs'
        result = coverage.build_search_coverage(value)
        self.assertEqual(result['lanes'][0]['counter_semantics'], 'unknown')
        for field in ['found', 'processed', 'parsed', 'excluded', 'remaining', 'pages']:
            self.assertIsNone(result['lanes'][0][field])
        self.assertTrue(result['warnings'])

    def test_legacy_counts_are_named_but_not_merged_with_retrieval(self):
        value = dict(source_coverage=[dict(source='ClinicalTrials.gov', status='ok', loaded=1, requested=1)],
                     coverage=[dict(country='JP', total=100, loaded=20, results_total=7, status='partial')])
        result = coverage.build_search_coverage(value)
        self.assertEqual(result['status'], 'recorded')
        self.assertEqual(result['legacy_channels'][0]['recorded_counts'], {'loaded': 1, 'requested': 1})
        self.assertEqual(result['legacy_channels'][1]['recorded_counts']['results_total'], 7)
        self.assertEqual(result['sources'], [])
        self.assertIsNone(result['counts']['unique_records'])
        for row in result['legacy_channels']:
            self.assertIsNone(row['found'])
            self.assertIsNone(row['processed'])
            self.assertIsNone(row['remaining'])

    def test_catalog_url_only_never_establishes_access_or_recall(self):
        result = coverage.build_search_coverage({'source_inventory': {'sources': [{'url': 'https://example.test/'}]}})
        self.assertEqual(result['status'], 'not_recorded')
        value = dict(source_inventory=dict(retrieval_coverage=dict(schema='retrieval-coverage/1',
                     sources=[dict(source='catalog entry', url='https://example.test/', total=999)])))
        result = coverage.build_search_coverage(value)
        self.assertIsNone(result['sources'][0]['unique_records'])
        self.assertIsNone(result['sources'][0]['found'])
        self.assertEqual(result['sources'][0]['counter_semantics'], 'unknown')
        self.assertIsNone(result['world_recall'])

    def test_malformed_counters_are_unknown_not_zero_or_boolean(self):
        value = query()
        value['integration_research']['counts'].update(unique_records=True, records_observed=-1, duplicates_collapsed=2.0)
        value['integration_research']['coverage'][0].update(found=True, processed=-1, excluded=2.5, remaining=float('nan'))
        value['integration_research']['limits']['profile']['seconds'] = 10 ** 1000
        result = coverage.build_search_coverage(value)
        for field in ['unique_records', 'records_observed', 'duplicates_collapsed']:
            self.assertIsNone(result['counts'][field])
        for field in ['found', 'processed', 'excluded', 'remaining']:
            self.assertIsNone(result['lanes'][0][field])
        self.assertIsNone(result['limits']['seconds'])
        json.dumps(result, allow_nan=False)

    def test_unsupported_schemas_do_not_supply_normalized_counts(self):
        value = query()
        value['integration_research']['schema'] = 'unrecognized/2'
        value['source_inventory']['retrieval_coverage']['schema'] = 'source-catalog/1'
        result = coverage.build_search_coverage(value)
        self.assertEqual(result['status'], 'not_recorded')
        self.assertEqual(result['lanes'], [])
        self.assertEqual(result['sources'], [])
        self.assertIsNone(result['counts']['unique_records'])

    def test_publication_screening_counts_are_not_relabelled_as_scientific_success(self):
        value = query()
        value['publication_evidence'] = dict(schema='primary-publication-evidence/1', accepted=[{}], held=[{}, {}],
            acquisition=dict(schema='primary-publication-acquisition/1', status='acquired',
                selected_pmids=['123', '456', '789'], deferred_pmids=['999'], network_requests=1))
        result = coverage.build_search_coverage(value)['publication_screening']
        self.assertEqual(result['selected_identifier_count'], 3)
        self.assertEqual(result['deferred_identifier_count'], 1)
        self.assertEqual(result['accepted_record_count'], 1)
        self.assertEqual(result['held_record_count'], 2)
        self.assertIn('held is not negative efficacy', result['count_semantics'])
        self.assertNotIn('recall', result)

    def test_output_is_bounded_and_truncation_is_explicit(self):
        value = query()
        row = value['integration_research']['coverage'][0]
        row['warnings'] = ['x' * 1000] * 20
        row['errors'] = [dict(message='x' * 1000)] * 20
        value['integration_research']['coverage'] = [copy.deepcopy(row) for _ in range(200)]
        value['integration_research']['sources'] *= 100
        result = coverage.build_search_coverage(value)
        self.assertEqual(len(result['lanes']), coverage.MAX_LANES)
        self.assertEqual(len(result['sources']), coverage.MAX_SOURCES)
        self.assertEqual(len(result['lanes'][0]['warnings']), coverage.MAX_NOTICES)
        self.assertEqual(len(result['lanes'][0]['errors']), coverage.MAX_NOTICES)
        self.assertTrue(result['projection']['truncated']['lanes'])
        self.assertTrue(result['projection']['truncated']['sources'])
        self.assertTrue(result['projection']['truncated']['text_fields'])
        self.assertLessEqual(len(result['lanes'][0]['warnings'][0]), coverage.MAX_TEXT)

    def test_sha_and_empty_inputs(self):
        self.assertEqual(coverage.build_search_coverage(None)['status'], 'not_recorded')
        self.assertIsNone(coverage.build_search_coverage({})['question_sha256'])
        self.assertEqual(coverage.build_search_coverage({}, question_sha256='A' * 64)['question_sha256'], 'a' * 64)
        for bad in ['bad', 1, False, 'a' * 63]:
            with self.assertRaises(ValueError):
                coverage.build_search_coverage({}, question_sha256=bad)

    def test_projection_module_has_no_runtime_imports_or_io_calls(self):
        tree = ast.parse(inspect.getsource(coverage))
        imports = []
        calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                calls.append(node.func.id)
        self.assertLessEqual(set(imports), {'math', 're', 'itertools'})
        self.assertTrue(set(calls).isdisjoint({'open', 'exec', 'eval', '__import__'}))


if __name__ == '__main__':
    unittest.main()
