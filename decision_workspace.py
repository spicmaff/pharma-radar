"""Versioned operator analyses and a date-aware inventory. No external calls."""
import datetime as dt
from collections import Counter
from pathlib import Path
import json
import re
import store
from export_rights import denied_hashes
from public_research_tools import _capture_rows
from run_evidence import stamp, fingerprint
import protocol_space as proto

FIELDS=('id','condition','phase','country','intervention','outcome','start','date','status')

def _fields(p):
    status=proto._mapping(p.get('statusModule'))
    def group(key,attr):
        return proto._array(proto._mapping(p.get(key)).get(attr))
    def present(s):
        return isinstance(s,str) and bool(s.strip())
    def date(key):
        v=proto._mapping(status.get(key)).get('date')
        if not present(v):return False
        try:dt.date.fromisoformat(v+'-01' if len(v)==7 else v)
        except ValueError:return False
        return True
    phases=[v for v in group('designModule','phases') if proto._enum(v,'phases') and v!='NA']
    places=sorted(set(proto._mapping(v).get('country') for v in group('contactsLocationsModule','locations')
                      if present(proto._mapping(v).get('country'))))
    state=proto._enum(status.get('overallStatus'),'overallStatus')
    flags=[True,any(present(v) for v in group('conditionsModule','conditions')),bool(phases),bool(places),
           any(present(proto._mapping(v).get('name')) for v in group('armsInterventionsModule','interventions')),
           any(present(proto._mapping(v).get('measure')) for v in group('outcomesModule','primaryOutcomes')),
           date('startDateStruct'),date('lastUpdatePostDateStruct'),bool(state and state!='UNKNOWN')]
    return dict(fields=dict(zip(FIELDS,flags)),phases=phases,countries=places,status=state or 'UNKNOWN')

def _point(c,cut,denied):
    rows=[];reasons=Counter()
    for ref in _capture_rows(c,cut):
        if ref['hash'] in denied:
            reasons['withdrawn']+=1
            continue
        state,valid=proto._validated(ref['asset'],{'as_of':cut},ref)
        if state!='protocol_documented':
            reasons[state]+=1
            continue
        src,p=valid
        fields=_fields(p)
        rows.append(dict(nct=src['study'],asset_id=ref['asset'],url=src['url'],sha256=src['hash'],
                         captured=src['captured'],observed=src['version_observed_at'],**fields))
    counts={k:sum(r['fields'][k] for r in rows) for k in FIELDS}
    return dict(at=cut,records=rows,excluded=dict(reasons),fields=counts,total=len(rows),
                filled=sum(counts.values()),possible=len(rows)*len(FIELDS),
                complete=sum(all(r['fields'].values()) for r in rows),digest=fingerprint(rows))

def inventory(body):
    if set(body)-{'at','before'}:raise ValueError('Неизвестное поле среза')
    now=stamp(store.now())
    def cutoff(x):
        if x is None:return now
        when=stamp(x,day_end=True)
        if when.date()>now.date():raise ValueError('Будущий срез недоступен')
        return min(when,now)
    at=cutoff(body.get('at'))
    old=cutoff(body['before']) if body.get('before') else None
    if old and old>=at:raise ValueError('Первая дата должна быть раньше второй')
    def iso(t):return t.isoformat(timespec='microseconds')
    denied=denied_hashes()
    with store.db() as c:
        c.execute('BEGIN')
        result=_point(c,iso(at),denied)
        if old:
            before=_point(c,iso(old),denied)
            a={r['nct']:r['sha256'] for r in before['records']}
            b={r['nct']:r['sha256'] for r in result['records']}
            result['prior']={k:v for k,v in before.items() if k!='records'}
            result['delta']=dict(added=sorted(b.keys()-a.keys()),absent=sorted(a.keys()-b.keys()),
                changed=sorted(n for n in a.keys()&b.keys() if a[n]!=b[n]),
                stable=sorted(n for n in a.keys()&b.keys() if a[n]==b[n]))
    if denied_hashes()!=denied:raise store.Conflict('Изменились права. Повторите расчёт.')
    return result

def calculate(kind,inputs):
    if not isinstance(inputs,dict):raise ValueError('Нужны параметры расчёта')
    if kind=='routes':
        from route_scenarios import compare
        return compare(inputs)
    if kind=='portfolio':
        if 'linked' in inputs:
            if set(inputs)!={'linked','pins'} or not isinstance(inputs['linked'],dict):
                raise ValueError('Не хватает версий расчёта')
            check=bridge(inputs['linked'])
            if check['pins']!=inputs['pins']:raise store.Conflict('Изменился состав версий')
            return check['output']
        from portfolio_frontier import analyze
        return analyze(inputs)
    raise ValueError('Неизвестный тип расчёта')

