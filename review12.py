"""Deterministic review DAG. Separate from screening and from user assumptions."""
from pathlib import Path
from functools import lru_cache
from datetime import datetime,timezone
from quality_check import digest
from prism_priority import priority
import decision_hub as hub
import clinical_review12 as cr
from decision_policy_v2 import evaluate,KEYS
import json,math,re

@lru_cache(None)
def version():
    files=('review12','clinical_review12','clinical_arm_scope','dossier_evidence','review14','prism_priority','decision_hub','decision_policy_v2','decision_audit','decision_econ','decision_integrity')
    code = {f:Path(__file__).with_name(f+'.py').read_text() for f in files}
    return digest([hub.method_manifest()['hash'],code])

def economic_check(e):
    rows=e.get('scenarios',[])
    checked=0;errors=[]
    for z in rows:
        try:
            n=z['eligible']*z['access']*z['share']/12
            volume=sum(n*z['packsPerMonth']*min(t-z['launch']+1,z['duration']) for t in range(z['launch'],13))
            if not math.isclose(volume,z['packs'],abs_tol=1e-7) or not math.isclose(volume*z['price'],z['revenue'],abs_tol=.01):errors.append(z.get('id'))
            else:checked+=1
        except (TypeError,ValueError,KeyError):continue
    from indication_economics import calendar_check
    calendars=[]
    for case in e.get('indication_cases',[]):
        status=calendar_check(case)
        calendars.append(dict(trial_id=case['trial_id'],status=status))
        if status=='checked':checked+=1
        if status=='inconsistent':errors.append(case['trial_id'])
    return dict(checked=checked,total=len(rows)+len(calendars),errors=errors,indication_calendars=calendars,
                verified=e.get('quality',{}).get('verified_market') is True)

