"""Exploratory multi-criteria comparison. No clinical or commercial authorization.

All weights and modifiers below are explicit scenario assumptions. No fitted or
validated coefficients. Inputs must already be on favorable 0–100 value scales.
"""
import math
import re
from collections.abc import Mapping

KEYS = ('clinical','safety','literature','need','market','rights','production',
        'competition','funding','economics','regulatory','novelty')
LABELS = dict(zip(KEYS, ('Клиническая база','Безопасность','Публикации','Потребность',
    'Рынок','Права','Производство','Конкурентная позиция','Финансирование',
    'Экономика','Регистрация','Новизна')))
# Relative points in KEYS order. Positive values keep low-coverage cases visible.
PROFILES = (
    ('license_import','Лицензия и импорт', (13,10,4,6,14,17,3,5,5,9,12,2)),
    ('license_local_manufacture','Лицензия и локализация',(9,9,3,6,11,12,19,4,8,10,7,2)),
    ('contract_manufacture','Контрактное производство',(6,9,2,4,11,10,24,4,6,15,8,1)),
    ('own_development','Собственная разработка',(13,12,6,9,4,7,8,6,11,6,5,13)),
    ('co_development','Совместная разработка',(14,11,9,9,4,13,6,5,12,4,5,8)),
    ('option','Опцион на лицензию',(13,9,8,7,4,19,2,8,6,3,5,16)),
    ('market_access','Оценка доступа на рынок',(9,8,4,14,17,5,3,11,4,11,13,1)),
    ('comparative_review','Сравнение с альтернативами',(18,14,15,13,4,2,2,17,2,3,3,7)),
)


def _inputs(metrics, context):
    if not isinstance(metrics, Mapping) or not isinstance(context, Mapping):
        raise ValueError('Нужны словари метрик и контекста')
    if set(metrics)-set(KEYS):
        raise ValueError('Неизвестное название показателя')
    values={k:metrics.get(k) for k in KEYS}
    for k,v in values.items():
        if v is not None and (type(v) not in (int,float) or not 0<=v<=100 or not math.isfinite(v)):
            raise ValueError('Требуется значение 0–100 или null для '+k)
    for k in ('stopped','comparator','has_control'):
        if context.get(k) is not None and type(context[k]) is not bool:
            raise ValueError('Требуется логическое значение для '+k)
    kind=context.get('kind') or 'unknown'
    if kind=='mixed':
        kind='unknown'
    if kind not in ('antibody','cell','molecule','unknown'):
        raise ValueError('Неизвестный тип продукта')
    phase=context.get('phase') or ''
    if not isinstance(phase,str):
        raise ValueError('Фаза должна быть строкой')
    return values,dict(kind=kind,phase=phase,stopped=context.get('stopped'),comparator=context.get('comparator'),has_control=context.get('has_control',context.get('comparator')))


def _modifiers(ctx):
    mods=[]
    def add(k,f,why):
        mods.append(dict(key=k,factor=f,reason=why))
    if ctx['kind']=='cell':
        add('production',1.5,'Клеточный продукт');add('regulatory',1.3,'Клеточный продукт')
    elif ctx['kind']=='antibody':
        add('production',1.3,'Антитело');add('safety',1.1,'Антитело')
    elif ctx['kind']=='molecule':
        add('rights',1.1,'Молекула')
    nums=set(re.findall(r'(?<![A-Z0-9])(?:PHASE|ФАЗА)?[ _-]*(IV|III|II|I|[1-4])(?![A-Z0-9])',ctx['phase'].upper()))
    if nums & {'I','II','1','2'}:
        add('clinical',1.3,'Ранняя или переходная фаза');add('safety',1.25,'Ранняя или переходная фаза')
    elif nums & {'III','IV','3','4'}:
        add('regulatory',1.2,'Поздняя фаза');add('market',1.15,'Поздняя фаза')
    if ctx['has_control'] is False:
        add('literature',1.3,'Без прямого сравнения');add('competition',1.2,'Без прямого сравнения')
    if ctx['stopped']:
        add('safety',1.5,'Требуется разобраться в остановке');add('clinical',1.4,'Требуется разобраться в остановке')
    return mods


def _weights(points,mods):
    w=dict(zip(KEYS,points))
    for m in mods:
        w[m['key']]*=m['factor']
    total=math.fsum(w.values())
    return {k:100*x/total for k,x in w.items()}


