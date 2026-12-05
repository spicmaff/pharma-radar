"""Regressions for archive immutability, scoped ranking and identity."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import decision_hub as hub
from fast_gate import screen


class DossierAdmission(unittest.TestCase):
    def test_completed_previous_version_is_read_only(self):
        items = [{'name': 'A', 'kind': 'molecule'}]
        query = {'id': '1' * 32, 'items': items}
        with TemporaryDirectory() as tmp, patch.object(hub, 'ROOT', Path(tmp)):
            old = {'state': 'done', 'version': 'v5.3', 'hash': hub.digest(items), 'rows': []}
            hub.save(hub.ledger(query['id']) / 'status.json', old)
            with patch.object(hub, 'VERSION', 'acceptance-test'), patch.object(hub.QUEUE, 'submit') as submit:
                self.assertEqual(hub.ensure(query)['state'], 'done')
                submit.assert_not_called()

    def test_documented_alias_and_scope(self):
        names = ['Pembrolizumab', 'pembrolizumab', 'Keytruda', 'MK-3475', 'Keytruda Qlex', 'Pembrolizumab 50 mg']
        items = [{'name': n, 'kind': 'molecule'} for n in names]
        groups, _, _ = hub.identify(items, as_of='2026-01-01')
        self.assertEqual(len(groups), 3)
        asset = next(g for g in groups if len(g['indices']) == 4)
        self.assertEqual(asset['identity_evidence']['scope'], 'active_moiety')
        self.assertTrue(asset['identity_evidence']['url'].startswith('https://'))
        old, _, _ = hub.identify(items, as_of='2010-01-01')
        self.assertEqual(len(old), 5)
        for g in old:
            self.assertFalse(g.get('identity_evidence'))

    def test_nominal_significance_cannot_raise_component(self):
        stats = dict(primary_planned=1, randomized=True, comparator=True, primary_numeric=1,
                     comparative_analyses=1, nominal_p_lt_005=1, safety_reported=True)
        row = dict(nct='NCT00000001', role='EXPERIMENTAL', phase='PHASE3', status_trial='COMPLETED', metrics=stats)
        event = dict(nct=row['nct'], status='COMPLETED', event='trial_results')
        result = hub.judge({'aliases':['A']}, [event], [row], {'metrics':{}, 'status':'empty'},
                           {'regulatory':{'metrics':{}}}, {}, 'molecule', {row['nct']:'EXPERIMENTAL'},
                           {row['nct']:{'interventions':[{'role':'EXPERIMENTAL'}]}})
        self.assertEqual(result[2]['bucket'], 'watch')

    def test_registry_notice_is_not_generic_market_authorization(self):
        for kind,bucket in [('withdrawal','hold'),('refusal','hold'),('application_acceptance','watch'),
                            ('marketing_authorization','license'),('new_indication','license')]:
            event = dict(event='regulatory', countries=['JP'], regulatory_class=kind, status='published')
            _, metrics, queued = hub.judge({'aliases':['Example']},[event],[],{'metrics':{}},
                                         {'regulatory':{'metrics':{}}},{},'molecule',{}, {})
            with self.subTest(kind=kind):
                self.assertEqual(queued['bucket'],bucket)
                self.assertFalse(queued['authorized'])
                self.assertIsNone(metrics['regulatory'])

    def test_evidence_supports_review_in_its_own_study_only(self):
        import decision_clinic
        from decision_policy_v2 import evaluate
        from dossier_evidence import build
        from test_candidate_arm_scope import trial
        from test_decision_clinic import N, DATE
        raw, outcome = trial()
        outcome['analyses'][0]['groupIds'] = ['0','2']
        study = decision_clinic._parse(raw,N,DATE)
        row = dict(decision_clinic.summarize(study,'Candidate'), nct=N, role='EXPERIMENTAL', conditions=study['conditions'])
        data = build({'key':'asset','name':'Candidate'}, [row], {N:study}, {}, N, DATE)
        q = evaluate({'economics':100},{},evidence=data)
        self.assertIn('comparative_review',q['eligible_routes'])
        self.assertEqual(q['evidence_gates']['benefit']['status'],'unknown')
        self.assertNotIn('license_import',q['eligible_routes'])
        self.assertIsNone(q['leader'])
        self.assertTrue(all(c['source']['locator'].startswith('resultsSection.') for c in data['claims']))
        elsewhere = evaluate({}, {}, evidence=dict(data,focus='NCT99999999'))
        self.assertEqual(elsewhere['eligible_routes'],[])
        early = build({'key':'asset','name':'Candidate'},[row],{N:study},{},N,'2000-01-01')
        self.assertEqual(early['claims'],[])

    def test_short_issue_preserves_order_and_never_pads_low_evidence(self):
        def row(i,bucket):
            return dict(key=str(i),name='P'+str(i),title=bucket,why='test',bucket=bucket)
        rows=[row(i,'review') for i in range(7)]+[row(8,'hold')]
        self.assertEqual(hub.review_queue(rows)['eligible'],7)
        self.assertEqual([x['key'] for x in hub.review_queue(rows)['selected']],list('01234'))
        self.assertEqual(hub.review_queue([rows[-1]])['selected'],[])

    def test_source_revision_invalidates_only_that_trial(self):
        with TemporaryDirectory() as tmp, patch.object(hub, 'ROOT', Path(tmp)):
            with patch('decision_clinic.fetch', side_effect=lambda n,c,h: dict(nct=n, revision=h)) as read:
                hub.getstudy('NCT00000001','2026-01-01','r1')
                hub.getstudy('NCT00000002','2026-01-01','r1')
                self.assertEqual(hub.getstudy('NCT00000001','2026-01-01','r2')['revision'],'r2')
                hub.getstudy('NCT00000002','2026-01-01','r1')
                self.assertEqual(read.call_count,3)

    def test_early_phase_first_event_gets_full_review(self):
        event = {'event':'trial_first', 'status':'RECRUITING', 'phase':'PHASE1 / PHASE2'}
        result = screen('new-first-dose', [event], {'n':'EXPERIMENTAL'}, [{'status_trial':'RECRUITING'}])
        self.assertTrue(result['deep'])
        self.assertFalse(result['audit'])


if __name__ == '__main__':
    unittest.main()
