import json,re,datetime as dt
from collections import Counter
import store,query_scan,query_engine,quality_history,quality_game,quality_literature
import quality_company_comparison
import quality_head_to_head
import run_evidence as ev
from quality_check import apply_admission,verify,digest
from route_scenarios import LABELS
from pathlib import Path
def packet_rows(c,a):
    rows=[];graphs=[]
    for route in ev.ROUTES:
        p=ev.local_context(a['id'],route=route,_connection=c)
        sc=dict(asset_id=a['id'],route=route,territory='RU',indication=p['indication'],population='unspecified',site='unspecified',company='unspecified',company_version='unspecified',horizon='24 months')
        results={d:ev.evaluate(d,ev.domain_input(d,sc,p)) for d in ev.DOMAINS}
        audit=verify(p,results,ev.DOMAINS,scope=sc)
        decision=apply_admission(ev.decision(sc,results,ev.DOMAINS),audit)
        rows.append(dict(route=route,decision=decision['disposition'],states=[results[d]['state'] for d in ev.DOMAINS],unresolved=decision['unresolved'],hash=audit['fingerprint'],issues=len(audit['flags'])+len(audit['faults'])))
        graphs.append(audit)
    return rows,graphs,p
def trial(c,a,p):
    nct=a.get('nct')
    r=c.execute('SELECT o.id,s.body FROM study t JOIN observation o ON o.id=t.snapshot_id JOIN snapshot s ON o.hash=s.hash WHERE t.asset=? AND t.nct=?',(a['id'],nct)).fetchone()
    if not r or not any(s['id']==r['id'] and ev.current_source(s) for s in p['sources']):return {}
    q=json.loads(r['body'])['protocolSection'];st=q.get('statusModule',{})
    if q['identificationModule']['nctId']!=nct:return {}
    inv=query_scan.classify(q.get('armsInterventionsModule',{}).get('interventions',[]))
    names=inv['molecule']+inv['cell']
    kind='mixed' if inv['cell'] and inv['molecule'] else 'cell' if inv['cell'] else 'antibody' if any(re.search(r'mab\b',n,re.I) for n in names) else 'molecule' if names else 'unknown'
    return dict(products=names,kind=kind,conditions=q.get('conditionsModule',{}).get('conditions',[]),phase=' / '.join(q.get('designModule',{}).get('phases',[])),status=st.get('overallStatus'),date=st.get('lastUpdatePostDateStruct',{}).get('date'),published=st.get('resultsFirstPostDateStruct',{}).get('date'),countries=sorted({i.get('country') for i in q.get('contactsLocationsModule',{}).get('locations',[]) if i.get('country')}))
def similarities(rows):
    for x in rows:
        x['peers']=[]
        if x.get('kind') not in ('antibody','cell','molecule') or not x.get('phase'):continue
        for y in rows:
            if x['nct']==y['nct'] or x['kind']!=y.get('kind') or not y.get('phase'):continue
            common=sorted(set(x['conditions'])&set(y['conditions']))
            if not common or set(z.lower() for z in x['products'])&set(z.lower() for z in y['products']):continue
            if len(x['products'])!=1 or len(y['products'])!=1:continue
            x['peers'].append(dict(nct=y['nct'],name=y['products'][0],conditions=common,same_phase=y['phase']==x['phase'],published=y.get('published')))
        x['peers'].sort(key=lambda z:(not z['same_phase'],z['nct']))
        cohort={v['name'].lower():v for v in x['peers'] if v['same_phase']}
        if cohort and len(cohort)==sum(z['same_phase'] for z in x['peers']):
            k=sum(bool(z['published']) for z in cohort.values());n=len(cohort)
            x['reference']=dict(n=n,k=k,interval=quality_history._wilson(k,n) if n>=5 else None)
def build():
    data=json.loads((store.BASE/'atlas_data.json').read_text())['compact']
    rows=[]
    with store.db() as c:
        c.execute('BEGIN')
        for a in store.asset_list(c):
            rr,g,p=packet_rows(c,a);t=trial(c,a,p)
            sources={s['hash'] for s in p['sources'] if s['integrity']=='verified'}
            rows.append(dict(id=a['id'],name=a['name'],nct=a.get('nct'),routes=rr,sources=len(sources),facts=len({r['id'] for r in p['records'] if r.get('status') in ('source_verified','accepted')}),knowledge=len(p['knowledge']),**t))
    similarities(rows)
    return dict(at=store.now(),rows=rows,domains=list(ev.DOMAINS),labels=LABELS,history=quality_history.build(data['history']),
                head_to_head=quality_head_to_head.build(),company_comparison=quality_company_comparison.build(),
                panel=data['panel'],inventory=data['inventory']['fields'],game=quality_game.analyze(),fingerprint=digest(rows))
def comparison_examples():
    path = Path(__file__).resolve().parent / "validation" / "quality_comparison_ru.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    for case in report["cases"]:
        case["archive_available"] = query_engine.path(case["query_id"]).is_file()
    historical = ("c03cd37e1fea4fa4a810d99d7ee48c20", "7842222464d6415fa5db33d1916e0e90")
    report["available_audits"] = [key for key in historical if query_engine.path(key).is_file()]
    return report


def dispatch(op,b):
    if op == "examples":
        return comparison_examples()
    if op=='board':return build()
    if op=='game':return quality_game.analyze(b.get('payoffs'),b.get('delta',1))
    if op=='papers':
        return quality_literature.lookup(b.get('nct',''),b.get('cutoff'))
    if op=='graph':
        with store.db() as c:
            c.execute('BEGIN')
            a=next((a for a in store.asset_list(c) if a['id']==b.get('asset')),None)
            if not a:raise ValueError('Досье не найдено')
            rr,g,p=packet_rows(c,a)
            return dict(graph=g[list(ev.ROUTES).index(b.get('route'))],sources=[{k:s.get(k) for k in ('url','id','provider','captured_at','integrity','hash')} for s in p['sources']])
    raise ValueError('Неизвестная операция')
