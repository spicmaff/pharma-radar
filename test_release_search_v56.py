"""Release regressions: preserve requested products and explicit search limitations.

Source replies use synthetic transport controls except for the hash-checked public NCT03318523 fixture explicitly loaded below; public live controls
and their raw receipts are kept outside the repository in qa/release-v56/search.
"""
from contextlib import contextmanager
from copy import deepcopy
import os
import socket
from unittest import TestCase
from unittest.mock import patch

import query_engine as engine
import decision_lit_search as literature
import decision_lit_depth as depth
import source_inventory
from test_decision_lit_depth import article, entry, END


@contextmanager
def isolated_query_acquisition():
    """Identity/mode units keep the real compiler and scope admission/filtering.

    Additional discovery is explicitly not run. This typed empty boundary does
    not claim an exhaustive search, zero provider hits or acquired evidence.
    Actual retrieval adapters/receipts are exercised by the separate integration
    suites, including test_integration_research and test_integration_semantic_pipeline.
    """
    import integration_research
    from retrieval_coverage.bridge import evidence_candidates
    from retrieval_coverage.models import SCHEMA

    def no_additional_discovery(record, **kwargs):
        result = deepcopy(record)
        result['retrieval_evidence'] = evidence_candidates(dict(
            schema=SCHEMA, status='not_run',
            query=deepcopy(record['semantic_query']['retrieval']), records=[], coverage=[]))
        result['integration_research'] = dict(
            schema=integration_research.SCHEMA, status='not_run',
            reason='Identity/query unit: additional source acquisition deliberately withheld.',
            network_requests=0, model_calls=0, trace=[])
        return result

    forbidden = AssertionError('Identity/query unit attempted external acquisition or model inference')
    with (patch.object(integration_research, 'enrich_query', side_effect=no_additional_discovery) as enrichment,
          patch.dict(os.environ, {'RADAR_SEMANTIC_MODELS': '0'}),
          patch.object(socket, 'getaddrinfo', side_effect=forbidden) as dns,
          patch.object(socket, 'create_connection', side_effect=forbidden) as connection,
          patch.object(socket.socket, 'connect', side_effect=forbidden) as connect,
          patch('semantic_models.propose', side_effect=forbidden) as semantic_model):
        try:
            yield enrichment
        finally:
            # Even a caught transport failure must fail this unit, not become an
            # apparently successful empty response hidden from the outer gate.
            for boundary in (dns, connection, connect, semantic_model):
                boundary.assert_not_called()


