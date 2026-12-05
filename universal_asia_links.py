"""Reference-only Asia linkage over CT.gov snapshot.

Native identifiers are extracted exclusively from explicit protocol identifier fields.
Neither a foreign identifier nor a location constitutes access to its national registry.
No native content, dates, completeness, equivalence or approval is inferred.
"""
from pathlib import Path
from collections import Counter,defaultdict
from contextlib import closing
import json,re,sqlite3,zipfile,hashlib,os,shutil,time
from universal_warehouse import ROOT,verify,receipt,stamp,sha_file,RESERVE
from universal_index import INDEX,index_status,labels_for,product_match
from universal_scope import digest
from retrieval_coverage.registries import registry_identifiers
from retrieval_coverage.transport import atomic_json
import query_indications as qi

DB=ROOT/"asia-ctgov-links.sqlite3";META=ROOT/"asia-ctgov-links.json"
NATIVE={"jrct":"JP","umin":"JP","cde":"CN","chictr":"CN"}
LANDING={"jrct":"https://jrct.mhlw.go.jp/en-top","umin":"https://www.umin.ac.jp/ctr/index.htm",
         "cde":"https://www.chinadrugtrials.org.cn/index.html","chictr":"https://www.chictr.org.cn/indexEN.html"}
def links(module):
    fields=[("orgStudyIdInfo",module.get("orgStudyIdInfo",{}))]
    fields += [(f"secondaryIdInfos[{i}]",x) for i,x in enumerate(module.get("secondaryIdInfos") or [])]
    out={}
    for path,x in fields:
        if not isinstance(x,dict):continue
        value=x.get("id","")
        # Scan the ID field itself, never the description or intervention text.
        for src,ids in registry_identifiers(value).items():
            if src not in NATIVE:continue
            for v in ids:
                out[(src,v)]={"source":src,"native_id":v,"field":"protocolSection.identificationModule."+path+".id","original":value,"id_type":x.get("type"),"domain":x.get("domain")}
    return list(out.values())
def status():
    if not DB.is_file() or not META.is_file():return {"status":"not_indexed"}
    x=json.loads(META.read_text())
    if x["archive_sha256"]!=receipt("ctgov_full").get("sha256") or x["index_bytes"]!=DB.stat().st_size:return {"status":"stale"}
    return x
def build():
    if status()["status"]=="indexed":return status()
    p,r=verify("ctgov_full")
    info=index_status()
    if info.get("status")!="indexed" or info["invalid"]:raise ValueError("Verified full CT.gov index required")
    tmp=DB.with_suffix(".building.sqlite3")
    if tmp.exists():raise ValueError("Inspect interrupted build first")
    counts=Counter();errors=[];t=time.monotonic()
    with closing(sqlite3.connect(tmp)) as c,zipfile.ZipFile(p) as z:
        c.executescript("""PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE link(nct TEXT,native_source TEXT,native_id TEXT,field TEXT,original TEXT,id_type TEXT,domain TEXT,record_sha256 TEXT,
          PRIMARY KEY(nct,native_source,native_id));
        """)
        batch=[]
        for i in z.infolist():
            if i.is_dir() or not i.filename.endswith(".json"):continue
            try:
                raw=z.read(i);x=json.loads(raw);m=x["protocolSection"]["identificationModule"];nct=m["nctId"]
                if not re.fullmatch(r"NCT\d{8}",nct):raise ValueError("ID")
                found=links(m)
                if found:
                    h=hashlib.sha256(raw).hexdigest()
                    for a in found:batch.append((nct,a["source"],a["native_id"],a["field"],a["original"],a["id_type"],a["domain"],h));counts[a["source"]]+=1
                counts["scanned"]+=1
                if len(batch)>=1000:c.executemany("INSERT INTO link VALUES(?,?,?,?,?,?,?,?)",batch);batch=[]
                if counts["scanned"]%100000==0:
                    c.commit();print("Asia cross-reference scan",counts["scanned"],flush=True)
                    if shutil.disk_usage(ROOT).free<RESERVE:raise RuntimeError("Disk guard")
            except (KeyError,ValueError,TypeError,AttributeError,zipfile.BadZipFile) as e:
                errors.append({"member":i.filename,"reason":type(e).__name__})
        if batch:c.executemany("INSERT INTO link VALUES(?,?,?,?,?,?,?,?)",batch)
        c.execute("CREATE INDEX link_source ON link(native_source,native_id)")
        n=c.execute("SELECT COUNT(*) FROM link").fetchone()[0]
        trials=c.execute("SELECT COUNT(DISTINCT nct) FROM link").fetchone()[0]
        by={s:{"links":a,"ctgov_protocols":b,"native_id_labels":d} for s,a,b,d in c.execute("SELECT native_source,COUNT(*),COUNT(DISTINCT nct),COUNT(DISTINCT native_id) FROM link GROUP BY native_source")}
        c.execute("ATTACH DATABASE ? AS clinical",(str(INDEX),))
        mismatch=c.execute("SELECT COUNT(*) FROM link l LEFT JOIN clinical.study s ON s.nct=l.nct WHERE s.nct IS NULL OR s.sha!=l.record_sha256").fetchone()[0]
        if counts["scanned"]!=info["rows"] or errors or mismatch or c.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError(f"Scan/accounting mismatch: {len(errors)} errors, {mismatch} hashes")
        c.commit()
    os.replace(tmp,DB)
    result={"status":"indexed","archive_sha256":r["sha256"],"captured_at":r["captured_at"],"indexed_at":stamp(),"scanned":counts["scanned"],"links":n,"ctgov_protocols":trials,"by_source":by,"invalid":len(errors),"index_bytes":DB.stat().st_size,"index_sha256":sha_file(DB),"seconds":round(time.monotonic()-t,2),"scope":"Explicit registry ID labels in CT.gov protocol identifier fields; no native registry records."}
    atomic_json(META,result);print(json.dumps(result,ensure_ascii=False),flush=True);return result

