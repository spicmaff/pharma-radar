"""Describe the scientific question carried by an already validated clinical input.

This is a deterministic, read-only view.  A field present in the input is not a
complete estimand, an independent extraction review, or evidence of causality.
The caller must validate the clinical contract before displaying this sidecar.
No database, model, network, or statistical calculation is invoked here.
"""
from collections import Counter
from copy import deepcopy
import hashlib
import json

SCHEMA = 'clinical-effect-context/1'
CLINICAL_KINDS = frozenset({
    'endpoint_proportion', 'safety_counts', 'contrast', 'published_endpoint',
    'survival_event_accounting', 'individual_time_to_event',
    'individual_competing_risks', 'study_effect_estimate', 'network_contrast',
})
UNKNOWN_TEXT = frozenset({
    '', 'unknown', 'not_verified', 'unverified', 'not_reported', 'not reported',
    'not_established', 'not established', 'not_available', 'not available',
    'не установлено', 'неизвестно',
})
SOURCE_KEYS = ('url', 'date', 'public_by', 'version', 'locator',
               'source_sha256', 'normalized_sha256')
DIMENSION_LABELS = {
    'population': 'Популяция в структурированном входе',
    'analysis_set': 'Популяция анализа',
    'treatment': 'Лечение или наблюдаемая группа',
    'comparator': 'Группа сравнения',
    'endpoint': 'Определение исхода',
    'summary_measure': 'Сообщённая мера результата',
    'time_origin': 'Начало отсчёта времени',
    'timeframe': 'Сообщённое окно оценки',
    'landmark_timepoint': 'Временная точка, месяцы',
    'intercurrent_strategy': 'Учёт событий после начала лечения',
    'estimand': 'Явно описанный оцениваемый эффект',
    'ratio_orientation': 'Направление сравнения',
    'endpoint_assessor': 'Оценщик конкретного исхода',
}
RESEARCH_QUESTIONS = {
    'estimand': 'Получить описание целевого эффекта из протокола или SAP для этого исхода.',
    'intercurrent_strategy': 'Уточнить учёт прекращения лечения, смены терапии и других релевантных событий в протоколе или SAP.',
    'time_origin': 'Уточнить начало отсчёта времени отдельно от даты среза и длительности наблюдения.',
    'ratio_orientation': 'Проверить числитель и референтную группу отношения по тексту первоисточника.',
    'analysis_set': 'Уточнить популяцию анализа и соответствие знаменателя данному исходу.',
}


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _known(value):
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, str):
        return value.strip().casefold() not in UNKNOWN_TEXT
    if isinstance(value, (list, dict, tuple)):
        return bool(value)
    return True


def _field(label, alternatives, *, note=None):
    """Keep actual values and their paths; a null/sentinel remains unknown."""
    supplied = [(path, value) for path, value, present in alternatives if present]
    chosen = next(((p, v) for p, v in supplied if _known(v)), supplied[0] if supplied else (None, None))
    path, value = chosen
    result = dict(label=label, value=deepcopy(value),
                  status='reported_input' if _known(value) else 'unknown',
                  input_paths=[path] if path is not None else [])
    if result['status'] == 'unknown':
        result['note'] = 'Нет в структурированном входе; содержание публикации этим не оценено.'
    if note:
        result['note'] = note if result['status'] != 'unknown' else result['note'] + ' ' + note
    return result


def _context_for_study(contract, study, known_studies):
    """Study-wide context is not silently assigned to each individual outcome."""
    assessments = contract.get('assessments') or {}
    if not isinstance(assessments, dict):
        return {}
    context = {}
    cohort = assessments.get('cohort') or {}
    # Curated case assessments describe one trial.  Anchor that association to
    # actual claims; never borrow a global assessor across a multi-study card.
    if known_studies == {study} and isinstance(cohort, dict):
        for name in ('endpoint_assessor', 'line_of_therapy', 'biomarker', 'cohort_limitations'):
            if name in cohort and _known(cohort[name]):
                context[name] = dict(value=deepcopy(cohort[name]), status='study_context',
                                     input_paths=['/assessments/cohort/' + name],
                                     note='Контекст исследования; применимость к конкретному исходу не подтверждена.')
    return context


