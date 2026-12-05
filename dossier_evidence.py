"""Source-scoped observations for the question-to-dossier workflow.

A registry result is descriptive. It cannot satisfy a claim of clinical benefit
or of commercial feasibility. The record URL, table locator and source version
remain together when the observation is passed to the decision or export.
"""
from datetime import date

import clinical_arm_scope as arm
from quality_check import digest


SCHEMA = 'dossier-evidence/1'
# What evidence would change a decision, in language suitable for the dossier.
OBLIGATIONS = {
    'contrast': 'Сопоставить две группы первичной точки и проверить оценку с интервалом для этого вмешательства.',
    'benefit': 'Проверить направление и клинически значимую величину эффекта для данной когорты по плану анализа.',
    'safety_counts': 'Найти число участников с серьёзными нежелательными явлениями и знаменатель той же группы.',
    'benefit_risk': 'Оценить пользу и риски с учётом событий, срока наблюдения и применимости к этой когорте.',
    'ru_alternative': 'Найти российскую рекомендацию или инструкцию с подходящей линией терапии и условиями назначения.',
    'access': 'Проверить доступ и источник оплаты в РФ для данной линии и группы пациентов.',
    'rights': 'Подтвердить правообладателя и доступность прав в РФ на указанные форму, показание и способ использования.',
    'site': 'Подтвердить площадку, технологию и доступную мощность для конкретной формы выпуска.',
    'forecast': 'Проверить численность подходящей российской когорты, доступ, объём и чистую цену.',
    'regulatory_path': 'Документировать российский регуляторный путь для продукта и показания.',
    'novelty': 'Сверить новые молекулы и новые показания с датированными решениями регуляторов.',
}

ROUTE_GATES = {
    'comparative_review': ('contrast',),
    'market_access': ('ru_alternative', 'access'),
    'option': ('benefit', 'rights'),
    'own_development': ('benefit', 'benefit_risk', 'rights', 'site', 'forecast'),
    'co_development': ('benefit', 'benefit_risk', 'rights', 'site', 'forecast'),
    'license_import': ('benefit_risk', 'rights', 'regulatory_path', 'access', 'forecast'),
    'license_local_manufacture': ('benefit_risk', 'rights', 'regulatory_path', 'site', 'access', 'forecast'),
    'contract_manufacture': ('rights', 'regulatory_path', 'site', 'forecast'),
}


def dated(value, cutoff):
    try:
        return date.fromisoformat(value) <= date.fromisoformat(cutoff)
    except (TypeError, ValueError):
        return False


