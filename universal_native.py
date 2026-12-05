"""Authorized native Asian registry import, sealed input and explicit column semantics.

CLI only: the operator must provide the actual permission/document and assert that
the intended commercial/internal use is covered. This is not a permission grant.
No requests to restricted endpoints are made by this module.
"""
from pathlib import Path
from collections import Counter
import json,re,datetime as dt,shutil,os,unicodedata
from urllib.parse import urlsplit
from retrieval_coverage.national import OfficialExportAdapter,_load_bytes,_parse_rows,MAX_EXPORT_BYTES
from retrieval_coverage.registries import registry_identifiers
from retrieval_coverage.transport import atomic_json
from universal_warehouse import ROOT,RESERVE,stamp,sha_file
from universal_scope import digest
from universal_index import labels_for
from universal_asia_links import LANDING,NATIVE
import query_indications as qi

HOSTS={"jrct":{"jrct.mhlw.go.jp","jrct.niph.go.jp"},"umin":{"www.umin.ac.jp","upload.umin.ac.jp","center6.umin.ac.jp","www.umin.ac.jp"},
       "cde":{"www.chinadrugtrials.org.cn","chinadrugtrials.org.cn","www.cde.org.cn","cde.org.cn"},
       "chictr":{"www.chictr.org.cn","chictr.org.cn"}}
BLOCK={"jrct":"Full export requires explicit permission; live portal returned 503.",
       "umin":"UMIN prohibits commercial use and says commercial licences are not offered. Keep link-only context unless an applicable permission or changed terms is documented.",
       "cde":"Public search returned HTTP 202; no qualified bulk export established.",
       "chictr":"Portal responds, but no verified authorized full export has been obtained."}
TERMS={"jrct":"https://jrct.mhlw.go.jp/en-top","umin":"https://www.umin.ac.jp/ctr/csvdata.html",
       "cde":"https://www.chinadrugtrials.org.cn/index.html","chictr":"https://www.chictr.org.cn/indexEN.html"}
# Small reviewed disease dictionary, not a complete translation ontology.
ALIASES={"Prostate Cancer":["前列腺癌","前列腺肿瘤","前立腺癌","前立腺がん","前立腺腫瘍"],
         "Bladder Cancer":["膀胱癌","膀胱肿瘤","膀胱がん","膀胱腫瘍"],
         "Diabetes Mellitus, Type 2":["2型糖尿病","２型糖尿病","二型糖尿病","2 型糖尿病","2型糖尿病"],
         "Breast Cancer":["乳腺癌","乳癌","乳がん"],"Lung Cancer":["肺癌","肺がん"]}
def checked_url(source,u):
    p=urlsplit(u)
    if p.scheme!="https" or p.hostname not in HOSTS[source] or p.username or p.password:raise ValueError("Expected official HTTPS registry host")
    return u
def load_manifest(manifest):
    p=Path(manifest);m=json.loads(p.read_text())
    source=m.get("source")
    if source not in NATIVE:raise ValueError("Unknown native source")
    if m.get("rights_authorized") is not True or m.get("intended_use")!="internal_commercial_research":
        raise ValueError("Explicit operator confirmation of authorized use required")
    permission=Path(m.get("permission_document",""))
    if not permission.is_file() or not 1<=permission.stat().st_size<=10*1024**2:raise ValueError("Provide the actual permission/license document")
    f=Path(m.get("export",""))
    if not f.is_file() or not 1<=f.stat().st_size<=MAX_EXPORT_BYTES:raise ValueError("Missing or oversized export")
    if f.resolve()==permission.resolve():raise ValueError("Permission and export must be different files")
    checked_url(source,m["origin_url"])
    field_map=m.get("field_map",{})
    if not isinstance(field_map,dict) or not all(isinstance(k,str) and isinstance(v,str) and v for k,v in field_map.items()):raise ValueError("Invalid column mapping")
    if not {"source_id","title","conditions","interventions"}<=set(field_map):raise ValueError("Explicit mappings for ID, title, condition and interventions required")
    if len(set(field_map.values()))!=len(field_map):raise ValueError("Ambiguous mapping")
    if not any(k in field_map for k in ("registered","updated","published","results_posted")):raise ValueError("Explicitly mapped source date required")
    captured=dt.datetime.fromisoformat(m["captured_at"].replace("Z","+00:00"))
    if captured.tzinfo is None or captured>dt.datetime.now(dt.timezone.utc):raise ValueError("Invalid capture timestamp")
    return m,source,f,permission
