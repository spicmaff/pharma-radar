"""Expert Demo: source-specific dated discovery using the existing audited retrieval core.
A registry jurisdiction is never inferred from trial site geography.
Raw pages and receipts are retained; incomplete retrieval never means no events.
"""
from pathlib import Path
from collections import Counter
import json, hashlib, re
from datetime import date
from retrieval_coverage.models import Query
from retrieval_coverage.engine import Retriever
from retrieval_coverage.transport import HttpTransport, atomic_json
from retrieval_coverage.registries import ClinicalTrialsGovAdapter
from retrieval_coverage.national import OfficialExportAdapter, source_capabilities
from query_indications import record_basis

FIELDS = {"first_posted":"studyFirstPostDateStruct","updated":"lastUpdatePostDateStruct",
          "results_posted":"resultsFirstPostDateStruct"}
SOURCES = {"US":"ctgov","JP":"jrct","CN":"cde"}

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def sha(data):
    return hashlib.sha256(data).hexdigest()

def ctgov(scope, root, *, page_size=100, seconds=120):
    """Use three disjoint *event types*; the same protocol can have all three."""
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    records={}; events={}; lanes=[]; warnings=[]
    transport=HttpTransport(root/"http",timeout=15,retries=1,max_bytes=32*1024*1024)
    for event,field in FIELDS.items():
        if event not in scope["events"]: continue
        query=Query("AREA[StudyType]INTERVENTIONAL",countries=scope.get("sites",[]),
                    since=scope["start"],until=scope["end"],date_field=event,
                    page_size=page_size,phases=scope.get("phases",[]),
                    options={"condition":scope["condition"]})
        report=Retriever({"ctgov":ClinicalTrialsGovAdapter(transport)},root/event,
                         transport=transport).run(query,max_pages_per_lane=128,seconds=seconds)
        # Read original HTTP bytes, not a reconstruction from normalized metadata.
        pages={}; malformed=0; mismatched=0; hit_ids=set()
        # The general cross-registry deduper may combine two distinct NCTs
        # linked by a secondary ID. Use sealed, pre-dedup source rows here.
        checkpoint=read_json(root/event/"checkpoint.json")
        source_rows=[]
        for lane in checkpoint["lanes"].values():
            for page in lane["pages"]:
                b=(root/event/page["path"]).read_bytes()
                if sha(b)!=page["sha256"]: raise ValueError("parsed page hash mismatch")
                source_rows.extend(json.loads(b)["records"])
        for candidate in source_rows:
            h=candidate["metadata"]["raw_sha256"]
            if h not in pages:
                b=(root/"http"/"blobs"/(h+".bin")).read_bytes()
                if sha(b)!=h: raise ValueError("raw HTTP page hash mismatch")
                pages[h]={row.get("protocolSection",{}).get("identificationModule",{}).get("nctId"):row
                          for row in json.loads(b)["studies"]}
            nct=candidate["source_id"]
            row=pages[h].get(nct)
            if row is None: malformed+=1; continue
            p=row["protocolSection"]; st=p["statusModule"]
            day=st.get(field,{}).get("date","")
            if not scope["start"]<=day<=scope["end"]:
                mismatched+=1; continue
            hit_ids.add(nct)
            if nct in records and records[nct]["raw"]!=row:
                warnings.append(nct+": record changed during collection; protocol excluded until reconciled")
                records[nct]["conflict"]=True
            else:
                records.setdefault(nct,{"raw":row,"raw_page_sha256":h,"retrieved_at":candidate["retrieved_at"],
                    "record_sha256":sha(json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode())})
            events[(nct,event,day)]={"id":nct,"source":"ctgov","type":event,"date":day,
                   "date_field":field,"url":candidate["url"],"raw_page_sha256":h}
        for c in report["coverage"]:
            lanes.append(dict(source="ctgov",event=event,found=c["found"],processed=c["processed"],
                parsed=c["parsed"],unique=len(hit_ids),pages=c["pages"],remaining=c["remaining"],
                status="complete" if c["complete"] and not malformed and not mismatched and c["found"]==len(hit_ids) else "partial",
                reasons=c["errors"]+([{"malformed":malformed,"date_mismatch":mismatched}] if malformed or mismatched else []),
                source_url="https://clinicaltrials.gov/data-api/api"))
    conflicts={k for k,v in records.items() if v.get("conflict")}
    if conflicts:
        for lane in lanes: lane["status"]="partial"
    result={"scope":scope,"coverage":lanes,"events":list(events.values()),"records":records,"warnings":warnings,
            "conflicts":sorted(conflicts)}
    atomic_json(root/"discovery.json",result)
    return result

def national_sources(scope, root, manifest=None):
    """Search only explicitly supplied, authorised, mapped native exports.
    Never claim that a CT.gov study in Japan/China is a national record.
    """
    capabilities=source_capabilities()
    if isinstance(capabilities,list): capabilities={v["source"]:v for v in capabilities}
    root=Path(root); manifest=manifest or {}
    coverage=[]; records=[]
    for country in scope["registries"]:
        if country=="US": continue
        name=SOURCES[country]; cfg=manifest.get(name)
        default_url={"jrct":"https://jrct.mhlw.go.jp/search?language=en",
                     "cde":"https://www.chinadrugtrials.org.cn/"}[name]
        if not cfg:
            coverage.append(dict(source=name,event="native_export",status="export_required",found=None,
                       processed=None,unique=None,pages=0,remaining=None,source_url=default_url,
                       reasons=["No authorised current native export; zero records is not zero trials."]))
            continue
        # The file path is operator-controlled through CLI, never supplied by a browser.
        adapter=OfficialExportAdapter(name, cfg["path"],origin_url=cfg["origin_url"],
           captured_at=cfg["captured_at"],rights_authorized=cfg.get("rights_authorized") is True,
           field_map=cfg["field_map"],format=cfg.get("format"),encoding=cfg.get("encoding","utf-8-sig"))
        for event in scope["events"]:
            date_field="registered" if event=="first_posted" else event
            query=Query(scope["condition"],since=scope["start"],until=scope["end"],date_field=date_field,page_size=100)
            rep=Retriever({name:adapter},root/name/event).run(query,max_pages_per_lane=128,seconds=120)
            records.extend(rep["records"])
            for c in rep["coverage"]:
                coverage.append(dict(source=name,event=event,status="export_only" if c["complete"] else "partial",
                    found=c["found"],processed=c["processed"],unique=c["unique_parsed"],pages=c["pages"],remaining=c["remaining"],
                    source_url=cfg["origin_url"],reasons=c["errors"]+["Coverage limited to supplied file; completeness of registry not established."]))
    return coverage,records

def independent_check(scope, root, baseline):
    other=ctgov(scope,root,page_size=67)
    a={(x["id"],x["type"],x["date"]) for x in baseline["events"]}
    b={(x["id"],x["type"],x["date"]) for x in other["events"]}
    return {"same_event_ids":a==b,"first_count":len(a),"second_count":len(b),
            "first_only":sorted(a-b),"second_only":sorted(b-a),
            "both_complete":all(x["status"]=="complete" for x in baseline["coverage"]+other["coverage"]),
            "method":"Independent page-size traversal, same query semantics; not an external ground truth."}
