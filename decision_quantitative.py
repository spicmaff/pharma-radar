"""Full dossier calculations in native units, using only the frozen registry and economic evidence."""
from collections import defaultdict
import math

from decision_econ import conditional_analysis
from decision_metric_coverage import study_observations
from dossier_evidence import SCHEMA, dated
from quality_history import _wilson


VERSION = 'candidate-quantitative/1'
CI_METHOD = 'https://pubmed.ncbi.nlm.nih.gov/9595617/'
ZERO_METHOD = 'https://pubmed.ncbi.nlm.nih.gov/9287891/'
RISK_NOTE = ('Доля участников хотя бы с одним серьёзным нежелательным явлением за период реестра. '
             'Индивидуальные сроки экспозиции, цензурирование и причинная связь не оценивались.')
GAPS = {
    'no_in_scope_protocol':'Для нужного показания и роли препарата требуется проверяемая запись протокола.',
    'primary_results_missing':'Опубликованные численные результаты первичного исхода в допустимой когорте не извлечены.',
    'candidate_safety_missing':'Не известны одновременно число участников с серьёзным событием и знаменатель группы препарата.',
    'safety_comparison_unavailable':'Для разности долей нужны две независимые группы одного рандомизированного параллельного исследования, соответствующие числители, знаменатели и общий период.',
    'cohort_market_inputs_missing':'Для прогноза выручки РФ требуются подтверждённая когорта, доступ, объём и чистая цена в одной популяции и периоде.',
    'cohort_funding_missing':'Для денежного прогноза требуются данные об оплате для той же когорты РФ.',
}


def _protocol_record(study, scope, cutoff):
    nct = study.get('nct')
    if (not nct or study.get('url') != 'https://clinicaltrials.gov/study/'+nct or study.get('error')
            or study.get('protocol_integrity') or scope == 'protocol_verification' or not dated(study.get('updated'), cutoff)):
        return None
    source = dict(url=study['url'], version=study['updated'], source_sha256=study.get('source_sha256'),
                  locator='protocolSection')
    size, size_type = study.get('enrollment'), study.get('enrollment_type')
    if type(size) is not int or size < 0 or size_type not in ('ACTUAL','ESTIMATED','ANTICIPATED'):
        size = size_type = None
    def milestone(key):
        point = study.get(key) or {}
        if point.get('version') != study['updated'] or point.get('type') not in ('ACTUAL','ESTIMATED'):
            return None
        return dict(point, source=dict(source, locator=point['locator']))
    return dict(nct=nct,status=study.get('status') or None,scope=scope,conditions=study.get('conditions') or [],
                design=study.get('design') or None, enrollment=size,enrollment_type=size_type,
                enrollment_source=dict(source,locator='protocolSection.designModule.enrollmentInfo'),
                enrollment_scope='whole_protocol',primary_completion=milestone('primary_completion'),
                study_completion=milestone('study_completion'),source=source,
                planned_primary=len(study['planned_primary']) if study.get('planned_primary') else None,
                posted_primary=sum(o.get('reporting')=='POSTED' for o in study.get('primary',[])),
                posted_by=study.get('results_date') or None)


def _risks(claims):
    result = []
    for c in claims:
        if c['kind'] != 'safety_counts':
            continue
        v = c['value']
        lo, hi = _wilson(v['affected'],v['at_risk'])
        result.append(dict(study=c['study'],arm=v['arm'],scope=c['scope'],population=c['population'],
                           affected=v['affected'],at_risk=v['at_risk'],percent=v['percent'],ci95=[100*lo,100*hi],
                           unit='%', method='Wilson, 95%, двусторонний',method_url=CI_METHOD,source=c['source'],
                           claim_id=c['id'],timeframe=v['timeframe'],limitation=RISK_NOTE))
    return result


def _differences(study, claims, risks):
    if (study.get('design') != 'PARALLEL' or study.get('allocation') != 'RANDOMIZED' or
            study.get('protocol_integrity') or not study.get('source_sha256')):
        return []
    pairs = {(v['value']['candidate_arm'],v['value']['other_arm']) for v in claims
             if v['kind']=='contrast' and v['scope']=='candidate'}
    arms = defaultdict(list)
    for r in risks:
        if r['scope'] in ('candidate','comparator'):
            arms[(r['scope'],r['arm'])].append(r)
    differences = []
    for name, reference in sorted((a,b) for a,b in pairs if a and b):
        candidate = arms['candidate',name]
        comparator = arms['comparator',reference]
        if len(candidate)!=1 or len(comparator)!=1:
            continue
        a, b = candidate[0], comparator[0]
        if (not a['timeframe'] or a['timeframe'] != b['timeframe'] or a['population'] != b['population']
                or a['source'].get('source_sha256') != study['source_sha256'] or b['source'].get('source_sha256') != study['source_sha256']
                or a['source']['version'] != study.get('updated') or b['source']['version'] != study.get('updated')
                or a['source']['locator'] == b['source']['locator']):
            continue
        x,y = a['percent'],b['percent']; delta = x-y
        lo = delta-math.hypot(x-a['ci95'][0],b['ci95'][1]-y)
        hi = delta+math.hypot(a['ci95'][1]-x,y-b['ci95'][0])
        differences.append(dict(study=study['nct'],candidate_arm=name,other_arm=reference,difference_pp=delta,
                                ci95_pp=[lo,hi],unit='п.п.',timeframe=a['timeframe'],population=a['population'],
                                sources=[a['source'],b['source']],claim_ids=[a['claim_id'],b['claim_id']],
                                method='Newcombe, метод 10, двусторонний 95% ДИ',method_url=CI_METHOD,
                                limitation=RISK_NOTE+' Разность рассчитана как доля группы препарата минус доля группы сравнения.'))
    return differences


