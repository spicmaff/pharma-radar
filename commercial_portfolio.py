"""Connect commercial dossiers to exact portfolio optimization; no I/O or defaults.

Only explicitly supplied budget/resource requests enter the constraint system.
Economic observations, assumptions and unresolved facts retain their statuses.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from decimal import Decimal
import math

import commercial_intelligence as ci
from commercial_methods import exact_portfolio

SCHEMA = "commercial-portfolio/1"
BASIS_KEYS = ("start_month", "horizon_months", "currency", "price_basis", "tax_basis")


def _number(value, name):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or not 0 <= value <= 1e15):
        raise ValueError(name + ": explicit finite nonnegative number required")
    return value


def _names(values, name):
    if (not isinstance(values, list)
            or any(not isinstance(x, str) or not x.strip() for x in values)
            or len(values) != len(set(values))):
        raise ValueError(name + ": unique nonempty strings required")
    return values


def _receipt_projection(value):
    """Preserve rejected nonfinite inputs in the receipt without serializing NaN."""
    if isinstance(value, Mapping):
        return {"mapping": [[_receipt_projection(k), _receipt_projection(v)]
                            for k, v in sorted(value.items(), key=lambda p: (type(p[0]).__name__, repr(p[0])))]}
    if isinstance(value, (list, tuple)):
        return {"sequence": [_receipt_projection(x) for x in value]}
    if type(value) is float and not math.isfinite(value):
        return {"invalid_float": repr(value)}
    if value is None or type(value) in (str, int, float, bool):
        return value
    return {"unsupported_type": type(value).__name__}


def _reason(code, text, paths=None):
    value = {"code": code, "text": text}
    if paths:
        value["paths"] = list(paths)
    return value


def _conditional_inputs(report):
    """Use the calculation's own dependency ledger, not unrelated data fields."""
    paths = report.get("used_input_paths")
    if not isinstance(paths, list):
        return []
    return sorted(p for p in paths
                  if report.get("inputs", {}).get(p, {}).get("status") != "observed")


