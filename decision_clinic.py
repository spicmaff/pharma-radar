"""Bounded CT.gov v2 evidence and immutable source bytes. No historic reconstruction."""
import clinical_arm_scope as arm_scope
from collections import Counter
import datetime as dt
import functools
import hashlib
import json
from http.client import HTTPException
import re
import time
import urllib.request
from copy import deepcopy

BASE = 'https://clinicaltrials.gov/'
LIMIT = 8 * 1024 * 1024
CONTROL = {'PLACEBO_COMPARATOR', 'ACTIVE_COMPARATOR', 'SHAM_COMPARATOR', 'NO_INTERVENTION'}


# Require a self-reference to the whole submitted protocol. Examples of doses,
# statistical assumptions and survey vignettes are common in genuine trials.
_SELF = r'(?:this|our|the (?:present|current))'
_KIND = r'(?:(?:first[- ]in[- ]human|phase [IVX1-4]+|clinical|clinical research)\s+){0,2}(?:study|trial|protocol)'
_MARKERS = re.compile(
    rf'\b{_SELF}\s+(?:example|hypothetical|illustrative|fictional|mock)\s+{_KIND}\b'
    rf'|\b{_SELF}\s+(?:study|trial|protocol)\s+(?:is|was|represents|is presented as)\s+'
    rf'(?:(?:an?|only|purely|solely|explicitly|entirely)\s+){{0,3}}(?:'
    rf'(?:example|hypothetical|illustrative|fictional|mock)\s+{_KIND}\b'
    rf'|(?:hypothetical|fictional)(?=\s*[,.;:!?]|$))',re.I)
_SUBPART = re.compile(r'\s+(?:deviations?|amendments?|templates?|variations?|violations?|sections?|calculations?|assumptions?|endpoints?|doses?|participants?|vignettes?|procedures?|visits?|parameters?|scenarios?|designs?|summar(?:y|ies))\b',re.I)
_OTHER_CONTEXT = re.compile(r'\b(?:unlike|whether|if|outside|compared (?:to|with)|instead of|rather than|not|does not use)\s*$',re.I)
_PRODUCT_EXAMPLE = re.compile(r'\bthe investigational product in this example\b',re.I)
VERIFY_PROTOCOL = 'Проверить подлинность и статус протокола'
VERIFY_CONDITION = ('Возобновить оценку после независимого датированного подтверждения проведения исследования '
                    'с этим NCT, например документа исследовательского центра о наборе или первичной публикации с фактическим набором.')


def protocol_integrity(description,nct,registry_status,version,url):
    markers=[]; corroboration=[]
    for field in ('briefSummary','detailedDescription'):
        text=description.get(field)
        if not isinstance(text,str):continue
        locator='protocolSection.descriptionModule.'+field
        for match in _MARKERS.finditer(text):
            if _OTHER_CONTEXT.search(text[max(0,match.start()-35):match.start()]) or _SUBPART.match(text,match.end()):
                continue
            markers.append(dict(text=match.group(),locator=locator))
            break
        detail=_PRODUCT_EXAMPLE.search(text)
        if detail:corroboration.append(dict(text=detail.group(),locator=locator))
    if not markers:return None
    status=registry_status or 'не указан'
    return dict(code='illustrative_protocol',status='needs_verification',nct=nct,registry_status=registry_status,
                status_locator='protocolSection.statusModule.overallStatus',record_version=version,source_url=url,
                markers=markers+corroboration,action=VERIFY_PROTOCOL,condition=VERIFY_CONDITION,
                next_step='Запросить у исследовательского центра или спонсора датированное подтверждение проведения исследования и набора по этому NCT.',
                message='В реестре указан статус '+status+'. Само описание называет протокол примером или гипотетическим исследованием. Фактическое проведение требует независимого подтверждения.')


