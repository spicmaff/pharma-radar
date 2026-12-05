"""Deterministic screening of public registry metadata. No external model."""
import json,hashlib
from pathlib import Path
from collections import Counter
RULE='fast-2'
STOP={'TERMINATED','SUSPENDED','WITHDRAWN'}
REASONS={'early_first':'Первое раскрытие протокола ранней фазы с экспериментальным вмешательством','reg':'Регистрационное событие','results':'Результаты в реестре','conflict':'Смешанные роли или статусы','control':'Только сравнение','stop':'Все протоколы остановлены','unknown':'Требуется уточнить роль','missing':'Неполный протокол','wait':'Пока без результатов'}
def screen(key,events,roles,clinical):
    statuses=[s.get('status_trial') or e.get('status') for s,e in [(s,next((v for v in events if v.get('nct')==s.get('nct')),{})) for s in clinical]]
    rr=set(roles.values())
    if any(e.get('event')=='regulatory' for e in events):code='reg'
    elif any(e.get('event')=='trial_results' for e in events) or any(s.get('primary') or (s.get('metrics') or {}).get('primary_reported') for s in clinical):code='results'
    elif len(rr)>1 or any(' / ' in v for v in rr) or (any(v in STOP for v in statuses) and not all(v in STOP for v in statuses)):code='conflict'
    elif not statuses or not all(statuses) or any(s.get('error') for s in clinical):code='missing'
    elif all(v in STOP for v in statuses):code='stop'
    elif rr and all(v in ('ACTIVE_COMPARATOR','PLACEBO_COMPARATOR','SHAM_COMPARATOR','NO_INTERVENTION') for v in rr):code='control'
    elif rr!={'EXPERIMENTAL'}:code='unknown'
    elif any(e.get('event')=='trial_first' and any(p in (e.get('phase') or '') for p in ('EARLY_PHASE1','PHASE1','PHASE2')) for e in events):code='early_first'
    else:code='wait'
    promote=code in ('reg','results','conflict','missing','early_first')
    audit=not promote and int(hashlib.sha256((RULE+key).encode()).hexdigest(),16)%20==0
    return dict(rule=RULE,deep=promote or audit,audit=audit,code=code,reason=REASONS[code])
def pre(z,items,db):
    from decision_hub import role_for
    events=[items[i] for i in z['indices']]
    ss={e['nct']:db[e['nct']] for e in events if e.get('nct')}
    return screen(z['key'],events,{n:role_for(s,z['aliases'],z['name']) for n,s in ss.items()},[dict(nct=n,status_trial=s.get('status'),primary=s.get('primary'),error=s.get('error')) for n,s in ss.items()])
def dispatch(op,b):
    if op in ('cases','hiv'):
        return json.loads(Path(__file__).with_name('fast_'+('cases' if op=='cases' else 'history')+'.json').read_text())
    if op!='replay':raise ValueError('Неизвестный режим')
    from decision_hub import ledger,readpath
    d=ledger(b.get('id'));s=readpath(d/'status.json')
    if s['state']!='done' or s.get('speed')=='fast':raise ValueError('Нужен полный завершённый прогон')
    gates={};miss=[];priority=0
    for r in s['rows']:
        a=readpath(d/(r['key']+'.json'))
        g=screen(a['key'],a['inputs'],a['roles'],a['clinical'])
        gates[r['key']]=g
        if r['bucket'] in ('review','license','combo','early'):
            priority+=1
            if not g['deep']:miss.append(r['key'])
    return dict(gates=gates,miss=miss,priority=priority)
