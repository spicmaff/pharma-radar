"""Auditable historical atlas and small-sample projection of population indicators."""
from statistics import median
from math import log,exp,isfinite
from pathlib import Path
import json
from functools import lru_cache

@lru_cache(None)
def read(name):
    return json.loads(Path(__file__).with_name('river_'+name+'.json').read_text())

def estimate(points,year):
    # Comparable calendar units even across missing years. Model trend damped ex ante.
    y,v=points[-1];h=year-y
    if h<0:raise ValueError('Past cutoff')
    z=[(x,log(a)) for x,a in points[-9:]]
    slopes=[(b-d)/(t-u) for j,(t,b) in enumerate(z) for u,d in z[:j]]
    trend=median(slopes) if slopes else 0
    return [v,v*exp(trend*sum(.85**k for k in range(1,h+1))),v*exp((z[-1][1]-z[0][1])*h/max(y-z[0][0],1))]
def blend(pred,weights):
    return sum(a*b for a,b in zip(pred,weights))
def weights(errors):
    if len(errors)<3:return [1,0,0]
    # Robustness floor, shrunk towards equal weighting.
    loss=[sum(abs(row[j]) for row in errors)/len(errors) for j in range(3)]
    w=[1/(.02+v) for v in loss]
    return [.75*x/sum(w)+.25/3 for x in w]
def forecast(s):
    pts=sorted((v['year'],v['value']) for v in s['points'])
    if len(pts)<4 or len(set(x for x,v in pts))!=len(pts) or not all(v>0 and isfinite(v) for x,v in pts) or pts[-1][0]>2026:
        return dict(s,available=False)
    errors=[];audit=[]
    for j,(year,v) in enumerate(pts):
        if j<4:continue
        p=estimate(pts[:j],year)
        mix=blend(p,weights(errors))
        audit.append(dict(year=year,actual=v,model=mix,base=p[0],horizon=year-pts[j-1][0]))
        if year==pts[j-1][0]+1:errors.append([z/v-1 for z in p])
    def backtest(h):
        out=[]
        for j,(year,v) in enumerate(pts):
            train=[p for p in pts if p[0]<=year-h]
            if len(train)<4 or train[-1][0]!=year-h:continue
            w=weights([[a/o[1]-1 for a in estimate(train[:t],o[0])] for t,o in enumerate(train) if t>=4 and o[0]==train[t-1][0]+1])
            out.append((v,blend(estimate(train,year),w),train[-1][1]))
        return dict(n=len(out),**{k:(round(100*sum(abs(o[j]-o[0]) for o in out)/sum(o[0] for o in out),2) if out else None) for j,k in [(1,'model'),(2,'base')]})
    w=weights(errors);series=[]
    for y in range(pts[-1][0],2032):
        p=estimate(pts,y)
        series.append(dict(year=y,value=blend(p,w),low=min(p),high=max(p)))
    return dict(s,available=True,weights=w,fit=series,audit=audit,cv1=backtest(1),cv5=backtest(5),gap=2031-pts[-1][0])
@lru_cache(None)
def market():
    import market_agent
    import procurement12
    return dict(procurement=procurement12.cases(),economy=market_agent.run(read('dsm')),companies=read('firms')['companies'],series=[forecast(s) for s in read('series')['series']])
def dispatch(op,b):
    if op in ('hiv','bc','gn'):return atlas(op)
    if op=='market':return market()
    raise ValueError('Неизвестная подборка')

FULL='7530b997d9aa43bbad4efa0d97693c1b'
@lru_cache(None)
def atlas(op):
    """Attach evidence only by matching a name and recorded indication in one snapshot."""
    import decision_hub as hub,re
    data=read(op)
    path=hub.ledger(FULL)
    if not (path/'status.json').exists():return data
    s=hub.readpath(path/'status.json')
    if s.get('state')!='done':return data
    rows={r['name'].casefold():r for r in s['rows']}
    matches={}
    for asset in sorted({x['asset'] for x in data['events']}):
        term=asset.casefold()
        if op=='hiv':term={'sunlenca':'lenacapavir','yeztugo':'lenacapavir','ленакапавир':'lenacapavir'}.get(term,term)
        if term not in rows:continue
        r=rows[term]
        a=hub.readpath(path/(r['key']+'.json'))
        pattern={'bc':r'breast|mammary','hiv':r'\bhiv|immunodeficiency virus','gn':r'gram.negative'}[op]
        cs=[c for c in a['clinical'] if re.search(pattern,' '.join(c.get('conditions') or []),re.I)]
        if not cs:continue
        ref=next((c for c in cs if c['nct']==a['triage']['study']),cs[0])
        matches[asset]=dict(key=r['key'],name=r['name'],nct=ref['nct'],role=ref['role'],n=len(cs),reason=a['triage']['why'] if ref['nct']==a['triage']['study'] else '',alias=asset.casefold()!=term,title=a['triage']['title'] if ref['nct']==a['triage']['study'] else 'Нужно разделить показания')
    return dict(data,links=matches,run=FULL)
