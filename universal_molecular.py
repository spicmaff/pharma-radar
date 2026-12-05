"""Subprocess boundary for isolated RDKit/Biopython, plus official ChEMBL lookup."""
from pathlib import Path
import subprocess,json,os,re,hashlib,urllib.request,urllib.parse,time
from universal_warehouse import ROOT,stamp
from retrieval_coverage.transport import atomic_json
PY=Path(os.environ.get("RADAR_MOLECULAR_PYTHON",Path(__file__).parent.parent/"runtime/molecular/bin/python"))
def calculate(b):
    if not isinstance(b,dict) or b.get("op") not in ("describe","compare","conformers","sequence"):raise ValueError("Unknown tool")
    if set(b)-{"op","smiles","other_smiles","sequence","other_sequence"}:raise ValueError("Unknown tool inputs")
    if not PY.is_file():return {"status":"unavailable","reason":"molecular runtime not installed"}
    raw=json.dumps(b,ensure_ascii=False,allow_nan=False).encode()
    if len(raw)>20000:raise ValueError("Input bound")
    try:
        r=subprocess.run([str(PY),"-B",str(Path(__file__).with_name("universal_molecular_worker.py"))],input=raw,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=45,check=True)
        v=json.loads(r.stdout)
        if v.get("status")=="calculated" and v.get("input_sha256")!=hashlib.sha256(raw).hexdigest():raise ValueError("Molecular receipt mismatch")
        return v
    except (subprocess.SubprocessError,OSError,ValueError) as e:return {"status":"unavailable","reason":type(e).__name__}

def lookup_chembl(name,cutoff):
    """Exact preferred-name match only, retain raw HTTP response and date.
    A matching ChEMBL record is a structure candidate, not cross-database identity."""
    if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 +.()/-]{1,100}",name):
        return {"status":"unsupported_name"}
    root=ROOT/"chembl_lookup";root.mkdir(mode=0o700,parents=True,exist_ok=True)
    url="https://www.ebi.ac.uk/chembl/api/data/molecule.json?"+urllib.parse.urlencode({"pref_name__iexact":name,"limit":20})
    key=hashlib.sha256(url.encode()).hexdigest();p=root/(key+".json")
    try:
        if p.is_file():v=json.loads(p.read_text())
        else:
            with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"PharmaRadar/Universal public chemistry lookup"}),timeout=10) as f:
                raw=f.read(4*1024**2+1)
                if len(raw)>4*1024**2:raise ValueError("Response bound")
            parsed=json.loads(raw);h=hashlib.sha256(raw).hexdigest();(root/(h+".raw")).write_bytes(raw)
            v={"body":parsed,"sha256":h,"url":url,"captured_at":stamp(),"terms":"https://www.ebi.ac.uk/chembl/"}
            atomic_json(p,v)
        if v["captured_at"][:10]>cutoff:return {"status":"after_cutoff","source":{k:v[k] for k in ("url","sha256","captured_at","terms")}}
        exact=[x for x in v["body"].get("molecules",[]) if str(x.get("pref_name") or "").casefold()==name.casefold()]
        rows=[]
        for x in exact:
            s=x.get("molecule_structures") or {}
            rows.append({"chembl_id":x["molecule_chembl_id"],"name":x["pref_name"],"molecule_type":x.get("molecule_type"),
                        "smiles":s.get("canonical_smiles"),"inchi_key":s.get("standard_inchi_key"),
                        "source_url":"https://www.ebi.ac.uk/chembl/explore/compound/"+x["molecule_chembl_id"]})
        return {"status":"exact_name_context" if len(rows)==1 else "ambiguous" if rows else "empty","records":rows,
              "source":{k:v[k] for k in ("url","sha256","captured_at","terms")}}
    except (OSError,ValueError,KeyError) as e:return {"status":"unavailable","reason":type(e).__name__}
