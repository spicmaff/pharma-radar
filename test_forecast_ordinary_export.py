"""Synthetic plumbing checks through the normal submit/research/dossier/export path.

Only acquisition, queue scheduling and the unrelated FAST source budget are
controlled. No accuracy measurement or historical observation is represented.
"""
from concurrent.futures import Future
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import decision_export
import decision_hub as hub
import historical_forecast as forecast
import historical_forecast_runtime as bridge
import integration_research
import publication_evidence_runtime as publication
import query_engine
import store
from test_publication_evidence_runtime import xml
import test_publication_ordinary_hooks as hooks


def packet():
    p=json.loads((Path(__file__).parent/'docs/historical_forecast_sample_packet.json').read_text())
    p['cutoff']='2012-12-31'
    p['target'].update(asset_id='synthetic:olaparib',asset_name='Olaparib',
        indication_id='synthetic:ovarian',indication_name='ovarian cancer',
        horizon={'start':'2013-01-01','end':'2013-12-31'})
    s=p['sources'][0]
    s.update(published_at='2012-12-01',available_at='2012-12-01',
        text='Example Pharma plans to submit a regulatory application for Olaparib for ovarian cancer in 2013.')
    s['sha256']=forecast.sha256_text(s['text'])
    e=p['evidence'][0]
    e.update(asset_id='synthetic:olaparib',asset_mention='Olaparib',indication_id='synthetic:ovarian',
        indication_mention='ovarian cancer',source_sha256=s['sha256'],
        quote={'start':0,'end':len(s['text']),'text':s['text']},
        timeframe={'text':'in 2013','start':'2013-01-01','end':'2013-12-31'})
    return p


class ForecastOrdinaryExport(unittest.TestCase):
    setUp=hooks.PublicationOrdinaryHooks.setUp
    tearDown=hooks.PublicationOrdinaryHooks.tearDown

    def test_submit_dossier_export_cache_and_forgery_boundary(self):
        body=xml(title='Olaparib in ovarian cancer',
            methods='Patients with ovarian cancer received olaparib or placebo.',
            results='Progression-free survival with olaparib versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.')
        def synchronous_dossier(record,*args,**kwargs):
            hub._run15(record)
            return hub.readpath(hub.ledger(record['id'])/'status.json')
        def synchronous_query(identifier,stage,payload,callback,**kwargs):
            future=Future()
            future.set_result(callback(payload))
            return future
        with ExitStack() as stack:
            stack.enter_context(patch.object(store,'asset_list',return_value=[]))
            stack.enter_context(patch.object(query_engine,'lookup',side_effect=hooks.controlled_lookup))
            stack.enter_context(patch.object(integration_research,'enrich_query',side_effect=hooks.controlled_retrieval))
            stack.enter_context(patch('quality_literature._ncbi',return_value=body))
            stack.enter_context(patch('fast_gate.screen',return_value=dict(
                deep=False,audit=False,reason='SYNTHETIC offline source budget',code='wait')))
            stack.enter_context(patch.object(hub,'ensure',side_effect=synchronous_dossier))
            stack.enter_context(patch('research_jobs.submit',side_effect=synchronous_query))
            stack.enter_context(patch.dict(os.environ,{'RADAR_RESEARCH_NETWORK':'1','RADAR_SEMANTIC_MODELS':'0'}))
            request=packet();request['evidence']=[]
            response=query_engine.dispatch('submit',{'question':'Olaparib при раке яичников по состоянию на 31.12.2012',
                'speed':'fast','forecast_request':request})
        item=query_engine.read(response['id'])
        self.assertEqual(item['state'],'done',item.get('summary'))
        self.assertEqual(item['decision_forecast']['corporate_prediction']['action'],'advance')
        self.assertEqual(item['decision_forecast']['literal_plan_extraction']['emitted'],1)
        state=hub.readpath(hub.ledger(item['id'])/'status.json')
        self.assertEqual(state['done'],1,state)
        card=hub.readpath(hub.ledger(item['id'])/(state['rows'][0]['key']+'.json'))
        self.assertTrue(bridge.verify_card(card)['valid'])
        self.assertTrue(publication.verify_attached(card)['valid'])
        self.assertIn('Корпоративное действие',decision_export.card(card))
        self.assertIn('вероятность исполнения не установлены',decision_export.card(card))
        self.assertIn('2013-01-01',decision_export.card(card))
        self.assertIn('из 1 сценариев',decision_export.card(card))
        # Actual FULL/DEEP deterministic orchestra, compact context and cache.
        # Local model calls are explicitly disabled, never reported as tested.
        for mode in ('full','deep'):
            q=deepcopy(item);q['speed']=mode
            directory=self.directory/mode
            first=integration_research.research_card(card,query_record=q,directory=directory,allow_model=False)
            second=integration_research.research_card(first,query_record=q,directory=directory,allow_model=False)
            self.assertEqual(first['decision_forecast'],second['decision_forecast'])
            self.assertTrue(second['integration_research']['cache_hit'])
            self.assertEqual(second['integration_research']['invocation_model_calls'],0)
            self.assertEqual(second['decision_forecast']['corporate_prediction']['action'],'advance')
        forged=deepcopy(card);forged['decision_forecast']['corporate_prediction']['action']='stop'
        self.assertFalse(bridge.verify_card(forged)['valid'])
        rendered=decision_export.corporate_forecast(forged)
        self.assertIn('повторной проверки',rendered)
        self.assertNotIn('Остановка программы',rendered)

    def test_submit_refuses_invalid_or_future_forecast_before_queue(self):
        for mutate in ('cutoff','future','source'):
            p=packet()
            body={'question':'Olaparib','forecast_request':p}
            if mutate=='cutoff':body['as_of']='2011-12-31'
            elif mutate=='future':p['cutoff']='2099-12-31'
            else:p['sources'][0]['text']+=' tamper'
            with self.subTest(mutate=mutate),patch('research_jobs.submit') as submit:
                with self.assertRaises(ValueError):query_engine.dispatch('submit',body)
                submit.assert_not_called()


if __name__=='__main__':unittest.main()
