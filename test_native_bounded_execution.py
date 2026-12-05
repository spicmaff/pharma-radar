"""Offline regression of failures observed in the real 6831 native run.

Model output below is explicitly scripted; no live model quality is inferred.
The ordinary state machine, scoped executor, admission and calculations are real.
"""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import agent_capability_registry as capability
import native_research as native
import science_runtime
from pharma_orchestra.backends import ModelError, ModelReply
from pharma_orchestra.contracts import ACTION_SCHEMA, ContractError, canonical, digest, normalize_request, validate
from pharma_orchestra.scope_contracts import authorize_call, capability_context
from pharma_orchestra.state import StateStore
from pharma_orchestra.tools import ToolContext, ToolError
import test_integration_native_research as fixtures
from test_integration_native_research import ScriptedNativeModel


class CapturedModel(ScriptedNativeModel):
    def __init__(self):
        super().__init__();self.calls=[]
    def generate(self,role,system,context,schema,**options):
        self.calls.append(deepcopy(dict(role=role,system=system,context=context,schema=schema,options=options)))
        return super().generate(role,system,context,schema,**options)


class NativeBoundedExecution(unittest.TestCase):
    setUp=fixtures.NativeContinuation.setUp
    select=fixtures.NativeContinuation.select
    run_card=fixtures.NativeContinuation.run_card

    def scoped(self, discoveries=None):
        snapshots,discovered,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        tools=native.ScopedTools(self.card,snapshots,discoveries or discovered,
            native.scientific_actions(self.card,snapshots),self.record['semantic_query'])
        full=dict(selected_research_gap=dict(missing_input='safety_denominator'),
                  semantic_query=self.record['semantic_query'])
        service=native.NativeOrchestra(self.directory/'direct-native',tools,full)
        request=normalize_request(dict(question='Inspect source-bound protocol population',
            candidate=dict(id=self.card['key'],name=self.card['name']),
            scope=dict(as_of=self.record['semantic_query']['retrieval']['end'],nct_ids=self.card['ncts'],
                       agent_capability_registry=capability_context()),
            mode='DEEP',classification='private',required_domains=['protocol'],
            initial_gaps=[dict(domain='protocol',question='Inspect saved protocol scope')],
            runtime_policy=dict(reserve_final_roles=True,context_char_limit=6800,output_tokens=320),
            budget=dict(max_tokens=16000,max_seconds=180,max_model_calls=9,max_tool_calls=3)))
        state=service.store.load(service.create(request)['run_id'])
        return tools,service,state

    def native_path(self):
        return next((self.directory/'integrated-research/cards').glob('*/native'))

    def test_complete_population_blocks_and_bound_quote_ids_preserve_read_range(self):
        _,service,state=self.scoped()
        first='* Eligibility requires either:\\n  1. ER and PgR negative AND HER2 negative\\n  2. ER and/or PgR positive, HER2 negative'
        second='* Documented germline mutation in BRCA1 or BRCA2; variant evidence required.'
        page='{"eligibilityCriteria":"Inclusion:\\n'+first+'\\n'+second+'\\n* Unfinished exclusion e.g. missing'
        sid='src_page_fixture'
        state['sources'][sid]=dict(id=sid,type='trial_registry',date='2026-01-01',content=page+' tail"}')
        state['last_result']=dict(data=dict(source_id=sid,text=page,section='population',section_read=True,
                                           offset=0,next_offset=len(page),truncated=True))
        options=service._quote_menu(state)
        self.assertEqual([o['quote'] for o in options],[first,second])
        self.assertEqual([o['quote_id'] for o in options],['q0','q1'])
        for row in options:
            self.assertIn(row['quote'],page)
            self.assertIn(row['quote'],state['sources'][sid]['content'])
            self.assertEqual(int(row['locator_hint'].split('@')[1]),page.index(row['quote']))
        context=service._context(state,'verifier')
        self.assertTrue(context['read_range']['truncated'])
        self.assertEqual(context['read_range']['next_offset'],len(page))
        schema=service._bounded_schema(state,'verifier',native.REVIEW_SCHEMA)
        self.assertNotIn('quote',schema['properties'])
        self.assertEqual(schema['properties']['quote_ids']['items']['enum'],['q0','q1'])
        with self.assertRaises(ContractError):
            validate(dict(quote_ids=['invented'],status='supported',reason='bad',finding_id='',new_gap=''),schema)
        with self.assertRaises(ContractError):validate(dict(quote_ids=[],status='fabricated',reason='',finding_id='',new_gap=''),schema)
        self.assertEqual(state['assessments'],[])

    def test_second_inspection_page_remains_current_after_another_calculation(self):
        tools,service,state=self.scoped();sid=next(iter(tools.snapshots))
        snapshots=deepcopy(tools.snapshots)
        snapshots[sid]['sections']['population']={
            'eligibilityCriteria':'Opening '+'x'*1770+'\n* Second-page cohort includes both A and B.\n* Genotype and age limits apply.\n* '+('tail '*500)}
        tools=native.ScopedTools(self.card,snapshots,tools.discoveries,tools.actions,tools.semantic)
        service.scoped_tools=tools;service.registry=tools.registry()
        context=ToolContext(service.store,state,None)
        acquired=tools.registry().invoke('source.acquire',dict(source_id=sid,section='population',offset=0),context)
        state['sources'][sid]=acquired['sources'][0]
        state['actions'].append(dict(tool='source.acquire',status='ok',domain='protocol',result_hash=service.store.artifact(acquired,'test_tool_result')))
        state['last_result']=acquired
        read=tools.registry().invoke('source.inspect',dict(source_id=sid,section='population',offset=1800),context)
        self.assertTrue(read['data']['section_read'])
        state['actions'].append(dict(tool='source.inspect',status='ok',domain='protocol',result_hash=service.store.artifact(read,'test_tool_result')))
        state['last_result']=read
        for after_calculation in (False,True):
            if after_calculation: state['last_result']=dict(data=dict(response_hash='fixture-calculation-hash'))
            view=service._context(state,'verifier')
            self.assertEqual(view['read_range']['offset'],1800)
            self.assertEqual(view['read_range']['next_offset'],3600)
            self.assertTrue(view['read_range']['truncated'])
            self.assertTrue(view['quote_options'])
            for row in view['quote_options']:
                self.assertIn(row['quote'],read['data']['text'])
                self.assertNotIn(row['quote'],acquired['data']['text'])
                self.assertGreaterEqual(int(row['locator_hint'].split('@')[-1]),1800)

    def test_maximum_wire_json_for_cyrillic_and_escaped_quotes_fits_output_byte_ceiling(self):
        tools,service,state=self.scoped()
        for sid in tools.snapshots:state['sources'][sid]=dict(id=sid,type='trial_registry',date='2026-01-01',content='')
        state['criticisms']=[dict(finding_id='crit_'+'a'*16)]
        def maximum(schema,char):
            if 'enum' in schema:return max(schema['enum'],key=lambda x:len(canonical(x).encode()))
            if schema['type']=='string':return char*schema['maxLength']
            if schema['type']=='array':return [maximum(schema['items'],char) for _ in range(schema['maxItems'])]
            if schema['type']=='object':return {k:maximum(v,char) for k,v in schema['properties'].items()}
            if schema['type']=='boolean':return False
            raise AssertionError(schema)
        for role,schema in [('verifier',native.REVIEW_SCHEMA),('critic',native.CRITIC_SCHEMA),('synthesizer',native.SYNTHESIS_SCHEMA)]:
            wire=service._bounded_schema(state,role,schema)
            for char in ('Ж','"','\\'):
                result=maximum(wire,char);validate(result,wire)
                self.assertLessEqual(len(canonical(result).encode()),native.MAX_ROLE_OUTPUT_TOKENS,(role,char))

    def test_verifier_wire_decodes_to_original_admission_and_preserves_partial_status(self):
        model=CapturedModel();result=self.run_card(model)
        self.assertIn('verifier',model.roles)
        self.assertEqual(model.roles[-2:],['critic','synthesizer'])
        store=StateStore(self.native_path()/'state')
        state=store.load(result['integration_research']['native']['run_id'])
        self.assertTrue(state['assessments'])
        self.assertEqual(state['assessments'][0]['status'],'insufficient')
        for row in state['assessments']:
            self.assertIn(row['quote'],state['sources'][row['source_id']]['content'])
        decoded=[e for e in store.events(state['run_id']) if e['kind']=='native_review_decoded']
        self.assertEqual(len(decoded),len([r for r in model.roles if r=='verifier']))
        self.assertFalse(result['integration_research']['native']['full_question_completed'])
        for call in model.calls:
            self.assertLessEqual(call['options']['max_output_tokens'],512)
            if call['role']=='critic':
                item=call['schema']['properties']
                self.assertEqual(item['reason']['maxLength'],80)
                self.assertEqual(item['next_question']['maxLength'],64)

    def test_failed_generation_metering_is_preserved_without_counting_a_reply(self):
        class Incomplete(CapturedModel):
            def generate(self,role,*args,**kwargs):
                if role=='critic':
                    self.roles.append(role)
                    raise ModelError('Bounded generation ended',code='incomplete_generation',
                        diagnostics=dict(stop_reason='maxTokens',input_tokens=701,output_tokens=512,
                                         text='PRIVATE PARTIAL OUTPUT MUST NOT PERSIST'))
                return super().generate(role,*args,**kwargs)
        model=Incomplete();result=self.run_card(model)
        receipt=result['integration_research']['native']
        self.assertEqual(receipt['status'],'blocked')
        verified=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        failed=verified['model_call_receipts'][-1]
        self.assertFalse(failed['reply_received'])
        self.assertTrue(failed['inference_performed']);self.assertTrue(failed['measured'])
        self.assertEqual(failed['accounting'],'provider_failure_measurement')
        self.assertEqual(failed['charged_tokens'],1213)
        self.assertEqual(receipt['model_calls'],len(model.roles)-1)
        store=StateStore(self.native_path()/'state');state=store.load(receipt['run_id'])
        failure=store.read_artifact(failed['provider_failure_hash'])
        self.assertEqual(failure['diagnostics'],dict(stop_reason='maxTokens',input_tokens=701,output_tokens=512))
        self.assertNotIn('PRIVATE PARTIAL',canonical(failure))
        self.assertEqual(state['last_error']['diagnostics'],failure['diagnostics'])
        self.assertEqual(state['usage']['charged_tokens'],(len(model.roles)-1)*130+1213)
        self.assertEqual(self.budget.status()['charged_tokens'],state['usage']['charged_tokens'])
        cached=native.verify_native_execution(self.native_path(),receipt)
        self.assertTrue(all(r['invocation']=='cached_prior' for r in cached['model_call_receipts']))
        bad=deepcopy(receipt);bad['model_call_receipts'][-1]['charged_tokens']=0
        with self.assertRaises(ValueError):native.verify_native_execution(self.native_path(),bad)

    def test_failed_generation_without_usable_metering_remains_unknown_and_reserved(self):
        class Incomplete(CapturedModel):
            def generate(self,role,*args,**kwargs):
                if role=='critic':
                    self.roles.append(role)
                    raise ModelError('Unknown failed usage',code='incomplete_generation',
                        diagnostics=dict(stop_reason='abort',input_tokens=True,output_tokens=-1))
                return super().generate(role,*args,**kwargs)
        result=self.run_card(Incomplete());receipt=result['integration_research']['native']
        verified=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        failed=verified['model_call_receipts'][-1]
        self.assertFalse(failed['reply_received']);self.assertFalse(failed['measured'])
        self.assertEqual(failed['inference_performed'],'unknown')
        self.assertEqual(failed['accounting'],'unknown_provider_usage')
        self.assertIsNone(failed['input_tokens']);self.assertGreater(failed['charged_tokens'],0)
        store=StateStore(self.native_path()/'state')
        self.assertEqual(store.read_artifact(failed['provider_failure_hash'])['diagnostics'],dict(stop_reason='abort'))

    def test_all_native_input_collections_are_frozen_before_source_use(self):
        mutations={
            'snapshots':lambda tools:tools.snapshots[next(iter(tools.snapshots))]['sections'].__setitem__('population',{'injected':'changed'}),
            'discoveries':lambda tools:tools.discoveries.__setitem__('injected',{}),
            'actions':lambda tools:tools.actions.__setitem__('injected',{}),
            'semantic':lambda tools:tools.semantic.__setitem__('injected',True)}
        for name,mutate in mutations.items():
            with self.subTest(field=name):
                snapshots,discovered,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
                tools=native.ScopedTools(self.card,snapshots,discovered,native.scientific_actions(self.card,snapshots),self.record['semantic_query'])
                registry=tools.registry();sid=next(iter(snapshots))
                mutate(tools)
                with self.assertRaisesRegex(ToolError,'Frozen native inputs changed'):
                    registry.invoke('source.acquire',dict(source_id=sid,section='population',offset=0),None)
                self.assertEqual(tools.receipts,[])

    def test_multi_source_native_scientific_request_is_held_without_execution_or_alias_duplicates(self):
        snapshots,_,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        card=deepcopy(self.card)
        request=deepcopy(card['scientific_tool_requests'][0]);ids=request['inputs']['input_claim_ids']
        other=next(c['id'] for c in card['clinical_intelligence']['claims'] if c['id'] not in ids)
        request['inputs']['input_claim_ids']=ids+[other]
        card['science_requests']=[request]
        card['scientific_tool_requests']=[dict(deepcopy(request),request_id='same-packet-other-label')]
        first=next(iter(snapshots));fake=deepcopy(snapshots)
        fake[first]['source_claim_ids']=ids
        fake['src_other_snapshot']=dict(source_claim_ids=[other])
        original=deepcopy(card);holds=[]
        with patch.object(science_runtime,'dispatch_request',side_effect=AssertionError('Native selection cannot execute science')):
            self.assertEqual(native.scientific_actions(card,fake,holds=holds),{})
        self.assertEqual(card,original)
        self.assertEqual(len(holds),1)
        self.assertEqual(holds[0]['reason'],'native_multi_source_review_unsupported')
        self.assertEqual(holds[0]['source_ids'],sorted([first,'src_other_snapshot']))
        self.assertFalse(holds[0]['invoked'])
        self.assertFalse(holds[0]['clinical_obligations_closed'])
        expected=science_runtime.digest({k:v for k,v in request.items() if k!='request_id'})
        self.assertEqual(holds[0]['canonical_request_sha256'],expected)

    def test_nonempty_multi_source_hold_roundtrips_real_native_controller_and_verifier(self):
        import clinical_intelligence as ci
        import integration_research as bridge
        from dossier_evidence import build
        from test_clinical_intelligence import DATE
        original_nct=next(iter(self.studies));other_nct='NCT00000002'
        self.studies[other_nct]=deepcopy(self.studies[original_nct])
        self.studies[other_nct].update(nct=other_nct,url='https://clinicaltrials.gov/study/'+other_nct,source_sha256='b'*64)
        self.card['ncts']=[original_nct,other_nct]
        second=deepcopy(self.card['clinical'][0]);second['nct']=other_nct
        self.card['clinical'].append(second)
        self.card['research_scope']['ncts']=[original_nct,other_nct]
        self.card['research_scope']['cohort_status'][other_nct]='in_scope'
        self.record['semantic_query']['retrieval']['identifiers']=[original_nct,other_nct]
        self.card['research_scope']['query']['semantic_query']=deepcopy(self.record['semantic_query'])
        self.card['evidence']=build(self.card,self.card['clinical'],self.studies,{},original_nct,DATE)
        ci.attach(self.card,self.studies)
        claims=self.card['clinical_intelligence']['claims']
        ids=[next(c['id'] for c in claims if c['study']==nct and c['kind']=='safety_counts' and c['scope'] in ('candidate','regimen'))
             for nct in (original_nct,other_nct)]
        request=dict(schema=science_runtime.SCHEMA,tool='clinical.binary_comparison',
            binding=science_runtime.request_binding(self.card),inputs=dict(input_claim_ids=ids,parameters=dict(ci_level=0.99)))
        self.card['science_requests']=[request]
        self.card['scientific_tool_requests']=[dict(deepcopy(request),request_id='same-multi-source-input')]
        self.budget=bridge.ResearchBudget(self.directory/'multi-budget','DEEP');self.select()
        original=deepcopy(self.card)
        with patch.object(science_runtime,'dispatch_request',side_effect=AssertionError('Held request must not execute')):
            result=self.run_card(CapturedModel())
        self.assertEqual(self.card,original)
        receipt=result['integration_research']['native']
        self.assertIn('run_id',receipt)
        self.assertEqual(len(receipt['scientific_action_holds']),1)
        hold=receipt['scientific_action_holds'][0]
        self.assertEqual(hold['reason'],'native_multi_source_review_unsupported')
        self.assertFalse(hold['invoked']);self.assertEqual(len(hold['source_ids']),2)
        store=StateStore(self.native_path()/'state')
        contract=store.read_artifact(receipt['full_contract_hash'])
        self.assertEqual(contract['scientific_action_holds'],[hold])
        verified=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        self.assertEqual(verified['scientific_action_holds'],[hold])
        self.assertTrue(verified['verified'])
        self.assertFalse(verified['clinical_obligations_closed'])
        self.assertTrue(all(r['tool_id']!='science.execute' for r in verified['execution_receipts']))
        cached=native.verify_native_execution(self.native_path(),receipt)
        self.assertEqual(cached['scientific_action_holds'],[hold])
        self.assertTrue(all(r['invocation']=='cached_prior' for r in cached['model_call_receipts']))

    def test_invented_scientific_action_hold_cannot_be_attached_as_verified_history(self):
        result=self.run_card(CapturedModel());receipt=result['integration_research']['native']
        verified=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        self.assertEqual(verified['scientific_action_holds'],[])
        bad=deepcopy(receipt);bad['scientific_action_holds']=[dict(status='blocked',reason='invented')]
        with self.assertRaisesRegex(ValueError,'immutable selection contract'):
            native.verify_native_execution(self.native_path(),bad)

    def test_exact_selector_replaces_misleading_argument_templates_and_keeps_guards(self):
        model=CapturedModel();result=self.run_card(model)
        tools,_,_=self.scoped()
        first=model.calls[0]
        self.assertEqual(first['role'],'researcher')
        self.assertEqual(set(first['schema']['properties']),{'action_id','reason'})
        self.assertTrue(first['context']['ready_actions'])
        self.assertEqual({a['tool'] for a in first['context']['ready_actions']},{'source.acquire'})
        for call in model.calls:
            if call['role']!='researcher':continue
            self.assertNotIn('sources.id',canonical(call['context']))
            for choice in call['context']['ready_actions']:
                validate(choice['arguments'],tools.registry().tools[choice['tool']].input_schema)
                self.assertIn(choice['action_id'],call['schema']['properties']['action_id']['enum'])
                if 'section' in choice['arguments']:
                    self.assertIsInstance(choice['arguments']['section'],str)
        self.assertTrue(all(a['authorization']['authorization']=='registry_authorized' for a in result['orchestra']['actions']))
        self.assertTrue(all(a['tool']!='retrieval.inspect' for a in result['orchestra']['actions']))
        self.assertTrue(result['orchestra']['remaining_gaps'])

    def test_invalid_selector_cannot_invoke_any_tool_or_fabricate_arg_defaults(self):
        class Invalid(CapturedModel):
            def generate(self,*args,**kwargs):
                reply=super().generate(*args,**kwargs)
                if args[0]=='researcher':reply.content=dict(action_id='sources.id',reason='Invalid regression fixture')
                return reply
        result=self.run_card(Invalid())
        self.assertEqual(result['orchestra']['actions'],[])
        self.assertEqual(result['orchestra']['stop_reason'],'model_error')
        receipt=result['integration_research']['native']
        verified=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        self.assertEqual(verified['execution_receipts'],[])
        self.assertEqual(len(verified['model_call_receipts']),1)
        self.assertFalse(verified['clinical_obligations_closed'])

    def test_strict_section_and_source_enum_reject_observed_bad_shapes(self):
        tools,service,state=self.scoped();sid=next(iter(tools.snapshots))
        ctx=ToolContext(service.store,state,None)
        for args in [dict(source_id=sid,section=list(native.SECTIONS),offset=0),
                     dict(source_id='sources.id',section='protocol',offset=0),
                     dict(source_id=sid,section='unknown',offset=0),
                     dict(source_id=sid,section='protocol',offset=-1)]:
            with self.assertRaises((ContractError,ToolError)):
                tools.registry().invoke('source.acquire',args,ctx)
        self.assertEqual(tools.receipts,[])

    def test_open_and_read_is_one_real_bounded_operation_with_exact_page_cursor(self):
        tools,service,state=self.scoped();sid=next(iter(tools.snapshots))
        material=canonical(tools.snapshots[sid]['sections']['safety'])
        result=tools.registry().invoke('source.acquire',dict(source_id=sid,section='safety',offset=0),
                                      ToolContext(service.store,state,None))
        self.assertEqual(result['data']['text'],material[:1800])
        self.assertEqual(result['data']['next_offset'],1800 if len(material)>1800 else None)
        self.assertEqual(len(tools.receipts),1)
        self.assertEqual(tools.receipts[0]['tool'],'source.acquire')
        self.assertTrue(tools.receipts[0]['section_read'])
        self.assertEqual(tools.receipts[0]['text_sha256'],digest(material[:1800]))
        self.assertEqual(result['network_requests'],0)

    def test_unadmitted_discovery_not_offered_for_protocol_gap(self):
        tools,service,state=self.scoped({'disc_fixture':dict(candidate=dict(title='Unadmitted synthetic metadata'),
            verified_blob_hashes=['0'*64],admission='requires_source_and_scope_review')})
        self.assertIn('retrieval.inspect',tools.registry().tools)
        self.assertNotIn('retrieval.inspect',[a['tool'] for a in service._bound_actions(state)])
        self.assertNotIn('retrieval.inspect',[t['name'] for t in service._research_catalog(state)])

    def test_native_contracts_require_explicit_registry_authority_and_domain(self):
        _,_,state=self.scoped()
        allowed=authorize_call(state['request'],'source.acquire','protocol')
        self.assertEqual(allowed['authorization'],'registry_authorized')
        with self.assertRaises(ValueError):authorize_call(state['request'],'science.execute','economics')
        with self.assertRaises(ValueError):authorize_call(state['request'],'retrieval.inspect','protocol')
        with self.assertRaises(ValueError):authorize_call(state['request'],'source.acquire','unclassified')
        state['request']['scope']['agent_capability_registry']['registry_sha256']='0'*64
        with self.assertRaises(ValueError):authorize_call(state['request'],'source.acquire','protocol')
        for tid,callable_name in capability.SCOPED_NATIVE_CALLABLES.items():
            entry=capability.tool(tid)
            self.assertEqual(entry['callable'],callable_name)
            self.assertEqual(entry['source']['module'],'native_research.py')
            self.assertIn('scoped_native_executor_required',entry['applicability']['prerequisites'])
            bad=capability.registry()
            next(t for t in bad['tools'] if t['tool_id']==tid)['kind']='unscoped'
            self.assertFalse(capability.validate_registry(bad)['valid'])

    def test_observed_latency_reserves_final_roles_before_more_research(self):
        _,service,state=self.scoped()
        state.update(phase='research');state['usage'].update(model_calls=2,active_seconds=80)
        with patch.object(service,'_remaining_seconds',return_value=95):
            self.assertIsNone(service._model(state,'researcher',ACTION_SCHEMA))
        self.assertEqual(state['phase'],'critic')
        self.assertEqual(state['stop_request_kind'],'resource_reserve')
        self.assertEqual(state['usage']['model_attempts'],0)
        event=service.store.events(state['run_id'])[-1]
        self.assertEqual(event['kind'],'native_walltime_reserved')
        self.assertEqual(event['payload']['reserved_final_roles'],['critic','synthesizer'])
        self.assertEqual(event['payload']['estimated_call_seconds'],45)

    def test_receipt_replay_matches_real_events_and_cache_never_claims_new_work(self):
        result=self.run_card(CapturedModel());receipt=result['integration_research']['native']
        current=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        self.assertEqual([r['tool_id'] for r in current['execution_receipts']],['source.acquire','science.execute'])
        self.assertTrue(all(r['invocation']=='current' for r in current['execution_receipts']))
        self.assertTrue(all(r['origin']=='native_controller_event_log' for r in current['execution_receipts']))
        self.assertTrue(all(r['authorization']['authorization']=='registry_authorized' for r in current['execution_receipts']))
        self.assertFalse(current['changes_decision'])
        self.assertFalse(current['clinical_obligations_closed'])
        cache=native.verify_native_execution(self.native_path(),receipt)
        self.assertTrue(all(r['invocation']=='cached_prior' for r in cache['execution_receipts']+cache['model_call_receipts']))
        self.assertEqual(current['card_binding'],cache['card_binding'])
        self.assertEqual(len(current['model_call_receipts']),receipt['model_calls'])
        self.assertEqual(current['execution_receipts'][1]['scientific_receipt']['outcome'],'calculated')

    def test_changed_receipt_or_artifact_is_rejected_before_ledger_attachment(self):
        result=self.run_card(CapturedModel());receipt=result['integration_research']['native']
        bad=deepcopy(receipt);bad['execution_receipts'][0]['result_sha256']='0'*64
        with self.assertRaises(ValueError):native.verify_native_execution(self.native_path(),bad)
        bad=deepcopy(receipt);bad['model_call_receipts'][0]['input_tokens']=0
        with self.assertRaises(ValueError):native.verify_native_execution(self.native_path(),bad)
        native_store=StateStore(self.native_path()/'state')
        key=receipt['execution_receipts'][0]['result_sha256']
        with native_store.connect() as db:db.execute('UPDATE artifacts SET body=? WHERE hash=?',('{}',key))
        with self.assertRaises((ContractError,ValueError)):
            native.verify_native_execution(self.native_path(),receipt)

    def test_model_history_omission_accounting_and_invocation_boundary_tamper_are_rejected(self):
        result=self.run_card(CapturedModel());receipt=result['integration_research']['native']
        bad=deepcopy(receipt);bad['model_call_receipts'].pop();bad['model_calls']-=1
        with self.assertRaises(ValueError):native.verify_native_execution(self.native_path(),bad)
        for field,value in [('charged_tokens',0),('accounting','provider_measurement'),('inference_performed',False)]:
            bad=deepcopy(receipt);bad['model_call_receipts'][0][field]=value
            with self.assertRaises(ValueError):native.verify_native_execution(self.native_path(),bad)
        bad=deepcopy(receipt);bad['invocation_start_seq']+=1
        with self.assertRaises(ValueError):native.verify_native_execution(self.native_path(),bad)

    def test_busy_then_resume_retains_prior_provider_attempt_and_cache_replays_full_history(self):
        class BusyThenReady(CapturedModel):
            cache_identity='SCRIPTED_HISTORY_TEST_NOT_LLM'
            def __init__(self):super().__init__();self.attempts=0
            def generate(self,*args,**kwargs):
                self.attempts+=1
                if self.attempts==1:raise ModelError('Engineering busy preflight',code='model_busy')
                return super().generate(*args,**kwargs)
        model=BusyThenReady()
        first=self.run_card(model);a=first['integration_research']['native']
        verified_a=native.verify_native_execution(self.native_path(),a,current_invocation=True)
        self.assertEqual(len(verified_a['model_call_receipts']),1)
        old=deepcopy(verified_a['model_call_receipts'][0])
        self.assertFalse(old['reply_received']);self.assertFalse(old['inference_performed'])
        self.assertEqual(old['charged_tokens'],0)
        second=self.run_card(model);b=second['integration_research']['native']
        verified_b=native.verify_native_execution(self.native_path(),b,current_invocation=True)
        self.assertEqual(a['run_id'],b['run_id'])
        self.assertGreater(b['invocation_start_seq'],a['invocation_start_seq'])
        history=verified_b['model_call_receipts']
        self.assertEqual(len(history),model.attempts)
        self.assertEqual(history[0]['measurement_id'],old['measurement_id'])
        self.assertEqual(history[0]['invocation'],'cached_prior')
        self.assertEqual(history[0]['provider_failure_hash'],old['provider_failure_hash'])
        self.assertTrue(all(r['invocation']=='current' for r in history[1:]))
        self.assertEqual(b['model_calls'],sum(r['reply_received'] for r in history[1:]))
        state_store=StateStore(self.native_path()/'state')
        self.assertTrue(state_store.audit_events(b['run_id']))
        self.assertEqual(state_store.load(b['run_id'])['version'],len(state_store.events(b['run_id'])))
        before=model.attempts
        third=self.run_card(model)
        self.assertTrue(third['integration_research']['cache_hit'])
        self.assertEqual(model.attempts,before)
        self.assertEqual(third['integration_research']['native']['model_calls'],0)
        self.assertEqual(len(third['integration_research']['native']['model_call_receipts']),len(history))
        saved=json.loads((self.native_path().parent/'card-research.json').read_text())
        replay=native.verify_native_execution(self.native_path(),saved['integration_research']['native'])
        self.assertEqual(len(replay['model_call_receipts']),len(history))
        self.assertTrue(all(r['invocation']=='cached_prior' for r in replay['model_call_receipts']))
        self.assertEqual(self.budget.status()['native_model_attempts'],model.attempts)
        self.assertEqual(self.budget.status()['charged_tokens'],len(model.roles)*130)

    def test_ordinary_native_uses_canonical_production_science_requests(self):
        packet=self.card.pop('scientific_tool_requests')[0]
        self.card['science_requests']=[packet]
        original=deepcopy(self.card)
        result=self.run_card(CapturedModel())
        self.assertIn('science.execute',[a['tool'] for a in result['orchestra']['actions']])
        self.assertEqual(result['integration_research']['native']['utility']['new_scientific_executions'],1)
        receipt=result['integration_research']['native']
        store=StateStore(self.native_path()/'state')
        full=store.read_artifact(receipt['full_contract_hash'])
        self.assertEqual(full['scientific_requests'],dict(science_requests=[packet],scientific_tool_requests=[]))
        self.assertEqual(self.card,original)
        self.assertEqual(result['clinical_intelligence'],original['clinical_intelligence'])

    def test_canonical_and_legacy_requests_deduplicate_after_retained_packet_filter(self):
        pending=deepcopy(self.card['scientific_tool_requests'][0]);pending['request_id']='primary'
        alias=deepcopy(pending);alias['request_id']='legacy-label'
        calculation=next(c for c in self.card['clinical_intelligence']['calculations'] if c['operation']=='binary_single')
        retained=dict(schema=science_runtime.SCHEMA,tool='clinical.binary_single',
            binding=science_runtime.request_binding(self.card),
            inputs=dict(input_claim_ids=calculation['input_claim_ids'],parameters=calculation['parameters']))
        self.card['science_requests']=[retained,deepcopy(retained),pending]
        self.card['scientific_tool_requests']=[alias,deepcopy(alias)]
        snapshots,_,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        actions=native.scientific_actions(self.card,snapshots)
        self.assertEqual(len(actions),1)
        action=next(iter(actions.values()))
        self.assertEqual(action['request'],pending)
        expected=science_runtime.digest({k:value for k,value in pending.items() if k!='request_id'})
        self.assertEqual(action['canonical_request_sha256'],expected)
        self.assertEqual(next(iter(actions)),'calc_'+expected[:20])

    def test_verified_canonical_calculation_is_retained_without_new_dispatch(self):
        self.card['science_requests']=deepcopy(self.card.pop('scientific_tool_requests'))
        completed,responses=science_runtime.execute_requests(self.card)
        self.assertTrue(responses[0]['ok'])
        self.assertEqual(responses[0]['receipt']['outcome'],'calculated')
        self.card=completed
        snapshots,_,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        with patch.object(science_runtime,'dispatch_request',side_effect=AssertionError('No repeated scientific dispatch')) as dispatch:
            self.assertEqual(native.scientific_actions(self.card,snapshots),{})
            result=self.run_card(CapturedModel())
        dispatch.assert_not_called()
        self.assertNotIn('science.execute',[a['tool'] for a in result['orchestra']['actions']])
        self.assertEqual(result['integration_research']['native']['utility']['new_scientific_executions'],0)
        self.assertEqual(result['clinical_intelligence'],completed['clinical_intelligence'])

    def test_verified_abstention_is_retained_until_request_inputs_change(self):
        ids=[c['input_claim_ids'][0] for c in self.card['clinical_intelligence']['calculations']
             if c['operation']=='binary_single']
        packet=dict(schema=science_runtime.SCHEMA,tool='clinical.binary_comparison',
            binding=science_runtime.request_binding(self.card),inputs=dict(input_claim_ids=ids,
                parameters=dict(allow_descriptive=False,comparison={},event_type='harm')))
        self.card.pop('scientific_tool_requests')
        self.card['science_requests']=[packet]
        self.card,responses=science_runtime.execute_requests(self.card)
        self.assertTrue(responses[0]['ok'])
        self.assertEqual(responses[0]['receipt']['outcome'],'abstained')
        snapshots,_,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        with patch.object(science_runtime,'dispatch_request',side_effect=AssertionError('No repeated abstention')) as dispatch:
            self.assertEqual(native.scientific_actions(self.card,snapshots),{})
        dispatch.assert_not_called()

    def test_saved_flags_do_not_suppress_pending_request_and_missing_inputs_offer_no_action(self):
        packet=deepcopy(self.card.pop('scientific_tool_requests')[0])
        self.card['science_requests']=[packet]
        self.card['scientific_tool_results']=[dict(ok=True,tool=packet['tool'],receipt=dict(invoked=True,outcome='calculated'))]
        snapshots,_,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        self.assertEqual(len(native.scientific_actions(self.card,snapshots)),1)
        variants=[]
        bad=deepcopy(packet);bad['inputs']['input_claim_ids']=[];variants.append(bad)
        bad=deepcopy(packet);bad['inputs']['input_claim_ids']=['unbound-claim'];variants.append(bad)
        bad=deepcopy(packet);bad['binding']['asset']='another-dossier';variants.append(bad)
        bad=deepcopy(packet);bad['inputs'].pop('parameters');variants.append(bad)
        bad=deepcopy(packet);bad['unknown_constraint']='must not be discarded';variants.append(bad)
        for bad in variants:
            with self.subTest(packet=bad):
                self.card['science_requests']=[bad]
                self.assertEqual(native.scientific_actions(self.card,snapshots),{})
        self.card['science_requests']=[packet]*(science_runtime.MAX_REQUESTS+1)
        self.assertEqual(native.scientific_actions(self.card,snapshots),{})

    def test_changed_science_queue_invalidates_existing_native_continuation(self):
        from pharma_orchestra.adapters import request_from_card
        self.card['science_requests']=deepcopy(self.card.pop('scientific_tool_requests'))
        result=self.run_card(CapturedModel())
        receipt=result['integration_research']['native']
        store=StateStore(self.native_path()/'state')
        original=store.read_artifact(receipt['full_contract_hash'])
        self.card['science_requests'][0]['inputs']['parameters']['ci_level']=0.98
        with self.assertRaisesRegex(ValueError,'continuation binding changed'):
            native.run_native(self.card,self.record,original['request'],self.studies,
                directory=self.native_path(),data_root=self.directory,budget=self.budget,backend=CapturedModel())

    def test_optional_envelope_basis_does_not_override_clinical_admission_and_raw_input_is_preserved(self):
        packet=deepcopy(self.card.pop('scientific_tool_requests')[0])
        packet['basis']=dict(kind='scenario',description='Explicit engineering input; never clinical evidence')
        self.card['science_requests']=[packet]
        original=deepcopy(self.card)
        response=science_runtime.dispatch_request(self.card,packet)
        self.assertFalse(response['ok'])
        self.assertFalse(response['receipt']['invoked'])
        self.assertEqual(response['receipt']['status'],'blocked')
        self.assertIn('Clinical inputs come from admitted claims',response['receipt']['reason'])
        snapshots,_,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        with patch.object(science_runtime,'dispatch_request',side_effect=AssertionError('Rejected clinical basis must not be retried')) as dispatch:
            self.assertEqual(native.scientific_actions(self.card,snapshots),{})
            result=self.run_card(CapturedModel())
        dispatch.assert_not_called()
        receipt=result['integration_research']['native']
        self.assertNotIn('science.execute',[a['tool'] for a in result['orchestra']['actions']])
        self.assertEqual(receipt['utility']['new_scientific_executions'],0)
        full=StateStore(self.native_path()/'state').read_artifact(receipt['full_contract_hash'])
        self.assertEqual(full['scientific_requests']['science_requests'],[packet])
        self.assertEqual(self.card,original)
        self.assertEqual(result['clinical_intelligence'],original['clinical_intelligence'])

    def test_provider_rejection_retains_verified_nonexecution_receipt(self):
        class Rejected:
            def generate(self,*args,**kwargs):
                raise ModelError('Engineering context rejection fixture',code='context_limit')
        result=self.run_card(Rejected());receipt=result['integration_research']['native']
        verified=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        self.assertEqual(verified['execution_receipts'],[])
        self.assertEqual(verified['model_call_receipts'][0]['inference_performed'],False)
        self.assertEqual(verified['model_call_receipts'][0]['input_tokens'],0)
        self.assertEqual(verified['model_call_receipts'][0]['charged_tokens'],0)


if __name__=='__main__':unittest.main()
