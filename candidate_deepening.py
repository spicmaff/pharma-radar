"""Durable, bounded, per-card continuation of public bibliography searches."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
import fcntl
import hashlib
import json
import os
import re
from urllib.parse import urlsplit

import decision_context
import decision_hub
import decision_lit_search
import decision_papers
import query_engine
import store


VERSION = 'candidate-deepening/1'
WORKERS = 2
PAGES_PER_ROUND = 3
POOL = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix='candidate-papers')
ACTIVE = {'queued','running'}
LIMITATION = ('Библиографическая связь указывает, где проверить препарат, группы и показатели. '
              'Исходное досье и оценки стратегий сохраняют прежнюю версию.')
MESSAGES = {
    'idle':'Можно продолжить поиск публикаций по этому кандидату.',
    'queued':'Поиск принят.',
    'running':'Идёт поиск по публичным библиографическим источникам.',
    'done':'Раунд завершён. Остаются доступные для проверки страницы.',
    'exhausted':'Доступные страницы этого поиска проверены.',
    'partial':'Источник ответил не полностью. Сохранены уже найденные публикации.',
    'error':'Раунд прервался. Сохранённую позицию можно проверить повторно.',
}
RETRY = 'Два поиска уже выполняются. Можно повторить запуск после их завершения.'


def _read(path):
    return json.loads(path.read_bytes())


def _handle(path):
    return open(path,'a+b',opener=lambda name,flags: os.open(name,flags,0o600))


@contextmanager
def _lock(path):
    with _handle(path) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _try_lease(path):
    handle = _handle(path)
    try:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def _identifiers(row):
    ids={row['id']}
    if row.get('pmid'):
        ids.add('PMID:'+row['pmid'])
    if row.get('doi'):
        ids.add('DOI:'+row['doi'].casefold())
    if row.get('pmcid'):
        ids.add(row['pmcid'])
    return ids


def _insert(rows, index, item):
    ids=_identifiers(item)
    matches={index[i] for i in ids if i in index}
    known=next((k for k in rows if k in matches),None) if matches else None
    if known is None:
        known=item['id']
        rows[known]=item
    else:
        related=[rows.pop(k) for k in matches if k!=known]
        for linked in [*related,item]:
            ids.update(_identifiers(linked))
            for field in ('doi','pmid','pmcid','source_type','source_label','relationship','locator'):
                if not rows[known].get(field) and linked.get(field):
                    rows[known][field]=linked[field]
        if related:
            for alias, target in list(index.items()):
                if target in matches:
                    index[alias]=known
    for i in ids:
        index[i]=known
    return known


def _papers(record):
    rows, index = {}, {}
    for item in [*record.get('papers',[]),*record.get('protocol_papers',[])]:
        if not isinstance(item,dict) or not item.get('title'):
            continue
        pmid = str(item.get('pmid') or '')
        doi = str(item.get('doi') or '').strip()
        pmcid = str(item.get('pmcid') or '').upper()
        pmid = pmid if re.fullmatch(r'[1-9][0-9]{0,9}',pmid) else None
        doi = doi if len(doi)<=240 and re.fullmatch(r'10\.[0-9]{4,9}/[-._;()/:A-Z0-9]+',doi,re.I) else None
        pmcid = pmcid if re.fullmatch(r'PMC[1-9][0-9]{0,9}',pmcid) else None
        if pmid:
            key = 'PMID:'+pmid
            url = 'https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/'
        elif doi:
            key = 'DOI:'+doi.casefold()
            url = 'https://doi.org/'+doi
        elif pmcid:
            key = pmcid
            url = 'https://pmc.ncbi.nlm.nih.gov/articles/'+pmcid+'/'
        else:
            url = item.get('url') or ''
            try:
                parsed=urlsplit(url)
            except ValueError:
                continue
            if (parsed.scheme!='https' or parsed.netloc not in
                    ('europepmc.org','www.ebi.ac.uk','pmc.ncbi.nlm.nih.gov','doi.org') or not parsed.path.strip('/')):
                continue
            key=url
        row={k:item.get(k) for k in ('title','date','source_type','source_label','relationship','population_scope',
                                        'matched_ncts','locator','evidence','limits') if item.get(k) is not None}
        _insert(rows,index,dict(row,pmid=pmid,doi=doi,pmcid=pmcid,id=key,url=url,individual_effect_verified=False))
    return rows


def _anchor(run,key):
    path=decision_hub.ledger(run)/(key+'.json')
    try:
        raw=path.read_bytes()
    except FileNotFoundError:
        raise ValueError('Карточка ещё не сохранена или отсутствует.')
    card=json.loads(raw)
    if card.get('key')!=key or not card.get('name'):
        raise ValueError('Идентификатор не совпадает с сохранённой карточкой.')
    return card,hashlib.sha256(raw).hexdigest()


def _scope(run,card):
    existing=card.get('research_scope') or {}
    if existing:
        scope=dict(existing,query=dict(existing.get('query') or {},mode='full'))
    else:
        ncts=list(dict.fromkeys(card.get('ncts') or []))
        clinical={v.get('nct'):v.get('conditions') or [] for v in card.get('clinical',[]) if v.get('nct') in ncts}
        try:
            q=query_engine.read(run)
        except ValueError:
            q={}
        cutoff=((card.get('evidence') or {}).get('as_of') or (card.get('papers') or {}).get('cutoff') or
                (card.get('economics') or {}).get('as_of') or (q.get('params') or {}).get('end'))
        query=decision_context.query(q,cutoff)
        query.update(mode='full')
        scope=dict(schema=decision_context.SCHEMA,query=query,ncts=ncts,conditions=card.get('conditions') or [],
                   candidate=dict(key=card['key'],name=card['name'],kind=card.get('modality') or card.get('kind'),
                                  aliases=[card['name']]),study_conditions=clinical,
                   cohort_status={n:'cohort_unverified' for n in ncts})
    # The literature layer accepts public structured fields only.
    scope['query'].pop('question',None)
    try:
        date.fromisoformat(scope['query'].get('end'))
    except (TypeError, ValueError):
        raise ValueError('Для продолжения поиска требуется сохранённая дата среза.')
    return scope


def _count(v):
    return v if type(v) is int and v>=0 else None


def _depth(record):
    return (record.get('search') or {}).get('depth') or {}


def _first(card, sha):
    record=card.get('papers') or {}
    depth=_depth(record)
    mode=((card.get('research_scope') or {}).get('query') or {}).get('mode')
    compatible=bool(depth and 'resume_token' in depth and mode=='full')
    complete=compatible and depth.get('exhaustive') is True and not depth.get('resume_token')
    state='exhausted' if complete else 'idle'
    return dict(schema=VERSION,session_id=sha[:18],source_sha256=sha,source_version=card.get('version'),state=state,
                basis='current_card' if compatible else 'archive_restart',revision=0,additional_screened=0,new_count=0,
                additional_unique_screened=0,new_source_count=0,
                remaining=_count(depth.get('remaining')) if compatible else None,
                remaining_unknown=depth.get('remaining_unknown',True) if compatible else True,
                can_continue=not complete,papers=[],last=None,rounds=[],message=MESSAGES[state],limitation=LIMITATION,
                _seen_ids=sorted(set(depth.get('seen_pmids') or []) | set(depth.get('protocol_ids') or [])
                                  | {p['pmid'] for p in _papers(record).values() if p['pmid']}),
                _checkpoint=record if compatible and depth.get('resume_token') else None)


def _public(data):
    return {k:v for k,v in data.items() if not k.startswith('_')}


def _search(scope, checkpoint):
    if checkpoint is None:
        candidate=scope['candidate']
        return decision_papers.analyze(decision_hub.litname(candidate['name']),scope.get('ncts') or [],
                                      scope.get('conditions') or [],scope['query']['end'],scope=scope), True
    token=_depth(checkpoint).get('resume_token')
    result=decision_lit_search.continue_candidate(scope,checkpoint,token,max_pages=PAGES_PER_ROUND)
    return result,False


def _merge(data, original, result, fresh):
    previous=data.get('_checkpoint') or {}
    delta=result.get('continuation') or {}
    depth=_depth(result)
    search=result.get('search') or {}
    pages=(search.get('stages') or []) if fresh else delta.get('pages') or []
    screened=sum(_count(p.get('screened')) or 0 for p in pages)
    total_unique=_count(search.get('screened'))
    before=0 if fresh else _count((previous.get('search') or {}).get('screened'))
    seen=set(data.get('_seen_ids') or [])
    if 'seen_pmids' in depth and 'protocol_ids' in depth:
        now=set(depth['seen_pmids'])|set(depth['protocol_ids'])
        unique_delta=len(now-seen)
        data['_seen_ids']=sorted(seen|now)
    else:
        unique_delta=max(0,total_unique-before) if not fresh and None not in (total_unique,before) else None
    found=_papers(result)
    original_ids={i for p in _papers(original).values() for i in _identifiers(p)}
    kept={p['id']:p for p in data['papers']}
    index={i:p['id'] for p in kept.values() for i in _identifiers(p)}
    prior=set(kept)
    previous_pmids={p['pmid'] for p in kept.values() if p['pmid']}
    for paper in found.values():
        if not (_identifiers(paper)&original_ids):
            _insert(kept,index,paper)
    new=[p for k,p in kept.items() if k not in prior]
    added_pmids={p['pmid'] for p in kept.values() if p['pmid']}-previous_pmids
    status=result.get('status') if fresh else delta.get('status')
    details=depth if fresh else delta
    more=bool(depth.get('resume_token')) if fresh else details.get('more')
    remaining=_count(details.get('remaining'))
    unknown=details.get('remaining_unknown',remaining is None)
    if (status in ('unavailable','error','invalid','stale_cursor') or not more and unknown
            or any(p.get('status')=='unavailable' for p in pages)):
        state='partial'
    elif status in ('exhausted','skipped') or more is False:
        state='exhausted'
    elif fresh and not depth:
        state='partial'
    else:
        state='done'
    requests=_count((search if fresh else delta).get('requests'))
    last=dict(revision=data['revision'],status=status,screened=screened,unique_screened=unique_delta,
              new_count=len(added_pmids),new_pmids=sorted(added_pmids),new_source_count=len(new),new_ids=[p['id'] for p in new],
              request_count=requests,cache_hits=details.get('cache_hits'),elapsed_ms=(search if fresh else delta).get('elapsed_ms'),
              remaining=remaining,remaining_unknown=unknown,source_reason=details.get('reason'),
              pages=[{k:p[k] for k in ('stage','strategy','provider','page','offset','next_offset','screened','total_hits',
                                           'remaining','cached','status') if k in p} for p in pages],finished_at=store.now())
    data.update(state=state,can_continue=state!='exhausted',message=MESSAGES[state],remaining=remaining,
                remaining_unknown=unknown,papers=list(kept.values()),new_count=sum(p['pmid'] is not None for p in kept.values()),
                new_source_count=len(kept),additional_screened=data['additional_screened']+screened,
                additional_unique_screened=(data['additional_unique_screened']+unique_delta
                    if data.get('additional_unique_screened') is not None and unique_delta is not None else None),
                last=last,rounds=[*data['rounds'],last])
    if depth and status not in ('invalid','stale_cursor'):
        data['_checkpoint']=result if depth.get('resume_token') else None
    elif status in ('invalid','stale_cursor') and not fresh:
        # The old cursor no longer matches the current engine; keep collected records and reopen the same dated search.
        data['_checkpoint']=None
        data['basis']='archive_restart'
    return data


def _worker(path, card, scope, revision, leases):
    try:
        with _lock(path.parent/'state.lock'):
            data=_read(path)
            if revision!=data['revision'] or data['state'] not in ACTIVE:
                return
            data.update(state='running',message=MESSAGES['running'])
            decision_hub.save(path,data)
        try:
            result,fresh=_search(scope,data.get('_checkpoint'))
            updated=_merge(data,card.get('papers') or {},result,fresh)
        except Exception:
            data.update(state='error',can_continue=True,message=MESSAGES['error'])
            data['last']=dict(revision=revision,status='error',finished_at=store.now())
            data['rounds'].append(data['last'])
            updated=data
        with _lock(path.parent/'state.lock'):
            if _read(path)['revision']==revision:
                decision_hub.save(path,updated)
    finally:
        for lease in leases:
            lease.close()


def _schedule(root,path,card,scope,data,advance):
    lease=_try_lease(path.parent/'worker.lock')
    if not lease:
        return False
    slot=None
    for i in range(WORKERS):
        slot=_try_lease(root/('slot-'+str(i)+'.lock'))
        if slot:
            break
    if not slot:
        lease.close()
        return False
    try:
        if advance:
            data.update(revision=data['revision']+1,state='queued',can_continue=False,message=MESSAGES['queued'])
            decision_hub.save(path,data)
        POOL.submit(_worker,path,card,scope,data['revision'],(lease,slot))
    except BaseException:
        lease.close()
        slot.close()
        raise
    return True


def dispatch(body):
    if not isinstance(body,dict) or set(body)-{'action','id','key','revision'} or body.get('action') not in ('status','start'):
        raise ValueError('Некорректная операция продолжения поиска.')
    run=body.get('id');key=body.get('key'); expected=body.get('revision')
    if (not isinstance(run,str) or not re.fullmatch(r'[a-f0-9]{32}',run) or
            not isinstance(key,str) or not re.fullmatch(r'[a-f0-9]{18}',key) or
            expected is not None and (type(expected) is not int or expected<0)):
        raise ValueError('Некорректный идентификатор карточки или версия поиска.')
    card,sha=_anchor(run,key)
    root=store.DATA/'candidate-deepening-v1'
    path=root/run/key/sha/'session.json'
    if body['action']=='status' and not path.exists():
        return _public(_first(card,sha))
    path.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    with _lock(path.parent/'state.lock'):
        data=_read(path) if path.exists() else _first(card,sha)
        if data['state'] in ACTIVE:
            # A process exit releases both leases. Polling resumes that very revision using the last saved cursor.
            _schedule(root,path,card,_scope(run,card),data,False)
        elif body['action']=='start' and data['can_continue']:
            # Two POSTs from the same view represent the same round. Omitting revision starts the first round only.
            if expected==data['revision'] or expected is None and data['revision']==0:
                if not _schedule(root,path,card,_scope(run,card),data,True):
                    return dict(_public(data),busy=True,message=RETRY)
        return _public(data)
