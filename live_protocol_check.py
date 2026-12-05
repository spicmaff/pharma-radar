"""Loopback-only release canary. Requires a staging directory and its own operator token.
Run with the staged Python environment. Output excludes credentials, notes, and private payloads.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

SCIENCE={"get_clinical_profile","bound_clinical_cohort","calculate_calendar_case","compare_feasible_portfolios","evaluate_decision_method","describe_decision_methods","search_archived_trials","get_validation_results","project_price_calendar"}
LEGACY={"list_public_assets","get_public_evidence","calculate_scenario","calculate_portfolio","search_public_trials","get_public_trial"}


class Check:
    def __init__(self):
        self.rows=[]
    def run(self,name,fn):
        try:
            val=fn()
            self.rows.append(dict(check=name,passed=True,**(val if isinstance(val,dict) else {})))
        except Exception as exc:
            self.rows.append(dict(check=name,passed=False,reason=str(exc)[:360],error_type=type(exc).__name__))


def need(condition,message):
    if not condition:
        raise ValueError(message)


def post(url,obj,headers=None):
    raw=json.dumps(obj,ensure_ascii=False).encode()
    h={"Accept":"application/json, text/event-stream","Content-Type":"application/json",**(headers or {})}
    req=urllib.request.Request(url,data=raw,headers=h,method="POST")
    try:
        with urllib.request.urlopen(req,timeout=45) as response:
            data=response.read()
            return response.status,json.loads(data) if data else None
    except urllib.error.HTTPError as exc:
        data=exc.read()
        try:
            failure=json.loads(data)
        except (ValueError,TypeError):
            failure=None
        return exc.code,failure


class Profile:
    def __init__(self,port):
        self.url=f"http://127.0.0.1:{port}/mcp"
        self.i=0
        self.protocol=None
    def rpc(self,method,params=None):
        self.i+=1
        body={"jsonrpc":"2.0","id":self.i,"method":method,"params":params or {}}
        headers={"MCP-Protocol-Version":self.protocol} if self.protocol else {}
        code,result=post(self.url,body,headers)
        need(code==200 and result and result.get("id")==self.i,"MCP request failed: "+method+" HTTP "+str(code))
        need("result" in result and "error" not in result,method+" returned JSON-RPC error")
        return result["result"]
    def init(self):
        initialized=self.rpc("initialize",{"protocolVersion":"2025-06-18","capabilities":{},
                                          "clientInfo":{"name":"release-integrity-probe","version":"1"}})
        self.protocol=initialized["protocolVersion"]
        code,_=post(self.url,{"jsonrpc":"2.0","method":"notifications/initialized"},{"MCP-Protocol-Version":self.protocol})
        need(code in (200,202),"Initialization notification rejected")
        return dict(protocol=self.protocol,server=initialized["serverInfo"]["name"])
    def tools(self,wanted):
        rows=self.rpc("tools/list")["tools"]
        need({t["name"] for t in rows}==wanted,"Unexpected exposed tools")
        need(all(t["annotations"].get("readOnlyHint") and not t["annotations"].get("destructiveHint") for t in rows),
             "Mutating or incorrectly annotated tool exposed")
        return {"tool_count":len(rows),"tools":sorted(wanted)}
    def call(self,name,args):
        obj=self.rpc("tools/call",{"name":name,"arguments":args})
        need(not obj.get("isError"),"Tool "+name+" returned isError")
        if "structuredContent" in obj:
            value=obj["structuredContent"]
            if isinstance(value,dict) and set(value)=={"result"}:
                return value["result"]
            return value
        items=[json.loads(i["text"]) for i in obj["content"] if i["type"]=="text"]
        return items[0] if len(items)==1 else items
    def origin(self):
        code,_=post(self.url,{"jsonrpc":"2.0","id":99,"method":"tools/list","params":{}},
                    {"Origin":"https://origin-check.invalid"})
        need(code in (400,403),"Unexpected origin accepted: HTTP "+str(code))
        return {"http_status":code}
    def private_tool_absent(self):
        self.i+=1
        code,res=post(self.url,{"jsonrpc":"2.0","id":self.i,"method":"tools/call",
                           "params":{"name":"get_operator_history","arguments":{}}},{"MCP-Protocol-Version":self.protocol})
        need(code in (200,400,404) and ("error" in (res or {}) or (res or {}).get("result",{}).get("isError")),
             "Unregistered operation did not fail")
        return {"denied":True}


def extended_science_checks(profile):
    from price_bridge import example
    archived=profile.call("search_archived_trials",{"query":"NCT01760005","limit":1})
    need(len(archived["studies"])==1 and archived["coverage"]["visible_archived_studies"]>=1,"Archived CT.gov fixture is missing")
    row=archived["studies"][0]
    need(row["study_id"]=="NCT01760005" and row["source"]["url"].endswith("/"+row["study_id"])
         and re.fullmatch("[a-f0-9]{64}",row["source"]["snapshot_sha256"]),"Unverified archived identity")
    args={"query":row["study_id"],"phase":row["phases"][0] if row["phases"] else "",
          "site_country":row["site_countries"][0] if row["site_countries"] else ""}
    need(profile.call("search_archived_trials",args)["studies"]==[row],"Source-derived country or phase did not match")
    early=profile.call("search_archived_trials",dict(args,as_of="1999-01-01"))
    need(early["coverage"]["matching_studies"]==0 and not early["studies"],"Archive search leaked future data")
    report=profile.call("get_validation_results",{"criterion_id":"AT-UI-RUN"})
    need(report["acceptance"]["total"]==sum(report["acceptance"]["by_status"].values())==222 and
         report["criterion"]["id"]=="AT-UI-RUN" and report["calendar_benchmark"]["results"]["january"]["packs_y1"]==570,
         "Published qualification did not reconcile")
    need(all(re.fullmatch("[a-f0-9]{64}",v) for v in report["artifacts"].values()),"Missing validation artifact hash")
    projection={"register":example(),"scenario":{"start_year":2027},"sku":"PRICE-FIXTURE"}
    blocked=profile.call("project_price_calendar",projection)
    priced=profile.call("project_price_calendar",dict(projection,use_constant_price=True))
    need(blocked["status"]=="blocked" and priced["calendar_revenue_interval_rub"]==[51300,51300] and
         priced["endpoints"][0]["npv_rub"] is None,"Calendar price transfer escaped its assumptions")
    projection["register"]["price"]={"basis":"market_observation","asset_id":"capivasertib","observation_id":"private-row"}
    denied=profile.rpc("tools/call",{"name":"project_price_calendar","arguments":projection})
    need(denied.get("isError") is True,"Stored price reference was accepted")
    return dict(archive={"id":row["study_id"],"version":row["source"]["snapshot_sha256"],
                         "visible_archived_studies":archived["coverage"]["visible_archived_studies"],"historical_count":0},
                qualification=report["acceptance"],qualification_artifacts=report["artifacts"],
                projection={"receipt":priced["receipt_sha256"],"revenue_y1":51300,"stored_lookup_denied":True,"cross_year_guard":True})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--stage-root",type=Path,required=True)
    parser.add_argument("--write-json",type=Path)
    parser.add_argument("--key",default="live_protocol_v1")
    parser.add_argument("--science-port",type=int,default=18948)
    parser.add_argument("--web-port",type=int,default=18946)
    parser.add_argument("--public-port",type=int,default=18949)
    parser.add_argument("--read-only",action="store_true",help="Skip the staged acquired-evidence write fixture")
    args=parser.parse_args()
    base=args.stage_root.resolve()
    need((base/"stage").is_dir() and (base/"stage-data").is_dir() and base.name.startswith("cycle-"),
         "An isolated stage root is required")
    token=(base/"stage-data"/"operator.token").read_text().strip()
    ui=f"http://127.0.0.1:{args.web_port}"
    headers={"authorization":"Bearer "+token,"x-radar-ui":"1","origin":ui}
    def api(op,obj):
        code,val=post(ui+"/api/science/"+op,obj,headers)
        need(code==200 and isinstance(val,dict),"Staging API "+op+" returned HTTP "+str(code))
        return val
    chk=Check()
    s=Profile(args.science_port); l=Profile(args.public_port)
    for name,p,tools in (("public",l,LEGACY),("science",s,SCIENCE)):
        chk.run(name+".initialize",p.init)
        chk.run(name+".tools",lambda:p.tools(tools))
        chk.run(name+".invalid_origin",p.origin)
        chk.run(name+".private_tool_absent",p.private_tool_absent)

    def verify_assets():
        rows=l.call("list_public_assets",{})
        need(len(rows)==3 and {x["id"] for x in rows}=={"capivasertib","lecanemab","donanemab"},"Unexpected public catalogue")
        return dict(count=len(rows))
    chk.run("public.list_assets",verify_assets)

    def verify_evidence():
        row=l.call("get_public_evidence",{"asset_id":"capivasertib"})
        need("history" not in row and "decision" not in row and "sources" in row,"Unexpected public evidence projection")
        need(all(re.fullmatch(r"[a-f0-9]{64}",s["hash"]) for s in row["sources"]),"Invalid source digest")
        return dict(source_count=len(row["sources"]),study_count=len(row["studies"]))
    chk.run("public.get_evidence",verify_evidence)

    def verify_scenario():
        row=l.call("calculate_scenario",{"assumptions":{"eligible":1000,"tested":.6,"uptake":.2,"duration":6,"packs":1,"price":40000,"launch":1}})
        need(row["packs"]==570 and row["sales"]==22800000 and row["carry"]==150,"Legacy cohort total mismatch")
        return dict(packs=row["packs"],sales_rub=row["sales"])
    chk.run("public.scenario",verify_scenario)

    def verify_portfolio():
        args={"capacity":8,"projects":[{"name":"A","value":11,"resource":6},{"name":"B","value":8,"resource":4},{"name":"C","value":7,"resource":4}]}
        row=l.call("calculate_portfolio",{"assumptions":args})
        need(set(row["selected"])=={"B","C"} and row["value"]==15,"Legacy feasible optimum mismatch")
        return dict(selected=row["selected"],value=row["value"])
    chk.run("public.portfolio",verify_portfolio)

    def verify_search():
        row=l.call("search_public_trials",{"public_query":"capivasertib","region":"","limit":1})
        need(0<len(row["studies"])<=1 and re.fullmatch(r"NCT[0-9]{8}",row["studies"][0]["nct"]),"Bounded live query did not return a public study")
        return {"count":len(row["studies"]),"record":row["studies"][0]["nct"]}
    chk.run("public.search_live",verify_search)

    def verify_trial():
        row=l.call("get_public_trial",{"nct_id":"NCT04305496"})
        need(row["nct"]=="NCT04305496" and row["url"].endswith(row["nct"]),"Public study identity mismatch")
        return {"record":row["nct"]}
    chk.run("public.trial_live",verify_trial)

    def verify_clinical():
        row=s.call("get_clinical_profile",{"asset_id":"capivasertib"})
        need(row["asset_id"]=="capivasertib" and "history" not in row and "expert_context" not in row,"Clinical projection mismatch")
        if row["status"]=="source_unavailable":
            need(not row.get("observations"),"Unpinned claims exposed")
        else:
            need(row.get("archived_sources") and row.get("observations"),"Curated values without archived provenance")
            obs={o["id"]:o for o in row["observations"]}
            need(obs["pfs-hr"]["value"]==.5,"Clinical metric fixture mismatch")
        return dict(status=row["status"],observations=len(row.get("observations",[])))
    chk.run("science.clinical",verify_clinical)

    def verify_bound():
        row=s.call("bound_clinical_cohort",{"total":1000,"tested":500,"positive":150,"assume_perfect_assay":True})
        need(row["bounds"]==[150,650],"Incorrect identification bounds")
        return dict(bounds=row["bounds"])
    chk.run("science.cohort",verify_bound)

    def verify_calendar():
        row=s.call("calculate_calendar_case",{"inputs":{"case_id":"A","scenario":"BASE","finance":"illustrative"}})
        summary=row["summary"]
        need(summary["starts_y1"]==120 and summary["packs_y1"]==570 and summary["revenue_y1_rub"]==22800000,
             "Calendar aggregate mismatch")
        need(isinstance(summary["npv_rub"],(int,float)) and isinstance(summary["max_upfront_rub"],(int,float)),
             "Explicit hypothetical finance missing")
        need(row.get("status")=="illustrative" and row.get("finance_basis")=="fictional_preset"
             and row.get("missing_finance_inputs")==[],"MCP stripped illustrative finance scope")
        unknown=s.call("calculate_calendar_case",{"inputs":{"case_id":"A","scenario":"BASE"}})
        need(unknown["summary"]["npv_rub"] is None and unknown["missing_finance_inputs"],"Missing finance inferred as known")
        return dict(packs=summary["packs_y1"],revenue_rub=summary["revenue_y1_rub"],npv_defined=True,
                    finance_basis=row["finance_basis"],missing_finance_abstained=True)
    chk.run("science.calendar",verify_calendar)

    def verify_compare():
        row=s.call("compare_feasible_portfolios",{"inputs":{"case_id":"minimal","capacity":8,
                    "projects":[{"id":"A","value":11,"resource":6},{"id":"B","value":8,"resource":4},{"id":"C","value":7,"resource":4}]}})
        need(row["selected"]==["B","C"] and row["used"]==8 and row["value"]==15,"Feasible alternative mismatch")
        need(any(not r["feasible"] for r in row["alternatives"]),"No infeasibility evidence")
        need("RUB" in row.get("units",{}).get("value","") and row.get("assumptions") and row.get("policy")
             and row.get("optimality")=="exhaustive","MCP stripped currency, conditions or optimization method")
        return dict(selected=row["selected"],value=row["value"],unit=row["units"]["value"],optimality=row["optimality"])
    chk.run("science.portfolio",verify_compare)

    def verify_method():
        row=s.call("evaluate_decision_method",{"method_id":"M06","inputs":{"population":100,"observed":60,"events":30}})
        need(row["status"]=="calculated" and row["result"]["risk_bounds"]==[.3,.7],"M06 bounds mismatch")
        bad=s.call("evaluate_decision_method",{"method_id":"M06","inputs":{"population":100,"observed":10,"events":30}})
        need(bad["status"]=="abstained" and bad["result"] is None,"M06 requires an explicit abstention")
        need(row.get("input_basis")=="supplied" and row.get("scope") and row.get("formula") and row.get("units"),
             "MCP stripped method or conditions of applicability")
        return dict(bounds=row["result"]["risk_bounds"],inadmissible="abstained",input_basis=row["input_basis"])
    chk.run("science.method",verify_method)
    def verify_registry():
        brief=s.call('describe_decision_methods',{})
        assert len(brief['methods'])==brief['total']==55
        method=s.call('describe_decision_methods',{'method_id':'M09'})
        assert method['id']=='M09' and method['inputs'] and method['outputs']
        result=s.call('evaluate_decision_method',{'method_id':method['id'],'inputs':method['example']})
        assert result['status']=='calculated'
        bad=s.call('describe_decision_methods',{'method_id':'not-a-method'})
        assert bad['status']=='unknown_method'
        return {'methods':brief['total'],'bounded_method':method['id'],'example':result['result']}
    chk.run('science.registry_catalog_and_execution',verify_registry)
    def verify_protocol_scope():
        record=s.call('get_clinical_profile',{'asset_id':'NCT01760005'})
        assert record['status']=='protocol_documented' and record['planned_outcomes'] and not record['observations']
        denied=s.call('get_clinical_profile',{'asset_id':'NCT01760005','as_of':'1999-01-01'})
        assert denied['status']=='source_unavailable' and not denied['archived_sources']
        assert not any(key in record for key in ('expert_reviews','decisions','history','private','exports'))
        return {'study':record['study_id'],'registered_arms':len(record['arms']),'observed_effects':len(record['observations']),'past':denied['status']}
    chk.run('science.protocol_without_effect_or_future_data',verify_protocol_scope)

    chk.run("science.archived_search_validation_and_price_calendar",lambda:extended_science_checks(s))
    def verify_web_controls():
        code,_=post(ui+"/api/science/run/capabilities",{},{"x-radar-ui":"1","Origin":ui})
        need(code==401,"Staging research API accepted a request without credentials")
        bad=dict(headers);bad["origin"]="https://origin-check.invalid"
        code,_=post(ui+"/api/science/run/capabilities",{},bad)
        need(code==403,"Staging research API accepted a disallowed origin")
        return dict(unauthenticated=401,cross_origin=403)
    chk.run("stage.web_access",verify_web_controls)

    def verify_live_run():
        r=api("run/create",dict(asset_id="lecanemab",mode="FAST",policy="W",budget=16,
              acquisition="public_registry",public_record_id="NCT03887455",max_requests=1,auto_advance=False,
              request_id=args.key+"-create"))
        key=r["id"]
        need(r["request"].get("acquisition")=="public_registry","Live request was not authorized by stage")
        first=api("run/advance",dict(id=key,steps=1,request_id=args.key+"-fetch"))
        retry=api("run/advance",dict(id=key,steps=1,request_id=args.key+"-fetch"))
        need(first["acquisition"]["requests"]==retry["acquisition"]["requests"]==1,"Unexpected dispatch count")
        need(first["acquisition"]["status"]=="admitted","Live observation was not admitted: "+str(first["acquisition"]["reason"]))
        done=api("run/advance",dict(id=key,steps=40,request_id=args.key+"-assessment"))
        a=done["acquisition"]
        need(done["status"]=="completed" and a["pages"]==1 and a["spent"]==1 and a["reserved"]==0,"Incomplete local/HTTP run")
        receipt=a["receipts"][0]
        need(receipt["http_status"]==200 and receipt["body_bytes"]>0,"HTTP receipt is incomplete")
        blob=api("run/acquisition_artifact",{"id":key,"hash":a["artifact_hash"]})
        data=base64.b64decode(blob["data"],validate=True)
        need(hashlib.sha256(data).hexdigest()==blob["hash"]==a["artifact_hash"],"Artifact digest mismatch")
        need(json.loads(data)["protocolSection"]["identificationModule"]["nctId"]=="NCT03887455","Wrong response body")
        return dict(stage_run_id=key,source=a["url"],actual_http=receipt["http_status"],latency_ms=receipt["elapsed_ms"],
                    bytes=len(data),raw_sha256=blob["hash"],projection_sha256=a["normalized_snapshot_hash"],actual_requests=1,
                    local_units=done["budget"]["spent"],disposition=done["result"]["disposition"])
    if not args.read_only:chk.run("stage.live_run_single_receipt",verify_live_run)
    report=dict(at=dt.datetime.now(dt.timezone.utc).isoformat(),stage_ports=[args.web_port,args.science_port,args.public_port],
                passes=sum(x["passed"] for x in chk.rows),total=len(chk.rows),checks=chk.rows)
    if args.write_json:
        output=args.write_json.resolve()
        need(base in output.parents,"Report must remain in this cycle")
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False))
    return 0 if all(x["passed"] for x in chk.rows) else 1


if __name__=="__main__":
    sys.exit(main())
