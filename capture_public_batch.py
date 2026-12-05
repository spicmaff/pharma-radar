"""Reproduce the bounded source capture against the authenticated local Pharma Radar service."""
import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path


def api_client(base, token_file):
    if base not in {"http://127.0.0.1:18946","http://127.0.0.1:8926"}:
        raise ValueError("Expected the local stage or production service")
    credential = token_file.read_text().strip()
    if not credential:
        raise ValueError("Operator credential file is empty")
    def call(operation, data):
        request = urllib.request.Request(base+"/api/science/"+operation,method="POST",
            data=json.dumps(data).encode(),headers={"Content-Type":"application/json","X-Radar-UI":"1",
                                                    "Origin":base,"Authorization":"Bearer "+credential})
        try:
            with urllib.request.urlopen(request,timeout=140) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Local operation {operation} returned HTTP {error.code}") from error

    return call


def run_capture(base, token_file, before=None):
    call=api_client(base,token_file)
    baseline = call("radar",dict(limit=1,**({"as_of":before} if before else {})))
    begin = baseline["as_of"]
    actions = [("cases",{}),("regulatory",{}),("publications",{}),
               ("discover",dict(country="US",posted_from="2026-01-01",posted_to="2026-01-31",limit=1)),
               ("discover",dict(country="JP",condition="type 2 diabetes",posted_from="2025-03-01",posted_to="2025-03-20",limit=1)),
               ("discover",dict(country="CN",condition="type 2 diabetes",posted_from="2025-12-01",posted_to="2025-12-31",limit=1))]
    receipts = []
    for operation, params in actions:
        try:
            result = call(operation,params)
            receipts.append(dict(operation=operation,params=params,result=result))
        except (RuntimeError,ValueError,OSError) as exc:
            receipts.append(dict(operation=operation,params=params,result={"state":"failed","error":str(exc)}))
    closing = call("radar",dict(limit=1))
    after = closing["as_of"]
    issue = call("decision-issue", {"before":begin,"after":after})
    decisions = call("national",{"as_of":after})
    families = call("families",{"as_of":after})
    selected_families=[r for r in families["families"] if r["document_count"]>=2]
    return dict(schema="pharma_radar.public_capture.v1",base=base,before=begin,after=after,
                baseline={"records":baseline["total"],"sources":baseline["aggregates"]["source"]},
                closing={"records":closing["total"],"sources":closing["aggregates"]["source"]},receipts=receipts,
                external_requests=sum(r["result"].get("requests",0) for r in receipts),
                decision_issue=issue,national=decisions,families=selected_families)


def run_market_capture(base, token_file):
    call=api_client(base,token_file)
    aid="capivasertib"
    baseline=call("ru-market",{"asset_id":aid})
    retail=call("ru-market/import",{"asset_id":aid,"key":"ru-retail-akdayna-20261203",
                                    "public_record":"akdayna_moscow_20261203"})
    fx=call("ru-market/fx",{"date":"2026-12-01","currencies":["USD","JPY","CNY"]})
    yen=next((r for r in fx["quotes"] if r["currency"]=="JPY"),None)
    view=call("ru-market",{"asset_id":aid})
    price_id=retail["records"][0]["id"]
    blocked=call("ru-market/value",dict(kind="manufacturer_net",observation_id=price_id,
                                        discount="0.10",discount_source="Проверка допустимости преобразования"))
    result=call("ru-market/value",dict(kind="license_upfront",currency="JPY",amount_low="1000000",amount_high="1000000",
                                       fx_id=yen["id"] if yen else None,basis="scenario",valuation_date="2026-12-01",
                                       source_ref="Иллюстративная сумма аванса для проверки пересчёта"))
    return dict(schema="pharma_radar.ru_market_capture.v1",base=base,before=baseline["as_of"],after=view["as_of"],
                retail_receipt=retail,fx=fx,observations=[r for r in view["observations"] if r["id"]==price_id],
                references=view["references"],upfront=result,manufacturer_net=blocked,
                external_requests=fx["requests"],contract_price=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=("discovery","market"),default="discovery")
    parser.add_argument("--base",default="http://127.0.0.1:18946")
    parser.add_argument("--token-file",type=Path,required=True)
    parser.add_argument("--before",help="Replay against an earlier recorded UTC knowledge cutoff")
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    result=run_market_capture(args.base,args.token_file) if args.mode=="market" else run_capture(args.base,args.token_file,args.before)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    if args.mode=="market":
        print(json.dumps(dict(before=result["before"],after=result["after"],quotes=len(result["fx"]["quotes"]),
                              upfront=result["upfront"]["low_rub"],manufacturer_net=result["manufacturer_net"]["state"],
                              external_requests=result["external_requests"])))
        raise SystemExit(0 if result["fx"]["state"]=="complete" and result["manufacturer_net"]["state"]=="unidentified" else 2)
    states=[r["result"].get("state") for r in result["receipts"]]
    print(json.dumps(dict(before=result["before"],after=result["after"],initial=result["baseline"]["records"],
                          final=result["closing"]["records"],selected=result["decision_issue"]["summary"]["selected"],
                          external_requests=result["external_requests"],states=states)))
    raise SystemExit(0 if all(s=="complete" for s in states) else 2)


if __name__=="__main__":
    main()
