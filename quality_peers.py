"""Descriptive reference classes for registry records. Never predicts treatment effects."""
import re,statistics
def enrich(rows):
    data=[]
    for a in rows:
        meds={s.strip().casefold() for s in a.get('interventions',[]) if s}
        conditions={s.strip().casefold() for s in a.get('conditions',[]) if s}
        modality='cell' if a['kind']=='cell' else 'antibody' if any(re.search(r'mab\b',m) for m in meds) else 'molecule'
        a['modality']=modality
        if not meds or not conditions or not a.get('sponsor') or not a.get('phase'):continue
        data.append((a,meds,conditions))
    for a,meds,conditions in data:
        matches=[];seen=set();seen_meds=set()
        for b,others,c in sorted(data,key=lambda v:v[0]['nct']):
            sponsor=b['sponsor'].casefold()
            if b['nct']==a['nct'] or sponsor==a['sponsor'].casefold() or sponsor in seen or meds&others or seen_meds&others:continue
            if a['modality']!=b['modality'] or a['phase']!=b['phase'] or not c&conditions:continue
            if a['date']<b['date']:continue
            matches.append(dict(nct=b['nct'],name=b['name'],date=b['date'],shared=sorted(c&conditions),enrollment=b.get('enrollment'),basis=b.get('basis')))
            seen.add(sponsor);seen_meds.update(others)
        a['comparators']=matches
        sizes=sorted(m['enrollment'] for m in matches if m['basis']=='ACTUAL' and type(m['enrollment']) is int and m['enrollment']>0)
        if len(sizes)>=5:
            a['size_reference']=dict(median=statistics.median(sizes),low=min(sizes),high=max(sizes),n=len(sizes))
    return dict(with_peers=sum(bool(r.get('comparators')) for r in rows),with_range=sum('size_reference' in r for r in rows))
