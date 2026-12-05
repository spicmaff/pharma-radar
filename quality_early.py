"""Limited public ClinicalTrials.gov metadata search for phase I and/or II."""
import concurrent.futures as cf
from datetime import date
from functools import lru_cache
import re
import time
import httpx
import query_live as live
import query_events
from decision_geo import study_rows, FULL_PAGES, FULL_SECONDS

PHASES = ('PHASE1', 'PHASE2')
PAGE_SIZE = 60
MAX_PAGES = 3
MAX_BYTES = 6000000


@lru_cache(maxsize=64)
def _page(country, group, start, end, condition, phases, token, bucket):
    params = live._params(country, group, start, end, condition)
    allowed = (*phases, 'EARLY_PHASE1') if 'PHASE1' in phases else phases
    phase_expr = ' OR '.join('AREA[Phase]"'+p+'"' for p in allowed)
    params['query.term'] += ' AND (' + phase_expr + ')'
    params['fields']+=',LeadSponsorName,EnrollmentCount,EnrollmentType'
    params['pageSize'] = PAGE_SIZE
    if token:
        params['pageToken'] = token
        params['countTotal'] = 'false'
    response = httpx.get(live.URL, params=params, timeout=httpx.Timeout(5,connect=3),
                         follow_redirects=False, headers={'User-Agent':'PharmaRadar/3 metadata research'})
    response.raise_for_status()
    if len(response.content)>MAX_BYTES:
        raise ValueError('page size')
    data=response.json()
    if not isinstance(data,dict) or not isinstance(data.get('studies'),list) or len(data['studies'])>PAGE_SIZE:
        raise ValueError('registry format')
    return data


def _collect(country, group, start, end, condition, phases, bucket, full=False, deadline=None):
    token=''
    visited=set()
    records=[]
    meta=dict(total=None,pages=0,failed=False,truncated=False,reasons=[],retries=0)
    for page in range(FULL_PAGES if full else MAX_PAGES):
        if deadline is not None and time.monotonic()>=deadline:
            meta['truncated']=True
            meta['reasons'].append('deadline')
            break
        try:
            try:
                data=_page(country,group,start,end,condition,phases,token,bucket)
            except (httpx.TransportError,httpx.HTTPStatusError,TimeoutError) as err:
                transient=not isinstance(err,httpx.HTTPStatusError) or err.response.status_code in (502,503,504)
                if not full or not transient or (deadline is not None and time.monotonic()>=deadline):
                    raise
                meta['retries']+=1
                time.sleep(.25)
                data=_page(country,group,start,end,condition,phases,token,bucket)
            if not page:
                total=data.get('totalCount')
                if type(total) is int and total>=0:
                    meta['total']=total
            records.extend(data['studies'])
            meta['pages']+=1
            token=data.get('nextPageToken')
            if not token:
                if meta['total'] is not None and len(records)!=meta['total']:
                    meta['truncated']=True
                    meta['reasons'].append('count_mismatch')
                break
            if not isinstance(token,str) or not token.strip() or token in visited or len(token)>4096:
                meta['reasons'].append('invalid_token')
                raise ValueError('invalid pagination')
            visited.add(token)
        except Exception:
            meta.update(failed=True,truncated=bool(meta['pages']))
            if not meta['reasons']:meta['reasons'].append('source_error')
            break
    else:
        meta['truncated']=True
        meta['reasons'].append('page_limit')
    return records,meta


