"""Operational task projection regressions; no live model quality is inferred."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import native_research as native
from pharma_orchestra.contracts import canonical, digest
from pharma_orchestra.state import StateStore
from pharma_orchestra.tools import ToolContext
import test_native_bounded_execution as bounded
import test_integration_native_research as fixtures


FIXTURE=Path(__file__).parent/'validation/native-task-contract/ui8a-selected-task.json'


class NativeTaskContract(unittest.TestCase):
    setUp=fixtures.NativeContinuation.setUp
    select=fixtures.NativeContinuation.select
    run_card=fixtures.NativeContinuation.run_card
    scoped=bounded.NativeBoundedExecution.scoped
    native_path=bounded.NativeBoundedExecution.native_path

    def actual_task(self):
        saved=json.loads(FIXTURE.read_text())
        self.assertEqual(digest(saved['selected_task']),saved['source_task_sha256'])
        return saved['selected_task']

    def task_service(self):
        tools,service,state=self.scoped()
        selected=self.actual_task()
        service.full_contract['selected_research_task']=deepcopy(selected)
        service.full_contract['selected_research_gap']=dict(missing_input=selected['missing_input'])
        state['request']['question']=selected['question']
        for gap in state['gaps'].values():gap['question']=selected['question']
        return tools,service,state,selected

    def test_saved_actual_operational_question_and_all_fields_are_visible_to_every_role(self):
        _,service,state,selected=self.task_service()
        before=deepcopy(service.full_contract)
        for role in ('researcher','verifier','critic','synthesizer'):
            view=service._context(state,role)
            self.assertEqual(view['question'],selected['question'])
            self.assertEqual(view['research_task']['required_value_fields'],selected['source_task']['required_value_fields'])
            self.assertEqual(view['research_task']['method'],selected['source_task']['method'])
            self.assertEqual(view['research_task']['cohort'],selected['source_task']['cohort'])
            self.assertEqual(view['research_task']['accepted_claim_kinds'],selected['source_task']['accepted_claim_kinds'])
            self.assertEqual(service.full_contract['selected_research_task']['id'],selected['id'])
            self.assertEqual(service.full_contract['selected_research_task']['domain'],selected['domain'])
            self.assertNotIn('population_estimand',canonical(view))
            self.assertIn('not literal source labels',service._instruction_pack(state,role)['system'])
            self.assertEqual(view['admission'],'context_only')
        self.assertEqual(service.full_contract,before)

    def test_unified_and_direct_clinical_task_shapes_preserve_required_components(self):
        selected=self.actual_task()
        nested=native.task_projection(selected)
        direct=native.task_projection(selected['source_task'])
        self.assertEqual(nested['question'],direct['question'])
        self.assertEqual(nested['required_value_fields'],direct['required_value_fields'])
        selected['required_value_fields']=['custom_evidence_component','endpoint']
        merged=native.task_projection(selected)
        self.assertEqual(merged['required_value_fields'],['custom_evidence_component','endpoint','estimand','time_origin','timeframe','analysis_set'])
        self.assertIn('custom_evidence_component',merged['required_value_fields'])

    def test_duplicated_publication_text_is_referenced_with_every_cohort_constraint(self):
        _,service,state,_=self.task_service()
        population=dict(source_title='Study report',source_abstract='A long factual source. '*330,
                        requested_indication='Heart failure',indication_scope='specific',
                        requested_qualifiers=[{'mandatory':'exercise limitation'}],transportability='not_established')
        selected=service.full_contract['selected_research_task']['source_task']
        selected['cohort']=['independent clinical condition',str(population)]
        service.scoped_tools.card['clinical_intelligence']['claims']=[{'population':population}]
        original=deepcopy(selected)
        for role in ('researcher','verifier','critic','synthesizer'):
            context=service._context(state,role)
            cohort=context['research_task']['cohort']
            self.assertEqual(cohort[0],'independent clinical condition')
            self.assertEqual(service.store.read_artifact(cohort[1]['source_abstract_artifact']),population)
            self.assertFalse(cohort[1]['abstract_reviewed_by_model'])
            for key in set(population)-{'source_abstract'}:
                self.assertEqual(cohort[1][key],population[key])
        self.assertEqual(selected,original)
        service.scoped_tools.card['clinical_intelligence']['claims']=[]
        with self.assertRaises(native.NativeContextLimit):service._context(state,'researcher')

    def test_invalid_component_shape_is_rejected_without_dropping_the_input(self):
        for bad in ('endpoint',None,['endpoint',7],['endpoint','']):
            selected=self.actual_task();selected['source_task']['required_value_fields']=bad
            before=deepcopy(selected)
            with self.assertRaises(ValueError):native.task_projection(selected)
            self.assertEqual(selected,before)

    def test_oversized_operational_contract_fails_closed_instead_of_truncating(self):
        _,service,state,_=self.task_service()
        fields=['component_'+str(i)+'_'+('x'*100) for i in range(90)]
        service.full_contract['selected_research_task']['source_task']['required_value_fields']=fields
        before=deepcopy(service.full_contract)
        with self.assertRaises(native.NativeContextLimit):service._context(state,'verifier')
        self.assertEqual(service.full_contract,before)
        self.assertEqual(service.full_contract['selected_research_task']['source_task']['required_value_fields'],fields)

    def test_required_endpoints_section_is_offered_after_population_when_present(self):
        tools,service,state,_=self.task_service();sid=next(iter(tools.snapshots))
        snapshots=deepcopy(tools.snapshots)
        for section in ('population','protocol','arms','endpoints'):
            snapshots[sid]['sections'][section]={'saved_section':section,'text':'synthetic saved '+section}
        tools=native.ScopedTools(self.card,snapshots,tools.discoveries,{},tools.semantic)
        service.scoped_tools=tools;service.registry=tools.registry()
        acquired=tools.registry().invoke('source.acquire',dict(source_id=sid,section='population',offset=0),ToolContext(service.store,state,None))
        state['sources'][sid]=acquired['sources'][0];state['last_result']=acquired
        state['actions'].append(dict(tool='source.acquire',status='ok',domain='protocol',
            arguments=dict(source_id=sid,section='population',offset=0),result_hash=service.store.artifact(acquired,'test_tool_result')))
        menu=service._bound_actions(state)
        self.assertTrue(any(r['tool']=='source.inspect' and r['arguments']['section']=='endpoints' for r in menu))
        self.assertTrue(all(r['arguments'].get('source_id')==sid for r in menu))
        self.assertIn('endpoints',service._section_order()[:3])
        self.assertEqual(state['assessments'],[])

    def test_absent_endpoint_section_is_not_advertised_as_saved_evidence(self):
        tools,service,state,_=self.task_service();sid=next(iter(tools.snapshots))
        snapshots=deepcopy(tools.snapshots);snapshots[sid]['sections']['endpoints']=[]
        tools=native.ScopedTools(self.card,snapshots,tools.discoveries,{},tools.semantic)
        service.scoped_tools=tools;service.registry=tools.registry()
        acquired=tools.registry().invoke('source.acquire',dict(source_id=sid,section='population',offset=0),ToolContext(service.store,state,None))
        state['sources'][sid]=acquired['sources'][0]
        self.assertFalse(any(r['arguments'].get('section')=='endpoints' for r in service._bound_actions(state)))

    def test_ordinary_controller_stores_full_task_and_keeps_real_admission_unresolved(self):
        # The saved production task semantics are retained; only the identity
        # bindings are explicitly rebased to this synthetic source fixture.
        selected=self.actual_task()
        selected['candidate_id']=self.card['key']
        selected['source_task']['candidate']={'id':self.card['key'],'name':self.card['name']}
        selected['source_task']['cohort']=deepcopy(self.card['conditions'])
        selected['as_of']=selected['source_task']['as_of']=self.record['semantic_query']['retrieval']['end']
        self.card['unified_decision']={'research_tasks':[selected]}
        self.card.pop('scientific_tool_requests',None)
        before=deepcopy(self.card);model=bounded.CapturedModel()
        with patch.object(native.science_runtime,'dispatch_request',side_effect=AssertionError('No explicit scientific request exists')):
            result=self.run_card(model)
        receipt=result['integration_research']['native']
        self.assertEqual(set(r['role'] for r in model.calls),{'researcher','verifier','critic','synthesizer'})
        for call in model.calls:
            self.assertEqual(call['context']['question'],selected['question'])
            self.assertEqual(call['context']['research_task']['required_value_fields'],selected['source_task']['required_value_fields'])
            self.assertEqual(call['context']['research_task']['cohort'],selected['source_task']['cohort'])
            self.assertEqual(call['context']['research_task']['accepted_claim_kinds'],selected['source_task']['accepted_claim_kinds'])
        store=StateStore(self.native_path()/'state')
        full=store.read_artifact(receipt['full_contract_hash'])
        self.assertEqual(full['selected_research_task'],selected)
        self.assertEqual(full['research_tasks'],[selected])
        self.assertEqual(full['semantic_query'],self.record['semantic_query'])
        verified=native.verify_native_execution(self.native_path(),receipt,current_invocation=True)
        self.assertTrue(verified['verified'])
        self.assertFalse(verified['changes_decision'])
        self.assertFalse(verified['clinical_obligations_closed'])
        self.assertEqual(self.card,before)
        self.assertTrue(result['orchestra']['remaining_gaps'])
        self.assertEqual(receipt['clinical_claims_added'],0)
        self.assertEqual(receipt['utility']['new_scientific_executions'],0)
        self.assertEqual((native.MAX_TOKENS,native.MAX_SECONDS,native.MAX_ROLE_OUTPUT_TOKENS),(16000,240,512))


    def test_selected_question_method_and_fields_change_continuation_and_public_cache_binding(self):
        selected=self.actual_task()
        selected['candidate_id']=self.card['key']
        selected['source_task']['candidate']={'id':self.card['key'],'name':self.card['name']}
        selected['source_task']['cohort']=deepcopy(self.card['conditions'])
        selected['as_of']=selected['source_task']['as_of']=self.record['semantic_query']['retrieval']['end']
        self.card['unified_decision']={'research_tasks':[selected]}
        self.card.pop('scientific_tool_requests',None)
        first=self.run_card(bounded.CapturedModel());path=self.native_path()
        receipt=first['integration_research']['native'];store=StateStore(path/'state')
        original=store.read_artifact(receipt['full_contract_hash'])
        repeat_model=bounded.CapturedModel();repeat=self.run_card(repeat_model)
        self.assertTrue(repeat['integration_research']['cache_hit'])
        self.assertEqual(repeat_model.calls,[])
        for field in ('question','method','required_value_fields'):
            changed=deepcopy(selected)
            if field=='question':changed[field]+='; retain the requested time horizon'
            elif field=='method':changed['source_task'][field]+='; require a dated source version'
            else:changed['source_task'][field].append('additional_source_component')
            self.card['unified_decision']['research_tasks']=[changed]
            model=bounded.CapturedModel()
            with self.assertRaisesRegex(ValueError,'continuation binding changed'):
                native.run_native(self.card,self.record,original['request'],self.studies,
                    directory=path,data_root=self.directory,budget=self.budget,backend=model)
            self.assertEqual(model.calls,[])
        self.assertTrue(native.verify_native_execution(path,receipt,current_invocation=True)['verified'])
        # The public cache must not return the earlier operational contract.
        changed=deepcopy(selected);changed['question']+='; retain the requested time horizon'
        self.card['unified_decision']['research_tasks']=[changed]
        second=self.run_card(bounded.CapturedModel())
        self.assertFalse(second['integration_research']['cache_hit'])
        fresh=second['integration_research']['native']
        self.assertNotEqual(fresh['full_contract_hash'],receipt['full_contract_hash'])
        fresh_path=next(p for p in (self.directory/'integrated-research/cards').glob('*/native')
            if json.loads((p/'receipt.json').read_text()).get('run_id')==fresh['run_id'])
        fresh_full=StateStore(fresh_path/'state').read_artifact(fresh['full_contract_hash'])
        self.assertEqual(fresh_full['selected_research_task'],changed)
        self.assertEqual(fresh_full['request']['scope']['research_tasks_hash'],digest([changed]))

    def test_conflicting_outer_and_source_cohort_is_not_silently_broadened(self):
        selected=self.actual_task();selected['cohort']=['a different requested subcohort']
        before=deepcopy(selected)
        with self.assertRaisesRegex(ValueError,'Conflicting native task cohort'):native.task_projection(selected)
        self.assertEqual(selected,before)


if __name__=='__main__':unittest.main()
