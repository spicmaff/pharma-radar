"""Final-role regressions: actual scoped tools/controller, TEST_DOUBLE inference only.

Token counts below are deliberately prescribed test costs. They reproduce the
admission boundary; they do not measure model quality, speed or live token use.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
from dossier_evidence import build
import native_research as native
from pharma_orchestra import backends
from pharma_orchestra.backends import ModelError, _prepare
from pharma_orchestra.contracts import CRITIC_SCHEMA, SYNTHESIS_SCHEMA, canonical, validate, ContractError
from pharma_orchestra.state import StateStore
from source_snapshot_store import save_ctgov_snapshot
from test_clinical_intelligence import secondary_raw, from_raw, N, DATE
import test_integration_native_action_menu as fixture


COSTS={'planner':(803,127),'researcher':(1146,97),'verifier':(1400,120),
       'critic':(1000,90),'synthesizer':(900,90)}


def failed_frame(**changes):
    row=dict(schema='local-model-failed-usage/1',code='incomplete_generation',
             stop_reason='maxTokens',input_tokens=123,output_tokens=45)
    row.update(changes)
    return 'ORCHESTRA_FAILED_USAGE:'+json.dumps(row)+'\n'


class CostedModel(fixture.FivePhaseModel):
    """The actual phases choose one applicable action; output is scripted."""
    def __init__(self,fail_critic=False):
        super().__init__();self.limits=[];self.fail_critic=fail_critic
    def generate(self,role,system,context,schema,**kwargs):
        self.limits.append((role,kwargs['max_output_tokens']))
        if role=='critic' and self.fail_critic:
            self.roles.append(role);self.contexts.append(deepcopy(context));self.schemas.append(deepcopy(schema))
            error=ModelError('Local inference failed (incomplete_generation)',code='incomplete_generation')
            error.failed_generation_usage=backends._failed_generation_usage(failed_frame(),'incomplete_generation')
            raise error
        reply=super().generate(role,system,context,schema,**kwargs)
        if role=='planner':
            reply.content['goals'][0]['question']=context['question']
        elif role=='researcher' and not context['completed_actions']:
            action=next(x for x in context['ready_actions'] if x['tool']=='source.acquire' and x['arguments']['section']=='population')
            reply.content['action_id']=action['action_id']
        elif role=='critic':
            reply.content.update(severity='warning',source_id=context['sources'][0]['id'],
                reason='Protocol applicability alone does not establish clinical benefit.',
                next_question='Which source-bound clinical effect answers the obligation?')
        reply.input_tokens,reply.output_tokens=COSTS[role]
        reply.raw_text=canonical(reply.content)
        return reply


class FinalRoleContracts(unittest.TestCase):
    setUp=fixture.NativeActionMenu.setUp
    run_card=fixture.NativeActionMenu.run_card
    service=fixture.NativeActionMenu.service

    def long_population(self):
        # A long saved source view recreates the real population inspection
        # shape. The bytes are synthetic and saved/verified by the real store.
        scope=deepcopy(self.card['research_scope'])
        raw=secondary_raw()
        raw['protocolSection'].setdefault('eligibilityModule',{})['eligibilityCriteria']=(
            'Inclusion: adults in the declared disease cohort. Exclusion: uncontrolled concurrent disease. ' * 35)
        self.card,self.study=from_raw(raw)
        body=canonical(raw).encode()
        ref=save_ctgov_snapshot(body,nct=N,registry_version=self.study['updated'],as_of=DATE,data_root=self.directory)
        self.study.update(source_sha256=hashlib.sha256(body).hexdigest(),source_snapshot=ref)
        self.card['evidence']=build(self.card,self.card['clinical'],{N:self.study},{},N,DATE)
        self.card['research_scope']=scope;self.card['ncts']=[N]
        ci.attach(self.card,{N:self.study});self.studies={N:self.study}

    def test_population_view_and_realistic_cost_reach_all_four_model_roles(self):
        self.long_population();before=deepcopy(self.card);model=CostedModel()
        result=self.run_card(model);report=result['orchestra'];receipt=result['integration_research']['native']
        self.assertEqual(model.roles,['researcher','verifier','researcher','critic','synthesizer'],receipt)
        self.assertEqual(model.limits,[('researcher',512),('verifier',512),('researcher',512),('critic',512),('synthesizer',512)])
        self.assertEqual([x['tool'] for x in receipt['scientific_tool_receipts']],['source.acquire'])
        self.assertEqual(report['actions'][0]['arguments']['section'],'population')
        self.assertEqual(receipt['utility']['inspected_sections'],1)
        self.assertGreater(receipt['utility']['reviewed_native_source_spans'],0)
        self.assertEqual(receipt['utility']['new_scientific_executions'],0)
        expected=sum(sum(COSTS[role]) for role in model.roles)
        self.assertFalse(report['plan']['model_call']);self.assertNotIn('planner',model.roles)
        self.assertEqual(self.budget.status()['charged_tokens'],expected)
        self.assertEqual(report['usage']['charged_tokens'],expected)
        self.assertLessEqual(expected,16000)
        store=StateStore(next((self.directory/'integrated-research/cards').glob('*/native/state')))
        events=store.events(receipt['run_id'])
        self.assertFalse(any(e['kind']=='final_review_reserved' for e in events))
        verifier=next(x for role,x in zip(model.roles,model.contexts) if role=='verifier')
        self.assertTrue(verifier['last_result']['omitted_view_not_missing_evidence'])
        contract=store.read_artifact(receipt['full_contract_hash'])
        self.assertEqual(contract['semantic_query'],self.record['semantic_query'])
        self.assertEqual(receipt['analysis_obligations'][0]['status'],'unresolved')
        self.assertEqual(self.card,before);self.assertEqual(result['clinical_intelligence'],before['clinical_intelligence'])
        self.assertFalse(receipt['full_question_completed']);self.assertFalse(receipt['changes_decision'])
        self.assertEqual(receipt['clinical_claims_added'],0)

    def test_exact_framing_reservation_and_compact_synthesis_cannot_invent_support(self):
        tools,service,state=self.service()
        state['request']['runtime_policy']=dict(output_tokens=512,reserve_final_roles=True)
        view=service._context(state,'critic');schema=service._bounded_schema(state,'critic',CRITIC_SCHEMA)
        system=service._instruction_pack(state,'critic')['system']
        instruction,prompt=_prepare('critic',system,view,schema,512,native.MAX_CALL_SECONDS)
        exact=len(instruction.encode())+len(prompt.encode())+512+128
        self.assertEqual(service._token_reserve(view,system,schema,512),exact)
        synth=service._bounded_schema(state,'synthesizer',SYNTHESIS_SCHEMA)
        self.assertEqual(synth['properties']['text']['enum'],[''])
        self.assertEqual(synth['properties']['source_ids']['maxItems'],0)
        validate(dict(text='',source_ids=[],limitation='No source-bound support.'),synth)
        with self.assertRaises(ContractError):
            validate(dict(text='Invented support',source_ids=[],limitation=''),synth)
        state['sources']['src_bound']={}
        bound=service._bounded_schema(state,'critic',CRITIC_SCHEMA)
        fields=bound['properties']
        self.assertEqual(fields['source_id']['enum'],['','src_bound'])
        self.assertEqual(fields['reason']['maxLength'],80)
        self.assertEqual(fields['next_question']['maxLength'],64)
        self.assertEqual(bound['properties']['reason']['maxLength'],80)

    def test_failed_numeric_meter_settles_actual_engine_and_ledger_without_success(self):
        self.long_population();before=deepcopy(self.card);model=CostedModel(fail_critic=True)
        result=self.run_card(model);report=result['orchestra'];receipt=result['integration_research']['native']
        self.assertEqual(model.roles,['researcher','verifier','researcher','critic'])
        self.assertEqual(receipt['status'],'blocked');self.assertEqual(receipt['stop_reason'],'model_error')
        measured=sum(sum(COSTS[role]) for role in model.roles[:-1])+123+45
        self.assertEqual(self.budget.status()['charged_tokens'],measured)
        self.assertEqual(self.budget.status()['unknown_consumption'],0)
        self.assertEqual(report['usage']['charged_tokens'],measured)
        self.assertTrue(report['usage']['usage_complete'])
        self.assertEqual(report['usage']['model_calls'],3)
        self.assertEqual(report['usage']['failed_model_attempts'],1)
        last=receipt['model_call_receipts'][-1]
        self.assertEqual((last['input_tokens'],last['output_tokens']),(123,45))
        self.assertFalse(last['reply_received']);self.assertFalse(last['generation_completed'])
        self.assertEqual(last['provider_stop_reason'],'maxTokens')
        self.assertEqual(last['accounting'],'provider_failure_measurement')
        self.assertEqual(last['measurement_id'],receipt['last_error']['measurement_id'])
        store=StateStore(next((self.directory/'integrated-research/cards').glob('*/native/state')))
        failures=[e for e in store.events(receipt['run_id']) if e['kind']=='model_failed']
        self.assertEqual(len(failures),1)
        self.assertEqual(failures[0]['payload']['measurement_id'],last['measurement_id'])
        self.assertNotIn('content',failures[0]['payload']);self.assertNotIn('raw_text',failures[0]['payload'])
        self.assertEqual(self.card,before);self.assertEqual(result['clinical_intelligence'],before['clinical_intelligence'])
        self.assertEqual(receipt['clinical_claims_added'],0)


class FailedGenerationMeter(unittest.TestCase):
    backend=fixture.RuntimeTiming.backend

    def test_only_one_strict_failed_usage_frame_is_admitted(self):
        for reason in ('maxTokens','abort'):
            meter=backends._failed_generation_usage(failed_frame(stop_reason=reason).encode(),'incomplete_generation')
            self.assertEqual((meter['input_tokens'],meter['output_tokens']),(123,45))
            self.assertEqual(meter['stop_reason'],reason)
        self.assertIsNone(backends._failed_generation_usage('safe unrelated diagnostic','incomplete_generation'))
        invalid=[{'input_tokens':True},{'input_tokens':-1},{'input_tokens':1.5},{'output_tokens':None},
                 {'output_tokens':10000001},{'stop_reason':'timeout'},{'stop_reason':[]},
                 {'raw_text':'partial prose must never enter a meter'},{'schema':'unknown'},{'code':'model_timeout'}]
        for change in invalid:
            with self.subTest(change=change),self.assertRaises(ModelError):
                backends._failed_generation_usage(failed_frame(**change),'incomplete_generation')
        for text,code in [(failed_frame()+failed_frame(),'incomplete_generation'),(failed_frame(),'model_timeout'),
                          ('ORCHESTRA_FAILED_USAGE:{}\n','incomplete_generation')]:
            with self.subTest(code=code,text=text),self.assertRaises(ModelError):
                backends._failed_generation_usage(text,code)
        forged=ModelError('unknown',code='model_timeout')
        forged.failed_generation_usage=json.loads(failed_frame().split(':',1)[1])
        self.assertIsNone(backends.measured_failure_usage(forged))

    def test_own_runner_failure_preserves_meter_but_never_returns_partial_reply(self):
        with tempfile.TemporaryDirectory(prefix='native-failed-meter-') as directory:
            backend=self.backend(directory)
            failure=subprocess.CompletedProcess([],1,failed_frame(stop_reason='abort'),'ORCHESTRA_ERROR:incomplete_generation')
            with patch.object(backends.shutil,'which',return_value='/test/node'),patch.object(backends.subprocess,'run',return_value=failure):
                with self.assertRaises(ModelError) as caught:
                    backend.generate('critic','Review only source',{},dict(type='object'),timeout_s=2)
            self.assertEqual(caught.exception.code,'incomplete_generation')
            self.assertEqual(backends.measured_failure_usage(caught.exception)['stop_reason'],'abort')
            self.assertFalse(hasattr(caught.exception,'content'));self.assertFalse(hasattr(caught.exception,'raw_text'))

    def test_killed_timeout_remains_unknown_even_with_partial_numeric_stdout(self):
        with tempfile.TemporaryDirectory(prefix='native-failed-meter-') as directory:
            backend=self.backend(directory)
            failure=subprocess.TimeoutExpired(['/test/node'],2,output=failed_frame().encode())
            with patch.object(backends.shutil,'which',return_value='/test/node'),patch.object(backends.subprocess,'run',side_effect=failure):
                with self.assertRaises(ModelError) as caught:
                    backend.generate('critic','Review only source',{},dict(type='object'),timeout_s=2)
            self.assertEqual(caught.exception.code,'model_timeout')
            self.assertIsNone(backends.measured_failure_usage(caught.exception))
            self.assertFalse(hasattr(caught.exception,'failed_generation_usage'))


if __name__=='__main__':unittest.main()