class NamedSearchRelease(TestCase):
    def research(self, question):
        request = dict(id='e' * 32, question=question, speed='full', pages_full=True)
        def lookup(result, params):
            result.update(params=deepcopy(params), items=[], summary='Synthetic empty registry response')
        with isolated_query_acquisition() as enrichment, \
             patch.object(engine.store, 'db'), patch.object(engine.store, 'asset_list', return_value=[]), \
             patch.object(engine, 'model', return_value='') as model, \
             patch.object(engine, 'lookup', side_effect=lookup) as registry, \
             patch.object(engine, 'save'), patch.object(engine, 'LIMIT'), \
             patch.object(engine.R, 'begin'), patch.object(engine.R, 'finish'), \
             patch.object(engine.query_replay, 'link'):
            engine.research(request)
        if registry.called:
            enrichment.assert_called_once()
            self.assertEqual(request['integration_research']['status'], 'not_run')
            self.assertEqual(request['retrieval_evidence']['candidates'], [])
            self.assertEqual(request['retrieval_admission']['requested'], [])
        else:
            enrichment.assert_not_called()
        return request, registry, model

    def test_multiword_name_is_not_replaced_by_its_first_component(self):
        cases = {
            'Найди исследования trastuzumab deruxtecan за месяц': 'trastuzumab deruxtecan',
            'Найди препарат trastuzumab deruxtecan': 'trastuzumab deruxtecan',
            'Найди препарат «trastuzumab deruxtecan»': 'trastuzumab deruxtecan',
            'Найди препарат "sacituzumab govitecan"': 'sacituzumab govitecan',
            'Покажи исследования polatuzumab vedotin': 'polatuzumab vedotin',
            'Find clinical trials of trastuzumab emtansine in Japan': 'trastuzumab emtansine',
            'Find drug fam-trastuzumab deruxtecan-nxki': 'fam-trastuzumab deruxtecan-nxki',
            'Найди препарат «ribociclib succinate»': 'ribociclib succinate',
            'Найди исследования trastuzumab deruxtecan с 01.11.2026 по 04.12.2026': 'trastuzumab deruxtecan',
            'Найди препарат «trastuzumab deruxtecan» с ноября 2026 года': 'trastuzumab deruxtecan',
            'Find trastuzumab deruxtecan with safety data': 'trastuzumab deruxtecan',
            'Find trastuzumab deruxtecan with efficacy results': 'trastuzumab deruxtecan',
            'Найди olaparib и его безопасность': 'olaparib',
        }
        for question, wanted in cases.items():
            with self.subTest(question=question):
                self.assertEqual(engine._named_drug(question), wanted)

    def test_no_model_full_search_keeps_complete_supplied_identity(self):
        for question, wanted in (
                ('Найди исследования trastuzumab deruxtecan за месяц', 'trastuzumab deruxtecan'),
                ('Найди препарат «sacituzumab govitecan»', 'sacituzumab govitecan'),
                ('Найди исследования trastuzumab deruxtecan с 01.11.2026 по 04.12.2026', 'trastuzumab deruxtecan')):
            with self.subTest(question=question):
                request, registry, model = self.research(question)
                self.assertEqual(request['state'], 'done')
                self.assertEqual(request['params']['text'], '')
                self.assertEqual(request['semantic_query']['retrieval']['products'], [wanted])
                self.assertEqual(request['requested_product'], wanted)
                self.assertEqual(registry.call_args.args[1]['text'], '')
                self.assertEqual(registry.call_args.args[0]['requested_product'], wanted)
                model.assert_not_called()

    def test_ambiguous_combination_abstains_instead_of_searching_one_component(self):
        for question in ('Найди препарат "olaparib + cisplatin"',
                         'Найди препарат "olaparib / DrugX"',
                         'Найди olaparib and pembrolizumab',
                         'Найди olaparib with DrugX'):
            with self.subTest(question=question):
                self.assertIsNone(engine._named_drug(question))
                request, registry, model = self.research(question)
                self.assertEqual(request['state'], 'done')
                self.assertTrue(request.get('clarify'))
                registry.assert_not_called()
                model.assert_not_called()

    def test_single_name_and_generic_discovery_still_work(self):
        for question in ('Найди препарат olaparib за месяц', 'Find clinical trials of olaparib in Japan'):
            self.assertEqual(engine._named_drug(question), 'olaparib')
        for question in ('Найди новые клинические исследования за месяц',
                         'Find drug clinical trials in Japan',
                         'Найди лекарственные молекулы и клеточные продукты'):
            self.assertEqual(engine._named_drug(question), '')


