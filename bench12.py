"""Offline audit of recorded human vs system decisions. No network or file I/O.

Each row represents a single independently identified decision. Required keys:
id (unique event/decision key), source (evidence archive locator), decision_source
(human decision locator), prediction_ref (frozen recorded prediction locator),
evidence_at (latest input availability), cutoff (locked evidence cutoff),
predicted_at (recorded system output), decision_at (first human decision),
human and system (matching text labels or integer binary labels 0/1 or -1/+1).
Use system=None for an explicit abstention. An absent system key is not an abstention.
Optional probability is P(human=1) recorded with the forecast, not an MCDA score.
Dates YYYY-MM-DD denote UTC calendar days. Timestamps require explicit offsets.
Use one label convention, horizon, decision task and sampling design per call.
Locators and timestamps supplied by callers are not authenticated by this module.
"""
from collections import Counter
from datetime import date, datetime, time, timezone
from math import sqrt
from urllib.parse import urlsplit, unquote
import re


def _bounds(s):
    if not isinstance(s, str):
        raise ValueError
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s):
        d=date.fromisoformat(s)
        return tuple(datetime.combine(d,t,timezone.utc) for t in (time.min,time.max))
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})',s):
        raise ValueError
    d=datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(timezone.utc)
    return d,d


def _ref(s):
    if not isinstance(s,str) or not s.strip():
        return ''
    s=s.strip()
    try:
        u=urlsplit(s)
        if u.scheme in ('http','https'):
            if not u.hostname or u.username is not None:
                return ''
            return u.hostname.removeprefix('www.') + unquote(u.path).rstrip('/').casefold()
        return s.split('#')[0].strip().casefold()
    except ValueError:
        return ''


def _label(x):
    if type(x) is int and x in (-1,0,1):
        return str(x)
    if isinstance(x,str) and x.strip() and len(x.strip())<=160:
        return x.strip()
    return None


def _wilson(k,n):
    if not n:
        return [None,None]
    z=1.959963984540054
    p=k/n
    d=1+z*z/n
    a=(p+z*z/(2*n))/d
    b=z*sqrt((p*(1-p)+z*z/(4*n))/n)/d
    return [0 if k==0 else a-b,1 if k==n else a+b]


def _calibrate(eligible):
    pairs=[];invalid=0
    for y,_,p in eligible:
        if p is None:
            continue
        if y not in ('0','-1','1') or type(p) not in (float,int) or not 0<=p<=1:
            invalid+=1
        else:
            pairs.append((p,int(y=='1')))
    n=len(pairs)
    bins=[]
    for i in range(5):
        sample=[(p,y) for p,y in pairs if min(4,int(p*5))==i]
        if sample:
            bins.append(dict(low=i/5,high=(i+1)/5,n=len(sample),
                mean_prediction=sum(p for p,y in sample)/len(sample),
                observed_rate=sum(y for p,y in sample)/len(sample)))
    return dict(n=n,invalid=invalid,positive_label='1',bins=bins,
                brier=sum((p-y)**2 for p,y in pairs)/n if n else None,
                ece=sum(b['n']*abs(b['mean_prediction']-b['observed_rate']) for b in bins)/n if n else None,
                note='Только явно зафиксированные вероятности класса 1, включая строки с отказом от категориального ответа. Пять равных интервалов, пустые опущены.')


def evaluate(rows):
    if not isinstance(rows,(list,tuple)):
        raise ValueError('Ожидается список решений')
    ids=[r.get('id','').strip() if isinstance(r,dict) and isinstance(r.get('id'),str) else '' for r in rows]
    counts=Counter(ids)
    blocked={}
    for r in rows:
        if not isinstance(r,dict):continue
        ref=_ref(r.get('decision_source'))
        if not ref:continue
        try:instant=_bounds(r.get('decision_at'))[0]
        except (ValueError,OverflowError):continue
        blocked[ref]=max(instant,blocked.get(ref,instant))
    exclusions=Counter();eligible=[]
    for r,key in zip(rows,ids):
        if not key:
            exclusions['missing_id']+=1;continue
        if counts[key]>1:
            exclusions['duplicate_id']+=1;continue
        if 'system' not in r or not _ref(r.get('prediction_ref')):
            exclusions['missing_prediction_record']+=1;continue
        y=_label(r.get('human'));z=_label(r['system'])
        if not y or (r['system'] is not None and not z):
            exclusions['invalid_decision']+=1;continue
        refs=[_ref(r.get(k)) for k in ('source','decision_source','prediction_ref')]
        if not all(refs):
            exclusions['missing_source']+=1;continue
        if len(set(refs))<3:
            exclusions['source_overlap']+=1;continue
        try:
            ev,cut,pred,dec=[_bounds(r.get(k)) for k in ('evidence_at','cutoff','predicted_at','decision_at')]
        except (ValueError,OverflowError):
            exclusions['invalid_timestamp']+=1;continue
        if ev[1]>cut[1]:
            exclusions['future_evidence']+=1;continue
        if cut[1]>pred[1] or (cut[1]>pred[0] and cut!=pred):
            exclusions['cutoff_after_prediction']+=1;continue
        if pred[1]>=dec[0]:
            exclusions['prediction_not_prior']+=1;continue
        if any(ref in blocked and blocked[ref]>=ev[0] for ref in (refs[0],refs[2])):
            exclusions['cross_row_overlap']+=1;continue
        eligible.append((y,z,r.get('probability')))
    n=len(eligible)
    labels=sorted({x for y,z,p in eligible for x in (y,z) if x is not None})
    binary=set(labels)<={'0','1','-1'} and not {'0','-1'}<=set(labels)
    if {'0','-1'}<=set(labels):
        raise ValueError('Смешаны разные кодировки отрицательного класса')
    matrix={y:{} for y in labels}
    abstentions=Counter()
    for y,z,p in eligible:
        if z is None:abstentions[y]+=1
        else:matrix[y][z]=matrix[y].get(z,0)+1
    scored=n-sum(abstentions.values())
    matched=sum(matrix[y].get(y,0) for y in labels)
    calibration=_calibrate(eligible) if binary and any(r[2] is not None for r in eligible) else None
    return dict(total=len(rows),eligible=n,excluded=len(rows)-n,exclusions=dict(exclusions),
        scored=scored,matched=matched,mismatched=scored-matched,abstained=n-scored,
        coverage=scored/n if n else None,agreement=matched/scored if scored else None,
        matched_of_eligible=matched/n if n else None,ci95=_wilson(matched,scored),
        ci_method='Wilson 95%',matrix=matrix,labels=labels,abstentions=dict(abstentions),
        matrix_axes='Строки — человек, столбцы — система. Непоказанные клетки равны нулю.',
        calibration=calibration,status='measured' if scored else 'no_pairs',
        limitations=['Время и ссылки проверены по представленным полям. Подлинность снимков, полноту входов и независимость экспертов нужно проверять отдельно.',
                     'Согласие среди ответов не устанавливает правильность решений. Интервал Уилсона предполагает независимые наблюдения.'])
