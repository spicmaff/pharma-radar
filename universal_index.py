"""Read-only local clinical index over a sealed full CT.gov JSON ZIP.

Never claim all historical events: the archive is one current snapshot.
Only public study metadata is indexed, without names/emails of contacts.
Raw bytes stay in the original ZIP; each record is verified on extraction.
"""
from contextlib import closing
from pathlib import Path
from collections.abc import Mapping
from collections import Counter
import json,sqlite3,zipfile,hashlib,shutil,re,time,os,urllib.request
from functools import lru_cache
import query_indications as qi
from query_live import country_names
from portfolio_registry import FIELDS
from universal_warehouse import ROOT,verify,receipt,RESERVE,stamp,sha_file
from retrieval_coverage.transport import atomic_json
from universal_scope import digest

INDEX=ROOT/"ctgov_full"/"index.sqlite3"
META=ROOT/"ctgov_full"/"index.json"
def j(x):return json.dumps(x,ensure_ascii=False,separators=(",",":"))
def connect(p=INDEX):
    c=sqlite3.connect("file:"+str(p)+"?mode=ro",uri=True)
    c.row_factory=sqlite3.Row
    return c
def index_status():
    if not INDEX.is_file() or not META.is_file():return {"status":"not_indexed"}
    try:
        x=json.loads(META.read_text());r=receipt("ctgov_full")
        if x.get("archive_sha256")!=r.get("sha256"):return {"status":"stale_index"}
        if INDEX.stat().st_size!=x["index_bytes"]:return {"status":"index_size_changed"}
        return x
    except (OSError,ValueError,KeyError):return {"status":"invalid_index"}
def build():
    if index_status().get("status")=="indexed":return index_status()
    path,r=verify("ctgov_full")
    root=path.parent;tmp=INDEX.with_suffix(".building.sqlite3")
    if tmp.exists():os.replace(tmp,tmp.with_name("interrupted-"+str(time.time_ns())+".sqlite3"))
    c=sqlite3.connect(tmp)
    c.executescript("""PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=FILE;
        CREATE TABLE study(nct TEXT PRIMARY KEY, member TEXT NOT NULL, sha TEXT NOT NULL,
        first_posted TEXT,updated TEXT,results_posted TEXT,title TEXT,conditions TEXT,interventions TEXT,
        phases TEXT,sites TEXT,study_type TEXT,purpose TEXT,sponsor TEXT);
        CREATE TABLE version(key TEXT PRIMARY KEY,value TEXT);
    """)
    t=time.monotonic();n=0;bad=[];max_record=32*1024**2;start=stamp()
    try:
        with zipfile.ZipFile(path) as z:
            infos=[i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".json")]
            batch=[]
            for info in infos:
                try:
                    if info.file_size>max_record:raise ValueError("record size guard")
                    raw=z.read(info);x=json.loads(raw);p=x["protocolSection"];idn=p["identificationModule"]
                    nct=idn["nctId"]
                    if not re.fullmatch(r"NCT\d{8}",nct):raise ValueError("NCT format")
                    s=p["statusModule"];d=p.get("designModule",{});ai=p.get("armsInterventionsModule",{})
                    cond=p.get("conditionsModule",{}).get("conditions",[])
                    interventions=[{"name":i.get("name",""),"otherNames":i.get("otherNames",[]),"type":i.get("type")} for i in ai.get("interventions",[])]
                    sites=sorted({v["country"] for v in p.get("contactsLocationsModule",{}).get("locations",[]) if v.get("country")})
                    sponsor=p.get("sponsorCollaboratorsModule",{}).get("leadSponsor",{}).get("name","")
                    dates=[s.get(FIELDS[k],{}).get("date","") for k in ("first_posted","updated","results_posted")]
                    batch.append((nct,info.filename,hashlib.sha256(raw).hexdigest(),*dates,idn.get("briefTitle",""),
                       j(cond),j(interventions),j(d.get("phases",[])),j(sites),d.get("studyType",""),d.get("designInfo",{}).get("primaryPurpose",""),sponsor))
                except (KeyError,ValueError,TypeError,AttributeError,RuntimeError,zipfile.BadZipFile) as exc:
                    bad.append({"member":info.filename,"reason":type(exc).__name__+": "+str(exc)[:120]})
                if len(batch)>=2000:
                    c.executemany("INSERT INTO study VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",batch);n+=len(batch);batch=[]
                    if n%20000==0:
                        c.commit()
                        if shutil.disk_usage(root).free<RESERVE:raise RuntimeError("Free-space guard")
                        print("indexed",n,"of",len(infos),"seconds",round(time.monotonic()-t,1),flush=True)
            if batch:c.executemany("INSERT INTO study VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",batch);n+=len(batch)
        c.executescript("""CREATE INDEX date_first ON study(first_posted);
         CREATE INDEX date_update ON study(updated);CREATE INDEX date_results ON study(results_posted);""")
        c.execute("INSERT INTO version VALUES (?,?)",("archive_sha256",r["sha256"]))
        c.commit()
        integrity=c.execute("PRAGMA quick_check").fetchone()[0]
        if integrity!="ok" or c.execute("SELECT COUNT(*) FROM study").fetchone()[0]!=n:raise RuntimeError("Index integrity")
    except Exception as exc:
        atomic_json(root/"index-failure.json",{"status":"failed","indexed":n,"error":str(exc)[:400],"started_at":start})
        raise
    finally:c.close()
    # Independent current count and current data version (not archive-version proof).
    live={}
    try:
        with urllib.request.urlopen("https://clinicaltrials.gov/api/v2/studies?pageSize=1&countTotal=true&fields=NCTId",timeout=10) as f:live["totalCount"]=json.load(f).get("totalCount")
        with urllib.request.urlopen("https://clinicaltrials.gov/api/v2/version",timeout=10) as f:live["version"]=json.load(f)
    except Exception as e:live["error"]=type(e).__name__
    os.replace(tmp,INDEX)
    x={"status":"indexed","archive_sha256":r["sha256"],"archive_captured_at":r["captured_at"],"indexed_at":stamp(),
       "rows":n,"json_members":len(infos),"invalid":len(bad),"invalid_examples":bad[:25],
       "index_bytes":INDEX.stat().st_size,"index_sha256":sha_file(INDEX),"independent_live":live,
       "count_equal":live.get("totalCount")==n if live.get("totalCount") is not None else None,
       "seconds":round(time.monotonic()-t,2),"scope":"current source archive, not version history"}
    atomic_json(META,x);print(j(x),flush=True);return x