def install(manifest):
    m,src,f,permission=load_manifest(manifest)
    a=OfficialExportAdapter(src,f,origin_url=m["origin_url"],captured_at=m["captured_at"],rights_authorized=True,
          field_map=m["field_map"],format=m.get("format"),encoding=m.get("encoding","utf-8-sig"))
    export_hash=sha_file(f)
    text,suffix,h=_load_bytes(f,a.encoding)
    rows=_parse_rows(text,(a.format or suffix.lstrip(".")).casefold())
    if not rows:raise ValueError("Empty file")
    result=[];ids=set();bad=[]
    mapping=m["field_map"]
    for ix,r in enumerate(rows):
        if not isinstance(r,dict) or not set(mapping.values())<=set(r):raise ValueError(f"Unmapped source fields at row {ix+1}")
        try:
            v=a._record(r,h);native=v.source_id
            known=registry_identifiers(native).get(src,[])
            if len(known)!=1 or known[0].casefold()!=native.strip().casefold():raise ValueError("Native registry ID format")
            native=known[0]
            if native.casefold() in ids:raise ValueError("Duplicate native ID: split versions before admission")
            ids.add(native.casefold())
            dates={k:d for k,d in v.dates.items() if k in mapping}
            for k in dates:
                if dates[k]>m["captured_at"][:10]:raise ValueError("Event after capture")
            md=v.metadata
            url=v.url
            try:checked_url(src,url)
            except ValueError:url=m["origin_url"]
            result.append({"id":native,"source":src,"title":v.title,"conditions":md["conditions"],
                "products":md["interventions"],"phase":v.phases,"status":md["status"],"locations":v.countries,
                "dates":dates,"url":url,"row_num":ix+1,"row_sha256":digest(r),"source_sha256":export_hash,"secondary_ids":v.identifiers})
        except (ValueError,TypeError,KeyError,AttributeError) as e:
            bad.append({"row":ix+1,"reason":str(e)[:150]})
    if bad:raise ValueError("Export rejected: "+json.dumps({"invalid":len(bad),"examples":bad[:8]},ensure_ascii=False))
    root=ROOT/"native_authorized"/src
    if shutil.disk_usage(ROOT).free<RESERVE+f.stat().st_size+permission.stat().st_size+10*1024**2:raise ValueError("Disk guard")
    if sha_file(f)!=export_hash:raise ValueError("Source modified during import")
    perm_hash=sha_file(permission)
    dest=root/export_hash;dest.mkdir(mode=0o700,parents=True,exist_ok=True)
    for srcfile,filename,expected in [(f,"export"+''.join(f.suffixes[-2:]),export_hash),(permission,"permission"+permission.suffix,perm_hash)]:
        target=dest/filename
        if target.exists():
            if sha_file(target)!=expected:raise ValueError("Sealed input differs")
        else:
            with srcfile.open("rb") as a0,target.open("xb") as b0:shutil.copyfileobj(a0,b0)
            target.chmod(0o600)
            if sha_file(target)!=expected:raise ValueError("Copy integrity")
    atomic_json(dest/"records.json",result)
    r={"source":src,"status":"authorized_export_imported","rows":len(result),"captured_at":a.captured_at,
       "indexed_at":stamp(),"sha256":export_hash,"normalized_sha256":sha_file(dest/"records.json"),"permission_sha256":perm_hash,
       "rights_basis":"operator_attested_permission_document_retained; independent legal qualification not asserted",
       "origin_url":m["origin_url"],"url":m["origin_url"],"terms":TERMS[src],"scope":"Supplied file only; source-wide completeness and historical version coverage unknown",
       "field_map":mapping,"date_fields":sorted({k for x in result for k in x["dates"]})}
    atomic_json(dest/"receipt.json",r);atomic_json(root/"active.json",r)
    print(json.dumps(r,ensure_ascii=False),flush=True);return r