def _empty(nct, cutoff, error=''):
    return dict(nct=nct, title='', conditions=[], sponsor='', enrollment=None, enrollment_type='',
                phase='', status='', arms=[], interventions=[], url=BASE+'study/'+nct if nct else '',
                cutoff=cutoff, updated='', results_date='', primary=[], safety={}, design='', allocation='',
                masking='', why_stopped='', cohort={}, planned_primary=[], limitations=[error] if error else [], error=error)


def _date(val):
    return dt.date.fromisoformat(str(val)[:10]).isoformat()


def _milestone(status, field, updated):
    row = status.get(field) or {}
    value, basis = row.get('date'), row.get('type')
    if not isinstance(value, str) or basis not in ('ACTUAL', 'ESTIMATED'):
        return None
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}(?:-[0-9]{2})?', value):
        return None
    try:
        earliest = dt.date.fromisoformat(value if len(value)==10 else value+'-01')
    except ValueError:
        return None
    if basis=='ACTUAL' and earliest.isoformat() > updated:
        return None
    return dict(date=value, type=basis, precision='day' if len(value)==10 else 'month',
                locator='protocolSection.statusModule.'+field, version=updated)


def _pick(row, keys):
    return {k:row[k] for k in keys.split() if k in row}


def _endpoint(o, source_path):
    listed = o.get('groups', [])
    counts = Counter(g.get('id') for g in listed)
    titles = Counter(arm_scope.label(g.get('title')) for g in listed)
    groups = {g['id']:g.get('title','') for g in listed if g.get('id') and counts[g['id']] == 1
              and titles[arm_scope.label(g.get('title'))] == 1}
    descriptions = {g['id']:arm_scope.description(g.get('description'), f'{source_path}.groups[{i}].description',
                                                'primary_result_group', g['id'])
                    for i,g in enumerate(listed) if g.get('id') in groups}
    numeric_ids = set()
    readings = []
    numeric = False
    for block in o.get('classes',[]):
        for cat in block.get('categories',[]):
            for m in cat.get('measurements',[]):
                if arm_scope.number(m.get('value')):
                    numeric = True
                    if m.get('groupId') in groups:
                        numeric_ids.add(m['groupId'])
                if len(readings)<20:
                    readings.append(dict(_pick(m,'groupId value spread lowerLimit upperLimit'),
                                         category=cat.get('title',''), stratum=block.get('title','')))
    analyses = [_pick(a,'groupIds statisticalMethod nonInferiorityType nonInferiorityComment groupDescription estimateComment pValue paramType paramValue ciPctValue ciLowerLimit ciUpperLimit ciNumSides')
                for a in o.get('analyses',[])[:12]]
    for a,src in zip(analyses,o.get('analyses',[])):
        if re.search(r'one[- ]sided',src.get('pValueComment',''),re.I):
            a['p_sides']='one'
    return dict(title=o.get('title',''), timeframe=o.get('timeFrame',''), unit=o.get('unitOfMeasure',''),
                reporting=o.get('reportingStatus',''), groups=groups, numeric=numeric, values=readings,
                source_path=source_path, numeric_group_ids=sorted(numeric_ids), group_descriptions=descriptions,
                analyses=analyses, analysis_count=len(o.get('analyses',[])),param=o.get('paramType',''),
                dispersion=o.get('dispersionType',''),denoms=o.get('denoms',[])[:4])