def review(a,run,values=None,econ=None,prior=None):
    if values is not None and (type(values)!=dict or set(values)-set(KEYS)):raise ValueError('Неверный сценарий')
    scenario=values is not None or econ is not None
    tasks=[];prev={t['id']:t for t in (prior or {}).get('tasks',[])}
    def step(k,label,deps,inp,fn):
        dep_hash={v:next(t['result_hash'] for t in tasks if t['id']==v) for v in deps}
        h=digest([version(),dep_hash,inp])
        old=prev.get(k)
        same=bool(old and old['input_hash']==h and digest(old['result'])==old['result_hash'])
        result=old['result'] if same else fn()
        tasks.append(dict(id=k,label=label,parents=deps,input_hash=h,result_hash=digest(result),result=result,reused=same))
        return result
    t=a['triage'];k=t['study'];ctx=a['context'];ind=a['industry'];e=a['economics'] if econ is None else econ
    r=step('identity','Идентификация',[],[a['name'],a['roles'],a['inputs'],t],lambda:dict(study=k,combined=t['combined'],role=a['roles'].get(k),bucket=t['bucket'],name=a['name']))
    c=step('clinical','Клинические исходы',['identity'],a['clinical'],lambda:cr.assess(a))
    refs=step('papers','Привязка публикаций',['identity'],a['papers'],lambda:dict(linked=sum(bool(k) and k in x.get('matched_ncts',[]) for x in a['papers'].get('papers',[])),status=a['papers'].get('status')))
    def flag(key,attr):return ind.get(key,{}).get('metrics',{}).get(attr)
    for name,label,attr in [('competition','Сравнение с альтернативами','peer_count'),('rights','Права в РФ','rf_fto'),('production','Подтверждение площадки','site_confirmed'),('regulatory','Регистрация в РФ','rf_registered')]:
        step(name,label,['identity'],ind.get(name),lambda:dict(value=flag(name,attr),metric=attr))
    calc=step('economics','Контроль выручки',['identity'],e,lambda:economic_check(e))
    p=a['policy'] if values is None else evaluate(dict(a['metrics'],**values),ctx,evidence=a.get('evidence'))
    from commercial_bridge import apply_snapshot_policy
    p=apply_snapshot_policy(p,a)
    gaps=step('sensitivity','Чувствительность маршрутов',['identity'],[p,ctx,a['modality']],lambda:priority(dict(a,policy=p)))
    def verify():
        issues=[]
        if t['bucket'] in ('resolve','hold') or r['role']!='EXPERIMENTAL':issues.append('Требуется проверка роли и статуса вмешательства.')
        if r['combined']:issues.append('Отдельный вклад компонента схемы не установлен.')
        if not any(x.get('admissible') for x in c['contrasts']):issues.append('Нет пригодного для отображения численного сравнения с интервалом.')
        if not refs['linked']:issues.append('Нет статьи с идентификатором выбранного протокола в извлечённом наборе.')
        if not flag('competition','peer_count'):issues.append('Сопоставимые альтернативы не установлены.')
        if flag('rights','rf_fto') is not True:issues.append('Нет подтверждения свободы действий в РФ.')
        if flag('production','site_confirmed') is not True:issues.append('Нет подтверждения производственной площадки.')
        if flag('regulatory','rf_registered') is not True:issues.append('Российский регистрационный статус требует проверки.')
        if not calc['verified']:issues.append('Рыночные входы не подтверждены.')
        if calc['errors']:issues.append('Расхождение пересчёта выручки. Использование расчёта приостановлено.')
        if not calc['total'] or calc['checked']<calc['total']:issues.append('Часть сценариев не удалось пересчитать.')
        if not p['reviewer']['passed']:issues.append('Не пройдена проверка весов.')
        return issues
    issues=step('verify','Проверка согласованности',[x['id'] for x in tasks],p['reviewer'],verify)
    def next_action():
        if t.get('action_code')=='verify_protocol_status':return t.get('next_step') or t['change_if']
        if gaps['status']=='gate':return gaps['summary']
        if calc['errors']:return 'Устранить расхождение расчёта выручки.'
        if r['combined']:return 'Выделить сравнение схем с одинаковой фоновой терапией и проверить вклад компонента.'
        if not k:return 'Связать событие с исследованием по показанию и форме выпуска.'
        if not refs['linked'] and not any(x.get('admissible') for x in c['contrasts']):
            return 'Сверить публикацию и таблицы исходов по '+k+'. Оценка эффекта пока отложена.'
        first=next(iter(gaps.get('checks',[])),{})
        return first.get('reason') or gaps['summary']
    action=step('action','Следующая проверка',['verify','sensitivity','clinical','papers','economics','identity'],t,next_action)
    return dict(run=run,key=a['key'],source_hash=a['trace']['hash'],code=version(),scenario=scenario,tasks=tasks,action=action,issues=issues,summary=c['summary'],swing=gaps['summary'],linked=refs['linked'],economy=calc,leader=p['leader'],robust=p['disagreement']['robust'],allowed=False,at=datetime.now(timezone.utc).isoformat())

def attach(a,i):
    folder=hub.ledger(i)/'review12'/version()
    if not re.fullmatch('[a-f0-9]{18}',a['key']):raise ValueError('Неверный ключ')
    f=folder/(a['key']+'-'+a['trace']['hash']+'.json')
    if f.exists():
        try:
            cached=json.loads(f.read_bytes());v=cached['value']
            if digest(v)==cached['hash'] and v['source_hash']==a['trace']['hash'] and v['run']==i and v['code']==version():return v
        except (ValueError,KeyError,TypeError):pass
    out=review(a,i)
    if not a.get('version') or a['version']==hub.VERSION:
        hub.save(f,dict(value=out,hash=digest(out)))
    return out

def whatif(i,a,b):
    from decision_econ import analyze_card
    values=b.get('values');inputs=b.get('inputs')
    if inputs is not None and not isinstance(inputs,dict):raise ValueError('Неверная экономика')
    e=analyze_card(a,inputs,i) if inputs is not None else None
    base=attach(a,i)
    v=review(a,i,values,e,base)
    result=dict(work=v,base_leader=base['leader'])
    if values is not None:
        from commercial_bridge import apply_snapshot_policy
        p=evaluate(dict(a['metrics'],**values),a['context'],evidence=a.get('evidence'))
        result['policy']=apply_snapshot_policy(p,a)
    if e is not None:result['economics']=e
    return result