def _schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS decision_trace(
     id INTEGER PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, at TEXT NOT NULL,
     kind TEXT NOT NULL, title TEXT NOT NULL, inputs TEXT NOT NULL, input_hash TEXT NOT NULL,
     output_hash TEXT NOT NULL, engine_hash TEXT NOT NULL)""")

def digest(kind,val):
    return fingerprint(val)

def engine(kind):
    files=['decision_workspace.py']+(['route_scenarios.py','economics_ext.py','run_evidence.py','economics_ledger.py'] if kind=='routes' else ['portfolio_frontier.py','economics_ext.py','run_evidence.py'])
    return fingerprint({n:store.sha(Path(__file__).with_name(n).read_bytes()) for n in files})

def journal(op,body):
    if op=='save':
        if set(body)!={'kind','title','inputs','key','expected'}:raise ValueError('Неполный запрос сохранения')
        kind,key,title,inputs=(body[k] for k in ('kind','key','title','inputs'))
        if not isinstance(key,str) or not re.fullmatch('[a-zA-Z0-9_-]{8,100}',key):raise ValueError('Требуется ключ повтора')
        if not isinstance(title,str) or not 1<=len(title.strip())<=120 or not title.isprintable():raise ValueError('Укажите название до 120 знаков')
        if kind=='routes' and isinstance(inputs,dict) and 'inputs' not in inputs:
            from route_scenarios import example
            inputs=dict(inputs,inputs=example())
        if kind=='portfolio' and isinstance(inputs,dict) and inputs.get('demo') is True:
            inputs=calculate(kind,inputs)['inputs']
        ih=fingerprint([kind,title,inputs])
        with store.db(True) as c:
            _schema(c)
            old=c.execute('SELECT * FROM decision_trace WHERE request_key=?',(key,)).fetchone()
            if old:
                if old['input_hash']!=ih or old['output_hash']!=body['expected']:raise store.Conflict('Ключ уже использован с другими параметрами')
                return dict(id=old['id'],repeated=True)
        result=calculate(kind,inputs)
        oh=digest(kind,result)
        if oh!=body['expected']:raise store.Conflict('Расчёт изменился. Сначала пересчитайте сценарий.')
        with store.db(True) as c:
            row=c.execute('INSERT OR IGNORE INTO decision_trace(request_key,at,kind,title,inputs,input_hash,output_hash,engine_hash) VALUES(?,?,?,?,?,?,?,?)',
                 (key,store.now(),kind,title,store.dump(inputs),ih,oh,engine(kind)))
            receipt=c.execute('SELECT * FROM decision_trace WHERE request_key=?',(key,)).fetchone()
            if receipt['input_hash']!=ih or receipt['output_hash']!=oh:raise store.Conflict('Конфликт параллельной записи')
            return dict(id=receipt['id'],repeated=row.rowcount==0)
    if op not in ('list','replay'):raise KeyError('Неизвестное действие')
    with store.db() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_trace'").fetchone():
            if op=='list':return []
            raise KeyError('Запись не найдена')
        if op=='list':return [dict(x) for x in c.execute('SELECT id,at,title,kind,input_hash,output_hash FROM decision_trace ORDER BY id DESC LIMIT 100')]
        if type(body.get('id'))!=int:raise ValueError('Нужен номер версии')
        row=c.execute('SELECT * FROM decision_trace WHERE id=?',(body['id'],)).fetchone()
        if not row:raise KeyError('Запись не найдена')
    kind=row['kind'];inputs=json.loads(row['inputs'])
    if fingerprint([kind,row['title'],inputs])!=row['input_hash']:raise store.Conflict('Данные версии изменились')
    result=calculate(kind,inputs);oh=digest(kind,result)
    return dict(kind=kind,inputs=inputs,output=result,hash=oh,match=oh==row['output_hash'],same_engine=engine(kind)==row['engine_hash'],original_hash=row['output_hash'])

def dispatch(op,body):
    if op=='inventory':return inventory(body)
    if op in ('routes','portfolio'):
        val=calculate(op,body)
        return dict(output=val,hash=digest(op,val))
    if op=='policy':
        from decision_policy import dispatch as policy
        return policy(body)
    if op=='novel':
        from novel_cases import dispatch as intake
        return intake(body)
    if op=='history':
        from historical_screen import run
        from run_evidence import local_context
        result=run()
        for g in result['groups'].values():
            for row in g['rows']:
                if row['status']!='eligible': continue
                when=(dt.date.fromisoformat(row['label']['date'])-dt.timedelta(days=1)).isoformat()
                asset={'LEC':'lecanemab','DON':'donanemab'}.get(row['id'])
                check=dict(at=when,state='unmapped',asset_id=asset)
                if asset:
                    try:local_context(asset,cutoff=when)
                    except KeyError:check['state']='no_dossier'
                    except ValueError as exc:
                        if 'Нет проверенного архивного' not in str(exc):raise
                        check['state']='missing_snapshot'
                    else:check['state']='review_required'
                row['replay']=check
        return result
    if op=='blind':
        from blind_routes import dispatch as panel
        return panel(body)
    if op=='reference':
        from blind_routes import dispatch as panel
        baseline=panel({})
        raw=(store.BASE/'cycle_results/evidence/route_comparison.json').read_bytes()
        if store.sha(raw)!=baseline['run_sha256']:raise store.Conflict('Требуется повторная привязка к панели')
        r=json.loads(raw)
        revoked=denied_hashes()
        if any(x['sha256'] in revoked for x in r['records']):raise ValueError('В срезе отозван источник')
        timing=json.loads((store.BASE/'cycle_results/evidence/route_replays.json').read_bytes())
        if timing['reference_sha256']!=store.sha(raw):raise store.Conflict('Серия измерена на другом наборе.')
        r['replays']=timing
        return r
    if op=='bridge':return bridge(body)
    return journal(op,body)
def bridge(body):
    """Read pinned dossier scenarios. The resource pool is an explicit scenario, never an approval."""
    keys=body.get('ids')
    if set(body)!={'ids','budget','capacity','scenario','confirmed'} or body.get('confirmed') is not True:
        raise ValueError('Подтвердите общую единицу мощности, горизонт и независимость потоков.')
    if not isinstance(keys,list) or not 1<=len(keys)<=3 or any(type(k)!=int for k in keys) or len(keys)!=len(set(keys)):
        raise ValueError('Выберите от одной до трёх разных версий.')
    projects=[];seen=set();pins=[];basis=None
    with store.db() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_trace'").fetchone() or any(
            not c.execute("SELECT 1 FROM decision_trace WHERE id=? AND kind='routes'",(key,)).fetchone() for key in keys):
            raise ValueError('Допускаются только сохранённые версии маршрутов.')
    for key in keys:
        saved=journal('replay',dict(id=key))
        if saved['kind']!='routes' or not saved['same_engine'] or not saved['match']:
            raise ValueError('Нужна актуальная версия расчёта маршрутов.')
        result=saved['output']
        if any(result['inputs'][k]!=0 for k in ('outside_option_rub','hurdle_rub')):
            raise ValueError('Для общего портфеля порог и стоимость отказа должны быть заданы и равны нулю. Сохраните отдельный сценарий.')
        group=result['scope']['asset_id']
        if group in seen:raise ValueError('Для каждого досье выберите только одну версию.')
        seen.add(group)
        comparable=[result['start_year'],result['horizon_months'],result['inputs']['annual_discount'],result['scope']['territory'],result['scope']['company']]
        if basis is not None and basis!=comparable:raise ValueError('Несопоставимые горизонты, компании, территории или ставки.')
        basis=comparable
        pins.append(dict(id=key,hash=saved['hash'],asset=group))
        for j,route in enumerate(result['inputs']['routes']):
            terms=result['inputs']['routes'][route]
            rows=[next(x for x in s['rows'] if x['route']==route) for s in result['scenarios']]
            values=[r['npv_rub'] for r in rows]
            if any(x is None for x in [*values,terms['upfront_rub']]):
                raise ValueError('Для этой модели портфеля нужны полные оценки по трём сценариям спроса.')
            projects.append(dict(id=str(key)+'-'+str(j+1),asset=group,route=route,name=(result['observed']['asset_name'][:44]+' · '+result['labels'][route]),
                                 budget=round(terms['upfront_rub']/1e6,6),capacity=terms['capacity_monthly'],
                                 eligible=not any(r['excluded_by'] or r['blockers'] for r in rows),
                                 **dict(zip(('low','base','high'),[round(x/1e6,6) for x in values]))))
    req=dict(basis='demand_scenarios',scenario=body['scenario'],budget=body['budget'],capacity=body['capacity'],
             projects=projects,baseline=[],assume_additive=True)
    val=calculate('portfolio',req)
    val['lineage']=dict(linked=body,pins=pins)
    return dict(output=val,hash=digest('portfolio',val),pins=pins,commercial_release=False,
                basis='Бюджет авансов в млн ₽. Мощность — резерв новых курсов в месяц. Портфель условный. Допуск прав и производства проверяется отдельно.')