def _score(w,v):
    keys=[k for k in KEYS if v[k] is not None]
    known=math.fsum(w[k] for k in keys)
    support=math.fsum(w[k]*v[k] for k in keys)
    return support/known if known else None


def _r(x):
    return None if x is None else round(x,6)


def _review(v,ctx,rows):
    """Second deterministic pass, no human verification or implementation grant."""
    faults=[]
    for r in rows:
        w=r['weights']
        observed=sum(w[k] for k in KEYS if v[k] is not None)
        upper=sum(w[k]*(100 if v[k] is None else v[k])/100 for k in KEYS)
        lower=sum(w[k]*(0 if v[k] is None else v[k])/100 for k in KEYS)
        if (abs(sum(w.values())-100)>1e-6 or abs(r['coverage']-observed)>1e-5 or
            abs(upper-r['high'])>1e-5 or abs(lower-r['low'])>1e-5 or
            (r['score'] is None)!=(not observed) or
            (observed and abs(r['score']*observed/100-lower)>1e-5)):
            faults.append(r['id'])
    unknown=[k for k in KEYS if v[k] is None]
    reasons=[]
    if faults:reasons.append('Результаты пересчёта расходятся.')
    if ctx['stopped']:reasons.append('Исследование остановлено. Сначала установить причину.')
    if unknown:reasons.append('Без оценки осталось показателей — '+str(len(unknown))+'.')
    if not rows[0]['robust']:reasons.append('Устойчивого лидера нет.')
    if not reasons:reasons.append('Расчёт согласован. Нужна проверка исходных подтверждений.')
    return dict(type='deterministic_recalculation',human=False,passed=not faults,
                faults=faults,missing=unknown,text=' '.join(reasons))


