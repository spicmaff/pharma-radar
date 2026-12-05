"""One within-line competitor event evaluated on two copies of one economic scenario."""
from copy import deepcopy
from datetime import date
import hashlib
import json
from math import fsum, isclose

from economics_ext import DEFAULTS, FINANCE_EXAMPLE, economic_case
from economics_ledger import integrated_ledger, ledger_example, numeric, record, text_field

SCOPE = ("asset", "indication", "population", "line", "territory", "channel")
EVENT_FIELDS = ("id", "source_id", "source_basis", "known_at", "competitor", "mechanism")
ECON_COMMON = (*DEFAULTS, "eligible", "access", "share", "launch", "duration", "case_id", "scenario",
               "patient_flow", "procurement", "finance", "risk_paths")
PATIENT_METRICS = ("eligible_inflow", "accessible_line2", "direct_line2", "line1_to_line2", "untreated_exit",
                   "candidate_new", "candidate_switches", "candidate_continuers", "candidate_active",
                   "candidate_share_among_accessible", "candidate_closing", "other_line2_closing")
LEDGER_METRICS = ("planned_packs", "sales_packs", "fulfilled_packs", "revenue_rub", "collections_rub",
                  "variable_cost_rub", "fixed_cost_rub", "cashflow_rub", "discounted_cashflow_rub")
STOCK_METRICS = ("orders_packs", "due_packs", "delivery_packs", "backordered_packs",
                 "opening_inventory_packs", "unmet_packs", "closing_inventory_packs")


