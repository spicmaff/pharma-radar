"""Bounded CT.gov study-site discovery. Return every matching NCT × product type in fetched pages."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
import copy
import re
import time
import httpx
import decision_eu_registry as ema
import query_live as q
import query_events
from query_indications import canonical, record_basis

EU27=('Austria','Belgium','Bulgaria','Croatia','Cyprus','Czechia','Denmark','Estonia',
      'Finland','France','Germany','Greece','Hungary','Ireland','Italy','Latvia','Lithuania',
      'Luxembourg','Malta','Netherlands','Poland','Portugal','Romania','Slovakia','Slovenia','Spain','Sweden')
ALIASES=dict(q.COUNTRY_ALIASES)
REGIONS={**{k:(v,) for k,v in q.C.items()},'RU':('Russia',),'EU':EU27}
SIZE=75
LIMITS={'results':3,'updates':3,'first':3,'cells':1}
FULL_PAGES=128
FULL_SECONDS=120
REASONS={
    'page_limit':'достигнут лимит страниц, есть продолжение',
    'deadline':'истекло время поиска',
    'count_mismatch':'число записей расходится с totalCount',
    'missing_total':'источник не сообщил totalCount',
    'token_cycle':'повтор токена страницы',
    'bad_token':'некорректный токен страницы',
    'timeout':'истекло время ответа реестра',
    'network':'ошибка связи с реестром',
    'invalid_response':'некорректный ответ реестра',
    'invalid_record':'неполная запись или неверная география',
    'duplicate':'повтор NCT в одной группе',
}
GROUP_LABELS={'results':'результаты','updates':'обновления','first':'первые публикации','cells':'клеточные продукты'}


PUBLIC_INN=frozenset("semaglutide tirzepatide liraglutide pembrolizumab nivolumab trastuzumab olaparib lenvatinib atezolizumab bevacizumab doxorubicin abemaciclib cabotegravir lenacapavir dolutegravir tacrolimus meropenem cefiderocol lecanemab donanemab".split())


@dataclass(frozen=True)
class InterventionFilter:
    ingredient: str
    terms: tuple
    snapshot: str
    url: str

    def evidence(self):
        return dict(ingredient=self.ingredient, aliases=list(self.terms), snapshot=self.snapshot, url=self.url)


def resolve_filter(raw, as_of):
    raw = (raw or '').strip().casefold().replace('ё','е')
    if not raw:
        return '', ''
    if raw in PUBLIC_INN:
        return raw, 'Для выбранного МНН применён фильтр InterventionName до ограничения страниц. Торговые названия и коды без указания МНН могут быть пропущены.'
    disease = canonical(raw)
    if disease:
        return disease, 'Показание «'+disease+'» передано в ClinicalTrials.gov до ограничения страниц. Локально проверены заявленные заболевания и название протокола.'
    match = ema.intervention_identity(raw, as_of)
    if match['ingredient']:
        target = InterventionFilter(match['ingredient'],tuple(match['aliases']),match['snapshot'],match['url'])
        note = f'МНН «{target.ingredient}» по каталогу EMA от {target.snapshot}. До ограничения страниц ClinicalTrials.gov проверяет имена вмешательств и зарегистрированные синонимы. Коды без этих имён могут быть пропущены.'
        return target, note
    notes = {'unavailable_as_of':'На дату поиска нет доступного снимка EMA.', 'ambiguous_or_complex':'Запись EMA содержит сложный состав или неоднозначную идентичность.'}
    reason = notes.get(match['status'], 'Единственное действующее вещество по точному названию не подтверждено.')
    return '', reason + ' Текстовый фильтр применён локально к загруженной выборке.'


def filter_term(condition):
    return '' if isinstance(condition, InterventionFilter) else condition


def apply_intervention_filter(params, condition):
    if isinstance(condition, InterventionFilter):
        terms = [f'AREA[{field}]"{name}"' for field in ('InterventionName','InterventionOtherName') for name in condition.terms]
        params['query.term'] += ' AND ('+' OR '.join(terms)+')'
    elif condition in PUBLIC_INN:
        params['query.term'] += f' AND AREA[InterventionName]"{condition}"'
    return params


_COMBINATION_OR_CONTROL = re.compile(r'[+/;]|\b(?:and|plus|with|or|combination|placebo|sham|control|choice)\b', re.I)
_STRENGTH_OR_FORM = re.compile(r'(?:(?:\d+(?:[.,]\d+)?\s*(?:mg|mcg|g|ml|iu)|film[- ]coated|oral|tablets?|capsules?|injection|solution)\s*)+', re.I)


def _matches_intervention(intervention, target):
    name = str(intervention.get('name') or '').strip()
    if not name or _COMBINATION_OR_CONTROL.search(name):
        return False
    terms = {ema._key(n) for n in target.terms}
    if any(ema._key(n) in terms for n in [name, *(intervention.get('otherNames') or [])]):
        return True
    normal = ema._key(name)
    return any(normal.startswith(n+' ') and _STRENGTH_OR_FORM.fullmatch(normal[len(n)+1:]) for n in terms)


def _params(code,group,start,end,condition):
    # Share only public CT.gov parameters. No mutation of the older release's country map.
    params=q._params('US',group,start,end,filter_term(condition))
    names=REGIONS[code]+tuple(a for a,b in ALIASES.items() if b in REGIONS[code])
    expr=' OR '.join(f'AREA[LocationCountry]"{name}"' for name in names)
    params['query.term']=params['query.term'].replace('AREA[LocationCountry]"United States"','('+expr+')')
    apply_intervention_filter(params,condition)
    params['pageSize']=SIZE
    return params


@lru_cache(maxsize=60)
def _page(code,group,start,end,condition,token,bucket):
    params=_params(code,group,start,end,condition)
    if token:
        params.update(pageToken=token,countTotal='false')
    response=httpx.get(q.URL,params=params,timeout=httpx.Timeout(6,connect=3),follow_redirects=False,
                       headers={'User-Agent':'PharmaRadar/3 registry metadata'})
    response.raise_for_status()
    if len(response.content)>8000000:
        raise ValueError('oversize response')
    data=response.json()
    if not isinstance(data,dict) or not isinstance(data.get('studies'),list) or len(data['studies'])>SIZE:
        raise ValueError('registry data format')
    # CT.gov returns one country entry per site. Store each distinct country once in cache.
    for obj in data['studies']:
        try:
            loc=obj['protocolSection']['contactsLocationsModule']
            loc['locations']=[dict(country=n) for n in dict.fromkeys(t.get('country') for t in loc['locations'])]
        except (KeyError,TypeError,AttributeError):
            continue
    return data


def _fetch(code,group,start,end,condition,bucket,full=False,deadline=None):
    records=[]
    token=''
    visited=set()
    meta=dict(total=None,pages=0,failed=False,truncated=False,reasons=[],retries=0)
    def stop(reason,failed=True):
        meta['failed']=failed
        meta['truncated']=bool(meta['pages']) or not failed
        meta['reasons'].append(reason)
        return records,meta
    for _ in range(FULL_PAGES if full else LIMITS[group]):
        for attempt in range(2):
            if deadline is not None and time.monotonic()>=deadline:
                return stop('deadline',False)
            try:
                data=_page(code,group,start,end,condition,token,bucket)
                break
            except httpx.HTTPStatusError as exc:
                status=exc.response.status_code
                reason='HTTP '+str(status)
                if status not in (502,503,504):
                    return stop(reason)
            except (TimeoutError,httpx.TimeoutException):
                reason='timeout'
            except httpx.TransportError:
                reason='network'
            except Exception:
                return stop('invalid_response')
            if attempt or not full:
                return stop(reason)
            meta['retries']+=1
            time.sleep(.25)
        if not token:
            total=data.get('totalCount')
            if type(total) is int and total>=0:
                meta['total']=total
            else:
                meta['reasons'].append('missing_total')
        records.extend(data['studies'])
        meta['pages']+=1
        token=data.get('nextPageToken')
        if token is None or token=='':
            if meta['total'] is not None and meta['total']!=len(records):
                return stop('count_mismatch',False)
            return records,meta
        if not isinstance(token,str) or len(token)>4096 or not token.strip():
            return stop('bad_token')
        if token in visited:
            return stop('token_cycle')
        visited.add(token)
    return stop('page_limit',False)


def study_rows(p,nct,start,end,codes,sites,kinds,term,*,record=None):
    st=p['statusModule']
    postings=query_events.posting_events(st,start,end)
    if not postings:
        return
    version=query_events.posted(st.get('lastUpdatePostDateStruct'))
    first=postings[0]
    title=p['identificationModule'].get('briefTitle') or nct
    interventions=p.get('armsInterventionsModule',{}).get('interventions',[])
    conditions=p.get('conditionsModule',{}).get('conditions',[])
    identity = term if isinstance(term, InterventionFilter) else None
    if identity:
        selected = [i for i in interventions if _matches_intervention(i,identity)]
        basis = 'registry_intervention' if selected else ''
    else:
        selected = interventions
        basis = record_basis(term,conditions,title,[nct]+[i.get('name','') for i in interventions])
    if not basis:
        return
    phase=p.get('designModule',{}).get('phases',[])
    status=st.get('overallStatus','UNKNOWN')
    priority,reason=query_events.describe_posting(first['event'],phase,status)
    result_posted=query_events.posted(st.get('resultsFirstPostDateStruct'))
    raw_result_flag=(record or {}).get('hasResults')
    if type(raw_result_flag) is not bool:
        raw_result_flag=bool(record.get('resultsSection')) if record is not None and 'resultsSection' in record else None
    # Availability of posted results is distinct from a numerical outcome. A
    # current flag without an eligible posting date cannot establish past availability.
    source_has_results=(raw_result_flag is not False) if result_posted and result_posted<=end else False if raw_result_flag is False else None
    groups={'cell':[],'molecule':[],'unknown':[]}
    for i in selected:
        k=q._kind(i,title)
        if k=='unknown' and identity:
            k=q._kind(dict(i,name=identity.ingredient),title) or k
        if k and i['name'] not in groups[k]:
            groups[k].append(i['name'])
    for k,names in groups.items():
        if not names or (k!='unknown' and k not in kinds) or (k=='unknown' and set(kinds)!={'molecule','cell'} and any(groups[t] for t in kinds)):
            continue
        row = dict(name=' / '.join(names[:4])[:240],nct=nct,kind=k,countries=codes,site_countries=sites,
                   event=first['event'],date=first['date'],title=title[:450],source='ClinicalTrials.gov',url='https://clinicaltrials.gov/study/'+nct,
                   phase=' / '.join(phase) or 'N/A',status=status,observation_id=None,asset_id=None,reason=reason,
                   priority=priority,interventions=names,date_basis=first['date_basis'],geo_role='study_site',
                   intervention_roles={i['name']:role for i in interventions if i.get('name') and (role:=q.intervention_role(i))},
                   modality_basis={i['name']:q._cell_metadata(i,title) or 'intervention_name_type' for i in interventions if i.get('name') in names},
                   source_conditions=conditions,source_keywords=p.get('conditionsModule',{}).get('keywords',[]),
                   source_title=title,source_design=p.get('designModule',{}),source_eligibility=p.get('eligibilityModule',{}),
                   source_interventions=[i['name'] for i in interventions if i.get('name')],source_intervention_records=copy.deepcopy(interventions),source_has_results=source_has_results,
                   source_result_posted=result_posted,indication_basis=basis,primary_purpose=p.get('designModule',{}).get('designInfo',{}).get('primaryPurpose',''),
                   source_record_id=nct,source_version=query_events.study_version(p,version),registry_events=postings)
        for field,source in (('source_acronym','acronym'),('source_official_title','officialTitle')):
            if p['identificationModule'].get(source):row[field]=p['identificationModule'][source]
        if identity:
            row.update(intervention_identity=identity.evidence(),source_interventions=[i['name'] for i in interventions if i.get('name')])
            for i in selected:
                if i.get('name') in names and q._kind(i,title)=='unknown' and k!='unknown':
                    row['modality_basis'][i['name']]='ema_inn_and_registry_intervention'
        yield row


def _discover(start,end,countries,kinds,text,allowed,full=False):
    if type(full) is not bool:
        raise ValueError('full должен быть логическим значением.')
    start,end=date.fromisoformat(start).isoformat(),date.fromisoformat(end).isoformat()
    if start>end:
        raise ValueError('Обратный интервал')
    codes=list(dict.fromkeys(countries))
    types=list(dict.fromkeys(kinds))
    if set(codes)-set(allowed) or set(types)-{'cell','molecule'}:
        raise ValueError('Неизвестный регион или тип продукта.')
    raw=(text or '').strip().casefold().replace('ё','е')
    condition,filter_note=resolve_filter(raw,end)
    groups=['results','updates','first']+(['cells'] if 'cell' in types else [])
    notes=['ClinicalTrials.gov · география отражает площадки, включая исторические. Она не подтверждает регистрацию, доступность или коммерческие права.',
           f'На регион до {LIMITS["results"]*SIZE} карточек с первыми результатами и {LIMITS["updates"]*SIZE} с обновлениями и столько же с первыми публикациями'+(f', дополнительно до {LIMITS["cells"]*SIZE} по признакам клеточной терапии' if 'cells' in groups else '')+'. Группы пересекаются. Числа загрузки отражают NCT до фильтра по продукту.',
           'Для каждой пары NCT и типа продукта сохраняются отдельные даты публикации протокола, результатов и обновления. Возможны препараты сравнения. Тип предварительный.']
    if full:
        notes[1]=f'Полный обход до конца выдачи. На группу и регион до {FULL_PAGES} страниц по {SIZE} записей, общий срок запуска запросов {FULL_SECONDS} с. Группы пересекаются. Числа загрузки отражают NCT до фильтра по продукту.'
    if 'EU' in codes:
        notes.append('Европа ограничена 27 странами ЕС. Великобритания, Швейцария и Норвегия исключены. Страны внутри ЕС могут пересекаться по NCT.')
    if filter_note:
        notes.append(filter_note)
    out=dict(items=[],unknown=[],coverage=[],notes=notes,matched=0,unknown_count=0,start=start,end=end)
    if not codes or not types:
        notes.append('Не заданы регионы или типы продуктов.')
        return out
    bucket=int(time.time()//900)
    deadline=time.monotonic()+FULL_SECONDS if full else None
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs={(c,g):pool.submit(R.wrap(R.call),c.lower(),'CT.gov · '+GROUP_LABELS[g],_fetch,c,g,start,end,condition,bucket,full,deadline) for c in codes for g in groups}
    rows={}
    for c in codes:
        info=dict(country=c,status='ok',mode='full' if full else 'quick',reasons={},retries={},failed=[],invalid=0,truncated=False,pages={},loaded=0,
                  total=None,results_total=None,updates_loaded=0,results_loaded=0,cells_total=None,cells_loaded=0)
        per_site={n:set() for n in REGIONS[c]}
        seen=set()
        indication_excluded=set()
        newer=set()
        for g in groups:
            records,meta=jobs[c,g].result()
            info['pages'][g]=meta['pages']
            info['retries'][g]=meta.get('retries',0)
            reasons=list(meta.get('reasons',[]))
            invalid_before=info['invalid']
            info['total' if g=='updates' else g+'_total']=meta['total']
            if meta['failed']:
                info['failed'].append(g)
            info['truncated'] |= meta['truncated']
            if meta['total'] is None:
                info['status']='partial'
            ids=set()
            for obj in records:
                try:
                    p=obj['protocolSection']
                    nct=p['identificationModule']['nctId']
                    loc={v.get('country') for v in p['contactsLocationsModule']['locations']}
                    loc={ALIASES.get(v,v) for v in loc}
                    cc=[k for k in codes if loc.intersection(REGIONS[k])]
                    if c not in cc or not re.fullmatch('NCT[0-9]{8}',nct):
                        raise ValueError('site or NCT')
                    sites=sorted(n for k in cc for n in REGIONS[k] if n in loc)
                    if nct in ids and 'duplicate' not in reasons:
                        reasons.append('duplicate')
                    ids.add(nct)
                    for n in loc.intersection(REGIONS[c]):
                        per_site[n].add(nct)
                    version=query_events.posted(p['statusModule'].get('lastUpdatePostDateStruct'))
                    if not version or version>end:
                        newer.add(nct)
                        continue
                    if filter_term(condition) and condition not in PUBLIC_INN and not record_basis(condition,p.get('conditionsModule',{}).get('conditions',[]),p['identificationModule'].get('briefTitle','')):
                        indication_excluded.add(nct)
                        continue
                    for row in study_rows(p,nct,start,end,cc,sites,types,condition or raw,record=obj):
                        rows.setdefault((nct,row['kind'],row['source_version']),row)
                except (KeyError,TypeError,AttributeError,ValueError):
                    info['invalid']+=1
            info[g+'_loaded']=len(ids)
            seen.update(ids)
            if info['invalid']>invalid_before:
                reasons.append('invalid_record')
            if reasons:
                info['reasons'][g]=reasons
                notes.append(c+' · '+GROUP_LABELS[g]+' · '+', '.join(REASONS.get(r,r) for r in reasons)+'.')
            if len(ids)<len(records):
                info['truncated']=True
        if newer:
            info['truncated']=True
            notes.append(f'{c} · для {len(newer)} протоколов нужна версия на дату среза.')
        info.update(loaded=len(seen),indication_excluded=len(indication_excluded),version_excluded=len(newer),site_loaded={n:len(ids) for n,ids in per_site.items()})
        if not sum(info['pages'].values()):
            info['status']='unavailable'
            notes.append(c+' · реестр недоступен. Наличие событий неизвестно.')
        elif info['truncated'] or info['failed'] or info['invalid'] or info['status']=='partial':
            info['status']='partial'
            notes.append(c+' · охват частичный. Отсутствие записи в выборке не исключает событие.')
        out['coverage'].append(info)
    for row in sorted(rows.values(),key=lambda x:(x['priority'],-int(x['date'].replace('-','')),x['nct'],x['kind'])):
        out['unknown' if row['kind']=='unknown' else 'items'].append(row)
    out.update(matched=len(out['items']),unknown_count=len(out['unknown']))
    return out


def discover(start,end,countries,kinds,text='',*,full=False):
    return _discover(start,end,countries,kinds,text,('RU','EU'),full)


def regular(start,end,countries,kinds,text='',*,full=False):
    return _discover(start,end,countries,kinds,text,q.C,full)


def combined(start,end,countries,kinds,text='',*,full=False):
    return _discover(start,end,countries,kinds,text,REGIONS,full)

import relay15 as R
