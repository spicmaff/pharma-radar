"""Offline intermodule regression tests; generated records are ENGINEERING FIXTURES.

The caller supplies isolated RADAR_DATA and disables network/models before import.
No fixture is medical evidence or a measured scientific-recall result.
"""
from collections import OrderedDict
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import decision_context
import decision_lit_depth as depth
import decision_lit_search as lit
import decision_papers as papers
import integration_research as integration
from retrieval_coverage.models import Page, Record, SourceError

END = '2025-06-01'
NCT = 'NCT09999991'


class SearchFixture:
    version = 'ENGINEERING_FIXTURE_1'
    capabilities = ['search', 'cursor_pagination']

    def __init__(self):
        self.calls = {'search': [], 'references': [], 'fulltext': []}

    def search(self, query, cursor=None):
        self.calls['search'].append((copy.deepcopy(query.to_dict()), cursor))
        number = 0 if cursor is None else cursor
        pmid = str(900000001 + number)
        row = Record('europe_pmc', 'MED:' + pmid, 'publication',
                     'ENGINEERING FIXTURE Trialdrug response',
                     'https://example.test/article/' + pmid,
                     identifiers={'pmid': [pmid], 'pmcid': ['PMC' + pmid]},
                     abstract='ENGINEERING FIXTURE ONLY; no medical inference.',
                     metadata={'is_open_access': True}, dates={'published': '2024-01-01'})
        return Page([row], total=2, exhausted=number == 1,
                    next_cursor=1 if number == 0 else None)

    def unrelated_side_effect(self):
        raise AssertionError('Unrelated adapter method must never be exposed/called')


class EuropePMCFixture(SearchFixture):
    capabilities = SearchFixture.capabilities + ['references', 'fulltext']

    def references(self, record, page=1, page_size=100, direction='references'):
        self.calls['references'].append((record.source_id, direction, page, page_size))
        pmid = '900000101' if direction == 'references' else '900000102'
        row = Record('europe_pmc', 'MED:' + pmid, 'publication',
                     'ENGINEERING FIXTURE related document',
                     'https://example.test/reference/' + pmid, identifiers={'pmid': [pmid]})
        return Page([row], total=1, exhausted=True)

    def fulltext(self, record):
        self.calls['fulltext'].append(record.source_id)
        return Record('europe_pmc', 'PMC900000001', 'fulltext',
                      'ENGINEERING FIXTURE open text', 'https://example.test/fulltext/PMC900000001',
                      identifiers={'pmcid': ['PMC900000001']},
                      metadata={'extraction_scope': 'fixture', 'no_claim_validation': True})


class BlockedFulltextFixture(EuropePMCFixture):
    def fulltext(self, record):
        self.calls['fulltext'].append(record.source_id)
        raise SourceError('ENGINEERING FIXTURE restricted fulltext', category='restricted')


