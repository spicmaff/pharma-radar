"""Descriptive, unpooled checks of decision_hub clinical records.
CONSORT 2010 item 17a (doi:10.1136/bmj.c869), ASA statement principle 5
(doi:10.1080/00031305.2016.1154108). No adjudication or treatment advice.
"""
import clinical_arm_scope as arm_scope
from clinical_arm_scope import numeric_value as _num, RATIO_MEASURES as _RATIOS
import re

def _rows(x):
    return [v for v in x if isinstance(v,dict)] if isinstance(x,list) else []


def _role(a,c,n):
    values=[c.get('role'),(a.get('roles') or {}).get(n),(c.get('metrics') or {}).get('role')]
    values+=c.get('roles') or []
    roles={k.strip().upper() for v in values if v for k in str(v).split('/')} - {'UNKNOWN',''}
    return next(iter(roles)) if len(roles)==1 else 'MIXED' if roles else 'UNKNOWN'


def _contrast(z,title,n,role,groups,index,flag):
    measure=str(z.get('paramType') or '').strip()
    ratio=' '.join(measure.lower().split()) in _RATIOS
    est,lo,hi,level=(_num(z.get(k)) for k in ('paramValue','ciLowerLimit','ciUpperLimit','ciPctValue'))
    if ratio and est is not None and est<=0:
        est=None
    sides=z.get('ciNumSides')
    interval=(level is not None and 0<level<100 and sides=='TWO_SIDED' and lo is not None and
              hi is not None and lo<hi and (not ratio or lo>0) and (est is None or lo<=est<=hi))
    ci=dict(level=level,low=lo,high=hi,sides=sides) if interval else None
    admissible=arm_scope.has_interval(z)
    if not admissible:
        flag('У части сравнений отсутствует тип оценки, число или согласованный двусторонний ДИ с уровнем.')
    raw=str(z.get('pValue') or '').strip() if z.get('pValue')!=0 else '0'
    m=re.fullmatch(r'(<=|>=|[=<>≤≥])?\s*(.+)',raw)
    pnum=_num(m[2]) if m else None
    p=raw if pnum is not None and 0<pnum<=1 and not (pnum==1 and m[1]=='>') else None
    if raw and not p:
        flag('Некорректное или округлённое до нуля p требует сверки с источником.')
    one=z.get('p_sides')=='one'
    if one:
        flag('Есть одностороннее p. Его нельзя напрямую сопоставлять с двусторонним ДИ.')
    hypothesis=z.get('nonInferiorityType')
    if hypothesis and hypothesis!='SUPERIORITY':
        flag('Проверить тип гипотезы, границу сравнения и план анализа.')
    parts=[title,' / '.join(groups)]
    if est is not None and measure:
        parts.append(f'{measure} {est}')
    else:
        parts.append('нет типизированной числовой оценки')
    parts.append(f'{level}% ДИ [{lo}…{hi}]' if ci else 'двусторонний ДИ не подтверждён')
    if p:
        parts.append('p'+('' if p[0] in '<>=≤≥' else '=')+p+(' (одностороннее)' if one else ''))
    return dict(nct=n,outcome=title,analysis=index,groups=groups,role=role,measure=measure or None,
                estimate=est,ci=ci,p=p,p_sides='one' if one and p else None,method=z.get('statisticalMethod'),
                hypothesis=hypothesis,text=' · '.join(parts),admissible=admissible,
                source='https://clinicaltrials.gov/study/'+n+'?tab=results')


