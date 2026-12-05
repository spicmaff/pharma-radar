"""Stage API/isolated withdrawal checks for the three prespecified public trial reports."""
import argparse
from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import sqlite3
import tempfile

from live_protocol_check import Profile, need, post

CASES={"nct05051579":("37351564",8),"nct04881760":("37366315",25),"nct03318523":("35921450",17)}


def isolated_withdrawal(stage_data,aid,source_id):
    """Exercise product dispatch on a disposable DB containing only one public article.
    The live stage dossier and its source history are never altered by this counterexample.
    """
    import science_api
    import store
    source_path=(stage_data/"radar.sqlite3").resolve()
    with closing(sqlite3.connect("file:"+str(source_path)+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        raw=dict(db.execute("SELECT o.*,s.body,s.mime FROM observation o JOIN snapshot s USING(hash) WHERE o.id=? AND o.asset=? AND o.source='PubMed'",
                 (source_id,aid)).fetchone())
    initial=json.loads(raw["body"])
    with tempfile.TemporaryDirectory() as testdir:
        old=store.DATA
        store.DATA=Path(testdir)
        try:
            store.init()
            with store.db(True) as c:
                c.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)",(aid,aid,"{}"))
                oid,_=store.snapshot(c,aid,"PubMed",raw["url"],raw["body"],"application/json",{})
            before=science_api.dispatch("evidence",{"asset_id":aid})
            early=science_api.dispatch("clinical",{"asset_id":aid})
            cutoff=store.now()
            confirmed=[node for node in before["nodes"] if node["type"]=="ClaimVersion" and node["status"]=="accepted"]
            need(len(confirmed)==CASES[aid][1] and early["status"]=="documented","Predecessor had no admitted projection")
            # This counterfactual is isolated and is not an assertion about the actual article.
            changed=dict(initial,notices=[{"type":"RetractionIn","pmid":None}])
            with store.db(True) as c:
                store.snapshot(c,aid,"PubMed",raw["url"],store.dump(changed).encode(),"application/json",{})
            after=science_api.dispatch("evidence",{"asset_id":aid})
            late=science_api.dispatch("clinical",{"asset_id":aid})
            historical=science_api.dispatch("clinical",{"asset_id":aid,"as_of":cutoff})
            statuses={n["id"]:n["status"] for n in after["nodes"]}
            need(all(statuses[n["id"]]=="stale" for n in confirmed),"Withdrawal left a live accepted predecessor")
            need(not late["observations"] and late["status"]=="publication_notice_requires_review","Withdrawal failed closed-profile rule")
            need(len(historical["observations"])==CASES[aid][1],"Historical projection was overwritten")
            return dict(admitted_before=len(confirmed),stale_after=len(confirmed),observations_after=len(late["observations"]),
                        historical_preserved=len(historical["observations"]),mode="isolated_counterfactual")
        finally:
            store.DATA=old


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--stage-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    base=args.stage_root.resolve()
    need(base.name.startswith("cycle-") and (base/"stage-data").is_dir(),"Isolated server stage required")
    need(base in args.output.resolve().parents,"Report must remain in this cycle")
    token=(base/"stage-data"/"operator.token").read_text().strip()
    url="http://127.0.0.1:18946"
    headers={"authorization":"Bearer "+token,"x-radar-ui":"1","origin":url}
    def api(op,obj):
        code,res=post(url+"/api/science/"+op,obj,headers)
        need(code==200 and isinstance(res,dict),"API "+op+" returned HTTP "+str(code))
        return res
    refresh=api("publications",{"assets":list(CASES)})
    need(refresh["state"]=="complete" and refresh["found"]==3 and refresh["requests"]==1,"Batch refresh incomplete")
    by_asset={r["asset"]:r for r in refresh["observations"]}
    mcp=Profile(18948);mcp.init()
    checks=[]
    for aid,(pmid,total) in CASES.items():
        profile=api("clinical",{"asset_id":aid})
        need(profile["status"]=="documented" and len(profile["observations"])==total,"Wrong live profile for "+aid+": "+profile["status"])
        need(profile["approval_status"]=="unknown_from_this_publication","Paper misstates regulatory status")
        oid=by_asset[aid]["observation_id"]
        source=profile["provenance"][0]
        need(source["id"]==oid and source["pmid"]==pmid,"Source linkage mismatch")
        graph=api("evidence",{"asset_id":aid})
        admitted=[n for n in graph["nodes"] if n["type"]=="ClaimVersion" and n["status"]=="accepted" and n["data"].get("source_id")==oid]
        need(len(admitted)==total,"Wrong number of admitted claim versions")
        need(all(n["recorded"]>=source["captured"] and n["data"]["fact"]["scope"]["study"]==aid.upper() for n in admitted),
             "Claim adjudication date or trial scope mismatch")
        view=mcp.call("get_clinical_profile",{"asset_id":aid})
        need(len(view["observations"])==total,"Scientific MCP does not expose pinned clinical data")
        dated=api("clinical",{"asset_id":aid,"as_of":"2020-01-01"})
        need(not dated["observations"],"Historical cutoff exposed later facts")
        checks.append(dict(asset_id=aid,pmid=pmid,nct=aid.upper(),count=total,source_id=oid,source_sha256=source["hash"],
                           results_sha256=source["results_sha256"],captured=source["captured"],mcp_count=len(view["observations"]),
                           as_of_2020_count=len(dated["observations"]),admission_outcome="dated_and_scoped"))
    stress=isolated_withdrawal(base/"stage-data","nct03318523",by_asset["nct03318523"]["observation_id"])
    report=dict(at=dt.datetime.now(dt.timezone.utc).isoformat(),refresh_id=refresh["id"],public_requests=1,
                transport_sha256=refresh["transport_sha256"],checks=checks,counterfactual=stress,verified_claim_total=sum(x["count"] for x in checks))
    args.output.write_text(json.dumps(report,indent=2,ensure_ascii=False))
    print(json.dumps(report,ensure_ascii=False))


if __name__=="__main__":
    main()
