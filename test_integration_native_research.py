"""Native phase/tool integration. Model replies are labelled scripted TEST DOUBLES.

Scientific methods, immutable source checks, scheduler and shared budget are real.
These tests do not claim live Qwen quality or measured provider token consumption.
"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import integration_research as bridge
import native_research as native
import research_jobs as jobs
import science_runtime
from pharma_orchestra.backends import ModelReply
from pharma_orchestra.contracts import ContractError, digest, canonical
from pharma_orchestra.state import StateStore
from pharma_orchestra.tools import ToolContext
from test_clinical_intelligence import prepared, N, DATE


# Test setup and complete durable work are separate from the 5 s control gate.
# These are test bounds, not a production latency SLA (see QA profile).
NATIVE_READY_WAIT_SECONDS = 60
NATIVE_COMPLETION_WAIT_SECONDS = 60


def inputs():
    card, study = prepared()
    card["conditions"] = deepcopy(study.get("conditions") or ["Synthetic test cohort"])
    record = dict(id='native-query', speed='deep', question='Inspect the reported safety denominator',
        semantic_query=dict(status='admitted', interpretation_hash='a'*64,
            constraints=[dict(kind='condition',value=card['conditions']),dict(kind='period',start='1900-01-01',end=DATE)],
            retrieval=dict(text='Candidate',conditions=card['conditions'],products=['Candidate'],countries=['US'],
                market_countries=['RU'],phases=[],event_classes=['clinical'],start='1900-01-01',end=DATE,
                date_field='last_update',exclusions=[],identifiers=[N],require_results=True)))
    card['research_scope'] = dict(ncts=[N],cohort_status={N:'in_scope'},conditions=card['conditions'],
        query=dict(question=record['question'],end=DATE,countries=['US'],mode='deep',
                   semantic_query=deepcopy(record['semantic_query']),semantic_query_hash='a'*64),
        candidate=dict(key=card['key'],name=card['name'],kind=card.get('kind','molecule')))
    card['ncts']=[N]
    ci.attach(card,{N:study})
    # An explicit synthetic test request exercises numerical dispatch. Ordinary
    # dossiers never receive a fabricated 99% CI merely for tool coverage.
    claim=next(c for c in card['clinical_intelligence']['claims'] if c['kind']=='safety_counts' and c['scope'] in ('candidate','regimen'))
    card['scientific_tool_requests']=[dict(schema=science_runtime.SCHEMA,tool='clinical.binary_single',
        binding=science_runtime.request_binding(card),inputs=dict(input_claim_ids=[claim['id']],parameters=dict(ci_level=0.99)))]
    return card,record,{N:study}


class ScriptedNativeModel:
    def __init__(self, enter=None, release=None):
        self.roles=[];self.enter=enter;self.release=release

    def generate(self,role,system,context,schema,**kwargs):
        self.roles.append(role)
        if self.enter and len(self.roles)==1:
            self.enter.set()
            if not self.release.wait(30):raise RuntimeError('Test model was not released')
        domain=context['goals'][0]['domain']
        if role=='planner':
            output=dict(goals=[dict(domain=domain,question=context['question'],priority=5)],rationale='Inspect source before a bound precision sensitivity calculation.')
        elif role=='researcher':
            choices=context['ready_actions']
            chosen=next((x for x in choices if x['tool']=='science.execute'),None)
            if chosen is None and not context['completed_actions']:
                chosen=next((x for x in choices if x['tool']=='source.acquire'),None)
            output=dict(action_id=chosen['action_id'] if chosen else 'stop',
                        reason='Use exact registered data and inspect applicability.')
        elif role=='verifier':
            quote=context['quote_options'][0]
            output=dict(quote_ids=[quote['quote_id']],finding_id='',new_gap='',
                status='supported' if context['calculations'] else 'insufficient',
                reason='Bound arithmetic; precision alone does not establish benefit.' if context['calculations'] else 'Source inspection and bound calculation remain required.')
        elif role=='critic':
            output=dict(severity='none',source_id='',next_question='',continue_research=False,
                reason='Keep source limits and clinical uncertainty; no strategic recommendation.')
        else:
            supported=context['goals'][0]['status']=='supported_bounded'
            output=dict(text='Conditional interval sensitivity was computed from the bound count.' if supported else '',
                source_ids=[context['sources'][0]['id']] if supported else [],
                limitation='Scripted unit fixture; no real model quality claim.')
        return ModelReply(output,'TEST_DOUBLE','SCRIPTED_NATIVE_NOT_LLM',100,30,1,canonical(output))


class NativeContinuation(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='native-regression-')
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)
        self.card,self.record,self.studies=inputs()
        science_runtime.clear_cache()
        self.budget=bridge.ResearchBudget(self.directory/'budget','DEEP')
        self.select()

    def select(self):
        return native.select_candidate(self.budget,[dict(key=self.card['key'])],
                                       {self.card['key']:self.card['research_scope']},self.studies)

    def run_card(self,model=None,**extra):
        return bridge.research_card(self.card,query_record=self.record,directory=self.directory,
                    budget=self.budget,studies=self.studies,allow_model=True,backend=model,**extra)

    def test_native_roles_acquire_inspect_and_execute_real_scientific_method(self):
        before=deepcopy(self.card);model=ScriptedNativeModel()
        result=self.run_card(model)
        report=result['orchestra'];receipt=result['integration_research']['native']
        self.assertEqual(self.card,before)
        self.assertEqual(result['clinical_intelligence'],before['clinical_intelligence'])
        self.assertEqual(report['mode'],'DEEP',receipt)
        self.assertEqual([x['tool'] for x in report['actions']],['source.acquire','science.execute'])
        self.assertEqual(receipt['utility']['inspected_sections'],1)
        self.assertEqual(report['plan']['origin'],'deterministic_bound_subtask')
        self.assertFalse(report['plan']['model_call'])
        self.assertEqual(model.roles[0],'researcher')
        self.assertNotIn('planner',model.roles)
        self.assertEqual(model.roles[-2:],['critic','synthesizer'])
        self.assertEqual(model.roles.count('researcher'),3)
        self.assertIn(model.roles.count('verifier'),(1,2))
        if model.roles.count('verifier')<2:
            self.assertEqual(report['status'],'limited')
            self.assertTrue(report['remaining_gaps'])
            self.assertEqual(receipt['utility']['reviewed_native_source_spans'],0)
        self.assertEqual(receipt['utility']['new_scientific_executions'],1)
        self.assertTrue(receipt['event_chain_valid'])
        self.assertFalse(receipt['changes_decision'])
        self.assertEqual(receipt['clinical_claims_added'],0)
        self.assertFalse(result['integration_research']['model_review']['compact_critic_executed'])
        self.assertEqual(report['_adapter']['admission'],'context_only')
        self.assertEqual(self.budget.status()['charged_tokens'],len(model.roles)*130)
        self.assertEqual(len(receipt['model_call_receipts']),len(model.roles))
        self.assertEqual(len({r['measurement_id'] for r in receipt['model_call_receipts']}),len(model.roles))
        self.assertTrue(all(r['accounting']=='synthetic_test_measurement' for r in receipt['model_call_receipts']))
        self.assertEqual(receipt['source_snapshots'],1)
        path=next((self.directory/'integrated-research/cards').glob('*/native/state'))
        store=StateStore(path)
        if model.roles.count('verifier')<2:
            self.assertTrue(any(e['kind']=='final_review_reserved' for e in store.events(receipt['run_id'])))
        contract=store.read_artifact(receipt['full_contract_hash'])
        self.assertEqual(contract['semantic_query'],self.record['semantic_query'])
        calc=next(r for r in receipt['scientific_tool_receipts'] if r['tool']=='science.execute')
        response=store.read_artifact(calc['response_hash'])
        self.assertEqual(response['result']['calculation']['parameters'],{'ci_level':0.99})
        sensitivity=response['result']['calculation']
        baseline=next(c for c in before['clinical_intelligence']['calculations']
                      if c['operation']=='binary_single' and c['input_claim_ids']==sensitivity['input_claim_ids'])
        old=baseline['result']['estimates']['proportion'];new=sensitivity['result']['estimates']['proportion']
        self.assertEqual(new['value'],old['value'])
        self.assertLessEqual(new['ci'][0],old['ci'][0]);self.assertGreaterEqual(new['ci'][1],old['ci'][1])
        self.assertNotEqual(new['ci'],old['ci'])
        self.assertTrue(response['receipt']['invoked'])
        self.assertFalse(report['sources'][0].get('primary_http_bytes_verified',False))

    def test_second_dossier_is_audit_only_and_cache_makes_no_more_model_calls(self):
        model=ScriptedNativeModel();first=self.run_card(model);count=len(model.roles)
        repeated=self.run_card(model)
        self.assertTrue(repeated['integration_research']['cache_hit'])
        self.assertEqual(repeated['integration_research']['invocation_model_calls'],0)
        self.assertEqual(len(model.roles),count)
        cached=repeated['integration_research']['native']
        self.assertEqual(cached['model_calls'],0)
        self.assertTrue(all(r['invocation']=='cached_prior' for r in cached['model_call_receipts']))
        other=deepcopy(self.card);other['key']='other-dossier';other['name']='Other candidate';other['research_scope']['candidate'].update(key='other-dossier',name='Other candidate')
        result=bridge.research_card(other,query_record=self.record,directory=self.directory,
                budget=self.budget,studies=self.studies,allow_model=True,backend=model)
        self.assertEqual(result['orchestra']['mode'],'FAST')
        self.assertEqual(result['integration_research']['native']['status'],'not_selected')
        self.assertEqual(len(model.roles),count)

    def test_shared_budget_never_grants_selected_dossier_a_second_16k(self):
        allocation=native.Allocation(self.budget)
        first=allocation.reserve(12000,self.card['key'],'one','r','planner')
        self.assertEqual(first,'one')
        self.budget.settle(first)  # Unknown consumption remains charged.
        self.assertIsNone(allocation.reserve(4001,self.card['key'],'two','r','verifier'))
        self.assertIsNone(allocation.reserve(1,'other','three','r','critic'))
        self.assertIsNotNone(allocation.reserve(4000,self.card['key'],'four','r','critic'))
        self.assertEqual(self.budget.status()['charged_tokens'],16000)
        self.assertIsNone(allocation.reserve(1,self.card['key'],'five','r','synthesizer'))

    def test_insufficient_shared_budget_stops_before_backend_and_keeps_gap(self):
        allocation=native.Allocation(self.budget)
        token=allocation.reserve(15000,self.card['key'],'prior','r','planner');self.budget.settle(token)
        model=ScriptedNativeModel();result=self.run_card(model)
        self.assertEqual(model.roles,[])
        self.assertEqual(result['orchestra']['stop_reason'],'shared_budget')
        self.assertTrue(result['orchestra']['remaining_gaps'])
        self.assertEqual(self.budget.status()['charged_tokens'],15000)

    def test_changed_normalized_snapshot_is_rejected_without_model_or_new_claim(self):
        self.studies[N]['enrollment']=999999
        model=ScriptedNativeModel();result=self.run_card(model)
        self.assertEqual(model.roles,[])
        self.assertEqual(result['integration_research']['native']['status'],'no_verified_source_snapshots')
        self.assertEqual(result['clinical_intelligence'],self.card['clinical_intelligence'])

    def test_changed_semantic_scope_is_fail_closed(self):
        self.record['semantic_query']['retrieval']['countries']=['JP']
        model=ScriptedNativeModel();result=self.run_card(model)
        self.assertEqual(model.roles,[])
        self.assertEqual(result['integration_research']['native']['status'],'blocked_source_binding')

    def test_registry_forbids_free_queries_foreign_sources_and_model_supplied_numbers(self):
        snapshots,discoveries,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        actions=native.scientific_actions(self.card,snapshots)
        scoped=native.ScopedTools(self.card,snapshots,discoveries,actions,self.record['semantic_query'])
        service=native.NativeOrchestra(self.directory/'tools',scoped,{})
        ctx=ToolContext(service.store,{'sources':{},'request':{'classification':'private','historical':False}},None)
        for name,args in [('trial.search',{'query':'all drugs'}),('source.acquire',{'source_id':'src_'+'0'*24}),
                          ('science.execute',{'action_id':next(iter(actions)),'events':999})]:
            with self.assertRaises((ContractError,ToolError)):
                scoped.registry().invoke(name,args,ctx)

    def test_no_backend_reports_real_block_without_simulating_roles(self):
        with patch.dict('os.environ',{'RADAR_LOCAL_RUNTIME':''}):result=self.run_card()
        self.assertEqual(result['orchestra']['stop_reason'],'backend_unavailable')
        self.assertEqual(result['orchestra']['actions'],[])
        self.assertEqual(result['integration_research']['native']['model_calls'],0)

    def test_primary_HTTP_snapshot_is_verified_and_replayed_before_native_source_use(self):
        from test_clinical_intelligence import secondary_raw, from_raw
        from dossier_evidence import build
        from source_snapshot_store import save_ctgov_snapshot
        import hashlib
        raw=secondary_raw();card,study=from_raw(raw)
        body=canonical(raw).encode()
        ref=save_ctgov_snapshot(body,nct=N,registry_version=study['updated'],as_of=DATE,data_root=self.directory)
        study['source_sha256']=hashlib.sha256(body).hexdigest();study['source_snapshot']=ref
        card['evidence']=build(card,card['clinical'],{N:study},{},N,DATE)
        card['research_scope']=deepcopy(self.card['research_scope'])
        card['research_scope']['candidate'].update(key=card['key'],name=card['name'])
        card['ncts']=[N]
        ci.attach(card,{N:study})
        snapshots,_,_=native.prepare_sources(card,self.record,{N:study},self.directory)
        self.assertEqual(len(snapshots),1)
        self.assertTrue(next(iter(snapshots.values()))['primary_http_bytes_verified'])
        scoped=native.ScopedTools(card,snapshots,{},native.scientific_actions(card,snapshots),self.record['semantic_query'])
        service=native.NativeOrchestra(self.directory/'primary-tools',scoped,{})
        sid=next(iter(snapshots));ctx=ToolContext(service.store,{'sources':{}},None)
        source=scoped.source(sid,ctx)
        self.assertEqual(source['type'],'trial_registry')
        self.assertEqual(service.store.read_artifact(source['raw_hash']),raw)
        self.assertEqual(source['original_source_reference']['sha256'],hashlib.sha256(body).hexdigest())
        path=self.directory/ref['relative_path'];path.write_bytes(body+b' ')
        with self.assertRaises((ValueError,RuntimeError)):
            native.prepare_sources(card,self.record,{N:study},self.directory)

    def test_parallel_reservations_cannot_overspend_the_single_query_cap(self):
        from concurrent.futures import ThreadPoolExecutor
        allocation=native.Allocation(self.budget)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda key:allocation.reserve(10000,self.card['key'],key,'request','researcher'),['a','b']))
        self.assertEqual(sum(value is not None for value in results),1)
        self.assertEqual(self.budget.status()['charged_tokens'],10000)

    def test_unknown_model_consumption_is_conservatively_charged(self):
        class Unmetered(ScriptedNativeModel):
            def generate(self,*args,**kwargs):
                reply=super().generate(*args,**kwargs);reply.input_tokens=None;reply.output_tokens=None
                return reply
        model=Unmetered();result=self.run_card(model)
        self.assertTrue(model.roles)
        self.assertFalse(result['orchestra']['usage']['usage_complete'])
        self.assertGreater(self.budget.status()['charged_tokens'],0)
        self.assertGreater(self.budget.status()['unknown_consumption'],0)
        self.assertLessEqual(self.budget.status()['charged_tokens'],16000)

    def job_control(self,action):
        scheduler=jobs.Scheduler(self.directory/'jobs');entered=threading.Event();release=threading.Event()
        def drain_worker():
            # This cleanup runs before setUp's TemporaryDirectory cleanup.
            release.set()
            scheduler.shutdown(wait=True)
        self.addCleanup(drain_worker)
        model=ScriptedNativeModel(entered,release)
        def fail_timeout(phase,future,limit):
            detail=dict(phase=phase,wait_seconds=limit,action=action,
                        future=dict(done=future.done(),running=future.running(),cancelled=future.cancelled()),
                        roles=list(model.roles))
            try:detail['scheduler']=scheduler.status('native-control')
            except Exception as exc:detail['scheduler_diagnostic_error']=repr(exc)
            self.fail('Native control timeout: '+json.dumps(detail,sort_keys=True))
        def progress(event):jobs.checkpoint()
        def worker(payload):
            jobs.progress(None,'native',completed_dossiers=2,cursor='selected')
            result=self.run_card(model,progress=progress)
            return result['integration_research']['native']
        first=scheduler.submit('native-control','dossiers',{},worker)
        if not entered.wait(NATIVE_READY_WAIT_SECONDS):
            fail_timeout('native_ready',first,NATIVE_READY_WAIT_SECONDS)
        control=scheduler.pause if action=='pause' else scheduler.request_cancel
        control('native-control');release.set()
        error=jobs.Paused if action=='pause' else jobs.Cancelled
        with self.assertRaises(error):
            try:first.result(5)
            except TimeoutError:
                if first.done() and not first.cancelled() and isinstance(first.exception(),TimeoutError):raise
                fail_timeout('control_ack',first,5)
        state=scheduler.status('native-control')
        self.assertEqual(state['state'],'paused' if action=='pause' else 'cancelled')
        self.assertEqual(state['jobs'][0]['failures'],0)
        self.assertEqual(state['jobs'][0]['progress']['completed_dossiers'],2)
        self.assertEqual(len(model.roles),1)
        self.assertEqual(self.budget.status()['charged_tokens'],130)
        if action=='pause':
            resumed=scheduler.resume('native-control')['dossiers']
            try:result=resumed.result(NATIVE_COMPLETION_WAIT_SECONDS)
            except TimeoutError:
                if resumed.done() and not resumed.cancelled() and isinstance(resumed.exception(),TimeoutError):raise
                fail_timeout('full_resumed_worker_completion',resumed,NATIVE_COMPLETION_WAIT_SECONDS)
            self.assertEqual(model.roles.count('planner'),0)
            self.assertEqual(model.roles.count('researcher'),3)  # Two operations plus one explicit stop; the saved first reply is reused.
            self.assertEqual(model.roles[-2:],['critic','synthesizer'])
            self.assertEqual(result['utility']['new_scientific_executions'],1)
            self.assertEqual(self.budget.status()['charged_tokens'],len(model.roles)*130)
        else:
            with self.assertRaises(jobs.Cancelled):scheduler.resume('native-control')

    def test_scheduler_pause_resumes_saved_native_selector_without_repaying(self):
        self.job_control('pause')

    def test_scheduler_cancel_propagates_through_native_model_exception_handler(self):
        self.job_control('cancel')


from pharma_orchestra.tools import ToolError
if __name__=='__main__':unittest.main()
