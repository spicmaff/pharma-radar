"""Final scientific/strategic projection for an already assembled dossier.

No new medical effects, success probabilities, prices or utility weights are
invented here. All numeric work delegates to the existing guarded contracts.
The function returns a copy and deliberately does not rebuild research traces.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from html import escape

import science_runtime as runtime

VERSION = "unified-decision/1"


def _source_identity(claim):
    source = claim.get("source") or {}
    value = claim.get("value") or {}
    return {"study": claim.get("study"), "population": claim.get("population"),
            "scope": claim.get("scope"), "kind": claim.get("kind"),
            "source": {k: source.get(k) for k in ("url", "version", "date", "public_by", "locator",
                                               "source_sha256", "normalized_sha256")},
            "endpoint": value.get("endpoint") or value.get("title"),
            "timeframe": value.get("timeframe"),
            "analysis_set": value.get("analysis_set"),
            "arms": {k: value.get(k) for k in ("arm", "arm_id", "candidate_arm", "other_arm",
                                             "group_id", "outcome_id", "table_path")}}


def observation_inventory(card, clinical_valid=False):
    """Deduplicate provenance views, not studies by title, class or treatment.

    origin_claim_id can connect the additive clinical representation to its
    original evidence. Its source, population and core observation must match.
    Legacy quantitative outputs are linked views; they never add observations.
    """
    base = [c for c in (card.get("evidence") or {}).get("claims", []) if isinstance(c, dict)]
    extra = [c for c in (card.get("clinical_intelligence") or {}).get("claims", [])
             if isinstance(c, dict)] if clinical_valid else []
    by_id = {c.get("id"): c for c in base if c.get("id")}
    groups, aliases, conflicts = {}, {}, []
    for view, claims in (("dossier_evidence", base), ("clinical_intelligence", extra)):
        for position, claim in enumerate(claims):
            cid = claim.get("id") or view + ":" + str(position)
            source = claim.get("source") or {}
            identity = _source_identity(claim)
            origin = claim.get("origin_claim_id")
            origin_row = by_id.get(origin)
            original = None
            if origin_row is not None:
                # The clinical projection may add events/total/endpoint metadata,
                # but must preserve every original observed field.
                original = {k: origin_row.get(k) for k in ("kind", "study", "population", "scope", "source")}
                current = {k: claim.get(k) for k in original}
                old_value, new_value = origin_row.get("value") or {}, claim.get("value") or {}
                preserved = all(new_value.get(k) == v or k == "benefit" and new_value.get(k) is None
                                for k, v in old_value.items())
                if original == current and preserved:
                    key = aliases.get(origin, "observation:" + runtime.digest(_source_identity(origin_row)))
                else:
                    conflicts.append({"claim_id": cid, "origin_claim_id": origin,
                                      "reason": "origin_provenance_or_value_mismatch"})
                    key = "unresolved:" + runtime.digest([view, position, cid, claim])
            elif (claim.get("study") and claim.get("population") and source.get("locator")
                  and source.get("version")
                  and (source.get("source_sha256") or source.get("normalized_sha256"))):
                key = "observation:" + runtime.digest(identity)
            else:
                # Sparse claims from different collections cannot silently merge.
                key = "unresolved:" + runtime.digest([view, position, cid, claim])
            row = groups.setdefault(key, {"id": key, "identity": identity, "claim_ids": [],
                                         "views": [], "values": [], "independence_established": False})
            if cid not in row["claim_ids"]:
                row["claim_ids"].append(cid)
            if view not in row["views"]:
                row["views"].append(view)
            value_hash = runtime.digest(claim.get("value"))
            if not any(v["sha256"] == value_hash for v in row["values"]):
                row["values"].append({"sha256": value_hash, "view": view})
            aliases[cid] = key
    linked_views = []
    quant = ((card.get("quantitative_analysis") or {}).get("clinical") or {})
    for kind in ("risks", "differences", "reported_effects"):
        for row in quant.get(kind, []):
            refs = row.get("claim_ids") or [row.get("claim_id") or row.get("id")]
            mapped = list(dict.fromkeys(aliases[i] for i in refs if i in aliases))
            linked_views.append({"view": "quantitative_analysis." + kind, "claim_ids": refs,
                                 "observation_ids": mapped, "adds_independent_evidence": False,
                                 "unit": row.get("unit"),
                                 "status": "linked" if mapped else "unresolved_lineage"})
    return {"schema": "scientific-observation-inventory/1", "observations": list(groups.values()),
            "unique_observations": len(groups),
            "source_studies": sorted({str(c.get("study")) for c in base + extra if c.get("study")}),
            "study_independence_assessed": False, "quantitative_views": linked_views,
            "provenance_conflicts": conflicts,
            "design_scenarios": [{"status": "conditional_design", "study": x.get("study"),
                                  "counted_as_observation": False}
                                 for x in quant.get("design_scenarios", [])],
            "note": "Unique source observations are not independent studies or validated benefit."}


def _clinical_hold(card):
    triage, context = card.get("triage") or {}, card.get("context") or {}
    reasons = []
    for key in ("stopped", "comparator"):
        if context.get(key):
            reasons.append("clinical." + key)
    if triage.get("bucket") in {"hold", "resolve", "combo"}:
        reasons.append("clinical.triage_" + triage["bucket"])
    if triage.get("action_code") == "verify_protocol_status":
        reasons.append("clinical.protocol_status_unverified")
    return reasons


def _identity_review(card):
    normal = card.get("normalization")
    normal = normal if isinstance(normal, dict) else {}
    resolved = normal.get("identity_status") == "resolved" and bool(normal.get("canonical_id"))
    bound = bool(normal.get("manifest") and normal.get("bundle_sha256") and normal.get("resolution_ids"))
    gate = None if resolved and bound else "normalization.canonical_identity_unresolved"
    return {"status": normal.get("identity_status", "not_provided"),
            "canonical_id": normal.get("canonical_id"), "source_binding_supplied": bound,
            "decision_gate": gate, "identity_context": deepcopy(normal.get("identity_context")),
            "effect_transfer_allowed": False,
            "bundle_sha256": normal.get("bundle_sha256"),
            "resolution_ids": deepcopy(normal.get("resolution_ids") or []),
            "scope": "Catalog concept resolution does not establish product CMC, form equivalence or effect transport"}


def _routes(card, clinical_valid, commercial_replayed):
    from commercial_intelligence import ROUTES
    report = card.get("commercial") or {}
    inputs, screen = report.get("inputs") or {}, report.get("route_screen") or {}
    selected = screen.get("route")
    holds = _clinical_hold(card)
    result = []
    for name, gates in ROUTES.items():
        blocked, unresolved, conditional = list(holds), [], []
        records = []
        if not clinical_valid:
            unresolved.append("clinical.valid_source_contract")
        identity = _identity_review(card)
        if identity["decision_gate"]:
            unresolved.append(identity["decision_gate"])
        if not commercial_replayed:
            unresolved.append("commercial.reproducible_case")
        if not runtime.market_scope(card)["evaluation_allowed"]:
            unresolved.append("commercial.requested_market_inputs")
        for gate in gates:
            datum = inputs.get("gates." + gate) or {}
            value, status = datum.get("value"), datum.get("status", "unknown")
            records.append({"id": gate, "status": status, "value": value,
                            "source_ids": datum.get("source_ids", []), "reason": datum.get("reason"),
                            "origin_case_route": selected})
            if value is False:
                blocked.append("gate." + gate)
            elif value is not True or status in {"unknown", "disputed"}:
                unresolved.append("gate." + gate)
            elif status != "observed":
                conditional.append("gate." + gate)
        finance = report.get("finance") or {}
        economic_constraints = []
        if name != selected:
            unresolved.append("commercial.own_route_case_required")
        else:
            if finance.get("decision_value_rub") is None:
                unresolved.extend(finance.get("missing") or ["commercial.cashflow_inputs"])
            elif finance["decision_value_rub"] < 0:
                economic_constraints.append("negative_conditional_" + str(finance.get("decision_metric", "npv")))
            elif finance["decision_value_rub"] == 0:
                # Match the evaluator's nonpositive boundary without renaming negative reasons.
                economic_constraints.append("zero_conditional_" + str(finance.get("decision_metric", "npv")))
            if finance.get("risk_adjusted_dissent"):
                economic_constraints.append("risk_adjusted_dissent")
            for key in ("population",):
                unresolved.extend((report.get(key) or {}).get("missing") or [])
            if screen.get("status") == "blocked" and not blocked:
                blocked.append("commercial.capacity_or_funding_shortfall")
        status = ("blocked" if blocked else "unresolved" if unresolved
                  else "redesign_scenario" if economic_constraints
                  else "conditional_review" if conditional else "review_required")
        result.append({"route": name, "status": status, "blocked": sorted(set(blocked)),
                       "unresolved": sorted(set(unresolved)), "conditional": sorted(set(conditional)),
                       "gates": records, "scenario_constraints": economic_constraints,
                       "evaluated_cashflow": name == selected,
                       "decision_value_rub": finance.get("decision_value_rub") if name == selected else None,
                       "implementation_allowed": False})
    return result


def _research_tasks(card, clinical_valid, routes):
    tasks = []
    identity = _identity_review(card)
    if identity["decision_gate"]:
        tasks.append({"id": "normalization:identity", "domain": "normalization",
                      "missing_input": "canonical_identity", "question": "Подтвердить идентичность препарата и границы переносимости между исходными записями.",
                      "target_sources": ["dated registry product records", "regulatory product documentation"],
                      "acceptance": "Explicit exact identifiers or source-backed alias evidence preserving form, components, manufacturer and cell generation.",
                      "source_task": {"normalization": deepcopy(card.get("normalization"))},
                      "acquisition_cost_rub": None, "expected_information_value_rub": None,
                      "monetary_priority_established": False})
    market = runtime.market_scope(card)
    if not market["evaluation_allowed"]:
        tasks.append({"id": "commercial:requested_market", "domain": "market_scope",
                      "missing_input": "requested_market_inputs",
                      "question": "Собрать проверяемые цены, популяцию, правовые и производственные условия запрошенного рынка.",
                      "requested_markets": market["requested_markets"],
                      "target_sources": ["market-specific regulators", "market-specific reimbursement and procurement"],
                      "acceptance": "Explicit country-specific case; no substitution of Russian prices, law or demand.",
                      "acquisition_cost_rub": None, "expected_information_value_rub": None,
                      "monetary_priority_established": False})
    contract = card.get("clinical_intelligence") or {}
    if clinical_valid:
        for t in (contract.get("criterion_research") or {}).get("tasks", []):
            tasks.append({"id": t["id"], "domain": t.get("criterion"), "missing_input": t.get("missing_input"),
                          "question": t.get("endpoint"), "target_sources": t.get("target_sources", []),
                          "acceptance": t.get("acceptance"), "source_task": deepcopy(t),
                          "acquisition_cost_rub": None, "expected_information_value_rub": None,
                          "monetary_priority_established": False})
    for i, t in enumerate((card.get("commercial") or {}).get("information_requests", [])):
        tasks.append({"id": "commercial:" + str(t.get("topic") or i), "domain": t.get("topic"),
                      "question": t.get("request"), "owner": t.get("owner"),
                      "acquisition_cost_rub": t.get("acquisition_cost_rub"),
                      "expected_information_value_rub": None,
                      "monetary_priority_established": False})
    blocked_domains = {reason.split(".")[-1] for r in routes for reason in r["blocked"]}
    for task in tasks:
        task["priority_basis"] = ("blocking_condition" if task.get("missing_input") in blocked_domains
                                  else "unresolved_evidence")
        task["candidate_id"] = card.get("key")
        task["as_of"] = runtime.request_binding(card)["as_of"]
        task["automatic_external_action"] = False
    return tasks


def _availability(card, executions):
    used = {e["tool"] for e in executions}
    kinds = {c.get("kind") for c in (card.get("clinical_intelligence") or {}).get("claims", [])}
    rows = []
    for spec in runtime.tool_catalog()["tools"]:
        tool = spec["tool"]
        if tool in used:
            continue
        if tool.startswith("clinical."):
            applicable = bool(kinds & set(spec["accepted_claim_kinds"]))
            reason = ("Explicit compatible claim selection and method assumptions are required"
                      if applicable else "Required tagged clinical inputs are absent")
        else:
            applicable = False
            reason = "No explicit scope-bound numerical inputs supplied; no values inferred"
        rows.append(runtime.event(tool, "blocked" if applicable else "inapplicable",
                                  outcome="not_run", reason=reason))
    return rows


def _project(card, validation, commercial_replayed, responses, inventory):
    clinical_valid = validation.get("valid") is True
    routes = _routes(card, clinical_valid, commercial_replayed)
    report = card.get("commercial") or {}
    finance = report.get("finance") or {}
    calculations = (card.get("clinical_intelligence") or {}).get("calculations", []) if clinical_valid else []
    info = [r for r in responses if r.get("ok") and r.get("tool") == "commercial.information_value"]
    voi = {"status": "not_identifiable", "evpi_rub": None, "evsi_rub": None, "enbs_rub": None,
           "reason": "Need scoped payoffs, joint states, signal model and explicit information cost"}
    if info:
        latest = info[-1]
        r = latest["result"]
        # The unit is retained; only a RUB present-value request can fill RUB fields.
        rub = r.get("payoff_unit") == "RUB present value"
        voi = {"status": "conditional_supplied_model", "payoff_unit": r.get("payoff_unit"),
               "evpi_rub": r.get("evpi") if rub else None,
               "evsi_rub": r.get("evsi") if rub else None,
               "enbs_rub": r.get("enbs") if rub else None,
               "result_sha256": latest["receipt"].get("result_sha256"),
               "validated_monetary_priority": False,
               "reason": "Calculated only under the explicitly supplied state and signal assumptions"}
    physical_courses = []
    for response in responses:
        if response.get("tool") != "commercial.course_consumption" or not response.get("ok"):
            continue
        result = response["result"]
        if result.get("status") != "conditional":
            continue
        fields = ("administrations", "dose_mg_per_administration", "administered_mg",
                  "supplied_mg", "discarded_mg", "physical_units", "pack_unit", "packs",
                  "dose_rounding", "pack_rounding", "source_ref", "cost_rub")
        physical_courses.append(dict(
            {field: result.get(field) for field in fields},
            input_basis=deepcopy(response.get("input_basis")),
            result_sha256=response["receipt"]["result_sha256"],
            scope=result["scope"], status=result["status"]))
    selected = (report.get("route_screen") or {}).get("route")
    selected_row = next((r for r in routes if r["route"] == selected), None)
    if _clinical_hold(card):
        action, text = "resolve_clinical_blocker", "Сначала разрешить клиническое ограничение или привязку продукта к когорте."
    elif not clinical_valid:
        action, text = "repair_evidence_contract", "Восстановить проверяемый научный контракт и источники для этой когорты."
    elif _identity_review(card)["decision_gate"]:
        action, text = "resolve_product_identity", "Подтвердить идентичность препарата и форму продукта по исходным записям; расчёты отдельного протокола сохраняются."
    elif not selected_row or selected_row["status"] in {"blocked", "unresolved"}:
        action, text = "collect_decision_inputs", "Собрать недостающие клинические, правовые, производственные и экономические входы выбранного маршрута."
    elif selected_row["status"] == "redesign_scenario":
        action, text = "redesign_scenario", "Пересмотреть условия сценария: расчётная экономика или риски не поддерживают текущий маршрут."
    else:
        action, text = "review_conditional_strategy", "Передать проверяемые результаты и явные допущения на предметную оценку стратегии."
    return {"schema": VERSION, "binding": runtime.request_binding(card), "routes": routes,
            "recommendation": {"action_code": action, "text": text, "implementation_allowed": False},
            "identity": _identity_review(card),
            "market_scope": runtime.market_scope(card),
            "clinical": {"contract_valid": clinical_valid, "validation_errors": validation.get("errors", []),
                         "contract_hash": (card.get("clinical_intelligence") or {}).get("contract_hash"),
                         "calculated": sum(c.get("status") == "calculated" for c in calculations),
                         "abstained": sum(c.get("status") == "abstained" for c in calculations),
                         "benefit_established_by_arithmetic": False},
            "economics": {"case_hash": report.get("case_hash"), "case_replayed": commercial_replayed,
                          "status": report.get("status", "missing"),
                          "physical_courses": physical_courses,
                          "npv_rub": finance.get("npv_rub"), "rnpv": finance.get("rnpv"),
                          "source_backed_inputs": report.get("source_backed_inputs", False)},
            "uncertainty": {
                "clinical": "Intervals describe estimands under method assumptions; bias/transport need review",
                "economic": "Scenario inputs and joint distributions are supplied, not empirically inferred",
                "legal": "Territory, claim scope and licensing require dated product-specific review",
                "manufacturing": "Product-specific CMC, rights and free capacity remain separate gates",
                "observation_conflicts": inventory["provenance_conflicts"]},
            "forecast": {"status": "not_validated", "validated": False,
                         "historical_evaluations": sum(r.get("ok") and r.get("tool") == "commercial.forecast_backtest" for r in responses),
                         "required": ["dated historical vintages", "independent temporal validation",
                                      "calibration", "comparable product-channel-region data"],
                         "success_probability": None},
            "value_of_information": voi, "research_tasks": _research_tasks(card, clinical_valid, routes),
            "observation_inventory_sha256": runtime.digest(inventory),
            "scores_generated": False, "implementation_allowed": False}


def _apply_policy(card, unified):
    policy = deepcopy(card.get("policy") or {})
    routes = {r["route"]: r for r in unified["routes"]}
    excluded = {name for name, r in routes.items() if r["status"] in {"blocked", "unresolved", "redesign_scenario"}}
    leader = policy.get("leader")
    if leader in excluded:
        policy["leader"] = None
        policy.setdefault("disagreement", {})["robust"] = False
        if policy.get("text") and policy["text"] != unified["recommendation"]["text"]:
            policy.setdefault("prior_text", policy["text"])
        policy["text"] = unified["recommendation"]["text"]
    policy["eligible_routes"] = [r for r in policy.get("eligible_routes", []) if r not in excluded]
    for row in policy.get("scenarios", []):
        if row.get("id") in excluded:
            row["robust"] = False
            if isinstance(row.get("admission"), dict):
                row["admission"]["ready_for_review"] = False
    policy["unified_constraints"] = {"schema": VERSION, "excluded_routes": sorted(excluded),
                                     "decision_sha256": runtime.digest(unified)}
    policy.setdefault("implementation", {})["allowed"] = False
    card["policy"] = policy
    card.setdefault("triage", {})["unified_next_step"] = unified["recommendation"]["text"]


def finalize_card(card, studies=None):
    """Finalize a NEW assembled dossier, preserving an already rebuilt contract.

    With studies=None no clinical attach occurs. Explicit study snapshots are
    accepted only when no clinical contract exists; they cannot overwrite a
    contract produced by adaptive archive recovery. No database or trace writes.
    """
    if not isinstance(card, dict):
        raise ValueError("A dossier object is required")
    out = deepcopy(card)
    binding = runtime.request_binding(out)
    executions = []
    lab_executions = []
    if not isinstance(out.get("clinical_intelligence"), dict) and studies is not None:
        if not isinstance(studies, dict):
            raise ValueError("Explicit normalized studies must be an object")
        import clinical_intelligence
        clinical_intelligence.attach(out, studies)
        executions.append(runtime.event("clinical.attach", "invoked", outcome="assembled",
                                        input_hash=runtime.digest(studies),
                                        result_hash=(out["clinical_intelligence"] or {}).get("contract_hash")))
    validation, cached = runtime.verify_clinical(out)
    validation_input = {
        "schema": "clinical-validation-input/1",
        "binding": runtime.request_binding(out),
        "clinical_contract": out.get("clinical_intelligence"),
        "dossier_claims": (out.get("evidence") or {}).get("claims"),
        "clinical_rows": out.get("clinical"),
        "cohort_status": (out.get("research_scope") or {}).get("cohort_status"),
    }
    executions.append(runtime.event("clinical.validate_contract", "cached" if cached else
                                    "invoked" if validation.get("recomputed") else "blocked",
                                    outcome="accepted" if validation["valid"] else "rejected",
                                    reason="; ".join(validation.get("errors", [])) or None,
                                    input_schema=validation_input["schema"],
                                    execution_stage="contract_validation_replay",
                                    cache_scope="validation_only",
                                    input_hash=runtime.digest(validation_input),
                                    result_hash=runtime.digest(validation)))
    if validation["valid"]:
        for calc in out["clinical_intelligence"].get("calculations", []):
            executions.append(runtime.event("clinical." + calc["operation"],
                                            "cached" if cached else "invoked",
                                            outcome=calc["status"], reason="contract_replay",
                                            execution_stage="contract_validation_replay",
                                            cache_scope="validation_only",
                                            input_hash=runtime.digest(calc["input_claim_ids"]),
                                            result_hash=runtime.digest(calc["result"])))
    from commercial_bridge import attach, load_case, scope_for_card, apply_to_policy
    report = out.get("commercial")
    prior_runtime = out.get("science_runtime") or {}
    case = deepcopy(prior_runtime.get("commercial_input"))
    commercial_replayed = False
    commercial_problem = None
    rejected_commercial = None
    try:
        market = runtime.market_scope(out)
        if not market["evaluation_allowed"]:
            raise ValueError(market["reason"])
        if case is None and not report:
            case, origin = load_case(out)
        else:
            origin = "retained_input_snapshot"
        if case is not None:
            out = attach(out, case)
            lab_executions.extend(deepcopy((out.get("lab_runtime") or {}).get("executions", [])))
            out["commercial"]["origin"] = origin
            commercial_replayed = True
            executions.append(runtime.event("commercial.evaluate", "invoked",
                                            **runtime.commercial_receipt_fields(out["commercial"]),
                                            input_hash=runtime.digest(case),
                                            result_hash=runtime.digest(out["commercial"])))
        elif report:
            expected = scope_for_card(out)
            if report.get("schema") != "commercial-dossier/1" or report.get("scope") != expected:
                raise ValueError("Retained commercial report belongs to another scope")
            out["policy"] = apply_to_policy(out.get("policy") or {}, report)
            executions.append(runtime.event("commercial.evaluate", "retained", outcome="not_replayed",
                                            reason="Original commercial input case is absent; saved report retained without claiming replay"))
    except (ValueError, TypeError, KeyError, OSError) as exc:
        commercial_problem = str(exc)
        executions.append(runtime.event("commercial.evaluate", "blocked", outcome="rejected", reason=str(exc)))
        # Retain the source object for diagnosis, but do not use it as this scope's report.
        if report:
            rejected_commercial = report
        out.pop("commercial", None)
    out, responses = runtime.execute_requests(out)
    for response in responses:
        executions.append(response["receipt"])
    request_rows = out.get("science_requests", [])
    request_rows = request_rows if isinstance(request_rows, list) else []
    for request, response in zip(request_rows, responses):
        if response.get("ok") and response.get("tool") == "commercial.evaluate":
            case = deepcopy(request["inputs"]["case"])
            out = attach(out, case)
            lab_executions.extend(deepcopy((out.get("lab_runtime") or {}).get("executions", [])))
            commercial_replayed = True
    validation, _ = runtime.verify_clinical(out)
    inventory = observation_inventory(out, validation["valid"])
    unified = _project(out, validation, commercial_replayed, responses, inventory)
    if commercial_problem:
        unified["economics"]["validation_error"] = commercial_problem
    out["observation_inventory"] = inventory
    out["unified_decision"] = unified
    out["scientific_tool_results"] = [
        {k: ({"calculation": v["calculation"], "contract_hash": v["contract"]["contract_hash"]}
             if k == "result" and r.get("ok") and str(r.get("tool", "")).startswith("clinical.") else v)
         for k, v in r.items()} for r in responses]
    out["science_runtime"] = {"schema": runtime.VERSION, "binding": binding,
                              "methods": runtime.method_manifest(), "executions": executions,
                              "availability": _availability(out, executions),
                              "commercial_input": case,
                              "rejected_commercial_snapshot": rejected_commercial,
                              "model_calls": 0, "external_requests": 0,
                              "execution_count": sum(e["invoked"] for e in executions),
                              "cache_hits": sum(e["status"] == "cached" for e in executions)}
    _apply_policy(out, unified)
    from agent_research import finalize_card as finalize_agents
    from agent_observer import current_events
    return finalize_agents(out, runtime_receipts=executions,
                           lab_receipts=lab_executions, pipeline_receipts=current_events())


def render_html(unified):
    """Small optional export section; no new interactive screen."""
    if not isinstance(unified, dict) or unified.get("schema") != VERSION:
        return ""
    def e(value):
        return escape(str(value if value is not None else "не установлено"))
    out = ["<section><h3>Единое исследовательское решение</h3>",
           "<p>" + e(unified.get("recommendation", {}).get("text")) + "</p>",
           "<table><thead><tr><th>Маршрут</th><th>Состояние</th><th>Ограничения</th></tr></thead><tbody>"]
    for row in unified.get("routes", []):
        reasons = row.get("blocked", []) + row.get("unresolved", []) + row.get("scenario_constraints", [])
        out.append("<tr><td>" + e(row.get("route")) + "</td><td>" + e(row.get("status"))
                   + "</td><td>" + e("; ".join(reasons)) + "</td></tr>")
    out.extend(["</tbody></table>",
                "<p>Прогноз: " + e(unified.get("forecast", {}).get("status"))
                + ". Дополнительные исследования: " + e(len(unified.get("research_tasks", []))) + ".</p>",
                "<p>Расчёты и сценарии не являются разрешением реализации.</p></section>"])
    return "".join(out)
