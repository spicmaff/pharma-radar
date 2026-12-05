"""Independent FULL literature budgets with shared registry transport and resumable source pages."""
from collections import OrderedDict
from copy import deepcopy
from hashlib import sha256
import json
from threading import Lock
from time import monotonic

import decision_lit_search as lit

_PAGE=32
_MAX_PAGES=3
_MAX_RECORDS=160
_REGISTRY_PAGE=32
_PAGE_CACHE=OrderedDict()
_CACHE_LOCK=Lock()
_STRIPES=[Lock() for _ in range(37)]
_POLICY='candidate-pages/1'

def _budget(requests,seconds):
    b=lit._Budget('full')
    b.limits=dict(b.limits,max_requests=requests,deadline_s=seconds)
    b.until=b.started+seconds
    return b

def _fingerprint(stage,plan,end):
    public=[stage,plan['ncts'] if stage=='registry' else sorted(plan['names']),
            [] if stage=='registry' else sorted(plan['terms']),bool(plan.get('title_only')),
            sorted(plan['ncts']) if plan.get('paired') else [],bool(plan.get('safety')),end]
    return sha256(json.dumps(public,separators=(',',':')).encode()).hexdigest()[:20]

def _source_page(budget,provider,stage,plan,end,limit,offset,cursor,pending,total,local):
    wire=dict(plan,_paging=True,_offset=offset,_cursor=cursor,_pending_ids=pending,_total=total)
    key=(lit._read,provider,lit._query(provider,stage,wire,end),end,limit,offset,cursor)
    lock=_STRIPES[hash(key)%len(_STRIPES)]
    if not lock.acquire(timeout=max(0,budget.until-monotonic())):
        raise lit._BudgetExhausted('cache_wait')
    try:
        if key in local:
            return local[key],True
        with _CACHE_LOCK:
            saved=_PAGE_CACHE.get(key)
            if saved and monotonic()-saved[0]<900:
                _PAGE_CACHE.move_to_end(key)
                return saved[1],True
        try:
            rows,hits,asked=lit._read(budget,provider,stage,wire,end,limit)
        except lit.ql._ERRORS as exc:
            reason='budget' if isinstance(exc,lit._BudgetExhausted) or monotonic()>=budget.until else lit.dp._failure_reason(exc)
            # Share a failed transport inside this batch only. Future runs may try it again.
            val=dict(error=reason)
            if reason!='budget':
                local[key]=val
            return val,False
        value=dict(rows=rows,hits=hits,asked=asked,cursor=wire.get('_next_cursor'),pending=wire.get('_next_ids',[]))
        local[key]=value
        if asked==len(rows):
            with _CACHE_LOCK:
                _PAGE_CACHE[key]=(monotonic(),value)
                _PAGE_CACHE.move_to_end(key)
                while len(_PAGE_CACHE)>96:
                    _PAGE_CACHE.popitem(last=False)
        return value,False
    finally:
        lock.release()

def _stream(stage,strategy,plan,end):
    return dict(stage=stage,strategy=strategy,plan=plan,key=_fingerprint(stage,plan,end),
                offset=0,cursor=None,pending=[],hits=None,provider=None,pages=0,ended=False,error=None)

