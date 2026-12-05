import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import quality_company_comparison as company


class CompanyComparisonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = company.build()
        cls.rows = {r['id']: r for r in cls.report['rows']}

    def test_denominators_and_raw_exclusion(self):
        s = self.report['summary']
        self.assertEqual(len(self.rows), 11)
        self.assertEqual([s['strict_reconstruction'][key] for key in
                          ('total','eligible','scored','matched','abstained')], [11,10,8,7,2])
        self.assertEqual(s['always_continue_same_cases']['matched'], 5)
        self.assertEqual(s['always_continue_all']['matched'], 6)
        self.assertEqual(self.rows['SOL']['inclusion'], 'excluded')
        self.assertIn('source_overlap', self.rows['SOL']['exclusion'])
        self.assertTrue(self.report['source_journal']['reconciled'])

    def test_matrix_rows_are_observed_actions(self):
        s = self.report['summary']['strict_reconstruction']
        self.assertEqual(s['matrix'], {
            'continue': {'continue':4,'stop':1,'abstain':1},
            'stop': {'continue':0,'stop':3,'abstain':1}})
        self.assertEqual(self.rows['ELE']['strict']['classification'], 'mismatch')
        self.assertIsNone(self.rows['OCA']['strict']['prediction'])

    def test_public_dates_and_territory(self):
        d = self.rows['DON']
        self.assertEqual((d['journal_date'],d['action_public_date'],d['territory']),
                         ('2023-08-18','2023-09-26','JP'))
        self.assertEqual([self.rows['OCA'][k] for k in ('action_date','action_public_date','journal_date')],
                         ['2019-09-26','2019-09-27','2019-11-05'])
        self.assertEqual(self.rows['ELE']['action_date'], '2023-12-21')
        self.assertEqual(self.rows['BEL']['action_date'], '2022-11-18')
        self.assertEqual(self.rows['GSK']['action_date'], '2022-09-02')
        self.assertIsNone(self.rows['GAN']['action_date'])
        self.assertTrue(all(r['internal_decision_date'] is None for r in self.rows.values()))
        self.assertLess(self.rows['LEC']['preannouncement']['date'], self.rows['LEC']['cutoff'])
        self.assertEqual(self.rows['AMX']['preannouncement']['status'], 'conditional')
        self.assertIn('США', self.rows['DON']['preannouncement']['note'])

    def test_cutoff_projects_inputs_before_labels_and_rejects_future_dates(self):
        raw = json.loads((Path(company.ROOT)/'historical_inputs.json').read_text())[0]
        self.assertEqual(company.policy_replay(raw), self.rows[raw['id']]['policy_replay'])
        poisoned = dict(raw, outcome=1, decision_at='2030-10-10', policy='license')
        self.assertEqual(company.policy_replay(raw), company.policy_replay(poisoned))
        future = copy.deepcopy(raw)
        future['source']['date'] = '2099-01-01'
        with patch.object(company.decision_policy_v2, 'evaluate', side_effect=AssertionError):
            result = company.policy_replay(future)
        self.assertEqual(result['classification'], 'unscored')
        self.assertIsNone(result['input_digest'])

    def test_current_policy_really_runs_and_archive_admission_is_separate(self):
        raw = json.loads((Path(company.ROOT)/'historical_inputs.json').read_text())[0]
        actual_evaluate = company.decision_policy_v2.evaluate
        with patch.object(company.decision_policy_v2, 'evaluate', wraps=actual_evaluate) as called:
            replay = company.policy_replay(raw)
        self.assertEqual(called.call_count, 1)
        self.assertEqual(replay['method'], 'MCDA-v2.1')
        self.assertFalse(replay['as_of_archive_admitted'])
        self.assertEqual(replay['eligible_routes'], [])
        s = self.report['summary']
        self.assertEqual([s['policy_replay'][k] for k in ('eligible','scored','abstained')], [10,0,10])
        self.assertIsNone(s['policy_replay']['agreement'])
        self.assertEqual(s['archived_pre_event_predictions'], 0)
        self.assertEqual(self.report['controls']['archive_audit']['exclusions'], {'missing_prediction_record':10})

    def test_paired_uncertainty_and_sensitivity(self):
        paired = self.report['summary']['paired']
        self.assertEqual([paired[k] for k in ('scored','wins','losses','ties','delta','exact_p_two_sided')],
                         [8,3,1,4,.25,.625])
        self.assertLess(paired['ci95'][0], 0)
        self.assertGreater(paired['ci95'][1], .25)
        empty = company.paired_comparison([])
        self.assertEqual((empty['delta'], empty['ci95'], empty['exact_p_two_sided']), (None,[None,None],None))
        sensitivities = {x['id']: x for x in self.report['controls']['sensitivity']}
        self.assertEqual(sensitivities['without_all_target_hints']['strict']['eligible'], 3)
        self.assertEqual(sensitivities['same_day_included_diagnostic']['strict']['matched'], 8)
        self.assertEqual(self.report['controls']['duplicate_check']['added_eligible'], 0)

    def test_groups_partition_eligible_and_deep_examples_do_not_count(self):
        controls = self.report['controls']
        for field in ('by_company','by_action_type'):
            self.assertEqual(sum(r['strict']['eligible'] for r in controls[field]), 10)
            self.assertEqual(sum(r['strict']['matched'] for r in controls[field]), 7)
        self.assertEqual(self.report['summary']['strict_reconstruction']['total'], 11)
        validation = controls['deep_case_validation']
        self.assertEqual((validation['valid'],validation['historical_examples'],validation['outside_sample']),
                         (True,6,2))
        self.assertTrue(validation['baseline_match'])
        self.assertTrue(all(c['validated'] for c in self.report['deep_cases']))
        for deep in self.report['deep_cases']:
            self.assertFalse(deep['adds_observation'])

    def test_later_report_of_private_meeting_stays_out_of_the_input(self):
        bel = self.rows['BEL']
        self.assertEqual(bel['later_disclosed_discussions'][0]['date'], '2022-11-02')
        self.assertEqual(bel['preannouncement']['status'], 'unknown')
        self.assertIsNone(bel['internal_decision_date'])
        variants = {x['id']:x for x in self.report['controls']['sensitivity']}
        remaining = variants['without_public_hints_or_prior_private_discussions']['strict']
        self.assertEqual((remaining['eligible'],remaining['scored'],remaining['matched']), (2,1,1))

    def test_alias_event_does_not_add_a_vote_and_conflicting_duplicates_are_excluded(self):
        original = self.rows['LEC']
        alias = dict(copy.deepcopy(original), id='LEC-copy', asset=' lecanemab ')
        rows = copy.deepcopy([alias,original])
        company.admit_unique_events(rows)
        self.assertEqual([r['id'] for r in rows if r['inclusion']=='eligible'], ['LEC'])
        alias['outcome'] = -1
        rows = copy.deepcopy([original,alias])
        company.admit_unique_events(rows)
        self.assertTrue(all('conflicting_duplicate_event' in r['exclusion'] for r in rows))
        self.assertTrue(all(r['strict']['classification']=='unscored' for r in rows))

    def test_changed_outcome_never_reaches_policy_and_stale_review_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory/'fixtures').mkdir()
            for filename in ('historical_inputs.json','historical_labels.json','atlas_data.json',
                             'fixtures/quality_company_cases.json'):
                shutil.copyfile(company.ROOT/filename,directory/filename)
            label_path = directory/'historical_labels.json'
            labels = json.loads(label_path.read_text())
            labels['company']['ELE']['outcome'] = -1
            label_path.write_text(json.dumps(labels,ensure_ascii=False))
            changed = company.build(directory)
        self.assertFalse(changed['source_journal']['reconciled'])
        self.assertFalse(changed['controls']['deep_case_validation']['baseline_match'])
        self.assertEqual(changed['controls']['policy_inputs']['prelabel_result_digest'],
                         self.report['controls']['policy_inputs']['prelabel_result_digest'])
        self.assertTrue(all(r['action_public_date'] is None for r in changed['rows']))

    def test_deep_card_with_future_signal_or_missing_action_does_not_verify(self):
        row = dict(id='DEMO', cutoff='2024-01-01', action_date='2024-03-01',
                   classification='unscored', sources=[
                       dict(role='signal', date='2024-04-01', url='https://example.org/a')])
        cards, checks = company.validate_deep({'cases':[row]}, self.rows)
        self.assertFalse(checks['valid'])
        self.assertFalse(cards[0]['validated'])
        self.assertIn('signal_after_cutoff', cards[0]['validation_errors'])
        self.assertIn('missing_action_reference', cards[0]['validation_errors'])


if __name__ == '__main__':
    unittest.main()