def _parse(row, nct, cutoff):
    s = _empty(nct,cutoff)
    p = row['protocolSection']
    ident = p['identificationModule']
    if ident['nctId'] != nct:
        raise ValueError('NCT mismatch')
    st = p['statusModule']
    updated = _date(st['lastUpdatePostDateStruct']['date'])
    if updated > cutoff:
        return _empty(nct,cutoff,'Версия реестра обновлена позже даты среза. Нужна архивная версия.')
    design = p.get('designModule',{})
    info = design.get('designInfo',{})
    enroll = design.get('enrollmentInfo',{})
    s.update(title=ident.get('briefTitle',''),conditions=p.get('conditionsModule',{}).get('conditions',[]),
             sponsor=p.get('sponsorCollaboratorsModule',{}).get('leadSponsor',{}).get('name',''),
             enrollment=enroll.get('count'),enrollment_type=enroll.get('type',''),
             phase=' / '.join(design.get('phases',[])),status=st.get('overallStatus',''),updated=updated,
             primary_completion=_milestone(st,'primaryCompletionDateStruct',updated),
             study_completion=_milestone(st,'completionDateStruct',updated),
             why_stopped=st.get('whyStopped',''),
             design=info.get('interventionModel',''),allocation=info.get('allocation',''),
             masking=info.get('maskingInfo',{}).get('masking',''),
             planned_primary=[o.get('measure','') for o in p.get('outcomesModule',{}).get('primaryOutcomes',[])])
    issue = protocol_integrity(p.get('descriptionModule') or {},nct,s['status'],updated,s['url'])
    if issue:s['protocol_integrity']=issue
    eligibility = p.get('eligibilityModule', {})
    if eligibility:
        text = eligibility.get('eligibilityCriteria') or ''
        s['cohort'] = dict(_pick(eligibility, 'sex minimumAge maximumAge healthyVolunteers'),
                           criteria=text[:4000], truncated=len(text)>4000,
                           source_path='protocolSection.eligibilityModule', record_date=updated)
    ai=p.get('armsInterventionsModule',{})
    for index,arm in enumerate(ai.get('armGroups',[])):
        path = f'protocolSection.armsInterventionsModule.armGroups[{index}].description'
        s['arms'].append(dict(name=arm.get('label',''),role=arm.get('type','UNKNOWN'),
                              description=arm_scope.description(arm.get('description'),path,'protocol_arm'),
                              interventions=arm.get('interventionNames',[]),evidence='protocolSection.armsInterventionsModule.armGroups'))
    roles={arm['name']:arm['role'] for arm in s['arms']}
    for i in ai.get('interventions',[]):
        labels=i.get('armGroupLabels',[])
        kinds=set(roles.get(g,'UNKNOWN') for g in labels)
        role=next(iter(kinds)) if len(kinds)==1 else 'SHARED' if kinds else 'UNKNOWN'
        if re.match(r'^placebo\b',i.get('name',''),re.I):
            role='PLACEBO_COMPARATOR'
        s['interventions'].append(dict(name=i.get('name',''),type=i.get('type',''),arms=labels,role=role,
                                       aliases=i.get('otherNames',[])[:15],evidence='protocolSection.armsInterventionsModule.interventions'))
    date=st.get('resultsFirstPostDateStruct',{}).get('date')
    if not date or _date(date)>cutoff:
        s['limitations'].append('На дату среза в реестре публикация результатов не подтверждена.')
        return s
    s['results_date']=_date(date)
    results=row.get('resultsSection',{})
    from clinical_registry_results import capture
    s['scientific_results']=capture(results)
    primary=[(index,o) for index,o in enumerate(results.get('outcomeMeasuresModule',{}).get('outcomeMeasures',[])) if o.get('type')=='PRIMARY']
    s['primary']=[_endpoint(o, f'resultsSection.outcomeMeasuresModule.outcomeMeasures[{index}]') for index,o in primary[:32]]
    if len(primary)>32 or any(o['analysis_count']>12 for o in s['primary']):
        s['limitations'].append('Показана часть таблиц. Проверьте полную запись реестра.')
    ae=results.get('adverseEventsModule',{})
    if isinstance(row.get('resultsSection'), dict):
        s['registry_tables'] = arm_scope.registry_tables(primary, ae)
    if ae:
        safety_groups = []
        for index,g in enumerate(ae.get('eventGroups',[])):
            group = _pick(g,'id title deathsNumAffected deathsNumAtRisk seriousNumAffected seriousNumAtRisk otherNumAffected otherNumAtRisk')
            path = f'resultsSection.adverseEventsModule.eventGroups[{index}].description'
            group['description'] = arm_scope.description(g.get('description'),path,'adverse_event_group',g.get('id'))
            safety_groups.append(group)
        s['safety']=dict(timeframe=ae.get('timeFrame',''),groups=safety_groups)
    return s