def _log_page(stream,budget,end,local,remaining,*,shared=False):
    stage=stream['stage']; offset=stream['offset']; previous_provider=stream['provider']
    info=dict(stage=stage,strategy=stream['strategy'],query_id=stream['key'],provider=None,page=stream['pages']+1,
              offset=offset,next_offset=offset,screened=0,total_hits=stream['hits'],status='unavailable',
              remaining=None,attempts=[],errors=[],cached=False,shared=shared,limit=min(_PAGE,remaining))
    if remaining<1:
        info.update(status='budget',reason='record_limit')
        return info,[]
    providers=[previous_provider] if previous_provider else ['PubMed','Europe PMC']
    for provider in providers:
        size=min(remaining,16 if provider=='Europe PMC' else _PAGE)
        plan=stream['plan']
        info.update(provider=provider,query=lit._query(provider,stage,plan,end),limit=size)
        info['attempts'].append(provider)
        try:
            value,cached=_source_page(budget,provider,stage,plan,end,size,offset,stream['cursor'],stream['pending'],stream['hits'],local)
        except lit.ql._ERRORS as exc:
            value=dict(error='budget' if isinstance(exc,lit._BudgetExhausted) else lit.dp._failure_reason(exc))
            cached=False
        if value.get('error'):
            code=value['error']
            info['errors'].append(dict(stage=stage,provider=provider,reason=code))
            info.update(status='budget' if code=='budget' else 'unavailable',cached=cached)
            continue
        rows,hits,asked=value['rows'],value['hits'],value['asked']
        missing=max(0,asked-len(rows))
        if missing:
            info['errors'].append(dict(stage=stage,provider=provider,reason='missing_records',count=missing))
        advance=offset+asked
        left=max(0,hits-advance)
        stalled=bool(left and (not asked or (provider=='Europe PMC' and (not value['cursor'] or value['cursor']==stream['cursor']))))
        window=bool(left and provider=='PubMed' and advance>=10000)
        if window:
            info['errors'].append(dict(stage=stage,provider=provider,reason='provider_window'))
        if stalled:
            info['errors'].append(dict(stage=stage,provider=provider,reason='cursor_stalled'))
        info.update(status='partial' if missing or stalled or window else 'ok' if rows else 'empty',
                    total_hits=hits,screened=len(rows),missing=missing,cached=cached,truncated=bool(left),
                    next_offset=advance,remaining=left)
        stream.update(provider=provider,offset=advance,cursor=value['cursor'],pending=value['pending'],hits=hits,
                      pages=stream['pages']+1,ended=not left or stalled or window,error='provider_window' if window else 'cursor_stalled' if stalled else None)
        return info,rows
    stream.update(error=info['status'],ended=True)
    return info,[]

def _state(spec,end,grouped,budget):
    return dict(schema='dossier-literature/2',mode='full',requested_mode=spec.get('requested_mode','full'),
                effective_mode='full',scope='batch' if grouped else 'candidate',cutoff=end,stages=[],errors=[],
                registry_terms=[],product_terms=spec['names'],condition_terms=spec['search_terms'],
                limits=dict(max_requests=budget.limits['max_requests'],max_records=_MAX_RECORDS,deadline_s=budget.limits['deadline_s'],
                            ncts_per_candidate=lit._LIMITS['full']['ncts'],ncts_per_group=lit._LIMITS['full']['group_ncts'],
                            ui_page_size=lit._LIMITS['full']['show'],article_retention='all_matched',pages_per_query=_MAX_PAGES),
                complete=True,truncated=False,shared_candidates=1,curated_protocol_sources=0)

def _known_records(records,rows):
    for row in rows:
        key=row.get('pmid')
        if key and (key not in records or row.get('registry') and not records[key].get('registry')):
            records[key]=row

def _capture(search,stream,budget,end,records,local,cap):
    offset=stream['offset']
    log,rows=_log_page(stream,budget,end,local,cap)
    # A provider cursor may move while still repeating the same page. Never loop on it.
    signature=tuple(r['pmid'] for r in rows if r.get('pmid'))
    if offset and signature and signature==stream.get('signature'):
        log['status']='partial'
        log['errors'].append(dict(stage=stream['stage'],provider=log['provider'],reason='duplicate_page'))
        stream.update(ended=True,error='duplicate_page',offset=offset)
        log.update(next_offset=offset,remaining=max(0,(stream['hits'] or 0)-offset))
    if signature:
        stream['signature']=signature
    _known_records(records,rows)
    search['stages'].append(log)
    search['errors'].extend(log['errors'])
    if log['status'] in ('partial','unavailable','budget'):
        search['complete']=False
    if stream['stage']=='registry' and log['status'] in ('empty','ok','partial'):
        search['registry_terms']=lit._uniq(search['registry_terms']+stream['plan']['ncts'])
    return log

def _resume(stream):
    remaining=max(0,stream['hits']-stream['offset']) if stream['hits'] is not None else None
    return dict(stage=stream['stage'],strategy=stream['strategy'],query_id=stream['key'],provider=stream['provider'] or 'PubMed',
                next_offset=stream['offset'],cursor=stream['cursor'],page=stream['pages']+1,remaining=remaining,
                ncts=stream['plan']['ncts'] if stream['plan'].get('paired') else [],
                title_only=bool(stream['plan'].get('title_only')),safety=bool(stream['plan'].get('safety')),
                last_page_ids=list(stream.get('signature') or []),
                exhausted=stream['ended'] and not stream['error'],error=stream['error'])

