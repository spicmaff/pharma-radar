"""Export provenance regression using synthetic records, never model or network calls."""
from copy import deepcopy
from html.parser import HTMLParser
import unittest
from unittest.mock import patch

import execution_summary as summary


class ParsedExport(HTMLParser):
    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.text = []
        self.proofs = []
        self.depth = 0
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == 'details':
            self.depth += 1
            if self.depth == 2:
                self.proofs.append([])

    def handle_endtag(self, tag):
        if tag == 'details':
            self.depth -= 1

    def handle_data(self, data):
        self.text.append(data)
        if self.depth >= 2:
            self.proofs[-1].append(data)


class ExecutionExportProofTests(unittest.TestCase):
    def scientific_card(self, text='Synthetic output only'):
        request = dict(schema='science-tool-request/1', tool='fixture.calculate', inputs={'text': text})
        result = {'value': 2, 'description': text}
        response = dict(schema='science-runtime/1', ok=True, tool=request['tool'], result=result,
                        receipt=dict(tool=request['tool'], status='invoked', outcome='calculated',
                                     input_sha256=summary._digest(request), result_sha256=summary._digest(result)))
        return dict(science_requests=[request], scientific_tool_results=[response])

    def test_record_pointer_without_details_has_expandable_proof(self):
        card = {'research_plan': {'steps': [dict(tool='registry_archive', status='found', executed=False)]}}
        before = deepcopy(card)
        markup = summary.render_execution_summary(card)
        parsed = ParsedExport(markup)
        self.assertEqual(len(parsed.proofs), 1)
        self.assertIn('/research_plan/steps/0', ''.join(parsed.proofs[0]))
        self.assertIn('Использован сохранённый результат', ''.join(parsed.text))
        self.assertEqual(card, before)

    def test_full_hash_and_pointer_are_kept_with_escaped_existing_details(self):
        hostile = '<img src=x onerror="window.__export_injected=true"> & "quoted"'
        card = self.scientific_card(hostile)
        before = deepcopy(card)
        expected_hash = card['scientific_tool_results'][0]['receipt']['result_sha256']
        markup = summary.render_execution_summary(card)
        parsed = ParsedExport(markup)
        self.assertEqual(len(parsed.proofs), 1)
        visible = ''.join(parsed.proofs[0])
        self.assertIn('/scientific_tool_results/0', visible)
        self.assertIn(expected_hash, visible)
        self.assertEqual(len(expected_hash), 64)
        self.assertIn('<img src=x onerror=', visible)
        self.assertNotIn('img', [tag for tag, _ in parsed.tags])
        self.assertNotIn('script', [tag for tag, _ in parsed.tags])
        self.assertIn('&lt;img', markup)
        self.assertEqual(card, before)

    def test_details_clipping_does_not_clip_pointer_or_result_hash(self):
        card = self.scientific_card('Synthetic long value ' + 'x' * 17000)
        expected_hash = card['scientific_tool_results'][0]['receipt']['result_sha256']
        parsed = ParsedExport(summary.render_execution_summary(card))
        visible = ''.join(parsed.proofs[0])
        self.assertIn('/scientific_tool_results/0', visible)
        self.assertIn(expected_hash, visible)
        self.assertIn('Показан фрагмент; полная запись находится в данных досье.', visible)

    def test_projection_pointer_is_not_a_filesystem_path_url_or_secret_channel(self):
        baseline = summary.build_execution_summary({})
        for path in ('/mnt/private/operator.token', '/home/user/secret.txt', 'C:\\private\\operator.token',
                     'file:///home/user/operator.token', 'https://example.test/?token=do-not-export',
                     '/agent_research/sessions?token=do-not-export', '/agent_research/calls/operator.token',
                     '/research_plan/steps/<img src=x onerror=alert(1)>', '//agent_research/sessions',
                     '/research_plan/steps/0\nsecret'):
            with self.subTest(path=path):
                value = deepcopy(baseline)
                value['items'][0]['source_path'] = path
                with patch.object(summary, 'build_execution_summary', return_value=value):
                    parsed = ParsedExport(summary.render_execution_summary({}))
                self.assertEqual(parsed.proofs, [])
                self.assertNotIn(path, ''.join(parsed.text))
                self.assertNotIn('do-not-export', ''.join(parsed.text))

    def test_invalid_hash_does_not_become_exported_evidence(self):
        baseline = summary.build_execution_summary({})
        for invalid in ('a' * 63, 'a' * 65, 'not-a-digest-secret', '<script>bad()</script>', 'a' * 64 + '?token=private'):
            with self.subTest(invalid=invalid):
                value = deepcopy(baseline)
                value['items'][0]['result_sha256'] = invalid
                with patch.object(summary, 'build_execution_summary', return_value=value):
                    parsed = ParsedExport(summary.render_execution_summary({}))
                self.assertEqual(parsed.proofs, [])
                self.assertNotIn(invalid, ''.join(parsed.text))

    def test_missing_proof_is_not_invented_for_legacy_card(self):
        parsed = ParsedExport(summary.render_execution_summary({'key': 'synthetic-legacy'}))
        self.assertEqual(parsed.proofs, [])
        self.assertIn('Нет сведений о выполнении', ''.join(parsed.text))


if __name__ == '__main__':
    unittest.main()