@functools.lru_cache(maxsize=48)
def _read(nct,cutoff,bucket):
    req=urllib.request.Request(BASE+'api/v2/studies/'+nct,headers={'Accept':'application/json','User-Agent':'PharmaRadar/3 clinical evidence'})
    start=time.monotonic()
    with urllib.request.urlopen(req,timeout=6) as r:
        body=bytearray()
        while len(body)<=LIMIT and time.monotonic()-start < 9:
            chunk=r.read(65536)
            if not chunk:
                study = _parse(json.loads(body),nct,cutoff)
                study['source_sha256'] = hashlib.sha256(body).hexdigest()
                if not study.get('error'):
                    from source_snapshot_store import save_ctgov_snapshot
                    study['source_snapshot'] = save_ctgov_snapshot(
                        body, nct=nct, registry_version=study['updated'], as_of=cutoff,
                        source_url=BASE+'api/v2/studies/'+nct, data_root=bucket[2])
                return study
            body.extend(chunk)
    raise ValueError('payload or time limit')


def fetch(nct,cutoff,version_hint=None):
    nct=str(nct).strip().upper()
    if not re.fullmatch(r'NCT[0-9]{8}',nct):
        return _empty('','','Неверный идентификатор NCT.')
    try:
        cutoff=_date(cutoff)
    except ValueError:
        return _empty(nct,'','Дата среза должна быть в формате ГГГГ-ММ-ДД.')
    try:
        from source_snapshot_store import data_root_key
        return deepcopy(_read(nct,cutoff,(int(time.time()//900), version_hint, data_root_key())))
    except (OSError,HTTPException,ValueError,TypeError,KeyError,AttributeError,IndexError) as e:
        return _empty(nct,cutoff,'Запись реестра недоступна или неполна ('+type(e).__name__+').')


def _p(v):
    m=re.fullmatch(r'([<>]=?|=|≤|≥)?\s*(0?\.\d+|[01](?:\.\d+)?)(?:[Ee]([+-]?\d+))?',str(v).strip())
    if not m:
        return None
    op=m[1] or '='
    x=float(m[2]+('e'+m[3] if m[3] else ''))
    if not 0 < x <= 1 or (x==1 and op=='>'):
        return None
    if op in ('<','≤','<=','=') and (x<.05 or (x==.05 and op=='<')):
        return True
    if op in ('>','≥','>=','=') and x>=.05:
        return False
    return None


def _analysis(a):
    bits=[]
    if a.get('paramValue') is not None:
        bits.append(str(a.get('paramType','оценка'))+' '+str(a['paramValue']))
    if a.get('ciLowerLimit') is not None and a.get('ciUpperLimit') is not None:
        pct=str(a['ciPctValue'])+'% ' if a.get('ciPctValue') else ''
        bits.append(pct+'ДИ '+str(a['ciLowerLimit'])+'…'+str(a['ciUpperLimit']))
    if a.get('pValue') is not None:
        v=str(a['pValue'])
        bits.append(('p' if v.startswith(('<','>','=','≥','≤')) else 'p=')+v+(' (одностороннее)' if a.get('p_sides') else ''))
    return ', '.join(bits)


def _critic(s, roles, comparators):
    """Independent rule pass over registry fields, not a second human/external assessment."""
    if s['error']:
        return s['error']
    notes=[]
    if not roles:
        notes.append('Название не сопоставлено с вмешательством. Вывод о препарате недоступен.')
    elif roles<=CONTROL or 'SHARED' in roles:
        notes.append('Выбранное вмешательство относится к контролю или нескольким группам.')
    elif 'UNKNOWN' in roles:
        notes.append('Роль вмешательства не установлена.')
    if not comparators:
        notes.append('Явная группа сравнения не установлена.')
    if s['design']=='CROSSOVER':
        notes.append('Перекрёстный дизайн. Знаменатели по периодам нельзя складывать.')
    if any(a['attribution']=='regimen' for a in s['arm_scope']['arms']):
        notes.append('Оценка относится ко всей схеме. Вклад отдельного компонента не выделен.')
    if s['masking']=='NONE':
        notes.append('Исследование открытое.')
    if len(s['primary'])!=len(s['planned_primary']):
        notes.append('Число таблиц и заявленных первичных точек различается.')
    ps=[_p(a.get('pValue')) for o in s['primary'] if o['reporting']=='POSTED' for a in o['analyses'] if len(a.get('groupIds',[]))>=2]
    if any(a.get('nonInferiorityType') and a['nonInferiorityType']!='SUPERIORITY'
           for o in s['primary'] for a in o['analyses']):
        notes.append('Проверить гипотезу, границу не меньшей эффективности и её обоснование в протоколе.')
    if len(s['primary'])>1 or any(len(o['analyses'])>1 for o in s['primary']):
        notes.append('Несколько исходов или сравнений. Требуется проверка множественности.')
    if True in ps:
        notes.append('Есть номинальное p<0,05. Проверить направление, план анализа и поправки на множественность.')
    elif False in ps and None not in ps:
        notes.append('В извлечённых сравнениях нет p<0,05. Равенство эффектов этим не доказано.')
    else:
        notes.append('Данных для вывода по сравнительным p-значениям недостаточно.')
    if any(o['reporting']!='POSTED' or not o['numeric'] for o in s['primary']):
        notes.append('Часть первичных точек без опубликованных числовых значений по группам.')
    if s['status'] in ('TERMINATED','WITHDRAWN','SUSPENDED'):
        notes.append('Причина остановки по реестру — '+s['why_stopped']+'.' if s.get('why_stopped') else
                     'Проверить причину досрочной остановки или приостановки.')
    if any(a['attribution']=='composition_unresolved' for a in s['arm_scope']['arms']):
        notes.append('Состав группы полностью не указан. Атрибуция отдельному компоненту требует проверки протокола.')
    if any(o['excluded_analyses'] for o in s['primary']):
        notes.append('Часть сравнений не удалось однозначно связать с выбранным вмешательством.')
    if not s['primary']:
        notes.append('Таблиц первичных результатов нет.')
    notes.append('Частота серьёзных событий сама по себе не устанавливает причинную связь.')
    return ' '.join(notes)


def registry_observations(study):
    """Expose the dated registry snapshot separately from admissible candidate evidence."""
    def available(day):
        try:
            return _date(day) <= _date(study.get('cutoff'))
        except (ValueError,TypeError):
            return False
    version = study.get('updated')
    verified = not study.get('error') and available(version)
    posted = verified and available(study.get('results_date'))
    status_base = 'protocolSection.statusModule'
    design_base = 'protocolSection.designModule'
    def field(value, kind, path, parent):
        return dict(value=value, source_kind=kind, source_path=path if value is not None else parent if verified else None,
                    expected_path=path, status='observed' if value is not None else 'unknown')
    count, kind = study.get('enrollment'), study.get('enrollment_type') or None
    enrollment = [count,kind] if verified and type(count) is int and count>=0 else None
    meta = dict(update_date=field(version if verified else None, 'registry_update',
                                  status_base+'.lastUpdatePostDateStruct.date',status_base),
                results_first_posted=field(study.get('results_date') if posted else None, 'results_first_posted',
                                           status_base+'.resultsFirstPostDateStruct.date',status_base),
                enrollment=field(enrollment, 'protocol_enrollment',design_base+'.enrollmentInfo',design_base))
    tables = study.get('registry_tables') if posted else None
    state = ('unavailable' if not verified else 'no_results_by_cutoff' if not posted else
             'projection_required' if tables is None else 'published')
    out = dict(schema='ctgov-published-groups/1', status=state, scope='registry_group', candidate_attribution=None,
               decision_eligible=False, as_of=study.get('cutoff'), record_version=version if verified else None,
               source_url=study.get('url'), source_sha256=study.get('source_sha256'), metadata=meta,
               **(tables or dict(outcome_groups=[],contrasts=[],safety_groups=[])))
    out['scope_note'] = ('Объект наблюдения — группа или схема в опубликованной таблице. '
                         'Принадлежность наблюдения отдельному препарату по этой строке не установлена. '
                         'Влияние на решение требует отдельной проверенной привязки.')
    out['availability_note'] = {'unavailable':'Версия реестра на дату среза недоступна.',
        'no_results_by_cutoff':'Публикация результатов в реестре на дату среза не подтверждена.',
        'projection_required':'Для проверки строк нужны исходные таблицы сохранённой версии.',
        'published':None}[state]
    if state=='published' and not out['contrasts']:
        out['availability_note']='В сохранённой версии не извлечено статистических анализов опубликованных первичных исходов.'
    out['display_rows'] = _registry_display_rows(out)
    return out


def _registry_display_rows(data):
    rows = []
    def add(text, record):
        rows.append(dict(text=text, source_kind=record['source_kind'], source_path=record['source_path']))
    meta = data['metadata']
    for k,title in [('update_date','Обновление записи'), ('results_first_posted','Первая публикация результатов')]:
        add(title+' · '+(meta[k]['value'] or 'не подтверждена к дате среза'),meta[k])
    enrollment = meta['enrollment']['value']
    if enrollment:
        kind = {'ESTIMATED':'плановый','ACTUAL':'фактический'}.get(enrollment[1], enrollment[1] or 'тип не указан')
        count = f'{enrollment[0]} ({kind})'
    else:
        count = 'численность не указана'
    add('Набор по протоколу · '+count, meta['enrollment'])
    for g in data['outcome_groups']:
        add('Группа первичного исхода · '+str(g['id'] or 'без ID')+' · '+str(g['title'] or 'без названия')+
            ' · '+str(g['endpoint'] or 'исход без названия'),g)
    def printable(value):
        return 'не указано' if value is None else str(value)
    for a in data['contrasts']:
        group_names = ' / '.join(str(g['id'] or '?')+' '+(g['title'] or 'связь ID с названием не установлена') for g in a['groups'])
        estimate = printable(a['measure'])+' '+printable(a['estimate'])
        interval = (' · '+printable(a['ci_pct'])+'% ДИ '+printable(a['ci_low'])+' … '+printable(a['ci_high'])) if a['interval_valid'] else ' · полный согласованный ДИ не указан'
        nominal = str(a['p_value']).strip() if a.get('p_value') is not None else ''
        p_value = (' · p'+('' if nominal.startswith(('<','>','=','≤','≥')) else '=')+nominal) if nominal else ''
        add('Анализ групп · '+str(a['endpoint'] or 'исход без названия')+' · '+(group_names or 'группы не указаны')+
            ' · '+estimate+interval+p_value+(' · '+str(a['timeframe']) if a['timeframe'] else ''),a)
    for g in data['safety_groups']:
        status = {'complete':'','incomplete':' · неполные данные','invalid':' · некорректные данные',
                  'zero_at_risk':' · группа риска пуста, доля не определяется'}[g['status']]
        if g['id_status']=='duplicate':
            status+=' · ID встречается в нескольких строках'
        add('Серьёзные нежелательные явления · '+str(g['group_id'] or 'без ID')+' · '+str(g['title'] or 'без названия')+
            ' · '+printable(g['affected'])+' из '+printable(g['at_risk'])+' участников'+status+
            (' · '+str(g['timeframe']) if g['timeframe'] else ''),g)
    return rows


from agent_observer import observed_tool
@observed_tool('clinical', 'decision_clinic.summarize')
def summarize(study,name):
    issue=study.get('protocol_integrity')
    if issue:
        return dict(status='needs_verification',text=issue['message'],review=issue['condition'],metrics={},
                    sources=[dict(title='ClinicalTrials.gov · '+issue['nct'],url=issue['source_url'],date=issue['record_version'])],
                    protocol_integrity=issue,roles=[],comparators=[],primary=[],safety={},cohort={},arm_scope={},
                    limitations=[issue['message']])
    scope, primary, safety = arm_scope.project(study, name)
    s = dict(study, primary=primary, safety=safety, arm_scope=scope)
    roles = {i['role'] for i in s['interventions'] if arm_scope.label(name) in arm_scope._names(i)}
    controls = [i['name'] for i in s['interventions'] if i['role'] in CONTROL]
    controls = controls or [a['name'] for a in s['arms'] if a['role'] in CONTROL]
    posted = [o for o in primary if o['reporting']=='POSTED']
    stats = [a for o in posted for a in o['analyses']]
    sae = [f"{g['title']} {g['seriousNumAffected']}/{g['seriousNumAtRisk']}" for g in safety['groups']
           if type(g.get('seriousNumAffected')) is int and type(g.get('seriousNumAtRisk')) is int
           and 0 <= g['seriousNumAffected'] <= g['seriousNumAtRisk'] and g['seriousNumAtRisk'] > 0]
    metrics = dict(randomized=(s['allocation']=='RANDOMIZED' if s['allocation'] in ('RANDOMIZED','NON_RANDOMIZED') else None),
                   comparator=bool(controls), role=next(iter(roles)) if len(roles)==1 else 'SHARED' if roles else 'UNKNOWN',
                   safety_reported=bool(sae), enrollment=s['enrollment'], primary_planned=len(s['planned_primary']),
                   primary_reported=len(posted), primary_numeric=sum(o['numeric'] for o in posted),
                   comparative_analyses=len(stats), candidate_contrasts_with_ci=sum(arm_scope.has_interval(a) for a in stats),
                   nominal_p_lt_005=sum(_p(a.get('pValue')) is True for a in stats), safety_groups=len(sae),
                   benefit_established=None)
    lines = [s['nct']+' · '+(s['phase'] or 'фаза не указана')+' · '+s['status']]
    if s.get('why_stopped'):
        lines.append('Причина остановки по реестру — '+s['why_stopped']+'.')
    if s['enrollment'] is not None:
        lines.append(('Плановый набор ' if s['enrollment_type']=='ESTIMATED' else 'Набор ')+str(s['enrollment'])+'.')
    if any(a[k]['truncated'] for a in scope['arms'] for k in ('description','result_description')):
        lines.append('Для части групп показано начало описания. Полный текст доступен в записи реестра.')
    if controls:
        lines.append('Контрольные вмешательства протокола — '+', '.join(controls[:5])+'.')
    lines.append(f"В протоколе заявлено первичных точек — {len(s['planned_primary'])}, опубликовано таблиц — {len(posted)}.")
    for o in posted[:3]:
        details = []
        for a in (o['analyses'] + o['regimen_analyses'])[:3]:
            link = a['binding']
            label = 'Схема целиком' if link['scope']=='regimen' else 'Группы'
            detail = _analysis(a)
            if detail:
                names = [o['groups'][gid] for gid in a['groupIds']]
                details.append(label+' '+' / '.join(names)+' (порядок реестра) · '+detail)
        lines.append(o['title']+' — '+(' / '.join(details) or 'привязанная сравнительная оценка отсутствует')+'.')
    lines.append('Участники с серьёзными нежелательными явлениями в группе выбранного вмешательства — '+
                 (' / '.join(sae[:4]) or 'нет проверяемых знаменателей')+'.')
    source = [{'title':'ClinicalTrials.gov · '+s['nct'],'url':s['url']+('?tab=results' if s['results_date'] else '')}] if s['url'] else []
    return dict(text=s['error'] or ' '.join(lines), review=_critic(s,roles,controls), metrics=metrics, sources=source,
                registry_observations=registry_observations(study),
                arm_scope=scope, primary=primary, safety=safety, cohort=s.get('cohort') or {}, why_stopped=s.get('why_stopped') or None,
                comparators=controls, limitations=s['limitations'], roles=sorted(roles))