def _spec_plan(spec):
    return dict(ncts=spec['ncts'],names=spec['names'],terms=spec['search_terms'])

def _protocol(spec,search,budget,records,end,limit,local,*,start_offset=0,target_ncts=None,max_pages=2,previous_ids=None):
    extra=lit.protocol.curated(spec['all_ncts'],end)
    search['curated_protocol_sources']=len(extra)
    scanned=[];resume=None;prior=set(previous_ids or [])
    wanted=list(target_ncts or [])
    if not wanted and spec['ncts'] and (not spec['names'] or spec['kind']=='cell'):
        linked={n for r in records.values() for n in list(r.get('registry',[]))+lit.dp._NCT.findall(r.get('title','')+' '+r.get('abstract',''))}
        wanted=[n for n in spec['ncts'] if n not in linked]
    offset=start_offset
    for page in range(max_pages if wanted else 0):
        size=min(4,limit-len(scanned))
        key=('PMC',tuple(wanted),end,size,offset)
        log=dict(stage='protocol_fulltext',strategy='exact_nct_in_body',provider='PMC',query=lit.protocol.term(wanted),
                 status='budget',screened=0,total_hits=None,limit=size,page=page+1+start_offset//4,offset=offset,
                 attempts=[],errors=[],cached=False,shared=False)
        search['stages'].append(log)
        try:
            if key in local:
                response=local[key];log['cached']=True
            elif size<1 or budget.requests+2>budget.limits['max_requests'] or monotonic()>=budget.until:
                raise lit._BudgetExhausted('protocol')
            else:
                log['attempts'].append('PMC')
                args=(budget,wanted,end,size)
                response=lit.protocol.fetch(*args,offset=offset) if offset else lit.protocol.fetch(*args)
                local[key]=response
            rows,hits,ids,missing=response
            extra.extend(rows)
            fresh=set(ids)-set(scanned)-prior
            duplicate=bool(ids and not fresh)
            scanned.extend(ids)
            advance=offset if duplicate else offset+len(ids)+missing
            left=max(0,hits-advance)
            stalled=duplicate or bool(left and advance<=offset)
            log.update(status='partial' if missing or stalled else 'ok' if ids else 'empty',screened=len(ids),total_hits=hits,
                       next_offset=advance,remaining=left,missing=missing,truncated=bool(left),protocol_links=len(rows))
            resume=(dict(stage='protocol_fulltext',strategy='exact_nct_in_body',provider='PMC',ncts=wanted,
                         next_offset=advance,remaining=left,page=log['page']+1,last_page_ids=list(ids)) if left and not stalled else None)
            if missing or stalled:
                issue=dict(stage='protocol_fulltext',provider='PMC',reason='duplicate_page' if duplicate else 'missing_records' if missing else 'cursor_stalled',count=missing)
                search['errors'].append(issue)
                log['errors'].append(issue)
            offset=advance
        except lit.ql._ERRORS as exc:
            exhausted=isinstance(exc,lit._BudgetExhausted)
            log['status']='budget' if exhausted else 'unavailable'
            search['errors'].append(dict(stage='protocol_fulltext',provider='PMC',reason='budget' if exhausted else lit.dp._failure_reason(exc)))
        if log['status'] not in ('ok','empty'):
            search['complete']=False
        if not resume or log['status'] not in ('ok','empty'):
            break
    if resume:
        search['truncated']=True
    return extra,scanned,resume


def _room(search):
    return max(0,search['limits']['max_records']-sum(log['screened'] for log in search['stages']))

def _scope_key(spec,end):
    fields=[spec['candidate_id'],spec['names'],spec['all_ncts'],spec['label'],spec['terms'],spec['cohort_status'],end]
    return sha256(json.dumps(fields,sort_keys=True,ensure_ascii=True).encode()).hexdigest()[:24]

def _token(depth):
    cursors=depth.get('continuations') or []
    if not cursors:
        return None
    marks=[(r.get('query_id'),r['stage'],r.get('ncts',[]),r.get('next_offset'),r.get('cursor')) for r in cursors]
    value=[_POLICY,depth.get('scope_key'),marks]
    return sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()



