"""Exact local ChEMBL structure lookup, not a therapeutic similarity claim."""
import csv,gzip,json,os,re,sqlite3,shutil
from contextlib import closing
from universal_warehouse import ROOT,verify,sha_file,stamp,RESERVE,receipt
from retrieval_coverage.transport import atomic_json
DB=ROOT/"structure.sqlite3";META=ROOT/"structure-index.json"
def build():
    p,r=verify("chembl_structures")
    tmp=DB.with_suffix(".building.sqlite3")
    if tmp.exists():raise ValueError("Inspect interrupted build first")
    c=sqlite3.connect(tmp)
    c.execute("PRAGMA journal_mode=OFF")
    c.execute("PRAGMA synchronous=OFF")
    c.execute("CREATE TABLE structures(chembl_id TEXT PRIMARY KEY,smiles TEXT,inchi_key TEXT)")
    n=0;bad=0;keys=0;batch=[]
    with gzip.open(p,"rt",encoding="utf-8",newline="") as f:
        rows=csv.DictReader(f,delimiter="\t")
        if not {"chembl_id","canonical_smiles","standard_inchi_key"}<=set(rows.fieldnames or []):raise ValueError("ChEMBL header")
        for r0 in rows:
            id=r0["chembl_id"];sm=r0["canonical_smiles"];key=r0["standard_inchi_key"]
            if not re.fullmatch(r"CHEMBL\d+",id) or not sm or not re.fullmatch(r"[A-Z]{14}-[A-Z]{10}-[A-Z]",key):bad+=1;continue
            batch.append((id,sm,key));n+=1
            if len(batch)>=10000:
                c.executemany("INSERT INTO structures VALUES (?,?,?)",batch);batch=[]
                if n%100000==0:
                    c.commit()
                    if shutil.disk_usage(ROOT).free<RESERVE:raise RuntimeError("Disk guard")
                    print(n,flush=True)
        if batch:c.executemany("INSERT INTO structures VALUES (?,?,?)",batch)
    c.execute("CREATE INDEX structure_key ON structures(inchi_key)")
    c.commit()
    assert c.execute("SELECT COUNT(*) FROM structures").fetchone()[0]==n
    assert c.execute("PRAGMA quick_check").fetchone()[0]=="ok"
    c.close();os.replace(tmp,DB)
    out={"status":"indexed","rows":n,"unparsed_rows":bad,"sha256":sha_file(DB),"created_at":stamp(),"source_sha256":r["sha256"],"source_capture":r["captured_at"]}
    atomic_json(META,out);print(json.dumps(out),flush=True);return out
def lookup(value,cutoff=None):
    if not isinstance(value,str):raise ValueError("Provide ChEMBL ID or InChIKey")
    v=value.strip().upper()
    col="chembl_id" if re.fullmatch(r"CHEMBL\d+",v) else "inchi_key" if re.fullmatch(r"[A-Z]{14}-[A-Z]{10}-[A-Z]",v) else None
    if not col:raise ValueError("Provide exact ChEMBL ID or InChIKey")
    if not DB.is_file() or not META.is_file():return {"status":"unavailable","records":[]}
    m=json.loads(META.read_text())
    if cutoff and m["source_capture"][:10]>cutoff:return {"status":"after_cutoff","records":[]}
    with closing(sqlite3.connect("file:"+str(DB)+"?mode=ro",uri=True)) as c:
        c.row_factory=sqlite3.Row
        rows=[dict(r) for r in c.execute("SELECT * FROM structures WHERE "+col+"=? ORDER BY chembl_id LIMIT 21",(v,))]
    return {"status":"exact_structure_context" if rows else "not_found","records":rows[:20],"truncated":len(rows)>20,
        "source_sha256":m["source_sha256"],"source_capture":m["source_capture"],"source_url":"https://www.ebi.ac.uk/chembl/",
        "limit":"Exact ChEMBL structure context. Equal structure identifier does not prove equal drug product, clinical efficacy, rights or indication."}
if __name__=="__main__":build()
