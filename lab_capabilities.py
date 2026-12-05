"""Bound execution of the legacy 55 scientific operators.

This is a numerical tool bridge, not an evidence-admission or model-inference
engine. All supplied numerical tables are conditional scenarios; only two
automatic adapters are enabled, from the exact evaluated commercial case.
No model can turn a synthetic example or unverified assumption into a fact.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import date
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import math
import re

import decision_lab
import lab_method_guides

VERSION = "lab-capabilities/1"
REQUEST = "lab-bound-request/1"
MAX_BYTES = 524288
MAX_REQUESTS = 16
AUTO = {"COM-01", "COM-04"}
PREFIX_OWNERS = {
    "CD": "clinical_pharmacology", "UMN": "medical_need",
    "PP": "portfolio_strategy", "FC": "competition",
    "CMC": "manufacturing", "REG": "regulatory", "COM": "health_economics",
}
M_OWNERS = {
    **{f"M{i:02}": "biostatistics" for i in (1, 2, 3, 4, 5, 6, 8, 14)},
    **{f"M{i:02}": "probabilistic_modeling" for i in (7, 9, 10, 12, 13, 15)},
    "M11": "clinical_pharmacology",
    **{f"M{i:02}": "portfolio_strategy" for i in (16, 17, 18, 19, 20)},
}
# Domains are controller obligations, not names of independent trained models.
OWNER_DOMAINS = {
    "clinical_pharmacology": ("clinical", "safety", "protocol"),
    "medical_need": ("need", "market"),
    "portfolio_strategy": ("economics", "market", "strategy"),
    "competition": ("competition", "ru_alternatives", "market"),
    "manufacturing": ("production",),
    "regulatory": ("regulatory", "rights"),
    "health_economics": ("economics", "economic_calculation", "market", "funding"),
    "biostatistics": ("clinical", "safety", "safety_calculation"),
    "probabilistic_modeling": ("clinical", "economics", "forecast"),
}
# Override broad prefix ownership for operators with different evidence needs.
OVERRIDES = {"CD-05": "clinical_pharmacology", "PP-04": "health_economics",
             "FC-03": "regulatory", "FC-04": "competition",
             "COM-02": "health_economics", "M11": "clinical_pharmacology"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _exact(value, required, optional=()):
    if not isinstance(value, dict) or set(value) - set(required) - set(optional) or set(required) - set(value):
        raise ValueError("Missing or unsupported fields in the bound contract")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


@lru_cache(maxsize=1)
def _manifest():
    root = Path(__file__).parent
    return {f: hashlib.sha256((root / f).read_bytes()).hexdigest()
            for f in ("lab_capabilities.py", "lab_method_guides.py", "lab_obligations.py",
                      "decision_lab.py", "bounded_outcomes.py",
                      "commercial_intelligence.py", "commercial_bridge.py")}


def _owner(key):
    return OVERRIDES.get(key) or M_OWNERS.get(key) or PREFIX_OWNERS[key.split("-")[0]]


@lru_cache(maxsize=1)
def _catalog():
    rows = []
    for key, method in sorted(decision_lab.METHODS.items()):
        owner = _owner(key)
        # Input/output schemas already implemented by the lab. Do not copy
        # fixture numbers into the catalog that an agent sees.
        meta = decision_lab._meta(key, method)
        rows.append(dict(method_id=key, tool="lab."+key.lower().replace("-", "_"),
                         owner=owner, allowed_domains=lab_method_guides.guide(key)["allowed_domains"],
                         status=method["status"], execution="bound_request",
                         automatic_adapter=key in AUTO, input_schema=meta.get("input_schema", meta["inputs"]),
                         output_schema=meta["response_schema"], formula=method["formula"],
                         output_units=deepcopy(method["output_fields"]), applicability=method["scope"],
                         required_inputs=list(method["example"]), guide=lab_method_guides.guide(key), scenario_only=True,
                         changes_strategy_scores=False))
    return rows


def catalog():
    return dict(schema=VERSION, request_schema=REQUEST, methods=deepcopy(_catalog()),
                method_manifest=deepcopy(_manifest()), max_requests=MAX_REQUESTS)


def binding(card):
    scope = card.get("research_scope") or {}
    day = ((card.get("evidence") or {}).get("as_of") or (scope.get("query") or {}).get("end")
           or (card.get("economics") or {}).get("as_of"))
    if not isinstance(card.get("key"), str) or not card["key"]:
        raise ValueError("A concrete dossier asset is required")
    if not isinstance(day, str):
        raise ValueError("An explicit dossier cutoff is required")
    date.fromisoformat(day)
    return dict(asset=card["key"], as_of=day, scope_sha256=digest({
        "name": card.get("name"), "research_scope": scope,
        "conditions": card.get("conditions"), "ncts": card.get("ncts"),
        "focus": (card.get("evidence") or {}).get("focus"),
        "roles": card.get("roles")}))


def _basis(value):
    # Explicit human/analyst assumptions are allowed for numerical exploration.
    # This never proves that the owner is a particular person or that an
    # assumption is observed. Agent tools cannot construct these packets.
    _exact(value, {"status", "owner", "reason"})
    if value["status"] != "assumption" or any(
            not isinstance(value[k], str) or not 1 <= len(value[k].strip()) <= 2000
            for k in ("owner", "reason")):
        raise ValueError("Explicit conditional assumptions with owner and reason are required")
    return deepcopy(value)


def make_request(card, method_id, inputs, basis):
    return dict(schema=REQUEST, binding=binding(card), method_id=method_id,
                inputs=deepcopy(inputs), basis=deepcopy(basis))


def _execute(method_id, inputs, bind, basis, provenance):
    if method_id not in decision_lab.METHODS or not isinstance(inputs, dict):
        raise ValueError("Known method and explicit input object required")
    input_hash = digest(inputs)
    raw = decision_lab.execute(method_id, inputs)
    # The lab handles numerical shape checks and abstention. Never permit its
    # no-input fixture shortcut at this boundary.
    if raw.get("input_basis") == "synthetic_fixture":
        raise ValueError("Implicit synthetic examples are forbidden")
    return dict(schema=VERSION, method_id=method_id, binding=deepcopy(bind),
                owner=_owner(method_id), status=raw["status"], invoked=True,
                inputs=deepcopy(inputs), input_basis=deepcopy(basis),
                provenance=deepcopy(provenance), input_sha256=input_hash,
                result=raw, result_sha256=digest(raw),
                methods_sha256=digest(_manifest()), evidence_class="conditional_computation",
                strategy_scores_changed=False, implementation_allowed=False)


def execute_request(card, request):
    """Pure scoped execution of any of the 55 registered methods."""
    try:
        _exact(request, {"schema", "binding", "method_id", "inputs", "basis"})
        if len(json.dumps(request, ensure_ascii=False, allow_nan=False).encode()) > MAX_BYTES:
            raise ValueError("Bound request exceeds byte limit")
        bind = binding(card)
        if request["schema"] != REQUEST or request["binding"] != bind:
            raise ValueError("Dossier scope or request schema mismatch")
        if not isinstance(request["method_id"], str):
            raise ValueError("Method ID must be a string")
        basis = _basis(request["basis"])
        return _execute(request["method_id"], request["inputs"], bind, basis,
                        {"kind": "explicit_assumptions", "packet_sha256": digest(request)})
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError) as exc:
        return dict(schema=VERSION, method_id=request.get("method_id") if isinstance(request, dict) else None,
                    status="blocked", invoked=False, reason=str(exc), result=None,
                    strategy_scores_changed=False, implementation_allowed=False)


def automatic_inputs(card, case, report):
    """Plan automatic inputs after commercial.evaluate_case, using the SAME case.
    Only finite, complete and semantically matching rows qualify.
    """
    import commercial_bridge
    import commercial_intelligence as ci
    bind = binding(card)
    commercial_bridge._bound(case, card)
    if report.get("schema") != ci.RESULT_SCHEMA or report.get("case_hash") != ci.canonical_hash(case):
        raise ValueError("Commercial calculation does not match the evaluated input case")
    if report.get("scope") != case["scope"]:
        raise ValueError("Commercial result scope mismatch")
    outputs = {}
    basis = {"status": "assumption", "owner": "commercial_model",
             "reason": "Reproducible calculation from the exact conditional commercial case; not a validated sales forecast."}
    base = {"kind": "commercial_model_output", "case_sha256": report["case_hash"],
            "commercial_result_sha256": digest(report)}
    annual = report.get("annual") or []
    if (annual and all(row.get("months") == 12 and _number(row.get("revenue_rub"))
                       and row["revenue_rub"] >= 0 for row in annual)
            and [r["year"] for r in annual] == list(range(annual[0]["year"], annual[0]["year"]+len(annual)))):
        inputs = {"sales": [r["revenue_rub"] for r in annual]}
        outputs["COM-01"] = dict(inputs=inputs, basis=basis, provenance=
                                     dict(base, paths=["annual[*].revenue_rub"], unit="RUB/year",
                                          year_basis=[r["year"] for r in annual]))
    rows = report.get("monthly") or []
    upfront = (report.get("finance") or {}).get("upfront_rub")
    if (rows and len(rows) <= 127 and _number(upfront) and upfront >= 0
            and all(_number(r.get("cashflow_rub")) for r in rows)
            and [r["month"] for r in rows] == list(range(1, len(rows)+1))):
        inputs = {"flows": [-upfront]+[r["cashflow_rub"] for r in rows], "uniform": False}
        outputs["COM-04"] = dict(inputs=inputs, basis=basis, provenance=
                                     dict(base, paths=["finance.upfront_rub", "monthly[*].cashflow_rub"],
                                          unit="month", interpretation="first crossing; commercial sustained payback remains separate"))
    if outputs:
        # The caller's commercial report may not substitute a number while
        # retaining the correct case hash. Replay just when ready to derive
        # a calculation; blank scaffolds need no extra economic computation.
        replay = ci.evaluate_case(case)
        if "COM-01" in outputs and replay.get("annual") != annual:
            raise ValueError("Annual commercial inputs differ from replay")
        if "COM-04" in outputs and (replay.get("monthly") != rows or
                (replay.get("finance") or {}).get("upfront_rub") != upfront):
            raise ValueError("Monthly commercial inputs differ from replay")
    return outputs


def automatic(card, case, report):
    bind = binding(card)
    return {key: _execute(key, row["inputs"], bind, row["basis"], row["provenance"])
            for key, row in automatic_inputs(card, case, report).items()}


def attach(card, case, report, requests=None):
    """Build a compact per-dossier inventory and actual execution receipts."""
    bind = binding(card)
    from lab_obligations import build_plan, run_plan, audit_plan
    plan = build_plan(card, case, report, requests=requests)
    execution = run_plan(card, deepcopy(plan))
    obligations = audit_plan(card, plan, execution)
    by_method = {}
    for task in obligations["tasks"]:
        key = task["method_id"]
        if isinstance(key, str) and key in decision_lab.METHODS:
            by_method.setdefault(key, []).append(task)
    statuses = []
    for key, method in sorted(decision_lab.METHODS.items()):
        tasks = by_method.get(key, [])
        fulfilled = sum(t["status"] == "executed_conditional" for t in tasks)
        if not tasks:
            state, reason = "not_selected", "No current calculation obligation; applicability not established."
        elif fulfilled == len(tasks):
            state, reason = "executed", None
        elif fulfilled:
            state, reason = "partial", "At least one distinct calculation obligation is still open."
        else:
            state = next((v for v in ("invalid_receipt", "not_executed", "abstained", "blocked", "needs_inputs")
                          if any(t["status"] == v for t in tasks)), "needs_inputs")
            reason = next((t["reason"] for t in tasks if t["reason"]), "Unfulfilled obligation")
        statuses.append(dict(method_id=key, owner=_owner(key), status=state,
                             runs=sum(r.get("method_id")==key and r.get("invoked") is True for r in execution),
                             required_count=len(tasks), fulfilled_count=fulfilled,
                             open_count=len(tasks)-fulfilled, reason=reason,
                             required_inputs=list(method["example"])))
    return dict(schema=VERSION, binding=bind, methods_sha256=digest(_manifest()),
                inventory=statuses, executions=execution,
                counts=dict(Counter(r["status"] for r in statuses)),
                registered_count=len(statuses), actual_invocations=sum(r["invoked"] for r in execution),
                obligations=obligations, scientific_validation=False, strategy_scores_changed=False, implementation_allowed=False)


def compare_route_cases(card, grid, *, probabilities, aspiration):
    """Construct payoff matrix from actually evaluated commercial cases, not scores.
    Same world order, currency/price/tax/time basis; explicitly supplied cases.
    Blocked/unresolved routes are kept visible but excluded from admissible selection.
    Scenario selection is conditional, never implementation authorization.
    """
    import commercial_bridge as cb
    import commercial_intelligence as ci
    if not isinstance(grid, dict) or not 2 <= len(grid) <= 8:
        raise ValueError("2..8 explicitly modelled commercial routes")
    if not _number(aspiration):
        raise ValueError("Explicit monetary aspiration is required")
    actions = sorted(grid)
    worlds = None
    basis = None
    payoffs, available, receipts = {}, {}, {}
    for action in actions:
        cases = grid[action]
        if not isinstance(cases, dict) or not 1 <= len(cases) <= 8:
            raise ValueError("1..8 common named states per route")
        if worlds is None:
            worlds = sorted(cases)
        if sorted(cases) != worlds:
            raise ValueError("Worlds must align across all routes")
        payoffs[action], receipts[action] = [], []
        for world in worlds:
            case = cases[world]
            cb._bound(case, card)
            model = case.get("model") or {}
            current = tuple(model.get(k) for k in ("start_month","horizon_months","currency","price_basis","tax_basis","decision_metric"))
            if current[-1] != "npv":
                raise ValueError("This matrix uses NPV only; do not mix it with rNPV")
            if basis is None:
                basis = current
            if basis != current or model.get("route") != action:
                raise ValueError("Incompatible route identity or monetary/time basis")
            result = ci.evaluate_case(case)
            n = result["finance"]["npv_rub"]
            payoffs[action].append(n)
            receipts[action].append(dict(world=world, case_hash=result["case_hash"], npv_rub=n,
                gate_status=result["route_screen"]["status"], blocked=result["route_screen"]["blocked"],
                unresolved=result["route_screen"]["unresolved"]))
        if all(_number(n) for n in payoffs[action]) and all(r["gate_status"] in ("documented", "conditional") for r in receipts[action]):
            available[action] = payoffs[action]
    context = card.get("context") or {}
    triage = card.get("triage") or {}
    if context.get("stopped") or context.get("comparator") or triage.get("bucket") in ("hold", "resolve", "combo") or triage.get("action_code") == "verify_protocol_status":
        available = {}
    # Probability assignment by name prevents a sorted-world permutation from
    # silently assigning a probability to the wrong state.
    if probabilities is not None:
        if (not isinstance(probabilities, dict) or set(probabilities) != set(worlds)
                or any(not _number(v) or not 0 <= v <= 1 for v in probabilities.values())
                or not math.isclose(sum(probabilities.values()),1,rel_tol=0,abs_tol=1e-10)):
            raise ValueError("World probabilities must be a named distribution summing to one, or null")
        probabilities = [probabilities[w] for w in worlds]
    outputs = []
    if available:
        assumptions = {"status": "assumption", "owner": "commercial_scenario_grid",
                       "reason": "Same-state NPV scenarios; supplied probabilities and aspiration are assumptions."}
        provenance = {"kind": "evaluated_route_cases", "grid_sha256": digest(grid), "world_order": worlds,
                      "unit": "RUB", "cases": receipts}
        for method, inputs in (("M16", {"utilities": available, "probabilities": probabilities}),
                               ("M19", {"utilities": available, "aspiration": aspiration})):
            outputs.append(_execute(method, inputs, binding(card), assumptions, provenance))
    return dict(schema=VERSION, binding=binding(card), world_order=worlds, unit="RUB",
                payoffs=payoffs, receipts=receipts, eligible_conditional_routes=list(available),
                calculations=outputs, implementation_allowed=False,
                interpretation="Conditional monetary decision only; no inferred competitor probabilities or validated market forecasts.")


def register_lab_tools(registry, card, packets):
    """Actual Orchestra ToolRegistry adapter for prebound approved packets.

    Only tools with explicit validly bound packets are advertised. Model chooses
    a packet ID, never fabricates new numeric arguments/assumptions. Numerical
    outputs are context, not derived admitted evidence. This does not start an
    agent run or write any state. Use registry=... on Orchestra construction.
    """
    from pharma_orchestra.tools import ToolSpec
    from pharma_orchestra.contracts import obj, string, ContractError
    if not isinstance(packets, dict) or len(packets) > MAX_REQUESTS:
        raise ValueError("Bound packet map must contain at most 16 entries")
    frozen_card = deepcopy(card)
    bind = binding(frozen_card)
    grouped = {}
    for packet_id, packet in packets.items():
        if not isinstance(packet_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", packet_id):
            raise ValueError("Invalid bound packet ID")
        _exact(packet, {"schema", "binding", "method_id", "inputs", "basis"})
        if packet["schema"] != REQUEST or packet["binding"] != bind or packet["method_id"] not in decision_lab.METHODS:
            raise ValueError("Invalid or foreign packet")
        _basis(packet["basis"])
        if not isinstance(packet["inputs"], dict):
            raise ValueError("Explicit input object required")
        grouped.setdefault(packet["method_id"], {})[packet_id] = deepcopy(packet)
    for key, options in grouped.items():
        tool = "lab."+key.lower().replace("-", "_")
        owner = _owner(key)
        def handler(args, ctx, options=options, domains=tuple(lab_method_guides.guide(key)["allowed_domains"])):
            request = ctx.state["request"]
            candidate = request.get("candidate") or {}
            scope = request.get("scope") or {}
            if candidate.get("name") != frozen_card.get("name") or scope.get("as_of") != bind["as_of"]:
                raise ContractError("Orchestra candidate/cutoff differs from the packet")
            # Scope hash is pinned when the integrating caller constructs the run.
            if scope.get("lab_binding") != bind:
                raise ContractError("Orchestra run is not bound to this dossier scope")
            domain = (ctx.state.get("pending") or {}).get("domain")
            if domain not in domains:
                raise ContractError("Lab method does not belong to this research domain")
            packet = options.get(args["request_id"])
            if packet is None:
                raise ContractError("Unregistered input packet")
            output = execute_request(frozen_card, packet)
            return dict(status="ok" if output["status"] in ("calculated", "documentary") else "unavailable",
                        sources=[], data=output, gaps=["Conditional calculation only; does not close an evidence obligation."],
                        network_requests=0)
        guide = lab_method_guides.guide(key)
        registry.register(ToolSpec(tool, guide["question"]+" "+guide["applicability"]+
            " Prohibited: "+guide["prohibited_inference"]+
            " | Owner: "+owner+" | Conditional prebound packets only: "+", ".join(options),
            obj(request_id=string(80, enum=options)), handler, version=VERSION))
    return registry


def render_html(runtime):
    """Report what was actually executed without presenting scenarios as facts."""
    from html import escape
    if not isinstance(runtime, dict) or runtime.get("schema") != VERSION:
        return ""
    def e(v):
        return escape(str(v))
    out = ["<details><summary>Научная лаборатория · ", e(runtime.get("registered_count",0)),
           " методов · вызовов ",e(runtime.get("actual_invocations",0)),"</summary>",
           "<p>Расчёты условны и не заменяют клиническую или инвестиционную экспертизу. ",
           "Неисполненные методы не означают, что значение показателя равно нулю.</p>"]
    obligations = runtime.get("obligations") or {}
    if obligations:
        out.extend(["<p>Обязательных вычислительных задач: ",e(obligations.get("required_count")),
                    "; выполнено условных расчётов: ",e(obligations.get("fulfilled_count")),
                    "; открыто: ",e(obligations.get("open_count")),
                    ". Выполнение расчёта не означает научного подтверждения.</p>"])
        for task in obligations.get("research_tasks",[]):
            out.extend(["<p><b>",e(task.get("method_id")),"</b> · ",e(task.get("question")),
                        " · ",e(task.get("reason")),"</p>"])
    for row in runtime.get("executions",[]):
        out.extend(["<p><b>",e(row.get("method_id")),"</b> · ",e(row.get("status")),
                    " · ",e((row.get("result") or {}).get("result") or row.get("reason") or
                             (row.get("result") or {}).get("reason") or "Нет результата"),"</p>"])
    out.append("<table><tr><th>Метод</th><th>Владелец</th><th>Статус</th><th>Условия</th></tr>")
    for row in runtime.get("inventory",[]):
        out.extend(["<tr><td>",e(row["method_id"]),"</td><td>",e(row["owner"]),
                    "</td><td>",e(row["status"]),"</td><td>",e(row.get("reason") or "См. квитанцию расчёта"),"</td></tr>"])
    out.append("</table></details>")
    return "".join(out)
