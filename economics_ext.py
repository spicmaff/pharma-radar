"""Finite illustrative economics cases. All public inputs and returns are JSON-compatible.

economic_case handles one calendar year of eligible arrivals and follows those starts
to course completion. portfolio_case exhaustively evaluates a small, single-resource
portfolio. Neither model supplies asset-specific clinical or commercial evidence.
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from itertools import combinations, product
from math import fsum, isfinite


SCENARIOS = {
    "LOW": dict(eligible=900, access=.4, share=.1, launch=7, duration=4, price=45000),
    "BASE": dict(eligible=1000, access=.6, share=.2, launch=1, duration=6, price=40000),
    "HIGH": dict(eligible=1200, access=.8, share=.25, launch=1, duration=8, price=35000),
}
SPEC = "04_market_economics_cmc/economics_model_specification.md"
EXAMPLES = "04_market_economics_cmc/examples/"
FRAMEWORK = "05_decision_science/Pharma_Decision_Models_Framework_RU_TNR.docx"
ECON_SOURCES = [SPEC + " §§2.1, 4, 7–9, 12", EXAMPLES + "EXAMPLE_CATALOG.md §§B,D,F",
                EXAMPLES + "economics_scenarios.csv", EXAMPLES + "economics_monthly.csv",
                EXAMPLES + "cohort_calendar.csv", EXAMPLES + "launch_price_sensitivity.csv",
                FRAMEWORK + " M06"]
PORT_SOURCES = [SPEC + " §§10.3–10.5", EXAMPLES + "EXAMPLE_CATALOG.md §G",
                EXAMPLES + "portfolio_combinations.csv"]
# Values below are a separate optional illustration. None come from the project sponsor.
FINANCE_EXAMPLE = dict(unit_cost_rub=12000, monthly_fixed_rub=300000, upfront_rub=2000000,
                       annual_discount=.12, collection_lag_months=2)
DEFAULTS = dict(packs=1, units_per_pack=None, unit_label=None, start_year=2027,
                horizon_months=24, reimbursement_ready_month=1, supply_ready_month=1,
                start_capacity_monthly=None)
ECON_ASSUMPTIONS = [
    "Учебная модель. Экономические параметры не привязаны к реальному активу или компании.",
    "Вход — впервые подходящие пациенты, равномерно поступающие в первом календарном году. Начальный запас пациентов равен нулю.",
    "Доступ — доля подходящих. Доля продукта задана среди имеющих доступ. Очередь и перенос неудовлетворённых назначений отсутствуют.",
    "Начало и первая упаковка приходятся на начало месяца. Фиксированный курс, дробные ожидаемые объёмы, без округления до партии.",
    "Старт разрешён с позднейшей из дат выхода, возмещения и готовности поставок. Входы после 12-го месяца отсутствуют.",
    "Прямые продажи без запасов в месяц потребления. Чистая цена за упаковку в постоянных рублях выбранного года, без НДС.",
    "Условный доналоговый NPV одного годового набора. Общий горизонт начинается 1 января. Нет терминальной стоимости и индексации.",
    "Аванс платится в момент 0. Себестоимость оплачивается при продаже, постоянные расходы — каждый месяц горизонта, поступления — с заданным лагом. Дисконтирование на конец месяца по эффективной реальной годовой ставке.",
]
RANGES = {
    "eligible": (0, 1e9), "access": (0, 1), "share": (0, 1), "price": (0, 1e9),
    "packs": (1e-12, 1e5), "units_per_pack": (1e-12, 1e8),
    "launch": (1, 120), "duration": (1, 60), "start_year": (1900, 2200),
    "horizon_months": (12, 120), "reimbursement_ready_month": (1, 120),
    "supply_ready_month": (1, 120), "start_capacity_monthly": (0, 1e9),
}
INTEGERS = {"launch", "duration", "start_year", "horizon_months", "reimbursement_ready_month",
            "supply_ready_month"}
FINANCE_RANGES = {"unit_cost_rub": (0, 1e9), "monthly_fixed_rub": (0, 1e14),
                  "upfront_rub": (0, 1e15), "annual_discount": (0, 5),
                  "collection_lag_months": (0, 60)}
PRESENTATION_NAMES = {"eligible": "Подходящие за год", "access": "Доступ", "share": "Доля среди имеющих доступ",
                      "launch": "Месяц запуска", "duration": "Месяцы курса", "packs": "Упаковок за пациент-месяц",
                      "price": "Чистая цена за упаковку"}


def _mapping(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name}: ожидается объект")
    return dict(value)


def _keys(data, allowed, name):
    extra = set(data) - set(allowed)
    if extra:
        raise ValueError(f"{name}: неизвестные поля {', '.join(sorted(extra))}")


def _number(name, value, limits, integer=False):
    valid_type = type(value) is int if integer else type(value) in (float, int)
    if not valid_type or not limits[0] <= value <= limits[1] or not isfinite(value):
        raise ValueError(f"{name}: допустимые значения {limits}")
    return value


def _label(name, value):
    if not isinstance(value, str) or not value.strip() or len(value) > 100:
        raise ValueError(f"{name}: требуется непустая строка длиной до 100")
    return value.strip()


def _finance(value):
    if value == "illustrative":
        return dict(FINANCE_EXAMPLE)
    data = {} if value is None else _mapping(value, "finance")
    _keys(data, FINANCE_RANGES, "finance")
    return {k: _number(k, data[k], limits, k == "collection_lag_months")
            if data.get(k) is not None else None for k, limits in FINANCE_RANGES.items()}


def _bound_pair(a, b):
    if a is None or b is None:
        return None
    return [min(a, b), max(a, b)]


def _month_end(year, t):
    y, m = year + (t - 1) // 12, 1 + (t - 1) % 12
    return date(y, m, monthrange(y, m)[1]).isoformat()


def _monthly_starts(x):
    desired = x["eligible"] / 12 * x["access"] * x["share"]
    cap = x["start_capacity_monthly"]
    n = desired if cap is None else min(desired, cap)
    gate = max(x["launch"], x["reimbursement_ready_month"], x["supply_ready_month"])
    return desired, gate, [n if t >= gate else 0 for t in range(1, 13)]


def _screen(x):
    desired, gate, starts = _monthly_starts(x)
    duration, packs = x["duration"], x["packs"]
    exposure = fsum(n * min(duration, 13 - t) for t, n in enumerate(starts, 1))
    volume = exposure * packs
    full = fsum(starts) * duration * packs
    price, units = x["price"], x["units_per_pack"]
    return dict(tam=x["eligible"], sam=x["eligible"] * x["access"], som_full=12 * desired,
                effective_launch_month=gate, starts_y1=fsum(starts), patient_months_y1=exposure,
                desired_starts_after_gate=desired * max(0, 13 - gate),
                unmet_starts_after_gate=(desired - max(starts)) * max(0, 13 - gate),
                packs_y1=volume, course_packs=full, carry_packs=full-volume,
                physical_units_y1=None if units is None else volume * units,
                revenue_y1_rub=None if price is None else volume * price)


def _projection(x, finance, details=True):
    summary = _screen(x)
    _, _, starts = _monthly_starts(x)
    d, q, price = x["duration"], x["packs"], x["price"]
    horizon = x["horizon_months"]
    cash_known = price is not None and all(v is not None for v in finance.values())
    pv = -finance["upfront_rub"] if cash_known else None
    calendar, receivables = [], 0.0
    lag = finance["collection_lag_months"]
    volumes = [fsum(starts[max(0, t-d):min(12, t)]) * q for t in range(1, horizon + 1)]
    for t, v in enumerate(volumes, 1):
        revenue = None if price is None else price * v
        receipts = None if price is None or lag is None else (price * volumes[t-lag-1] if t > lag else 0)
        if revenue is not None and receipts is not None:
            receivables += revenue - receipts
        variable = None if finance["unit_cost_rub"] is None else v * finance["unit_cost_rub"]
        cf = pv_cf = None
        if None not in (receipts, variable, finance["monthly_fixed_rub"]):
            cf = receipts - variable - finance["monthly_fixed_rub"]
            if finance["annual_discount"] is not None:
                pv_cf = cf / (1 + finance["annual_discount"])**(t / 12)
            if cash_known:
                pv += pv_cf
        if details:
            calendar.append(dict(month=t, month_end=_month_end(x["start_year"], t),
                                 starts=starts[t-1] if t <= 12 else 0, patient_months=v/q,
                                 packs=v, net_price_rub=price, revenue_rub=revenue,
                                 collections_rub=receipts, variable_cost_rub=variable,
                                 fixed_cost_rub=finance["monthly_fixed_rub"],
                                 cashflow_rub=cf, discounted_cashflow_rub=pv_cf))
    rate = finance["annual_discount"]
    price_threshold = upfront_threshold = discounted_collected_packs = None
    if rate is not None and lag is not None:
        discounts = [(1 + rate)**(-t/12) for t in range(1, horizon + 1)]
        discounted_collected_packs = fsum(v*f for v, f in zip(volumes, discounts[lag:]))
        if finance["unit_cost_rub"] is not None and finance["monthly_fixed_rub"] is not None:
            pv_costs = fsum((v*finance["unit_cost_rub"] + finance["monthly_fixed_rub"])*f
                            for v, f in zip(volumes, discounts))
            if price is not None:
                upfront_threshold = price * discounted_collected_packs - pv_costs
            if discounted_collected_packs and finance["upfront_rub"] is not None:
                price_threshold = (pv_costs + finance["upfront_rub"]) / discounted_collected_packs
    summary.update(npv_rub=pv, max_upfront_rub=upfront_threshold,
                   discounted_collected_packs=discounted_collected_packs,
                   break_even_net_price_rub=price_threshold,
                   receivables_at_horizon_rub=receivables if price is not None and lag is not None else None,
                   cashflow_time_zero_rub=None if finance["upfront_rub"] is None else -finance["upfront_rub"],
                   packs_after_horizon=max(0, summary["course_packs"]-fsum(volumes)))
    if not details:
        return summary
    # Include the complete tail for these starts even if valuation horizon closes sooner.
    matrix = [[n * q if k <= t < k + d else 0 for t in range(1, 12+d)]
              for k, n in enumerate(starts, 1)]
    return dict(summary=summary, monthly=calendar, cohort_matrix=matrix)


def _sensitivity(x):
    # Deterministic local stresses. The archive specifies base share ±5pp, price ±10% and July launch.
    ranges = {"eligible": (.8*x["eligible"], 1.2*x["eligible"]),
              "access": (max(0, x["access"]-.1), min(1, x["access"]+.1)),
              "share": (max(0, x["share"]-.05), min(1, x["share"]+.05)),
              "launch": (1, max(7, x["launch"])),
              "duration": (max(1, x["duration"]-1), min(60, x["duration"]+1)),
              "packs": (.8*x["packs"], 1.2*x["packs"]),
              "price": ((None, None) if x["price"] is None else (.9*x["price"], 1.1*x["price"]))}
    metric = "revenue_y1_rub" if x["price"] is not None else "packs_y1"
    base = _screen(x)[metric]
    tornado = []
    for field, (lo, hi) in ranges.items():
        low = high = spread = None
        if lo is not None:
            low = _screen(dict(x, **{field: lo}))[metric]
            high = _screen(dict(x, **{field: hi}))[metric]
            spread = abs(high-low)
        tornado.append(dict(field=field, label=PRESENTATION_NAMES[field], metric=metric,
                            low_input=lo, high_input=hi, low_value=low, high_value=high, spread=spread,
                            low_delta_pct=(low-base)/base*100 if low is not None and base else None,
                            high_delta_pct=(high-base)/base*100 if high is not None and base else None))
    tornado.sort(key=lambda r: -(r["spread"] if r["spread"] is not None else -1))
    two_way = []
    if x["price"] is not None:
        for month in range(1, 13):
            for factor in (.9, 1., 1.1):
                price = round(x["price"] * factor, 8)
                out = _screen(dict(x, launch=month, price=price))
                two_way.append(dict(launch=month, price=price, packs_y1=out["packs_y1"],
                                    revenue_y1_rub=out["revenue_y1_rub"]))
    return tornado, two_way


def economic_case(params=None):
    """Run A (calendar), B (coherent scenarios), or C (partial identification).

    Scenario-specific fields override the active scenario only. Structural fields are shared. For C use population, tested and
    positive, never eligible. Missing price is accepted as None. finance may be
    missing, a partial mapping, a complete mapping, or the explicit 'illustrative'
    preset. Unknown terms remain null. Monetary amounts use RUB.
    """
    data = _mapping({} if params is None else params, "economic_case")
    optional_ledger = {k: data.pop(k, None) for k in ("pricing","patient_flow","procurement","risk_paths")}
    ledger_preset = data.pop("ledger_preset", None)
    if ledger_preset not in (None,"illustrative"):
        raise ValueError("ledger_preset: illustrative")
    if __package__:
        from .economics_ledger import integrated_ledger, ledger_example, resolve_price
    else:
        from economics_ledger import integrated_ledger, ledger_example, resolve_price
    case = data.pop("case_id", "A")
    scenario = data.pop("scenario", "BASE")
    if case not in ("A", "B", "C") or scenario not in ("LOW", "BASE", "HIGH"):
        raise ValueError("case_id A/B/C, scenario LOW/BASE/HIGH")
    if ledger_preset == "illustrative":
        preset = ledger_example(data.get("horizon_months",DEFAULTS["horizon_months"]),
                                data.get("duration",SCENARIOS[scenario]["duration"]),
                                data.get("start_year",DEFAULTS["start_year"]))
        if "price" in data:
            preset["pricing"] = None
        optional_ledger = {k: v if v is not None else preset[k] for k,v in optional_ledger.items()}
    extended = any(v is not None for v in optional_ledger.values())
    finance_input = data.pop("finance", None)
    fin = _finance(finance_input)
    ident = None
    if case == "C":
        if "eligible" in data:
            raise ValueError("C: используйте population, tested и positive вместо eligible")
        counts = {k: _number(k, data.pop(k, v), (0, 1e9), True)
                  for k, v in (("population", 1000), ("tested", 500), ("positive", 150))}
        if not counts["positive"] <= counts["tested"] <= counts["population"]:
            raise ValueError("C: требуется positive ≤ tested ≤ population")
        bounds = [counts["positive"], counts["positive"] + counts["population"] - counts["tested"]]
        ident = dict(**counts, eligible_bounds=bounds, method="decision_framework:M06",
                     kind="sharp_identification_bounds",
                     assumption="Идеальная диагностика. Каждый необследованный может быть положительным или отрицательным. Точек/вероятностей для пропусков не задано. В условном экономическом расчёте выявляемая группа считается годовым притоком.")
    price_trace = None
    if optional_ledger["pricing"] is not None:
        if "price" in data:
            raise ValueError("Укажите либо pricing, либо прямую чистую price, без повторного переопределения.")
        price_trace = resolve_price(optional_ledger["pricing"], data.get("start_year", DEFAULTS["start_year"]))
        data["price"] = price_trace["net_rub_per_pack"]
    _keys(data, set(DEFAULTS) | set(SCENARIOS["BASE"]), "economic_case")
    x = {**DEFAULTS, **SCENARIOS[scenario], **data}
    for key, limits in RANGES.items():
        if x[key] is None and key in ("price", "start_capacity_monthly", "units_per_pack"):
            continue
        _number(key, x[key], limits, key in INTEGERS)
    if x["unit_label"] is not None:
        x["unit_label"] = _label("unit_label", x["unit_label"])
    if x["units_per_pack"] is not None and x["unit_label"] is None:
        raise ValueError("units_per_pack требует unit_label")
    result = dict(case_id=case, scenario=scenario, inputs=dict(x), finance=fin,
                  ledger_preset=ledger_preset,
                  finance_basis="fictional_preset" if finance_input == "illustrative" else "user_inputs",
                  missing_finance_inputs=[k for k, v in fin.items() if v is None],
                  assumptions=list(ECON_ASSUMPTIONS), sources=list(ECON_SOURCES),
                  units=dict(starts_y1="люди", packs_y1="упаковки", carry_packs="упаковки",
                             price="RUB/упаковка", revenue_y1_rub="RUB", npv_rub="RUB",
                             physical_units_y1=x["unit_label"], max_upfront_rub="RUB",
                             break_even_net_price_rub="RUB/упаковка"),
                  threshold_basis="Сравнение с нулевой приведённой стоимостью отказа. Максимальный аванс сегодня и чистая цена безубыточности при остальных фиксированных потоках. Отрицательный допустимый аванс означает невозможность безубыточной неотрицательной выплаты. Нет поступлений в горизонте — порог цены не определён.",
                  phase0_tests=["AT-METHOD-M06"] if case == "C" else ["AT-CAL"],
                  status="illustrative", scenarios=[], identification=ident, launch_stress=None,
                  sensitivity_basis="Один вход за раз. Цена ±10%, доля ±5 п.п., доступ ±10 п.п., запуск январь/июль или позже, курс ±1 месяц, приток и упаковки ±20%. Независимые учебные стрессы при фиксированных остальных входах.")
    if price_trace is None:
        price_trace = dict(basis="net",net_rub_per_pack=x["price"],price_year=x["start_year"],
                           evidence_ref="Пользовательское условие" if "price" in data else SPEC + " §12 (учебный сценарий)",
                           includes_vat=False,discount_fraction=0)
    result["price_trace"] = price_trace
    result["ledger"] = None
    def calculate_ledger(cohort_settings, reference):
        return integrated_ledger(cohort_settings, fin, reference, price_trace,
                                 optional_ledger["patient_flow"],optional_ledger["procurement"],optional_ledger["risk_paths"])
    if case == "C":
        result["inputs"]["eligible"] = None
        endpoints = [_projection(dict(x, eligible=e), fin) for e in bounds]
        a, b = [v["summary"] for v in endpoints]
        ident["bounds"] = {k: _bound_pair(v, b[k]) for k, v in a.items()}
        ident["endpoints"] = [dict(eligible=e, **p) for e, p in zip(bounds, endpoints)]
        # Negative margins can reverse NPV ordering. Keep the two physical endpoints
        # and sort each propagated financial interval independently.
        result.update(summary={k: v if v == b[k] else None for k, v in a.items()},
                      monthly=[], cohort_matrix=[], tornado=[], two_way=[])
        for e, endpoint in zip(bounds, ident["endpoints"]):
            endpoint["tornado"], endpoint["two_way"] = _sensitivity(dict(x, eligible=e))
            if extended:
                endpoint["ledger"] = calculate_ledger(dict(x,eligible=e),endpoint)
        if extended:
            ident["advanced_scope"] = "Два вычисленных граничных сценария. Для дополнительных нелинейных показателей охват промежуточных значений не установлен."
        return result
    result.update(_projection(x, fin))
    if extended:
        result["ledger"] = calculate_ledger(x,result)
    result["tornado"], result["two_way"] = _sensitivity(x)
    if case == "A":
        july = dict(x, launch=7)
        result["launch_stress"] = dict(launch=7, summary=_projection(july, fin, False))
    else:
        for label, assumptions in SCENARIOS.items():
            settings = x if label == scenario else {**DEFAULTS, **assumptions}
            # Dates, unit, capacity, and DCF horizon are structural; hold them fixed for comparison.
            if label != scenario:
                settings.update({k: x[k] for k in DEFAULTS})
            result["scenarios"].append(dict(scenario=label, inputs=dict(settings),
                                            summary=_projection(settings, fin, False)))
    return result


DEFAULT_PROJECTS = [dict(id="A", value=110, resource=6), dict(id="B", value=80, resource=4),
                    dict(id="C", value=75, resource=4)]


def _project(record):
    p = _mapping(record, "project")
    _keys(p, ("id", "name", "asset", "route", "value", "resource", "exclusion_groups", "eligible"), "project")
    if "id" in p and "name" in p and p["id"] != p["name"]:
        raise ValueError("project.id и name различаются")
    key = _label("id", p.get("id", p.get("name")))
    if key == "NONE" or "+" in key:
        raise ValueError("project.id: NONE и знак + зарезервированы")
    groups = p.get("exclusion_groups", [])
    if not isinstance(groups, list) or len(groups) > 12:
        raise ValueError("exclusion_groups: максимум 12 групп")
    groups = [_label("exclusion_groups", g) for g in groups]
    if len(set(groups)) != len(groups):
        raise ValueError("повтор идентификатора группы")
    if type(p.get("eligible", True)) is not bool:
        raise ValueError("eligible: требуется логическое значение")
    return dict(id=key, asset=_label("asset", p.get("asset", key)),
                route=_label("route", p.get("route", "проект")), value=_number("value", p.get("value"), (-1e12, 1e12)),
                resource=_number("resource", p.get("resource"), (0, 1e9)), exclusion_groups=groups,
                eligible=p.get("eligible", True))


def _portfolio_rows(projects, capacity):
    rows = []
    decimals = {p["id"]: (Decimal(str(p["value"])), Decimal(str(p["resource"]))) for p in projects}
    for k in range(len(projects) + 1):
        for group in combinations(projects, k):
            ids = [p["id"] for p in group]
            value = float(sum(decimals[i][0] for i in ids))
            used = float(sum(decimals[i][1] for i in ids))
            reasons = []
            if used > capacity:
                reasons.append("capacity")
            if len({p["asset"] for p in group}) < len(group):
                reasons.append("same_asset")
            memberships = [g for p in group for g in p["exclusion_groups"]]
            if len(set(memberships)) < len(memberships):
                reasons.append("mutual_exclusion")
            if any(not p["eligible"] for p in group):
                reasons.append("ineligible")
            rows.append(dict(id="+".join(ids) if ids else "NONE", selected=ids, value=value,
                             used=used, feasible=not reasons, reasons=reasons, nondominated=False))
    return rows


def portfolio_case(params=None):
    """Enumerate all subsets for ≤12 projects, including no investment.

    Values are conditional, additive project NPV in million RUB. The default is
    the archived single-resource counterexample. Alternative routes on the same
    asset or sharing an exclusion group cannot be selected together. All ties are
    exposed. The displayed representative minimizes resource, then sorts by IDs.
    """
    data = _mapping({} if params is None else params, "portfolio_case")
    case = data.pop("case_id", "minimal")
    if case == "routes81":
        return _routes81(data)
    if case != "minimal":
        raise ValueError("case_id: minimal или routes81")
    _keys(data, ("capacity", "projects"), "portfolio_case")
    capacity = _number("capacity", data.get("capacity", 8), (0, 1e9))
    raw = data.get("projects", DEFAULT_PROJECTS)
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError("projects: от 0 до 12 проектов для полного перебора")
    projects = sorted((_project(p) for p in raw), key=lambda p: p["id"])
    if len({p["id"] for p in projects}) != len(projects):
        raise ValueError("project.id должен быть уникальным")
    rows = _portfolio_rows(projects, capacity)
    feasible = sorted((r for r in rows if r["feasible"]), key=lambda r: (r["used"], -r["value"], r["selected"]))
    best_value = max(r["value"] for r in feasible)
    best = [r for r in feasible if r["value"] == best_value]
    frontier = []
    highest = None
    frontier_point = None
    for row in feasible:
        point = row["used"], row["value"]
        if highest is None or row["value"] > highest:
            frontier_point, highest = point, row["value"]
        if point == frontier_point:
            row["nondominated"] = True
            frontier.append(row)
    best_single = max((r["value"] for r in feasible if len(r["selected"]) <= 1), default=0)
    return dict(selected=best[0]["selected"], value=best_value, used=best[0]["used"], capacity=capacity,
                best_single_value=best_single, improvement_over_best_single=best_value-best_single,
                optimal_ties=[r["id"] for r in best], alternatives=rows, frontier=frontier, projects=projects,
                units=dict(value="млн RUB NPV", resource="условные единицы общей мощности"),
                policy="Максимизация суммарного условного NPV среди допустимых сочетаний, включая отказ. При равном NPV для отображения берётся меньший ресурс, затем первый набор по идентификаторам.",
                frontier_definition="Допустимые портфели, для которых нельзя увеличить NPV или уменьшить ресурс без ухудшения другой координаты.",
                assumptions=["Один период, общий делимый ресурс, аддитивные NPV при отсутствии взаимодействий. Заданные ёмкость, допуск и совместимость являются условиями примера.",
                             "Разные маршруты одного актива взаимоисключающие. Явно указанные группы запрещают одновременный выбор их участников."],
                sources=list(PORT_SOURCES), phase0_tests=["AT-PORT"], status="illustrative", optimality="exhaustive")


# Archived four-asset illustration. Each row is budget, Y1/Y2 capacity,
# LOW/BASE/HIGH NPV, allocated demand in AB and BC, rights gate.
_ROUTES = {
    "A-свой": (60, 6, 3, 20, 145, 220, 6, 0, True), "A-лиц": (45, 1, 2, 25, 82, 125, 5, 0, True),
    "B-свой": (42, 4, 4, 40, 85, 110, 5, 4, True), "B-контр": (52, 1, 2, 32, 72, 100, 4, 3, True),
    "C-ранний": (38, 4, 5, 36, 75, 105, 0, 5, True), "C-поздний": (36, 0, 5, 30, 62, 92, 0, 4, True),
    "D-партн": (28, 1, 1, 24, 48, 70, 0, 0, True), "D-свой": (20, 2, 2, 40, 90, 120, 0, 0, False),
}


def _routes81(settings):
    limits = dict(budget=110, cap_y1=8, cap_y2=8, demand_ab=9, demand_bc=8)
    _keys(settings, set(limits) | {"min_low"}, "routes81")
    for k in limits:
        limits[k] = _number(k, settings.get(k, limits[k]), (0, 1e9))
    floor = _number("min_low", settings.get("min_low", 60), (-1e12, 1e12))
    cols = ("budget", "cap_y1", "cap_y2", "low", "base", "high", "demand_ab", "demand_bc")
    choices = [[None] + [n for n in _ROUTES if n.startswith(a)] for a in "ABCD"]
    rows = []
    for group in product(*choices):
        selected = [k for k in group if k]
        vals = [_ROUTES[k] for k in selected]
        line = {k: sum(v[i] for v in vals) for i, k in enumerate(cols)}
        reasons = [k for k, limit in limits.items() if line[k] > limit]
        if not all(v[-1] for v in vals):
            reasons.append("rights")
        risk_ok = not reasons and line["low"] >= floor
        rows.append(dict(**line, id=" + ".join(selected) or "Отказ", selected=selected, feasible=not reasons,
                         reasons=reasons, rights_ok="rights" not in reasons, risk_ok=risk_ok,
                         risk_reasons=reasons + (["low_floor"] if line["low"] < floor else []),
                         slack={k: lim-line[k] for k, lim in limits.items()}))
    feasible = [r for r in rows if r["feasible"]]
    frontier = []
    for r in rows:
        r["nondominated"] = r["feasible"] and not any(
            s["low"] >= r["low"] and s["base"] >= r["base"]
            and (s["low"] > r["low"] or s["base"] > r["base"]) for s in feasible)
        if r["nondominated"]:
            frontier.append(r)
    allowed = [r for r in feasible if r["risk_ok"]]
    top = max((r["base"] for r in allowed), default=None)
    winners = [r for r in allowed if r["base"] == top]
    return dict(case_id="routes81", selected=winners[0]["selected"] if winners else None,
                value=top, optimal_ties=[r["id"] for r in winners], limits=limits, min_low=floor,
                feasible_count=len(feasible), risk_count=len(allowed), alternatives=rows, frontier=frontier,
                units=dict(budget="млн RUB", low="млн RUB NPV", base="млн RUB NPV", high="млн RUB NPV",
                           cap_y1="единицы мощности, год 1", cap_y2="единицы мощности, год 2",
                           demand_ab="сотни курсов/год", demand_bc="сотни курсов/год"),
                policy="Условная максимизация BASE при заданном нижнем пороге LOW и совместных лимитах. Фронт LOW/BASE вычислен до отсечения по LOW.",
                status="illustrative", sources=["08_visual_references/visual_studies/portfolio_calc.py",
                                                "08_visual_references/visual_studies/portfolio_all.csv"],
                phase0_tests=["AT-UAT09"])
