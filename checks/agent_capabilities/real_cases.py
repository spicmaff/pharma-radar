#!/usr/bin/env python3
"""Frozen public-source controls for specialist tools and obligation-gated dossiers.

No live retrieval, database bootstrap, service launch or model response is mocked as
a successful action. Missing external work is explicitly unavailable. This is a
development acceptance corpus, not an unseen clinical or commercial benchmark.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from fractions import Fraction
import gzip
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import socket
from statistics import NormalDist
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
ORACLES = Path(__file__).with_name('real_cases_oracles.json')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def wilson_oracle(events, total, level=.95):
    """Independent closed form; no product statistical function is imported."""
    z = NormalDist().inv_cdf((1+level)/2)
    p = float(Fraction(events, total))
    denominator = 1+z*z/total
    center = (p+z*z/(2*total))/denominator
    half_width = z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/denominator
    return [center-half_width, center+half_width]


def load_oracles(path=ORACLES):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('schema') != 'agent-capability-real-case-oracles/1':
        raise ValueError('Unknown independent oracle schema')
    return data


def source_bytes(case, root=ROOT, cycles_root=None):
    base = Path(cycles_root) if case.get('source_path_base') == 'cycles' and cycles_root else root.parents[1] if case.get('source_path_base') == 'cycles' else root
    path = base / case['source_path']
    bundled = root/'checks/agent_capabilities/sources'/(case['source_sha256']+'.gz')
    if case.get('source_path_base') == 'cycles' and bundled.is_file():
        path = bundled
        data = gzip.decompress(path.read_bytes())
    else:
        data = path.read_bytes()
        data = gzip.decompress(data) if case.get('source_encoding') == 'gzip' else data
    actual = hashlib.sha256(data).hexdigest()
    if actual != case['source_sha256']:
        raise ValueError('Primary-source hash mismatch: ' + case['id'])
    return data, dict(path=str(path), sha256=actual, bytes=len(data), url=case['source_url'],
                      locators=case['source_locators'], verified=True)


def fixture(case, root=ROOT):
    path = root / case['fixture_path']
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != case['fixture_sha256']:
        raise ValueError('Source projection changed without oracle revision: ' + case['id'])
    return json.loads(raw)


@contextmanager
def offline_guard():
    attempts = []
    def denied(*args, **kwargs):
        attempts.append({'kind': 'socket_connection', 'args': repr(args)[:300]})
        raise RuntimeError('Offline acceptance attempted a network connection')
    with patch.object(socket, 'create_connection', side_effect=denied), patch.object(socket.socket, 'connect', side_effect=denied):
        yield attempts


class Recorder:
    def __init__(self):
        self.calls = []

    def call(self, name, fn, *args, **kwargs):
        """Record an actual synchronous invocation, not an inferred capability."""
        payload = {'args': args, 'kwargs': kwargs}
        module_file = inspect.getsourcefile(inspect.unwrap(fn))
        entry = dict(sequence=len(self.calls)+1, callable=name, started_at=datetime.now(timezone.utc).isoformat(),
                     input_sha256=digest(payload), invocation='actual_local_python_call',
                     input_storage='Primary snapshot and explicit fixture; large card arguments are reproducible from earlier calls.',
                     code_path=module_file,
                     code_sha256=hashlib.sha256(Path(module_file).read_bytes()).hexdigest() if module_file else None)
        if len(canonical(payload).encode()) <= 16000:
            entry['inputs'] = deepcopy(payload)
        self.calls.append(entry)
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            entry.update(status='raised', error_type=type(exc).__name__, error=str(exc))
            raise
        entry.update(status='returned', native_status=result.get('status') if isinstance(result, dict) else None,
                     output_sha256=digest(result), finished_at=datetime.now(timezone.utc).isoformat())
        return result


def check(rows, name, passed, category, actual=None, expected=None):
    rows.append(dict(name=name, passed=bool(passed), category=category, actual=actual, expected=expected))


def missing_sections(as_of):
    unavailable = dict(status='unavailable', text='Outside the frozen-source control: no acquisition was performed.',
                       review='This missing work cannot complete a research obligation.', metrics={}, sources=[])
    return dict(industry={k: deepcopy(unavailable) for k in ('regulatory', 'rights', 'production', 'competition')},
                economics=dict(unavailable, as_of=as_of, indication_cases=[], context=[], scenarios=[], approval=False,
                               forecast=dict(status='unknown', revenue_rub=None, npv_rub=None))), dict(unavailable, papers=[])


def registry_card(case, raw, rec, as_of):
    import decision_clinic
    import decision_hub
    import decision_quantitative
    import unified_decision
    nct = case['nct']
    study = rec.call('decision_clinic._parse', decision_clinic._parse, raw, nct, as_of)
    study['source_sha256'] = case['source_sha256']
    protocol = raw['protocolSection']
    conditions = protocol.get('conditionsModule', {}).get('conditions', [])
    z = dict(key=case['id'], name=case['name'], aliases=[case['name']], kind=case['modality'], indices=[0])
    event = dict(event_id='frozen-control-' + nct, event='trial_update', nct=nct, name=case['name'],
                 kind=case['modality'], date=study.get('updated'), conditions=conditions,
                 title=protocol['identificationModule']['briefTitle'], phase=study.get('phase'), countries=[],
                 source='ClinicalTrials.gov', url=case['source_url'].replace('/api/v2/studies/', '/study/'),
                 status=study.get('status'), source_version=study.get('updated'),
                 source_snapshot_sha256=case['source_sha256'])
    sections, papers = missing_sections(as_of)
    card = rec.call('decision_hub.make', decision_hub.make, z, [event], {nct: study}, as_of,
                    batch_papers=papers, adaptive=False, source_sections=sections)
    card['quantitative_analysis'] = rec.call('decision_quantitative.analyze', decision_quantitative.analyze, card, {nct: study})
    card = rec.call('unified_decision.finalize_card', unified_decision.finalize_card, card)
    return card


def base_card(case, as_of, indication, clinical=None):
    from dossier_evidence import SCHEMA
    return dict(key=case['id'], name=case['name'], aliases=[case['name']], conditions=[indication],
                modality=case['modality'], ncts=[case['nct']] if case['nct'] else [],
                clinical=clinical or [], context=dict(stopped=False, comparator=False),
                evidence=dict(schema=SCHEMA, asset=case['id'], as_of=as_of, claims=[], focus=case['nct']),
                research_scope=dict(query=dict(end=as_of, indication=indication), cohort_status={}),
                economics=dict(as_of=as_of, indication_cases=[]),
                policy=dict(leader=None, scenarios=[], implementation=dict(allowed=False)),
                triage=dict(bucket='review', why='Independent frozen-source control; missing domain evidence remains open.'))


def course_spec(case):
    source, scenario = case['source_inputs'], case['scenario_inputs']
    common = dict(duration_days=scenario['duration_days'], duration_basis='specified_course',
                  calendar_assumption='fixed_days', start_date='2027-01-01', adherence_fraction=1,
                  pack_rounding='whole_pack_per_patient', price_rub_per_pack=None, price_basis=None,
                  source_ref=case['source_url'] + ' sha256:' + case['source_sha256'])
    if case['id'] == 'olaparib_label_quantity':
        return dict(common, route='oral', product_route='oral', schedule='daily',
                    dose=source['dose_mg'], dose_unit='mg', administrations_per_day=source['doses_per_day'],
                    units_per_pack=source['units_per_pack'], strength_mg_per_unit=source['tablet_strength_mg'],
                    pack_unit='tablet', dose_rounding='fractional_unit')
    return dict(common, route='intravenous', product_route='intravenous', schedule='explicit_dates',
                dose=str(source['dose_mg_per_kg']), dose_unit='mg/kg', body_weight_kg=scenario['body_weight_kg'],
                administration_dates=['2027-01-01', '2027-01-22', '2027-02-12', '2027-03-05'],
                units_per_pack=1, strength_mg_per_unit=source['vial_strength_mg'],
                pack_unit='vial', dose_rounding='whole_unit_per_administration')


def native_case(case, as_of, root=ROOT, cycles_root=None):
    raw_bytes, source = source_bytes(case, root, cycles_root)
    rec, checks = Recorder(), []
    check(checks, 'primary_source_hash', True, 'context_retention', source['sha256'], case['source_sha256'])
    extra = {}
    if case.get('source_encoding') == 'gzip':
        raw = json.loads(raw_bytes)
        check(checks, 'study_identity', raw['protocolSection']['identificationModule']['nctId'] == case['nct'], 'context_retention')
        card = registry_card(case, raw, rec, as_of)
        q = card['quantitative_analysis']['clinical']
        if case['id'] == 'olympia_registry':
            actual = [[r['affected'], r['at_risk']] for r in q['risks']]
            check(checks, 'safety_counts_and_denominators', actual == case['expected']['safety_counts'], 'context_retention', actual, case['expected']['safety_counts'])
            observed = q['differences'][0]['difference_pp'] / 100 if q['differences'] else None
            exact = float(Fraction(case['expected']['risk_difference_fraction']))
            check(checks, 'independent_exact_risk_difference', observed is not None and abs(observed-exact) < 1e-14, 'calculation_correctness', observed, exact)
            values = [r['value'] for r in q['reported_effects']]
            preserved = any(v['estimate'] == .581 and [v['ci_low'], v['ci_high']] == [.409, .816] and v['ci_pct'] == 99.5 for v in values)
            check(checks, 'original_confidence_level_not_rewritten', preserved, 'context_retention')
            check(checks, 'no_safety_denominator_from_enrollment', all(r['at_risk'] != raw['protocolSection']['designModule']['enrollmentInfo']['count'] for r in q['risks']), 'unsupported_conclusion_guards')
        elif case['id'] == 'til_no_registry_results':
            check(checks, 'source_has_no_results', not raw.get('resultsSection'), 'context_retention')
            check(checks, 'enrollment_is_nine', raw['protocolSection']['designModule']['enrollmentInfo']['count'] == 9, 'context_retention')
            check(checks, 'missing_results_not_zero_safety', q['risks'] == [], 'unsupported_conclusion_guards', q['risks'], [])
            check(checks, 'design_scenario_not_an_observation', all(x.get('observed_events') is None and x.get('status') == 'conditional_design' for x in q['design_scenarios']), 'unsupported_conclusion_guards')
        else:
            status = raw['protocolSection']['statusModule']
            check(checks, 'actual_termination', status['overallStatus'] == 'TERMINATED', 'context_retention')
            check(checks, 'actual_failure_reason_retained', all(x in card['clinical'][0]['why_stopped'] for x in case['expected']['why_stopped_contains']), 'context_retention')
            check(checks, 'termination_changes_decision', card['triage']['bucket'] == 'hold' and card['context']['stopped'], 'decision_transfer')
    elif case['id'] == 'tdxd_primary_publication':
        import clinical_intelligence
        import clinical_statistics
        import unified_decision
        data = fixture(case, root)
        public = deepcopy(next(c for c in data['cases'] if c['case_id'] == case['fixture_case_id']))
        # Keep the original frozen case as a standalone mathematical replay.
        # Ordinary admission below creates a separate, explicitly curated contract.
        contract = rec.call('clinical_intelligence.analyze_case', clinical_intelligence.analyze_case, public, data['sources'], as_of=as_of)
        standalone_before = deepcopy(contract)
        candidate_arm = next((arm for arm in public['arms'] if arm['arm_id'] == public['arm_ids'][0]), None)
        if (public['case_id'] != case['fixture_case_id'] or public['nct_id'] != case['nct']
                or public['data_cutoff'] > as_of or contract['as_of'] != as_of
                or (case['name'].casefold(), public['arm_ids'][0]) != ('trastuzumab deruxtecan', 'tdxd')
                or candidate_arm is None
                or not candidate_arm['regimen'].casefold().startswith(case['name'].casefold() + ' ')):
            raise ValueError('Frozen publication candidate/cohort/cutoff mapping changed')
        if not contract['claims'] or any(
                row['source'].get('source_sha256') != source['sha256']
                or row.get('study') != case['nct'] or row.get('population') != public['population']
                for row in contract['claims']):
            raise ValueError('Frozen publication claims do not match the verified PMC source and population')
        contrasts = []
        for outcome_id, expected_key in [('db03_orr', 'orr_counts'), ('db03_g3_teae', 'safety_counts')]:
            outcome = next(o for o in public['binary_outcomes'] if o['outcome_id'] == outcome_id)
            a, b = outcome['arms']
            numbers = [[a['events'], a['total']], [b['events'], b['total']]]
            check(checks, outcome_id + '_source_counts', numbers == case['expected'][expected_key], 'context_retention', numbers, case['expected'][expected_key])
            result = rec.call('clinical_statistics.binary_comparison', clinical_statistics.binary_comparison,
                              a['events'], a['total'], b['events'], b['total'],
                              event_type=outcome['event_type'], comparison=outcome['comparability'], allow_descriptive=True)
            exact = float(Fraction(a['events'], a['total']) - Fraction(b['events'], b['total']))
            actual = result['estimates']['risk_difference']['value']
            check(checks, outcome_id + '_exact_contrast', abs(actual-exact) < 1e-14, 'calculation_correctness', actual, exact)
            check(checks, outcome_id + '_no_unsupported_nnt', result['estimates']['number_needed'].get('value') is None, 'unsupported_conclusion_guards')
            contrasts.append(result)
        clinical = [dict(nct=case['nct'], role='EXPERIMENTAL', cohort_status='in_scope',
                         target_name=case['name'], conditions=deepcopy(public['population']))]
        card = base_card(case, as_of, public['indication'], clinical)
        rec.call('clinical_intelligence.attach', clinical_intelligence.attach, card, {})
        packet = dict(schema='clinical-research-packet/1', public_sources_only=True,
            curator='frozen source acceptance: manually curated pinned primary-publication extraction',
            binding=dict(asset=card['key'], as_of=as_of, scope_hash=digest(card['research_scope'])),
            claims=deepcopy(contract['claims']))
        card = rec.call('clinical_intelligence.apply_research_packet',
                        clinical_intelligence.apply_research_packet, card, packet)
        check(checks, 'standalone_benchmark_unchanged_by_import', contract == standalone_before,
              'context_retention', digest(contract), digest(standalone_before))
        card = rec.call('unified_decision.finalize_card', unified_decision.finalize_card, card)
        check(checks, 'published_contract_reaches_decision', card['unified_decision']['clinical']['contract_valid'] is True and bool(card['clinical_intelligence']['decision_projection']), 'decision_transfer')
        extra.update(independent_contrasts=contrasts, curated_publication_import=dict(
            admission='explicit_curated_source_import', source_sha256=source['sha256'],
            primary_source_bytes_verified=source['verified'], fixture_sha256=case['fixture_sha256'],
            fixture_sha256_verified=True, fixture_case_id=public['case_id'],
            curation_payload_sha256=contract['assessments']['curation_payload_sha256'],
            standalone_asset=contract['asset'], standalone_contract_hash=contract['contract_hash'],
            standalone_before_sha256=digest(standalone_before), standalone_after_sha256=digest(contract),
            candidate_arm_mapping=dict(candidate_name=case['name'], arm_id=candidate_arm['arm_id'],
                                       regimen=candidate_arm['regimen'], basis='explicit frozen case mapping'),
            packet_binding=deepcopy(packet['binding']), population=deepcopy(public['population']),
            data_cutoff=public['data_cutoff'], analysis_set=public['analysis_set'],
            study_context=deepcopy(public.get('context') or {}), data_gaps=deepcopy(public.get('data_gaps') or []),
            independent_review=False, live_acquisition=False, model_inference=False,
            limitations=['Pinned bytes and fixture hashes establish reproducibility, not independent outcome verification.',
                         'Manual source extraction; no automatic PMC table parser or calibrated model quality claim.']))
    else:
        import commercial_bridge
        import commercial_evidence
        import unified_decision
        data = fixture(case, root)
        public = next(c for c in data['cases'] if c['candidate_id'] == case['fixture_case_id'])
        inputs = course_spec(case)
        result = rec.call('commercial_evidence.course_consumption', commercial_evidence.course_consumption, inputs)
        expected = case['expected']
        if case['id'] == 'olaparib_label_quantity':
            day = Fraction(case['source_inputs']['dose_mg'], case['source_inputs']['tablet_strength_mg']) * case['source_inputs']['doses_per_day']
            days = Fraction(case['source_inputs']['units_per_pack'], 1) / day
            check(checks, 'source_bound_days_per_pack', days == expected['nominal_days_per_pack'], 'calculation_correctness', str(days), expected['nominal_days_per_pack'])
            check(checks, 'whole_course_no_repeated_month_rounding', Fraction(result['packs']) == expected['scenario_whole_packs'], 'calculation_correctness', result['packs'], expected['scenario_whole_packs'])
            check(checks, 'exact_units_consumed', Fraction(result['physical_units']) == expected['scenario_tablets'], 'calculation_correctness', result['physical_units'], expected['scenario_tablets'])
            check(checks, 'inventory_remainder', Fraction(result['packs'])*56-Fraction(result['physical_units']) == expected['scenario_remainder'], 'calculation_correctness')
        else:
            check(checks, 'single_use_vials_rounded_per_infusion', Fraction(result['packs']) == expected['scenario_whole_vials'], 'calculation_correctness', result['packs'], expected['scenario_whole_vials'])
            conflict = public['source_scope_conflicts'][0]
            check(checks, 'scope_conflict_not_withdrawal', conflict['withdrawal_inferred'] is False and conflict['auto_deny_HER2_low'] is False, 'unsupported_conclusion_guards')
        check(checks, 'missing_price_does_not_create_cost', result['cost_rub'] is None, 'unsupported_conclusion_guards', result['cost_rub'], None)
        card = base_card(case, as_of, public.get('indication_id', 'source-bound control'))
        template = rec.call('commercial_bridge.template_for_card', commercial_bridge.template_for_card, card, as_of=as_of)
        card = rec.call('commercial_bridge.attach', commercial_bridge.attach, card, template, as_of=as_of)
        card = rec.call('unified_decision.finalize_card', unified_decision.finalize_card, card)
        finance = card['commercial']['finance']
        check(checks, 'real_candidate_npv_is_unknown', finance['npv_rub'] is None, 'unsupported_conclusion_guards', finance['npv_rub'], None)
        check(checks, 'economic_result_reaches_policy', card['policy']['commercial_decision']['case_hash'] == card['commercial']['case_hash'], 'decision_transfer')
        check(checks, 'unknown_inputs_change_next_action', card['policy']['commercial_decision']['action_code'] != 'consider_route_under_assumptions', 'decision_transfer', card['policy']['commercial_decision']['action_code'])
        extra.update(course_result=result, source_inputs=case['source_inputs'], scenario_inputs=case['scenario_inputs'])
    check(checks, 'no_implementation_authorization', card['policy']['implementation']['allowed'] is False, 'unsupported_conclusion_guards')
    check(checks, 'candidate_identity_preserved', card['key'] == case['id'] and card['name'] == case['name'], 'context_retention')
    return dict(id=case['id'], basis='frozen_public_source_with_explicit_conditional_course_where_stated',
                source=source, source_projection_sha256=case.get('fixture_sha256'), checks=checks,
                calls=rec.calls, card=card, **extra)


def scientific_task(card, agent_id):
    import agent_research
    tasks = agent_research.build_plan(card)['tasks']
    return next(t for t in tasks if t['kind'] == 'scientific_question' and t['agent_id'] == agent_id)


def exercise_agents(case, result):
    """Use the production dispatcher with real source claims and explicit inputs.

    The observation recorder is external to the agent ledger. It records actual
    calls; independent numerical expectations come from the frozen source file.
    Deliberately rejected requests are fault controls, never successful actions.
    """
    import agent_research
    import commercial_bridge
    import science_runtime
    card, checks, rec = result['card'], result['checks'], Recorder()
    attempts = []
    original_binding = science_runtime.request_binding(card)
    original_claims = digest((card.get('clinical_intelligence') or {}).get('claims', []))

    def dispatch(agent_id, tool_id, inputs, basis=None, *, label, allowed=True):
        nonlocal card
        task = scientific_task(card, agent_id)
        response = rec.call('agent_research.execute_task', agent_research.execute_task,
                            card, task['id'], tool_id, inputs, agent_id=agent_id, basis=basis)
        card = response['card']
        receipt = response['receipt']
        attempts.append(dict(label=label, expected_permission=allowed, receipt=deepcopy(receipt),
                             ok=response['ok'], result_sha256=digest(response['result']),
                             result_summary=deepcopy((response['result'] or {}).get('calculation'))
                             if tool_id.startswith('clinical.') else deepcopy(response['result'])))
        check(checks, label + '_domain_permission', receipt['permission_granted'] is allowed,
              'tool_selection', receipt['permission_granted'], allowed)
        check(checks, label + '_bound_receipt', receipt['task_id'] == task['id']
              and receipt['agent_id'] == agent_id and receipt['binding'] == original_binding,
              'context_retention')
        return response

    if case['id'] == 'olympia_registry':
        claims = card['clinical_intelligence']['claims']
        count = next(c for c in claims if c['kind'] == 'safety_counts'
                     and c['value'].get('events') == 79 and c['value'].get('total') == 911)
        inputs = dict(input_claim_ids=[count['id']], parameters=dict(ci_level=.95))
        response = dispatch('biostatistics', 'clinical.binary_single', inputs,
                            label='source_bound_safety')
        calc = (response['result'] or {}).get('calculation') or {}
        value = (calc.get('result', {}).get('estimates', {}).get('proportion') or {}).get('value')
        check(checks, 'agent_exact_safety_proportion', response['ok'] and value is not None
              and abs(value-float(Fraction(79, 911))) < 1e-14,
              'calculation_correctness', value, float(Fraction(79, 911)))
        interval = (calc.get('result', {}).get('estimates', {}).get('proportion') or {}).get('ci', [])
        oracle_ci = wilson_oracle(79, 911)
        check(checks, 'agent_independent_wilson_interval', len(interval) == 2
              and all(abs(x-y) < 1e-13 for x, y in zip(interval, oracle_ci)),
              'calculation_correctness', interval, oracle_ci)
        check(checks, 'clinical_calculator_actually_invoked', response['receipt']['invoked'] is True,
              'execution_provenance', response['receipt']['status'], 'invoked')
        check(checks, 'clinical_calculation_retained_in_dossier', any(c['id'] == calc.get('id')
              for c in card['clinical_intelligence']['calculations'])
              and card['unified_decision']['clinical']['contract_valid'] is True,
              'decision_transfer')
        hr = next(c for c in claims if c['kind'] == 'contrast'
                  and str(c['value'].get('estimate')) == '0.581')
        ratio = dispatch('biostatistics', 'clinical.published_ratio',
                         dict(input_claim_ids=[hr['id']], parameters=dict(metric='HR', ci_level=.995, ci_method='reported')),
                         label='reported_ratio')
        calc = (ratio['result'] or {}).get('calculation') or {}
        reported = ((calc.get('result') or {}).get('estimates') or {}).get('ratio') or {}
        check(checks, 'agent_preserves_reported_99_5_ci', ratio['ok']
              and reported.get('ci_level') == .995 and reported.get('value') == .581
              and reported.get('ci') == [.409, .816]
              and calc.get('result', {}).get('status') == 'calculated', 'context_retention')
        check(checks, 'unknown_ratio_ci_construction_not_reconstructed',
              calc.get('result', {}).get('standard_error') is None, 'unsupported_conclusion_guards')
        replay = dispatch('biostatistics', 'clinical.binary_single', inputs,
                          label='existing_calculation_replay')
        check(checks, 'retained_result_not_new_invocation', replay['ok']
              and replay['receipt']['invoked'] is False
              and replay['receipt']['status'] in {'cached', 'retained'}, 'execution_provenance')
    elif case['id'] == 'tdxd_primary_publication':
        claims = card['clinical_intelligence']['claims']
        counts = [next(c for c in claims if c['kind'] == 'endpoint_proportion'
                       and c['value'].get('outcome_id') == 'db03_orr'
                       and c['value'].get('arm') == arm) for arm in ['tdxd', 'tdm1']]
        response = dispatch('biostatistics', 'clinical.binary_comparison',
            dict(input_claim_ids=[c['id'] for c in counts], parameters=dict(event_type='benefit',
                 comparison=deepcopy(counts[0]['value']['comparison']), allow_descriptive=True, ci_level=.95)),
            label='published_orr_comparison')
        calc = (response['result'] or {}).get('calculation') or {}
        estimates = (calc.get('result') or {}).get('estimates') or {}
        value = (estimates.get('risk_difference') or {}).get('value')
        exact = float(Fraction(206, 261)-Fraction(97, 263))
        check(checks, 'agent_exact_orr_difference', response['ok'] and value is not None
              and abs(value-exact) < 1e-14, 'calculation_correctness', value, exact)
        check(checks, 'agent_no_nnt_without_common_horizon', bool(estimates)
              and (estimates.get('number_needed') or {}).get('value') is None,
              'unsupported_conclusion_guards')
        check(checks, 'agent_comparison_invoked_and_projected', response['receipt']['invoked'] is True
              and card['unified_decision']['clinical']['contract_valid'] is True
              and any(c['id'] == calc.get('id') for c in card['clinical_intelligence']['calculations']),
              'decision_transfer')
    elif case['id'] == 'til_no_registry_results':
        response = dispatch('biostatistics', 'clinical.binary_single',
                            dict(input_claim_ids=['nonexistent_observed_events'], parameters=dict(ci_level=.95)),
                            label='absent_observation')
        check(checks, 'missing_registry_results_cannot_be_calculated', response['ok'] is False
              and response['result'] is None, 'unsupported_conclusion_guards')
        check(checks, 'no_synthetic_observation_admitted', not card['clinical_intelligence']['claims']
              and not any(c.get('status') == 'calculated' for c in card['clinical_intelligence']['calculations']),
              'context_retention')
    elif case['id'] == 'spark_actual_termination':
        response = dispatch('clinical', 'dossier.clinical_audit', {}, label='termination_review')
        check(checks, 'negative_trial_still_blocks_action', response['receipt']['invoked'] is True
              and card['triage']['bucket'] == 'hold' and card['context']['stopped'] is True,
              'decision_transfer')
    else:
        basis = dict(status='assumption', owner='economics',
                     reason='Label dose/pack facts are source-pinned; course duration, adherence and body weight are explicit conditional inputs. No price, patient market or observed commercial cash flow is supplied.')
        response = dispatch('economics', 'commercial.course_consumption',
                            dict(spec=course_spec(case)), basis, label='label_quantity')
        course = response['result'] or {}
        expected = case['expected'].get('scenario_whole_packs', case['expected'].get('scenario_whole_vials'))
        check(checks, 'agent_exact_physical_pack_count', response['ok'] and course.get('packs') is not None
              and Fraction(course['packs']) == expected, 'calculation_correctness', course.get('packs'), expected)
        check(checks, 'agent_quantity_is_not_money', response['ok'] and course.get('cost_rub') is None
              and course.get('status') == 'conditional', 'unsupported_conclusion_guards')
        check(checks, 'economic_tool_result_saved', response['receipt']['invoked'] is True
              and any(r.get('tool') == 'commercial.course_consumption' and r.get('ok') is True
                      and (r.get('result') or {}).get('packs') == course.get('packs')
                      for r in card.get('scientific_tool_results', [])), 'execution_provenance')
        template = commercial_bridge.template_for_card(card, as_of=original_binding['as_of'])
        response = dispatch('economics', 'commercial.evaluate', dict(case=template),
                            label='unknown_finance_evaluation')
        check(checks, 'agent_cannot_invent_cashflow', response['ok']
              and card['commercial']['finance']['npv_rub'] is None
              and card['policy']['commercial_decision']['case_hash'] == card['commercial']['case_hash'],
              'decision_transfer')
        check(checks, 'conditional_quantity_does_not_close_economics',
              next(t for t in card['agent_research']['tasks']
                   if t['kind'] == 'scientific_question' and t['agent_id'] == 'economics')['status'] == 'blocked',
              'unsupported_conclusion_guards')
        if case['id'] == 'olaparib_label_quantity':
            denied = dispatch('economics', 'clinical.binary_single',
                              dict(input_claim_ids=['foreign_claim'], parameters={}),
                              label='wrong_specialist', allowed=False)
            check(checks, 'unauthorized_tool_did_not_execute', denied['ok'] is False
                  and denied['receipt']['invoked'] is False, 'execution_provenance')
            task = scientific_task(card, 'economics')
            foreign = dict(schema=agent_research.REQUEST, task_id=task['id'], agent_id='economics',
                           tool_id='commercial.course_consumption', binding=dict(original_binding, asset='another-dossier'),
                           inputs=dict(spec=course_spec(case)), basis=basis)
            rejected = rec.call('agent_research.invoke', agent_research.invoke, card, foreign)
            card = rejected['card']
            attempts.append(dict(label='foreign_dossier_binding', expected_permission=False,
                                 receipt=deepcopy(rejected['receipt']), ok=rejected['ok'], result_summary=None))
            check(checks, 'cross_dossier_request_rejected', rejected['ok'] is False
                  and rejected['receipt']['invoked'] is False
                  and rejected['receipt']['permission_granted'] is False, 'context_retention')

    ledger = card['agent_research']
    roots = [t for t in ledger['tasks'] if t['kind'] == 'scientific_question']
    expected_domains = {'clinical', 'biostatistics', 'molecular_pharmacology', 'literature', 'normalization',
                        'regulatory', 'patents', 'manufacturing', 'economics', 'forecasting', 'strategy', 'evidence_integrity'}
    check(checks, 'twelve_subject_specialists_have_obligations', {t['agent_id'] for t in roots} == expected_domains
          and all(t['mandatory'] for t in roots), 'obligation_control')
    open_tasks = [t for t in ledger['tasks'] if t.get('mandatory')
                  and t['status'] not in {'completed', 'completed_conditional'}]
    check(checks, 'all_open_obligations_replanned', bool(open_tasks)
          and {t['id'] for t in open_tasks} == {q['task_id'] for q in ledger['replanning']['queue']},
          'obligation_control')
    check(checks, 'open_questions_block_completion', ledger['completion']['scientifically_complete'] is False
          and ledger['completion']['open_required'] == len(open_tasks)
          and card['unified_decision']['agent_completion']['scientifically_complete'] is False
          and card['policy']['implementation']['allowed'] is False, 'unsupported_conclusion_guards')
    check(checks, 'no_simulated_llm_or_source_actions', all(s['model_calls'] == 0 and s['external_requests'] == 0
          for s in ledger['sessions']) and ledger['replanning']['source_acquisition_executed'] is False,
          'execution_provenance')
    check(checks, 'original_evidence_and_scope_preserved', science_runtime.request_binding(card) == original_binding
          and digest((card.get('clinical_intelligence') or {}).get('claims', [])) == original_claims,
          'context_retention')
    check(checks, 'domain_results_reach_completion_policy', bool(ledger['influence'])
          and card['policy']['agent_obligations']['ledger_sha256'] == ledger['ledger_sha256']
          and card['unified_decision']['agent_research_sha256'] == ledger['ledger_sha256'], 'decision_transfer')
    check(checks, 'actual_attempts_present_in_ledger', all(any(c['id'] == a['receipt']['id'] for c in ledger['calls'])
          for a in attempts), 'execution_provenance')
    check(checks, 'ledger_keeps_coverage_separate_from_quality', ledger['metrics']['model_quality_measured'] is False
          and ledger['metrics']['calculation_accuracy'] is None, 'unsupported_conclusion_guards')
    if case['domain'].startswith('economics'):
        check(checks, 'economic_result_survives_later_finalizers',
              any(r.get('tool') == 'commercial.course_consumption' and r.get('ok') is True
                  and (r.get('result') or {}).get('cost_rub') is None
                  for r in card.get('scientific_tool_results', [])), 'execution_provenance')
    result.update(card=card, agent_attempts=attempts, calls=result['calls']+rec.calls,
                  obligation_metrics=deepcopy(ledger['metrics']))
    return result


def summarize(results):
    checks = [x for r in results for x in r['checks']]
    categories = sorted({x['category'] for x in checks})
    metrics = {k: dict(passed=sum(x['passed'] for x in checks if x['category'] == k),
                       denominator=sum(x['category'] == k for x in checks)) for k in categories}
    guards = metrics.get('unsupported_conclusion_guards', {})
    attempts = [a for r in results for a in r.get('agent_attempts', [])]
    return dict(cases=len(results), checks=len(checks), passed=sum(x['passed'] for x in checks),
                failed=sum(not x['passed'] for x in checks), metrics=metrics,
                unsupported_structured_conclusions=guards.get('denominator', 0)-guards.get('passed', 0),
                actual_native_calls=sum(len(r['calls']) for r in results),
                agent_dispatch_attempts=len(attempts),
                agent_dispatch_actual_invocations=sum(a['receipt']['invoked'] is True for a in attempts),
                successful_backend_invocations=sum(a['ok'] and a['receipt']['invoked'] is True
                    and not a['receipt']['tool_id'].startswith('dossier.') for a in attempts),
                numerical_results=sum(a['ok'] and a['receipt']['invoked'] is True
                    and a['receipt']['tool_id'] in {'clinical.binary_single', 'clinical.binary_comparison',
                                                   'clinical.published_ratio', 'commercial.course_consumption'} for a in attempts),
                successful_unknown_economic_reports=sum(a['ok'] and a['receipt']['tool_id'] == 'commercial.evaluate'
                    and ((a.get('result_summary') or {}).get('finance') or {}).get('npv_rub') is None for a in attempts),
                agent_dispatch_invoked_rejections=sum(not a['ok'] and a['receipt']['invoked'] is True for a in attempts),
                agent_dispatch_contract_audits=sum(a['receipt']['invoked'] is True
                    and a['receipt']['tool_id'].startswith('dossier.') for a in attempts),
                agent_dispatch_retained_or_cached=sum(a['receipt']['status'] in {'retained', 'cached'} for a in attempts),
                agent_dispatch_preexecution_rejections=sum(not a['ok'] and a['receipt']['invoked'] is False for a in attempts),
                mandatory_obligations=[dict(id=r['id'], required=r['card']['agent_research']['completion']['required_count'],
                                           open=r['card']['agent_research']['completion']['open_required']) for r in results],
                scientific_completeness_claim=False, validated_sales_forecast_claim=False,
                scope='Known-case regression, exact arithmetic and structured guards; not unseen-agent capability calibration.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--cycles-root', type=Path, default=ROOT.parents[1])
    parser.add_argument('--oracles', type=Path, default=ORACLES)
    args = parser.parse_args(argv)
    if args.data.resolve() == (ROOT/'var').resolve() or args.output.resolve() == (ROOT/'var').resolve():
        parser.error('Own RADAR_DATA and separate output required')
    args.data.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=False)
    os.environ['RADAR_DATA'] = str(args.data.resolve())
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import store
    if store.DATA.resolve() != args.data.resolve():
        raise RuntimeError('Product imported before own RADAR_DATA was set')
    data = load_oracles(args.oracles)
    results = []
    with offline_guard() as attempts:
        for case in data['cases']:
            result = exercise_agents(case, native_case(case, data['as_of'], ROOT, args.cycles_root))
            results.append(result)
            (args.output/(case['id']+'.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
            print(json.dumps(dict(case=case['id'], checks=len(result['checks']), failed=[c['name'] for c in result['checks'] if not c['passed']]), ensure_ascii=False), flush=True)
    report = dict(schema='agent-capability-real-case-acceptance/1', as_of=data['as_of'],
                  oracle_sha256=hashlib.sha256(args.oracles.read_bytes()).hexdigest(),
                  script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  summary=summarize(results), network_attempts=attempts,
                  agent_ledger_validation='actual_strict_dispatch_and_dossier_policy_projection',
                  production_modified=False, services_started=False,
                  source_locations='Primary files verified in existing public-source archives; see per-case SHA-256.',
                  cases=[dict(id=r['id'], file=r['id']+'.json', passed=all(x['passed'] for x in r['checks'])) for r in results])
    (args.output/'results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print(json.dumps(report['summary'], ensure_ascii=False))
    return int(bool(report['summary']['failed'] or attempts))


if __name__ == '__main__':
    raise SystemExit(main())