def labels_for(products,cutoff):
    from semantic_lexicon import PRODUCTS
    out={}
    for product in products:
        labels={qi.norm(product)}
        # Editorial aliases are only search hypotheses, not canonical identity assertions.
        labels.update(qi.norm(v) for v in PRODUCTS.get(product,[]))
        try:
            from universal_identity import aliases_for
            labels.update(qi.norm(v) for v in aliases_for(product,cutoff))
        except (ImportError,ValueError,OSError,sqlite3.Error):pass
        out[product]=sorted(x for x in labels if x)
    return out

def name_matches(value,labels):
    return qi.norm(value) in labels

def product_match(i,labels):
    if not labels:return True
    names=[i.get("name",""),*(i.get("otherNames") or [])]
    return any(name_matches(v,vals) for vals in labels.values() for v in names)

class ArchiveRecords(Mapping):
    def __init__(self,rows,path,captured):
        self.rows=rows;self.zip=zipfile.ZipFile(path);self.captured=captured
    def __iter__(self):return iter(self.rows)
    def __len__(self):return len(self.rows)
    def __getitem__(self,nct):
        row=self.rows[nct];raw=self.zip.read(row["member"])
        if hashlib.sha256(raw).hexdigest()!=row["sha"]:raise ValueError("Raw study hash mismatch")
        x=json.loads(raw)
        if x["protocolSection"]["identificationModule"]["nctId"]!=nct:raise ValueError("NCT mismatch")
        return {"raw":x,"raw_page_sha256":row["sha"],"record_sha256":digest(x),"retrieved_at":self.captured,"archive_member":row["member"]}
    def close(self):self.zip.close()

