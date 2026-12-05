"""Exact RxNorm BN->IN relations, no fuzzy or cross-salt merges."""
from collections import defaultdict,Counter
from contextlib import closing
from pathlib import Path
import sqlite3,json,zipfile,os,unicodedata
from universal_warehouse import ROOT,verify,receipt,sha_file,stamp
from retrieval_coverage.transport import atomic_json
from universal_identity import DB as IDENTITY
DB=ROOT/"rxnorm-brands.sqlite3";META=ROOT/"rxnorm-brands.json"
def strict(x):return " ".join(unicodedata.normalize("NFKC",x).strip().casefold().split())
def build():
    path,r=verify("rxnorm")
    with closing(sqlite3.connect("file:"+str(IDENTITY)+"?mode=ro",uri=True)) as c:
        version=c.execute("SELECT hash FROM source_version WHERE source='rxnorm'").fetchone()
        if not version or version[0]!=r["sha256"]:raise ValueError("RxNorm source version differs")
        nodes={i:(k,n) for i,k,n in c.execute("SELECT entity_id,kind,name FROM identity WHERE source='rxnorm'")}
    edges=defaultdict(set);reverse=set();loc={}
    with zipfile.ZipFile(path) as z:
        member=next(x for x in z.namelist() if x.endswith("/RXNREL.RRF"))
        with z.open(member) as f:
            for ix,line in enumerate(f,1):
                a=line.decode("utf8").rstrip("\r\n").split("|")
                if len(a)<16 or a[10]!="RXNORM" or a[14] not in ("","N"):continue
                one,two,rel=a[0],a[4],a[7]
                if rel=="tradename_of" and nodes.get(two,("",))[0]=="brand":
                    edges[two].add(one);loc[(two,one)]=ix
                if rel=="has_tradename" and nodes.get(one,("",))[0]=="brand":reverse.add((one,two))
    labels=defaultdict(set);by_label=defaultdict(list)
    for brand,ingredients in edges.items():
        if len(ingredients)!=1:continue
        inn=next(iter(ingredients))
        if nodes.get(inn,("",))[0]!="ingredient" or (brand,inn) not in reverse:continue
        label=strict(nodes[brand][1]);labels[label].add(inn);by_label[label].append((brand,inn))
    tmp=DB.with_suffix(".building.sqlite3")
    if tmp.exists():raise ValueError("Inspect interrupted brand build")
    count=0
    with closing(sqlite3.connect(tmp)) as c:
        c.execute("CREATE TABLE brand(search_key TEXT PRIMARY KEY,brand_id TEXT,brand TEXT,ingredient_id TEXT,ingredient TEXT,locator TEXT)")
        for label,ids in labels.items():
            if len(ids)!=1 or len(by_label[label])!=1:continue
            brand,inn=by_label[label][0]
            c.execute("INSERT INTO brand VALUES(?,?,?,?,?,?)",(label,brand,nodes[brand][1],inn,nodes[inn][1],member+":"+str(loc[(brand,inn)])));count+=1
        c.commit()
        assert c.execute("PRAGMA quick_check").fetchone()[0]=="ok"
    os.replace(tmp,DB)
    m={"status":"indexed","rows":count,"source":"rxnorm_brand_relations","source_sha256":r["sha256"],"captured_at":r["captured_at"],"indexed_at":stamp(),"sha256":sha_file(DB),"bytes":DB.stat().st_size,"scope":"Unique exact RxNorm brand to one active ingredient; direct reciprocal relation; no formulation or salt equivalence."}
    atomic_json(META,m);print(json.dumps(m),flush=True);return m
def lookup(name,cutoff):
    if not DB.is_file() or not META.is_file():return None
    m=json.loads(META.read_text())
    if m["source_sha256"]!=receipt("rxnorm").get("sha256") or m["captured_at"][:10]>cutoff:return None
    with closing(sqlite3.connect("file:"+str(DB)+"?mode=ro",uri=True)) as c:
        c.row_factory=sqlite3.Row
        x=c.execute("SELECT * FROM brand WHERE search_key=?",(strict(name),)).fetchone()
    if not x:return None
    x=dict(x)
    return {"status":"resolved_native_brand_to_ingredient","canonical_id":"RXNORM:"+x["ingredient_id"],"label":x["ingredient"],"granularity":"ingredient","evidence":dict(x,source_sha256=m["source_sha256"],available_by=m["captured_at"][:10],url="https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm="+x["brand_id"]),"limit":m["scope"]}
if __name__=="__main__":build()
