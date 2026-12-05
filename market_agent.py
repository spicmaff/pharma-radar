"""Annual DSM rankings, nominal million RUB. This is not a patient-demand model.

The top-20 is selected afresh each year. Conditional bounds below require
consistent company boundaries, rank by the reported segment volume and no
unlisted amount above rank 20. They are not prediction intervals.
"""
from math import log, exp, isfinite, fsum
from statistics import median

ALIASES={'F. Hoffmann-La Roche':'Roche','F.Hoffmann-La Roche':'Roche','Озон':'Озон Фармацевтика','Химрар ЦВТ':'ХимРар ЦВТ','Abbott Laboratories':'Abbott','Servier Laboratories':'Servier','Astellas Pharma':'Astellas','Baxter International':'Baxter'}


def _valid(v):
    return type(v) in (float, int) and isfinite(v) and v > 0


def table(rows):
    # Use the published RUB amounts as given. Intersect share-rounding
    # intervals, not confidence intervals for the true size of the market.
    if len(rows) != 20 or any(not isinstance(n,str) or not n.strip()
                              or not _valid(v) or not _valid(p) or not .05 < p <= 100
                              for n,v,p in rows):
        raise ValueError('Expected 20 positive named volumes and shares')
    low=max(v*100/(p+.05) for n,v,p in rows)
    high=min(v*100/(p-.05) for n,v,p in rows)
    data={ALIASES.get(n,n):v for n,v,p in rows}
    if not 0<low<=high or len(data)!=20 or fsum(data.values())>=low:
        raise ValueError('Inconsistent market data')
    return dict(total=(low+high)/2,lo=low,hi=high,v=data)


def project(history,h,shock=0,momentum=True):
    if len(history)<2 or type(h) is not int or h<1 or not isfinite(shock):
        raise ValueError('At least two observations and a positive integer horizon required')
    base=history[-1]
    growth=median(log(b['total']/a['total']) for a,b in zip(history,history[1:]))
    damp=sum(.8**j for j in range(h))
    total=base['total']*exp(growth*damp+shock*h)
    raw={}
    for name,v in base['v'].items():
        seq=[]
        for row in history[::-1]:
            if name not in row['v']:break
            seq.append(row['v'][name]/row['total'])
        rate=median(log(x/y) for x,y in zip(seq,seq[1:])) if len(seq)>1 else 0
        raw[name]=seq[0]*exp((.35*max(-.2,min(.2,rate)) if momentum else 0)*damp)
    scale=fsum(raw.values())+1-fsum(base['v'].values())/base['total']
    return dict(total=total,v={k:total*r/scale for k,r in raw.items()})


def wape_bounds(error, observed, forecasts, cutoff):
    """Sharp percentage limits in the box 0 <= unknown actual <= cutoff.

    For a fixed missing-volume sum, absolute loss is minimized by matching
    forecasts up to the cap. At their joint kink, the derivative to the
    right can still be negative if WAPE > 100%, so also test all at cap.
    A maximum occurs at a box vertex. With k observations at cap, the
    largest numerator puts them on the k smallest forecasts. The interval
    remains conservative if additional constraints restrict the box.
    """
    forecasts=tuple(forecasts)
    if not _valid(cutoff) or not all(isfinite(x) and x>=0 for x in (error,observed,*forecasts)):
        raise ValueError('Invalid bound inputs')
    if observed==0 and not forecasts:
        raise ValueError('No observations')
    kink=fsum(min(x,cutoff) for x in forecasts)
    if observed+kink==0:
        # With no observed volume, all-zero forecasts and positive total
        # actual volume, the only finite ratio is one plus error / sum(y).
        return 100*(1+error/(len(forecasts)*cutoff)),None if error else 100.
    matched=(error+fsum(max(0.,x-cutoff) for x in forecasts))/(observed+kink)
    at_cap=(error+fsum(abs(x-cutoff) for x in forecasts))/(observed+len(forecasts)*cutoff)
    if not observed:
        # All members were censored. Arbitrarily small positive totals
        # make relative error unbounded. None is JSON-safe.
        return 100*min(matched,at_cap),None
    numerator=error+fsum(forecasts)
    worst=numerator/observed
    for k,x in enumerate(sorted(forecasts),1):
        numerator+=abs(x-cutoff)-x
        worst=max(worst,numerator/(observed+k*cutoff))
    return 100*min(matched,at_cap),100*max(worst,at_cap)


def _fold(history, actual, year):
    prev=history[-1]['v']
    truth=actual['v']
    keys=sorted(truth.keys()&prev.keys())
    dropped=sorted(prev.keys()-truth.keys())
    new=sorted(truth.keys()-prev.keys())
    cutoff=min(truth.values())
    observed=fsum(truth[n] for n in keys)
    models={'trend':project(history,1)['v'],
            'fixed':project(history,1,momentum=False)['v'],'last':prev}
    row=dict(year=year,n=len(keys),dropped=len(dropped),dropped_names=dropped,
             entrants=len(new),entrant_names=new,cutoff=cutoff,lower={},upper={},
             vs_last={},origin_n=len(prev),observed_volume=observed)
    absolute={}
    for method,values in models.items():
        loss=fsum(abs(truth[n]-values[n]) for n in keys)
        absolute[method]=loss
        row[method]=100*loss/observed if observed else None
        bounds=wape_bounds(loss,observed,[values[n] for n in dropped],cutoff)
        row['lower'][method],row['upper'][method]=bounds
    # Compare errors on the *same* completion of the missing volumes.
    # The denominator cancels. Each difference |p-y|-|q-y| is monotone
    # on [0,cap], so the two endpoints suffice for the exact sign range.
    for method in ('trend','fixed'):
        low=high=absolute[method]-absolute['last']
        for n in dropped:
            p,q=models[method][n],prev[n]
            x,y=p-q,abs(p-cutoff)-abs(q-cutoff)
            low+=min(x,y)
            high+=max(x,y)
        row['vs_last'][method]=('better' if high < -1e-8 else
                                'worse' if low > 1e-8 else
                                'tie' if max(abs(low),abs(high)) <= 1e-8 else 'uncertain')
    return row


def run(db):
    if len(db['tables'])!=12 or len(db['sources'])!=4 or len(db['pages'])!=4:
        raise ValueError('Expected three annual segment rankings for each year 2022–2025')
    out=[]
    for j in (2,1,0):
        obs=[table(r) for r in db['tables'][j::3]]
        folds=[_fold(obs[:k],obs[k],2022+k) for k in (2,3)]
        # Select between share rules only on 2024, using the worst-case
        # WAPE on all prior members. Never select on the 2025 audit.
        risk=folds[0]['upper']
        flag=risk['trend'] is not None and risk['trend']<risk['fixed']
        paths=[[project(obs,h,shock,flag) for h in range(1,7)] for shock in [-.03,0,.03]]
        out.append(dict(obs=obs,paths=paths,trend=flag,cv=folds,
                        selection='min_upper_wape_2024',refs=[s+'#page='+str(db['pages'][i][j]) for i,s in enumerate(db['sources'])],raw=db['tables'][j::3]))
    return out
