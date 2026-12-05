"""Independent Health Canada current-vintage public API records, not CT.gov."""
from collections import defaultdict
import json
from universal_warehouse import verify,receipt
from universal_scope import digest
from universal_index import labels_for
import query_indications as qi

URL="https://health-products.canada.ca/api/clinical-trial/protocol/?lang=en&type=json"
def read(source):
    p,r=verify(source)
    v=json.loads(p.read_bytes())
    if not isinstance(v,list) or len(v)!=r["rows"]:raise ValueError("Canada row accounting")
    return v,r
def select(plan):
    p,pr=read("ca_protocol");d,dr=read("ca_drugproduct")
    if len({r["protocol_id"] for r in p})!=len(p):raise ValueError("Canada duplicated protocol ID")
    by=defaultdict(list)
    for x in d:by[x["protocol_id"]].append(x)
    labels=labels_for(plan.get("products",[]),plan["as_of"])
    advanced=bool(plan.get("mechanisms") or plan.get("classes") or plan.get("targets") or plan.get("specific_modalities") or plan.get("phases") or plan.get("identifiers") or plan.get("sites"))
    records=[];events=[]
    # No current metadata is accepted as if known at an earlier time.
    past=any(r["captured_at"][:10]>plan["as_of"] for r in (pr,dr))
    default=set(plan["events"])=={"first_posted","updated","results_posted"}
    if default and not past:
        for x in p:
            terms=[r["med_condition"] for r in x.get("medConditionList",[])]
            title=x.get("protocol_title","")
            if plan["condition"] and not qi.record_basis(plan["condition"],terms,title):continue
            ds=by[x["protocol_id"]]
            names=sorted({r["brand_name"] for r in ds if r.get("brand_name")})
            if labels and not any(qi.norm(n) in vals for n in names for vals in labels.values()):continue
            day=x.get("nol_date")
            if not isinstance(day,str) or not plan["start"]<=day<=plan["end"]:continue
            id=str(x["protocol_id"])
            ref={"source":"canada","id":id,"url":URL,"source_sha256":pr["sha256"],"row_sha256":digest(x),
                 "scope_status":"scope_unverified" if advanced else "metadata_match"}
            records.append(dict(ref,title=title,conditions="; ".join(terms),products=names,phase=None,status=x.get("status_id"),
                submission_no=x.get("submission_no"),protocol_no=x.get("protocol_no"),
                start_date=x.get("start_date"),end_date=x.get("end_date"),updated=None,locations="Canada registry",
                sponsor=None,results_flag=None,product_rows=ds,product_snapshot_sha256=dr["sha256"],
                events=[{"type":"nol_decision","date":day,"field":"nol_date"}]))
            events.append(dict(ref,type="nol_decision",date=day,date_field="nol_date"))
    cov=[]
    if default:
        n=len(records) if not past else None
        cov.append({"source":"canada","event":"nol_decision","status":"partial_metadata_selection" if advanced or past else "complete_metadata_selection",
             "found":n,"processed":n,"unique":n,"remaining":None,"snapshot_rows":len(p),"source_url":URL,
             "reasons":["No-objection-letter date, not registration/publication or results posting; current public API snapshot.",
                        "Complete within returned API list, not independently reconciled against all Canadian trials.",
                        "National metadata only; no cross-registry merge or product-level clinical inference."]+
                        (["Snapshot captured after cutoff."] if past else [])+
                        (["Advanced scope not verified."] if advanced else [])})
    for field in plan["events"]:
        cov.append({"source":"canada","event":field,"status":"unavailable_date_field","found":None,"processed":None,"unique":None,"remaining":None,
          "source_url":URL,"reasons":["Official API does not expose equivalent posting/update/result posting date."]})
    return {"records":records,"events":events,"coverage":cov}
