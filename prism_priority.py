"""Exact ranges for additive score differences under common unknown inputs."""
from itertools import combinations
from math import fsum, isfinite
from decision_policy_v2 import LABELS

_METHOD=('Для пары маршрутов один и тот же пропуск меняется от 0 до 100. Размах разницы в баллах равен модулю разности нормированных весов. Для двух показателей складываются модули разностей для одной и той же пары.')
_CAVEAT=('Рассмотрены только попарные перестановки при фиксированных весах и свободном выборе каждого пропуска в пределах 0–100. Это не вероятность, не ожидаемая ценность информации и не разрешение на запуск. Стоимость проверки не учтена.')
_ACTIONS={
    'clinical':'Сверить первичную конечную точку, группы сравнения и интервал оценки эффекта.',
    'safety':'Сопоставить частоты серьёзных нежелательных явлений, знаменатели и длительность наблюдения.',
    'literature':'Связать первичный отчёт с протоколом и исключить повторный учёт выборки.',
    'need':'Уточнить неудовлетворённую потребность в целевой группе при действующей терапии.',
    'market':'Проверить размер доступной когорты в России и объёмы закупок.',
    'rights':'Проверить патентный статус в РФ и ЕАПВ, условия лицензии и территорию прав.',
    'production':'Запросить подтверждение пригодности площадки и доступной мощности.',
    'competition':'Сверить альтернативы для той же линии терапии и популяции.',
    'funding':'Подтвердить источник финансирования, лимит и сроки.',
    'economics':'Проверить чистую цену, затраты, объёмы и порог безубыточности.',
    'regulatory':'Сопоставить показание и форму с действующей регистрацией в целевой стране.',
    'novelty':'Сверить аналоги, историю регистраций и отличие заявленного показания.'}
_EPS=1e-10


def _base(status,summary):
    return dict(status=status,checks=[],summary=summary,method=_METHOD,caveat=_CAVEAT,
                joint=None,pairs=0,excluded=[],missing=[],authorized=False)


def _gate(a,p):
    ctx={**(p.get('context') or {}),**(a.get('context') or {})}
    triage=a.get('triage') or {}
    inputs=a.get('inputs') or []
    roles=list((a.get('roles') or {}).values())
    if ctx.get('stopped') or (inputs and all(e.get('status') in ('TERMINATED','SUSPENDED','WITHDRAWN') for e in inputs)):
        return 'stopped','Причина остановки','Сверить причину остановки или отзыва в реестре и сообщении спонсора. До этого сравнение маршрутов отложено.'
    if ctx.get('comparator') or (roles and all('COMPARATOR' in str(r) or r=='NO_INTERVENTION' for r in roles)):
        return 'control','Роль в контрольной группе','В найденных протоколах продукт служит контролем. Найти отдельные данные о нём как об изучаемом вмешательстве.'
    if (triage.get('bucket') in ('resolve','hold') or a.get('modality')=='unknown' or
        (roles and 'EXPERIMENTAL' not in roles and not any(e.get('event')=='regulatory' for e in inputs))):
        return 'role','Роль вмешательства','Сверить название, состав схемы и роль продукта в каждой группе протокола.'
    return None


def _edge(pair,keys):
    left,right,delta,lo,hi=pair
    if delta[keys[0]]<0:
        left,right=right,left
        delta={k:-v for k,v in delta.items()}
        lo,hi=-hi,-lo
    width=fsum(abs(delta[k]) for k in keys)
    # Select one attainable assignment to all remaining unknowns. Holding it
    # fixed, the displayed factors alone move the gap through zero.
    bottom=max(lo,min(-width/2,hi-width))
    residual=hi-lo-width
    fraction=min(1,max(0,(bottom-lo)/residual)) if residual>_EPS else 0
    fixed={k:round(100*(fraction if v>=0 else 1-fraction),10) for k,v in delta.items() if k not in keys}
    start={k:0 if delta[k]>=0 else 100 for k in keys}
    end={k:100-v for k,v in start.items()}
    return dict(left=left['title'],right=right['title'],left_id=left['id'],right_id=right['id'],
                swing=round(width,8),gap_low=round(lo,8),gap_high=round(hi,8),
                example=dict(fixed=fixed,start=start,end=end,gap_start=round(bottom,8),gap_end=round(bottom+width,8)))