def _run_candidate(spec,end,shared,local,grouped):
    lim=lit._LIMITS['full']
    small=not grouped
    budget=_budget(18 if small else lim['max_requests'],80 if small else lim['deadline_s'])
    search=_state(spec,end,grouped,budget)
    if small:
        search['limits'].update(max_records=384,pages_per_query=10)
    pages_allowed=search['limits']['pages_per_query']
    records={};protocol_ids=[];extra=[];streams=[]
    shared_req=0; shared_screened=0
    scoped=_spec_plan(spec)
    need_registry=bool(spec['ncts'])
    if shared:
        group_log,group_rows,group_terms,shared_req,group_size=shared
        search['shared_candidates']=group_size
        search['stages'].append(deepcopy(group_log))
        search['errors'].extend(group_log['errors'])
        _known_records(records,group_rows)
        shared_screened=len(records)
        if group_log['status'] in ('ok','empty','partial'):
            search['registry_terms']=[n for n in spec['ncts'] if n in group_terms]
        need_registry=need_registry and (group_log['status'] not in ('ok','empty') or bool(group_log['remaining']) or
                                           not set(spec['ncts'])<=set(search['registry_terms']))
    if need_registry:
        streams.append(_stream('registry','identifiers',scoped,end))
    if spec['names']:
        streams.append(_stream('product_condition','candidate_names_and_population',scoped,end))
    for stream in streams:
        _capture(search,stream,budget,end,records,local,_room(search))
    extra,protocol_ids,protocol_resume=_protocol(spec,search,budget,records,end,_room(search),local)

    # Every name has its own first page. When it yields no attributable report, try a
    # more specific title search before using the remaining pages of a broad result.
    has_candidate=any(lit._classify(spec,row,end)[1] is None for row in records.values())
    product=next((x for x in streams if x['stage']=='product_condition'),None)
    if (product and not product['ended'] and product['hits'] and product['hits']>product['offset'] and not has_candidate and spec['search_terms']
            and budget.requests+2<=lim['max_requests'] and _room(search)>0):
        focused=_stream('product_condition','candidate_title',dict(scoped,title_only=True),end)
        streams.append(focused)
        _capture(search,focused,budget,end,records,local,_room(search))

    # Round-robin continuation prevents a widely published drug from starving its registry query.
    while budget.requests<budget.limits['max_requests'] and monotonic()<budget.until:
        active=[s for s in streams if not s['ended'] and s['pages']<pages_allowed]
        room=_room(search)
        if not active or room<=0:
            break
        for stream in active:
            room=_room(search)
            if room<1 or budget.requests>=budget.limits['max_requests'] or monotonic()>=budget.until:
                break
            _capture(search,stream,budget,end,records,local,room)
    continuations=[_resume(s) for s in streams if (s['hits'] is not None and s['offset']<s['hits'] and not s['error'])
                   or s['error'] in ('unavailable','budget')]
    if protocol_resume:
        continuations.append(protocol_resume)
    unread_errors=sum(max(0,(s['hits'] or 0)-s['offset']) for s in streams if s['error'] in ('duplicate_page','cursor_stalled','provider_window'))
    if not protocol_resume:
        last_protocol=next((log for log in reversed(search['stages']) if log['stage']=='protocol_fulltext'),{})
        if last_protocol.get('status')=='partial':
            unread_errors+=max(0,last_protocol.get('remaining') or 0)
    remaining=unread_errors+sum(x['remaining'] or 0 for x in continuations)
    unknown_queries=lit._uniq([s['key'] for s in streams if s['error'] or s['hits'] is None]+[
        log.get('query_id') or log.get('stage') for log in search['stages']
        if not log.get('shared') and log.get('status') in ('partial','unavailable','budget')])
    uncertain=bool(unknown_queries)
    stop=('deadline' if monotonic()>=budget.until else 'request_limit' if continuations and budget.requests>=budget.limits['max_requests']
          else 'record_limit' if continuations and not _room(search) else 'page_limit' if continuations
          else 'source_error' if uncertain or not search['complete'] else 'exhausted')
    # A shared query may be truncated even though all candidate-specific queries were exhausted.
    search['truncated']|=bool(continuations) or uncertain
    search.update(requests=budget.requests,screened=len(set(records)|set(protocol_ids)),candidate_screened=len(records),
                  protocol_fulltexts_screened=len(protocol_ids),elapsed_ms=round((monotonic()-budget.started)*1000))
    search['depth']=dict(policy=_POLICY,unit='candidate',tier='individual' if small else 'portfolio',scope_key=_scope_key(spec,end),
                        requests=budget.requests,max_requests=budget.limits['max_requests'],
                        shared_requests=shared_req,shared_screened=shared_screened,
                        cache_hits=sum(bool(x.get('cached')) for x in search['stages'] if not x.get('shared')),
                        pages=sum(x.get('status') in ('ok','empty','partial') for x in search['stages'] if not x.get('shared')),
                        query_plan=[dict(stage=s['stage'],strategy=s['strategy'],query_id=s['key']) for s in streams],
                        remaining=remaining,remaining_unknown=uncertain,unknown_queries=unknown_queries,uncursored_remaining=unread_errors,stop_reason=stop,continuations=continuations,
                        seen_pmids=sorted(records),protocol_ids=sorted(protocol_ids),exhaustive=not continuations and not uncertain and search['complete'])
    search['depth']['resume_token']=_token(search['depth'])
    return lit._attach(spec,records,search,lim['show'],extra)

