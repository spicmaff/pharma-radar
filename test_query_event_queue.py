"""Deterministic checks through query lookup and the ordinary portfolio identity queue."""
from datetime import date
import unittest
from unittest.mock import patch

import cn14
import decision_geo
import decision_hub
import query_engine
from test_quality_early import record


class EventQueue(unittest.TestCase):
    def lookup(self, question, records=None, national=None, fda=None):
        p = query_engine.params(question,date(2026,12,4))
        state = dict(question=question, phases=query_engine.early_phases(question))
        rows = records or []
        with patch('query_engine.store.db'), patch('query_engine.store.asset_list', return_value=[]), \
             patch('query_scan.scan', return_value=dict(items=[])), \
             patch('quality_early._page', return_value=dict(studies=rows, totalCount=len(rows))) as early, \
             patch('decision_geo._page', return_value=dict(studies=rows, totalCount=len(rows))) as geo, \
             patch('query_fda.fda', return_value=fda or dict(items=[], available=False, total=None)) as agency, \
             patch('cross14.sources', return_value=national or []):
            query_engine.lookup(state, p)
        return state, early, geo, agency

    def test_mixed_paths_and_one_identity_for_three_dates(self):
        row = record(phases=['PHASE1','PHASE2'], country='United States')
        st = row['protocolSection']['statusModule']
        st.update(studyFirstPostDateStruct={'date':'2026-11-01'},
                  resultsFirstPostDateStruct={'date':'2026-11-02'},
                  lastUpdatePostDateStruct={'date':'2026-11-29'})
        x, early, _, fda = self.lookup('Найди исследования I и II фазы и регистрационные события США за ноябрь 2026', [row])
        self.assertTrue(early.called)
        self.assertTrue(fda.called)
        self.assertEqual(x['query_spec']['phases'], ['PHASE1','PHASE2'])
        self.assertEqual(set(x['query_spec']['event_classes']), {'clinical','regulatory'})
        self.assertEqual({(r['event'],r['date']) for r in x['items']},
                         {('trial_first','2026-11-01'),('trial_results','2026-11-02'),('trial_update','2026-11-29')})
        self.assertEqual(len(x['event_ledger']), 3)
        groups, _, _ = decision_hub.identify(x['items'])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]['indices']), 3)

    def test_regulation_only_and_phase_only(self):
        _, early, geo, fda = self.lookup('Найди только регистрационные события США за ноябрь 2026')
        self.assertFalse(early.called or geo.called)
        self.assertTrue(fda.called)
        _, early, _, fda = self.lookup('Найди исследования II фазы США за ноябрь 2026')
        self.assertTrue(early.called)
        self.assertFalse(fda.called)

    def test_national_product_enters_queue_with_notice_date(self):
        with patch('cn14._read', side_effect=OSError):
            cn = cn14.fetch('2025-02-19','2025-02-19')
        cn['country']='CN'
        jp = dict(country='JP',source='UMIN-CTR',status='partial',records=[
            dict(id='UMIN000063859',title='Physician questionnaire',date='2025-02-19', country='JP',
                 url='https://center6.umin.ac.jp/cgi-open-bin/ctr_e/ctr_view.cgi?recptno=R000073086',
                 source='UMIN-CTR',event='registration_disclosure')])
        x, _, _, _ = self.lookup('Найди I и II фазы и регистрационные события Японии и Китая за 19.02.2025–19.02.2025', national=[cn,jp])
        item = next(r for r in x['items'] if r['source_record_id']=='NMPA-1073597')
        self.assertEqual((item['kind'],item['date_basis'],item['effective_date']),('cell','publication_date',None))
        self.assertEqual(item['geo_role'],'regulator')
        groups, _, _ = decision_hub.identify(x['items'])
        self.assertIn(item['name'], [g['name'] for g in groups])
        self.assertFalse(any('questionnaire' in g['name'].lower() for g in groups))
        self.assertEqual(jp['queue_counts']['no_product_identity'],1)

    def test_same_day_is_two_events_and_later_version_cannot_backdate_product(self):
        row = record(country='United States')
        st = row['protocolSection']['statusModule']
        st.update(lastUpdatePostDateStruct={'date':'2026-11-05'})
        with patch.object(decision_geo,'_page',return_value=dict(studies=[row],totalCount=1)):
            out=decision_geo.combined('2026-11-01','2026-11-05',['US'],['molecule'])
            self.assertEqual({v['event'] for v in out['items'][0]['registry_events']},{'trial_results','trial_update'})
            st['lastUpdatePostDateStruct']={'date':'2026-11-10'}
            later=decision_geo.combined('2026-11-01','2026-11-05',['US'],['molecule'])
            self.assertEqual(later['items'],[])
            self.assertEqual(later['coverage'][0]['version_excluded'],1)

    def test_registration_word_does_not_confuse_study_or_followup(self):
        import query_events
        p = dict(start='2026-11-01',end='2026-11-30',countries=['US'],kinds=['molecule'],text='')
        phases = ['PHASE1','PHASE2']
        both=query_events.scope('Исследования I и II фазы и регистрации в США',phases,p)
        self.assertEqual(both['event_classes'], ['clinical','regulatory'])
        self.assertEqual(query_events.scope('А только в Японии?',phases,p,both)['event_classes'],both['event_classes'])
        clinical=query_events.scope('Регистрация исследований II фазы', ['PHASE2'], p)
        self.assertEqual(clinical['event_classes'], ['clinical'])
        self.assertEqual(query_events.phases_in('фазы I–III'), ['PHASE1','PHASE2','PHASE3'])
        self.assertEqual(query_events.phases_in('II/III фазы'), ['PHASE2','PHASE3'])

    def test_no_substitute_approvals_for_refusal_or_unknown_denominator(self):
        x, early, geo, agency=self.lookup('Найди отказы в регистрации в США за ноябрь 2026')
        self.assertEqual(x['items'],[])
        self.assertFalse(early.called or geo.called or agency.called)
        self.assertEqual(x['query_spec']['regulatory_classes'],['refusal'])
        self.assertIn('неизвестно',x['summary'])
        self.assertTrue(any(row['status']=='no_live_adapter' and row['loaded'] is None for row in x['source_coverage']))
        x, _, _, _=self.lookup('Найди регистрационные события США за ноябрь 2026')
        fda=next(row for row in x['source_coverage'] if row['source']=='Drugs@FDA')
        self.assertEqual((fda['status'],fda['loaded']),('unavailable',None))

    def test_ledger_keeps_versions_and_deduplicates_intersection(self):
        import query_events
        row=record(country='United States')
        p=row['protocolSection']
        postings=query_events.posting_events(p['statusModule'],'2026-11-01','2026-11-30')
        first=dict(source='ClinicalTrials.gov',nct='NCT00000001',event='trial_results',date='2026-11-05',
                   url='https://clinicaltrials.gov/study/NCT00000001',source_version='v1',registry_events=postings,
                   phase='PHASE1',status='COMPLETED',kind='molecule')
        second=dict(first,source_version='v2')
        result=query_engine._queue_rows([first,second,first],dict(event_classes=['clinical'],phases=[]),{})
        self.assertEqual(len(result),4)
        self.assertEqual(len({r['event_id'] for r in result}),4)
        self.assertNotEqual(query_events.study_version(p,'2026-11-06'),
                            query_events.study_version(dict(p,identificationModule=dict(p['identificationModule'],briefTitle='Amended')),'2026-11-06'))