class ContinuationRelease(TestCase):
    def test_repeated_last_page_after_serialization_is_not_claimed_exhaustive(self):
        candidate = entry(9)
        def transport(budget, provider, stage, plan, cutoff, limit):
            budget.take()
            if stage == 'registry':
                return [], 0, 0
            offset = plan.get('_offset', 0)
            # Pages 0..9 are distinct; the service repeats page 9 at offset 320.
            start = min(offset, 288)
            rows = [article(90000 + i, candidate['name'], candidate['ncts'][0])
                    for i in range(start, min(352, start + limit))]
            return rows, 352, len(rows)
        with patch.object(literature, '_read', side_effect=transport):
            original = literature.batch([candidate], END, grouped=False)['9']
            self.assertEqual(original['search']['depth']['remaining'], 32)
            import json
            saved = json.loads(json.dumps(original))
            continued = literature.continue_candidate(candidate['scope'], saved,
                            saved['search']['depth']['resume_token'], max_pages=1)
        self.assertFalse(continued['search']['depth']['exhaustive'])
        self.assertTrue(continued['continuation']['remaining_unknown'])
        self.assertEqual(continued['continuation']['new_refs'], 0)
        self.assertTrue(any(error.get('reason') == 'duplicate_page'
                            for page in continued['continuation']['pages']
                            for error in page.get('errors', [])))
        self.assertEqual(saved, original)

    def test_legacy_cursor_can_advance_without_claiming_unverified_exhaustion(self):
        candidate = entry(10)
        def transport(budget, provider, stage, plan, cutoff, limit):
            budget.take()
            if stage == 'registry':
                return [], 0, 0
            offset = plan.get('_offset', 0)
            rows = [article(100000 + i, candidate['name'], candidate['ncts'][0])
                    for i in range(offset, min(384, offset + limit))]
            return rows, 384, len(rows)
        with patch.object(literature, '_read', side_effect=transport):
            original = literature.batch([candidate], END, grouped=False)['10']
            legacy = deepcopy(original)
            for cursor in legacy['search']['depth']['continuations']:
                cursor.pop('last_page_ids', None)
            old_token = legacy['search']['depth']['resume_token']
            one = literature.continue_candidate(candidate['scope'], legacy, old_token, max_pages=1)
            self.assertEqual(one['continuation']['new_refs'], 32)
            stale = literature.continue_candidate(candidate['scope'], one, old_token, max_pages=1)
            self.assertEqual((stale['continuation']['status'], stale['continuation']['requests']), ('stale_cursor', 0))
            last = literature.continue_candidate(candidate['scope'], one,
                            one['search']['depth']['resume_token'], max_pages=1)
        self.assertEqual(last['continuation']['new_refs'], 32)
        self.assertEqual(last['continuation']['remaining'], 0)
        self.assertFalse(last['search']['depth']['exhaustive'])
        self.assertTrue(last['continuation']['remaining_unknown'])

    def test_repeated_fulltext_page_after_serialization_is_not_exhaustive(self):
        candidate = entry(11)
        candidate['scope']['candidate']['kind'] = 'cell'
        def bibliography(budget, provider, stage, plan, cutoff, limit):
            budget.take()
            return [], 0, 0
        def fulltext(budget, ncts, cutoff, limit, offset=0):
            budget.take()
            start = min(offset, 4)
            return [], 12, [str(110001 + i) for i in range(start, start + limit)], 0
        with (patch.object(literature, '_read', side_effect=bibliography),
              patch.object(literature.protocol, 'fetch', side_effect=fulltext)):
            original = literature.batch([candidate], END, grouped=False)['11']
            self.assertEqual(original['search']['depth']['remaining'], 4)
            continued = literature.continue_candidate(candidate['scope'], deepcopy(original),
                            original['search']['depth']['resume_token'], max_pages=1)
        self.assertFalse(continued['search']['depth']['exhaustive'])
        self.assertTrue(continued['continuation']['remaining_unknown'])
        self.assertEqual(continued['continuation']['new_refs'], 0)
        self.assertEqual(continued['continuation']['remaining'], 4)

    def test_inventory_does_not_conflate_transport_failure_with_zero_hits(self):
        question = dict(id='e' * 32, state='done', params={'countries':['JP']},
                        items=[], event_ledger=[],
                        coverage=[{'country':'JP', 'status':'unavailable', 'loaded':0,
                                   'total':None, 'results_total':None}],
                        source_coverage=[{'source':'ClinicalTrials.gov','status':'unavailable',
                                          'loaded':None}])
        view = source_inventory.query_view(question, None)
        self.assertEqual(view['unique_trials'], 0)
        self.assertIsNone(view['product_dossiers'])
        self.assertIsNone(view['coverage'][0]['loaded'])
        self.assertIsNone(view['coverage'][0]['total'])
        self.assertEqual(view['source_coverage'][0]['status'], 'unavailable')