def run(specs,end,grouped=True):
    local={};shared=None;out={};equivalent={}
    if grouped and len(specs)>1:
        plan=lit._plan(specs,lit._LIMITS['full'])
        if plan['ncts']:
            transport=_budget(3,12)
            stream=_stream('registry','shared_identifiers',plan,end)
            log,rows=_log_page(stream,transport,end,local,_REGISTRY_PAGE,shared=True)
            shared=log,rows,plan['ncts'],transport.requests,len(specs)
    for key,spec in specs.items():
        identity=json.dumps(spec,sort_keys=True,ensure_ascii=True)
        if identity in equivalent:
            result=deepcopy(equivalent[identity])
            result['search']['requests']=0
            result['search']['depth'].update(requests=0,reused_candidate_result=True)
        else:
            result=_run_candidate(spec,end,shared,local,grouped)
            equivalent[identity]=result
        out[key]=result
    return out

def _metric_counts(papers):
    m=dict(papers=len(papers),linked=0,reviews=0,other_trials=0,other=0,condition_matches=0,primary_candidates=0,negative_reports=0)
    for p in papers:
        m[{'linked':'linked','review':'reviews','other_trial':'other_trials','other':'other'}.get(p.get('kind'),'other')]+=1
        m['condition_matches']+=int(bool(p.get('condition_matches')))
        m['primary_candidates']+=int(p.get('relationship')=='primary_candidate')
        m['negative_reports']+=int(p.get('outcome_signal')=='explicit_negative')
    return m

def _merge_papers(previous,added):
    papers=list(previous)
    seen={p['id'] for p in previous if p.get('id')}
    for p in added:
        if p['id'] not in seen:
            papers.append(p);seen.add(p['id'])
    return papers

