"""Bind one reconciled RUB net price to a bounded calendar scenario on explicit terms."""
import hashlib
import json
from fractions import Fraction

from economics_ext import DEFAULTS, economic_case
from price_bridge import reconcile


def project(body):
    if not isinstance(body, dict) or set(body) - {"register", "scenario", "sku", "use_constant_price"}:
        raise ValueError("Некорректный запрос переноса цены")
    scenario = body.get("scenario")
    register = body.get("register")
    if not isinstance(scenario, dict) or not isinstance(register, dict) or type(body.get("use_constant_price", False)) is not bool:
        raise ValueError("Нужны входы календарной модели и регистры цены")
    receipt = reconcile(register)
    if body.get("sku") != receipt["sku"]:
        raise ValueError("Привязка требует совпадающей SKU")
    prices = receipt["price"]["net_per_pack"]
    source_year = int(receipt["period_start"][:4])
    model_year = scenario.get("start_year", DEFAULTS["start_year"])
    transfer = body.get("use_constant_price", False)
    blocked = None
    if receipt["currency"] != "RUB":
        blocked = "Нужна цена упаковки в RUB. Датированные валютные оплаты относятся к сверке отдельных продаж."
    elif prices is None:
        blocked = "Чистая цена неизвестна. Для переноса нужны документированные налоги, скидка и ребейт."
    elif source_year != model_year and not transfer:
        blocked = "Годы различаются. Для переноса требуется явное сценарное допущение о неизменной номинальной цене."
    elif scenario.get("pricing") is not None or scenario.get("ledger_preset") is not None:
        blocked = "У сценария уже есть отдельная модель формирования цены. Для привязки необходим единственный источник цены."
    result = {"method": "net-price-calendar/1", "basis":"conditional_scenario", "sku":receipt["sku"],
              "register_receipt":receipt["receipt_sha256"], "price_pin":receipt["price"]["pin"], "price_rub_per_pack":prices if receipt["currency"]=="RUB" else None,
              "source_year":source_year, "calendar_year":model_year, "constant_nominal_price_assumption":transfer,
              "status":"blocked" if blocked else "calculated", "reason":blocked, "endpoints":[],
              "scope":"Цена выбранной SKU применяется к заданному потоку упаковок. Объём, доступ и назначения остаются допущениями календарной модели."}
    if not blocked:
        for text_price in dict.fromkeys(prices):
            price = float(Fraction(text_price))
            case = economic_case({**scenario, "price":price})
            cohorts = case["identification"]["endpoints"] if case.get("identification") else [case]
            for row in cohorts:
                summary = row["summary"]
                result["endpoints"].append({"price_rub_per_pack":text_price,
                    "eligible":row.get("eligible",case["inputs"].get("eligible")), "starts_y1":summary.get("starts_y1"),
                    "packs_y1":summary["packs_y1"],"revenue_y1_rub":summary["revenue_y1_rub"],
                    "npv_rub":summary.get("npv_rub")})
    prices_used=[e["revenue_y1_rub"] for e in result["endpoints"]]
    result["calendar_revenue_interval_rub"]=[min(prices_used),max(prices_used)] if prices_used else None
    result["inputs"]={"scenario":scenario,"sku":body.get("sku"),"use_constant_price":transfer}
    result["receipt_sha256"]=hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()).hexdigest()
    return result
