"""New semantic wire, real source-lineage boundaries and model-cache accounting.

Scripted native model below is an explicit TEST DOUBLE. No provider quality or
provider token usage is inferred from it.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import integration_research as bridge
import native_research as native
from pharma_orchestra.backends import ModelError, NodeLlamaBackend
from pharma_orchestra.contracts import digest
from pharma_orchestra.state import StateStore
from test_integration_native_research import inputs, ScriptedNativeModel


class NativeContractBoundary(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='native-contracts-')
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)
        self.card,self.record,self.studies=inputs()
        self.budget=bridge.ResearchBudget(self.directory/'budget','DEEP')

    def select(self):
        return native.select_candidate(self.budget,[dict(key=self.card['key'])],
                      {self.card['key']:self.card['research_scope']},self.studies)

    def test_strict_new_wire_preserves_typed_qualifiers_and_exception_logic(self):
        source_question='maintenance allogeneic gene except CAR-T'
        self.record['semantic_query']['retrieval'].update(
            clinical_qualifiers=[dict(kind='therapy_setting',value='maintenance',polarity='include',
                source=dict(start=0,end=11,text='maintenance'),source_question=source_question)],
            regulatory_action='initial_approval',cell_origin='allogeneic',product_logic='any',
            compound_exclusions=[dict(kind='modality_except',value='gene',except_values=['car_t'],
                source=dict(start=23,end=40,text=source_question[23:40]),source_question=source_question)])
        # Correct the exact original span; invented offsets must fail closed.
        compound=self.record['semantic_query']['retrieval']['compound_exclusions'][0]
        compound['source']=dict(start=23,end=len(source_question),text=source_question[23:])
        self.record['semantic_query']['analysis']=dict(intent='comparison')
        spec=bridge._public_spec(self.record)
        self.assertEqual(spec,self.record['semantic_query']['retrieval'])
        for mutate in [lambda s:s.update(product_logic='xor'),
                       lambda s:s['clinical_qualifiers'][0]['source'].update(text='invented'),
                       lambda s:s['compound_exclusions'][0].update(except_values=['car-t']),
                       lambda s:s.update(regulatory_action='all_authorities_unbounded')]:
            other=deepcopy(self.record);mutate(other['semantic_query']['retrieval'])
            with self.assertRaises(ValueError):bridge._public_spec(other)

    def test_full_analysis_obligations_persist_without_model_based_closure(self):
        semantic=self.record['semantic_query']
        semantic['analysis']=dict(intent='dossier',obligations=[dict(id='o-safety',kind='safety',
            text='Inspect safety uncertainty',source=dict(start=0,end=6,text='Safety'),source_question='Safety')],
            asset_roles=[],source_scope=dict(kind='public',available=True))
        self.card['research_scope']['query']['semantic_query']=deepcopy(semantic)
        ci.attach(self.card,self.studies);self.select()
        result=bridge.research_card(self.card,query_record=self.record,directory=self.directory,
                    budget=self.budget,studies=self.studies,allow_model=True,backend=ScriptedNativeModel())
        receipt=result['integration_research']['native']
        self.assertEqual(receipt['analysis_obligations'][0]['status'],'unresolved')
        self.assertFalse(receipt['full_question_completed'])
        self.assertTrue(receipt['subtask_only'])
        path=next((self.directory/'integrated-research/cards').glob('*/native/state'))
        contract=StateStore(path).read_artifact(receipt['full_contract_hash'])
        self.assertEqual(contract['semantic_query']['analysis'],semantic['analysis'])
        self.assertEqual(result['clinical_intelligence'],self.card['clinical_intelligence'])

    def test_original_model_content_change_invalidates_native_cache_identity(self):
        runtime=self.directory/'runtime';runtime.mkdir()
        (runtime/'model.gguf').write_bytes(b'local-fixture-weights-one')
        backend=NodeLlamaBackend(runtime,self.directory/'model.lock',context_limit=4096)
        first=native.backend_identity(backend)
        (runtime/'model.gguf').write_bytes(b'local-fixture-weights-two')
        second=native.backend_identity(backend)
        self.assertNotEqual(first,second)
        self.assertNotEqual(first['files']['weights']['sha256'],second['files']['weights']['sha256'])
        self.assertEqual(first['files']['runner'],second['files']['runner'])

    def test_expired_walltime_does_not_invoke_provider_or_reserve_tokens(self):
        self.select();model=ScriptedNativeModel()
        backend=native.BudgetBackend(model,native.Allocation(self.budget),self.card['key'],None)
        backend.deadline=time.monotonic()-1
        with self.assertRaises(ModelError) as raised:
            backend.generate('planner','system',{},dict(type='object',properties={},required=[],additionalProperties=False))
        self.assertEqual(raised.exception.code,'shared_budget')
        self.assertEqual(model.roles,[])
        self.assertEqual(self.budget.status()['charged_tokens'],0)

    def test_hash_valid_retrieval_from_another_scope_is_rejected(self):
        directory=self.directory/'integrated-research/queries/foreign';directory.mkdir(parents=True)
        path=directory/'report.json'
        raw=json.dumps(dict(query=dict(options=dict(compiler_scope_hash='f'*64)))).encode()
        path.write_bytes(raw)
        self.record['integration_research']=dict(report_path=str(path),report_sha256=hashlib.sha256(raw).hexdigest())
        with self.assertRaisesRegex(ValueError,'another semantic scope'):
            native.prepare_sources(self.card,self.record,self.studies,self.directory)

    def test_provided_corpus_cannot_fall_back_to_public_registry_sources(self):
        self.record['semantic_query']['analysis']=dict(source_scope=dict(kind='provided_corpus',available=False))
        with self.assertRaisesRegex(ValueError,'provided corpus'):
            bridge._public_spec(self.record)
        self.record['semantic_query']['analysis']['source_scope']['available']=True
        with self.assertRaisesRegex(ValueError,'provided corpus'):
            bridge._public_spec(self.record)


    def test_scientific_abstention_does_not_satisfy_native_calculation(self):
        import science_runtime
        from pharma_orchestra.tools import ToolContext
        ids=[c['input_claim_ids'][0] for c in self.card['clinical_intelligence']['calculations']
             if c['operation']=='binary_single']
        request=dict(schema=science_runtime.SCHEMA,tool='clinical.binary_comparison',
            binding=science_runtime.request_binding(self.card),inputs=dict(input_claim_ids=ids,
            parameters=dict(allow_descriptive=False,comparison={},event_type='harm')))
        self.card['scientific_tool_requests']=[request]
        snapshots,discoveries,_=native.prepare_sources(self.card,self.record,self.studies,self.directory)
        actions=native.scientific_actions(self.card,snapshots)
        action=next(key for key,row in actions.items() if row['request']['tool']=='clinical.binary_comparison')
        tools=native.ScopedTools(self.card,snapshots,discoveries,actions,self.record['semantic_query'])
        service=native.NativeOrchestra(self.directory/'abstained',tools,{})
        sid=actions[action]['source_id'];ctx=ToolContext(service.store,{'sources':{}},None)
        ctx.state['sources'][sid]=tools.source(sid,ctx)
        result=tools.registry().invoke('science.execute',dict(action_id=action),ctx)
        self.assertEqual(result['status'],'unavailable')
        self.assertEqual(result['data']['calculation']['status'],'abstained')
        self.assertTrue(result['data']['scientific_receipt']['invoked'])
        self.assertNotIn('derived',result)
        self.assertEqual(self.card['clinical_intelligence']['calculations'],tools.card['clinical_intelligence']['calculations'])

    def test_context_limit_keeps_prior_usage_in_receipt_and_reports_gap(self):
        self.select();model=ScriptedNativeModel()
        original=native.NativeOrchestra._context
        def bounded(service,state,role):
            if state['usage']['model_calls']>=1:
                raise native.NativeContextLimit('Saved sources exceed the compact view budget')
            return original(service,state,role)
        with patch.object(native.NativeOrchestra,'_context',bounded):
            result=bridge.research_card(self.card,query_record=self.record,directory=self.directory,
                    budget=self.budget,studies=self.studies,allow_model=True,backend=model)
        self.assertEqual(result['orchestra']['stop_reason'],'context_budget')
        self.assertEqual(result['integration_research']['native']['model_calls'],1)
        self.assertEqual(self.budget.status()['charged_tokens'],130)
        self.assertTrue(result['orchestra']['remaining_gaps'])
        self.assertTrue(result['integration_research']['original_audit']['remaining_gaps'])

    def test_actual_compiler_and_bridge_agree_on_new_semantic_wire(self):
        import semantic_query
        for question in ('Olaparib NCT02032823 clinical trial',
                         'Сравни pembrolizumab и nivolumab при melanoma'):
            compiled=semantic_query.compile_query(question,today='2026-12-04',use_model=False)
            self.assertEqual(compiled['status'],'admitted',compiled)
            public=bridge._public_spec(dict(semantic_query=compiled))
            self.assertEqual(public,compiled['retrieval'])
            self.assertIn('clinical_qualifiers',public)
            self.assertEqual('any' if compiled['analysis']['intent']=='comparison' else 'all',public['product_logic'])


    def test_explicit_cpu_backend_is_fingerprinted_without_disabling_GPU_guard(self):
        with patch.dict('os.environ',{'RADAR_NATIVE_DEVICE':'cpu'}):
            cpu=native.local_backend(self.directory,self.directory/'model.lock')
            self.assertIs(cpu.gpu,False);self.assertTrue(cpu.check_gpu)
            identity=native.backend_identity(cpu)
            self.assertIs(identity['gpu'],False);self.assertEqual(identity['runner_max_threads'],4)
        with patch.dict('os.environ',{'RADAR_NATIVE_DEVICE':'auto'}):
            gpu=native.local_backend(self.directory,self.directory/'model.lock')
            self.assertEqual(gpu.gpu,'vulkan');self.assertTrue(gpu.check_gpu)
            self.assertNotEqual(native.backend_identity(gpu),identity)
        with patch.dict('os.environ',{'RADAR_NATIVE_DEVICE':'disable_all_guards'}):
            with self.assertRaises(ValueError):native.local_backend(self.directory,self.directory/'model.lock')

    def test_transient_preflight_cache_can_recover_once_without_resetting_budget(self):
        class BusyThenReady(ScriptedNativeModel):
            cache_identity='SCRIPTED_BUSY_RECOVERY_NOT_LLM'
            def __init__(self):super().__init__();self.attempts=0
            def generate(self,*args,**kwargs):
                self.attempts+=1
                if self.attempts==1:raise ModelError('Synthetic busy preflight',code='model_busy')
                return super().generate(*args,**kwargs)
        self.select();model=BusyThenReady()
        def execute():
            return bridge.research_card(self.card,query_record=self.record,directory=self.directory,
                    budget=self.budget,studies=self.studies,allow_model=True,backend=model)
        first=execute();first_native=first['integration_research']['native']
        self.assertEqual(model.attempts,1);self.assertTrue(first_native['retryable_provider_failure'])
        self.assertEqual(self.budget.status()['charged_tokens'],0)
        self.assertEqual(self.budget.status()['native_model_attempts'],1)
        second=execute();second_native=second['integration_research']['native']
        self.assertFalse(second['integration_research']['cache_hit'])
        self.assertEqual(second_native['run_id'],first_native['run_id'])
        self.assertGreater(second_native['model_calls'],0)
        self.assertFalse(second_native['retryable_provider_failure'])
        self.assertLessEqual(model.attempts,9)
        self.assertEqual(self.budget.status()['native_model_attempts'],model.attempts)
        self.assertEqual(self.budget.status()['charged_tokens'],len(model.roles)*130)
        attempts=model.attempts;third=execute()
        self.assertTrue(third['integration_research']['cache_hit']);self.assertEqual(model.attempts,attempts)


if __name__=='__main__':unittest.main()