def deepen(papers,scope,clinical,gap,*,budget=None,checkpoint_only=False):
    """Continue one known cursor or use a distinct exact-candidate verification query."""
    result=deepcopy(papers or {})
    old=result.get('search') or {}
    depth=deepcopy(old.get('depth') or {})
    question=scope.get('query') or {};name=(scope.get('candidate') or {}).get('name') or ''
    code=gap.get('code','') if isinstance(gap,dict) else str(gap or '')
    target=gap.get('nct') if isinstance(gap,dict) else None
    b=budget or _budget(4,22)
    entered=b.requests;started=monotonic()
    def finish(status,reason,new=(),log=None):
        logs=[log] if log else []
        result['deepening']=dict(status=status,reason=reason,gap=code,nct=target,requests=b.requests-entered,
                                 requested_mode=question.get('mode'),effective_mode=lit._SEARCH_BUDGET_MODE.get(question.get('mode')),
                                 elapsed_ms=round((monotonic()-started)*1000),new_refs=len(new),source_ids=list(new),
                                 cache_hits=sum(bool(x.get('cached')) for x in logs),provider=(log or {}).get('provider'),
                                 pages=logs,remaining=depth.get('remaining'),remaining_unknown=depth.get('remaining_unknown',True))
        return result
    if lit._SEARCH_BUDGET_MODE.get(question.get('mode'))!='full':
        return finish('skipped','fast_mode' if question.get('mode')=='fast' else 'unsupported_mode')
    if code not in ('protocol_verification','cohort_scope','primary_publication','incomplete_search','safety_evidence'):
        return finish('skipped','unsupported_gap')
    end=old.get('cutoff') or question.get('end')
    try:
        if lit.ql._day(end)!=lit.ql._day(question.get('end')):
            return finish('skipped','cutoff_mismatch')
        spec=lit._prepare(dict(name=(result.get('term') or name),ncts=scope.get('ncts') or [],conditions=scope.get('conditions') or [],scope=scope),lit._LIMITS['full'])
    except (TypeError,ValueError):
        return finish('skipped','invalid_scope')
    if depth.get('scope_key') and depth['scope_key']!=_scope_key(spec,end):
        return finish('skipped','scope_mismatch')
    if target and target not in spec['all_ncts']:
        return finish('skipped','outside_scope')
    plan=_spec_plan(spec)
    clinical_ids=lit._uniq(row.get('nct') for row in clinical or [] if isinstance(row,dict) and row.get('nct') in spec['ncts'])
    targets=[target] if target else clinical_ids or spec['ncts']
    base=_stream('registry','identifiers',plan,end)
    prod=_stream('product_condition','candidate_names_and_population',plan,end)
    title=_stream('product_condition','candidate_title',dict(plan,title_only=True),end)
    options=[base,prod,title]
    saved=depth.get('continuations') or []
    # Rebuild from validated public scope. Stored query strings are never sent to any provider.
    safety=code=='safety_evidence'
    focused=dict(plan,ncts=targets,paired=True,title_only=code=='primary_publication',safety=safety)
    directed=_stream('product_condition','candidate_safety' if safety else 'candidate_and_protocol',focused,end)
    options.append(directed)
    if checkpoint_only:
        for record in saved:
            subset=record.get('ncts') or []
            if record.get('strategy') in ('candidate_safety','candidate_and_protocol') and isinstance(subset,list) and subset and set(subset)<=set(spec['ncts']):
                replay=dict(plan,ncts=subset,paired=True,title_only=bool(record.get('title_only')),safety=record['strategy']=='candidate_safety')
                options.append(_stream('product_condition',record['strategy'],replay,end))
    matching=[(s,r) for s in options for r in saved if s['key']==r.get('query_id') and r.get('provider') in ('PubMed','Europe PMC')
              and isinstance(r.get('next_offset'),int) and 0<=r['next_offset'] and (r['provider']=='Europe PMC' or r['next_offset']<10000)
              and ((r.get('remaining') or 0)>0 or r.get('error') in ('unavailable','budget'))]
    pmc=next((r for r in saved if r.get('stage')=='protocol_fulltext' and r.get('provider')=='PMC'
              and isinstance(r.get('next_offset'),int) and 0<r['next_offset']<10000 and isinstance(r.get('ncts'),list)
              and r['ncts'] and set(r['ncts'])<=set(spec['ncts']) and (not target or target in r['ncts'])),None)
    strict=bool(target and code in ('cohort_scope','protocol_verification','primary_publication','safety_evidence'))
    if strict:
        matching=[(s,r) for s,r in matching if s['key']==directed['key'] or s['stage']=='registry' and s['plan']['ncts']==[target]]
    if safety:
        matching=[(s,r) for s,r in matching if s['key']==directed['key']]
    data={};session=_state(spec,end,False,b);session['registry_terms']=[]
    used_pmc=bool(pmc and not safety and ((checkpoint_only and saved[0]==pmc) or code=='protocol_verification' or not spec['names'] or not matching and not strict))
    protocol_ids=[];protocol_rows=[];unverified_history=None
    if used_pmc:
        signature=pmc.get('last_page_ids')
        valid_signature=(isinstance(signature,list) and 0<len(signature)<=4 and
                         all(isinstance(v,str) and (lit._NUMERIC.fullmatch(v) or
                             v.startswith('PMC') and lit._NUMERIC.fullmatch(v[3:])) for v in signature))
        if not valid_signature:
            unverified_history='legacy_checkpoint:protocol_fulltext'
        protocol_rows,protocol_ids,resume=_protocol(spec,session,b,data,end,4,{},
                      target_ncts=pmc['ncts'],start_offset=pmc['next_offset'],max_pages=1,
                      previous_ids=signature if valid_signature else None)
        log=session['stages'][-1]
        new_saved=[c for c in saved if c!=pmc]
        if resume:
            new_saved.append(resume)
    else:
        use=None
        if matching:
            preferred='registry' if code in ('cohort_scope','protocol_verification','primary_publication') else 'product_condition'
            use,resume=(min(matching,key=lambda pair:saved.index(pair[1])) if checkpoint_only else
                        next(((s,r) for s,r in matching if s['stage']==preferred),matching[0]))
            cursor=resume.get('cursor')
            if use and resume['next_offset'] and resume['provider']=='Europe PMC' and (not isinstance(cursor,str) or not 1<=len(cursor)<=1500 or not cursor.isprintable()):
                use=None
            if use:
                use.update(provider=resume['provider'] if resume['next_offset'] else None,offset=resume['next_offset'],pages=resume.get('page',2)-1,cursor=cursor)
                signature=resume.get('last_page_ids')
                valid_signature=(isinstance(signature,list) and 0<len(signature)<=_PAGE
                                 and all(isinstance(v,str) and lit._NUMERIC.fullmatch(v) for v in signature))
                if valid_signature:
                    use['signature']=tuple(signature)
                elif resume['next_offset']:
                    # Old checkpoints remain resumable, but cannot prove the previous
                    # page was not repeated. Keep that uncertainty through later rounds.
                    unverified_history='legacy_checkpoint:'+use['key']
        if use is None:
            if checkpoint_only:
                return finish('skipped','no_valid_checkpoint')
            if not spec['names'] or not targets:
                return finish('skipped','no_distinct_query')
            use=directed
            if any(s.get('query_id')==use['key'] for s in (old.get('stages') or [])):
                return finish('skipped','distinct_query_exhausted')
        log=_capture(session,use,b,end,data,{},_PAGE)
        new_saved=[c for c in saved if c.get('query_id')!=use['key']]
        if use['hits'] is not None and use['offset']<use['hits'] and not use['error']:
            new_saved.append(_resume(use))
    if log['status'] in ('unavailable','budget') or log.get('status')=='partial' and not (data or protocol_rows):
        return finish('unavailable',log['status'],log=log)
    extra=lit._attach(spec,data,session,_PAGE,protocol_rows)
    if strict:
        extra['papers']=[p for p in extra.get('papers',[]) if target in p.get('matched_ncts',[])]
        extra['protocol_papers']=[p for p in extra.get('protocol_papers',[]) if target in p.get('matched_ncts',[])]
    already=set(depth.get('seen_pmids',[]))
    fresh=[p for p in extra.get('papers',[]) if p.get('pmid') not in already]
    oldrefs={p.get('id') for p in [*result.get('papers',[]),*result.get('protocol_papers',[])]}
    result['papers']=_merge_papers(result.get('papers',[]),fresh)
    result['metrics']=_metric_counts(result['papers'])
    result['protocol_papers']=_merge_papers(result.get('protocol_papers',[]),extra.get('protocol_papers',[]))
    result['reported_observations']=lit.protocol.reported_observations(result['protocol_papers'])
    source_ids=[p['id'] for p in [*result['papers'],*result['protocol_papers']] if p.get('id') not in oldrefs]
    if fresh:
        result['sources']=_merge_papers(result.get('sources',[]),[dict(id=p['id'],label=p['title'],url=p['url'],date=p['date']) for p in fresh])
        result['status']='ok'
        result['text']=f"Проверено досье по препарату {name}. Показано публикаций — {len(result['papers'])}. "+result['papers'][0].get('evidence','')
    elif result['protocol_papers'] and not result['papers']:
        result['status']='registry_only'
    log_query=log.get('query_id') or log['stage']
    unknown=set(depth.get('unknown_queries') or [])
    unknown.discard(log_query)
    if unverified_history:
        unknown.add(unverified_history)
        log['errors'].append(dict(stage=log['stage'],provider=log['provider'],reason='legacy_checkpoint_without_page_signature'))
    if log['status']=='partial':
        unknown.add(log_query)
    uncursored=depth.get('uncursored_remaining',0)
    if log['status']=='partial' and log.get('remaining') and not any(c.get('query_id')==log.get('query_id') for c in new_saved):
        uncursored+=log['remaining']
    depth.update(continuations=new_saved,remaining=uncursored+sum(c.get('remaining') or 0 for c in new_saved),
                 uncursored_remaining=uncursored,unknown_queries=sorted(unknown),
                 seen_pmids=sorted(already|set(data)),protocol_ids=sorted(set(depth.get('protocol_ids',[]))|set(protocol_ids)),
                 remaining_unknown=bool(unknown))
    depth['exhaustive']=not new_saved and not depth['remaining_unknown']
    if depth['exhaustive']:
        depth['stop_reason']='exhausted'
    depth['resume_token']=_token(depth)
    old=dict(old);old['depth']=depth;old['complete']=not depth['remaining_unknown']
    old['stages']=[*(old.get('stages') or []),log]
    old['screened']=len(set(old.get('depth',{}).get('protocol_ids',[]))|set(depth['seen_pmids']))
    old['matched']=old.get('matched',0)+len(fresh)
    old['protocol_only']=len(result['protocol_papers'])
    old['displayed']=len(result['papers'])
    result['search']=old
    return finish('found' if source_ids else 'no_new','continued_page' if log.get('offset') else 'targeted_protocol_query',source_ids,log)