def early(start,end,countries,kinds,text='',phases=PHASES,*,full=False):
    if type(full) is not bool:raise ValueError('full должен быть логическим значением.')
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    if first>last:
        raise ValueError('Обратный интервал')
    start,end=first.isoformat(),last.isoformat()
    phases=tuple(dict.fromkeys([phases] if isinstance(phases,str) else phases))
    if not phases or set(phases)-set(PHASES):
        raise ValueError('Допустимые фазы — PHASE1 и PHASE2.')
    cc=list(dict.fromkeys(k for k in countries if k in live.C))
    kk=list(dict.fromkeys(k for k in kinds if k in ('molecule','cell')))
    raw=(text or '').strip().casefold().replace('ё','е')
    condition=live.canonical(raw)
    notes=['ClinicalTrials.gov · страны означают площадки исследования. Поиск не охватывает решения регуляторов.',
           'Фазы '+', '.join(p[-1] for p in phases)+'. Включены совмещённые фазы с указанной стадией. Ранняя I входит в выборку фазы I.',
           f'На страну до {FULL_PAGES if full else MAX_PAGES} страниц по {PAGE_SIZE} записей отдельно для первой публикации, результатов и обновлений. Числа в этих группах пересекаются. Загружено — уникальные NCT до отбора продуктов. Одна запись может относиться к нескольким странам.',
           'Включены все распознанные пары исследование / тип из загруженной выборки и записи неясного типа. Вмешательства могут быть препаратами сравнения. Приоритет задаёт порядок проверки, эффективность не оценивалась.']
    if raw and not condition:
        notes.append('Поисковый текст применён локально к полученной выборке.')
    result=dict(start=start,end=end,items=[],unknown=[],matched=0,unknown_count=0,coverage=[],notes=notes,phases=list(phases))
    if not cc or not kk:
        notes.append('Нет поддерживаемых регионов или типов.')
        return result
    groups=('results','updates','first')
    bucket=int(time.time()//900)
    deadline=time.monotonic()+FULL_SECONDS if full else None
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        futures={(k,g):pool.submit(_collect,k,g,start,end,condition,phases,bucket,full,deadline) for k in cc for g in groups}
    rows={}
    for k in cc:
        seen=set()
        newer=set()
        info=dict(country=k,total=None,loaded=0,results_total=None,results_loaded=0,updates_loaded=0,
                  status='ok',mode='full' if full else 'quick',failed=[],truncated=False,pages={},reasons={},retries={},invalid=0,phase_excluded=0)
        for g in groups:
            records,meta=futures[k,g].result()
            info['pages'][g]=meta['pages']
            info['retries'][g]=meta.get('retries',0)
            if meta.get('reasons'):info['reasons'][g]=meta['reasons']
            info['total' if g=='updates' else g+'_total']=meta['total']
            info['truncated'] |= meta['truncated']
            if meta['failed']:
                info['failed'].append(g)
            ids=set()
            for obj in records:
                try:
                    p=obj['protocolSection']
                    nct=p['identificationModule']['nctId']
                    if not re.fullmatch(r'NCT[0-9]{8}',nct):
                        raise ValueError('NCT')
                    locations={a.get('country') for a in p['contactsLocationsModule']['locations']}
                    if k not in live.project_countries(locations,[k]):
                        raise ValueError('country')
                    ids.add(nct)
                    version=query_events.posted(p['statusModule'].get('lastUpdatePostDateStruct'))
                    if not version or version>end:
                        newer.add(nct)
                        continue
                    phase=p['designModule']['phases']
                    if not query_events.phase_matches(phase,phases):
                        info['phase_excluded']+=1
                        continue
                    sites=live.project_countries(locations,cc)
                    for r in study_rows(p,nct,start,end,sites,live.site_countries(locations),kk,condition or raw,record=obj):
                        en=p['designModule'].get('enrollmentInfo',{})
                        r.update(conditions=p.get('conditionsModule',{}).get('conditions',[]),sponsor=p.get('sponsorCollaboratorsModule',{}).get('leadSponsor',{}).get('name'),enrollment=en.get('count'),basis=en.get('type'))
                        rows[(nct,r['kind'],r['source_version'])]=r
                except (KeyError,TypeError,ValueError,AttributeError):
                    info['invalid']+=1
            info[g+'_loaded']=len(ids)
            seen.update(ids)
            if len(ids)<len(records):
                info['truncated']=True
        info['loaded']=len(seen)
        info['version_excluded']=len(newer)
        if newer:
            info['truncated']=True
            notes.append(f'{k} · для {len(newer)} протоколов нужна версия на дату среза.')
        if not sum(info['pages'].values()):
            info['status']='unavailable'
            notes.append(live.C[k]+' · реестр недоступен. Наличие событий неизвестно.')
        elif info['failed'] or info['invalid'] or info['truncated'] or None in (info['total'],info['results_total'],info['first_total']):
            info['status']='partial'
            notes.append(live.C[k]+' · неполная выборка. Отсутствие записи не исключает события.')
        result['coverage'].append(info)
    known=[v for v in rows.values() if v['kind']!='unknown']
    unknown=[v for v in rows.values() if v['kind']=='unknown']
    result.update(items=live._shortlist(known,cc,kk,len(known)),unknown=live._shortlist(unknown,cc,['unknown'],len(unknown)),
                  matched=len(known),unknown_count=len(unknown))
    return result