class DualFilterRelease(TestCase):
    def study(self, number, name, condition, phase='PHASE2'):
        from test_decision_geo import trial
        value = trial(number, ('United States',), name)
        p = value['protocolSection']
        p['identificationModule']['briefTitle'] = name + ' in ' + condition
        p['conditionsModule'] = {'conditions':[condition]}
        p['designModule'].update(phases=[phase], designInfo={'primaryPurpose':'TREATMENT'})
        p['statusModule'].update(
            studyFirstPostDateStruct={'date':'2026-11-01'},
            resultsFirstPostDateStruct={'date':'2026-11-02'},
            lastUpdatePostDateStruct={'date':'2026-11-29'})
        return value

    def lookup(self, question, records, *, local=(), fda=None):
        import decision_geo as geo
        from datetime import date
        params = engine.params(question, date(2026, 12, 4))
        state = dict(question=question, phases=engine.early_phases(question), pages_full=True,
                     requested_product=engine._named_drug(question))
        with (patch.object(engine.store, 'db'), patch.object(engine.store, 'asset_list', return_value=[]),
              patch.object(engine.query_scan, 'scan', return_value={'items':list(local)}),
              patch.object(geo, '_page', return_value={'studies':records,'totalCount':len(records)}) as source,
              patch.object(geo.ema, 'intervention_identity',
                           return_value={'status':'no_exact_match','ingredient':None,'aliases':[],'snapshot':None,'url':None}),
              patch('quality_early.early', side_effect=AssertionError('Named query must not broaden to disease-only early search')),
              patch.object(engine.query_fda, 'fda', return_value=fda or {'items':[],'available':False,'total':None}),
              patch('cross14.sources', return_value=[])):
            engine.lookup(state, params)
        return state, source

    def test_research_carries_explicit_product_alongside_indication(self):
        base = NamedSearchRelease()
        request, registry, model = base.research('Найди исследования olaparib при раке молочной железы в США за ноябрь 2026')
        self.assertEqual(request['params']['text'], 'Breast Cancer')
        self.assertEqual(request.get('requested_product'), 'olaparib')
        self.assertEqual(registry.call_args.args[0]['requested_product'], 'olaparib')
        model.assert_not_called()

    def test_named_indication_filters_candidate_without_editing_source_comparators(self):
        import decision_geo as geo
        records = [self.study(21,'Olaparib','Breast Cancer'),
                   self.study(22,'Olaparib','Ovarian Cancer'),
                   self.study(23,'Another medicine','Breast Cancer')]
        records[0]['protocolSection']['armsInterventionsModule']['interventions'].extend(
            [{'type':'DRUG','name':'Paclitaxel'},{'type':'DRUG','name':'Placebo'}])
        before=deepcopy(records)
        extra=list(geo.study_rows(records[2]['protocolSection'],'NCT00000023','2026-11-01','2026-11-30',
                                  ['US'],['United States'],['molecule'],'Breast Cancer'))
        result, calls = self.lookup('Найди исследования olaparib при раке молочной железы в США за ноябрь 2026',
                                    records,local=extra)
        self.assertTrue(calls.called)
        self.assertTrue(all(call.args[4]=='olaparib' for call in calls.call_args_list))
        self.assertEqual(result['params']['text'], 'Breast Cancer')
        self.assertEqual(result['query_spec']['indication'], 'Breast Cancer')
        self.assertEqual({row['nct'] for row in result['items']},{'NCT00000021'})
        self.assertTrue(all(row['interventions']==['Olaparib'] for row in result['items']))
        self.assertTrue(all('Paclitaxel' in row['source_interventions'] for row in result['items']))
        self.assertEqual(records,before)
        import decision_context
        context=decision_context.query(dict(result,speed='full'),'2026-11-30')
        self.assertEqual(context['indication'],'Breast Cancer')

    def test_early_phase_is_retained_and_unverified_name_is_explicitly_partial(self):
        records=[self.study(31,'Olaparib','Breast Cancer','PHASE1'),
                 self.study(32,'Olaparib','Breast Cancer','PHASE3')]
        result,_=self.lookup('Найди исследования olaparib I фазы при раке молочной железы в США за ноябрь 2026',records)
        self.assertEqual({row['nct'] for row in result['items']},{'NCT00000031'})
        unknown,_=self.lookup('Найди препарат UnknownAgent при раке молочной железы в США за ноябрь 2026',records)
        self.assertFalse(unknown['items'])
        self.assertEqual(unknown['query_spec']['requested_product']['identity_status'],'unverified_name')
        self.assertTrue(all(row['status']=='partial' for row in unknown['source_coverage'] if row['source']=='ClinicalTrials.gov'))
        self.assertIn('полнота',(' '.join(unknown['notes'])+' '+unknown['summary']).casefold())

    def test_regulatory_product_without_indication_is_not_accepted(self):
        def event(name,title,key):
            return dict(name=name,title=title,source='Drugs@FDA',kind='molecule',countries=['US'],
                        event='regulatory',event_type='regulatory',regulatory_class='marketing_authorization',
                        date='2026-11-10',phase='N/A',status='APPROVED',source_record_id=key,source_version='fixture',
                        url='https://www.fda.gov/drugs/'+key,product_names=[name],product_named=True)
        a=event('Olaparib','Olaparib for Breast Cancer','a')
        b=event('Olaparib','Olaparib approval','b')
        c=event('Another medicine','Another medicine for Breast Cancer','c')
        result,_=self.lookup('Найди только регистрационные события препарата olaparib при раке молочной железы в США за ноябрь 2026',
                             [],fda={'items':[a,b,c],'available':True,'last_modified':'2026-12-04','total':3})
        self.assertEqual([row['source_record_id'] for row in result['items']],['a'])
        coverage=next(row for row in result['source_coverage'] if row['source']=='Drugs@FDA')
        self.assertEqual(coverage['status'],'partial')


    def test_explicit_nct_and_product_preserve_both_filters(self):
        import query_registry_id as registry
        import decision_hub
        record=self.study(41,'Olaparib','Breast Cancer')
        record['protocolSection']['armsInterventionsModule']['interventions'].append({'type':'DRUG','name':'Paclitaxel'})
        before=deepcopy(record)
        request=dict(id='d'*32,question='Покажи olaparib NCT00000041 при раке молочной железы',speed='full',pages_full=True)
        with (isolated_query_acquisition(),
              patch.object(engine.store,'db'),patch.object(engine.store,'asset_list',return_value=[]),
              patch.object(engine,'save'),patch.object(engine,'LIMIT'),patch.object(engine.R,'begin'),
              patch.object(engine.R,'finish'),patch.object(engine.query_replay,'link'),
              patch.object(registry,'_fetch',return_value=[record]),patch.object(decision_hub,'ensure')):
            engine.research(request)
        self.assertEqual(request['state'],'done')
        self.assertEqual(request.get('requested_product'),'olaparib')
        self.assertTrue(request['items'])
        self.assertTrue(all(row['interventions']==['Olaparib'] for row in request['items']))
        self.assertEqual(request['params']['text'],'Breast Cancer')
        self.assertEqual(record,before)


    def test_explicit_nct_keeps_unverified_name_in_quarantined_protocol_context(self):
        import query_registry_id as registry
        import decision_geo as geo
        import decision_hub
        from test_release_quantitative_v56 import raw_record
        record=raw_record('NCT03318523')
        before=deepcopy(record)
        for wording in ('болезнь Паркинсона','болезни Паркинсона','болезнью Паркинсона'):
            self.assertEqual(engine.params('Проверь NCT03318523 при '+wording)['text'],"Parkinson's Disease")
        for wording in ('паркинсонизм','синдром Паркинсона','болезни Паркинсона и других нарушениях'):
            self.assertNotEqual(engine.params('Проверь NCT03318523 при '+wording)['text'],"Parkinson's Disease")
        request=dict(id='c'*32,question='Разбери исследование NCT03318523 при болезни Паркинсона. '
                     'Проверь результаты и причину прекращения исследования cinpanemab.',
                     speed='full',pages_full=True)
        with (isolated_query_acquisition(),
              patch.object(engine.store,'db'),patch.object(engine.store,'asset_list',return_value=[]),
              patch.object(engine,'save'),patch.object(engine,'LIMIT'),patch.object(engine.R,'begin'),
              patch.object(engine.R,'finish'),patch.object(engine.query_replay,'link'),
              patch.object(registry,'_fetch',return_value=[record]),patch.object(decision_hub,'ensure'),
              patch.object(geo.ema,'intervention_identity',return_value={
                  'status':'no_exact_match','ingredient':None,'aliases':[],'snapshot':None,'url':None})):
            engine.research(request)
        self.assertEqual(request['state'],'done')
        # v6 enforces both user filters before dossier admission. The unchanged
        # protocol remains reviewable, but an unverified alias cannot satisfy the
        # explicit product constraint or enter a named scientific dossier.
        self.assertFalse(request['items'])
        excluded=request['semantic_screening']['excluded']
        self.assertTrue(excluded)
        context=[entry['record'] for entry in excluded]
        self.assertEqual({row['nct'] for row in context},{'NCT03318523'})
        self.assertTrue(all(row['interventions']==['BIIB054'] for row in context))
        self.assertTrue(all(row['status']=='TERMINATED' for row in context))
        self.assertTrue(all(any(check['kind']=='product' and not check['passed']
                                for check in entry['verdict']['checks']) for entry in excluded))
        self.assertEqual(request['requested_product'],'cinpanemab')
        meta=request['query_spec']['requested_product']
        self.assertEqual(meta['identity_status'],'unverified_name')
        self.assertFalse(meta['filter_applied'])
        self.assertIsNone(meta['ingredient'])
        self.assertEqual(meta['aliases'],[])
        self.assertEqual(meta['accepted_rows'],0)
        self.assertEqual(meta['preserved_protocol_rows'],len(context))
        self.assertTrue(all(row['status']=='partial' for row in request['source_coverage']))
        self.assertIn('не подтверждена',' '.join(request['notes']))
        self.assertEqual(record,before)