class RetrievalInteropTests(unittest.TestCase):
    def setUp(self):
        data = Path(os.environ['RADAR_DATA'])
        data.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='retrieval-interop-', dir=data)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        cache = patch.object(depth, '_PAGE_CACHE', OrderedDict())
        cache.start()
        self.addCleanup(cache.stop)

    def record(self):
        return dict(id='a' * 32, speed='deep', question='PRIVATE FIXTURE MUST NOT LEAVE',
                    semantic_query=dict(status='admitted', retrieval=dict(
                        text='Trialdrug', countries=[], phases=[],
                        start='2020-01-01', end=END, date_field='updated')))

    def ordinary(self, adapter):
        original = self.record()
        output = integration.enrich_query(original, directory=self.root,
                    adapters={'europe_pmc': adapter}, network=False)
        self.assertEqual(original, self.record())
        self.assertEqual(output['integration_research']['network_requests'], 0)
        return output

    def test_ordinary_deep_enriches_links_and_fulltext_preserving_remaining(self):
        adapter = EuropePMCFixture()
        output = self.ordinary(adapter)
        self.assertEqual(len(adapter.calls['search']), 2)
        self.assertEqual({row[1] for row in adapter.calls['references']}, {'references', 'citations'})
        self.assertEqual(len(adapter.calls['fulltext']), 1)
        self.assertTrue(all(q['date_field'] == 'published' for q, _ in adapter.calls['search']))
        receipt = output['integration_research']
        self.assertEqual(receipt['status'], 'partial')
        remaining = receipt['limits']['remaining']
        self.assertEqual((remaining['citation_seeds_scheduled'], remaining['remaining_citation_seeds']), (1, 1))
        self.assertEqual((remaining['open_fulltext_seeds_scheduled'], remaining['remaining_open_fulltext_seeds']), (1, 1))
        stages = [row['stage'] for row in receipt['coverage']]
        self.assertEqual(stages.count('citation_chaining'), 2)
        self.assertEqual(stages.count('open_fulltext'), 1)
        self.assertTrue(all(row['remaining'] == 0 for row in receipt['coverage']))

    def test_search_only_adapter_does_not_advertise_optional_or_unrelated_methods(self):
        adapter = SearchFixture()
        wrapper = integration.LiteratureDateAdapter('europe_pmc', adapter, {})
        self.assertEqual(getattr(wrapper, 'capabilities', None), adapter.capabilities)
        self.assertFalse(hasattr(wrapper, 'references'))
        self.assertFalse(hasattr(wrapper, 'fulltext'))
        self.assertFalse(hasattr(wrapper, 'unrelated_side_effect'))
        output = self.ordinary(adapter)
        remaining = output['integration_research']['limits']['remaining']
        self.assertEqual(remaining['citation_seeds_scheduled'], 0)
        self.assertEqual(remaining['remaining_citation_seeds'], 2)
        self.assertEqual(output['integration_research']['status'], 'partial')

    def test_fulltext_access_error_remains_visible_and_partial(self):
        adapter = BlockedFulltextFixture()
        output = self.ordinary(adapter)
        self.assertEqual(len(adapter.calls['fulltext']), 1)
        receipt = output['integration_research']
        self.assertEqual(receipt['status'], 'partial')
        lane = next(row for row in receipt['coverage'] if row['stage'] == 'open_fulltext')
        self.assertFalse(lane['complete'])
        self.assertTrue(lane['errors'])
        self.assertEqual(lane['processed'], 0)

    def scope(self, mode='deep'):
        question = decision_context.query(dict(speed=mode, params={'text': 'Bladder Cancer'}), END)
        return dict(query=question,
                    candidate=dict(key='fixture', name='Trialdrug', kind='molecule', aliases=['Trialdrug']),
                    ncts=[NCT], conditions=['Bladder Cancer'],
                    study_conditions={NCT: ['Bladder Cancer']}, cohort_status={NCT: 'in_scope'})

    def provider(self, budget, provider, stage, plan, end, limit):
        budget.take()
        if stage == 'registry':
            return [], 0, 0
        start = plan.get('_offset', 0)
        rows = [dict(pmid=str(910000000 + i), date='2024-01-01', indexed='2024-01-03',
                     journal='ENGINEERING FIXTURE', registry=[NCT],
                     title='Trialdrug in bladder cancer',
                     abstract='ENGINEERING FIXTURE. Patients were randomized. The primary endpoint was overall survival.',
                     types=['Randomized Controlled Trial'])
                for i in range(start, min(420, start + limit))]
        return rows, 420, len(rows)

    def analyze(self, scope):
        return papers.analyze('Trialdrug', [NCT], ['Bladder Cancer'], END, scope=scope)

    def test_deep_initial_dispatch_uses_full_budget_and_preserves_requested_mode(self):
        scope = self.scope()
        before = copy.deepcopy(scope)
        with patch.object(lit, '_read', side_effect=self.provider):
            result = self.analyze(scope)
        self.assertNotEqual(result['status'], 'invalid')
        search = result['search']
        self.assertEqual((search['requested_mode'], search['effective_mode']), ('deep', 'full'))
        self.assertEqual(search['mode'], 'full')
        self.assertEqual(search['limits']['max_requests'], 18)
        self.assertEqual(search['limits']['deadline_s'], 80)
        self.assertEqual(search['limits']['max_records'], 384)
        self.assertEqual(search['limits']['pages_per_query'], 10)
        self.assertLessEqual(search['requests'], 18)
        self.assertEqual(search['depth']['remaining'], 100)
        self.assertFalse(search['depth']['exhaustive'])
        self.assertTrue(search['depth']['resume_token'])
        self.assertEqual(scope, before)

    def test_deep_initial_to_adaptive_deepen_advances_without_rewriting_scope(self):
        scope = self.scope()
        original = copy.deepcopy(scope)
        with patch.object(lit, '_read', side_effect=self.provider):
            initial = self.analyze(scope)
            saved = copy.deepcopy(initial)
            advanced = lit.deepen(initial, scope, [], gap={'code': 'incomplete_search'})
        self.assertIn(advanced['deepening']['status'], ('found', 'no_new'))
        step = advanced['deepening']
        self.assertEqual((step['requested_mode'], step['effective_mode']), ('deep', 'full'))
        self.assertLessEqual(step['requests'], 4)
        self.assertEqual(advanced['search']['depth']['remaining'], 68)
        self.assertEqual([row['offset'] for row in step['pages']], [320])
        self.assertEqual(initial, saved)
        self.assertEqual(scope, original)

    def test_deep_serialized_checkpoint_continues_under_original_page_cap(self):
        scope = self.scope()
        with patch.object(lit, '_read', side_effect=self.provider):
            initial = self.analyze(scope)
            self.assertIn('depth', initial.get('search', {}))
            cursor = initial['search']['depth']['resume_token']
            saved = json.loads(json.dumps(initial))
            advanced = lit.continue_candidate(scope, saved, cursor, max_pages=2)
        step = advanced['continuation']
        self.assertEqual(step['status'], 'advanced')
        self.assertEqual((step['requested_mode'], step['effective_mode']), ('deep', 'full'))
        self.assertEqual(step['max_requests'], 6)
        self.assertLessEqual(step['requests'], 6)
        self.assertEqual([row['offset'] for row in step['pages']], [320, 352])
        self.assertEqual(step['remaining'], 36)
        self.assertNotEqual(step['next_token'], cursor)
        self.assertEqual(saved, initial)
        self.assertEqual(scope['query']['mode'], 'deep')

    def test_deep_resume_refuses_a_larger_page_budget(self):
        scope = self.scope()
        with patch.object(lit, '_read', side_effect=self.provider) as read:
            initial = self.analyze(scope)
            self.assertIn('depth', initial.get('search', {}))
            before = read.call_count
            cursor = initial['search']['depth']['resume_token']
            value = lit.continue_candidate(scope, initial, cursor, max_pages=4)
            self.assertEqual(value['continuation']['status'], 'invalid')
            self.assertEqual(value['continuation']['requests'], 0)
            self.assertEqual(read.call_count, before)

    def test_deep_provider_failure_stays_unknown_not_exhausted(self):
        def unavailable(budget, *args, **kwargs):
            budget.take()
            raise TimeoutError('ENGINEERING FIXTURE provider unavailable')
        with patch.object(lit, '_read', side_effect=unavailable):
            result = self.analyze(self.scope())
        self.assertNotEqual(result['status'], 'invalid')
        self.assertEqual(result['search']['requested_mode'], 'deep')
        self.assertTrue(result['search']['errors'])
        self.assertTrue(result['search']['depth']['remaining_unknown'])
        self.assertFalse(result['search']['depth']['exhaustive'])

    def test_unknown_mode_is_not_admitted_to_initial_adaptive_or_resume(self):
        scope = self.scope('unsupported')
        with patch.object(lit, '_read', side_effect=AssertionError('Unsupported mode must perform no IO')) as read:
            self.assertEqual(self.analyze(scope)['status'], 'invalid')
            follow = lit.deepen({}, scope, [], gap={'code': 'incomplete_search'})
            self.assertEqual(follow['deepening']['status'], 'skipped')
            resumed = lit.continue_candidate(scope, {}, None)
            self.assertEqual(resumed['continuation']['status'], 'skipped')
            self.assertEqual(read.call_count, 0)

    def test_fast_limits_and_full_limits_remain_unchanged(self):
        with patch.object(lit, '_read', side_effect=self.provider):
            fast = self.analyze(self.scope('fast'))
            full = self.analyze(self.scope('full'))
        self.assertEqual(fast['search']['limits']['max_requests'], 4)
        self.assertEqual(fast['search']['limits']['deadline_s'], 8)
        self.assertEqual(full['search']['limits']['max_requests'], 18)
        self.assertEqual(full['search']['limits']['deadline_s'], 80)
        self.assertEqual(full['search']['depth']['remaining'], 100)


if __name__ == '__main__':
    unittest.main()
