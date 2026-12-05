"""Reuse dated, reviewed commercial artifacts and independent price dimensions.
No teaching defaults become inputs; no missing price, population or FTO invented.
"""
from decimal import Decimal,InvalidOperation
from pathlib import Path
from functools import lru_cache
import hashlib,json,re
from universal_scope import digest
from universal_grls import BRIDGE
import query_indications as qi

def context(g,scope):
    from commercial_context import for_card
    from indication_economics import indication_cases
    from decision_econ import conditional_analysis
    from procurement12 import cases
    cutoff=scope["as_of"]
    ncts={p["nct"] for p in g["protocols"]}
    names=[g["name"],*g.get("aliases",[])[:20]]
    card={"name":g["name"],"aliases":g.get("aliases",[]),"ncts":sorted(ncts)}
    out={"status":"context_only","reviewed_context":[],"indication_cases":[],"physical_quantities":[],"procurement_leads":[],"errors":[]}
    try:
        out["reviewed_context"]=for_card(card,cutoff)
    except (ValueError,OSError,KeyError,TypeError) as e:out["errors"].append("commercial_context:"+type(e).__name__)
    # Exact trial and indication-scoped artifact. No previous demonstration defaults.
    base={k:None for k in ("eligible","access","share","duration","launch","price")}
    base["edited"]=[]
    try:
        for case in indication_cases(g["name"],ncts,cutoff,base):
            case.pop("scenario",None) # never include a teaching market scenario
            out["indication_cases"].append(case)
        calculations=conditional_analysis({"indication_cases":out["indication_cases"]},ncts,cutoff)
        out["physical_quantities"]=calculations["quantities"]+calculations["scenarios"]
    except (ValueError,OSError,KeyError,TypeError) as e:out["errors"].append("indication_economics:"+type(e).__name__)
    labels={qi.norm(x) for x in names}
    labels.update(qi.norm(BRIDGE[x]) for x in list(labels) if x in BRIDGE)
    for row in cases():
        if row["date"]<=cutoff and qi.norm(row["name"]) in labels:
            out["procurement_leads"].append(dict(row,kind="tender_ceiling_secondary_transcription",used_in_calculation=False,
                limit="НМЦК отдельного извещения. Не исполненный контракт, не цена производителя, не объем рынка."))
    # Explicit same-SKU expenditure benchmark, not a price forecast.
    out["price_benchmarks"]=[]
    for row in g.get("russian_registry_context",{}).get("prices",{}).get("rows",[]):
        if row.get("sheet")!="Действующие" or not row.get("package") or not row.get("reg") or not row.get("source_sha256"):continue
        try:
            price=Decimal(str(row.get("ceiling_rub_ex_vat","")).replace(",",".").replace(" ",""))
            if not price.is_finite() or not 0<price<=Decimal("1000000000"):continue
        except (InvalidOperation,ValueError):continue
        out["price_benchmarks"].append({"reg":row["reg"],"package":row["package"],"brand":row.get("brand"),"ceiling_rub_ex_vat":str(price),
             "snapshot_date":row["snapshot_date"],"source_sha256":row["source_sha256"],"locator":f'{row["member"]}/{row["sheet"]}/row {row["row_num"]}',
             "url":row["url"],"sku_identity":"native_price_row_only","scenarios":[{"hypothetical_registered_price_units":n,"ceiling_equivalent_rub_ex_vat":str(price*n)} for n in (100,1000,10000)],
             "limit":"Условная стоимость указанного числа ценовых единиц по зарегистрированному потолку. Не цена закупки, не число пациентов, не объем продаж."})
    out["limits"]=["Физические расчеты выполняются только для совпавшего источника, формы и сценария дозирования; не переносятся между когортами.",
        "НМЦК, предельная цена, розница и чистая выручка — разные величины.",
        "Потребность, доступ, цена нетто, финансирование, COGS, CAPEX, права РФ остаются неизвестными, если источник их не подтверждает."]
    out["receipt_sha256"]=digest(out)
    return out