def status(source):
    f=ROOT/"native_authorized"/source/"active.json"
    if not f.is_file():return {"source":source,"status":"authorization_or_export_required","url":LANDING[source],"terms":TERMS[source],"reason":BLOCK[source]}
    x=json.loads(f.read_text())
    if x["source"]!=source or not re.fullmatch(r"[a-f0-9]{64}",x["sha256"]):raise ValueError("Invalid native receipt")
    return x
def match_condition(condition,conditions,title):
    if not condition:return True
    c=[conditions] if isinstance(conditions,str) else conditions
    if qi.record_basis(condition,c,title):return True
    # Match explicit condition field, not a mention of another disease in trial description.
    s=unicodedata.normalize("NFKC","; ".join(c))
    return any(unicodedata.normalize("NFKC",x) in s for x in ALIASES.get(condition,[]))
def select(source,plan):
    r=status(source);base={"records":[],"events":[],"coverage":[]}
    def cov(event,status,found=None,reason=None):
        base["coverage"].append({"source":source,"event":event,"status":status,"found":found,"processed":found,
            "unique":found,"remaining":None,"source_url":r["url"],"reasons":[reason or r.get("reason",r.get("scope",""))]})
    if r["status"]!="authorized_export_imported":
        cov("national_clinical_records",r["status"]);return base
    if r["captured_at"][:10]>plan["as_of"]:
        cov("national_clinical_records","after_cutoff",None,"Current supplied export is newer than cutoff.");return base
    p=ROOT/"native_authorized"/source/r["sha256"]/"records.json"
    if sha_file(p)!=r["normalized_sha256"]:raise ValueError("Native index hash mismatch")
    rows=json.loads(p.read_text())
    if len(rows)!=r["rows"]:raise ValueError("Native row accounting")
    labels=labels_for(plan.get("products",[]),plan["as_of"])
    advanced=bool(plan.get("mechanisms") or plan.get("classes") or plan.get("targets") or plan.get("specific_modalities") or plan.get("sites"))
    supported={"first_posted":"published","updated":"updated","results_posted":"results_posted"}
    if set(plan["events"])=={"first_posted","updated","results_posted"}:supported["registered"]="registered"
    lanes={k:field for k,field in supported.items() if (k in plan["events"] or k=="registered") and field in r["date_fields"]}
    for x in rows:
        if not match_condition(plan.get("condition",""),x["conditions"],x["title"]):continue
        names=re.split(r"[;|、；\n]+",x["products"])
        if labels and not any(qi.norm(n) in vals for n in names for vals in labels.values()):continue
        if plan.get("phases") and not set(plan["phases"])&set(x["phase"]):continue
        if plan.get("identifiers") and not set(plan["identifiers"])&{v for a in x["secondary_ids"].values() for v in a}:continue
        ev=[{"type":k,"date":x["dates"][field],"field":field} for k,field in lanes.items() if field in x["dates"] and len(x["dates"][field])==10 and plan["start"]<=x["dates"][field]<=plan["end"]]
        if not ev:continue
        row=dict(x,scope_status="scope_unverified" if advanced else "metadata_match",events=ev)
        base["records"].append(row)
        base["events"] += [{"id":x["id"],"source":source,"url":x["url"],"source_sha256":x["source_sha256"],"row_sha256":x["row_sha256"],"type":e["type"],"date":e["date"],"date_field":e["field"]} for e in ev]
    for event in lanes:
        n=sum(x["type"]==event for x in base["events"])
        cov(event,"partial_metadata_selection",n,"Authorized file only; source-wide completeness unknown. Native event semantics retained; partial dates excluded from exact-date selection; advanced filters may remain unresolved.")
    for event in plan["events"]:
        if event not in lanes:cov(event,"unavailable_date_field",None,"No explicitly mapped equivalent date in supplied file.")
    return base

if __name__=="__main__":
    import sys
    if len(sys.argv)!=2:raise SystemExit("Usage: universal_native.py manifest.json")
    install(sys.argv[1])