def discover(plan,root,*,max_protocols=10000):
    """Scan all indexed metadata for dates and typed predicates; raw projection bounded.
    Selected IDs are persisted even when the report has to be partitioned."""
    info=index_status()
    if info.get("status")!="indexed":raise ValueError("Local full clinical index not available")
    r=receipt("ctgov_full");path=ROOT/"ctgov_full"/r["filename"]
    root=Path(root);root.mkdir(mode=0o700,parents=True,exist_ok=True)
    start,end,cutoff=plan["start"],plan["end"],plan["as_of"]
    events=plan["events"];ids=plan.get("identifiers") or []
    labels=labels_for(plan.get("products",[]),cutoff)
    site_names=set(n for cc in plan.get("sites",[]) for n in country_names(cc))
    phase_set=set(plan.get("phases",[]))
    wanted=plan.get("condition","")
    ids_selected={};ev=[];late=0;outside=Counter();examined=0
    qargs=[];w=[]
    if ids:
        w.append("nct IN ("+",".join("?" for _ in ids)+")");qargs.extend(ids)
    if not ids or plan.get("explicit_date"):
        w.append("("+" OR ".join(k+" BETWEEN ? AND ?" for k in events)+")")
        qargs.extend([x for k in events for x in (start,end)])
    if not ids:w.append("study_type='INTERVENTIONAL'")
    q="SELECT * FROM study"+(" WHERE "+" AND ".join(w) if w else "")+" ORDER BY nct"
    @lru_cache(maxsize=65536)
    def condition_match(value):
        return bool(qi.indication_basis(wanted,[value],""))
    with closing(connect()) as c:
        for row in c.execute(q,qargs):
            examined+=1
            if wanted:
                cond=json.loads(row["conditions"])
                if not any(condition_match(x) for x in cond) and not ((not cond or any(qi._BROAD.fullmatch(qi.norm(x)) for x in cond) or (wanted=="Bladder Cancer" and any("neuroendocrine" in x.casefold() for x in cond))) and qi.record_basis(wanted,cond,row["title"])):
                    outside["condition_not_confirmed"]+=1;continue
            if labels and not any(product_match(i,labels) for i in json.loads(row["interventions"])):
                outside["named_intervention_not_confirmed"]+=1;continue
            if site_names and not site_names.intersection(json.loads(row["sites"])):
                outside["site_filter"]+=1;continue
            if phase_set and not phase_set.intersection(json.loads(row["phases"])):
                outside["phase_filter"]+=1;continue
            dates=[(k,row[k]) for k in events if row[k] and start<=row[k]<=end]
            if not dates:
                outside["event_outside_period"]+=1;continue
            if not row["updated"] or row["updated"]>cutoff:
                late+=1
                continue
            nct=row["nct"];ids_selected[nct]={"member":row["member"],"sha":row["sha"]}
            ev.extend({"id":nct,"source":"ctgov","type":k,"date":day,"date_field":FIELDS[k],
               "url":"https://clinicaltrials.gov/study/"+nct,"raw_page_sha256":row["sha"],
               "archive_sha256":r["sha256"]} for k,day in dates)
    all_count=len(ids_selected);selected=dict(list(ids_selected.items())[:max_protocols]);kept=set(selected)
    actual=[e for e in ev if e["id"] in kept]
    status="complete_snapshot_selection" if not late and all_count<=max_protocols and not info["invalid"] and r["captured_at"][:10]>=end and cutoff>=r["captured_at"][:10] else "partial_snapshot_selection"
    warnings=["Локальная выборка по заявленным точным именам/условиям; семантика поиска отличается от глобального ранжирования CT.gov.",
       "Архив содержит текущую версию записей, а не все исторические обновления."]
    if cutoff<r["captured_at"][:10]:warnings.append("Исторический срез неполон: доступны только версии текущего архива с датой обновления не позднее среза.")
    if ids and set(ids)-set(ids_selected):warnings.append("Не найдены или не соответствуют условиям: "+", ".join(sorted(set(ids)-set(ids_selected))))
    if late:warnings.append(str(late)+" записей обновлены после даты среза; их исторические версии недоступны.")
    if all_count>max_protocols:warnings.append("Полный список отобранных ID сохранен; клиническая проекция ограничена "+str(max_protocols)+" протоколами.")
    coverage=[{"source":"ctgov","event":k,"found":sum(e["type"]==k for e in ev),"processed":sum(e["type"]==k for e in actual),
         "unique":sum(e["type"]==k for e in actual),"pages":None,"remaining":sum(e["type"]==k for e in ev)-sum(e["type"]==k for e in actual),
         "status":status,"reasons":warnings,"source_url":"https://clinicaltrials.gov/data-api/how-download-study-records"} for k in events]
    atomic_json(root/"selection.json",{"plan_sha256":plan["plan_sha256"],"index":info,"all_selected":ids_selected,
      "projected_ids":list(selected),"events":ev,"examined":examined,"excluded":dict(outside),"later_version_excluded":late,"status":status})
    return {"scope":dict(plan,product_labels=labels),"records":ArchiveRecords(selected,path,r["captured_at"]),"events":actual,
      "coverage":coverage,"warnings":warnings,"conflicts":[],"selection_counts":{"examined":examined,"selected":all_count,"projected":len(selected),"later_version_excluded":late,"offset":0,"next_offset":len(selected) if all_count>len(selected) else None}}