def assess(a):
    a=a or {}
    issues,contrasts,outcomes,safety=[],[],[],[]
    seen=set()
    for c in _rows(a.get('clinical')):
        n=c.get('nct')
        if not isinstance(n,str) or not re.fullmatch('NCT[0-9]{8}',n):
            issues.append('Пропущена запись без проверяемого идентификатора NCT.')
            continue
        if n in seen:
            issues.append(n+' · Повторная карточка исключена. Сверить версии.')
            continue
        seen.add(n)
        def flag(text):
            issues.append(n+' · '+text)
        check_candidate = bool(a.get('name') or a.get('version') or a.get('input_hash') or c.get('arm_scope'))
        scope = arm_scope.dossier_scope(a, c) if check_candidate else {}
        if check_candidate and not scope:
            flag('Архивная или неполная привязка групп. Требуется повторное извлечение из версии реестра на дату среза.')
        role=_role(a,c,n)
        triage=a.get('triage') or {}
        if role in ('ACTIVE_COMPARATOR','PLACEBO_COMPARATOR','SHAM_COMPARATOR','NO_INTERVENTION'):
            flag('Вмешательство относится к контролю. Сравнение не подтверждает его самостоятельный эффект.')
        elif role!='EXPERIMENTAL':
            flag('Вмешательство общее для нескольких групп, его роль неизвестна или разметки расходятся.')
        if c.get('status_trial') in ('TERMINATED','WITHDRAWN','SUSPENDED'):
            flag('Уточнить причину остановки исследования.')
        metrics=c.get('metrics') or {}
        if metrics.get('randomized') is not True:
            flag('Рандомизация не подтверждена.')
        primary=_rows(c.get('primary'))
        if not any(o.get('reporting')=='POSTED' for o in primary) or metrics.get('primary_planned') not in (None,sum(o.get('reporting')=='POSTED' for o in primary)):
            flag('Первичные результаты отсутствуют или число опубликованных таблиц отличается от плана.')
        multiple=len(primary)>1
        for i,o in enumerate(primary,1):
            title=str(o.get('title') or '').strip()
            reported=o.get('reporting')=='POSTED'
            aa=_rows(o.get('analyses')) if reported else []
            start=len(contrasts)
            if len(aa)>1:
                multiple=True
            if isinstance(o.get('analysis_count'),int) and o['analysis_count']>len(aa) and reported:
                flag('Выгрузка анализов неполная.')
            groupmap=o.get('groups') or {}
            mapping=arm_scope.group_arms(groupmap,scope,o.get("group_descriptions")) if scope else {}
            if o.get('regimen_analyses'):
                flag('Отдельно сохранены сравнения комбинированной схемы. Вклад компонента не выделен.')
            for j,z in enumerate(aa,1):
                keys=z.get('groupIds')
                if not title or not isinstance(groupmap,dict) or not isinstance(keys,list) or len(keys)!=2 or not all(isinstance(k,str) and k.strip() for k in keys):
                    flag('Часть анализов не задаёт один именованный исход и две группы.')
                    continue
                names=[str(groupmap.get(k) or '').strip() for k in keys]
                if not all(names) or names[0].casefold()==names[1].casefold() or keys[0]==keys[1]:
                    flag('Нельзя однозначно восстановить обе группы из таблицы исхода.')
                    continue
                if check_candidate and not arm_scope.product_pair(z,mapping):
                    flag('Парное сравнение не связано с самостоятельной экспериментальной группой выбранного вмешательства.')
                    continue
                if (triage.get('study')==n and triage.get('combined')) or any(re.search(r'\+|\bplus\b|комбинац',s,re.I) for s in names):
                    flag('Возможна комбинированная схема. Вклад отдельного компонента не выделен.')
                row=_contrast(z,title,n,role,names,j,flag)
                row.update(endpoint_index=i,group_ids=keys.copy(),timeframe=o.get('timeframe'))
                contrasts.append(row)
            outcomes.append(dict(nct=n,index=i,outcome=title or None,reported=reported,
                                 numeric=reported and bool(o.get('numeric')) and (not check_candidate or bool(scope)),comparisons=len(contrasts)-start,
                                 timeframe=o.get('timeframe'),conditions=c.get('conditions') or []))
        if multiple:
            flag('Несколько исходов или анализов. Сверить приоритет и поправки на множественность.')
        ae=c.get('safety') or {}
        start=len(safety)
        groups = arm_scope.product_safety(c,scope) if check_candidate else _rows(ae.get('groups'))
        for g in groups:
            count,total=g.get('seriousNumAffected'),g.get('seriousNumAtRisk')
            name=g.get('title') or g.get('id')
            if not name or type(count) is not int or type(total) is not int or total<=0 or not 0<=count<=total:
                flag('Исключены неполные или некорректные данные группы о серьёзных событиях.')
                continue
            safety.append(dict(nct=n,group=name,affected=count,at_risk=total,timeframe=ae.get('timeframe'),
                               text=f'{name} · участники с серьёзными нежелательными явлениями {count}/{total}'))
        if len(safety)==start:
            flag('Нет проверяемых долей участников с серьёзными нежелательными явлениями.')
    if not seen:
        issues.append('Нет сопоставленного клинического протокола.')
    if contrasts:
        issues.append('Группы приведены в порядке реестра. Референсная группа, направление пользы и применимость к целевой популяции требуют проверки.')
    if any(c['p'] for c in contrasts):
        issues.append('p не измеряет величину или клиническую значимость эффекта. Равенство групп из большого p не следует.')
    if safety:
        issues.append('Знаменатели безопасности по группам не суммируются. Причинная связь событий с лечением не установлена.')
    count=sum(r['admissible'] for r in contrasts)
    summary=(f'Протоколов — {len(seen)}. Опубликованных таблиц первичных исходов — {sum(o["reported"] for o in outcomes)}. '
             f'Парных анализов — {len(contrasts)}, с оценкой и проверяемым двусторонним ДИ — {count}. '
             f'Групп с данными о серьёзных событиях — {len(safety)}. '
             'Оценки относятся к группам целиком. Вывод о преимуществе отдельного препарата не сделан.')
    return dict(summary=summary,issues=list(dict.fromkeys(issues)),contrasts=contrasts,outcomes=outcomes,
                safety=safety,descriptive_count=count,product_inference=False,
                methods=['https://doi.org/10.1136/bmj.c869','https://doi.org/10.1080/00031305.2016.1154108'])