def build(subject, clinical, studies, economics, focus, as_of):
    claims = []
    scopes = []
    for c in clinical:
        nct = c['nct']
        study = studies.get(nct, {})
        version = study.get('updated')
        binding = c.get('arm_scope') or {}
        indications = study.get('conditions') or []
        cohort = study.get('cohort') or {}
        scopes.append(dict(nct=nct, indications=indications, cohort=cohort,
                           role=c.get('role'), phase=c.get('phase'), status=c.get('status_trial'),
                           why_stopped=c.get('why_stopped') or study.get('why_stopped'),
                           source_version=version))
        identity = subject.get('identity_evidence') or {}
        names = {arm.label(subject['name'])}
        if dated(identity.get('available_by'), as_of):
            names.update(arm.label(v) for v in identity.get('aliases', []))
        target = c.get('target_name') or subject['name']
        if (arm.label(target) not in names or binding.get('schema') != arm.SCHEMA or
                binding.get('status') != 'matched' or c.get('role') != 'EXPERIMENTAL' or
                study.get('nct') != nct or c.get('conditions', indications) != indications or
                c.get('cohort', cohort) != cohort or not dated(version, as_of) or
                not dated(study.get('results_date'), as_of)):
            continue
        source_scope, primary, adverse = arm.project(study, target)
        if binding != source_scope or c.get('primary') != primary or c.get('safety') != adverse:
            continue
        url = study.get('url')
        if url != 'https://clinicaltrials.gov/study/' + nct:
            continue
        normalized_hash = digest(study)
        def add(kind, path, value, scope):
            if not isinstance(path, str) or not path.startswith('resultsSection.'):
                return
            row = dict(kind=kind, status='observed', scope=scope, study=nct,
                       population=indications, value=value, source=dict(url=url+'?tab=results',
                       date=study['results_date'], version=version, normalized_sha256=normalized_hash, source_sha256=study.get('source_sha256'), locator=path), method=arm.SCHEMA)
            claims.append(dict(row, id=digest([subject['key'], row])))
        for endpoint in primary:
            if endpoint.get('reporting') != 'POSTED':
                continue
            mapping = arm.group_arms(endpoint.get('groups') or {}, binding, endpoint.get('group_descriptions'))
            for field, scope in (('analyses','candidate'), ('regimen_analyses','regimen')):
                for analysis in endpoint.get(field, []):
                    arms = analysis.get('binding') or {}
                    checked = arm.binding(analysis.get('groupIds'), mapping)
                    if (not checked or checked['scope'] != ('product' if scope=='candidate' else 'regimen')
                            or any(arms.get(k) != v for k,v in checked.items())):
                        continue
                    add('contrast', arms.get('source_path'), {
                        'endpoint': endpoint.get('title'), 'timeframe': endpoint.get('timeframe'),
                        'unit': endpoint.get('unit'), 'measure': analysis.get('paramType'),
                        'estimate': analysis.get('paramValue'), 'ci_low': analysis.get('ciLowerLimit'),
                        'ci_high': analysis.get('ciUpperLimit'), 'ci_pct': analysis.get('ciPctValue'),
                        'candidate_arm': arms.get('candidate_arm'), 'other_arm': arms.get('other_arm'),
                        'candidate_group_id': arms['candidate_group_id'], 'other_group_id': arms['other_group_id'],
                        'groups': [dict(id=gid, label=mapping[gid]['name'], members=mapping[gid]['members'],
                                        description=mapping[gid].get('description'),
                                        result_description=(endpoint.get('group_descriptions') or {}).get(gid)
                                            or mapping[gid].get('result_description'))
                                   for gid in (arms['candidate_group_id'], arms['other_group_id'])],
                        'group_ids_in_source_order': analysis.get('groupIds'), 'benefit': None,
                        'interval_valid': arm.has_interval(analysis),
                    }, scope)
        for key, scope in (('groups','candidate'), ('regimen_groups','regimen'), ('reference_groups','comparator')):
            for group in adverse.get(key, []):
                cases, at_risk = group.get('seriousNumAffected'), group.get('seriousNumAtRisk')
                if type(cases) is int and type(at_risk) is int and 0 <= cases <= at_risk and at_risk > 0:
                    add('safety_counts', group.get('source_path'), dict(group=group.get('id'),
                        arm=group.get('protocol_arm'), affected=cases, at_risk=at_risk,
                        unit='participants', timeframe=c['safety'].get('timeframe')), scope)

    for case in economics.get('indication_cases', []):
        nct = case['trial_id']
        if nct not in studies or case.get('jurisdiction') != 'RU' or case.get('as_of') != as_of:
            continue
        sources = {v['id']:v for v in case.get('sources',[]) if dated(v.get('date'), as_of)
                   and dated(v.get('public_by', v.get('date')), as_of) and v.get('locator') and str(v.get('url','')).startswith('https://')}
        for row in case.get('ru_alternatives', []):
            ids = row.get('source_ids') or []
            if not ids or not all(i in sources for i in ids):
                continue
            refs = [sources[i] for i in ids]
            claim = dict(kind='ru_alternative', status='documented_option', scope='indication',
                         study=nct, population=case['cohort'], value=row, source=refs[0], sources=refs)
            claims.append(dict(claim, id=digest([subject['key'], claim])))
    return dict(schema=SCHEMA, asset=subject['key'], name=subject['name'], as_of=as_of, focus=focus,
                studies=scopes, claims=claims)


def gates(evidence):
    focus = evidence.get('focus')
    claims = [c for c in evidence.get('claims', []) if c.get('study') == focus]
    supported = {k: [] for k in OBLIGATIONS}
    for claim in claims:
        kind, scope, value = claim['kind'], claim['scope'], claim['value']
        if kind == 'contrast' and scope == 'candidate':
            if value.get('interval_valid') is True:
                supported[kind].append(claim['id'])
        elif (kind, scope) in {('ru_alternative','indication'), ('safety_counts','candidate')}:
            supported[kind].append(claim['id'])
    return {key:dict(status='documented' if refs else 'unknown', claim_ids=refs, next_test=OBLIGATIONS[key])
            for key,refs in supported.items()}