def evaluate(metrics,context, *, evidence=None, scientific_evidence=None):
    v,ctx=_inputs(metrics,context)
    mods=_modifiers(ctx)
    wmap={i:_weights(p,mods) for i,t,p in PROFILES}
    rows=[]
    missing=[k for k in KEYS if v[k] is None]
    for i,title,points in PROFILES:
        w=wmap[i]
        cov=math.fsum(w[k] for k in KEYS if v[k] is not None)
        lo=math.fsum(w[k]*v[k]/100 for k in KEYS if v[k] is not None)
        hi=lo+math.fsum(w[k] for k in missing)
        drivers=sorted((dict(key=k,label=LABELS[k],contribution=_r(w[k]*v[k]/100))
                        for k in KEYS if v[k] is not None),key=lambda x:-x['contribution'])[:3]
        rows.append(dict(id=i,title=title,score=_r(_score(w,v)),low=_r(lo),high=_r(hi),
                         coverage=_r(cov),weights=w,base_weights=dict(zip(KEYS,points)),
                         drivers=drivers,missing=sorted(missing,key=lambda k:-w[k])))
    rows.sort(key=lambda r:-(r['score'] if r['score'] is not None else -1))
    for j,r in enumerate(rows):
        r['rank']=None if r['score'] is None else next(l+1 for l,x in enumerate(rows) if x['score']==r['score'])
    # One-factor-at-a-time stress, changing the same preference in every profile.
    stresses=[]
    for k in KEYS:
        for scale in (.8,1.2):
            scores={i:_r(_score({a:x*(scale if a==k else 1) for a,x in w.items()},v)) for i,w in wmap.items()}
            if scores[rows[0]['id']] is None: continue
            top=max(scores.values())
            stresses.append((k,scale,scores,[i for i,x in scores.items() if x==top]))
    for r in rows:
        i=r['id']
        scores=[s[i] for k,f,s,l in stresses]
        wins=sum(l==[i] for k,f,s,l in stresses)
        r['sensitivity']=dict(low=min(scores,default=None),high=max(scores,default=None),
                              wins=wins,n=len(stresses))
        # Sharp pairwise worst gap, using the SAME unknown metric for all profiles.
        gaps=[]
        for other in rows:
            if i==other['id']:continue
            diff={k:r['weights'][k]-other['weights'][k] for k in KEYS}
            gap=sum(diff[k]*v[k]/100 if v[k] is not None else min(diff[k],0) for k in KEYS)
            gaps.append(gap)
        r['worst_gap']=_r(min(gaps))
        r['robust']=bool(r['rank']==1 and r['worst_gap']>0 and wins and wins==len(stresses))
    first=rows[0]
    leader=first['id'] if first['score'] is not None and first['score']>0 and first['score']!=rows[1]['score'] else None
    conservative=max(rows,key=lambda r:r['low'])
    alternatives=sorted({i for k,f,s,l in stresses for i in l if i!=leader})
    disagreement=dict(pessimistic_leader=conservative['id'] if sum(r['low']==conservative['low'] for r in rows)==1 else None,
                      alternative_leaders=alternatives,
                      sensitivity_flips=sum(l!=[leader] for k,f,s,l in stresses) if leader else None,
                      tests=len(stresses),robust=first['robust'])
    reviewer=_review(v,ctx,rows)
    if not reviewer['passed'] or ctx['stopped']:
        leader=None
    if ctx['stopped']:
        text='Сначала выяснить причину остановки исследования. Рейтинг оставлен для разбора.'
    elif leader is None:
        text='Уникальный приоритет не определён. Уточните исходные данные.'
    else:
        text=('Приоритет проверки — ' if first['robust'] else 'Предварительный приоритет проверки — ')+first['title'].lower()+'.'
    if context.get('comparator') and 'has_control' in context:
        leader=None
        for r in rows:r['robust']=False
        disagreement['robust']=False
        text='Препарат служил контролем. Приоритет продуктовой стратегии не назначен.'
    elif not first['robust'] and leader:
        text='По известным критериям выше балл у сценария «'+first['title']+'». Устойчивого выбора нет.'
    gates=['Клиническая применимость и безопасность','Права на территории','Регуляторный путь',
           'Площадка и мощность','Рынок и конкуренты','Подтверждённая экономика и финансирование']
    scoped = {}
    if evidence is not None:
        from dossier_evidence import SCHEMA, ROUTE_GATES, gates as evidence_gates
        if evidence.get('schema') != SCHEMA:
            raise ValueError('Неизвестная версия контракта доказательств')
        checks = evidence_gates(evidence)
        for row in rows:
            required = ROUTE_GATES[row['id']]
            missing_evidence = [k for k in required if checks[k]['status'] != 'documented']
            row['admission'] = dict(missing=missing_evidence, required=list(required),
                                    ready_for_review=not missing_evidence and not ctx['stopped'] and not ctx['comparator'])
        scoped = dict(evidence_gates=checks, evidence_schema=SCHEMA, evidence_hash=None,
                      missing_value_scales=[k for k in KEYS if v[k] is None],
                      exploratory_leader=leader, eligible_routes=[r['id'] for r in rows if r['admission']['ready_for_review']])
        from quality_check import digest
        scoped['evidence_hash'] = digest(evidence)
        if not (leader and first['robust'] and first['admission']['ready_for_review']):
            leader=None
            disagreement['robust']=False
            if not (ctx['stopped'] or ctx['comparator']):
                text='Подтверждённый выбор стратегии пока невозможен. Открытые условия перечислены для каждого маршрута.'
    if scientific_evidence is not None:
        from clinical_intelligence import validate_contract, decision_projection
        validation=validate_contract(scientific_evidence,recompute=True)
        if not validation['valid'] or (evidence is not None and scientific_evidence.get('asset')!=evidence.get('asset')):
            raise ValueError('Научный контракт не прошёл проверку или относится к другому кандидату')
        scoped['scientific_evidence']=dict(decision_projection(scientific_evidence),
            contract_hash=scientific_evidence['contract_hash'],evidence_validation=validation)
    return dict(**scoped,text=text,review=reviewer['text'],reviewer=reviewer,metrics=v,labels=LABELS.copy(),
                sources=[],scenarios=rows,leader=leader,context=ctx,modifiers=mods,disagreement=disagreement,
                implementation=dict(allowed=False,status='hold' if ctx['stopped'] else 'unverified',
                                    required=gates,reason='Для реализации нужны отдельные документированные заключения и проверка специалистами.'),
                method='MCDA-v2.1',scope='Приоритет дальнейшего изучения. Веса и поправки экспертно не калиброваны.',
                formula='Балл — взвешенное среднее доступных оценок. Покрытие — их суммарный вес в процентах. Границы заменяют пропуски на 0 и 100. Это сценарный диапазон, не доверительный интервал.',
                stress='Каждый из 12 весов отдельно изменяется на ±20% с повторной нормировкой. Устойчивость требует сохранения лидерства во всех пробах и положительного отрыва при любом общем заполнении пропусков для исходных весов.')
