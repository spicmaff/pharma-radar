import unittest

from decision_export import action_guide, issuance_counts, protocol_panel


class IssuanceCountsTests(unittest.TestCase):
    def test_counts_events_rows_and_dossier_protocols_separately(self):
        first, second = 'NCT00000001', 'NCT00000002'
        items = [
            {'event_id': 'a', 'event': 'trial_results', 'nct': first, 'kind': kind}
            for kind in ('cell', 'molecule')
        ] + [
            {'event_id': 'b', 'event': 'trial_update', 'nct': second},
            {'event_id': 'c', 'event': 'regulatory'},
        ]
        status = {'state': 'done', 'done': 2, 'ncts': 2, 'rows': [{'ncts': [first]}, {'ncts': [first]}]}
        self.assertEqual(issuance_counts({'items': items}, status),
                         {'event_rows': 4, 'unique_events': 3, 'search_protocols': 2, 'dossier_protocols': 1})

    def test_missing_archive_fields_are_unknown_and_recorded_empty_is_zero(self):
        count = issuance_counts({'items': [{'event': 'trial_update'}]},
                                {'state': 'done', 'done': 1, 'ncts': 7, 'rows': [{'key': 'legacy'}]})
        self.assertEqual(count, {'event_rows': 1, 'unique_events': None, 'search_protocols': None,
                                 'dossier_protocols': None})
        self.assertEqual(issuance_counts({}, {'records': 12})['event_rows'], 12)
        empty = issuance_counts({'items': []}, {'state': 'done', 'done': 0, 'rows': []})
        self.assertEqual(set(empty.values()), {0})

    def test_protocol_warning_is_an_action_with_verifiable_source(self):
        nct = 'NCT00000001'
        data = {'nct': nct, 'status': 'needs_verification', 'registry_status': 'RECRUITING',
                'record_version': '2026-01-02', 'source_url': 'https://clinicaltrials.gov/study/'+nct,
                'status_locator': 'protocolSection.statusModule.overallStatus',
                'markers': [{'text': 'this example protocol', 'locator': 'protocolSection.descriptionModule.detailedDescription'}],
                'message': 'Текст представляет протокол как пример.', 'condition': 'Нужен датированный независимый источник.',
                'next_step': 'Запросить подтверждение у исследовательского центра.'}
        card = {'triage': {'bucket': 'resolve', 'action_code': 'verify_protocol_status', 'next_step': data['next_step']},
                'research_scope': {'protocol_checks': {nct: data}}}
        guide = action_guide(card)
        self.assertEqual(guide['label'], 'Проверить подлинность и статус протокола')
        self.assertEqual(guide['next'], data['next_step'])
        output = protocol_panel(card)
        for value in (nct,'RECRUITING',data['source_url'],data['record_version'],data['markers'][0]['text'],
                      data['condition'],data['next_step']):
            self.assertIn(value, output)
        self.assertEqual(protocol_panel({}), '')


if __name__ == '__main__':
    unittest.main()