def portfolio_from_cases(entries, budget, capacities, *, objective,
                         allow_conditional=False):
    """Evaluate every case, exclude blockers, then call exact_portfolio once.

    entries = [{
      'id': str, 'case': commercial-case/1,
      'budget_cost_rub': number, 'resources': {resource_name: number},
      'requires': [entry ids], 'exclusive_groups': [str],
      'patient_group_ids': [str],  # shared patients across candidates/cohorts
    }, ...]
    objective is explicitly 'npv' or 'rnpv'. Default admission permits only
    source-backed material inputs and documented true gates; it grants no launch.
    allow_conditional admits labelled assumptions, never unknown/false blockers.
    Same RU candidate+cohort alternatives are always mutually exclusive.
    """
    if not isinstance(entries, (list, tuple)):
        raise ValueError("entries must be a sequence")
    if objective not in ("npv", "rnpv"):
        raise ValueError("objective must be explicitly npv or rnpv")
    if type(allow_conditional) is not bool:
        raise ValueError("allow_conditional must be boolean")
    budget = _number(budget, "budget RUB")
    if not isinstance(capacities, Mapping):
        raise ValueError("explicit named capacities mapping required")
    for name in capacities:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("resource names must be nonempty strings")
    caps = {name: _number(value, "capacity "+name) for name, value in capacities.items()}
    submitted, ids = [], set()
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("each entry must be a mapping")
        key = entry.get("id")
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError("unique nonempty portfolio id required")
        ids.add(key)
        requires = _names(entry.get("requires", []), "requires")
        groups = _names(entry.get("exclusive_groups", []), "exclusive_groups")
        patient_groups = _names(entry.get("patient_group_ids", []), "patient_group_ids")
        submitted.append((key, entry, requires, groups, patient_groups))
    for key, entry, requires, _, _ in submitted:
        if key in requires or not set(requires) <= ids:
            raise ValueError("unknown or self prerequisite: "+key)
    dependencies = {key: set(req) for key, _, req, _, _ in submitted}
    complete = set()
    def visit(key, ancestors):
        if key in ancestors:
            raise ValueError("cyclic project prerequisites")
        if key not in complete:
            for dep in dependencies[key]:
                visit(dep, ancestors | {key})
            complete.add(key)
    for key in ids:
        visit(key, set())

    reviews, engine_items, reports = {}, {}, {}
    for key, entry, requires, groups, patient_groups in submitted:
        reasons = []
        review = {"id": key, "admitted": False, "exclusion_reasons": reasons,
                  "requires": list(requires), "patient_group_ids": list(patient_groups)}
        reviews[key] = review
        if entry.get("budget_cost_rub") is None:
            reasons.append(_reason("missing_budget_cost",
                                   "Full resource-period budget request is unknown; upfront is not substituted."))
            cost = None
        else:
            try:
                cost = _number(entry["budget_cost_rub"], "budget_cost_rub")
            except ValueError as exc:
                cost = None
                reasons.append(_reason("invalid_budget_cost", str(exc)))
        use = entry.get("resources")
        if not isinstance(use, Mapping):
            reasons.append(_reason("missing_resource_request",
                                   "An explicit resources mapping is required, including {} for none."))
            use = None
        elif not set(use) <= set(caps):
            reasons.append(_reason("undefined_resource",
                                   "Every resource request needs a declared capacity."))
            use = None
        else:
            try:
                use = {k: _number(v, "resource "+k) for k, v in use.items()}
            except ValueError as exc:
                use = None
                reasons.append(_reason("invalid_resource_request", str(exc)))
        try:
            evaluated_case = deepcopy(entry.get("case"))
            original_metric = (evaluated_case.get("model") or {}).get("decision_metric") if isinstance(evaluated_case, dict) else None
            if isinstance(evaluated_case, dict) and isinstance(evaluated_case.get("model"), dict):
                evaluated_case["model"]["decision_metric"] = objective
            report = ci.evaluate_case(evaluated_case)
        except ValueError as exc:
            reasons.append(_reason("invalid_case", str(exc)))
            continue
        reports[key] = report
        scope, route = report["scope"], report["route_screen"]
        npv = report["finance"]["npv_rub"]
        risk = report["finance"]["rnpv"]
        value = npv if objective == "npv" else risk.get("rnpv_rub")
        review.update({
            "case_hash": report["case_hash"], "scope": deepcopy(scope),
            "route": route["route"], "objective": objective, "value_rub": value,
            "npv_rub": npv, "rnpv_rub": risk.get("rnpv_rub"),
            "case_recommendation": deepcopy(report["recommendation"]),
            "case_decision_metric": original_metric,
            "evaluation_decision_metric": objective,
            "decision_metric_override": {"from": original_metric, "to": objective,
                                         "basis": "explicit_portfolio_objective; recalculated_on_copy"}
                                        if original_metric != objective else None,
            "risk_adjusted_dissent": deepcopy(report["finance"].get("risk_adjusted_dissent")),
            "objective_differs_from_case_metric": objective != original_metric,
            "source_backed_inputs": report["source_backed_inputs"],
            "conditional_input_paths": _conditional_inputs(report),
            "forecast_status": report["forecast_status"],
            "budget_cost_rub": cost, "resources": deepcopy(use),
        })
        if npv is None or not math.isfinite(npv):
            reasons.append(_reason("unknown_npv",
                                   "No complete operating NPV for this case.",
                                   report["finance"].get("missing", [])))
        if value is None or not math.isfinite(value):
            reasons.append(_reason("unknown_objective",
                                   "Selected "+objective+" is unknown; the other metric is not substituted."))
        for gate, record in route["gates"].items():
            if record["value"] is not True:
                reasons.append(_reason("route_gate_"+("false" if record["value"] is False else "unknown"),
                                       record["label"], ["gates."+gate]))
        # Clinical acceptability is required for portfolio admission even if a
        # service-only route's local cashflow contract omits this gate.
        clinical = report["inputs"].get("gates.clinical_benefit_risk", {})
        if clinical.get("value") is not True and "clinical_benefit_risk" not in route["gates"]:
            reasons.append(_reason("clinical_gate_unknown_or_false",
                                   "Clinical benefit-risk is unresolved for the candidate cohort.",
                                   ["gates.clinical_benefit_risk"]))
        if report["recommendation"]["action_code"] in ("clinical_hold", "clinical_scope_hold"):
            reasons.append(_reason("clinical_hold", report["recommendation"]["text"]))
        shortfalls = {name: report["finance"].get(name)
                      for name in ("supply_shortfall_units", "funding_shortfall_units")}
        if any(value is not None and value > 1e-8 for value in shortfalls.values()):
            reasons.append(_reason("delivery_shortfall",
                                   "Existing courses cannot be fully supplied/funded; revise the case first."))
        assumed_gates = ["gates."+gate for gate, record in route["gates"].items()
                         if record["value"] is True and record["status"] != "observed"]
        if (clinical.get("value") is True and clinical.get("status") != "observed"
                and "gates.clinical_benefit_risk" not in assumed_gates):
            assumed_gates.append("gates.clinical_benefit_risk")
        if not allow_conditional:
            if assumed_gates:
                reasons.append(_reason("assumed_gates_not_admitted",
                                       "Default mode requires documented true gates.", assumed_gates))
            if report["source_backed_inputs"] is not True:
                reasons.append(_reason("conditional_financial_inputs_not_admitted",
                                       "Default mode requires source-backed material flow and finance inputs.",
                                       review["conditional_input_paths"]))
            if objective == "rnpv":
                risk_paths = sorted(p for p, r in report["inputs"].items()
                                    if p.startswith("risk_paths.") and r["status"] != "observed")
                if risk_paths:
                    reasons.append(_reason("conditional_risk_inputs_not_admitted",
                                           "Default mode requires source-backed risk probabilities and cashflows.",
                                           risk_paths))
        automatic_group = "candidate_cohort:" + ci.canonical_hash({
            k: scope[k] for k in ("candidate_id", "cohort_id", "territory")})
        all_groups = sorted(set(
            ["declared:"+g for g in groups] + ["patient_pool:"+g for g in patient_groups]
            + [automatic_group]))
        review["exclusive_groups"] = all_groups
        review["gate_assumptions"] = assumed_gates
        if not reasons:
            engine_items[key] = {
                "id": key, "cost": cost, "resources": use, "value": value,
                "requires": list(requires), "exclusive_groups": all_groups, "eligible": True}
            review["admitted"] = True

    # Exclusion propagates through mandatory dependencies before optimization.
    changed = True
    while changed:
        changed = False
        for key in list(engine_items):
            missing = sorted(set(engine_items[key]["requires"])-set(engine_items))
            if missing:
                reviews[key]["exclusion_reasons"].append(_reason(
                    "excluded_prerequisite", "Required project is not admitted.", missing))
                reviews[key]["admitted"] = False
                del engine_items[key]
                changed = True

    frames = {tuple(reports[key]["model"][k] for k in BASIS_KEYS)
              + (reports[key]["scope"]["as_of"],) for key in engine_items}
    if len(frames) > 1:
        raise ValueError("All admitted cases need common valuation month, horizon, RUB price/tax basis and as_of")
    receipt_inputs = {
        "objective": objective, "allow_conditional": allow_conditional,
        "budget": budget, "capacities": caps,
        "entries": [{"id": key, "case": entry.get("case"),
                     "budget_cost_rub": entry.get("budget_cost_rub"),
                     "resources": entry.get("resources"), "requires": req,
                     "exclusive_groups": groups, "patient_group_ids": pools}
                    for key, entry, req, groups, pools in sorted(submitted)],
    }
    output = {
        "schema": SCHEMA, "objective": objective, "status": "conditional",
        "admission_mode": "allow_explicit_assumptions" if allow_conditional else "source_backed_inputs_only",
        "allow_conditional": allow_conditional, "implementation_allowed": False,
        "forecast_status": "not_validated", "currency": "RUB",
        "budget_cost_basis": "explicit_submitted_requests_not_inferred_from_upfront",
        "budget": budget, "capacities": caps, "case_count": len(entries),
        "admitted_count": len(engine_items),
        "cases": [reviews[key] for key in sorted(reviews)],
        "excluded": [reviews[key] for key in sorted(reviews) if not reviews[key]["admitted"]],
        "input_sha256": ci.canonical_hash(_receipt_projection(receipt_inputs)),
        "valuation_frame": dict(zip(BASIS_KEYS+("as_of",), next(iter(frames)))) if frames else None,
        "limitations": [
            "Optimality is mathematical and conditional on submitted values, scope, gates and constraints.",
            "No regulatory, patent, manufacturing or investment permission is granted.",
            "Budget requests cover an explicitly agreed period; liquidity by month is not inferred.",
            "Known same-candidate/cohort alternatives and declared shared patient pools are exclusive.",
            "Other patient overlap is not inferred; disclose all shared pools before relying on additivity.",
            "Expected NPV/rNPV is additive; shared shocks, cannibalisation and risk diversification are not estimated.",
            "Different routes/formulations require independent cases; no cashflow is copied automatically.",
        ],
    }
    if len(engine_items) > 18:
        output.update(status="exact_solver_limit_exceeded", optimization=None,
                      active_constraints=None,
                      next_step="More than 18 admissible cases; no truncation or arbitrary shortlist was performed.")
        return output
    solution = exact_portfolio([engine_items[k] for k in sorted(engine_items)],
                               budget, caps, payoff_unit="RUB present value",
                               budget_unit="RUB explicit requested budget")
    selected = solution["optimal"]["selected"]
    chosen = [engine_items[k] for k in selected]
    budget_slack = Decimal(str(budget))-sum(
        (Decimal(str(x["cost"])) for x in chosen), Decimal(0))
    resource_slack = {r: Decimal(str(caps[r]))-sum(
        (Decimal(str(x["resources"].get(r, 0))) for x in chosen), Decimal(0)) for r in caps}
    chosen_groups = {g for x in chosen for g in x["exclusive_groups"]}
    alternatives = {
        g: sorted(k for k, x in engine_items.items()
                  if k not in selected and g in x["exclusive_groups"])
        for g in sorted(chosen_groups)}
    output.update({
        "optimization": solution,
        "active_constraints": {
            "budget_binding": budget_slack == 0, "budget_slack_rub": float(budget_slack),
            "capacity_binding": sorted(r for r, slack in resource_slack.items() if slack == 0),
            "capacity_slack": {r: float(v) for r, v in resource_slack.items()},
            "exclusive_alternatives": {g: v for g, v in alternatives.items() if v},
            "selected_prerequisites": {k: engine_items[k]["requires"] for k in selected
                                       if engine_items[k]["requires"]},
        },
        "selected_case_hashes": {k: reviews[k]["case_hash"] for k in selected},
    })
    if not engine_items:
        output["status"] = "no_admissible_cases"
    return output