def continue_candidate(scope,previous_search,cursor=None,*,max_pages=3):
    """Advance a serializable per-candidate checkpoint without editing the original card."""
    value=deepcopy(previous_search or {})
    old=(value.get('search') or {}).get('depth') or {}
    previous=old.get('resume_token')
    b=_budget(6,35)
    before={p.get('id') for p in [*value.get('papers',[]),*value.get('protocol_papers',[])]}
    logs=[];status='advanced';reason='page_budget'
    requested_mode=(scope.get('query') or {}).get('mode')
    if lit._SEARCH_BUDGET_MODE.get(requested_mode)!='full':
        status,reason='skipped','fast_mode' if requested_mode=='fast' else 'unsupported_mode'
    elif old.get('policy')!=_POLICY or not old.get('scope_key') or type(max_pages) is not int or not 1<=max_pages<=3:
        status,reason='invalid','no_checkpoint_or_invalid_page_count'
    elif cursor is not None and (not isinstance(cursor,str) or cursor!=previous):
        status,reason='stale_cursor','checkpoint_changed'
    elif not previous:
        status,reason=('unavailable','source_without_resumable_cursor') if old.get('remaining_unknown') or old.get('remaining') else ('exhausted','no_stored_cursor')
    else:
        for _ in range(max_pages):
            if b.requests>=b.limits['max_requests'] or monotonic()>=b.until:
                reason='request_or_time_budget'; break
            follow=deepen(value,scope,[],dict(code='incomplete_search'),budget=b,checkpoint_only=True)
            outcome=follow['deepening']
            logs.extend(outcome['pages'])
            if outcome['status'] in ('skipped','unavailable'):
                status,reason=('unavailable' if outcome['status']=='unavailable' else 'invalid'),outcome['reason']
                if len(logs)>len(outcome['pages']):
                    status='advanced'
                break
            value=follow
            if not value['search']['depth'].get('resume_token'):
                known=value['search']['depth']
                if known.get('remaining_unknown') or known.get('remaining'):
                    status,reason='advanced','no_further_valid_cursor'
                else:
                    status,reason='exhausted','planned_sources_exhausted'
                break
    depth=(value.get('search') or {}).get('depth') or {}
    sources=lit._uniq(p.get('id') for p in [*value.get('papers',[]),*value.get('protocol_papers',[])] if p.get('id') not in before)
    value['continuation']=dict(status=status,reason=reason,previous_token=previous,next_token=depth.get('resume_token'),
                               requested_mode=requested_mode,effective_mode=lit._SEARCH_BUDGET_MODE.get(requested_mode),
                               more=bool(depth.get('resume_token')),requests=b.requests,max_requests=b.limits['max_requests'],
                               elapsed_ms=round((monotonic()-b.started)*1000),pages=logs,new_refs=len(sources),source_ids=sources,
                               cache_hits=sum(bool(x.get('cached')) for x in logs),remaining=depth.get('remaining'),
                               remaining_unknown=depth.get('remaining_unknown',True) or status=='unavailable')
    return value
