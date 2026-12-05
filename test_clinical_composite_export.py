"""Composite export must reject stale clinical context before graph serialization.

Synthetic transport fixtures only; no patient, efficacy or commercial facts.
"""
from copy import deepcopy
from io import BytesIO
import json
import socket
import sqlite3
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import decision_hub as hub
import dossier_export
import scientific_source_export as source_export
import test_scientific_source_export as source_tests


MARKER = 'ENGINEERING_GRAPH_SENTINEL'


class ClinicalCompositeExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(socket.socket, 'connect', side_effect=AssertionError('network disabled')), \
             patch.object(sqlite3, 'connect', side_effect=AssertionError('database disabled')):
            source_tests.OrdinaryExportHook.setUpClass()
        cls.original_card = deepcopy(source_tests.OrdinaryExportHook.card)
        cls.original_graph = deepcopy(source_tests.OrdinaryExportHook.graph)
        cls.original_graph['nodes'].append(dict(id='engineering-number', type='Calculation',
            version=1, status='calculated', label=MARKER,
            data=dict(value=123456.789, reason='Engineering sentinel, not clinical evidence')))

    def setUp(self):
        self.enterContext(patch.object(socket.socket, 'connect', side_effect=AssertionError('network disabled')))
        self.enterContext(patch.object(socket, 'create_connection', side_effect=AssertionError('network disabled')))
        self.enterContext(patch.object(sqlite3, 'connect', side_effect=AssertionError('database disabled')))
        self.card = deepcopy(self.original_card)
        self.graph = deepcopy(self.original_graph)

    def assert_rejected_before_serialization(self, card, graph=None):
        graph = self.graph if graph is None else graph
        before = deepcopy(card)
        verdict = source_export.clinical_status(card)
        self.assertTrue(verdict['present'])
        self.assertFalse(verdict['valid'])
        with patch.object(dossier_export.csv, 'writer', side_effect=AssertionError('CSV must not be constructed')) as csv, \
             patch.object(dossier_export, 'dump', side_effect=AssertionError('JSON must not be serialized')) as dump, \
             patch.object(dossier_export, 'ZipFile', side_effect=AssertionError('Archive must not be constructed')) as archive, \
             patch.object(dossier_export, 'db', side_effect=AssertionError('No database persistence')) as database:
            with self.assertRaisesRegex(ValueError, 'clinical_dossier_export_requires_rebuild'):
                dossier_export.render(graph['asset_id'], graph, decision_card=card)
            with self.assertRaisesRegex(ValueError, 'clinical_dossier_export_requires_rebuild'):
                dossier_export.build_archive(graph, decision_card=card)
        for call in (csv, dump, archive, database):
            call.assert_not_called()
        self.assertEqual(card, before)

    def test_valid_matched_card_retains_graph_and_scientific_sections(self):
        self.assertTrue(source_export.clinical_status(self.card)['valid'])
        before_card, before_graph = deepcopy(self.card), deepcopy(self.graph)
        files = dossier_export.render(self.graph['asset_id'], self.graph, decision_card=self.card)
        self.assertIn('HR 0.62', files['dossier.html'].decode())
        self.assertIn('PMID 900000001', files['dossier.md'].decode())
        for name in ('dossier.html', 'knowledge.csv', 'knowledge.json'):
            self.assertIn(MARKER.encode(), files[name])
        manifest, raw = dossier_export.build_archive(self.graph, decision_card=self.card)
        with ZipFile(BytesIO(raw)) as archive:
            self.assertEqual(archive.read('knowledge.json'), files['knowledge.json'])
            self.assertEqual(archive.read('dossier.md'), files['dossier.md'])
        self.assertIn('dossier.md', manifest['members'])
        self.assertEqual(self.card, before_card)
        self.assertEqual(self.graph, before_graph)

    def test_resealed_trace_does_not_authorize_changed_clinical_context(self):
        for field in ('population', 'identity', 'source_version'):
            with self.subTest(field=field):
                card = deepcopy(self.original_card)
                if field == 'population':
                    card['conditions'] = ['Unrelated engineering population']
                elif field == 'identity':
                    card['name'] = 'Unrelated engineering product'
                else:
                    card['evidence']['studies'] = [{'nct': 'NCT00000001', 'source_version': '2011-01-01'}]
                hub.seal_research_trace(card)  # Integrity of a new trace does not validate old claims.
                self.assertEqual(card['trace'], hub.trace(card))
                self.assertEqual(card['research_trace'], hub.research_trace(card))
                self.assert_rejected_before_serialization(card)

    def test_malformed_clinical_contract_is_not_legacy_export(self):
        for value in ('corrupted', '', [], ['corrupted'], False, 42):
            with self.subTest(value=value):
                card = deepcopy(self.original_card)
                card['clinical_intelligence'] = value
                self.assert_rejected_before_serialization(card)

    def test_missing_or_null_contract_with_retained_trace_is_rejected(self):
        for null_value in (False, True):
            with self.subTest(null_value=null_value):
                card = deepcopy(self.original_card)
                if null_value:
                    card['clinical_intelligence'] = None
                else:
                    del card['clinical_intelligence']
                self.assert_rejected_before_serialization(card)

    def test_invalid_card_is_rejected_before_reading_graph_nodes(self):
        class UnreadableNodes:
            def __iter__(self):
                raise AssertionError('Graph nodes must not be visited')
        self.card['conditions'] = ['Changed engineering population']
        self.graph['nodes'] = UnreadableNodes()
        self.assert_rejected_before_serialization(self.card)

    def test_graph_only_legacy_path_remains_explicitly_separate(self):
        before = deepcopy(self.graph)
        with patch.object(source_export, 'clinical_status', side_effect=AssertionError('No supplied clinical card')):
            files = dossier_export.render(self.graph['asset_id'], self.graph)
            manifest, raw = dossier_export.build_archive(self.graph)
        self.assertEqual(set(files), {'knowledge.csv', 'dossier.html', 'knowledge.json', 'sources.json'})
        self.assertEqual(json.loads(files['knowledge.json']), self.graph)
        self.assertNotIn('dossier.md', manifest['members'])
        with ZipFile(BytesIO(raw)) as archive:
            self.assertNotIn('dossier.md', archive.namelist())
        self.assertEqual(self.graph, before)


if __name__ == '__main__':
    unittest.main()
