"""Additive local identity/search index; preserves authority namespaces and dates.
No cross-source sameAs based solely on a name. FDA/EMA rows are contextual matches.
RxNorm active ingredient identities remain separate from precise salts, brands and MIN.
"""
from contextlib import closing
from pathlib import Path
import sqlite3,json,csv,zipfile,io,os,hashlib,datetime as dt,unicodedata
from collections import defaultdict,Counter
from functools import lru_cache
import query_indications as qi
from universal_warehouse import ROOT,verify,receipt,stamp,sha_file
from retrieval_coverage.transport import atomic_json
import query_fda

DB=ROOT/"identity.sqlite3"; META=ROOT/"identity.json"
def norm(v):return qi.norm(v)
def create(c):
    c.executescript("""CREATE TABLE identity(source TEXT NOT NULL,entity_id TEXT NOT NULL,kind TEXT NOT NULL,
       label TEXT NOT NULL,name TEXT NOT NULL,search_key TEXT NOT NULL,available_by TEXT NOT NULL,
       source_url TEXT NOT NULL,source_hash TEXT NOT NULL,locator TEXT NOT NULL,
       UNIQUE(source,entity_id,search_key,kind));
       CREATE INDEX identity_lookup ON identity(search_key,available_by);
       CREATE INDEX identity_entity ON identity(source,entity_id);
       CREATE TABLE source_version(source TEXT PRIMARY KEY,hash TEXT NOT NULL,available_by TEXT NOT NULL);
       """)
def build():
    ROOT.mkdir(exist_ok=True,parents=True);tmp=DB.with_suffix(".building.sqlite3")
    if tmp.exists():os.replace(tmp,tmp.with_name("identity-interrupted-"+stamp().replace(":","")+".sqlite3"))
    c=sqlite3.connect(tmp);create(c);counts={};errors={}
    def rows(source,values):
        path,r=verify(source);avail=r["captured_at"][:10]
        before=c.total_changes
        def iterable():
            for eid,kind,label,name,loc,url in values(path,r):
                if not isinstance(name,str) or not name.strip() or len(name)>2000:continue
                k=norm(name)
                if k:yield (source,str(eid),kind,label,name,k,avail,url or r["url"],r["sha256"],loc)
        c.executemany("INSERT OR IGNORE INTO identity VALUES (?,?,?,?,?,?,?,?,?,?)",iterable())
        counts[source]=c.total_changes-before;c.execute("INSERT INTO source_version VALUES (?,?,?)",(source,r["sha256"],avail))
        c.commit()
    def fda(path,r):
        with zipfile.ZipFile(path) as z:
            for a,num,b,i,f in query_fda._table(z,"Products",["ApplNo","ProductNo","DrugName","ActiveIngredient","Form"]):
                name=query_fda._decode(i);brand=query_fda._decode(b);form=query_fda._decode(f)
                if not name or name.casefold() in ("unknown","n/a","none","-"):continue
                eid=a.decode()+":"+num.decode()
                url="https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo="+a.decode()
                loc="Products.txt ApplNo="+a.decode()+" ProductNo="+num.decode()+" Form="+form
                yield eid,"fda_product",name,name,loc,url
                yield eid,"fda_product",name,brand,loc,url
    def ema(path,r):
        payload=json.loads(path.read_text())
        for ix,row in enumerate(payload["data"]):
            if row.get("category","").casefold()!="human":continue
            label=row.get("international_non_proprietary_name_common_name") or row.get("active_substance") or ""
            eid=row.get("ema_product_number") or row.get("medicine_url") or str(ix)
            if not isinstance(label,str) or not label.strip():continue
            for field in ("name_of_medicine","international_non_proprietary_name_common_name","active_substance"):
                value=row.get(field)
                if isinstance(value,str):
                    yield eid,"ema_product",label,value,"data["+str(ix)+"]."+field,row.get("medicine_url")
    def rxnorm(path,r):
        with zipfile.ZipFile(path) as z:
            name=next(k for k in z.namelist() if k.endswith("/RXNCONSO.RRF") or k=="RXNCONSO.RRF")
            with z.open(name) as f:
                for ix,line in enumerate(f,1):
                    a=line.decode("utf8").rstrip("\r\n").split("|")
                    if len(a)<18 or a[1]!="ENG" or a[11]!="RXNORM" or a[16]!="N":continue
                    tty=a[12]
                    if tty not in ("IN","PIN","MIN","BN","SCD","SBD","SCDC","SBDC","SCDG","SBDG"):continue
                    eid=a[0];label=a[14];kind={"IN":"ingredient","PIN":"precise_ingredient","MIN":"multi_ingredient","BN":"brand"}.get(tty,"clinical_product")
                    yield eid,kind,label,label,f"{name}:{ix}; RXCUI={eid}; TTY={tty}","https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm="+eid
    def hgnc(path,r):
        payload=json.loads(path.read_text())
        for ix,row in enumerate(payload["response"]["docs"]):
            if row.get("status")!="Approved":continue
            eid=row["hgnc_id"];label=row["symbol"]
            for field in ("symbol","name"):
                if isinstance(row.get(field),str):yield eid,"gene",label,row[field],f"response.docs[{ix}].{field}","https://www.genenames.org/data/gene-symbol-report/#!/hgnc_id/"+eid
            # Aliases are search proposals only, never exact gene identity.
    for source,fn in [("fda",fda),("ema",ema),("rxnorm",rxnorm),("hgnc",hgnc)]:
        try:rows(source,fn)
        except (ValueError,OSError,KeyError,StopIteration,sqlite3.Error,zipfile.BadZipFile) as e:
            c.rollback();errors[source]=type(e).__name__+": "+str(e)[:200]
    total=c.execute("SELECT COUNT(*) FROM identity").fetchone()[0]
    assert c.execute("PRAGMA quick_check").fetchone()[0]=="ok";c.close()
    os.replace(tmp,DB)
    result={"status":"indexed","rows":total,"source_counts":counts,"errors":errors,"sha256":sha_file(DB),"created_at":stamp()}
    atomic_json(META,result);print(json.dumps(result,ensure_ascii=False),flush=True);return result