def build_effect_context(contract):
    """Return a descriptive sidecar bound to the exact input contract.

    Validation remains the responsibility of clinical_intelligence.  The sidecar
    deliberately has no valid/ready/grade/utility field and authorizes no method.
    """
    if not isinstance(contract, dict) or contract.get('schema') != 'clinical-intelligence/1':
        raise ValueError('A clinical-intelligence/1 contract is required')
    if not all(isinstance(contract.get(k), str) and contract[k].strip()
               for k in ('asset', 'as_of', 'contract_hash')):
        raise ValueError('The contract must have asset, as_of and contract_hash')
    claims = contract.get('claims')
    if not isinstance(claims, list) or any(not isinstance(c, dict) for c in claims):
        raise ValueError('The contract must contain a claim list')
    ids = [c.get('id') for c in claims]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Unique claim identities are required')
    calculations = contract.get('calculations') or []
    if not isinstance(calculations, list):
        raise ValueError('Calculations must be a list')
    # Also rejects non-finite or non-JSON input without invoking an application.
    input_fingerprint = _digest(dict(asset=contract['asset'], as_of=contract['as_of'],
                                    claims=claims, assessments=contract.get('assessments'),
                                    calculations=calculations))
    links = {i: [] for i in ids}
    for calculation in calculations:
        if not isinstance(calculation, dict):
            raise ValueError('Malformed calculation')
        for claim_id in calculation.get('input_claim_ids') or []:
            if claim_id in links:
                links[claim_id].append(calculation.get('id'))

    known_studies = {c.get('study') for c in claims if isinstance(c.get('study'), str) and _known(c['study'])}
    entries, skipped = [], Counter()
    for index, claim in enumerate(claims):
        if claim.get('kind') not in CLINICAL_KINDS:
            skipped['non_clinical_claim'] += 1
            continue
        if claim.get('status') != 'published_fact' or claim.get('validated') is not True:
            skipped['not_admitted_source_claim'] += 1
            continue
        values = claim.get('value')
        if not isinstance(values, dict):
            raise ValueError('Clinical claim values must be an object')
        source = claim.get('source') or {}
        if not isinstance(source, dict):
            raise ValueError('Claim source must be an object')
        prefix = '/claims/' + str(index)
        def value_field(name, *keys, note=None):
            return _field(DIMENSION_LABELS[name],
                          [(prefix + '/value/' + k, values.get(k), k in values) for k in keys],
                          note=note)
        dimensions = {
            'population': _field(DIMENSION_LABELS['population'],
                                 [(prefix + '/population', claim.get('population'), 'population' in claim)],
                                 note='Наличие текста или списка заболеваний не подтверждает полноту критериев включения.'),
            'analysis_set': value_field('analysis_set', 'analysis_set'),
            'treatment': value_field('treatment', 'candidate_arm', 'arm', 'arm_id', 'treatment'),
            'endpoint': value_field('endpoint', 'endpoint'),
            'summary_measure': value_field('summary_measure', 'measure', 'statistic', 'metric'),
            'time_origin': value_field('time_origin', 'time_origin'),
            'timeframe': value_field('timeframe', 'timeframe', 'assessment_window',
                                    note='Длительность, календарная дата среза и начало отсчёта не взаимозаменяемы.'),
            'intercurrent_strategy': value_field('intercurrent_strategy', 'intercurrent_strategy'),
            'estimand': value_field('estimand', 'estimand'),
            'endpoint_assessor': value_field('endpoint_assessor', 'endpoint_assessor', 'assessor'),
        }
        if 'timepoint_months' in values:
            dimensions['landmark_timepoint'] = value_field('landmark_timepoint', 'timepoint_months')
            dimensions['landmark_timepoint']['unit'] = 'months'
        if claim['kind'] in {'contrast', 'network_contrast', 'study_effect_estimate'}:
            dimensions['comparator'] = value_field('comparator', 'other_arm', 'comparator')
            dimensions['ratio_orientation'] = value_field('ratio_orientation', 'orientation')
        if claim['kind'] in {'endpoint_proportion', 'safety_counts'} and dimensions['summary_measure']['status'] == 'unknown':
            # This describes the normalized count structure, not a fully specified
            # published estimand.  It supplies no follow-up or causal assumptions.
            dimensions['summary_measure'] = dict(
                label=DIMENSION_LABELS['summary_measure'], value='participant_proportion',
                status='structural_summary',
                input_paths=[prefix + '/kind', prefix + '/value/events', prefix + '/value/total'],
                note='Тип нормализованного наблюдения; это не описание полного estimand.')
        elif claim['kind'] == 'survival_event_accounting' and dimensions['summary_measure']['status'] == 'unknown':
            dimensions['summary_measure'] = dict(
                label=DIMENSION_LABELS['summary_measure'], value='censored_event_accounting',
                status='structural_summary', input_paths=[prefix + '/kind'],
                note='Учёт событий при цензурировании; не бинарная вероятность события.')

        flags = []
        if claim.get('scope') == 'regimen':
            flags.append('whole_regimen_not_individual_component')
        if dimensions['intercurrent_strategy']['status'] == 'unknown':
            flags.append('intercurrent_strategy_not_available_in_input')
        if dimensions['time_origin']['status'] == 'unknown':
            flags.append('time_origin_not_available_in_input')
        if dimensions.get('ratio_orientation', {}).get('status') == 'unknown':
            flags.append('ratio_direction_not_verified_from_input')
        comparison = values.get('comparison')
        if isinstance(comparison, dict) and comparison.get('estimand_aligned') is True:
            flags.append('alignment_flag_is_not_estimand_description')
        if isinstance(values.get('timeframe'), str):
            text = values['timeframe'].strip()
            if len(text) == 10 and text[4:5] == '-' and text[7:8] == '-':
                flags.append('calendar_date_is_not_followup_horizon')
        entries.append(dict(
            claim_id=claim['id'], study=claim.get('study'), kind=claim['kind'],
            attribution_scope=claim.get('scope'),
            source={k: deepcopy(source[k]) for k in SOURCE_KEYS if k in source},
            dimensions=dimensions,
            missing_dimensions=[k for k, v in dimensions.items() if v['status'] == 'unknown'],
            interpretation_flags=flags,
            study_context=_context_for_study(contract, claim.get('study'), known_studies),
            related_calculation_ids=list(dict.fromkeys(i for i in links[claim['id']] if isinstance(i, str))),
        ))

    missing = Counter(k for entry in entries for k in entry['missing_dimensions'])
    studies = sorted({str(e['study']) for e in entries if _known(e['study'])})
    questions = []
    for dimension, question in RESEARCH_QUESTIONS.items():
        relevant = [e['claim_id'] for e in entries if dimension in e['missing_dimensions']]
        if relevant:
            questions.append(dict(dimension=dimension, question=question, claim_ids=relevant,
                                  automatically_execute=False, describes_structured_input_gap_only=True))
    return dict(
        schema=SCHEMA, asset=contract['asset'], as_of=contract['as_of'],
        input_contract_hash=contract['contract_hash'], input_fingerprint=input_fingerprint,
        entries=entries, research_questions=questions,
        summary=dict(claim_count=len(entries), distinct_reported_study_ids=len(studies),
                     study_ids=studies, unknown_study_claims=sum(not _known(e['study']) for e in entries),
                     missing_dimensions=dict(sorted(missing.items())), skipped_claims=dict(skipped),
                     count_interpretation='Число записей и идентификаторов не устанавливает число независимых доказательств.'),
        interpretation='Описательная проекция уже проверенного входа. reported_input означает наличие поля, а не научную валидацию.',
        scientific_certainty_assessed=False, pooling_authorized=False,
        causal_effect_authorized=False, strategy_scores_changed=False,
        source_validation='required_from_caller; this view does not authenticate publications',
    )
