"""Read-only supplementary reviews. Archived assessments remain immutable."""
from functools import lru_cache
from collections import Counter
import concurrent.futures as cf
import re,datetime,json
import decision_hub as h
import query_engine as q
import review14

def sources(p):
    import cn14,national14
    out=[]
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        jobs={cc:pool.submit(R.wrap(R.call),cc.lower(),'UMIN-CTR' if cc=='JP' else 'NMPA',mod.fetch,p['start'],p['end']) for cc,mod in [('JP',national14),('CN',cn14)] if cc in p.get('countries',[])}
        for cc,f in jobs.items():
            try:
                result=f.result()
                assert isinstance(result['records'],list)
                seen=set();rows=[]
                for r in result['records']:
                    if r.get('country')!=cc or not p['start']<=r['date']<=p['end'] or not r.get('url','').startswith('https://'):continue
                    key=(r['id'],r['date'])
                    if key not in seen:seen.add(key);rows.append(r)
                out.append(dict(result,country=cc,records=rows,retrieved=datetime.datetime.now(datetime.timezone.utc).isoformat()))
            except Exception:
                out.append(dict(country=cc,status='unavailable',source=cc,records=[],notes=['Источник недоступен. Число событий неизвестно.']))
    return out

@lru_cache(maxsize=8)
def matrix(i,stamp,signature):
    d=h.ledger(i);state=h.readpath(d/'status.json')
    groups={};cases={};counts=Counter();errors=[]
    for row in state['rows']:
        k=row['key']
        try:
            a=h.readpath(d/(k+'.json'))
            if a['key']!=k or a.get('input_hash')!=signature:raise ValueError('snapshot mismatch')
            r=review14.review(a)
            cases[k]=r['status']
            flags=set(v['domain'] for v in r['findings'] if v['severity']!='caution')
            if r['metrics']['supported']:flags.add('Парная оценка с интервалом')
            if r['metrics']['linked']:flags.add('Публикация связана с протоколом')
            if r['status']=='conflict':flags.add('Противоречия')
            counts.update(flags)
            for flag in flags:groups.setdefault(flag,[]).append(k)
        except Exception:errors.append(k)
    return dict(groups=groups,cases=cases,counts=dict(Counter(cases.values())),domains=dict(counts.most_common()),errors=errors,total=state['total'])

@lru_cache(maxsize=128)
def rank(payload):
    s=q.model('Select the single most important unresolved question for a pharmaceutical evidence reviewer. Prioritize invalid comparisons and contradictions. Return ONLY the integer index from this list. Never make a treatment recommendation.',payload,16)
    return int(s) if re.fullmatch('[0-9]{1,2}',s or '') else None

def prioritize(a):
    review=review14.review(a)
    fs=review['findings']
    if not fs:return dict(status='empty')
    choices=[v for v in fs if v['severity']=='conflict'] or fs
    items=list({v['code']:v for v in choices}.values())[:10]
    payload=dict(route=a['triage']['bucket'],combined=a['triage'].get('combined'),metrics=review['metrics'],options=[(j+1,f['text'][:190],f['action'][:140]) for j,f in enumerate(items)])
    pick=rank(json.dumps(payload,ensure_ascii=False))
    if not pick or pick>len(items):return dict(status='abstain')
    return dict(status='selected',finding=items[pick-1],options=len(items))

def dispatch(op,b):
    i=b.get('id');d=h.ledger(i)
    if op=='sources':return dict(feeds=sources(q.read(i)['params']))
    if op=='cross':
        s=h.readpath(d/'status.json')
        if s['state'] not in ('done','partial'):raise ValueError('Дождитесь окончания обработки')
        return matrix(i,s['updated'],s['hash'])
    if op=='critic':
        import prism
        return prioritize(prism.get(i,b.get('key')))
    raise ValueError('Неизвестная проверка')

import relay15 as R
