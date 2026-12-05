import concurrent.futures
import json
import re
import threading
import time
import httpx
from catalog import CATALOG,DOCS,POLICIES
from store import db,now,dump,uid,init,event,snapshot

REG="https://clinicaltrials.gov/api/v2/studies"
FIELDS="NCTId,BriefTitle,OverallStatus,Phase,LocationCountry,LastUpdatePostDate,Condition,InterventionName,StartDate,PrimaryOutcomeMeasure,CompletionDate"
POOL=concurrent.futures.ThreadPoolExecutor(max_workers=2)
LOCK=threading.Lock()

def seed():
    init()
    with db(True) as c:
        for aid, fields in CATALOG.items():
            c.execute("INSERT OR IGNORE INTO asset(id,name,payload) VALUES(?,?,?)",(aid,fields["name"],dump({k:v for k,v in fields.items() if k!="name"})))

def get(url,params=None):
    from regulators import acquisition_policy
    def check_document_access(request):
        restriction = acquisition_policy(None, str(request.url))
        if restriction:
            raise PermissionError(restriction["reason"])
    with httpx.Client(timeout=httpx.Timeout(30,connect=10),follow_redirects=True,
                      event_hooks={"request":[check_document_access]},
                      headers={"User-Agent":"PharmaRadarPilot/1.0 (public clinical evidence research)"}) as client:
        for attempt in range(3):
            r=client.get(url,params=params)
            if r.status_code not in (429,500,502,503,504) or attempt==2:
                r.raise_for_status()
                return r
            time.sleep(2**attempt)

def ingest(c, study, aid=None):
    p=study['protocolSection']
    ident=p['identificationModule']
    nct=ident['nctId']
    known=c.execute("SELECT asset,snapshot_id FROM study WHERE nct=?",(nct,)).fetchone()
    aid=(known['asset'] if known else None) or next((a for a,x in CATALOG.items() if x['nct']==nct),None) or aid or nct.lower()
    name=ident.get('briefTitle',nct)
    if aid==nct.lower():
        c.execute("INSERT OR IGNORE INTO asset(id,name,payload) VALUES(?,?,?)",(aid,name,dump(dict(area="Сигнал реестра",brand="",indication=", ".join(p.get('conditionsModule',{}).get('conditions',[])),nct=nct,claims=[]))))
    stat=p.get('statusModule',{})
    phases=p.get('designModule',{}).get('phases',[])
    countries=sorted({l['country'] for l in p.get('contactsLocationsModule',{}).get('locations',[]) if l.get('country')})
    status=stat.get('overallStatus','UNKNOWN')
    date=stat.get('lastUpdatePostDateStruct',{}).get('date','')
    oid,changed=snapshot(c,aid,"ClinicalTrials.gov","https://clinicaltrials.gov/study/"+nct,dump(study).encode(),"application/json",dict(label=name,locator=nct,source_date=date))
    phase=" / ".join(phases) or "N/A"
    c.execute("INSERT INTO study VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(nct) DO UPDATE SET snapshot_id=excluded.snapshot_id,name=excluded.name,phase=excluded.phase,status=excluded.status,update_date=excluded.update_date,countries=excluded.countries",(nct,aid,oid,name,phase,status,date,dump(countries)))
    return nct,aid,oid,changed,bool(known and known['snapshot_id']!=oid)

def bootstrap():
    seed()
    failures=[]
    for aid,v in CATALOG.items():
        try:
            r=get(REG+'/'+v['nct'],{'fields':FIELDS})
            with db(True) as c: ingest(c,r.json(),aid)
        except Exception as e: failures.append([aid,str(e)])
        for cl in v['claims']:
            try:
                r=get(cl['url'])
                if not r.content.startswith(b'%PDF-'): raise ValueError('Некорректный формат PDF')
                with db(True) as c:
                    snapshot(c,aid,DOCS[cl['url']],cl['url'],r.content,'application/pdf',dict(label=cl['label'],locator=cl['locator']))
            except Exception as e: failures.append([cl['url'],str(e)])
    return failures

def runs(c):
    records=[]
    for r in c.execute("SELECT * FROM run ORDER BY created DESC LIMIT 50"):
        row=dict(r)
        for key in ('config','result'): row[key]=json.loads(row[key]) if row[key] else None
        records.append(row)
    return records