def _precision(record, study, clinical, candidate_risks):
    count = record.get('enrollment')
    arms = (clinical.get('arm_scope') or {}).get('arms') or []
    if (candidate_risks or not count or study.get('design') != 'SINGLE_GROUP' or len(arms) != 1
            or arms[0].get('attribution') != 'product' or clinical.get('role') != 'EXPERIMENTAL'
            or clinical.get('cohort_status') not in (None,'in_scope') or
            study.get('status') in ('WITHDRAWN','SUSPENDED','TERMINATED')):
        return None
    upper = 100 * -math.expm1(math.log(.05)/count)
    return dict(study=record['nct'],label='Точность одногруппового исследования при гипотезе нулевых событий',
                assumed_evaluable=count,assumed_events=0,observed_events=None,upper95_percent=upper,
                denominator_basis=record['enrollment_type'],status='conditional_design',
                assumptions=['Все указанные участники одной экспериментальной группы полностью наблюдались в общем периоде.',
                             'У каждого участника в сценарии отсутствовало событие. Фактический результат неизвестен.'],
                formula='100 × (1 − 0,05^(1/n))',method='Точная односторонняя биномиальная верхняя граница 95%',
                method_url=ZERO_METHOD,source=record['enrollment_source'])


def _revisit(triage, protocols, cutoff):
    base = triage.get('change_if') or 'Получить датированный новый документ для той же популяции, продукта и исхода.'
    selected = None
    milestones = []
    for p in protocols:
        for field in ('primary_completion','study_completion'):
            point = p[field]
            if not point or point['type']!='ESTIMATED':
                continue
            # A month without a day is retained at the reporting precision.
            if point['date'] < cutoff[:len(point['date'])]:
                continue
            milestones.append(dict(point,study=p['nct'],kind=field,scope=p['scope']))
    if milestones:
        selected = min(milestones, key=lambda x:(x['scope']!='in_scope',x['date'],x['kind']!='primary_completion',x['study']))
    return dict(text=base,milestone=selected,meaning='Срок отражает план завершения сбора данных в протоколе. Срок публикации результатов неизвестен.')


def analyze(card, studies=None):
    """No extra retrieval. Cohort admission and identity gates also govern the numerical analysis."""
    studies = studies or {}
    evidence = card.get('evidence') or {}
    cutoff = evidence.get('as_of') or (card.get('research_scope') or {}).get('query',{}).get('end')
    if evidence.get('schema')!=SCHEMA or evidence.get('asset')!=card.get('key'):
        evidence = {}
    recorded = {s['nct'] for s in evidence.get('studies',[]) if s.get('nct')}
    research = card.get('research_scope') or {}
    statuses = research.get('cohort_status') or {}
    claims = defaultdict(list)
    for c in evidence.get('claims',[]):
        claims[c.get('study')].append(c)
    protocols, risks, differences, precision, effects = [], [], [], [], []
    admitted = set()
    for c in card.get('clinical',[]):
        n = c.get('nct')
        s = studies.get(n) or {}
        status = statuses.get(n) or c.get('cohort_status') or ('in_scope' if n in recorded else 'unverified')
        protocol = _protocol_record(s,status,cutoff)
        if not protocol:
            continue
        protocols.append(protocol)
        if n not in recorded or status != 'in_scope':
            continue
        admitted.add(n)
        scoped = study_observations(card,evidence,n,c,claims[n])
        for observation in scoped:
            if observation['kind']=='contrast' and observation['scope']=='candidate':
                effects.append(observation)
        group_risks = _risks(scoped)
        risks.extend(group_risks)
        differences.extend(_differences(s,scoped,group_risks))
        design = _precision(protocol,s,c,any(r['scope']=='candidate' for r in group_risks))
        if design:
            precision.append(design)
    economy = conditional_analysis(card.get('economics') or {},admitted,cutoff)
    forecast = economy['forecast']
    numeric_primary = bool(effects) or any(c.get('nct') in admitted and (c.get('metrics') or {}).get('primary_numeric')
                                           for c in card.get('clinical',[]))
    missing = (not admitted,not numeric_primary,not any(r['scope']=='candidate' for r in risks),not differences,
               forecast.get('revenue_rub') is None,forecast.get('funding_rub') is None)
    codes = [k for k, absent in zip(GAPS,missing) if absent]
    return dict(schema=VERSION,as_of=cutoff,clinical=dict(protocols=protocols,risks=risks,differences=differences,
                design_scenarios=precision,reported_effects=effects,pooled=False),
                economics=economy,revisit=_revisit(card.get('triage') or {},protocols,cutoff) if cutoff else dict(text=None,milestone=None),
                gaps=[GAPS[k] for k in codes],gap_codes=codes,affects_strategy_scores=False)
