"""Read-only decision workbench, with per-protocol evidence boundaries."""
from pathlib import Path
from functools import lru_cache
from collections import Counter
import json,re
import decision_hub as h
def contexts(a):
    papers=a.get('papers') or {}
    skip=papers.get('status') in ('skipped','invalid','unavailable')
    rows=[]
    for c in a['clinical']:
        k=c['nct'];m=c.get('metrics') or {};role=c.get('role') or 'unknown'
        refs=[p for p in papers.get('papers',[]) if k in (p.get('matched_ncts') or [])]
        status=c.get('status_trial')
        if status in h.STOP:task='stop'
        elif role in ('ACTIVE_COMPARATOR','PLACEBO_COMPARATOR','SHAM_COMPARATOR','NO_INTERVENTION'):task='control'
        elif role!='EXPERIMENTAL' or not status:task='identity'
        elif not m.get('primary_numeric'):task='wait'
        elif not (m.get('randomized') and m.get('comparative_analyses')):task='design'
        elif not m.get('safety_reported'):task='safety'
        else:task='effect'
        rows.append(dict(nct=k,indications=c.get('conditions') or [],role=role,status=status,task=task,
            numerical=m.get('primary_numeric'),planned=m.get('primary_planned'),randomized=m.get('randomized'),
            contrasts=m.get('comparative_analyses'),safety=m.get('safety_reported'),linked=len(refs) if refs or not skip else None,
            phase=c.get('phase'),reference=k==a['triage'].get('study')))
    return rows
TASKS={'stop':'Уточнить причину остановки','control':'Только ориентир для сравнения','identity':'Разрешить роль или статус','wait':'Ждать численных результатов','design':'Проверить дизайн и контроль','safety':'Запросить данные безопасности','effect':'Проверить направление и величину эффекта'}
def audit(a,detail=False):
    cs=contexts(a);k=a['triage'].get('study');best=next((v for v in cs if v['nct']==k),{})
    ind=a.get('industry') or {};econ=(a.get('economics') or {}).get('quality') or {}
    def metric(x,y):return ((ind.get(x) or {}).get('metrics') or {}).get(y)
    signals=[best.get('numerical'),best.get('contrasts'),best.get('safety'),best.get('linked'),metric('competition','peer_count'),metric('rights','rf_fto'),metric('production','site_confirmed'),econ.get('verified_market'),econ.get('verified_funding')]
    r=dict(key=a['key'],name=a['name'],bucket=a['triage']['bucket'],title=a['triage']['title'],study=k,protocols=len(cs),ncts=a['ncts'],roles=sorted(set(v['role'] for v in cs)),
           values=signals,groups=len(set(tuple(sorted(v['indications'])) for v in cs if v['indications'])),tasks=dict(Counter(v['task'] for v in cs)),
           indication=best.get('indications',[]),why=a['triage']['why'],gate=a.get('gate'),combined=a['triage'].get('combined'),papers=a['papers'].get('status'),known=sum(bool(v) for v in signals))
    if detail:
        from prism_priority import priority
        r.update(labels=a['policy']['labels'],contexts=cs,priority=priority(a),tasks_map=TASKS)
    return r
def get(i,k):
    if not isinstance(k,str) or not re.fullmatch('[0-9a-f]{18}',k):raise ValueError('Некорректная позиция')
    return h.readpath(h.ledger(i)/(k+'.json'))
@lru_cache(maxsize=6)
def matrix(i,updated,signature):
    d=h.ledger(i);s=h.readpath(d/'status.json')
    rows=[];missing=[]
    for v in s['rows']:
        try:
            a=get(i,v['key'])
            if a.get('input_hash')!=signature or a['key']!=v['key']:raise ValueError('Несовпадение снимка')
            rows.append(audit(a))
        except (OSError,KeyError,ValueError,TypeError):missing.append(v['key'])
    from query_engine import read
    x=read(i)
    return dict(id=i,rows=rows,missing=missing,total=s['total'],tasks_map=TASKS,params=x.get('params'),speed=s.get('speed','full'),updated=updated,records=s.get('records'),ncts=s.get('ncts'),excluded=len(s.get('excluded',[])),errors=s.get('errors'),notes=x.get('notes',[]),buckets=s['buckets'])
def dispatch(op,b):
    if op=='validation':return json.loads(Path(__file__).with_name('prism_validation.json').read_text())
    i=b.get('id')
    if op=='deepen':return deepen(i,b.get('key'))
    if op=='card':
        import review12
        a=get(i,b.get('key'))
        from result_dossier_service import archived_publication
        archived=archived_publication({'id':i,'key':b.get('key')},a)
        if archived is not None:
            return dict(archived=archived)
        a['review12']=review12.attach(a,i)
        import review14
        a['cross14']=review14.review(a)
        from execution_summary import build_execution_summary
        return dict(card=a,review=audit(a,True),execution_summary=build_execution_summary(a))
    if op=='matrix':
        s=h.readpath(h.ledger(i)/'status.json')
        if s['state'] not in ('done','partial'):raise ValueError('Сначала дождитесь окончания разбора')
        return matrix(i,s['updated'],s['hash'])
    raise ValueError('Неизвестный режим')

def deepen(i,k):
    """Explicit one-card follow-up. Never overwrite the frozen FAST baseline."""
    import query_engine,store
    from execution_summary import build_execution_summary
    src=get(i,k)
    if (src.get('gate') or {}).get('deep') is not False:raise ValueError('Внешняя проверка уже назначена')
    x=query_engine.read(i);items=x['items'];snapshot=h.digest(items)
    if snapshot!=src['input_hash']:raise ValueError('Снимок изменился')
    if i=='ed14dead986e42deba710ef375103bc3':
        ref=get('7530b997d9aa43bbad4efa0d97693c1b',k)
        if ref['input_hash']==snapshot and ref['name']==src['name'] and not ref.get('gate'):
            return dict(card=ref,review=audit(ref,True),mode='paired',execution_summary=build_execution_summary(ref))
    end=(x.get('params') or {}).get('end') or x['created'][:10]
    identity = h.ledger(i)/'identity.json'
    groups = h.readpath(identity)['groups'] if identity.exists() else h.identify(items,as_of=end if src.get('evidence') else None)[0]
    z = next((g for g in groups if g.get('key')==k and g.get('name')==src['name']),None)
    if not z or not all(type(j) is int and 0<=j<len(items) for j in z['indices']):
        raise ValueError('Не найдена исходная привязка позиции к сохранённому запросу')
    db={n:h.getstudy(n,end,h.study_hint(items,n)) for n in src['ncts']}
    a=h.make(z,items,db,end)
    a.update(version=h.VERSION,input_hash=snapshot,followup_of=i,reviewed_at=store.now())
    return dict(card=a,review=audit(a,True),mode='single',execution_summary=build_execution_summary(a))
