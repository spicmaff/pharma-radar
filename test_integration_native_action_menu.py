"""Actual native state machine and source tools with explicitly labelled TEST_DOUBLE replies.

No model quality, live HTTP acquisition or provider performance claim is made by
these tests. Original fixture bytes, scope checks, durable scheduler and budgets
are exercised without external I/O.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
from dossier_evidence import build
import integration_research as bridge
import native_research as native
import research_jobs as jobs
import science_runtime
from source_snapshot_store import save_ctgov_snapshot
from pharma_orchestra import backends
from pharma_orchestra.backends import ModelReply, ModelError
from pharma_orchestra.contracts import canonical, digest, ContractError
from pharma_orchestra.state import StateStore
from pharma_orchestra.scope_contracts import capability_context
from pharma_orchestra.tools import ToolContext, ToolError
from test_clinical_intelligence import secondary_raw, from_raw, N, DATE
from test_integration_native_research import inputs


class FivePhaseModel:
    """Canonical v2 has a controller plan plus four scripted model roles."""
    def __init__(self, invalid=None):
        self.roles=[];self.contexts=[];self.schemas=[];self.invalid=invalid
    def generate(self,role,system,context,schema,**kwargs):
        self.roles.append(role);self.contexts.append(deepcopy(context));self.schemas.append(deepcopy(schema))
        domain=context['goals'][0]['domain']
        if role=='planner':
            out=dict(goals=[dict(domain=domain,question='Check the saved protocol applicability only',priority=5)],
                     rationale='Inspect one verified source section before bounded review.')
        elif role=='researcher':
            if self.invalid=='old_payload':
                out=dict(tool='source.inspect',args_json=canonical(dict(source_id='available_snapshots.source_id',
                         section=['population','protocol'],offset=0)),domain=domain,reason='Legacy bad contract',stop=False)
            else:
                choice=next((x for x in context['ready_actions'] if x['tool']=='source.acquire'),None)
                # The composite compatibility test supplies an explicitly
                # authorized source.review; ordinary v2 offers source.acquire.
                if choice is None:choice=next((x for x in context['ready_actions'] if x['tool']=='source.review'),None)
                out=dict(action_id=self.invalid or (choice['action_id'] if choice else 'stop'),reason='Review the exact saved protocol; no invented arguments.')
        elif role=='verifier':
            quote=context['quote_options'][0]
            out=dict(quote_ids=[quote['quote_id']],status='supported',finding_id='',new_gap='',
                     reason='The inspected span supports only this bounded source reading.')
        elif role=='critic':
            out=dict(severity='none',source_id='',next_question='',continue_research=False,
                     reason='The source was read; wider obligations remain open.')
        else:
            supported=context['goals'][0]['status']=='supported_bounded'
            out=dict(text='Saved protocol was inspected; clinical benefit remains unestablished.' if supported else '',
                     source_ids=[context['sources'][0]['id']] if supported else [],
                     limitation='TEST_DOUBLE; full user obligations remain unresolved.')
        return ModelReply(out,'TEST_DOUBLE','SCRIPTED_ACTION_MENU_NOT_LLM',100,30,1,canonical(out))


class NativeActionMenu(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='native-menu-')
        self.addCleanup(self.temp.cleanup);self.directory=Path(self.temp.name)
        template,self.record,_=inputs()
        raw=secondary_raw()
        # Explicit synthetic primary bytes for the v2 population-first menu.
        # The real quoting path must derive its span from these retained bytes.
        raw['protocolSection'].setdefault('eligibilityModule',{})['eligibilityCriteria']=(
            'Inclusion Criteria:\n* Adults in the declared synthetic disease cohort.\n'
            '* Cohort identity must be verified against the source.')
        self.card,self.study=from_raw(raw)
        body=canonical(raw).encode()
        ref=save_ctgov_snapshot(body,nct=N,registry_version=self.study['updated'],as_of=DATE,data_root=self.directory)
        self.study.update(source_sha256=hashlib.sha256(body).hexdigest(),source_snapshot=ref)
        self.card['evidence']=build(self.card,self.card['clinical'],{N:self.study},{},N,DATE)
        self.card['research_scope']=deepcopy(template['research_scope'])
        self.card['research_scope']['candidate'].update(key=self.card['key'],name=self.card['name'])
        self.card['ncts']=[N]
        self.record['semantic_query']['analysis']=dict(intent='dossier',obligations=[
            dict(id='clinical-outcome',kind='clinical_assessment',text='Evaluate clinical benefit',
                 source={'start':0,'end':8,'text':'Evaluate'},source_question='Evaluate clinical benefit')])
        self.card['research_scope']['query']['semantic_query']=deepcopy(self.record['semantic_query'])
        ci.attach(self.card,{N:self.study})
        science_runtime.clear_cache()
        self.studies={N:self.study}
        self.budget=bridge.ResearchBudget(self.directory/'budget','DEEP')
        native.select_candidate(self.budget,[dict(key=self.card['key'])],
                                {self.card['key']:self.card['research_scope']},self.studies)
    def run_card(self,model,**extra):
        return bridge.research_card(self.card,query_record=self.record,directory=self.directory,
                    budget=self.budget,studies=self.studies,allow_model=True,backend=model,**extra)
    def service(self,domain='protocol',with_science=False):
        if with_science:self.card,self.record,self.studies=inputs()
        snapshots,discoveries,rejected=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        self.assertEqual(len(snapshots),1)
        actions=native.scientific_actions(self.card,snapshots)
        discoveries={'discovery-context':dict(candidate={'title':'Unadmitted metadata'},admission='requires_source_and_scope_review')}
        tools=native.ScopedTools(self.card,snapshots,discoveries,actions,self.record['semantic_query'])
        service=native.NativeOrchestra(self.directory/'service',tools,dict(semantic_query=self.record['semantic_query']))
        rid=service.create(dict(question='Check protocol',candidate={'key':self.card['key'],'name':'Candidate'},scope={'as_of':DATE,'nct_ids':[N],'agent_capability_registry':capability_context()},
            mode='DEEP',classification='private',required_domains=[domain],budget={'max_tokens':16000,'max_seconds':240}))['run_id']
        state=service.store.load(rid)
        return tools,service,state

    def test_controller_plan_and_four_model_roles_retain_bound_source_and_obligations(self):
        before=deepcopy(self.card);model=FivePhaseModel();result=self.run_card(model)
        report=result['orchestra'];receipt=result['integration_research']['native']
        self.assertEqual(model.roles,['researcher','verifier','researcher','critic','synthesizer'],receipt)
        self.assertEqual([x['tool'] for x in report['actions']],['source.acquire'])
        self.assertEqual([x['tool'] for x in receipt['scientific_tool_receipts']],['source.acquire'])
        self.assertEqual(receipt['utility']['acquired_sources'],1)
        self.assertEqual(receipt['utility']['inspected_sections'],1)
        self.assertEqual(receipt['utility']['new_scientific_executions'],0)
        self.assertGreater(receipt['utility']['reviewed_native_source_spans'],0)
        self.assertTrue(receipt['event_chain_valid']);self.assertFalse(receipt['changes_decision'])
        self.assertEqual(receipt['clinical_claims_added'],0)
        self.assertEqual(receipt['analysis_obligations'][0]['status'],'unresolved')
        self.assertFalse(receipt['full_question_completed'])
        self.assertEqual(self.card,before)
        self.assertEqual(result['clinical_intelligence'],before['clinical_intelligence'])
        self.assertEqual(self.budget.status()['charged_tokens'],650)
        self.assertEqual(len(receipt['atomic_operation_receipt_hashes']),1)
        self.assertEqual(report['plan']['origin'],'deterministic_bound_subtask')
        self.assertFalse(report['plan']['model_call'])
        self.assertEqual(native.MAX_SECONDS,240);self.assertEqual(native.MAX_TOKENS,16000)
        directory=next((self.directory/'integrated-research/cards').glob('*/native/state'))
        store=StateStore(directory);state=store.load(receipt['run_id'])
        operation=store.read_artifact(report['actions'][0]['result_hash'])
        data=operation['data'];source=next(iter(state['sources'].values()))
        self.assertTrue(source['primary_http_bytes_verified'])
        self.assertEqual(source['original_source_reference'],self.study['source_snapshot'])
        self.assertTrue(data['section_read'])
        self.assertEqual(len(data['operation_receipt_hashes']),1)
        self.assertEqual(store.read_artifact(data['operation_receipt_hashes'][0])['tool'],'source.acquire')
        quote=next(c for c,r in zip(model.contexts,model.roles) if r=='verifier')['quote_options'][0]['quote']
        self.assertIn(quote,data['text']);self.assertIn(quote,source['content'])
        choice=next(c for c,r in zip(model.contexts,model.roles) if r=='researcher')
        schema=model.schemas[0]
        self.assertEqual(set(schema['properties']),{'action_id','reason'})
        self.assertEqual(set(schema['properties']['action_id']['enum']),{'stop',*(x['action_id'] for x in choice['ready_actions'])})
        self.assertTrue(all(set(x)=={'action_id','tool','arguments','domain','purpose'} for x in choice['ready_actions']))
        request_event=next(e for e in store.events(receipt['run_id']) if e['kind']=='model_started' and e['payload']['role']=='researcher')
        request=store.read_artifact(request_event['payload']['request_hash'])
        self.assertNotIn('args_json',request['system'])
        self.assertIn('action_id',request['system'])
        self.assertTrue(all(r['measurement_level']=='model_call' for r in receipt['model_call_receipts']))

    def test_actual_bad_old_payload_is_rejected_without_tool_or_source(self):
        model=FivePhaseModel(invalid='old_payload');result=self.run_card(model)
        self.assertEqual(model.roles,['researcher'])
        self.assertEqual(result['orchestra']['actions'],[]);self.assertEqual(result['orchestra']['sources'],[])
        self.assertEqual(result['integration_research']['native']['status'],'blocked')
        self.assertEqual(result['clinical_intelligence'],self.card['clinical_intelligence'])

    def test_unknown_action_id_cannot_be_mapped_to_tool(self):
        result=self.run_card(FivePhaseModel(invalid='act_'+'0'*20))
        self.assertEqual(result['orchestra']['actions'],[])
        self.assertEqual(result['integration_research']['native']['scientific_tool_receipts'],[])
        self.assertEqual(result['integration_research']['native']['status'],'blocked')

    def test_preconditions_discovery_separation_and_scope_bound_ids(self):
        tools,service,state=self.service(with_science=True)
        menu={r['action_id']:r for r in service._bound_actions(state)}
        self.assertTrue(menu);self.assertEqual({x['tool'] for x in menu.values()},{'source.acquire'})
        sid=next(iter(tools.snapshots))
        # Unacquired explicit numerical action is forbidden by the real tool too.
        with self.assertRaises(ToolError):
            service.registry.invoke('science.execute',{'action_id':next(iter(tools.actions))},ToolContext(service.store,state,None))
        foreign=deepcopy(state);foreign['scope_key']='f'*64
        self.assertFalse(set(menu)&{r['action_id'] for r in service._bound_actions(foreign)})
        stale=deepcopy(state)
        first=next(iter(menu.values()))
        stale['actions']=[dict(tool=first['tool'],arguments=first['arguments'],status='ok',result_hash=service.store.artifact({'data':{}},'test_result'))]
        self.assertNotIn(next(iter(menu)),{r['action_id'] for r in service._bound_actions(stale)})
        with self.assertRaises((ContractError,ToolError)):
            service.registry.invoke('source.review',{'source_id':'src_'+'0'*24,'section':'protocol','offset':0},ToolContext(service.store,state,None))
        with self.assertRaises(ContractError):
            service.registry.invoke('source.review',{'source_id':sid,'section':['protocol'],'offset':0},ToolContext(service.store,state,None))
        self.assertEqual(tools.receipts,[])

    def test_composite_review_rejects_mismatched_subject_before_source_operation(self):
        tools,service,state=self.service()
        sid=next(iter(tools.snapshots))
        args=dict(source_id=sid,section='protocol',offset=0)
        foreign=deepcopy(state);foreign['request']['candidate']['key']='different-subject'
        with self.assertRaisesRegex(ToolError,'exact dossier subject'):
            service.registry.invoke('source.review',args,ToolContext(service.store,foreign,None))
        foreign=deepcopy(state);foreign['request']['scope']['nct_ids']=['NCT99999999']
        with self.assertRaisesRegex(ToolError,'exact scoped NCT'):
            service.registry.invoke('source.review',args,ToolContext(service.store,foreign,None))
        for candidate in ({}, {'id':None}, {'id':123}, {'key':False},
                          {'id':self.card['key'],'key':'different-subject'},
                          {'id':self.card['key'],'key':None}):
            with self.subTest(candidate=candidate):
                foreign=deepcopy(state);foreign['request']['candidate']=candidate
                with self.assertRaisesRegex(ToolError,'exact dossier subject'):
                    service.registry.invoke('source.review',args,ToolContext(service.store,foreign,None))
        self.assertEqual(tools.receipts,[]);self.assertEqual(state['sources'],{})

    def test_empty_primary_span_menu_keeps_review_insufficient_without_invented_quote(self):
        # The original thin fixture has no literal primary-source population
        # span long enough for the native quotation contract. Do not repair
        # that absence with model prose or an unseen part of the source.
        scope=deepcopy(self.card['research_scope'])
        raw=secondary_raw();self.card,self.study=from_raw(raw)
        body=canonical(raw).encode()
        ref=save_ctgov_snapshot(body,nct=N,registry_version=self.study['updated'],as_of=DATE,data_root=self.directory)
        self.study.update(source_sha256=hashlib.sha256(body).hexdigest(),source_snapshot=ref)
        self.card['evidence']=build(self.card,self.card['clinical'],{N:self.study},{},N,DATE)
        self.card['research_scope']=scope;self.card['ncts']=[N]
        ci.attach(self.card,{N:self.study});self.studies={N:self.study}
        before=deepcopy(self.card)
        tools,service,state=self.service()
        sid=next(iter(tools.snapshots));args=dict(source_id=sid,section='population',offset=0)
        result=service.registry.invoke('source.acquire',args,ToolContext(service.store,state,None))
        state['sources'][sid]=result['sources'][0]
        state['last_result']={k:v for k,v in result.items() if k!='sources'}
        state['last_source_ids']=[sid]
        state['phase']='review';state['status']='running'
        self.assertTrue(result['data']['section_read'])
        self.assertEqual(service._quote_menu(state),[])
        calls=[]
        class NoLiteralSpanModel:
            def generate(model,role,system,context,schema,**kwargs):
                calls.append(role)
                self.assertEqual(context['quote_options'],[])
                out=dict(quote_ids=[],status='insufficient',reason='No literal primary span on the actual read page.',
                         finding_id='',new_gap='')
                return ModelReply(out,'TEST_DOUBLE','SCRIPTED_NO_LITERAL_SPAN',100,30,1,canonical(out))
        service.backend=NoLiteralSpanModel()
        # The real controller builds the review schema, including finding_ids.
        service._step(state)
        self.assertEqual(calls,['verifier'])
        self.assertEqual(len(state['assessments']),1)
        self.assertEqual(state['assessments'][0]['status'],'insufficient')
        self.assertEqual(state['assessments'][0]['quote'],'')
        self.assertFalse(state['assessments'][0]['admitted'])
        self.assertEqual(state['gaps']['protocol']['status'],'open')
        self.assertEqual(state['gaps']['protocol']['evidence'],[])
        self.assertFalse(any(row['admitted'] for row in state['assessments']))
        self.assertEqual(self.card,before)

    def test_mutated_primary_sections_reference_and_direct_source_fail_closed(self):
        for field in ('primary_record','sections','source_reference'):
            with self.subTest(field=field):
                tools,service,state=self.service()
                sid=next(iter(tools.snapshots));ctx=ToolContext(service.store,state,None)
                tools.snapshots[sid][field]['tampered']=True
                with self.assertRaisesRegex(ToolError,'Frozen native inputs changed'):
                    tools.source(sid,ctx)
                with self.assertRaises(ToolError):
                    service.registry.invoke('source.review',dict(source_id=sid,section='protocol',offset=0),ctx)
                self.assertEqual(tools.receipts,[])
        tools,service,state=self.service()
        sid=next(iter(tools.snapshots));ctx=ToolContext(service.store,state,None)
        acquired=service.registry.invoke('source.acquire',dict(source_id=sid),ctx)
        state['sources'][sid]=acquired['sources'][0]
        tools.snapshots[sid]['sections']['protocol']['tampered_after_acquire']=True
        with self.assertRaises(ToolError):
            service.registry.invoke('source.inspect',dict(source_id=sid,section='protocol',offset=0),ctx)
        self.assertEqual([x['tool'] for x in tools.receipts],['source.acquire'])

    def test_cross_source_native_request_abstains_with_explicit_reason_and_keeps_request(self):
        card,record,studies=inputs()
        snapshots,_,_=native.prepare_sources(card,record,studies,self.directory)
        row=next(iter(snapshots.values()))
        ids=row['source_claim_ids'][:2]
        self.assertEqual(len(ids),2)
        # Exact precondition: two independently bound source memberships. No
        # model or numerical call is used to manufacture a second observation.
        scoped={'src_'+'1'*24:dict(row,source_claim_ids=[ids[0]]),
                'src_'+'2'*24:dict(row,source_claim_ids=[ids[1]])}
        request=deepcopy(card['scientific_tool_requests'][0])
        request['inputs']['input_claim_ids']=ids
        card['scientific_tool_requests']=[request]
        before=deepcopy(card);rejected=[]
        self.assertEqual(native.scientific_actions(card,scoped,holds=rejected),{})
        self.assertEqual(rejected[0]['reason'],'native_multi_source_review_unsupported')
        self.assertEqual(rejected[0]['canonical_request_sha256'],science_runtime.digest(request))
        self.assertEqual(rejected[0]['status'],'blocked')
        self.assertFalse(rejected[0]['invoked']);self.assertFalse(rejected[0]['clinical_obligations_closed'])
        self.assertEqual(card,before)

    def test_wall_boundary_reserves_final_roles_without_model_or_gap_closure(self):
        import time
        from types import SimpleNamespace
        tools,service,state=self.service()
        state.update(phase='research',status='running')
        service.backend=SimpleNamespace(deadline=time.monotonic()+130)
        self.assertIsNone(service._model(state,'researcher',{}))
        self.assertEqual(state['phase'],'critic')
        self.assertEqual(state['usage']['model_attempts'],0)
        self.assertEqual(state['gaps']['protocol']['status'],'open')
        event=service.store.events(state['run_id'])[-1]
        self.assertEqual(event['kind'],'native_walltime_reserved')
        self.assertEqual(event['payload']['estimate_basis'],'configured_per_call_ceiling_not_measured_latency')
        self.assertEqual(event['payload']['reserved_final_roles'],['critic','synthesizer'])
        self.assertGreater(event['payload']['required_seconds'],event['payload']['remaining_seconds'])

    def test_cancel_between_atomic_source_operations_retains_only_completed_receipt(self):
        self.atomic_control('cancel')
    def test_pause_between_atomic_source_operations_resumes_without_new_model_planning(self):
        self.atomic_control('pause')
    def atomic_control(self,action):
        scheduler=jobs.Scheduler(self.directory/'jobs')
        self.addCleanup(scheduler.shutdown)
        entered=threading.Event();release=threading.Event();self.addCleanup(release.set)
        acquire=native.ScopedTools.acquire
        first=[True]
        def bounded_acquire(scoped,args,ctx):
            result=acquire(scoped,args,ctx)
            if first[0]:
                first[0]=False
                jobs.progress(None,'source_acquired',completed_atomic_operations=1,next_operation='source.inspect')
                entered.set()
                if not release.wait(30):raise RuntimeError('Test acquisition was not released')
            return result
        # Exercise the preserved v1 composite as an explicit tool consumer,
        # without reintroducing it into the canonical v2 model menu.
        ordinary_menu=native.NativeOrchestra._bound_actions
        def composite_menu(service,state):
            rows=ordinary_menu(service,state)
            result=[]
            for row in rows:
                if row['tool']!='source.acquire':continue
                row=deepcopy(row);row['tool']='source.review'
                row['action_id']='act_'+digest([state['scope_key'],row['tool'],row['arguments']])[:24]
                result.append(row)
            return result
        model=FivePhaseModel()
        with patch.object(native.ScopedTools,'acquire',bounded_acquire),patch.object(native.NativeOrchestra,'_bound_actions',composite_menu):
            task=scheduler.submit('atomic-native','dossiers',{},lambda payload:self.run_card(model))
            self.assertTrue(entered.wait(30))
            if action=='pause':scheduler.pause('atomic-native')
            else:scheduler.request_cancel('atomic-native')
            release.set()
            with self.assertRaises(jobs.Paused if action=='pause' else jobs.Cancelled):task.result(30)
            status=scheduler.status('atomic-native')
            self.assertEqual(status['state'],'paused' if action=='pause' else 'cancelled')
            self.assertEqual(status['jobs'][0]['failures'],0)
            self.assertEqual(status['jobs'][0]['progress']['completed_atomic_operations'],1)
            native_dir=next((self.directory/'integrated-research/cards').glob('*/native'))
            receipt=json.loads((native_dir/'control-receipt.json').read_text())
            self.assertEqual([r['tool'] for r in receipt['partial_tool_operations']],['source.acquire'])
            store=StateStore(native_dir/'state');state=store.load(receipt['run_id'])
            self.assertEqual(state['sources'],{});self.assertEqual(state['actions'],[])
            self.assertEqual(state['pending']['tool'],'source.review')
            self.assertEqual(store.read_artifact(receipt['partial_tool_receipt_hashes'][0])['tool'],'source.acquire')
            self.assertEqual(model.roles,['researcher'])
            if action=='pause':
                result=scheduler.resume('atomic-native')['dossiers'].result(45)
                self.assertEqual(model.roles,['researcher','verifier','critic','synthesizer'])
                self.assertEqual(result['integration_research']['native']['utility']['inspected_sections'],1)
                self.assertEqual(self.budget.status()['charged_tokens'],520)
                resumed=store.load(receipt['run_id'])
                self.assertEqual(resumed['interruptions'],1)
                self.assertEqual(resumed['usage']['tool_calls'],2)
                self.assertGreaterEqual(resumed['usage']['interrupted_seconds_reserve'],state['pending']['reserved_seconds'])
                self.assertFalse(resumed['usage']['usage_complete'])
                self.assertEqual(len(resumed['actions']),1)
                self.assertEqual(len(result['integration_research']['native']['execution_receipts']),1)
            else:
                with self.assertRaises(jobs.Cancelled):scheduler.resume('atomic-native')


class RuntimeTiming(unittest.TestCase):
    def frame(self,**changes):
        row=dict(schema='local-model-phase-timing/1',phase='load',cache_mode='cold_per_call',
                 **{name:None for name in backends._RUNNER_TIMING_FIELDS})
        row.update(runtime_import_ms=2,llama_init_ms=3,load_ms=7);row.update(changes)
        return 'ORCHESTRA_METRICS:'+json.dumps(row)+'\n'
    def test_partial_timing_does_not_invent_inference_or_disposal(self):
        value=backends._runner_metrics(self.frame().encode())
        self.assertEqual(value['load_ms'],7)
        self.assertIsNone(value['inference_ms']);self.assertIsNone(value['dispose_ms'])
        self.assertIsNone(backends._runner_metrics('unrelated safe log'))
        for change in ({'load_ms':True},{'load_ms':-1},{'prompt':'secret'},{'phase':'unexpected'}):
            with self.subTest(change=change),self.assertRaises(ModelError):
                backends._runner_metrics(self.frame(**change))
    def backend(self,directory):
        root=Path(directory);(root/'node_modules/node-llama-cpp/dist').mkdir(parents=True)
        (root/'model.gguf').write_bytes(b'TEST_DOUBLE_NOT_GGUF')
        (root/'node_modules/node-llama-cpp/dist/index.js').write_text('// TEST_DOUBLE')
        return backends.NodeLlamaBackend(root,root/'own-model.lock',gpu=False,context_limit=4096)
    def test_successful_provider_reply_keeps_numeric_phase_metrics_and_usage(self):
        with tempfile.TemporaryDirectory(prefix='native-timing-') as directory:
            backend=self.backend(directory)
            envelope=dict(text='{"ok":true}',model='TEST_DOUBLE_NOT_LLM',input_tokens=17,output_tokens=4,stop_reason='eogToken')
            output=self.frame(phase='total',context_ms=2,inference_ms=11,dispose_ms=1,total_ms=26)
            output+='ORCHESTRA_REPLY:'+json.dumps(envelope)+'\n'
            with patch.object(backends.shutil,'which',return_value='/test/node'),patch.object(backends.subprocess,'run',return_value=subprocess.CompletedProcess([],0,output,'')) as process:
                reply=backend.generate('researcher','Inspect source',{},dict(type='object',properties={'ok':{'type':'boolean'}},required=['ok'],additionalProperties=False),timeout_s=2)
            self.assertEqual(process.call_count,1)
            self.assertEqual((reply.input_tokens,reply.output_tokens),(17,4))
            self.assertEqual(reply.runtime_metrics['runner']['inference_ms'],11)
            self.assertIsNotNone(reply.runtime_metrics['lease_wait_ms'])
            self.assertIsNotNone(reply.runtime_metrics['subprocess_ms'])
    def test_timeout_preserves_partial_metrics_without_zero_token_claim(self):
        with tempfile.TemporaryDirectory(prefix='native-timing-') as directory:
            backend=self.backend(directory)
            failure=subprocess.TimeoutExpired(['/test/node'],2,output=self.frame().encode())
            with patch.object(backends.shutil,'which',return_value='/test/node'),patch.object(backends.subprocess,'run',side_effect=failure):
                with self.assertRaises(ModelError) as caught:
                    backend.generate('researcher','Inspect source',{},dict(type='object'),timeout_s=2)
            self.assertEqual(caught.exception.code,'model_timeout')
            metrics=caught.exception.runtime_metrics
            self.assertEqual(metrics['runner']['load_ms'],7)
            self.assertIsNone(metrics['runner']['inference_ms'])
            self.assertIsNone(metrics['runner']['dispose_ms'])
            self.assertFalse(hasattr(caught.exception,'input_tokens'))


if __name__=='__main__':unittest.main()