def select(plan,limit=500):
    """Separate CT.gov contextual records, matching disease and dates.
    Preserve actual NCT event semantics and report unverified advanced predicates."""
    regions=set(plan["registries"])&{"JP","CN"}
    base={"source":"ctgov_asia_context","status":"not_requested","records":[],"counts":{}}
    if not regions:return base
    info=status()
    if info.get("status")!="indexed":return dict(base,status="not_indexed")
    # Index represents current-vintage context, not known-at-past native evidence.
    if plan["as_of"]<info["captured_at"][:10]:return dict(base,status="after_cutoff")
    labels=labels_for(plan.get("products",[]),plan["as_of"])
    advanced=bool(plan.get("mechanisms") or plan.get("classes") or plan.get("targets") or plan.get("specific_modalities") or plan.get("sites"))
    wanted=plan.get("condition","")
    native_sources=[k for k,v in NATIVE.items() if v in regions]
    country_names={"JP":{"Japan"},"CN":{"China"}}
    event_fields=[x for x in plan["events"] if x in ("first_posted","updated","results_posted")]
    if not event_fields:return dict(base,status="unsupported_event")
    where="("+" OR ".join("s."+k+" BETWEEN ? AND ?" for k in event_fields)+")"
    args=[x for k in event_fields for x in (plan["start"],plan["end"])]
    ids=plan.get("identifiers") or []
    if ids:
        where+=" AND s.nct IN ("+",".join("?" for _ in ids)+")";args+=ids
    counts=Counter();by=Counter();records=[]
    with closing(sqlite3.connect("file:"+str(INDEX)+"?mode=ro",uri=True)) as c:
        c.row_factory=sqlite3.Row
        c.execute("ATTACH DATABASE ? AS asia",("file:"+str(DB)+"?mode=ro",))
        # Restrict before Python scan to explicit references or named locations.
        sel=",".join("?" for _ in native_sources)
        site_values=sorted({n for k in regions for n in country_names[k]})
        site_sql=" OR ".join("s.sites LIKE ?" for _ in site_values)
        sql="SELECT s.* FROM study s WHERE "+where+" AND s.updated<=? AND (EXISTS (SELECT 1 FROM asia.link l WHERE l.nct=s.nct AND l.native_source IN ("+sel+")) OR ("+site_sql+"))"
        args+=[plan["as_of"]]+native_sources+['%"'+x+'"% ' .strip() for x in site_values]
        for row in c.execute(sql+" ORDER BY s.updated DESC,s.nct",args):
            if not ids and row["study_type"]!="INTERVENTIONAL":continue
            conditions=json.loads(row["conditions"])
            if wanted and not qi.record_basis(wanted,conditions,row["title"]):continue
            products=json.loads(row["interventions"])
            if labels and not any(product_match(i,labels) for i in products):continue
            if plan.get("phases") and not set(plan["phases"])&set(json.loads(row["phases"])):continue
            related=[dict(x) for x in c.execute("SELECT native_source,native_id,field,original,record_sha256 FROM asia.link WHERE nct=? AND native_source IN ("+sel+")",(row["nct"],*native_sources))]
            for x in related:x["registry_home"]=LANDING[x["native_source"]]
            sites=json.loads(row["sites"]);site_regions=[k for k in sorted(regions) if country_names[k]&set(sites)]
            linked_regions=sorted({NATIVE[x["native_source"]] for x in related})
            if not linked_regions and not site_regions:continue
            counts["ctgov_context_protocols"]+=1
            if related:counts["explicit_native_id_protocols"]+=1
            for src in set(x["native_source"] for x in related):by[src]+=1
            for cc in site_regions:by["site_"+cc]+=1
            if len(records)>=limit:continue
            records.append({"id":row["nct"],"source":"ctgov_asia_context","url":"https://clinicaltrials.gov/study/"+row["nct"],"title":row["title"],"conditions":conditions,
                "products":[i["name"] for i in products],"phase":json.loads(row["phases"]),"site_regions":site_regions,"linked_regions":linked_regions,
                "native_references":related,"source_sha256":row["sha"],"archive_sha256":info["archive_sha256"],"scope_status":"scope_unverified" if advanced else "CTgov_context_only",
                "events":[{"type":k,"date":row[k],"source":"ctgov"} for k in event_fields if row[k] and plan["start"]<=row[k]<=plan["end"]]})
    return dict(base,status="reference_context_only",records=records,counts=dict(counts),by_source=dict(by),projected=len(records),truncated=counts["ctgov_context_protocols"]>len(records),
        limit="Контекст ClinicalTrials.gov: ссылки на идентификаторы азиатских реестров и площадки в Японии/Китае. Не является национальными данными; не прибавляется к числу национальных записей и не меняет статус их доступности.",snapshot=info["archive_sha256"])
if __name__=="__main__":build()