def enqueue(cfg):
    query=str(cfg.get('query','')).strip()
    if not 2<=len(query)<=130 or not re.fullmatch(r"[\w\s.'()−+/-]+",query): raise ValueError("Поисковая фраза должна содержать 2–130 букв, цифр или знаков названия")
    mode=cfg.get('mode','FAST')
    policy=cfg.get('policy','W')
    region=cfg.get('region','')
    if mode not in ('FAST','DEEP') or policy not in POLICIES or region not in ('','Japan','China','United States','Russian Federation'): raise ValueError('Недопустимый режим или регион')
    threshold=int(cfg.get('threshold',5))
    if not 1<=threshold<=20: raise ValueError('Порог 1–20')
    cfg=dict(query=query,mode=mode,policy=policy,region=region,threshold=threshold)
    rid=uid()
    with db(True) as c:
        if c.execute("SELECT count(*) FROM run WHERE status IN ('queued','running')").fetchone()[0]>=6: raise ValueError("Очередь заполнена")
        c.execute("INSERT INTO run(id,kind,status,created,config,cap) VALUES(?,?,?,?,?,?)",(rid,'registry','queued',now(),dump(cfg),1 if mode=='FAST' else 3))
        event(c,rid,'queued',query)
    POOL.submit(execute,rid)
    return rid

def execute(rid):
    seen=set()
    changed_versions=[]
    changes=[]
    new_snapshots=0
    base=None
    more=False
    try:
        with db(True) as c:
            r=c.execute("SELECT * FROM run WHERE id=?",(rid,)).fetchone()
            cfg=json.loads(r['config']); cap=r['cap']
            c.execute("UPDATE run SET status='running' WHERE id=?",(rid,))
            policy=cfg['policy']
            # Comparisons require identical sampling and page budgets.
            for old in c.execute("SELECT id,config FROM run WHERE status='complete' AND config=? ORDER BY finished DESC",(dump(cfg),)):
                base=old['id']; break
            event(c,rid,'started',POLICIES[policy])
        size=6 if cfg['mode']=='FAST' else 12
        if policy=='D': size=min(size,cfg['threshold'])
        params={'query.term':cfg['query'],'fields':FIELDS,'pageSize':size,'sort':'LastUpdatePostDate:desc'}
        if cfg['region']: params['query.locn']=cfg['region']
        for page in range(cap):
            with db(True) as c:
                if c.execute("SELECT cancel FROM run WHERE id=?",(rid,)).fetchone()[0]: break
                c.execute("UPDATE run SET requests=requests+1 WHERE id=?",(rid,))
            data=get(REG,params).json()
            with db(True) as c:
                for s in data.get('studies',[]):
                    nct=s['protocolSection']['identificationModule']['nctId']
                    prior=c.execute("SELECT snapshot_id,name,phase,status,update_date,countries FROM study WHERE nct=?",(nct,)).fetchone() if policy=='H' else None
                    nct,aid,oid,changed,version=ingest(c,s)
                    if prior and version:
                        current=c.execute("SELECT snapshot_id,name,phase,status,update_date,countries FROM study WHERE nct=?",(nct,)).fetchone()
                        fields={key:{'before':prior[key],'after':current[key]} for key in ('name','phase','status','update_date','countries') if prior[key]!=current[key]}
                        changes.append(dict(nct=nct,before=prior['snapshot_id'],after=oid,fields=fields))
                    seen.add(nct); new_snapshots+=int(changed)
                    if version: changed_versions.append(nct)
                    c.execute("INSERT OR IGNORE INTO members VALUES(?,?,?,?)",(rid,nct,aid,oid))
                event(c,rid,'page',f"Страница {page+1}, получено {len(data.get('studies',[]))}")
            more=bool(data.get('nextPageToken'))
            if not more or policy=='W' or (policy=='D' and len(seen)>=cfg['threshold']): break
            params['pageToken']=data['nextPageToken']
        with db(True) as c:
            previous={r[0] for r in c.execute("SELECT nct FROM members WHERE run_id=?",(base,))} if base else set()
            result=dict(found=len(seen),snapshots=new_snapshots,more=more,baseline=base,added=sorted(seen-previous) if base else None,left_sample=sorted(previous-seen) if base else None,changed=changed_versions,version_changes=changes,review_required=changed_versions if policy=='H' else [],threshold_reached=len(seen)>=cfg['threshold'] if policy=='D' else None)
            state='cancelled' if c.execute("SELECT cancel FROM run WHERE id=?",(rid,)).fetchone()[0] else 'complete'
            c.execute("UPDATE run SET status=?,finished=?,result=? WHERE id=?",(state,now(),dump(result),rid))
            event(c,rid,state,f"{len(seen)} исследований, {new_snapshots} новых снимков")
    except Exception as e:
        with db(True) as c:
            c.execute("UPDATE run SET status='failed',finished=?,result=? WHERE id=?",(now(),dump(dict(error=str(e)[:400])),rid))
            event(c,rid,'failed',str(e)[:400])

def recover():
    with db(True) as c:
        for r in c.execute("SELECT id FROM run WHERE status IN ('running','queued')").fetchall():
            c.execute("UPDATE run SET status='interrupted',finished=? WHERE id=?",(now(),r[0]))
            event(c,r[0],'interrupted','Процесс перезапущен, уже полученные снимки сохранены')

if __name__=='__main__':
    print(json.dumps(bootstrap(),ensure_ascii=False))

