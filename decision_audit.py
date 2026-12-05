"""Read-only policy replay. Never replace an archived dossier or promote an action."""
from collections import Counter
from copy import deepcopy
from functools import lru_cache
import json,re
from decision_policy_v2 import evaluate, KEYS, LABELS
from quality_check import digest

def design(clinical,study):
    m=next((x.get('metrics') or {} for x in clinical if study and x.get('nct')==study),{})
    return m.get('comparator') if type(m.get('comparator')) is bool else None

def strategy(p):
    ok=p.get('reviewer',{}).get('passed') is True
    return dict(stage='Согласованность расчёта стратегий',passed=ok,text=('Веса и интервалы пересчитаны.' if ok else 'Не удалось подтвердить расчёт.')+' Допуск к реализации не выдан. '+str(p.get('review','')))

@lru_cache(maxsize=2048)
def _cached(key):
    a,b=json.loads(key)
    return evaluate(a,b)

def replay(a):
    if not isinstance(a,dict):return a
    from decision_hub import (trace,legacy_research_trace,research_trace,research_trace_nodes,
                             seal_research_trace,RESEARCH_TRACE_SCHEMA,LEGACY_RESEARCH_TRACE_SCHEMA,RESEARCH_TRACE_BINDING,
                             RESEARCH_TRACE_FIELDS)
    error='Расхождение с исходным графом досье'
    evidence=a.get('evidence') or {}
    research=any(key in a for key in RESEARCH_TRACE_FIELDS)
    bound='research_trace' in a or RESEARCH_TRACE_BINDING in evidence
    if 'policy' not in a or not a.get('trace'):
        if research or bound or a.get('version') in ('v5.6-depth.1','v5.6'):raise ValueError(error)
        return a
    try:
        if trace(a)!=a['trace'] or a['metrics']!=a['policy']['metrics']:raise ValueError(error)
        if research or bound:
            if legacy_research_trace(a):
                # Old inline archives may carry only fields their original graph
                # actually hashes. Adding a new unbound extension is corruption,
                # even if the historical core function ignores that extra key.
                nodes=a['trace']['nodes']
                for field in RESEARCH_TRACE_FIELDS:
                    if field in a:
                        matches=[node for node in nodes if node.get('id')==field]
                        if matches!=[dict(id=field,hash=digest(a[field]))]:
                            raise ValueError(error)
            else:
                schema=(a.get('research_trace') or {}).get('schema')
                if schema not in (RESEARCH_TRACE_SCHEMA,LEGACY_RESEARCH_TRACE_SCHEMA):
                    raise ValueError(error)
                binding=dict(schema=schema,nodes=research_trace_nodes(a))
                if (not research or evidence.get(RESEARCH_TRACE_BINDING)!=binding
                        or a.get('research_trace')!=research_trace(a,schema=schema)
                        or a['policy'].get('evidence_hash')!=digest(evidence)):
                    raise ValueError(error)
    except (KeyError,TypeError,AttributeError) as exc:
        raise ValueError(error) from exc
    if 'decision_forecast' in a or 'decision_forecast_inputs' in a:
        from historical_forecast_runtime import verify_card
        verified=verify_card(a)
        if not verified['valid']:raise ValueError('Forecast input replay failed: '+', '.join(verified['errors']))
    # A policy view remains an integrity-checked read-only projection.
    if a.get('policy_view'):return a
    ctx=dict(a['context'],has_control=design(a['clinical'],a['triage']['study']))
    if 'has_control' in a['context'] and ctx==a['context'] and a['policy'].get('method')=='MCDA-v2.1':return a
    p=deepcopy(_cached(json.dumps([a['metrics'],ctx],sort_keys=True)))
    if a.get('commercial'):
        from commercial_bridge import apply_to_policy
        p=apply_to_policy(p,a['commercial'])
    new=dict(a,context=ctx,policy=p,triage=deepcopy(a['triage']))
    if 'unified_decision' in a:
        # Reapply the verified snapshot's vetoes, without rerunning science,
        # replacing evidence or promoting a previously excluded route.
        from unified_decision import _apply_policy, VERSION
        unified=a['unified_decision']
        try:
            if not isinstance(unified,dict) or unified.get('schema')!=VERSION:
                raise ValueError(error)
            _apply_policy(new,unified)
        except (KeyError,TypeError,AttributeError) as exc:
            raise ValueError(error) from exc
        p=new['policy']
    new['checks']=[strategy(p) if x['stage']=='Стратегия' else x for x in a['checks']]
    new['policy_view']=dict(source_hash=a['trace']['hash'],prior_leader=a['policy']['leader'],method='MCDA-v2.1',changed_weights=a['policy']['modifiers']!=p['modifiers'])
    new['trace']=trace(new)
    return seal_research_trace(new) if 'research_trace' in a else new

def audit(path):
    f=path/'status.json';raw=f.read_bytes();s=json.loads(raw)
    if s['state'] not in ('done','partial'):raise ValueError('Дождитесь завершения расчёта')
    count=Counter();filled=Counter();seen=set();bad=[]
    import review12
    for row in s['rows']:
        key=row['key']
        if key in seen or not re.fullmatch('[a-f0-9]{18}',key):raise ValueError('Повтор или ошибка ключа')
        seen.add(key)
        try:
            a=json.loads((path/(key+'.json')).read_bytes())
            if a['key']!=key or a['input_hash']!=s['hash'] or not a.get('trace'):raise ValueError()
            a=replay(a);p=a['policy'];v=a['metrics']
            if set(v)!=set(KEYS):raise ValueError()
            known=[k for k in KEYS if v[k] is not None]
            vals=dict(checked=1,empty=int(not known),leader=int(bool(p['leader'])),robust=int(bool(p['leader'] and p['disagreement']['robust'])),allowed=int(p['implementation']['allowed'] is True),illustrative=int(a['economics'].get('status')=='illustrative'),modified=int(a.get('policy_view',{}).get('changed_weights',False)),profiles=len(p['scenarios']))
            w=review12.attach(a,path.name)
            clinical=w['tasks'][1]['result']
            vals.update(tasks=len(w['tasks']),contrasts=int(bool(clinical['descriptive_count'])),safety=int(bool(clinical['safety'])),linked=int(bool(w['linked'])),cash=w['economy']['checked'],cash_errors=len(w['economy']['errors']))
            filled.update(known);count.update(vals)
        except (OSError,ValueError,KeyError,TypeError,AttributeError):bad.append(key)
    if f.read_bytes()!=raw:raise ValueError('Состав выборки изменился. Повторите проверку.')
    return dict(total=s['total'],reported=s['done'],failed=bad,counts={k:count[k] for k in ('checked','empty','leader','robust','allowed','illustrative','modified','profiles','tasks','contrasts','safety','linked','cash','cash_errors')},criteria=[dict(key=k,label=LABELS[k],count=filled[k]) for k in KEYS],method='MCDA-v2.1',snapshot=digest(s))
