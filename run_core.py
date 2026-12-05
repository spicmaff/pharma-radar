"""Single-operator research controller. Local obligations use pinned data.
Only an explicitly authorized public registry lookup can issue an external GET.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3

import budget_accounting
import quality_check
import run_acquisition as acquisition
from run_acquisition import acquisition_artifact
from store import Conflict, db, dump, now, uid
from run_evidence import (DOMAINS, QUESTIONS, ROUTES, VERSION, decision, domain_input,
                          evaluate, fingerprint, local_context, relevant_domains, stamp, validate_packet)

POLICIES = {
    "W": "Фиксированный порядок предметных проверок",
    "O": "Ограниченные назначения по специальности и доступным источникам; разбор спорных заключений",
    "L": "Полный первый проход, затем пересмотр изменённых входов и зависимых выводов",
    "D": "Эвристика порога: сначала разрешимые блокирующие вопросы, остановка при установленном ограничении",
    "H": "Отдельные проверки условий в пользу маршрута и против него по тем же источникам",
}
MODES = ("FAST", "DEEP", "MONITOR", "UPDATE", "AS-OF", "BENCHMARK", "COMPARE")
TERMINAL = ("completed", "cancelled", "budget_exhausted", "deadline", "failed")
AUX = ("support_case", "challenge_case", "audit", "finite_benchmark")
MAX_ATTEMPTS = 3
LEASE_SECONDS = 60
MAX_EPOCHS = 32
POLICY_VERSION = "local-controller/1.1"
TABLES = (
    """CREATE TABLE IF NOT EXISTS rk_run (
        id TEXT PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL, status TEXT NOT NULL,
        version INTEGER NOT NULL, request TEXT NOT NULL, packet TEXT NOT NULL, manifest TEXT NOT NULL,
        parent_id TEXT REFERENCES rk_run(id), lineage TEXT NOT NULL, epoch INTEGER NOT NULL,
        cap INTEGER NOT NULL, root_cap INTEGER NOT NULL, deadline TEXT NOT NULL,
        result TEXT, request_key TEXT UNIQUE, request_hash TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS rk_branch (
        run_id TEXT NOT NULL REFERENCES rk_run(id), id TEXT NOT NULL, policy TEXT NOT NULL,
        cap INTEGER NOT NULL, PRIMARY KEY(run_id,id))""",
    """CREATE TABLE IF NOT EXISTS rk_task (
        id TEXT PRIMARY KEY, run_id TEXT NOT NULL, branch TEXT NOT NULL, domain TEXT NOT NULL,
        ordinal INTEGER NOT NULL, status TEXT NOT NULL, deps TEXT NOT NULL, input_hash TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, cost INTEGER NOT NULL DEFAULT 1, result TEXT,
        reused_from TEXT, reason TEXT, UNIQUE(run_id,branch,domain),
        FOREIGN KEY(run_id,branch) REFERENCES rk_branch(run_id,id))""",
    """CREATE TABLE IF NOT EXISTS rk_attempt (
        id TEXT PRIMARY KEY, task TEXT NOT NULL REFERENCES rk_task(id), token TEXT UNIQUE NOT NULL,
        owner TEXT NOT NULL, state TEXT NOT NULL, began TEXT NOT NULL, expires TEXT NOT NULL,
        cost INTEGER NOT NULL, input_hash TEXT NOT NULL, end_at TEXT, result_hash TEXT)""",
    """CREATE TABLE IF NOT EXISTS rk_event (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES rk_run(id),
        at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS rk_command (
        run_id TEXT NOT NULL REFERENCES rk_run(id), key TEXT NOT NULL, signature TEXT NOT NULL,
        receipt TEXT NOT NULL, PRIMARY KEY(run_id,key))""",
    "CREATE INDEX IF NOT EXISTS rk_event_run ON rk_event(run_id,seq)",
    "CREATE INDEX IF NOT EXISTS rk_task_run ON rk_task(run_id,branch,status)",
    "CREATE INDEX IF NOT EXISTS rk_attempt_task ON rk_attempt(task,state)",
    "CREATE INDEX IF NOT EXISTS rk_run_lineage ON rk_run(lineage,status)",
)


def init():
    with db(True) as c:
        for ddl in TABLES + acquisition.DDL:
            c.execute(ddl)


def capabilities():
    return dict(modes=list(MODES), policies=POLICIES, domains=list(DOMAINS), routes=list(ROUTES),
                version=POLICY_VERSION, source_mode="frozen_local_dossier",
                units="local deterministic task attempts", default_acquisition="frozen",
                live_acquisition={"provider":"ClinicalTrials.gov","source":"one dossier-matched registry record",
                                  "cap":"1–3 HTTP attempts across one lineage","tools":["fixed_record_get"]},
                as_of="archived bytes captured on or before UTC cutoff",
                compare="equal per-branch share of a single total budget and identical frozen evidence",
                benchmark="same-packet replay and separate four-case synthetic exact solver",
                monitor="one comparison of a frozen local snapshot with a prior run; cadence belongs to the scheduler")


def _event(c, rid, kind, **detail):
    c.execute("INSERT INTO rk_event(run_id,at,kind,detail) VALUES(?,?,?,?)", (rid, now(), kind, dump(detail)))
    c.execute("UPDATE rk_run SET updated=?,version=version+1 WHERE id=?", (now(), rid))


def _get(c, rid):
    row = c.execute("SELECT * FROM rk_run WHERE id=?", (rid,)).fetchone()
    if not row:
        raise KeyError("Запуск не найден")
    return row


def _word(v, label, size=240):
    if not isinstance(v, str) or not v.strip() or len(v) > size:
        raise ValueError("Недопустимое поле " + label)
    return v.strip()


def _int(v, name, lo, hi):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError(f"{name}: допустимы целые числа {lo}–{hi}")
    return v


def _request(request, context):
    if not isinstance(request, dict):
        raise ValueError("Требуется объект запроса")
    fields = {"asset_id","mode","policy","budget","request_id","parent_id","cutoff","route","territory",
              "horizon","question","indication","population","company","site","company_version","deadline","policies","verify_full","threshold_assumptions","auto_advance","acquisition","public_record_id","max_requests"}
    extra = set(request) - fields
    if extra:
        raise ValueError("Неизвестные поля запуска: " + ", ".join(sorted(extra)))
    mode = str(request.get("mode", "FAST")).upper()
    policy = str(request.get("policy", "L" if mode in ("UPDATE", "MONITOR") else "W")).upper()
    route = request.get("route", "license_import")
    if mode not in MODES or policy not in POLICIES or route not in ROUTES:
        raise ValueError("Неизвестный режим, политика или маршрут")
    if mode == "UPDATE" and not request.get("parent_id"):
        raise ValueError("UPDATE требует ссылку на завершённый исходный запуск")
    if mode == "AS-OF" and not request.get("cutoff"):
        raise ValueError("AS-OF требует дату среза")
    if request.get("parent_id") and mode not in ("UPDATE","MONITOR","COMPARE"):
        raise ValueError("Исходный запуск применим к UPDATE, MONITOR или COMPARE")
    if "policies" in request and mode != "COMPARE":
        raise ValueError("Набор политик применим только к COMPARE")
    full = request.get("verify_full", False)
    if not isinstance(full, bool) or (full and mode not in ("MONITOR", "UPDATE")):
        raise ValueError("Некорректный запрос сравнения с полной пересборкой")
    policies = request.get("policies", list(POLICIES))
    if not isinstance(policies, list) or not policies or len(policies) > len(POLICIES) or any(p not in POLICIES for p in policies) or len(set(policies)) != len(policies):
        raise ValueError("Недопустимый набор сравниваемых политик")
    if mode == "COMPARE" and len(policies) < 2:
        raise ValueError("Требуются как минимум две политики")
    cap = _int(request.get("budget", 60 if mode == "COMPARE" else 32), "Бюджет", 1, 2000)
    cutoff = request.get("cutoff")
    if cutoff:
        stamp(cutoff, day_end=True)
    deadline = request.get("deadline")
    if deadline and stamp(deadline, day_end=True) <= stamp(now()):
        raise ValueError("Дедлайн уже истёк")
    auto = request.get("auto_advance",False)
    if not isinstance(auto,bool):
        raise ValueError("auto_advance должен быть логическим значением")
    key = request.get("request_id")
    if key is not None:
        _word(key, "request_id", 160)
    scope = dict(asset_id=_word(request.get("asset_id"), "asset_id", 180), route=route,
                 territory=_word(request.get("territory", "RU"), "territory", 100),
                 horizon=_word(str(request.get("horizon","unspecified")), "horizon", 120),
                 indication=_word(request.get("indication") or context.get("indication") or "unspecified", "indication", 400),
                 population=_word(request.get("population") or "unspecified", "population", 400),
                 company_version=_word(request.get("company_version") or "unspecified", "company_version", 100),
                 company=_word(request.get("company") or "unspecified","company",180),
                 site=_word(request.get("site") or "unspecified","site",180))
    return dict(**acquisition.config(request,context,mode,cutoff),mode=mode, policy=policy, budget=cap, scope=scope, cutoff=cutoff, deadline=deadline,
                question=_word(request.get("question","Какие обязательства определяют решение по этому маршруту?"), "question", 1500),
                policies=policies if mode == "COMPARE" else [], auto_advance=auto, verify_full=full, parent_id=request.get("parent_id"))


def _branches(req):
    if req["mode"] == "COMPARE":
        return [(p,p) for p in req["policies"]]
    if req["mode"] == "BENCHMARK":
        return [("original",req["policy"]),("replay",req["policy"])]
    result = [("primary",req["policy"])]
    if req["verify_full"]:
        result.append(("full_reference", "W"))
    return result


def _tasks(c, rid, branch=None):
    if branch is None:
        return c.execute("SELECT * FROM rk_task WHERE run_id=? ORDER BY branch,ordinal,domain", (rid,)).fetchall()
    return c.execute("SELECT * FROM rk_task WHERE run_id=? AND branch=? ORDER BY ordinal,domain", (rid,branch)).fetchall()


def _amounts(c, where, args):
    row = c.execute("""SELECT COALESCE(SUM(CASE WHEN a.state IN ('spent','interrupted') THEN a.cost END),0) spent,
         COALESCE(SUM(CASE WHEN a.state IN ('leased','running') THEN a.cost END),0) reserved
         FROM rk_attempt a JOIN rk_task t ON t.id=a.task JOIN rk_run r ON r.id=t.run_id WHERE """+where, args).fetchone()
    return row["spent"], row["reserved"]


def _budget(c, r, branch=None):
    sql, args = "t.run_id=?", [r["id"]]
    cap = r["cap"]
    if branch is not None:
        sql += " AND t.branch=?"
        args.append(branch)
        cap = c.execute("SELECT cap FROM rk_branch WHERE run_id=? AND id=?", tuple(args)).fetchone()[0]
    spent, reserved = _amounts(c, sql, args)
    pending = c.execute("SELECT COALESCE(SUM(t.cost),0) FROM rk_task t WHERE "+sql+
                        " AND t.domain='audit' AND t.status='proposed'", args).fetchone()[0]
    protected = min(pending, max(0, cap-spent-reserved))
    return dict(cap=cap,spent=spent,reserved=reserved,audit_reserve=protected,available=cap-spent-reserved-protected,
                unit="local_work_unit",external_requests=0,model_tokens=0,provider_cost=0)


def _lineage_remaining(c, r):
    spent,res = _amounts(c, "r.lineage=?", [r["lineage"]])
    return max(0, r["root_cap"] - spent-res)


def _add_task(c,rid,branch,domain,ordinal,deps,inp,reuse=None):
    key = fingerprint([rid,branch,domain,inp])
    c.execute("""INSERT INTO rk_task(id,run_id,branch,domain,ordinal,status,deps,input_hash,cost,result,reused_from)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
              (key,rid,branch,domain,ordinal,"reused" if reuse else "proposed",dump(deps),inp,budget_accounting.maximum_local_charge(domain),
               reuse["result"] if reuse else None, reuse["id"] if reuse else None))
    if reuse:
        _event(c,rid,"reused",branch=branch,domain=domain,task_id=key,previous_task=reuse["id"],input_hash=inp)


def create(request, context):
    init()
    if not isinstance(request,dict) or not isinstance(context,dict):
        raise ValueError("Требуются объект запроса и объект контекста")
    signature = fingerprint([request, context.get("access")])
    supplied_key = request.get("request_id")
    if supplied_key:
        _word(supplied_key,"request_id",160)
        with db() as c:
            c.execute("BEGIN")
            existing = c.execute("SELECT id,request_hash FROM rk_run WHERE request_key=?",(supplied_key,)).fetchone()
            if existing:
                if existing["request_hash"] != signature:
                    raise Conflict("Ключ повтора привязан к другой команде")
                return _status(c,existing["id"])
    req = _request(request, context)
    validate_packet(context, req["scope"], req["cutoff"])
    context = dict(context)
    rid = uid()
    key = request.get("request_id")
    with db(True) as c:
        if key:
            old = c.execute("SELECT id,request_hash FROM rk_run WHERE request_key=?", (key,)).fetchone()
            if old:
                if old["request_hash"] != signature:
                    raise Conflict("Ключ повтора привязан к другой команде")
                return _status(c,old["id"])
        if req["mode"] == "MONITOR" and not req["parent_id"]:
            for previous in c.execute("""SELECT r.id,r.request,json_extract(r.packet,'$.access') access,
                      json_extract(r.packet,'$.source_mode') source_mode FROM rk_run r
                      WHERE r.status IN ('completed','budget_exhausted')
                      AND json_extract(r.request,'$.scope.asset_id')=? AND r.deadline>?
                      AND NOT EXISTS (SELECT 1 FROM rk_run n WHERE n.parent_id=r.id AND n.lineage=r.lineage)
                      ORDER BY r.created DESC""",(req["scope"]["asset_id"],now())):
                prior = json.loads(previous["request"])
                if (prior["scope"] == req["scope"] and previous["access"] == context["access"]
                        and previous["source_mode"] == context["source_mode"] and prior["mode"] not in ("COMPARE","BENCHMARK")):
                    req["parent_id"] = previous["id"]
                    break
        parent = _get(c, req["parent_id"]) if req["parent_id"] else None
        deep = req["mode"] not in ("FAST","MONITOR","UPDATE","AS-OF")
        cap, root_cap = req["budget"], req["budget"]
        lineage, epoch = rid, 1
        deadline = stamp(req["deadline"],day_end=True) if req["deadline"] else stamp(now()) + dt.timedelta(hours=6)
        if parent:
            previous = json.loads(parent["request"])
            prior_packet = json.loads(parent["packet"])
            if parent["status"] not in ("completed","budget_exhausted"):
                raise Conflict("Исходный запуск должен быть завершён")
            if (previous["scope"] != req["scope"] or prior_packet["access"] != context["access"]
                    or prior_packet["source_mode"] != context["source_mode"]):
                raise ValueError("Исходный запуск имеет иную область оценки или доступа")
            if previous["mode"] in ("COMPARE","BENCHMARK"):
                raise ValueError("Для обновления нужен исходный запуск одной политики")
            if previous["cutoff"] and req["cutoff"] and stamp(req["cutoff"],day_end=True) < stamp(previous["cutoff"],day_end=True):
                raise ValueError("Дата обновления предшествует исходному срезу")
            if req["mode"] in ("MONITOR","UPDATE"):
                # Per-epoch caps can narrow the remaining envelope. A new ancestor
                # epoch never replenishes already spent or leased units.
                if c.execute("SELECT 1 FROM rk_run WHERE parent_id=? AND lineage=?",
                             (parent["id"],parent["lineage"])).fetchone():
                    raise Conflict("Для этой линии уже существует следующая эпоха")
                lineage, epoch, root_cap = parent["lineage"], parent["epoch"]+1, parent["root_cap"]
                if epoch > MAX_EPOCHS:
                    raise ValueError("Достигнут предел эпох исследования")
                cap = min(cap,_lineage_remaining(c,parent))
                deadline = min(deadline,stamp(parent["deadline"]))
                deep = previous.get("deep",False)
        override = request.get("threshold_assumptions")
        if override is not None:
            allowed = {"joint_set","currency","discounted_volume_kpacks","discounted_margin_krub_per_pack",
                       "upfront_mrub","other_cost_mrub","threshold_mrub"}
            if req["cutoff"] or context["access"] != "private":
                raise ValueError("Новые экспертные допущения требуют закрытого текущего запуска")
            if not isinstance(override,dict) or set(override) != allowed:
                raise ValueError("Не задан полный набор входов пороговой модели")
            context["assumptions"] = dict(override,kind="route_threshold",scope=req["scope"],
                                         captured_at=now(),access="private",origin="operator_run_assumption")
        elif parent and "threshold_assumptions" not in request:
            prior_a = prior_packet.get("assumptions") or {}
            if prior_a.get("origin") == "operator_run_assumption":
                context["assumptions"] = prior_a
        validate_packet(context,req["scope"],req["cutoff"])
        manifest = fingerprint(context)
        req["deep"] = deep
        branches = _branches(req)
        if cap < len(branches):
            raise ValueError("Недостаточно оставшегося бюджета для аудита каждой ветви")
        moment = now()
        c.execute("""INSERT INTO rk_run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (rid,moment,moment,"queued",0,dump(req),dump(context),manifest,req["parent_id"],lineage,epoch,
                   cap,root_cap,deadline.isoformat(),None,key,signature))
        _event(c,rid,"created",source_mode=context["source_mode"],manifest=manifest,epoch=epoch,
               parent_id=req["parent_id"],lineage=lineage,authorized_cap=cap,global_cap=root_cap,policy_version=POLICY_VERSION)
        for branch,policy in branches:
            c.execute("INSERT INTO rk_branch VALUES(?,?,?,?)",(rid,branch,policy,cap//len(branches)))
        if req["acquisition"]=="public_registry":
            acquisition.enroll(c,_get(c,rid),req)
            _event(c,rid,"public_record_authorized",record_id=req["public_record_id"],requested_cap=req["max_requests"])
        else:
            _build_tasks(c,rid,req,context,manifest)
        return _status(c,rid)


def _build_tasks(c,rid,req,context,manifest):
    parent_tasks = {}
    if req["parent_id"]:
        parent_tasks={t["domain"]:t for t in _tasks(c,req["parent_id"],"primary") if t["status"] in ("accepted","reused")}
    domains = relevant_domains(req["scope"]["route"], req["deep"])
    for branch,policy in _branches(req):
        keys = {}
        for seq,d in enumerate(domains):
            data = domain_input(d,req["scope"],context)
            keys[d] = fingerprint(data)
            deps = [] if d == "identity" else ["identity"]
            reuse = parent_tasks.get(d) if policy == "L" and branch != "full_reference" else None
            if reuse and reuse["input_hash"] != keys[d]:
                reuse = None
            _add_task(c,rid,branch,d,seq,deps,keys[d],reuse)
        if policy == "H":
            for pos,action in enumerate(("support_case","challenge_case")):
                _add_task(c,rid,branch,action,80+pos,domains,fingerprint([action,keys]))
        if req["mode"] == "BENCHMARK" and branch == "original":
            _add_task(c,rid,branch,"finite_benchmark",85,[],fingerprint(["Stage2-finite/1"]))
        listed = [t["domain"] for t in _tasks(c,rid,branch)]
        _add_task(c,rid,branch,"audit",99,listed,fingerprint([quality_check.VERSION,keys,manifest]))


def _reconcile(c,r,at):
    """Unstarted reservations return to available; a started interrupted local unit is charged."""
    attempts = c.execute("""SELECT a.*,t.domain,t.attempts,t.branch FROM rk_attempt a JOIN rk_task t ON t.id=a.task
                            WHERE t.run_id=? AND a.state IN ('leased','running') AND a.expires<=?""",
                         (r["id"],at)).fetchall()
    for a in attempts:
        settled = "interrupted" if a["state"] == "running" else "expired"
        c.execute("UPDATE rk_attempt SET state=?,end_at=? WHERE id=?", (settled,at,a["id"]))
        state = "failed" if a["attempts"] >= MAX_ATTEMPTS else "proposed"
        c.execute("UPDATE rk_task SET status=?,reason=? WHERE id=?", (state,"lease_expired",a["task"]))
        _event(c,r["id"],"lease_expired",domain=a["domain"],branch=a["branch"],attempt=a["id"],
               settlement=settled,next_state=state)


def _close_open(c,r,status):
    acquisition.interrupt(c,r["id"],status)
    for a in c.execute("""SELECT a.id,a.state FROM rk_attempt a JOIN rk_task t ON a.task=t.id
                          WHERE t.run_id=? AND a.state IN ('leased','running')""", (r["id"],)).fetchall():
        state = "released" if a["state"] == "leased" else "interrupted"
        c.execute("UPDATE rk_attempt SET state=?,end_at=? WHERE id=?", (state,now(),a["id"]))
        _event(c,r["id"],"reservation_closed",attempt=a["id"],settlement=state,reason=status)
    c.execute("""UPDATE rk_task SET status='cancelled',reason=? WHERE run_id=?
                 AND status IN ('leased','running','proposed')""", (status,r["id"]))
    _finish(c,r,status)


def _expired(c,r):
    if r["status"] in TERMINAL:
        return True
    at = now()
    # Paused runs retain local reservations until resume or terminal close.
    if r["status"] != "paused":
        _reconcile(c,r,at)
    if stamp(at) >= stamp(r["deadline"]):
        _close_open(c,r,"deadline")
        return True
    return False


def _reader(policy, task, packet, results):
    """Rank ready tasks using observable, versioned predicates. All readers share admission."""
    domain = task["domain"]
    ordinal = task["ordinal"]
    if domain == "identity":
        return (-10,ordinal), "archive-reader", {"rule":"identity_first"}
    if domain in AUX or domain.startswith("reconcile."):
        return (10,ordinal), "argument-auditor", {"rule":"argument_or_integrity_check"}
    recs = [x for x in packet["records"] if x["domain"] == domain]
    scoped = [x for x in recs if x.get("kind") == "gate_review"]
    if policy == "O":
        # Two bounded capabilities bid for each question. Specialist can read
        # reviewed gate records and economics; archival reader can inspect IDs.
        bids = [(2 if scoped or (domain == "economics" and packet.get("assumptions")) else 0, domain+"-specialist"),
                (1 if recs else 0, "archive-reader")]
        score,owner = max(bids,key=lambda b:(b[0], b[1] != "archive-reader"))
        return (-score,ordinal),owner,{"rule":"specialist_bid", "bids":[{"reader":o,"coverage":s} for s,o in bids]}
    if policy == "D":
        negative = any(x.get("value") is False and x.get("status") == "accepted" for x in scoped)
        threshold_known = domain == "economics" and (packet.get("assumptions") or {}).get("kind") == "route_threshold"
        rank = 0 if negative else 1 if threshold_known else 2 if scoped else 3 if recs else 4
        return (rank,ordinal),domain+"-reader",{"rule":"decision_switch_heuristic","priority":rank,
                                                "has_reviewed_candidate":bool(scoped),"has_threshold_inputs":threshold_known}
    if policy == "H":
        order = ["rights","cmc","clinical","regulatory","economics","market","competition"]
        return (0,order.index(domain)),domain+"-reader",{"rule":"test_route_feasibility_premises"}
    return (0,ordinal),domain+"-reader",{"rule":"invalidated_inputs_only" if policy == "L" else "fixed_stage"}


def _outcomes(tasks):
    return {t["domain"]:json.loads(t["result"]) for t in tasks if t["result"] and t["domain"] in DOMAINS}


def _branch_choice(c,r,b,packet):
    tasks = _tasks(c,r["id"],b["id"])
    by_domain = {t["domain"]:t for t in tasks}
    active = any(t["status"] in ("running","leased") for t in tasks)
    pending = [t for t in tasks if t["status"] == "proposed" and t["domain"] != "audit"]
    for task in tasks:
        if task["status"] == "proposed":
            budget_accounting.check_pinned_charge(task)
    budget = _budget(c,r,b["id"])
    results = _outcomes(tasks)
    cut = b["policy"] == "D" and (any(v["state"] == "blocked" for v in results.values())
                                  or results.get("economics",{}).get("reason") == "below_threshold")
    unavailable = [t for t in pending if cut or (not active and t["cost"] > budget["available"])]
    if unavailable:
        reason = "decisive_route_condition" if cut else "budget_exhausted"
        for t in unavailable:
            c.execute("UPDATE rk_task SET status='skipped',reason=? WHERE id=?", (reason,t["id"]))
            _event(c,r["id"],"skipped",branch=b["id"],domain=t["domain"],reason=reason)
        unavailable_ids = {t["id"] for t in unavailable}
        pending = [t for t in pending if t["id"] not in unavailable_ids]
        by_domain = {t["domain"]:t for t in _tasks(c,r["id"],b["id"])}
    ready = []
    for t in pending:
        parent = [by_domain[d] for d in json.loads(t["deps"])]
        if any(p["status"] in ("failed","skipped","cancelled","dependency_blocked") for p in parent):
            c.execute("UPDATE rk_task SET status='dependency_blocked',reason='predecessor_unavailable' WHERE id=?",(t["id"],))
            _event(c,r["id"],"dependency_blocked",branch=b["id"],domain=t["domain"])
        elif all(p["status"] in ("accepted","reused") for p in parent) and t["cost"] <= budget["available"]:
            rank,reader,reason = _reader(b["policy"],t,packet,results)
            ready.append((rank,t,reader,reason))
    if ready:
        _,t,reader,reason = min(ready,key=lambda v:v[0])
        return t,reader,reason
    if not active and not c.execute("""SELECT 1 FROM rk_task WHERE run_id=? AND branch=?
                                  AND status='proposed' AND domain<>'audit' LIMIT 1""",(r["id"],b["id"])).fetchone():
        audit = by_domain["audit"]
        if audit["status"] == "proposed":
            if budget["available"] + budget["audit_reserve"] >= audit["cost"]:
                return audit,"ledger-auditor",{"rule":"protected_audit_unit"}
            c.execute("UPDATE rk_task SET status='failed',reason='audit_budget_exhausted' WHERE id=?", (audit["id"],))
            _event(c,r["id"],"audit_failed",branch=b["id"],reason="audit_budget_exhausted")
    return None


def _claim(c,r,owner):
    if _expired(c,r) or r["status"] == "paused" or acquisition.phase_pending(c,r["id"]):
        return None
    packet = json.loads(r["packet"])
    candidates = []
    for b in c.execute("SELECT * FROM rk_branch WHERE run_id=? ORDER BY id", (r["id"],)):
        choice = _branch_choice(c,r,b,packet)
        if choice:
            bgt = _budget(c,r,b["id"])
            candidates.append((bgt["spent"]+bgt["reserved"],b["id"],*choice))
    if not candidates:
        _maybe_finish(c,r)
        return None
    _,branch,t,reader,reason = min(candidates,key=lambda x:(x[0],x[1]))
    if t["attempts"] >= MAX_ATTEMPTS or _lineage_remaining(c,r) < t["cost"]:
        raise RuntimeError("Нарушение инварианта резервирования")
    token, aid = uid(), uid()
    started = now()
    expires = min(stamp(started)+dt.timedelta(seconds=LEASE_SECONDS),stamp(r["deadline"])).isoformat()
    c.execute("""UPDATE rk_task SET status='leased', attempts=attempts+1 WHERE id=?""",(t["id"],))
    c.execute("INSERT INTO rk_attempt VALUES(?,?,?,?,?,?,?,?,?,?,?)",
              (aid,t["id"],token,owner,"leased",started,expires,t["cost"],t["input_hash"],None,None))
    c.execute("UPDATE rk_run SET status='running' WHERE id=?", (r["id"],))
    _event(c,r["id"],"assigned",branch=branch,domain=t["domain"],task_id=t["id"],attempt=aid,
           reader=reader,scheduler=reason,owner=owner,expires=expires,reserved=t["cost"])
    return dict(run_id=r["id"],task_id=t["id"],domain=t["domain"],branch=branch,lease_token=token,
                expires=expires,input_hash=t["input_hash"],attempt_id=aid,owner=owner)


def claim_next(rid, owner):
    """Persist a bounded lease. Tokens remain internal to the worker."""
    _word(owner,"owner",100)
    with db(True) as c:
        return _claim(c,_get(c,rid),owner)


def _lease(c, rid, token):
    return c.execute("""SELECT a.*,t.run_id,t.branch,t.domain,t.attempts FROM rk_attempt a
                        JOIN rk_task t ON t.id=a.task WHERE t.run_id=? AND a.token=?""",(rid,token)).fetchone()


def _start(c,r,token):
    if _expired(c,r) or r["status"] == "paused":
        return False
    a = _lease(c,r["id"],token)
    if not a or a["state"] not in ("leased","running"):
        return False
    budget_accounting.check_pinned_charge(a)
    if a["state"] == "leased":
        c.execute("UPDATE rk_attempt SET state='running' WHERE id=?",(a["id"],))
        c.execute("UPDATE rk_task SET status='running' WHERE id=?",(a["task"],))
        _event(c,r["id"],"started",branch=a["branch"],domain=a["domain"],attempt=a["id"])
    return True


def start_work(rid, token):
    with db(True) as c:
        return _start(c,_get(c,rid),token)


def _artifact(c,r,task):
    budget_accounting.check_pinned_charge(task)
    domain = task["domain"]
    req = json.loads(r["request"])
    packet = json.loads(r["packet"])
    scope = req["scope"]
    if domain in DOMAINS:
        data = domain_input(domain,scope,packet)
        if fingerprint(data) != task["input_hash"]:
            raise RuntimeError("Входная версия задачи изменилась")
        return evaluate(domain,data)
    result = _outcomes(_tasks(c,r["id"],task["branch"]))
    if domain == "finite_benchmark":
        from run_benchmark import synthetic_results
        return synthetic_results()
    if domain == "support_case":
        return dict(argument="for_route", premises=[d for d,v in result.items() if v["state"] == "supported"],
                    conditional_economics=result.get("economics",{}).get("reason"), admission="argument_only")
    if domain == "challenge_case":
        return dict(argument="against_or_unresolved", verified_blockers=[d for d,v in result.items() if v["state"] == "blocked"],
                    missing_or_contested=[d for d,v in result.items() if v["state"] in ("unknown","disputed")],
                    admission="argument_only")
    if domain.startswith("reconcile."):
        d = domain.split(".",1)[1]
        evidence = result.get(d,{}).get("evidence_ids",[])
        return dict(domain=d, evidence_ids=evidence, resolution="requires_independent_expert", votes_used=False)
    if domain == "audit":
        domains = relevant_domains(scope["route"],req["deep"])
        graph = quality_check.verify(packet, result, domains, _tasks(c,r["id"],task["branch"]), scope=scope)
        return dict(context_graph=graph, checked_domains=sorted(result), unexecuted=graph["missing"],
                    dangling_refs=graph["dangling_refs"], manifest=r["manifest"], scope=scope,
                    passed=graph["integrity_valid"], integrity_valid=graph["integrity_valid"],
                    admission_ready=graph["admission_ready"], admission_blockers=graph["admission_blockers"],
                    admission=quality_check.VERSION)
    raise ValueError("Неизвестный тип задачи")


def execute_lease(rid, token):
    """A read-only worker computation over the frozen packet. No external API exists here."""
    with db() as c:
        c.execute("BEGIN")
        r = _get(c,rid)
        a = _lease(c,rid,token)
        if r["status"] == "paused" or not a or a["state"] != "running" or stamp(a["expires"]) <= stamp(now()):
            raise Conflict("Задача не имеет действующей рабочей аренды")
        t = c.execute("SELECT * FROM rk_task WHERE id=?", (a["task"],)).fetchone()
        return _artifact(c,r,t)


def _submit(c,r,token,artifact):
    expired_run = _expired(c,r)
    a = _lease(c,r["id"],token)
    signature = fingerprint(artifact)
    if a and a["state"] == "spent" and a["result_hash"] == signature:
        return {"accepted":True,"repeat":True}
    if expired_run or not a or a["state"] != "running":
        return {"accepted":False,"reason":"stale_lease"}
    if r["status"] == "paused":
        if a["result_hash"] and a["result_hash"] != signature:
            return {"accepted":False,"reason":"conflicting_submission"}
        if not a["result_hash"]:
            c.execute("UPDATE rk_attempt SET result_hash=? WHERE id=?",(signature,a["id"]))
            _event(c,r["id"],"submission_deferred",attempt=a["id"],branch=a["branch"],domain=a["domain"],
                   result_hash=signature)
        return {"accepted":False,"reason":"paused","deferred":True,"repeat":bool(a["result_hash"])}
    return _settle_local(c,r,a,signature)


def _settle_local(c,r,a,signature):
    """Recompute the candidate from frozen inputs before publishing or charging."""
    t = c.execute("SELECT * FROM rk_task WHERE id=?", (a["task"],)).fetchone()
    artifact = _artifact(c,r,t)
    _event(c,r["id"],"submitted",branch=a["branch"],domain=a["domain"],attempt=a["id"],result_hash=signature)
    if signature != fingerprint(artifact):
        c.execute("UPDATE rk_attempt SET state='interrupted',end_at=? WHERE id=?",(now(),a["id"]))
        next_state = "failed" if a["attempts"] >= MAX_ATTEMPTS else "proposed"
        c.execute("UPDATE rk_task SET status=?,reason='verification_failed' WHERE id=?",(next_state,a["task"]))
        _event(c,r["id"],"rejected",domain=a["domain"],branch=a["branch"],reason="deterministic_recalculation_disagrees",
               next_state=next_state,spent=a["cost"])
        _maybe_finish(c,r)
        return {"accepted":False,"reason":"verification_failed"}
    c.execute("UPDATE rk_attempt SET state='spent',end_at=?,result_hash=? WHERE id=?",(now(),signature,a["id"]))
    c.execute("UPDATE rk_task SET status='accepted',result=?,reason=NULL WHERE id=?",(dump(artifact),a["task"]))
    _event(c,r["id"],"accepted",branch=a["branch"],domain=a["domain"],task_id=a["task"],attempt=a["id"],
           result_hash=signature,spent=a["cost"],verification="deterministic_recalculation",
           knowledge_state=artifact.get("state"))
    pol = c.execute("SELECT policy FROM rk_branch WHERE run_id=? AND id=?",(r["id"],a["branch"])).fetchone()[0]
    if pol == "O" and artifact.get("state") == "disputed":
        d = a["domain"]
        _add_task(c,r["id"],a["branch"],"reconcile."+d,70,[d],fingerprint(["reconcile",signature]))
        _event(c,r["id"],"scoped_dispute_opened",branch=a["branch"],domain=d,evidence_ids=artifact["evidence_ids"])
    _maybe_finish(c,r)
    return {"accepted":True,"repeat":False}


def _resume(c,r):
    rid = r["id"]
    paused_at = c.execute("SELECT at FROM rk_event WHERE run_id=? AND kind='paused' ORDER BY seq DESC LIMIT 1",
                          (rid,)).fetchone()[0]
    pause_duration = max(dt.timedelta(), stamp(now()) - stamp(paused_at))
    attempts = c.execute("""SELECT a.token,a.id,a.expires,a.result_hash FROM rk_attempt a
                            JOIN rk_task t ON t.id=a.task WHERE t.run_id=? AND a.state IN ('leased','running')
                            ORDER BY t.branch,t.ordinal,t.id""",(rid,)).fetchall()
    c.execute("UPDATE rk_run SET status='queued' WHERE id=?",(rid,))
    _event(c,rid,"resumed",remaining=_lineage_remaining(c,r))
    for attempt in attempts:
        expires = min(stamp(attempt["expires"]) + pause_duration,stamp(r["deadline"]))
        c.execute("UPDATE rk_attempt SET expires=? WHERE id=?",(expires.isoformat(),attempt["id"]))
        if attempt["result_hash"]:
            _settle_local(c,_get(c,rid),_lease(c,rid,attempt["token"]),attempt["result_hash"])


def submit(rid, token, artifact):
    with db(True) as c:
        return _submit(c,_get(c,rid),token,artifact)


def _branch_result(c,r,b,req):
    tasks = _tasks(c,r["id"],b["id"])
    result = decision(req["scope"],_outcomes(tasks),relevant_domains(req["scope"]["route"],req["deep"]))
    result.update(policy=b["policy"], budget=_budget(c,r,b["id"]),
                  executed=[t["domain"] for t in tasks if t["status"] == "accepted"],
                  reused=[t["domain"] for t in tasks if t["status"] == "reused"],
                  skipped=[dict(domain=t["domain"],reason=t["reason"]) for t in tasks if t["status"] not in ("accepted","reused")])
    result["arguments"] = [json.loads(t["result"]) for t in tasks if t["domain"] in ("support_case","challenge_case") and t["result"]]
    result["audit"] = next((json.loads(t["result"]) for t in tasks if t["domain"]=="audit" and t["result"]),None)
    quality_check.apply_admission(result, result["audit"])
    result["decision_hash"] = fingerprint({k:result[k] for k in ("scope","disposition","stop_reason","admission_ready","blockers","unresolved","domain_results")})
    return result


def _finish(c,r,status):
    req = json.loads(r["request"])
    branches = {b["id"]:_branch_result(c,r,b,req) for b in c.execute("SELECT * FROM rk_branch WHERE run_id=? ORDER BY id",(r["id"],))}
    primary = branches.get("primary",branches.get("original",branches.get(req["policy"],next(iter(branches.values())))))
    result = dict(primary, source_mode=json.loads(r["packet"])["source_mode"], manifest=r["manifest"],
                  policy_version=POLICY_VERSION, study_outcomes_measured=False)
    result["acquisition"] = acquisition.view(c,r["id"])
    if len(branches) > 1:
        complete = all(not v["skipped"] and v["audit"] and v["audit"]["passed"] for v in branches.values())
        result["comparison"] = dict(branches=branches,equal_branch_caps=len({v["budget"]["cap"] for v in branches.values()})==1,
                                    same_frozen_inputs=True,all_domains_executed=bool(complete),
                                    matching_dispositions=len({v["disposition"] for v in branches.values()})==1,
                                    matching_decisions=len({v["decision_hash"] for v in branches.values()})==1,
                                    measured="local deterministic execution on this dossier", gold_labels=None)
    if req["mode"] == "BENCHMARK":
        bench = c.execute("SELECT result FROM rk_task WHERE run_id=? AND domain='finite_benchmark'",(r["id"],)).fetchone()
        result["finite_benchmark"] = json.loads(bench[0]) if bench and bench[0] else None
    if r["parent_id"]:
        old = json.loads(_get(c,r["parent_id"])["result"])
        previous = old["domain_results"]
        current = result["domain_results"]
        unchanged = [d for d in previous.keys() & current.keys() if previous[d] == current[d]]
        result["delta"] = dict(parent_id=r["parent_id"], previous_disposition=old["disposition"],
                               disposition_changed=result["disposition"] != old["disposition"],
                               changed=sorted((previous.keys()|current.keys())-set(unchanged)),unchanged=sorted(unchanged),
                               reused=primary["reused"],executed=primary["executed"])
    if req["mode"] == "MONITOR":
        packet = json.loads(r["packet"])
        prior_packet = json.loads(_get(c,r["parent_id"])["packet"]) if r["parent_id"] else {"sources":[]}
        before = {s["id"]:s["hash"] for s in prior_packet["sources"]}
        after = {s["id"]:s["hash"] for s in packet["sources"]}
        result["monitor"] = dict(baseline=r["parent_id"] is None,new_snapshot_ids=sorted(after.keys()-before.keys()),
                                 displaced_snapshot_ids=sorted(before.keys()-after.keys()),
                                 unchanged_snapshot_ids=sorted(k for k in before.keys() & after.keys() if before[k]==after[k]),
                                 coverage="stored_dossier_only",external_polling=False)
    if status != "completed":
        result["decision_stop_reason"] = result["stop_reason"]
        result["stop_reason"] = status
    c.execute("UPDATE rk_run SET status=?,result=? WHERE id=?", (status,dump(result),r["id"]))
    _event(c,r["id"],"settled",status=status,reason=result["stop_reason"],disposition=result["disposition"])


def _maybe_finish(c,r):
    if _get(c,r["id"])["status"] in TERMINAL or acquisition.phase_pending(c,r["id"]):
        return
    pending = c.execute("""SELECT 1 FROM rk_task WHERE run_id=? AND status IN ('leased','running','proposed') LIMIT 1""",(r["id"],)).fetchone()
    if pending:
        return
    tasks = _tasks(c,r["id"])
    state = "failed" if any(t["status"] == "failed" for t in tasks) else "completed"
    if state == "completed" and any(t["reason"] == "budget_exhausted" for t in tasks):
        state = "budget_exhausted"
    _finish(c,r,state)


def _public_task(t):
    domain = t["domain"]
    question = QUESTIONS.get(domain)
    if domain.startswith("reconcile."):
        question = "Разрешить расхождение по вопросу: " + QUESTIONS.get(domain.split(".",1)[1],"")
    return dict(id=t["id"],branch=t["branch"],domain=domain,status=t["status"],attempts=t["attempts"],
                cost=t["cost"],input_hash=t["input_hash"],dependencies=json.loads(t["deps"]),
                question=question or domain, required_artifact="audited_route_obligation" if domain in DOMAINS else domain,
                acceptance_policy=VERSION,reused_from=t["reused_from"],reason=t["reason"],
                result=json.loads(t["result"]) if t["result"] else None)


def _events(c,rid,after=0,limit=500):
    return [dict(seq=e["seq"],at=e["at"],kind=e["kind"],detail=json.loads(e["detail"])) for e in c.execute(
        "SELECT * FROM rk_event WHERE run_id=? AND seq>? ORDER BY seq LIMIT ?",(rid,after,limit))]


def events(rid, after=0, limit=500):
    _int(after,"after",0,2**62)
    _int(limit,"limit",1,1000)
    with db() as c:
        _get(c,rid)
        return _events(c,rid,after,limit)


def _status(c,rid):
    r = _get(c,rid)
    req,packet = json.loads(r["request"]),json.loads(r["packet"])
    result = json.loads(r["result"]) if r["result"] else None
    tasks = [_public_task(t) for t in _tasks(c,rid)]
    indexed = {(t["branch"],t["domain"]):t["id"] for t in tasks}
    for t in tasks:
        t["dependency_domains"] = t["dependencies"]
        t["dependencies"] = [indexed[(t["branch"],d)] for d in t["dependency_domains"]]
    budget = _budget(c,r)
    remote=acquisition.view(c,rid)
    budget.update(external_requests=remote["requests"],http_spent=remote["spent"],http_reserved=remote["reserved"],http_cap=remote["cap"])
    remaining = _lineage_remaining(c,r)
    allocated = c.execute("SELECT COALESCE(SUM(cap),0) FROM rk_branch WHERE run_id=?",(rid,)).fetchone()[0]
    budget.update(equal_split_remainder=r["cap"]-allocated, lineage_cap=r["root_cap"],lineage_remaining_including_audit=remaining,
                  max_attempts_per_task=MAX_ATTEMPTS,max_epochs=MAX_EPOCHS,deadline=r["deadline"])
    if not tasks and remote["status"] in acquisition.OPEN:
        budget["audit_reserve"] = min(len(_branches(req)) * budget_accounting.maximum_local_charge("audit"),
                                      budget["cap"])
        budget["available"] = budget["cap"]-budget["audit_reserve"]
    log = _events(c,rid)
    state = dict(G=dict(scope=req["scope"],question=req["question"],cutoff=req["cutoff"]),
                 Q=[{k:t[k] for k in ("id","branch","domain","status","dependencies","question")} for t in tasks],
                 K=dict(manifest=r["manifest"],source_mode=packet["source_mode"],sources=packet["sources"],
                        records=packet["records"],knowledge=packet.get("knowledge",[]),expert_context=packet.get("reviews",[])),
                 Theta=packet.get("assumptions") or {"status":"unknown","reason":"no_explicit_scenario"},
                 A=dict(route=req["scope"]["route"],possible=["request_expert","defer_route","defer_route_under_scenario","defer_pending_expert","shortlist_for_review"],
                        disposition=result["disposition"] if result else None,release="expert_required"),
                 B=budget,P=dict(policy=req["policy"],version=POLICY_VERSION,admission_version=VERSION,
                                 source_access=packet["access"],tools=["local_archive_reader","deterministic_calculator","local_audit"],
                                 model=None,acquisition=remote["mode"],external_calls_allowed=remote["mode"]=="public_registry"),
                 L=dict(first_seq=log[0]["seq"] if log else 0,last_seq=c.execute(
                     "SELECT COALESCE(MAX(seq),0) FROM rk_event WHERE run_id=?",(rid,)).fetchone()[0],append_only=True))
    return dict(id=rid,run_id=rid,status=r["status"],version=r["version"],created=r["created"],updated=r["updated"],
                mode=req["mode"],policy=req["policy"],asset_id=req["scope"]["asset_id"],request=req,
                epoch=r["epoch"],parent_id=r["parent_id"],lineage_id=r["lineage"],state=state,
                tasks=tasks,events=log,result=result,budget=budget,acquisition=remote)


def status(rid):
    init()
    with db() as c:
        c.execute("BEGIN")
        return _status(c,rid)


def list_runs(limit=50):
    init()
    _int(limit,"limit",1,200)
    with db() as c:
        records = []
        for r in c.execute("SELECT id,status,created,updated,request,epoch,parent_id,version FROM rk_run ORDER BY created DESC LIMIT ?",(limit,)):
            req = json.loads(r["request"])
            records.append(dict(id=r["id"],status=r["status"],created=r["created"],updated=r["updated"],
                                version=r["version"],asset_id=req["scope"]["asset_id"],mode=req["mode"],policy=req["policy"],
                                epoch=r["epoch"],parent_id=r["parent_id"]))
        return records


def _command(rid,action,request_id,expected_version,steps=1):
    if request_id is not None:
        _word(request_id,"request_id",160)
    if expected_version is not None:
        _int(expected_version,"expected_version",0,2**62)
    signature = fingerprint([action,steps,expected_version])
    with db(True) as c:
        r = _get(c,rid)
        if request_id:
            old = c.execute("SELECT * FROM rk_command WHERE run_id=? AND key=?",(rid,request_id)).fetchone()
            if old:
                if old["signature"] != signature:
                    raise Conflict("Ключ повтора привязан к другой команде")
                # Return the current view; the receipt proves this command was
                # already applied and records its resulting event/version cursor.
                return _status(c,rid)
        if expected_version is not None and r["version"] != expected_version:
            raise Conflict("Запуск изменился; обновите версию")
        if not _expired(c,r):
            if action == "advance":
                for _ in range(steps):
                    r = _get(c,rid)
                    lease = _claim(c,r,"local-worker")
                    if not lease:
                        break
                    if not _start(c,_get(c,rid),lease["lease_token"]):
                        break
                    task = c.execute("SELECT * FROM rk_task WHERE id=?",(lease["task_id"],)).fetchone()
                    outcome = _artifact(c,r,task)
                    _submit(c,_get(c,rid),lease["lease_token"],outcome)
            elif action == "cancel":
                _close_open(c,r,"cancelled")
            elif action == "pause" and r["status"] != "paused":
                c.execute("UPDATE rk_run SET status='paused' WHERE id=?",(rid,))
                _event(c,rid,"paused",reserved=_budget(c,r)["reserved"])
            elif action == "resume" and r["status"] == "paused":
                _resume(c,r)
        if request_id:
            version = _get(c,rid)["version"]
            c.execute("INSERT INTO rk_command VALUES(?,?,?,?)",(rid,request_id,signature,dump({"version":version})))
        return _status(c,rid)


def advance(rid, steps=1, request_id=None, expected_version=None):
    _int(steps,"steps",1,100)
    if request_id is not None:
        _word(request_id,"request_id",160)
    if expected_version is not None:
        _int(expected_version,"expected_version",0,2**62)
    remote=acquisition.handle(rid,steps,request_id,expected_version)
    return remote if remote is not None else _command(rid,"advance",request_id,expected_version,steps)


def pause(rid, request_id=None, expected_version=None):
    return _command(rid,"pause",request_id,expected_version)


def resume(rid, request_id=None, expected_version=None):
    return _command(rid,"resume",request_id,expected_version)


def cancel(rid, request_id=None, expected_version=None):
    return _command(rid,"cancel",request_id,expected_version)


def work_once(max_runs=12):
    """Advance opted-in runs by one unit and close expired deadlines on all runs."""
    init()
    _int(max_runs,"max_runs",1,100)
    with db() as c:
        ids = [r[0] for r in c.execute("""SELECT r.id FROM rk_run r LEFT JOIN rk_acquire a ON a.run_id=r.id
                           WHERE (r.status IN ('queued','running') AND json_extract(r.request,'$.auto_advance')=1
                           AND (a.state IS NULL OR a.state<>'retry_wait' OR a.next_at<=?)
                           AND (a.state IS NULL OR a.state<>'dispatching' OR NOT EXISTS
                               (SELECT 1 FROM rk_http h WHERE h.run_id=r.id AND h.state='dispatching' AND h.expires>?)))
                           OR (r.status IN ('queued','running','paused') AND r.deadline<=?)
                           ORDER BY r.updated LIMIT ?""",(now(),now(),now(),max_runs))]
    outcomes = []
    for rid in ids:
        try:
            state = advance(rid)["status"]
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                raise
            state = "retry_after_contention"
        except (ValueError,TypeError,KeyError,RuntimeError) as exc:
            with db(True) as c:
                r = _get(c,rid)
                if r["status"] not in TERMINAL:
                    _event(c,rid,"worker_error",error_type=type(exc).__name__)
                    _close_open(c,r,"failed")
                state = _get(c,rid)["status"]
        outcomes.append(dict(id=rid,status=state))
    return outcomes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pharma Radar local research worker")
    parser.add_argument("--run-id",help="Run to advance")
    parser.add_argument("--steps",type=int,default=1)
    parser.add_argument("--worker",action="store_true",help="Continuously advance opted-in local runs")
    args = parser.parse_args()
    if args.worker:
        import time
        while True:
            work_once()
            time.sleep(2)
    elif args.run_id:
        value = advance(args.run_id,args.steps)
        print(dump({"id":value["id"],"status":value["status"],"budget":value["budget"]}))
    else:
        print(dump(work_once()))