def lookup(name,cutoff,limit=500):
    if not DB.is_file():return []
    with closing(sqlite3.connect("file:"+str(DB)+"?mode=ro",uri=True)) as c:
        c.row_factory=sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM identity WHERE search_key=? AND available_by<=? ORDER BY source,kind,entity_id LIMIT ?",(norm(name),cutoff,limit))]
def resolve(name,kind,cutoff):
    rows=lookup(name,cutoff)
    # Candidate clinical product labels are not transformed into molecular IDs.
    strict=lambda x:" ".join(unicodedata.normalize("NFKC",x).strip().casefold().split())
    rx=[r for r in rows if r["source"]=="rxnorm" and r["kind"] in ("ingredient","precise_ingredient") and strict(r["name"])==strict(name)]
    unique={(r["entity_id"],r["kind"]) for r in rx}
    if kind=="molecule" and len(unique)==1 and len(rows)<500:
        x=rx[0];return {"status":"resolved_native_ingredient_label","canonical_id":"RXNORM:"+x["entity_id"],
           "label":x["label"],"granularity":x["kind"],"evidence":x,
           "limit":"RxNorm ingredient identity at named label; no assertion of formulation, stereochemistry, clinical interchangeability or cross-source sameAs."}
    if kind=="molecule" and not unique:
        from universal_rx_brand import lookup as brand_lookup
        brand=brand_lookup(name,cutoff)
        if brand:return brand
    return {"status":"ambiguous" if len(unique)>1 else "context_only" if rows else "unresolved","canonical_id":None,
       "label":name,"evidence_count":len(rows),"contexts":rows[:20],"limit":"Exact name match is contextual, not proof of structural equivalence."}

def aliases_for(name,cutoff):
    rows=lookup(name,cutoff)
    # Candidate search expansions from single-ingredient regulator records.
    # No conversion of a mixture to one component, no cross-salt normalization.
    out=set()
    for source in ("fda","ema"):
        subset=[r for r in rows if r["source"]==source]
        labels={norm(r["label"]) for r in subset if not any(x in r["label"] for x in (";"," / "," + "))}
        if len(labels)!=1:continue
        label=next(iter(labels))
        with closing(sqlite3.connect("file:"+str(DB)+"?mode=ro",uri=True)) as c:
            for (v,) in c.execute("SELECT DISTINCT name FROM identity WHERE source=? AND label=? AND available_by<=? LIMIT 200",(source,subset[0]["label"],cutoff)):
                out.add(v)
    return sorted(out)
if __name__=="__main__":build()
