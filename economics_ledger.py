"""Optional, finite extensions to the illustrative calendar model.

Cases contain aggregate expected patient counts. Patients describe a treatment PLAN.
Inventory constraints control actual physical dispatch and fulfillment; the model
does not invent a clinical response to a short delivery.
"""
from math import fsum, isclose


def numeric(value, name, low=0, high=1e15, integer=False):
    types = (int,) if integer else (int, float)
    if type(value) not in types or not low <= value <= high:
        raise ValueError(f"{name}: допустимые значения [{low}, {high}]")
    return value


def record(value, name, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError(f"{name}: ожидается объект")
    extra = set(value) - set(required) - set(optional)
    missing = set(required) - set(value)
    if extra or missing:
        raise ValueError(f"{name}: пропущены {sorted(missing)}, неизвестны {sorted(extra)}")
    return dict(value)


def text_field(s, name):
    if not isinstance(s, str) or not s.strip() or len(s) > 512:
        raise ValueError(f"{name}: нужен текст до 512 символов")
    return s.strip()


def flag(x, name):
    if type(x) is not bool:
        raise ValueError(f"{name}: нужно логическое значение")
    return x


def series(s, n, name):
    if not isinstance(s, list) or len(s) != n:
        raise ValueError(f"{name}: требуются {n} помесячных значений")
    return [numeric(x, name) for x in s]


def resolve_price(raw, year):
    p = record(raw, "pricing", ("basis","unit_price_rub","includes_vat","vat_rate",
                               "discount_fraction","evidence_ref","price_year"))
    if p["basis"] not in ("gross", "net"):
        raise ValueError("basis: gross или net")
    amount = p["unit_price_rub"]
    if amount is not None:
        numeric(amount, "unit_price_rub", high=1e9)
    inclusive = flag(p["includes_vat"], "includes_vat")
    vat = numeric(p["vat_rate"], "vat_rate", high=1)
    discount = numeric(p["discount_fraction"], "discount_fraction", high=1)
    if not inclusive and vat != 0:
        raise ValueError("Снятие НДС требует цены, включающей НДС.")
    if p["basis"] == "net" and (inclusive or discount or vat):
        raise ValueError("Чистая отпускная цена уже после скидки и без НДС. Повторный вычет запрещён.")
    text_field(p["evidence_ref"], "evidence_ref")
    if numeric(p["price_year"], "price_year", 1900, 2200, True) != year:
        raise ValueError("Год цены и год постоянных рублей не совпадают, нужен документированный пересчёт.")
    before_discount = None if amount is None else amount / (1 + vat)
    net = None if amount is None else before_discount * (1 - discount)
    return dict(**p, ex_vat_rub=before_discount, net_rub_per_pack=net,
                formula="net = gross/(1+VAT) × (1−discount); скидка применяется к цене без НДС",
                provenance="Входная ссылка или идентификатор допущения. Подлинность записи этим расчётом не проверяется.")


FLOW_FIELDS = ("opening_line1","opening_other_line2","opening_candidate_remaining","direct_line2_fraction",
               "line1_progression","line1_exit","other_switch_to_candidate","other_exit",
               "candidate_discontinuation","candidate_exit_to_other","competitor_month",
               "post_entry_share_multiplier","evidence_ref")


def _treatment_plan(x, raw, candidate_share_multipliers=None):
    p = record(raw, "patient_flow", FLOW_FIELDS)
    d, horizon = x["duration"], x["horizon_months"]
    if candidate_share_multipliers is not None:
        candidate_share_multipliers = series(candidate_share_multipliers, horizon, "candidate_share_multipliers")
        if any(value > 1 for value in candidate_share_multipliers):
            raise ValueError("Помeсячный множитель доли должен быть в диапазоне [0,1].")
    remaining = series(p["opening_candidate_remaining"], d, "opening_candidate_remaining")
    line1 = numeric(p["opening_line1"], "opening_line1")
    other = numeric(p["opening_other_line2"], "opening_other_line2")
    for k in FLOW_FIELDS[3:10] + ("post_entry_share_multiplier",):
        numeric(p[k], k, high=1)
    if p["line1_progression"] + p["line1_exit"] > 1+1e-12 or p["other_switch_to_candidate"] + p["other_exit"] > 1+1e-12:
        raise ValueError("Конкурирующие переходы из одного состояния превышают 1.")
    entry = p["competitor_month"]
    if entry is not None:
        numeric(entry, "competitor_month", 1, 120, True)
    text_field(p["evidence_ref"], "evidence_ref")
    gate = max(x["launch"], x["supply_ready_month"], x["reimbursement_ready_month"])
    rows = []
    for t in range(1, horizon+1):
        opening = line1+other+fsum(remaining)
        inflow = x["eligible"]/12 if t<=12 else 0
        direct = inflow*p["direct_line2_fraction"]
        origin = line1+inflow-direct
        progression = origin*p["line1_progression"]
        exit1 = origin*p["line1_exit"]
        line1 = origin-progression-exit1
        decisions = direct+progression
        multiplier = p["post_entry_share_multiplier"] if entry is not None and t>=entry else 1
        if candidate_share_multipliers is not None:
            multiplier = candidate_share_multipliers[t-1]
        access = decisions*x["access"]
        desired_new = access*x["share"]*multiplier if t>=gate else 0
        desired_switch = other*p["other_switch_to_candidate"] if t>=gate else 0
        demand = desired_new+desired_switch
        cap = x["start_capacity_monthly"]
        scale = min(1,cap/demand) if cap is not None and demand else 1
        starts, switches = desired_new*scale, desired_switch*scale
        outside = decisions-access
        other_exit = other*p["other_exit"]
        # All accessible L2 decisions not receiving candidate get the alternative.
        other = other-other_exit-switches+access-starts
        continuers = fsum(remaining)
        remaining[-1] += starts+switches
        active = fsum(remaining)
        # One administration period precedes course completion or attrition.
        leaving = remaining[0] + fsum(remaining[1:])*p["candidate_discontinuation"]
        remaining = [v*(1-p["candidate_discontinuation"]) for v in remaining[1:]] + [0]
        to_other = leaving*p["candidate_exit_to_other"]
        other += to_other
        exits = exit1+other_exit+outside+leaving-to_other
        closing = line1+other+fsum(remaining)
        if not isclose(opening+inflow,closing+exits,rel_tol=1e-11,abs_tol=1e-7):
            raise ArithmeticError("Нарушен баланс пациентов")
        rows.append(dict(opening_living=opening, eligible_inflow=inflow, line1_to_line2=progression,
                         direct_line2=direct, accessible_line2=access, untreated_exit=outside,
                         candidate_new=starts, candidate_switches=switches, candidate_continuers=continuers,
                         candidate_active=active, planned_packs=active*x["packs"],
                         candidate_to_other=to_other, candidate_share_among_accessible=x["share"]*multiplier,
                         unfunded_or_unallocated_candidate_starts=demand-starts-switches,
                         line1_closing=line1, other_line2_closing=other, candidate_closing=fsum(remaining),
                         closing_living=closing, exits=exits, balance_error=opening+inflow-closing-exits))
    return rows


def _shipments(x, raw, plan):
    n = len(plan)
    p = record(raw, "procurement", ("orders_packs","opening_customer_stock_packs","delivery_lag_months",
               "opening_due_packs","capacity_packs","order_basis","evidence_ref"))
    if p["order_basis"] not in ("firm_orders","illustrative_orders"):
        raise ValueError("Уведомления и тендерные объявления не являются твёрдыми заказами.")
    text_field(p["evidence_ref"], "evidence_ref")
    orders, due, capacity = [series(p[k],n,k) for k in ("orders_packs","opening_due_packs","capacity_packs")]
    lag = numeric(p["delivery_lag_months"],"delivery_lag_months",0,120,True)
    stock = numeric(p["opening_customer_stock_packs"],"opening_customer_stock_packs")
    backlog = 0
    gate = max(x["launch"], x["supply_ready_month"], x["reimbursement_ready_month"])
    rows = []
    for i, patient in enumerate(plan):
        newly_due = due[i]+(orders[i-lag] if i>=lag else 0)
        backlog += newly_due
        delivery = min(capacity[i],backlog) if i+1>=gate else 0
        backlog -= delivery
        opening = stock
        available = opening+delivery
        consumed = min(patient["planned_packs"],available)
        stock = available-consumed
        rows.append(dict(orders_packs=orders[i], due_packs=newly_due, delivery_packs=delivery,
                         backordered_packs=backlog, opening_inventory_packs=opening,
                         fulfilled_packs=consumed, unmet_packs=patient["planned_packs"]-consumed,
                         closing_inventory_packs=stock, balance_error=opening+delivery-consumed-stock,
                         ordered_not_due_packs=fsum(orders[max(0,i-lag+1):i+1]) if lag else 0))
    return rows


def _risk(raw, operating, fin):
    if raw is None:
        return dict(status="not_supplied", rnpv_rub=None, conditional_bounds_rub=None, paths=[])
    p = record(raw, "risk_paths", ("paths","probabilities_justified","joint_exhaustive","evidence_ref"))
    justified = flag(p["probabilities_justified"], "probabilities_justified")
    exhaustive = flag(p["joint_exhaustive"], "joint_exhaustive")
    text_field(p["evidence_ref"], "evidence_ref")
    if not isinstance(p["paths"],list) or not 1<=len(p["paths"])<=32:
        raise ValueError("risk_paths: требуется 1–32 совместных траекторий")
    rate = fin["annual_discount"]
    baseline_upfront = fin["upfront_rub"]
    all_pvs=[]
    for path in p["paths"]:
        r = record(path,"path",("id","probability","uses_operating_ledger","stage_flows"))
        path_id = text_field(r["id"],"id")
        use = flag(r["uses_operating_ledger"], "uses_operating_ledger")
        probability = None if r["probability"] is None else numeric(r["probability"],"probability",high=1)
        if not isinstance(r["stage_flows"],list) or len(r["stage_flows"])>120:
            raise ValueError("stage_flows: максимум 120 отдельных потоков")
        pv = -baseline_upfront if baseline_upfront is not None and rate is not None else None
        stage_pv=0.
        stage_ids=set()
        for flow in r["stage_flows"]:
            f=record(flow,"stage_flow",("id","month","amount_rub"))
            flow_id=text_field(f["id"],"stage_flow.id")
            if flow_id in stage_ids or flow_id in ("upfront","operating"):
                raise ValueError("Повтор/совпадение ID платежа с общим авансом либо операционным потоком.")
            stage_ids.add(flow_id)
            m=numeric(f["month"],"stage_flow.month",0,len(operating),True)
            amt=numeric(f["amount_rub"],"stage_flow.amount_rub",-1e15,1e15)
            if rate is not None:stage_pv+=amt/(1+rate)**(m/12)
        if pv is not None:
            op = [v["discounted_cashflow_rub"] for v in operating] if use else []
            pv = pv+stage_pv+fsum(op) if all(v is not None for v in op) else None
        all_pvs.append(dict(id=path_id,probability=probability,uses_operating_ledger=use,stage_flows=r["stage_flows"],conditional_npv_rub=pv))
    if len({r["id"] for r in all_pvs})!=len(all_pvs):
        raise ValueError("Повтор ID траектории.")
    probabilities=[v["probability"] for v in all_pvs]
    values=[v["conditional_npv_rub"] for v in all_pvs]
    complete=all(w is not None for w in probabilities)
    if exhaustive and complete and not isclose(fsum(probabilities),1,rel_tol=0,abs_tol=1e-10):
        raise ValueError("Вероятности исчерпывающих взаимоисключающих путей должны суммироваться в 1.")
    if fsum(v for v in probabilities if v is not None)>1+1e-10:
        raise ValueError("Сумма известных вероятностей превышает 1.")
    known=all(v is not None for v in values)
    weighted=justified and exhaustive and complete and all(v is not None or p == 0 for v,p in zip(values,probabilities))
    return dict(status="conditional_rnpv" if weighted else "unweighted_scenarios" if known else "cashflows_unknown",
                rnpv_rub=fsum(pv*w for pv,w in zip(values,probabilities) if w) if weighted else None,
                conditional_bounds_rub=[min(values),max(values)] if known else None, paths=all_pvs,
                coverage="Конечный объявленный набор путей; диапазон относится только к перечисленным траекториям.",
                evidence_ref=p["evidence_ref"],joint_exhaustive=exhaustive,probabilities_justified=justified)


def ledger_example(horizon=24,duration=6,start_year=2027):
    """Editable inputs for one explicit fictional case. Never auto-applied to a project."""
    numeric(horizon,"horizon",12,120,True)
    numeric(duration,"duration",1,60,True)
    ref="Учебный сценарий расширенного реестра, версия 1"
    return dict(pricing=dict(basis="gross",unit_price_rub=55000,includes_vat=True,vat_rate=.10,
                             discount_fraction=.20,evidence_ref=ref,price_year=start_year),
                patient_flow=dict(opening_line1=20,opening_other_line2=8,opening_candidate_remaining=[1]*duration,
                    direct_line2_fraction=.75,line1_progression=.20,line1_exit=.05,other_switch_to_candidate=.01,
                    other_exit=.08,candidate_discontinuation=.05,candidate_exit_to_other=.25,
                    competitor_month=7,post_entry_share_multiplier=.5,evidence_ref=ref),
                procurement=dict(orders_packs=[60 if i<12 else 10 for i in range(horizon)],
                    opening_customer_stock_packs=10,delivery_lag_months=1,opening_due_packs=[0]*horizon,
                    capacity_packs=[55]*horizon,order_basis="illustrative_orders",evidence_ref=ref),
                risk_paths=dict(probabilities_justified=False,joint_exhaustive=False,evidence_ref=ref,
                    paths=[dict(id="market",probability=None,uses_operating_ledger=True,stage_flows=[]),
                           dict(id="failure",probability=None,uses_operating_ledger=False,
                                stage_flows=[dict(id="closeout",month=3,amount_rub=-100000)])]))


def integrated_ledger(x, finance, reference, price_trace, patient_flow, procurement, risk_paths, candidate_share_multipliers=None):
    if patient_flow is not None:
        plan=_treatment_plan(x, patient_flow, candidate_share_multipliers)
    else:
        plan=[dict(candidate_new=r["starts"],candidate_switches=0,
                   candidate_continuers=r["patient_months"]-r["starts"],candidate_active=r["patient_months"],
                   planned_packs=r["packs"]) for r in reference["monthly"]]
    if procurement is None:
        stocks=[dict(delivery_packs=r["planned_packs"],fulfilled_packs=r["planned_packs"],unmet_packs=0,
                     opening_inventory_packs=0,closing_inventory_packs=0,balance_error=0,orders_packs=None,
                     backordered_packs=0,ordered_not_due_packs=0) for r in plan]
    else:
        stocks=_shipments(x,procurement,plan)
    price=x["price"]
    lag=finance["collection_lag_months"]
    rate=finance["annual_discount"]
    rows=[]
    for i,(p,s) in enumerate(zip(plan,stocks)):
        revenue=None if price is None else price*s["delivery_packs"]
        receipt=None if price is None or lag is None else (stocks[i-lag]["delivery_packs"]*price if i>=lag else 0)
        cost=None if finance["unit_cost_rub"] is None else s["delivery_packs"]*finance["unit_cost_rub"]
        fixed=finance["monthly_fixed_rub"]
        cash=None if None in (receipt,cost,fixed) else receipt-cost-fixed
        discounted=None if rate is None or cash is None else cash/(1+rate)**((i+1)/12)
        rows.append(dict(month=i+1,month_end=reference["monthly"][i]["month_end"],patient=p,inventory=s,
                         planned_packs=p["planned_packs"],sales_packs=s["delivery_packs"],fulfilled_packs=s["fulfilled_packs"],
                         revenue_rub=revenue,collections_rub=receipt,variable_cost_rub=cost,fixed_cost_rub=fixed,
                         cashflow_rub=cash,discounted_cashflow_rub=discounted))
    def total(field, scope):
        values=[r[field] for r in scope]
        return fsum(values) if all(v is not None for v in values) else None
    operating_pv=total("discounted_cashflow_rub",rows)
    upfront=finance["upfront_rub"]
    pv=None if upfront is None or operating_pv is None else operating_pv-upfront
    revenue=total("revenue_rub",rows)
    receipts=total("collections_rub",rows)
    risk=_risk(risk_paths,rows,finance)
    summary=dict(new_candidate_starts_y1=fsum(r["candidate_new"] for r in plan[:12]),
                 switches_to_candidate_y1=fsum(r["candidate_switches"] for r in plan[:12]),
                 planned_packs_y1=total("planned_packs",rows[:12]),fulfilled_packs_y1=total("fulfilled_packs",rows[:12]),
                 sold_packs_y1=total("sales_packs",rows[:12]),revenue_y1_rub=total("revenue_rub",rows[:12]),
                 collection_y1_rub=total("collections_rub",rows[:12]),npv_rub=pv,rnpv_rub=risk["rnpv_rub"],
                 cashflow_time_zero_rub=None if upfront is None else -upfront,
                 receivables_at_horizon_rub=None if receipts is None or revenue is None else revenue-receipts,
                 closing_inventory_packs=stocks[-1]["closing_inventory_packs"],
                 unfulfilled_packs=fsum(r["unmet_packs"] for r in stocks))
    return dict(model_scope="Расширенный условный расчёт. Денежные потоки следуют поставкам внешнему покупателю. Базовый календарь сверху — контрольное сравнение.",
                monthly=rows,summary=summary,risk=risk,price_trace=price_trace,
                inputs=dict(patient_flow=patient_flow,procurement=procurement,risk_paths=risk_paths),
                units=dict(patients="ожидаемое число людей",packs="ожидаемые упаковки",money="постоянные RUB без НДС",month="календарный месяц"),
                checks=dict(max_inventory_balance_error=max(abs(r["balance_error"]) for r in stocks),
                            max_patient_balance_error=max(abs(r["balance_error"]) for r in plan) if patient_flow is not None else None),
                sources=["04_market_economics_cmc/economics_model_specification.md §§5.1–5.3, 6.2–6.3, 7.3–7.4, 8.1",
                         "04_market_economics_cmc/economics_sources_and_inputs.md; price, procurement and finance input contracts"],
                assumptions=[
                    "План лечения и физическое исполнение измерены отдельно. Дефицит упаковок регистрируется; клинический исход дефицита не моделируется.",
                    "Поступления в линию 1 и прямые поступления в линию 2 происходят в начале месяца. Переход и выбытие из линии 1 конкурируют. Не имеющие доступа уходят из данной модели.",
                    "Запросы новых назначений и переходов с другой терапии получают единую пропорциональную долю доступных мест. Конкурент изменяет долю среди новых доступных решений с заданного месяца. Переходы с другой терапии заданы отдельной частотой.",
                    "Открывающие когорты кандидата заданы по оставшемуся числу месяцев вместе с текущим. Это уже лечившиеся пациенты, включая ранее получивших исключительный доступ, если выпуск запланирован позже.",
                    "Действия происходят после начала месяца, выбытие кандидата — после применения. Доход признаётся при поставке покупателю. Предоплата, списания по сроку годности, налоги и терминальная стоимость отсутствуют.",
                    "Заказы становятся обязательными к поставке после лага. Очередь непоставленных сохраняется. Остатки покупателя доступны для последующего потребления. Начальные требования к поставке задаются отдельно.",
                    "Первоначальный аванс общий для путей, операционные потоки включаются только в указанную ветвь. Дополнительные выплаты по стадиям указываются отдельными уникальными событиями. Общий дисконт не содержит дополнительного множителя вероятности.",
                ])
