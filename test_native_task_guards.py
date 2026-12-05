"""Saved actual R3 failure replayed through deterministic native guards.

Model replies are explicitly scripted and identity-bound to the public source
fixture. These are execution/contract regressions, not a new model evaluation.
"""
from copy import deepcopy
import json
import hashlib
import sqlite3
from unittest.mock import patch
from pathlib import Path
import unittest

import clinical_intelligence
import decision_hub as hub
import integration_research as integration
import native_research as native
from pharma_orchestra.backends import ModelReply
from pharma_orchestra.contracts import canonical,digest,validate,ContractError
from pharma_orchestra.engine import Orchestra,_new_gap
from pharma_orchestra.state import StateStore
from pharma_orchestra.tools import ToolContext
from source_snapshot_store import save_ctgov_snapshot
from unified_decision import finalize_card
import test_integration_native_research as fixtures
import test_native_task_contract as task_fixtures

FIXTURE=Path(__file__).parent/'validation/native-task-guards/ui-r3-failure.json'
SENTINEL='UNVERIFIED_MODEL_ASSERTION_NOT_A_FACT'


class SavedFailureModel:
    def __init__(self):self.calls=[];self.saved=json.loads(FIXTURE.read_text())['actual_replies']
    def generate(self,role,system,context,schema,**options):
        self.calls.append(deepcopy(dict(role=role,system=system,context=context,schema=schema,options=options)))
        saved=deepcopy(next(r['content'] for r in self.saved if r['role']==role))
        if role=='researcher':
            action=next((r for r in context['ready_actions'] if r['tool']=='source.acquire'),None)
            if action is None:action=next((r for r in context['ready_actions'] if r['arguments'].get('section')=='endpoints'),None)
            saved['action_id']=action['action_id'] if action else 'stop'
        elif role=='verifier':
            saved['quote_ids']=[q['quote_id'] for q in context['quote_options'][:2]]
        elif role=='critic':
            saved['source_id']=context['sources'][0]['id'] if context['sources'] else ''
            # This counterfactual unit policy finishes after inspecting endpoints;
            # the saved erroneous medical prose and severity remain unchanged.
            saved['continue_research']=False
        elif role=='synthesizer':
            if schema['properties']['source_ids']['maxItems'] == 0:
                saved.update(text='',source_ids=[])
            else:
                saved['source_ids']=[context['sources'][0]['id']] if context['sources'] else []
        return ModelReply(saved,'TEST_DOUBLE','SAVED_FAILURE_SCRIPT_NOT_LLM',100,30,1,canonical(saved))