def selection_receipt(plan,filename):
    from universal_scope import validate_plan
    validate_plan(plan)
    f=Path(filename)
    if not f.is_file() or f.stat().st_size>256*1024**2:raise ValueError("Selection receipt missing or too large")
    x=json.loads(f.read_text())
    if x["plan_sha256"]!=plan["plan_sha256"]:raise ValueError("Selection plan changed")
    current=index_status()
    if current.get("status")!="indexed" or x["index"]["archive_sha256"]!=current["archive_sha256"] or x["index"]["index_sha256"]!=current["index_sha256"]:raise ValueError("Frozen snapshot changed")
    return x

def continuation(plan,root,filename,offset,max_protocols=2000):
    x=selection_receipt(plan,filename)
    all_rows=x["all_selected"];total=len(all_rows)
    if type(offset)is not int or not 0<=offset<total or not 1<=max_protocols<=2000:raise ValueError("Invalid selection range")
    ids=sorted(all_rows)[offset:offset+max_protocols]
    rows={n:all_rows[n] for n in ids};kept=set(ids)
    ev=[e for e in x["events"] if e["id"] in kept]
    with closing(connect()) as c:
        for n in ids:
            row=c.execute("SELECT member,sha FROM study WHERE nct=?",(n,)).fetchone()
            if not row or dict(row)!=rows[n]:raise ValueError("Frozen selection record differs from index")
    r=receipt("ctgov_full");path=ROOT/"ctgov_full"/r["filename"]
    warnings=["Отдельная часть сохраненной выборки; не объединять числа кандидатов разных частей без дедупликации.",
        "Историческая полнота не устанавливается; весь список выбранных ID сохранен."]
    coverage=[{"source":"ctgov","event":k,"found":sum(e["type"]==k for e in x["events"]),"processed":sum(e["type"]==k for e in ev),
        "unique":sum(e["type"]==k for e in ev),"remaining":sum(e["type"]==k for e in x["events"])-sum(e["type"]==k for e in ev),
        "status":"partial_snapshot_selection","reasons":warnings,"source_url":"https://clinicaltrials.gov/data-api/how-download-study-records"} for k in plan["events"]]
    root=Path(root);root.mkdir(mode=0o700,parents=True,exist_ok=True)
    atomic_json(root/"selection.json",dict(x,projected_ids=ids,projected_offset=offset))
    return {"scope":dict(plan,product_labels=labels_for(plan.get("products",[]),plan["as_of"])),"records":ArchiveRecords(rows,path,r["captured_at"]),"events":ev,"coverage":coverage,"warnings":warnings,"conflicts":[],
         "selection_counts":{"examined":x["examined"],"selected":total,"projected":len(ids),"later_version_excluded":x["later_version_excluded"],"offset":offset,"next_offset":offset+len(ids) if offset+len(ids)<total else None}}

if __name__=="__main__":build()