def _hash(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def example():
    plan = ledger_example(horizon=12, duration=3)["patient_flow"]
    plan.update(opening_line1=0, opening_other_line2=0, opening_candidate_remaining=[0, 0, 0],
                direct_line2_fraction=1, line1_progression=0, line1_exit=0, other_switch_to_candidate=0,
                other_exit=0, candidate_discontinuation=0, candidate_exit_to_other=0, competitor_month=None,
                post_entry_share_multiplier=1, evidence_ref="illustrative-within-line-flow")
    base = dict(DEFAULTS, horizon_months=12, case_id="A", scenario="BASE", eligible=1200, access=1, share=.2,
                launch=1, duration=3, packs=1, price=100, finance=dict(unit_cost_rub=20, monthly_fixed_rub=0,
                upfront_rub=0, annual_discount=0, collection_lag_months=1), patient_flow=plan,
                procurement=None, risk_paths=None)
    return dict(base_assumptions=base,
                scope=dict(asset="Учебный продукт A", indication="Учебное показание", population="Когорта A",
                           line="2L", territory="RU", channel="Публичный канал A"),
                clinical_corpus=dict(version="synthetic-v1", source_ids=["synthetic-clinical-study-X"],
                                     primary_effect={"status": "not_identified"}),
                event=dict(id="illustrative-entry-1", source_id="scenario:competitor-entry-v1",
                           source_basis="scenario", known_at="2026-12-01", competitor="Учебный конкурент B",
                           mechanism="within_line", entry_month=4, post_entry_multiplier=.75))


def _event_plan(raw, start_year, horizon, scope):
    event = record(raw, "event", EVENT_FIELDS, ("entry_month", "entry_date", "post_entry_multiplier",
                   "share_multipliers", "scope", "source_territory"))
    for name in EVENT_FIELDS:
        text_field(event[name], name)
    date.fromisoformat(event["known_at"])
    if event["mechanism"] != "within_line":
        raise ValueError("Модель поддерживает горизонтальное замещение в той же линии, когорте и канале.")
    if event.get("scope") is not None and event["scope"] != scope:
        raise ValueError("Область конкурентного события не совпадает с областью расчёта")
    if event["source_basis"] not in {"scenario", "documented_event"}:
        raise ValueError("Неизвестное основание конкурентного события")
    if event["source_basis"] == "documented_event" and event.get("source_territory") != scope["territory"]:
        raise ValueError("Документированному событию нужна совпадающая юрисдикция выхода на рынок.")
    if ("entry_month" in event) == ("entry_date" in event):
        raise ValueError("Укажите либо entry_month, либо entry_date")
    if "entry_month" in event:
        entry = numeric(event["entry_month"], "entry_month", 1, 120, True)
        timing = "month_open"
    else:
        when = date.fromisoformat(event["entry_date"])
        # All decisions in this ledger occur at monthly opening. A later day first affects the next opening.
        entry = (when.year-start_year)*12 + when.month + int(when.day != 1)
        timing = "first_monthly_open_on_or_after_entry_date"
    if ("post_entry_multiplier" in event) == ("share_multipliers" in event):
        raise ValueError("Укажите один закон изменения доли")
    if "post_entry_multiplier" in event:
        factor = numeric(event["post_entry_multiplier"], "post_entry_multiplier", high=1)
        schedule = [1.0 if month < entry else factor for month in range(1, horizon+1)]
    else:
        values = event["share_multipliers"]
        if not isinstance(values, list) or len(values) != horizon:
            raise ValueError("Требуется по одному множителю на каждый месяц горизонта")
        schedule = [numeric(v, "share_multipliers", high=1) for v in values]
        if any(v != 1 for month, v in enumerate(schedule, 1) if month < entry):
            raise ValueError("Изменения доли до вступления события в силу недопустимы")
    event.update(model_entry_month=entry, timing=timing, candidate_share_multipliers=schedule)
    return event


def _metrics(row):
    patient, stock = row["patient"], row["inventory"]
    values = {k: patient[k] for k in PATIENT_METRICS}
    values.update({k: row[k] for k in LEDGER_METRICS})
    values.update({k: stock.get(k) for k in STOCK_METRICS})
    values["other_new"] = patient["accessible_line2"]-patient["candidate_new"]
    values["realized_candidate_share"] = (patient["candidate_new"]/patient["accessible_line2"]
                                          if patient["accessible_line2"] else None)
    return values


def _pair(before, after):
    return {"without": before, "with_event": after,
            "delta": None if before is None or after is None else after-before}


def _sum(rows, k, case):
    vals = [r["metrics"][k][case] for r in rows]
    return None if any(v is None for v in vals) else fsum(vals)


def compare(params):
    """Call using POST /api/science/competition. No clinical or commercial input is modified in storage."""
    if params == {"example": True}:
        params = example()
    data = record(params, "competition", ("base_assumptions", "scope", "clinical_corpus", "event"), ("as_of",))
    inputs = deepcopy(data)
    scope = record(data["scope"], "scope", SCOPE)
    for k in scope:
        text_field(scope[k], k)
    if scope["line"].strip().casefold() not in {"2l", "l2", "2", "вторая линия", "2-я линия", "second line"}:
        raise ValueError("Этот расчёт использует доступные назначения второй линии.")
    corpus = data["clinical_corpus"]
    if not isinstance(corpus, dict) or not corpus:
        raise ValueError("Нужна закреплённая версия клинического корпуса")
    base = record(data["base_assumptions"], "base_assumptions", ECON_COMMON, ("price", "pricing"))
    if ("price" in base) == ("pricing" in base):
        raise ValueError("Нужна единая контрольная цена price либо документированный объект pricing")
    if "pricing" in base and not isinstance(base["pricing"], dict):
        raise ValueError("pricing требует явного объекта основания цены; неизвестную цену задайтe как price=null.")
    if base["case_id"] not in {"A", "B"} or base["scenario"] not in {"BASE", "LOW", "HIGH"}:
        raise ValueError("Нужен один согласованный сценарий A/B с определённой когортой")
    record(base["finance"], "finance", FINANCE_EXAMPLE.keys())
    flow = base["patient_flow"]
    if not isinstance(flow, dict) or flow.get("competitor_month") is not None or flow.get("post_entry_share_multiplier") != 1:
        raise ValueError("В исходном patient_flow нужны competitor_month=null и post_entry_share_multiplier=1.")
    reference = economic_case(deepcopy(base))
    control_ledger = reference["ledger"]
    settings = reference["inputs"]
    event = _event_plan(data["event"], settings["start_year"], settings["horizon_months"], scope)
    if "as_of" in data and date.fromisoformat(event["known_at"]) > date.fromisoformat(data["as_of"]):
        raise ValueError("Источник конкурентного события появился после среза")
    changed_ledger = integrated_ledger(settings, reference["finance"], reference, reference["price_trace"], flow,
                                       base["procurement"], base["risk_paths"],
                                       candidate_share_multipliers=event["candidate_share_multipliers"])
    common_hash = _hash(base)
    clinical_hash = _hash(corpus)
    price_hash = _hash(reference["price_trace"])
    monthly = []
    for before, after in zip(control_ledger["monthly"], changed_ledger["monthly"]):
        without, with_event = _metrics(before), _metrics(after)
        metrics = {k: _pair(v, with_event[k]) for k, v in without.items()}
        for outcome in (without, with_event):
            if not isclose(outcome["candidate_new"]+outcome["other_new"], outcome["accessible_line2"], abs_tol=1e-8):
                raise ArithmeticError("Нарушен баланс назначений")
        monthly.append(dict(month=before["month"], month_end=before["month_end"], source_id=event["source_id"],
                            event_active=before["month"] >= event["model_entry_month"], metrics=metrics,
                            multiplier=event["candidate_share_multipliers"][before["month"]-1]))
    def first_change(fields):
        for row in monthly:
            for field in fields:
                delta = row["metrics"][field]["delta"]
                if delta is not None and abs(delta) > 1e-10:
                    return row["month"]
        return None
    flow_fields = ("candidate_new", "other_new", "candidate_switches", "candidate_continuers", "candidate_active",
                   *LEDGER_METRICS, "unmet_packs")
    totals = {k: _pair(_sum(monthly,k,"without"), _sum(monthly,k,"with_event")) for k in flow_fields}
    for k in ("npv_rub", "rnpv_rub", "revenue_y1_rub", "sold_packs_y1", "closing_inventory_packs",
              "receivables_at_horizon_rub"):
        totals[k] = _pair(control_ledger["summary"][k], changed_ledger["summary"][k])
    return dict(schema="competition.matched.v1", status="conditional_scenario", inputs=inputs, scope=scope, event=event,
                monthly=monthly, summary={"metrics": totals, "first_changed_month": first_change(monthly[0]["metrics"]),
                                          "first_assignment_change": first_change(("candidate_new", "candidate_switches")),
                                          "first_sales_change": first_change(("sales_packs",))},
                invariants=dict(same_clinical_corpus=True, same_price=price_hash == _hash(changed_ledger["price_trace"]),
                                same_joint_scenario=True,
                                common_assumptions_sha256=common_hash, clinical_corpus_sha256=clinical_hash,
                                without_price_sha256=price_hash, with_price_sha256=_hash(changed_ledger["price_trace"]),
                                without_clinical_sha256=clinical_hash, with_clinical_sha256=clinical_hash,
                                baseline_scenario=base["scenario"]),
                price_trace=reference["price_trace"],
                lineage=dict(event_id=event["id"], source_id=event["source_id"], source_basis=event["source_basis"],
                             without_run=_hash([common_hash,clinical_hash,scope,"without_event"]),
                             with_event_run=_hash([common_hash,clinical_hash,scope,event]),
                             transitions=["candidate_share_among_accessible","candidate_new / other_new",
                                          "candidate_continuers / candidate_active","planned_packs","sales_packs",
                                          "revenue_rub","collections_rub","cashflow_rub","npv_rub"],
                             procurement="fixed_external_orders" if base["procurement"] is not None else "direct_demand_equals_sales",
                             order_basis=base["procurement"]["order_basis"] if base["procurement"] is not None else None,
                             event_source_verification="input_reference_only",
                             patient_source_id=flow["evidence_ref"],
                             order_source_id=base["procurement"]["evidence_ref"] if base["procurement"] is not None else None,
                             clinical_corpus_sha256=clinical_hash),
                units={"candidate_new":"ожидаемые новые назначения","candidate_continuers":"пациенто-месяцы продолжающих за горизонт",
                       "candidate_active":"пациенто-месяцы за горизонт","other_new":"ожидаемые новые назначения альтернатив",
                       "packs":"упаковки","money":"постоянные рубли выбранного года"},
                limitations=["Множитель доли — заданное условие. Размер причинного эффекта на рынке эмпирически не установлен.",
                            "Доля меняет новые назначения в той же линии. Суммарная группа других вариантов включает конкурента; его собственные продажи не идентифицированы.",
                            "Фиксированные заказы отделяют спрос пациентов от отгрузок и выручки. Денежные результаты требуют цены и финансовых условий."])