def priority(a):
    p=a.get('policy') or {}
    gate=_gate(a,p)
    if gate:
        key,label,reason=gate
        out=_base('gate',reason)
        out['checks']=[dict(key=key,label=label,swing=None,left=None,right=None,left_id=None,right_id=None,reason=reason)]
        return out
    invalid=_base('invalid','Сначала сверить исходные баллы, веса и результат проверки расчёта.')
    if (p.get('reviewer') or {}).get('passed') is False:
        return invalid
    rows=p.get('scenarios') or []
    values=p.get('metrics',a.get('metrics'))
    if not isinstance(values,dict) or not values or len(rows)<2:
        return invalid
    try:
        if len({r['id'] for r in rows})!=len(rows) or any(not r['title'] for r in rows):
            return invalid
        if any(v is not None and (type(v) not in (int,float) or not 0<=v<=100) for v in values.values()):
            return invalid
        for r in rows:
            w=r['weights']
            if set(w)!=set(values) or any(type(v) not in (int,float) or not isfinite(v) or v<0 for v in w.values()) or abs(fsum(w.values())-100)>1e-6:
                return invalid
    except (KeyError,TypeError,AttributeError,OverflowError):
        return invalid
    missing=[k for k,v in values.items() if v is None]
    if not missing:
        return _base('complete','Все показатели заполнены. Сверьте источники и чувствительность к выбору весов.')
    labels={**LABELS,**(p.get('labels') or {})}
    excluded=set()
    candidates=[]
    for left,right in combinations(rows,2):
        diff={k:left['weights'][k]-right['weights'][k] for k in values}
        known=fsum(diff[k]*v/100 for k,v in values.items() if v is not None)
        delta={k:diff[k] for k in missing}
        lo=known+fsum(min(0,v) for v in delta.values())
        hi=known+fsum(max(0,v) for v in delta.values())
        if lo>_EPS:
            excluded.add(right['id'])
        elif hi<-_EPS:
            excluded.add(left['id'])
        elif lo<-_EPS and hi>_EPS:
            candidates.append((left,right,delta,lo,hi))
    pairs=[item for item in candidates if item[0]['id'] not in excluded and item[1]['id'] not in excluded]
    out=_base('settled','При текущих весах пропуски не меняют порядок оставшихся пар на противоположный. Обязательные проверки сохраняются.')
    out.update(missing=missing,pairs=len(pairs),excluded=sorted(excluded))
    if not pairs:
        return out
    for k in missing:
        pair=max(pairs,key=lambda item:abs(item[2][k]))
        edge=_edge(pair,(k,))
        reason=_ACTIONS.get(k,'Подтвердить оценку документально.')
        if abs(pair[2][k])<=_EPS:
            reason='Показатель одинаково влияет на обе стороны всех спорных пар. '+reason
        out['checks'].append(dict(key=k,label=labels.get(k,k),reason=reason,**edge))
    out['checks'].sort(key=lambda c:-c['swing'])
    first=out['checks'][0]
    if len(missing)>=2:
        pair,keys=max(((pair,sorted(missing,key=lambda k:-abs(pair[2][k]))[:2]) for pair in pairs),
                      key=lambda v:fsum(abs(v[0][2][k]) for k in v[1]))
        if abs(pair[2][keys[1]])>_EPS:
            out['joint']=dict(keys=keys,labels=[labels.get(k,k) for k in keys],**_edge(pair,keys))
    out.update(status='ranked',summary=(f"Проверка «{first['label']}» сильнее всего различает маршруты «{first['left']}» и «{first['right']}». "
                "Максимальное изменение разницы — "+format(first['swing'],'.2f').replace('.',',')+' балла.'))
    return out