class NativeTaskGuards(unittest.TestCase):
    setUp=fixtures.NativeContinuation.setUp
    select=fixtures.NativeContinuation.select
    run_card=fixtures.NativeContinuation.run_card
    scoped=task_fixtures.NativeTaskContract.scoped
    native_path=task_fixtures.NativeTaskContract.native_path
    actual_task=task_fixtures.NativeTaskContract.actual_task
    task_service=task_fixtures.NativeTaskContract.task_service

    def public_fixture(self):
        from test_agent_research_integration import public_inputs,AS_OF,real
        group,events,studies,raw_bytes,_=public_inputs('olympia_registry');nct='NCT02032823'
        studies[nct]['source_snapshot']=save_ctgov_snapshot(raw_bytes,nct=nct,
            registry_version=studies[nct]['updated'],as_of=AS_OF,data_root=self.directory)
        sections,papers=real.missing_sections(AS_OF)
        card=hub.make(group,events,studies,AS_OF,batch_papers=papers,adaptive=False,source_sections=sections)
        record=dict(id='public-native-component-regression',speed='DEEP',
            question='Inspect the saved population and estimand limitations',
            semantic_query=dict(status='admitted',interpretation_hash='b'*64,
                constraints=[dict(kind='identifier',value=nct),dict(kind='period',start='2000-01-01',end=AS_OF)],
                retrieval=dict(text='Olaparib',conditions=card['conditions'],products=['Olaparib'],countries=[],
                    market_countries=['RU'],phases=[],event_classes=['clinical'],start='2000-01-01',end=AS_OF,
                    date_field='last_update',exclusions=[],identifiers=[nct],require_results=True)))
        card['research_scope']=dict(ncts=[nct],cohort_status={nct:'in_scope'},conditions=deepcopy(card['conditions']),
            query=dict(question=record['question'],end=AS_OF,countries=[],mode='deep',
                semantic_query=deepcopy(record['semantic_query']),semantic_query_hash='b'*64),
            candidate=dict(key=card['key'],name=card['name'],kind=card['kind']))
        clinical_intelligence.attach(card,studies)
        self.card=finalize_card(card);self.record=record;self.studies=studies
        self.budget=integration.ResearchBudget(self.directory/'public-native-budget','DEEP');self.select()

    def public_run(self):
        self.public_fixture();before=deepcopy(self.card);model=SavedFailureModel();result=self.run_card(model)
        self.assertEqual(self.card,before)
        self.assertEqual(result['clinical_intelligence'],before['clinical_intelligence'])
        receipt=result['integration_research']['native'];path=self.native_path();store=StateStore(path/'state')
        state=store.load(receipt['run_id'])
        return model,result,receipt,path,store,state

    def test_saved_supported_eligibility_cannot_close_composite_task_or_hide_endpoints(self):
        model,result,receipt,path,store,state=self.public_run()
        self.assertEqual(result['orchestra']['native_scope']['primary_http_snapshots_verified'],1)
        self.assertGreater(len(state['assessments']),0)
        self.assertTrue(any(r['admitted'] for r in state['assessments']))
        self.assertTrue(all(r['status']=='insufficient' for r in state['assessments']))
        self.assertEqual(state['gaps']['protocol']['status'],'open')
        coverage=result['orchestra']['native_task_coverage']
        self.assertEqual(coverage['required_value_fields'],['endpoint','estimand','time_origin','timeframe','analysis_set'])
        components = {row['field']: row for row in coverage['components']}
        for field in ('estimand', 'time_origin', 'analysis_set'):
            self.assertEqual(components[field]['status'], 'unverified')
            self.assertEqual(components[field]['witness_refs'], [])
        for field in ('endpoint', 'timeframe'):
            self.assertEqual(components[field]['status'], 'source_reported')
            self.assertEqual(components[field]['witness_refs'][0]['nct'], 'NCT02032823')
        self.assertEqual(components['endpoint']['value'], 'Invasive Disease Free Survival (IDFS)')
        self.assertFalse(coverage['clinical_obligations_closed'])
        discovery=[g for g in state['gaps'].values() if g['domain'].startswith('discovered_')]
        self.assertTrue(discovery);self.assertTrue(all(g['admission_status']=='untyped_requires_review' for g in discovery))
        after_read=[c for c in model.calls if c['role']=='researcher' and c['context']['completed_actions']]
        self.assertTrue(any(a['tool']=='source.inspect' and a['arguments'].get('section')=='endpoints' and a['domain']=='protocol'
            for call in after_read for a in call['context']['ready_actions']))
        self.assertTrue(any(a['tool']=='source.inspect' and a['arguments']['section']=='endpoints' for a in state['actions']))
        self.assertFalse(any(g['status']=='supported_bounded' for g in state['gaps'].values()))
        self.assertEqual(result['orchestra']['conclusions'],[])
        self.assertFalse(receipt['changes_decision']);self.assertEqual(receipt['clinical_claims_added'],0)
        self.assertTrue(native.verify_native_execution(path,receipt,current_invocation=True)['verified'])
        for key in state['native_component_reviews']:
            row=store.read_artifact(key);raw=store.read_artifact(row['raw_proposal_hash'])
            derived=store.read_artifact(row['derived_assessment_hash'])
            self.assertTrue(all(r['status']=='supported' for r in raw['assessments']))
            self.assertTrue(all(r['status']=='insufficient' for r in derived['assessments']))
            self.assertFalse(row['source_admission_changed'])

    def test_actual_false_limitation_and_other_model_prose_stay_in_audit_not_card_or_cache(self):
        model,result,receipt,path,store,state=self.public_run()
        saved=json.loads(FIXTURE.read_text())['actual_replies']
        synthesis=next(r['content'] for r in saved if r['role']=='synthesizer')
        critic=next(r['content'] for r in saved if r['role']=='critic')
        for prose in (synthesis['text'],synthesis['limitation'],critic['reason'],critic['next_question']):
            self.assertNotIn(prose,canonical(result))
        audit=result['orchestra']['model_proposal_audit']
        self.assertFalse(audit['clinical_claims_admitted'])
        proposal=store.read_artifact(audit['synthesis_proposal_hashes'][0])
        self.assertEqual(proposal['limitations'],[synthesis['limitation']])
        self.assertEqual(proposal['conclusions'],[])
        wire=next(r['schema'] for r in model.calls if r['role']=='synthesizer')
        with self.assertRaises(ContractError):
            validate(synthesis,wire)
        raw_report=store.read_artifact(audit['raw_report_sha256'])
        self.assertTrue(any(f['reason']==critic['reason'] for f in raw_report['criticisms']))
        before_budget=self.budget.status();before_events=digest(store.events(receipt['run_id']))
        repeat_model=SavedFailureModel();cached=self.run_card(repeat_model)
        self.assertTrue(cached['integration_research']['cache_hit']);self.assertEqual(repeat_model.calls,[])
        self.assertEqual(self.budget.status(),before_budget)
        self.assertEqual(digest(store.events(receipt['run_id'])),before_events)
        self.assertNotIn(synthesis['limitation'],canonical(cached))
        verified=native.verify_native_execution(path,receipt,current_invocation=False)
        self.assertTrue(all(r['invocation']=='cached_prior' for r in verified['model_call_receipts']))
        # The ordinary sealed-card JSON path receives the controller projection.
        copy=hub.seal_research_trace(deepcopy(result))
        from decision_audit import replay
        self.assertEqual(replay(deepcopy(copy)),copy)
        self.assertNotIn(synthesis['limitation'],json.dumps(copy,ensure_ascii=False))

    def test_component_coverage_or_guard_receipt_promotion_is_rejected(self):
        _,_,receipt,path,store,state=self.public_run()
        changed=deepcopy(receipt);changed['native_task_coverage']['components'][0]['status']='verified'
        with self.assertRaisesRegex(ValueError,'component coverage'):native.verify_native_execution(path,changed,current_invocation=True)
        changed=deepcopy(receipt);changed['component_review_receipts']=[]
        with self.assertRaisesRegex(ValueError,'assessment receipts'):native.verify_native_execution(path,changed,current_invocation=True)
        changed=deepcopy(receipt);raw=store.read_artifact(changed['model_proposal_audit']['raw_report_sha256'])
        raw['limitations']=[SENTINEL]
        changed['model_proposal_audit']['raw_report_sha256']=store.artifact(raw,'forged_test_report')
        with self.assertRaisesRegex(ValueError,'public/audit report boundary'):native.verify_native_execution(path,changed,current_invocation=True)
        self.assertTrue(native.verify_native_execution(path,receipt,current_invocation=True)['verified'])

    def test_sorted_untyped_discovery_cannot_take_the_typed_executor(self):
        tools,service,state,_=self.task_service()
        state['gaps']['discovered_000']=_new_gap('discovered_000',SENTINEL,4,'verifier')
        state['gaps']=dict(sorted(state['gaps'].items()))
        before=deepcopy(state['gaps']['discovered_000'])
        menu=service._bound_actions(state)
        self.assertTrue(menu);self.assertTrue(all(a['domain']=='protocol' for a in menu))
        self.assertEqual(state['gaps']['discovered_000'],before)
        self.assertEqual(before['admission_status'],'untyped_requires_review')

    def test_report_covers_all_free_form_entry_points_without_mutating_raw_state(self):
        _,service,state,_=self.task_service()
        state['gaps']['protocol'].update(question=SENTINEL,reasons=[SENTINEL])
        state['gaps']['discovered_000']=_new_gap('discovered_000',SENTINEL,4,'verifier')
        state['actions']=[dict(tool='science.execute',status='error',domain='protocol',arguments={},reason=SENTINEL)]
        state['criticisms']=[dict(domain='protocol',finding_id='crit_test',severity='critical',source_ids=[],
            reason=SENTINEL,next_question=SENTINEL,deferred_marker=SENTINEL,resolution_status='open')]
        state['conclusions']=[dict(domain='protocol',source_ids=[],text=SENTINEL)]
        state['limitations']=[SENTINEL];state['deferred_gaps']=[SENTINEL];state['stop_detail']=SENTINEL
        before=deepcopy(state);public=service.report(state)
        self.assertNotIn(SENTINEL,canonical(public))
        self.assertEqual(state,before)
        raw=service.store.read_artifact(public['model_proposal_audit']['raw_report_sha256'])
        self.assertEqual(raw,Orchestra.report(before));self.assertIn(SENTINEL,canonical(raw))
        self.assertEqual(public['gaps'][0]['question'],state['request']['initial_gaps'][0]['question'])

    def test_unverified_critical_proposal_does_not_replace_the_operational_question(self):
        _,service,state,_=self.task_service();question=state['request']['initial_gaps'][0]['question']
        service._critique(state,dict(findings=[dict(domain='protocol',severity='critical',source_ids=[],
            reason=SENTINEL,next_question=SENTINEL)],continue_research=False,reason=SENTINEL))
        self.assertEqual(state['gaps']['protocol']['status'],'open')
        self.assertEqual(state['gaps']['protocol']['question'],question)
        self.assertEqual(state['criticisms'][0]['reason'],SENTINEL)
        self.assertEqual(state['criticisms'][0]['resolution_status'],'open')
        self.assertNotIn(SENTINEL,canonical(service.report(state)))

    def test_component_guard_does_not_admit_a_missing_source(self):
        _,service,state,_=self.task_service()
        service._review(state,dict(assessments=[dict(domain='protocol',source_id='src_missing',
            quote='Unsupported source text is never evidence.',status='supported',reason=SENTINEL,finding_ids=[])],new_gaps=[]))
        self.assertFalse(state['assessments'][0]['admitted'])
        self.assertEqual(state['assessments'][0]['admission_reason'],'unknown source')
        self.assertEqual(state['assessments'][0]['status'],'insufficient')
        self.assertEqual(state['gaps']['protocol']['evidence'],[])
        self.assertEqual(state['gaps']['protocol']['status'],'open')
        self.assertEqual((native.MAX_TOKENS,native.MAX_SECONDS,native.MAX_ROLE_OUTPUT_TOKENS),(16000,240,512))


    def test_receipt_extensions_cannot_be_stripped_to_impersonate_legacy(self):
        _,_,receipt,path,store,state=self.public_run()
        full=store.read_artifact(receipt['full_contract_hash'])
        self.assertEqual(full['native_task_policy'],native.NATIVE_TASK_POLICY)
        fields=('native_task_coverage','component_review_receipts','model_proposal_audit','public_report_sha256')
        for removed in [(field,) for field in fields]+[fields]:
            with self.subTest(removed=removed):
                changed=deepcopy(receipt)
                for field in removed:changed.pop(field)
                with self.assertRaisesRegex(ValueError,'policy requires'):
                    native.verify_native_execution(path,changed,current_invocation=True)
        changed_full=deepcopy(full);changed_full.pop('native_task_policy')
        with self.assertRaisesRegex(ValueError,'marker is missing'):
            native._verify_native_component_boundary(store,state,store.events(receipt['run_id']),changed_full,receipt)
        # Pure historical classification is explicit; the real preserved R3
        # event store is additionally replayed by the offline release diagnostic.
        legacy=native._verify_native_component_boundary(store,{},[],{},dict(schema=native.SCHEMA))
        self.assertEqual(legacy,dict(native_publication_policy='legacy_unqualified'))

    def test_consistent_derived_assessment_cannot_replace_actual_verifier_response(self):
        _,_,receipt,path,store,state=self.public_run()
        full=store.read_artifact(receipt['full_contract_hash']);events=store.events(receipt['run_id'])
        keys=state['native_component_reviews'];self.assertGreaterEqual(len(keys),2)
        for mutation in ('decoded_text','another_real_verifier'):
            with self.subTest(mutation=mutation):
                changed_state=deepcopy(state);changed_events=deepcopy(events);changed=deepcopy(receipt)
                row=store.read_artifact(keys[0])
                if mutation=='decoded_text':
                    raw=store.read_artifact(row['raw_proposal_hash'])
                    raw['assessments'][0]['quote']=SENTINEL
                    expected,corrections=native._native_controller_assessment(raw,receipt['native_task_coverage'],
                        state['request']['required_domains'])
                    row['raw_proposal_hash']=store.artifact(raw,'forged_test_raw')
                    row['derived_assessment_hash']=store.artifact(expected,'forged_test_derived')
                    row['corrections']=corrections
                    for observed,derived in zip(changed_state['assessments'],expected['assessments']):
                        observed.update(derived)
                else:
                    row['model_response_hash']=store.read_artifact(keys[1])['model_response_hash']
                forged=store.artifact(row,'forged_test_component_receipt')
                changed_state['native_component_reviews'][0]=forged
                changed['component_review_receipts'][0]=forged
                event=next(e for e in changed_events if e['kind']=='native_component_guard_applied')
                event['payload']['receipt_hash']=forged
                # Isolate semantic linkage: all derived/control references were
                # changed together, while the actual provider event is unchanged.
                with self.assertRaisesRegex(ValueError,'actual decoded response'):
                    native._verify_native_component_boundary(store,changed_state,changed_events,full,changed)
        self.assertTrue(native.verify_native_execution(path,receipt,current_invocation=True)['verified'])

    def test_attached_report_and_public_hash_are_verified_independently(self):
        _,result,receipt,path,store,_=self.public_run()
        verified=native.verify_native_execution(path,receipt,current_invocation=True,public_report=result['orchestra'])
        self.assertEqual(verified['public_report_sha256'],receipt['public_report_sha256'])
        bad=deepcopy(result['orchestra']);bad['limitations']=[SENTINEL]
        with self.assertRaisesRegex(ValueError,'Attached native public report'):
            native.verify_native_execution(path,receipt,current_invocation=True,public_report=bad)
        changed=deepcopy(receipt);bad.pop('_adapter')
        changed['public_report_sha256']=store.artifact(bad,'forged_test_public_report')
        with self.assertRaisesRegex(ValueError,'independent controller projection'):
            native.verify_native_execution(path,changed,current_invocation=True)

    def test_tampered_cache_is_restored_or_quarantined_without_models_or_history_rewrite(self):
        _,result,receipt,path,store,_=self.public_run()
        cache=path.parent/'card-research.json';saved=json.loads(cache.read_text())
        before_budget=self.budget.status();before_events=digest(store.events(receipt['run_id']))
        for mutation in ('report_only','forged_public_hash','stripped_policy_receipts','missing_run_id'):
            with self.subTest(mutation=mutation):
                changed=deepcopy(saved);changed['orchestra']['limitations']=[SENTINEL]
                native_receipt=changed['integration_research']['native']
                if mutation=='forged_public_hash':
                    forged=deepcopy(changed['orchestra']);forged.pop('_adapter')
                    native_receipt['public_report_sha256']=store.artifact(forged,'forged_cache_report')
                elif mutation=='stripped_policy_receipts':
                    for field in ('native_task_coverage','component_review_receipts','model_proposal_audit','public_report_sha256'):
                        native_receipt.pop(field)
                elif mutation=='missing_run_id':
                    native_receipt.pop('run_id')
                if mutation!='report_only':
                    native_receipt['reason']=SENTINEL
                    native_receipt['last_error']=dict(reason=SENTINEL)
                    changed['integration_research']['model_review']['reason']=SENTINEL
                cache.write_text(json.dumps(changed,ensure_ascii=False,indent=2)+'\n')
                retained=cache.read_bytes();model=SavedFailureModel();copy=self.run_card(model)
                self.assertEqual(model.calls,[]);self.assertTrue(copy['integration_research']['cache_hit'])
                self.assertNotIn(SENTINEL,canonical(copy))
                self.assertEqual(self.budget.status(),before_budget)
                self.assertEqual(digest(store.events(receipt['run_id'])),before_events)
                self.assertEqual(cache.read_bytes(),retained)
                self.assertEqual(copy['clinical_intelligence'],result['clinical_intelligence'])
                self.assertEqual(copy['agent_research']['completion'],result['agent_research']['completion'])
                publication=copy['integration_research']['native_publication']
                if mutation=='report_only':
                    self.assertEqual(publication['status'],'reconstructed_from_verified_state')
                    self.assertEqual(copy['orchestra'],result['orchestra'])
                    self.assertEqual(copy['integration_research']['native_ledger']['status'],'verified_prior')
                    self.assertEqual(copy['agent_research']['native_execution']['current_model_replies'],0)
                else:
                    self.assertEqual(publication['status'],'quarantined_unverified')
                    self.assertEqual(copy['orchestra']['status'],'blocked')
                    self.assertEqual(copy['integration_research']['native_ledger']['status'],'blocked_verification')
                from decision_audit import replay
                sealed=hub.seal_research_trace(deepcopy(copy))
                self.assertEqual(replay(deepcopy(sealed)),sealed)
                self.assertNotIn(SENTINEL,json.dumps(sealed,ensure_ascii=False))



    def test_native_origin_with_lost_sidecar_and_markers_is_quarantined(self):
        _,result,_,_,_,_=self.public_run()
        for hint in ('route','deep_report'):
            with self.subTest(hint=hint):
                card=deepcopy(result)
                card['integration_research']['native'].pop('run_id')
                card['integration_research'].pop('autonomous_loop')
                card['orchestra'].pop('model_proposal_audit')
                card['orchestra']['limitations']=[SENTINEL]
                if hint=='route':card['orchestra']['mode']='FAST'
                else:card['integration_research']['route']='deterministic_audit_and_scoped_memory'
                missing=self.directory/('missing-native-'+hint)
                before=deepcopy(card)
                restored=integration._append_native_ledger(card,missing,current_invocation=False)
                self.assertEqual(card,before)
                self.assertFalse(missing.exists())
                self.assertNotIn(SENTINEL,canonical(restored))
                self.assertEqual(restored['integration_research']['native_publication']['status'],'quarantined_unverified')
                self.assertEqual(restored['integration_research']['native_ledger']['status'],'blocked_verification')
        # An ordinary FAST audit has no native publication to verify.
        plain=dict(orchestra=dict(mode='FAST',status='completed'),integration_research=dict(route='deterministic_audit_and_scoped_memory'))
        self.assertEqual(integration._append_native_ledger(deepcopy(plain),self.directory/'ordinary-fast',current_invocation=False),plain)



    def test_verifier_uses_readonly_sql_and_never_repairs_missing_history(self):
        _,result,receipt,path,_,_=self.public_run()
        before={str(p.relative_to(path)):hashlib.sha256(p.read_bytes()).hexdigest() for p in path.rglob('*') if p.is_file()}
        original_connect=sqlite3.connect;connections=[];write_attempts=[]
        denied_ops={getattr(sqlite3,k) for k in (
            'SQLITE_INSERT','SQLITE_UPDATE','SQLITE_DELETE','SQLITE_CREATE_INDEX','SQLITE_CREATE_TABLE',
            'SQLITE_CREATE_TEMP_INDEX','SQLITE_CREATE_TEMP_TABLE','SQLITE_CREATE_TEMP_TRIGGER','SQLITE_CREATE_TEMP_VIEW',
            'SQLITE_CREATE_TRIGGER','SQLITE_CREATE_VIEW','SQLITE_DROP_INDEX','SQLITE_DROP_TABLE',
            'SQLITE_DROP_TEMP_INDEX','SQLITE_DROP_TEMP_TABLE','SQLITE_DROP_TEMP_TRIGGER','SQLITE_DROP_TEMP_VIEW',
            'SQLITE_DROP_TRIGGER','SQLITE_DROP_VIEW','SQLITE_ALTER_TABLE','SQLITE_REINDEX','SQLITE_ATTACH','SQLITE_DETACH')}
        def guarded_connect(database,*args,**kwargs):
            self.assertTrue(kwargs.get('uri'));self.assertTrue(str(database).endswith('?mode=ro'))
            db=original_connect(database,*args,**kwargs);connections.append(str(database))
            def authorize(action,arg1,arg2,*rest):
                if action in denied_ops:
                    write_attempts.append((action,arg1,arg2));return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorize)
            return db
        with patch.object(native.sqlite3,'connect',side_effect=guarded_connect):
            checked=native.verify_native_execution(path,receipt,current_invocation=False,public_report=result['orchestra'])
        self.assertTrue(checked['verified']);self.assertTrue(connections);self.assertEqual(write_attempts,[])
        after={str(p.relative_to(path)):hashlib.sha256(p.read_bytes()).hexdigest() for p in path.rglob('*') if p.is_file()}
        self.assertEqual(after,before)
        missing=self.directory/'absent-native'
        with self.assertRaisesRegex(ValueError,'artifacts are unavailable'):
            native.verify_native_execution(missing,receipt)
        self.assertFalse(missing.exists())
        incomplete=self.directory/'incomplete-native';(incomplete/'state').mkdir(parents=True)
        db_path=incomplete/'state/orchestra.sqlite3'
        with original_connect(db_path) as db:
            db.execute('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
            db.execute("INSERT INTO meta VALUES('schema_version','1')")
        untouched=db_path.read_bytes()
        with self.assertRaisesRegex(ValueError,'read-only replay'):
            native.verify_native_execution(incomplete,receipt)
        self.assertEqual(db_path.read_bytes(),untouched)
        with original_connect(db_path.as_uri()+'?mode=ro',uri=True) as db:
            tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        self.assertEqual(tables,['meta'])



    def test_valid_public_projection_and_task_ledger_have_separate_failure_boundaries(self):
        _,result,receipt,path,_,_=self.public_run()
        bad=deepcopy(result);bad['agent_research']['ledger_sha256']='0'*64
        ledger=deepcopy(bad['agent_research'])
        out=integration._append_native_ledger(bad,path,current_invocation=False)
        self.assertEqual(out['orchestra'],result['orchestra'])
        self.assertEqual(out['integration_research']['native'],receipt)
        self.assertEqual(out['integration_research']['native_publication']['status'],'verified_controller_projection')
        self.assertEqual(out['integration_research']['native_ledger']['status'],'blocked_verification')
        self.assertEqual(out['agent_research'],ledger)
        foreign=deepcopy(result);foreign['conditions']=['Another clinical condition']
        out=integration._append_native_ledger(foreign,path,current_invocation=False)
        self.assertEqual(out['integration_research']['native_publication']['status'],'quarantined_unverified')
        self.assertEqual(out['integration_research']['native_ledger']['status'],'blocked_verification')
        self.assertEqual(out['orchestra']['status'],'blocked')



    def test_verified_status_error_and_model_review_metadata_cannot_carry_cached_prose(self):
        _,result,receipt,path,_,_=self.public_run()
        false=json.loads(FIXTURE.read_text())['actual_replies'][-1]['content']['limitation']
        for field,value in [('status','completed'),('stop_reason',SENTINEL),('last_error',dict(message=false))]:
            with self.subTest(field=field):
                changed=deepcopy(receipt);changed[field]=value
                self.assertNotEqual(changed[field],receipt[field])
                with self.assertRaisesRegex(ValueError,'status/error metadata'):
                    native.verify_native_execution(path,changed,current_invocation=False)
        bad=deepcopy(result);bad['integration_research']['native']['last_error']=dict(message=false)
        blocked=integration._append_native_ledger(bad,path,current_invocation=False)
        self.assertEqual(blocked['integration_research']['native_ledger']['status'],'blocked_verification')
        self.assertNotIn(false,canonical(blocked))
        cache=path.parent/'card-research.json';saved=json.loads(cache.read_text())
        saved['integration_research']['model_review'].update(reason=false,summary=SENTINEL)
        cache.write_text(json.dumps(saved,ensure_ascii=False,indent=2)+'\n')
        retained=cache.read_bytes();before=self.budget.status()
        model=SavedFailureModel();reused=self.run_card(model)
        self.assertEqual(model.calls,[]);self.assertEqual(self.budget.status(),before)
        self.assertEqual(cache.read_bytes(),retained)
        self.assertEqual(reused['integration_research']['native_ledger']['status'],'verified_prior')
        self.assertEqual(reused['integration_research']['model_review'],dict(status='replaced_by_native',
            model_calls=0,native_status=receipt['status'],compact_critic_executed=False))
        self.assertNotIn(SENTINEL,canonical(reused));self.assertNotIn(false,canonical(reused))

    def test_ordinary_deep_unselected_and_no_snapshot_preserve_the_real_fast_audit(self):
        model=fixtures.ScriptedNativeModel();before=self.budget.status()
        other=deepcopy(self.card);other['key']='another-native-dossier';other['name']='Another candidate'
        other['research_scope']['candidate'].update(key=other['key'],name=other['name'])
        unselected=integration.research_card(other,query_record=self.record,directory=self.directory,
            budget=self.budget,studies=self.studies,allow_model=True,backend=model)
        self.studies={}
        unavailable=self.run_card(model)
        for card,expected in [(unselected,'not_selected'),(unavailable,'no_verified_source_snapshots')]:
            with self.subTest(status=expected):
                result=card['integration_research'];report=card['orchestra']
                self.assertEqual(result['requested_mode'],'DEEP')
                self.assertEqual(result['native']['status'],expected)
                self.assertNotIn('run_id',result['native'])
                self.assertEqual(report['mode'],'FAST');self.assertTrue(report['remaining_gaps'])
                self.assertEqual(report['remaining_gaps'],result['original_audit']['remaining_gaps'])
                self.assertEqual(result['route'],'deterministic_audit_and_scoped_memory')
                self.assertNotIn('native_publication',result);self.assertNotIn('native_ledger',result)
                self.assertEqual(result['invocation_model_calls'],0)
        self.assertEqual(model.roles,[]);self.assertEqual(self.budget.status(),before)
        self.assertEqual(list((self.directory/'integrated-research/cards').glob('*/native/continuation.json')),[])



if __name__=='__main__':unittest.main()
