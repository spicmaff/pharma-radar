"""Specialist obligations, bound execution and a non-narrative dossier ledger.

Specialists are domain workflows, not a claim that twelve independent LLMs ran.
Only executor observations count as calls. A successful calculator does not
close a scientific question. This module has no network, database or job loop.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
from html import escape
from pathlib import Path
import json
import math
import re
import time

import science_runtime as science

VERSION = "agent-research-ledger/1"
PLAN = "agent-research-plan/1"
REQUEST = "agent-tool-request/1"
RESULT = "agent-tool-result/1"
AUDIT = "agent-domain-audit/1"
MAX_BYTES = 524288

# These are questions, not optimistic capability claims or completion flags.
QUESTIONS = {
    "normalization": ("identity_and_scope", "Подтверждены ли идентичность продукта, форма и границы когорты?"),
    "literature": ("literature_coverage", "Воспроизводимы ли поиск, связь публикаций с протоколами и границы полноты?"),
    "clinical": ("benefit_and_risk", "Обоснованы ли польза, риск и применимость результатов к выбранной когорте?"),
    "biostatistics": ("quantitative_validity", "Воспроизводятся ли расчёты на допустимых исходах, группах и знаменателях?"),
    "molecular_pharmacology": ("mechanism_and_translatability", "Подтверждены ли мишень, механизм и границы переноса молекулярных данных?"),
    "regulatory": ("regulatory_scope", "Проверен ли регуляторный статус именно продукта, показания и территории?"),
    "patents": ("territorial_rights", "Проверены ли действующие права, предмет охраны и доступность нужной территории?"),
    "manufacturing": ("manufacturing_readiness", "Документированы ли продуктовая технология, площадка и доступная мощность?"),
    "economics": ("source_backed_economics", "Есть ли проверяемые когорта, расход, цена, финансирование и денежные потоки?"),
    "forecasting": ("forecast_calibration", "Проверен ли прогноз на датированной независимой истории без утечки будущего?"),
    "strategy": ("decision_synthesis", "Прослеживаются ли ограничения и расчёты до следующего решения по кандидату?"),
    "evidence_integrity": ("provenance_chain", "Целы ли происхождение, версии, область применимости и связи доказательств?"),
}
CRITERIA = {
    "clinical": ("clinical", "safety"), "literature": ("literature",),
    "regulatory": ("regulatory",), "patents": ("rights",),
    "manufacturing": ("production",),
    "economics": ("need", "market", "funding", "economics"),
    "molecular_pharmacology": ("novelty",), "strategy": ("competition",),
}
DOMAIN_OWNER = {
    "clinical": "clinical", "safety": "clinical", "protocol": "clinical",
    "literature": "literature", "search": "literature", "normalization": "normalization",
    "identity": "normalization", "novelty": "molecular_pharmacology",
    "molecular": "molecular_pharmacology", "pharmacology": "molecular_pharmacology",
    "rights": "patents", "patents": "patents", "production": "manufacturing",
    "manufacturing": "manufacturing", "regulatory": "regulatory",
    "need": "economics", "market": "economics", "market_scope": "economics",
    "funding": "economics", "economics": "economics", "price": "economics",
    "population": "economics", "economic_calculation": "economics",
    "forecast": "forecasting", "forecasting": "forecasting",
    "competition": "strategy", "strategy": "strategy", "ru_alternatives": "strategy",
    "safety_calculation": "biostatistics", "biostatistics": "biostatistics",
    "provenance": "evidence_integrity", "integrity": "evidence_integrity",
}
DEPENDENCIES = {
    "normalization": [], "literature": ["normalization"],
    "clinical": ["normalization", "literature"],
    "biostatistics": ["normalization", "clinical"],
    "molecular_pharmacology": ["normalization", "literature"],
    "regulatory": ["normalization"], "patents": ["normalization", "regulatory"],
    "manufacturing": ["normalization", "patents"],
    "economics": ["clinical", "regulatory", "patents", "manufacturing"],
    "forecasting": ["economics"],
    "evidence_integrity": ["normalization"],
    "strategy": [a for a in QUESTIONS if a != "strategy"],
}


def _registry():
    import agent_capability_registry
    return agent_capability_registry


def _now():
    return datetime.now(timezone.utc).isoformat()


def _exact(value, required, optional=()):
    if not isinstance(value, dict) or set(value) - set(required) - set(optional) or set(required) - set(value):
        raise ValueError("Missing or unsupported fields in agent contract")


def _id(*parts):
    return science.digest(parts)[:24]


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _context(card):
    """Replay evidence and monetary contracts once for a group of audit calls."""
    from clinical_criterion_requirements import research_plan
    binding = science.request_binding(card)
    valid, _ = science.verify_clinical(card)
    contract = deepcopy(card.get("clinical_intelligence") or {})
    if not valid.get("valid"):
        contract.setdefault("evidence_validation", {})["valid"] = False
    requirements = research_plan(card, contract)
    commercial_ok, commercial_errors = False, []
    case = (card.get("science_runtime") or {}).get("commercial_input")
    report = card.get("commercial") or {}
    if isinstance(case, dict):
        try:
            from commercial_bridge import _bound
            from commercial_intelligence import evaluate_case
            _bound(case, card)
            replay = evaluate_case(case)
            keys = ("scope", "case_hash", "finance", "population", "inputs", "monthly", "annual", "route_screen")
            commercial_ok = all(replay.get(k) == report.get(k) for k in keys)
            if not commercial_ok:
                commercial_errors.append("commercial_result_does_not_replay")
        except (ValueError, KeyError, TypeError, ArithmeticError, RecursionError) as exc:
            commercial_errors.append(str(exc))
    else:
        commercial_errors.append("commercial_input_snapshot_missing")
    laboratory = None
    lab_error = None
    if isinstance(card.get("lab_runtime"), dict) and isinstance(case, dict) and commercial_ok:
        try:
            from lab_obligations import build_plan, audit_plan
            lab_plan = build_plan(card, case, report)
            laboratory = audit_plan(card, lab_plan, card["lab_runtime"].get("executions", []))
        except (ValueError, KeyError, TypeError, ArithmeticError, RecursionError) as exc:
            lab_error = str(exc)
    return dict(binding=binding, clinical_validation=valid, requirements=requirements,
                contract=contract, commercial_valid=commercial_ok, commercial_errors=commercial_errors,
                laboratory=laboratory, laboratory_error=lab_error)


def _meaningful(value):
    return isinstance(value, str) and value.strip().casefold() not in {"", "unknown", "n/a", "tbd"}


def _source_claims(ctx, kinds):
    allowed = set(ctx["requirements"].get("accepted_claim_ids", []))
    return [c for c in ctx["contract"].get("claims", [])
            if c.get("id") in allowed and c.get("kind") in kinds
            and c.get("scope") in {"candidate", "regimen"}]


@lru_cache(maxsize=16)
def _normalization_replay(raw_json, as_of, query_json, method_hash):
    from normalization_runtime import normalize_query_items
    result = normalize_query_items(json.loads(raw_json), as_of, query=json.loads(query_json))
    return deepcopy(result["groups"])


def _normalization_proof(card, binding):
    """Verify the actual bundle and replay resolution, not truthy receipt fields."""
    from biomedical_normalization.contract import validate_bundle
    from normalization_runtime import digest as normalization_digest
    n = card.get("normalization")
    n = n if isinstance(n, dict) else {}
    try:
        bundle = n.get("bundle")
        if bundle is not None:
            if not isinstance(bundle, dict) or n.get("bundle_payload_sha256") != science.digest(bundle):
                raise ValueError("Inline normalization bundle hash mismatch")
        else:
            ref = n.get("bundle_ref")
            _exact(ref, {"run_id", "filename"})
            if not re.fullmatch(r"[a-f0-9]{32}", str(ref["run_id"])) or ref["filename"] != "normalization.json":
                raise ValueError("Invalid normalization bundle reference")
            # Resolve only the fixed archival member in the selected RADAR_DATA.
            from decision_hub import ledger
            directory = ledger(ref["run_id"])
            path = directory / "normalization.json"
            if path.is_symlink() or path.resolve().parent != directory.resolve():
                raise ValueError("Normalization bundle must be a regular archive member")
            raw = path.read_bytes()
            import hashlib
            if hashlib.sha256(raw).hexdigest() != n.get("bundle_sha256"):
                raise ValueError("Stored normalization bundle bytes changed")
            bundle = json.loads(raw)
        checked = validate_bundle(bundle)
        if not checked["valid"]:
            raise ValueError("Normalization bundle integrity: " + ";".join(checked["issues"]))
        if bundle.get("manifest") != n.get("manifest"):
            raise ValueError("Normalization manifest belongs to another bundle")
        manifest = bundle["manifest"]
        if normalization_digest(bundle.get("raw")) != manifest.get("input_events_sha256"):
            raise ValueError("Normalization source occurrences changed")
        query = (card.get("research_scope") or {}).get("query")
        if normalization_digest(query) != manifest.get("query_sha256"):
            raise ValueError("Normalization query/cutoff context changed")
        groups = _normalization_replay(json.dumps(bundle["raw"], ensure_ascii=False, sort_keys=True),
                    binding["as_of"], json.dumps(query, ensure_ascii=False, sort_keys=True),
                    science.digest(manifest.get("method_sha256")))
        group = next((g for g in groups if g.get("key") == card.get("key")), None)
        if group is None:
            raise ValueError("Dossier identity is not a replayed normalized group")
        for field, projected in (("canonical_id", "canonical_id"), ("identity_status", "identity_status"),
                                 ("identity_context", "identity_context"),
                                 ("normalization_resolution_ids", "resolution_ids")):
            if group.get(field) != n.get(projected):
                raise ValueError("Normalization group projection mismatch: " + projected)
        names = {str(group.get("name", "")).casefold(), *(str(x).casefold() for x in group.get("aliases", []))}
        if str(card.get("name", "")).casefold() not in names:
            raise ValueError("Normalization product name differs from dossier")
        return dict(valid=True, reason=None, source_bundle_sha256=science.digest(bundle),
                    replayed_group=group.get("key"), resolution_ids=group.get("normalization_resolution_ids", []))
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, RecursionError) as exc:
        return dict(valid=False, reason=str(exc), source_bundle_sha256=None, replayed_group=None)


def audit_domain(card, agent_id, *, _context_data=None):
    """Execute a specialist's bounded contract audit; missing inputs stay open.

    The result describes checked documentary/computational obligations. It is
    not an independent clinical, legal, manufacturing or forecast approval.
    """
    if agent_id not in QUESTIONS:
        raise ValueError("Unknown subject specialist")
    ctx = _context_data if _context_data is not None else _context(card)
    checks, refs, computations, missing = [], [], [], []

    def need(key, condition, reason, payload=None):
        good = condition is True
        checks.append(dict(id=key, passed=good, reason=None if good else reason,
                           input_sha256=science.digest(payload) if payload is not None else None))
        if not good:
            missing.append(key)

    groups = {r["key"]: r for r in ctx["requirements"]["criteria"]}
    for key in CRITERIA.get(agent_id, ()):
        group = groups.get(key) or {}
        need("criteria." + key, ctx["clinical_validation"].get("valid") is True
             and group.get("status") == "documented_inputs",
             "Unclosed documentary inputs: " + ", ".join(group.get("missing_inputs", ["validated_contract"])), group)
        refs.extend(group.get("claim_ids", []))
        for item in group.get("inputs", []):
            computations.extend(item.get("calculation_ids", []))

    if agent_id == "normalization":
        n = card.get("normalization") or {}
        # A compact receipt may be inspected, but a claimed canonical ID alone
        # cannot establish that the normalizer ran on these source occurrences.
        need("canonical_identity", n.get("identity_status") == "resolved" and bool(n.get("canonical_id")),
             "No resolved, source-bound product identity", n)
        proof = _normalization_proof(card, ctx["binding"])
        need("normalization_receipt", proof["valid"], proof["reason"], proof)
        need("scope_preserved", n.get("effect_transfer_allowed") is False,
             "Identity resolution must not authorize effect transfer", n.get("identity_context"))
        refs.extend(n.get("resolution_ids") or [])
    elif agent_id == "biostatistics":
        validation = ctx["clinical_validation"]
        calculations = ctx["contract"].get("calculations", []) if validation.get("valid") else []
        done = [c for c in calculations if c.get("status") == "calculated" and c.get("reproducible") is True]
        need("replay_valid", validation.get("valid") is True, "; ".join(validation.get("errors", [])), validation)
        need("quantitative_result", bool(done), "No applicable numerical result with verified input lineage")
        # An abstention is a real result, but not a closed mandatory calculation.
        unresolved = [c.get("id") for c in calculations if c.get("status") != "calculated"]
        need("required_calculations", not unresolved, "Some required numerical calculations abstained", unresolved)
        for calc in done:
            refs.extend(calc.get("input_claim_ids", [])); computations.append(calc.get("id"))
        if ctx["laboratory_error"]:
            need("lab_receipts", False, ctx["laboratory_error"])
    elif agent_id == "molecular_pharmacology":
        records = _source_claims(ctx, {"mechanism_of_action", "target_mechanism"})
        documented = [c for c in records if all(_meaningful((c.get("value") or {}).get(k))
            for k in ("target_id", "mechanism", "organism", "product_identity", "evidence_context", "translation_limitations"))]
        need("molecular_mechanism", bool(documented),
             "Need product-specific target/mechanism, organism and explicit translation limitations; PK examples are insufficient", records)
        refs.extend(c["id"] for c in documented)
    elif agent_id in {"regulatory", "patents", "manufacturing", "economics"}:
        need("commercial_replay", ctx["commercial_valid"], "; ".join(ctx["commercial_errors"]))
        report = card.get("commercial") or {}
        gate_names = {
            "regulatory": ["regulatory_path_ru"],
            "patents": ["license_ru", "fto_ru", "manufacturing_rights_ru"],
            "manufacturing": ["site_qualified", "technology_transfer"],
        }.get(agent_id, [])
        # A documented negative answer closes a question, but never opens a route.
        gate_rows = {k: (report.get("inputs") or {}).get("gates." + k) or {} for k in gate_names}
        if gate_names:
            if agent_id == "patents":
                observed = any(v.get("status") == "observed" and type(v.get("value")) is bool and v.get("source_ids")
                               for v in gate_rows.values())
            else:
                observed = all(v.get("status") == "observed" and type(v.get("value")) is bool and v.get("source_ids")
                               for v in gate_rows.values())
            need("territorial_documented_gates", observed,
                 "Need dated product/cohort/territory-specific observed gate evidence, not an assumed True", gate_rows)
            refs.extend(s for v in gate_rows.values() for s in v.get("source_ids", []))
        if agent_id == "economics":
            computations.extend(row["result_sha256"] for row in
                                (card.get("unified_decision") or {}).get("economics", {}).get("physical_courses", [])
                                if row.get("result_sha256"))
            need("source_backed_inputs", report.get("source_backed_inputs") is True,
                 "Scenario assumptions are not verified population, net price or commercial costs")
            need("cashflow_identified", _finite((report.get("finance") or {}).get("decision_value_rub")),
                 "Missing monetary inputs remain unknown; a dose calculation is not an NPV")
    elif agent_id == "forecasting":
        results = [r for r in card.get("scientific_tool_results", []) if r.get("tool") == "commercial.forecast_backtest"
                   and r.get("ok") is True and (r.get("input_basis") or {}).get("status") == "observed"]
        protocol = _source_claims(ctx, {"forecast_validation"})
        accepted = []
        for claim in protocol:
            value = claim.get("value") or {}
            fields = ("target", "territory", "train_end", "validation_start", "validation_end",
                      "pre_registered_rule", "leakage_assessment", "calibration_assessment", "reviewer")
            if (all(_meaningful(value.get(k)) for k in fields)
                    and value["train_end"] < value["validation_start"] <= value["validation_end"]
                    and any((r.get("receipt") or {}).get("result_sha256") == value.get("result_sha256") for r in results)):
                accepted.append(claim)
        need("observed_temporal_backtest", bool(results), "No source-bound historical backtest on observed data")
        need("independent_forecast_review", bool(accepted),
             "Need dated validation protocol, leakage/calibration assessment and review tied to the actual backtest result", protocol)
        refs.extend(c["id"] for c in accepted)
        computations.extend((r.get("receipt") or {}).get("result_sha256") for r in results)
    elif agent_id == "evidence_integrity":
        inv = card.get("observation_inventory") or {}
        need("clinical_contract", ctx["clinical_validation"].get("valid") is True,
             "Clinical evidence contract does not validate", ctx["clinical_validation"])
        need("observations", bool(inv.get("observations")), "No source observation inventory")
        need("provenance_conflicts", not inv.get("provenance_conflicts"), "Provenance conflict requires resolution", inv.get("provenance_conflicts"))
        need("lineage", all(r.get("status") == "linked" for r in inv.get("quantitative_views", [])),
             "A displayed quantitative result has no source-observation lineage", inv.get("quantitative_views"))
        refs.extend(ctx["requirements"].get("accepted_claim_ids", []))
    elif agent_id == "strategy":
        unified = card.get("unified_decision") or {}
        need("bound_decision", unified.get("binding") == ctx["binding"], "Decision does not belong to this dossier scope")
        need("explicit_constraints", bool(unified.get("routes")) and bool((unified.get("recommendation") or {}).get("action_code")),
             "A nonempty recommendation and route constraints are required")
        need("no_unconditional_launch", unified.get("implementation_allowed") is False,
             "An autonomous research controller cannot grant implementation authority")

    result = dict(schema=AUDIT, agent_id=agent_id, binding=ctx["binding"], obligation_id=QUESTIONS[agent_id][0],
                  question=QUESTIONS[agent_id][1], checks=checks,
                  status="completed" if checks and all(c["passed"] for c in checks) else "blocked",
                  missing=missing, evidence_refs=sorted(set(x for x in refs if x)),
                  calculation_refs=sorted(set(x for x in computations if x)),
                  independent_expert_validation=False, execution_type="contract_audit",
                  source_authenticity="existing_admission_contract_not_live_document_reverification",
                  scientific_interpretation="Documentary/calculation obligations only; no automatic medical, legal or investment approval")
    result["evidence_sha256"] = science.digest({k: result[k] for k in ("agent_id", "binding", "checks", "evidence_refs", "calculation_refs")})
    return result


def _catalog_snapshot(card):
    reg = _registry()
    rows = []
    for spec in reg.tool_catalog():
        rows.append(dict(tool_id=spec["tool_id"], owner=spec["owner"], allowed_agents=spec["allowed_agents"],
                         registered_availability=spec["availability"],
                         available=spec["availability"] == "executable",
                         input_readiness="audit_context_ready" if spec["tool_id"].startswith("dossier.") else "requires_bound_inputs_and_applicability",
                         contract_sha256=science.digest(spec), backend=spec.get("backend")))
    return dict(registry_sha256=science.digest(reg.registry()), tools=rows,
                binding=science.request_binding(card), model_roles_are_not_specialists=True)


def build_plan(card):
    """Deterministic addressed task plan; IDs survive additions of new evidence."""
    binding = science.request_binding(card)
    reg = _registry()
    ids = {agent_id: _id(PLAN, binding, agent_id, item[0]) for agent_id, item in QUESTIONS.items()}
    tasks = []
    for agent_id, (obligation, question) in QUESTIONS.items():
        tools = [t["tool_id"] for t in reg.tool_catalog(agent_id) if t["availability"] == "executable"]
        tasks.append(dict(id=ids[agent_id], agent_id=agent_id, domain=agent_id,
                          obligation_id=obligation, question=question, mandatory=True,
                          kind="scientific_question", dependencies=[ids[x] for x in DEPENDENCIES[agent_id]],
                          dependency_policy="inspect_partial_context_but_never_assume_dependency_closed",
                          allowed_tools=tools, binding=deepcopy(binding), status="pending",
                          completion_criteria="All specialist audit predicates and bound evidence must pass; invocation is insufficient"))
    # Existing criterion questions remain separate obligations; a quote in the
    # same broad domain cannot close an unrelated missing denominator or right.
    native = ((card.get("unified_decision") or {}).get("research_tasks") or [])
    seen = set()
    for question in native:
        if not isinstance(question, dict):
            continue
        domain = question.get("domain") or "unclassified"
        owner = DOMAIN_OWNER.get(domain, "evidence_integrity")
        source_id = question.get("id") or science.digest(question)
        key = _id(PLAN, binding, "native_question", source_id)
        if key in seen:
            continue
        seen.add(key)
        tasks.append(dict(id=key, source_task_id=source_id, agent_id=owner, domain=domain,
                          obligation_id=question.get("missing_input") or "resolve_source_question",
                          question=question.get("question") or "Classify and resolve the untyped evidence gap",
                          mandatory=True, kind="acquisition", dependencies=[ids[owner]],
                          dependency_policy="may_acquire_inputs_for_open_parent", binding=deepcopy(binding),
                          allowed_tools=[t["tool_id"] for t in reg.tool_catalog(owner) if t["availability"] == "executable"],
                          status="blocked", reason="needs_classification" if domain not in DOMAIN_OWNER else "required_evidence_missing",
                          completion_criteria=question.get("acceptance") or "A new admitted source must resolve this exact question",
                          source_task=deepcopy(question)))
    case = (card.get("science_runtime") or {}).get("commercial_input")
    if isinstance(case, dict) and isinstance(card.get("commercial"), dict):
        from lab_obligations import build_plan as plan_lab
        lab_plan = plan_lab(card, case, card["commercial"])
        for obligation in lab_plan["tasks"]:
            tool_id = "lab." + str(obligation["method_id"]).lower().replace("-", "_")
            try:
                owner = reg.tool(tool_id)["owner"]
            except (ValueError, KeyError, TypeError):
                owner = "evidence_integrity"
            tasks.append(dict(id=_id(PLAN, binding, "lab", obligation["id"]), source_task_id=obligation["id"],
                agent_id=owner, domain=owner, obligation_id=obligation["method_id"],
                question="Исполнить обязательный расчёт " + str(obligation["method_id"]),
                mandatory=True, kind="calculation", dependencies=[ids[owner]],
                dependency_policy="may_compute_scoped_inputs_before_scientific_review", binding=deepcopy(binding),
                allowed_tools=[tool_id], status="pending", reason=obligation["reason"],
                evidence_sha256=obligation.get("payload_sha256"), result_sha256=None,
                completion_criteria="Exact bound request replay; conditional result does not close its parent scientific question"))
    return dict(schema=PLAN, binding=binding, tasks=tasks,
                plan_sha256=science.digest([binding, tasks]))


def _old_ledger(card):
    raw = card.get("agent_research")
    if not isinstance(raw, dict):
        return {}, []
    body = {k: v for k, v in raw.items() if k != "ledger_sha256"}
    if raw.get("schema") == VERSION and raw.get("ledger_sha256") == science.digest(body):
        return deepcopy(raw), []
    return {}, [dict(reason="unverified_prior_ledger_preserved_not_used_for_completion", ledger=deepcopy(raw))]


def _receipt(call, session_id, ordinal, binding, *, origin, agent_id, task_id=None, tool_id=None, result=None):
    tool_id = tool_id or call.get("tool") or "unrecognized"
    return dict(id=_id(session_id, ordinal, tool_id, call.get("input_sha256"), call.get("result_sha256")),
                session_id=session_id, task_id=task_id, agent_id=agent_id, tool_id=tool_id,
                binding=deepcopy(binding), origin=origin,
                execution_type="contract_audit" if tool_id.startswith("dossier.") else "numerical_or_source_tool",
                status=call.get("status", "blocked"), invoked=call.get("invoked") is True,
                outcome=call.get("outcome"), reason=call.get("reason"),
                input_sha256=call.get("input_sha256"), result_sha256=call.get("result_sha256"),
                elapsed_ms=call.get("elapsed_ms"),
                calculation_refs=deepcopy((result or {}).get("calculation_refs", [])),
                result=deepcopy(result) if result is not None else None)


def _metrics(tasks, calls, binding, session_id):
    mandatory = [t for t in tasks if t.get("mandatory")]
    closed = [t for t in mandatory if t["status"] in {"completed", "completed_conditional"}]
    # A content hash protects integrity, not the authenticity of imported
    # historical receipts. Report observed counts for this execution only.
    current = [c for c in calls if c.get("binding") == binding and c.get("session_id") == session_id]
    attempts = [c for c in current if c.get("origin") == "agent_dispatch"]
    allowed = [c for c in attempts if c.get("permission_granted") is True]
    contexts = [c for c in attempts if isinstance(c.get("request"), dict)]
    preserved = [c for c in contexts if c["request"].get("binding") == binding]
    return dict(required=len(mandatory), closed=len(closed), open=len(mandatory)-len(closed),
                obligation_coverage=len(closed)/len(mandatory) if mandatory else None,
                actual_tool_invocations=sum(c.get("invoked") is True for c in current),
                audit_invocations=sum(c.get("invoked") is True and c.get("execution_type") == "contract_audit" for c in current),
                cached_results=sum(c.get("status") == "cached" for c in current),
                tool_selection=dict(attempts=len(attempts), permitted=len(allowed),
                                    rate=len(allowed)/len(attempts) if attempts else None,
                                    definition="Specialist authorization only; scientific applicability is a separate input/result gate"),
                context_binding=dict(attempts=len(contexts), matching=len(preserved),
                                     rate=len(preserved)/len(contexts) if contexts else None),
                calculation_accuracy=None, model_unsupported_conclusion_rate=None,
                model_quality_measured=False,
                metric_limits="Current-session observed calls only; retained history is not authenticated by its content hash. Numerical accuracy needs an independent oracle; LLM quality is not inferred")


def finalize_card(card, *, runtime_receipts=None, lab_receipts=None, pipeline_receipts=None):
    """Attach an auditable plan to a NEW dossier; never rewrite source archives.

    runtime_receipts/lab_receipts are observations supplied by the executing
    finalizer in the same call. Saved booleans in a card are not imported as new
    invocations. Every scientific completion predicate is recalculated.
    """
    out = deepcopy(card)
    prior, rejected = _old_ledger(out)
    ctx = _context(out)
    plan = build_plan(out)
    snapshot = _catalog_snapshot(out)
    binding = plan["binding"]
    session_id = _id(VERSION, binding, _now(), len(prior.get("sessions", [])))
    calls = deepcopy(prior.get("calls", []))
    tasks = plan["tasks"]
    root_tasks = {t["agent_id"]: t for t in tasks if t["kind"] == "scientific_question"}
    audits = {}
    for agent_id, task in root_tasks.items():
        tool_id = "dossier." + agent_id + "_audit"
        _registry().authorize(agent_id, tool_id)
        started = time.monotonic()
        result = audit_domain(out, agent_id, _context_data=ctx)
        audits[agent_id] = result
        task.update(status=result["status"], reason="; ".join(result["missing"]) or None,
                    evidence_refs=result["evidence_refs"], calculation_refs=result["calculation_refs"],
                    evidence_sha256=result["evidence_sha256"])
        row = dict(status="invoked", invoked=True, outcome=result["status"],
                   input_sha256=result["evidence_sha256"], result_sha256=science.digest(result),
                   elapsed_ms=round((time.monotonic()-started)*1000, 3))
        calls.append(_receipt(row, session_id, len(calls), binding, origin="specialist_contract_audit",
                              agent_id=agent_id, task_id=task["id"], tool_id=tool_id, result=result))
    # Import ONLY the actual current invocation's observations. Historical
    # science_runtime.invoked flags supplied in a dossier are not trusted here.
    for row in runtime_receipts or []:
        try:
            spec = _registry().tool(row.get("tool"))
            owner = spec["owner"]
        except (ValueError, KeyError, TypeError):
            owner = "evidence_integrity"
        calls.append(_receipt(row, session_id, len(calls), binding,
                              origin="unified_decision_current_execution", agent_id=owner,
                              task_id=root_tasks.get(owner, root_tasks["evidence_integrity"])["id"]))
    for row in lab_receipts or []:
        method = row.get("method_id")
        tool_id = "lab." + str(method).lower().replace("-", "_")
        try:
            owner = _registry().tool(tool_id)["owner"]
        except (ValueError, KeyError, TypeError):
            owner = "evidence_integrity"
        native = dict(status="invoked" if row.get("invoked") is True else "blocked",
                      invoked=row.get("invoked") is True, outcome=row.get("status"),
                      reason=row.get("reason"), input_sha256=row.get("payload_sha256") or row.get("input_sha256"),
                      result_sha256=row.get("result_sha256"))
        calls.append(_receipt(native, session_id, len(calls), binding,
                              origin="lab_current_execution", agent_id=owner, tool_id=tool_id,
                              task_id=root_tasks.get(owner, root_tasks["evidence_integrity"])["id"]))
    # These are process-local observer events, never strings from an agent or
    # saved source documents. Nested rebuilds retain the same event IDs.
    known_pipeline_ids = {c.get("observer_event_id") for c in calls if c.get("observer_event_id")}
    for row in pipeline_receipts or []:
        if row.get("id") in known_pipeline_ids:
            continue
        owner = row.get("agent_id", "evidence_integrity")
        try:
            canonical_tool = _registry().tool(row.get("callable"))["tool_id"]
        except (ValueError, TypeError, KeyError):
            canonical_tool = row.get("callable")
        entry = _receipt(row, session_id, len(calls), binding, origin="native_pipeline_observer",
                         agent_id=owner, task_id=root_tasks.get(owner, root_tasks["evidence_integrity"])["id"],
                         tool_id=canonical_tool)
        entry.update(observer_event_id=row.get("id"), callable=row.get("callable"),
                     execution_type="native_adapter_boundary", parent_event_id=row.get("parent_event_id"),
                     availability="internal_adapter_not_model_invocable")
        calls.append(entry); known_pipeline_ids.add(row.get("id"))
    laboratory = ctx["laboratory"]
    if laboratory:
        for obligation in laboratory["tasks"]:
            tool_id = "lab." + str(obligation["method_id"]).lower().replace("-", "_")
            try:
                owner = _registry().tool(tool_id)["owner"]
            except (ValueError, KeyError, TypeError):
                owner = "evidence_integrity"
            task_row = dict(id=_id(PLAN, binding, "lab", obligation["id"]), source_task_id=obligation["id"],
                agent_id=owner, domain=owner, obligation_id=obligation["method_id"],
                question="Исполнить обязательный расчёт " + str(obligation["method_id"]),
                mandatory=True, kind="calculation", dependencies=[root_tasks[owner]["id"]],
                dependency_policy="may_compute_scoped_inputs_before_scientific_review", binding=deepcopy(binding),
                allowed_tools=[tool_id], status="completed_conditional" if obligation["status"] == "executed_conditional" else "blocked",
                reason=obligation["reason"], evidence_sha256=obligation.get("payload_sha256"),
                result_sha256=obligation.get("result_sha256"),
                completion_criteria="Exact bound request replay; conditional result does not close its parent scientific question")
            existing = next((t for t in tasks if t["id"] == task_row["id"]), None)
            if existing is None:
                tasks.append(task_row)
            else:
                existing.update(task_row)
    # Preserve prior tasks and transitions, but never reuse a stale completion.
    previous = {t["id"]: t for t in prior.get("tasks", [])}
    history = deepcopy(prior.get("history", []))
    for task in tasks:
        old = previous.pop(task["id"], None)
        if old is None or any(old.get(k) != task.get(k) for k in ("status", "evidence_sha256", "reason")):
            history.append(dict(session_id=session_id, task_id=task["id"], agent_id=task["agent_id"],
                                previous_status=old.get("status") if old else None, status=task["status"],
                                reason=task.get("reason"), evidence_sha256=task.get("evidence_sha256"),
                                reopened=bool(old and old.get("status") == "completed" and task["status"] != "completed")))
    retired = deepcopy(prior.get("retired_tasks", []))
    for old in previous.values():
        # An obsolete scope is retired, not counted as scientifically answered.
        retired.append(dict(task=old, retired_in=session_id,
                            reason="question_no_longer_emitted_by_revalidated_plan_or_scope_changed",
                            counted_as_completion=False))
    open_tasks = [t for t in tasks if t.get("mandatory") and t["status"] not in {"completed", "completed_conditional"}]
    # At most one deterministic next action per open obligation. No network
    # operation or model conversation is fabricated by creating the work queue.
    queue = [dict(id="next:" + t["id"], task_id=t["id"], agent_id=t["agent_id"],
                  action="acquire_or_review_evidence" if t["kind"] != "calculation" else "obtain_inputs_then_calculate",
                  question=t["question"], reason=t.get("reason") or "Required question remains open",
                  allowed_tools=t["allowed_tools"], binding=deepcopy(binding),
                  status="queued", automatic_external_action=False, attempts_budget=3,
                  dependency_ids=t["dependencies"]) for t in open_tasks]
    completion = dict(scientifically_complete=not open_tasks and bool(tasks),
                      execution_audit_completed=True, required_count=len(tasks),
                      open_required=len(open_tasks), open_task_ids=[t["id"] for t in open_tasks],
                      status="scientific_questions_open" if open_tasks else "documented_obligations_closed_review_required",
                      clinical_or_investment_approval=False, human_acceptance_required=True)
    influence = []
    unified = out.get("unified_decision") or {}
    for agent_id, audit in audits.items():
        influence.append(dict(agent_id=agent_id, task_id=root_tasks[agent_id]["id"],
                              audit_result_sha256=science.digest(audit),
                              decision_path="unified_decision.agent_completion",
                              effect="blocks_scientific_completion" if audit["status"] != "completed" else "closes_documentary_or_calculation_obligation",
                              evidence_refs=audit["evidence_refs"], calculation_refs=audit["calculation_refs"],
                              changes_unvalidated_strategy_scores=False))
    # These are observed input dependencies of unified_decision._project/_routes,
    # not a claim that every tool output changed the recommendation.
    for path, refs in (("unified_decision.clinical", audits["biostatistics"]["calculation_refs"]),
                       ("unified_decision.economics", [(out.get("commercial") or {}).get("case_hash")]),
                       ("unified_decision.recommendation", [science.digest(unified.get("routes", []))])):
        influence.append(dict(decision_path=path, result_refs=[r for r in refs if r],
                              effect="recorded_dependency_of_existing_decision_projection",
                              causal_improvement_demonstrated=False))
    ledger = dict(schema=VERSION, binding=binding, capability_snapshot=snapshot,
                  sessions=deepcopy(prior.get("sessions", [])) + [dict(id=session_id, at=_now(),
                      binding=binding, registry_sha256=snapshot["registry_sha256"],
                      model_calls=0, external_requests=0, execution_mode="verified_domain_workflows")],
                  tasks=tasks, calls=calls, history=history, retired_tasks=retired,
                  rejected_prior_ledgers=deepcopy(prior.get("rejected_prior_ledgers", []))+rejected,
                  replanning=dict(revision=len(prior.get("sessions", []))+1, queue=queue,
                                  reason="verified_current_inputs_and_unclosed_obligations", auto_discovery=True,
                                  source_acquisition_executed=False),
                  influence=influence, completion=completion,
                  metrics=_metrics(tasks, calls, binding, session_id),
                  limitations=["Domain controllers share the existing model execution roles; no independent LLM calls are claimed.",
                               "Historical receipts are retained records, not newly observed actions; a self-hash is not an authenticity certificate.",
                               "Contract coverage is not an estimate of medical correctness or forecast quality.",
                               "Queued acquisitions require actual executor calls and explicit source/data availability."])
    ledger["ledger_sha256"] = science.digest(ledger)
    out["agent_research"] = ledger
    unified["agent_completion"] = deepcopy(completion)
    unified["agent_research_sha256"] = ledger["ledger_sha256"]
    unified["agent_next_tasks"] = deepcopy(queue)
    if open_tasks:
        unified.setdefault("recommendation", {})["scientific_status"] = "incomplete"
        unified["recommendation"]["implementation_allowed"] = False
    out["unified_decision"] = unified
    out.setdefault("policy", {})["agent_obligations"] = dict(completion, ledger_sha256=ledger["ledger_sha256"])
    out["policy"].setdefault("implementation", {})["allowed"] = False
    out.setdefault("triage", {})["agent_next_step"] = queue[0]["question"] if queue else "Передать закрытые документарные обязательства на независимую приёмку."
    return out


def planning_context(card):
    """Stable scientific work context; recording execution cannot change its key."""
    ledger, rejected = _old_ledger(card)
    binding = science.request_binding(card)
    completion = ledger.get("completion")
    tasks = ledger.get("tasks")
    replanning = ledger.get("replanning")
    queue = replanning.get("queue") if isinstance(replanning, dict) else None
    structured = (isinstance(completion, dict) and type(completion.get("scientifically_complete")) is bool
                  and isinstance(tasks, list) and all(isinstance(t, dict) for t in tasks)
                  and isinstance(queue, list) and all(isinstance(t, dict) for t in queue))
    if rejected or not ledger or ledger.get("binding") != binding or not structured:
        return dict(schema="agent-research-planning-context/1", status="unverified",
                    completion={"scientifically_complete": False})
    context = dict(binding=binding, capability_snapshot=ledger.get("capability_snapshot"),
        tasks=ledger.get("tasks"), completion=ledger.get("completion"),
        queued_tasks=(ledger.get("replanning") or {}).get("queue"))
    return dict(schema="agent-research-planning-context/1", status="ledger_integrity_valid",
                completion=deepcopy(ledger["completion"]), planning_context_sha256=science.digest(context))


def append_native_session(card, observation):
    """Append controller-verified native observations without re-running science.

    The caller must obtain observation from native_research.verify_native_execution
    against its isolated event/artifact store, after execution or cache recovery.
    This function is not a deserializer or an authenticity check for arbitrary
    imported JSON. Prior ledger hashes establish integrity only. Reading a source
    or receiving model prose never closes a scientific obligation here.
    """
    if (not isinstance(observation, dict) or observation.get("schema") != "verified-native-execution/1"
            or observation.get("verified") is not True
            or observation.get("changes_decision") is not False
            or observation.get("clinical_obligations_closed") is not False):
        raise ValueError("A verified context-only native execution is required")
    binding = science.request_binding(card)
    if observation.get("card_binding") != binding:
        raise ValueError("Native execution belongs to another dossier scope")
    run_id = observation.get("run_id")
    if not isinstance(run_id, str) or not run_id or len(run_id) > 160:
        raise ValueError("A native run identity is required")
    for key in ("full_contract_hash", "events_hash"):
        if not re.fullmatch(r"[a-f0-9]{64}", str(observation.get(key, ""))):
            raise ValueError("Native contract and event hashes are required")
    ledger, rejected = _old_ledger(card)
    if rejected or not ledger or ledger.get("binding") != binding or planning_context(card)["status"] != "ledger_integrity_valid":
        raise ValueError("A bound current dossier ledger is required")
    rows = observation.get("execution_receipts")
    models = observation.get("model_call_receipts")
    if not isinstance(rows, list) or not isinstance(models, list) or max(len(rows), len(models)) > 64:
        raise ValueError("Bounded native invocation receipts are required")
    seen = set()
    session_id = "native:" + run_id
    calls = [c for c in ledger.get("calls", []) if c.get("session_id") != session_id]
    for row in rows:
        measurement_id = row.get("measurement_id") if isinstance(row, dict) else None
        if (not isinstance(measurement_id, str) or not measurement_id or measurement_id in seen
                or row.get("run_id") != run_id or row.get("invocation") not in {"current", "cached_prior"}
                or row.get("status") not in {"completed", "abstained", "blocked"}
                or row.get("admission") != "context_only"
                or row.get("changes_decision") is not False
                or row.get("clinical_obligations_closed") is not False):
            raise ValueError("Invalid or duplicated native execution receipt")
        seen.add(measurement_id)
        for key in ("input_sha256", "result_sha256", "event_hash"):
            if not re.fullmatch(r"[a-f0-9]{64}", str(row.get(key, ""))):
                raise ValueError("Native event and artifact hashes are required")
        current = row["invocation"] == "current"
        calls.append(dict(id=_id(session_id, measurement_id), session_id=session_id,
            native_measurement_id=measurement_id, agent_id=row.get("agent_id"),
            tool_id=row.get("tool_id"), binding=deepcopy(binding),
            origin="native_verified_current_execution" if current else "native_verified_prior_execution",
            execution_type="native_context_tool", status=row["status"],
            invoked=row.get("invoked") is True and current,
            observed_prior_invoked=row.get("invoked") is True and not current,
            invocation=row["invocation"], outcome=row.get("outcome"),
            input_sha256=row["input_sha256"], result_sha256=row["result_sha256"],
            event_hash=row["event_hash"], event_seq=row.get("event_seq"),
            source_ids=deepcopy(row.get("source_ids", [])),
            authorization=deepcopy(row.get("authorization")),
            scientific_receipt=deepcopy(row.get("scientific_receipt")),
            admission="context_only", closes_scientific_obligations=False))
    model_ids = set()
    for row in models:
        ident = row.get("measurement_id") if isinstance(row, dict) else None
        if (not isinstance(ident, str) or not ident or ident in model_ids
                or row.get("invocation") not in {"current", "cached_prior"}):
            raise ValueError("Invalid or duplicated model invocation receipt")
        model_ids.add(ident)
    current_tools = [r for r in rows if r["invocation"] == "current"]
    current_models = [r for r in models if r["invocation"] == "current"]
    native = dict(run_id=run_id, full_contract_hash=observation["full_contract_hash"],
        events_hash=observation["events_hash"], verified_against_event_store=True,
        current_tool_invocations=sum(r.get("invoked") is True for r in current_tools),
        current_model_attempts=len(current_models),
        current_model_replies=sum(r.get("reply_received") is True for r in current_models),
        cached_tool_receipts=len(rows)-len(current_tools), cached_model_receipts=len(models)-len(current_models),
        technical_outcomes=dict(Counter(r["status"] for r in current_tools)),
        clinical_obligations_closed=False, scientific_completion_recomputed=False,
        decision_changed=False, accounting="Distinct verified invocation IDs; prior receipts are not new calls")
    session = dict(id=session_id, at=_now(), binding=deepcopy(binding),
        execution_mode="scoped_native_continuation", model_calls=native["current_model_replies"],
        model_attempts=native["current_model_attempts"], external_requests=None,
        full_contract_hash=observation["full_contract_hash"], events_hash=observation["events_hash"],
        model_receipts=deepcopy(models), admission="context_only")
    ledger["calls"] = calls
    ledger["sessions"] = [s for s in ledger.get("sessions", []) if s.get("id") != session_id] + [session]
    ledger["native_execution"] = native
    ledger.pop("ledger_sha256", None)
    ledger["ledger_sha256"] = science.digest(ledger)
    out = deepcopy(card)
    out["agent_research"] = ledger
    # Only the ledger reference changes. Completion, tasks, decisions, queue and
    # clinical/economic evidence remain byte-for-byte unchanged.
    out.setdefault("unified_decision", {})["agent_research_sha256"] = ledger["ledger_sha256"]
    out.setdefault("policy", {}).setdefault("agent_obligations", {})["ledger_sha256"] = ledger["ledger_sha256"]
    return out


def _task_evidence_revision(card, agent_id):
    """Retry changes follow relevant inputs, not timestamps, output ledgers or IDs."""
    keys = {
        "normalization": ("normalization", "research_scope", "name", "inputs"),
        "literature": ("papers", "clinical_intelligence", "research_scope"),
        "clinical": ("clinical_intelligence", "clinical", "evidence", "research_scope"),
        "biostatistics": ("clinical_intelligence", "clinical", "evidence"),
        "molecular_pharmacology": ("clinical_intelligence", "evidence"),
        "regulatory": ("industry", "evidence"), "patents": ("industry", "evidence"),
        "manufacturing": ("industry", "evidence"), "economics": ("economics", "evidence"),
        "forecasting": ("science_requests", "evidence"),
        "strategy": ("evidence", "clinical_intelligence", "context"),
        "evidence_integrity": ("evidence", "clinical_intelligence", "normalization"),
    }.get(agent_id, ("evidence",))
    value = {k: card.get(k) for k in keys}
    if agent_id in {"regulatory", "patents", "manufacturing", "economics", "forecasting", "strategy"}:
        case = (card.get("science_runtime") or {}).get("commercial_input") or {}
        explicit = bool(case.get("sources")) or any(isinstance(v, dict) and v.get("status") in {"observed", "assumption"}
                   and v.get("value") is not None for v in (case.get("inputs") or {}).values())
        value["commercial_input"] = case if explicit else None
    return science.digest(value)


def invoke(card, request, *, native_context=None):
    """Strict tool dispatcher. Returns a new card and actual attempt receipt."""
    out = deepcopy(card)
    started = time.monotonic()
    permission = False
    agent_id = request.get("agent_id") if isinstance(request, dict) else None
    tool_id = request.get("tool_id") if isinstance(request, dict) else None
    task_id = request.get("task_id") if isinstance(request, dict) else None
    agent_id = agent_id if isinstance(agent_id, str) else None
    tool_id = tool_id if isinstance(tool_id, str) else None
    task_id = task_id if isinstance(task_id, str) else None
    binding = science.request_binding(out)
    observed = dict(status="blocked", invoked=False, outcome="rejected", reason=None,
                    input_sha256=None, result_sha256=None)
    result = None
    request_hash = None
    attempt_hash = None
    evidence_revision = None
    try:
        _exact(request, {"schema", "task_id", "agent_id", "tool_id", "binding", "inputs"}, {"basis", "request_id"})
        import json
        raw = json.dumps(request, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > MAX_BYTES:
            raise ValueError("Agent request byte budget exceeded")
        request_hash = science.digest(request)
        evidence_revision = _task_evidence_revision(out, agent_id)
        attempt_hash = science.digest([{k: v for k, v in request.items() if k != "request_id"}, evidence_revision])
        if "request_id" in request and (not isinstance(request["request_id"], str) or not 1 <= len(request["request_id"]) <= 128):
            raise ValueError("request_id must be a short string, not an execution budget override")
        if request["schema"] != REQUEST or request["binding"] != binding:
            raise ValueError("Agent request schema or dossier context mismatch")
        if not isinstance(request["inputs"], dict):
            raise ValueError("Explicit input object required; no calculator sample defaults")
        plan = build_plan(out)
        candidates = plan["tasks"]
        task = next((t for t in candidates if t.get("id") == task_id and t.get("binding") == binding), None)
        if task is None or task.get("agent_id") != agent_id:
            raise ValueError("Task is unknown, stale or owned by another specialist")
        spec = _registry().authorize(agent_id, tool_id)
        tool_id = spec["tool_id"]
        if tool_id not in task.get("allowed_tools", []):
            raise ValueError("Tool is outside this exact task's allowed set")
        permission = True
        previous_calls = (out.get("agent_research") or {}).get("calls", [])
        failures = [c for c in previous_calls if c.get("origin") == "agent_dispatch"
                    and c.get("attempt_sha256", c.get("input_sha256")) == attempt_hash
                    and c.get("outcome") in {"rejected", "error", "blocked", "abstained", "unavailable", "not_run"}]
        if len(failures) >= 3:
            raise ValueError("Unchanged request exhausted three attempts; new evidence or a revised plan is required")
        backend = spec.get("backend")
        if backend == "agent_research":
            _exact(request["inputs"], set())
            if "basis" in request:
                raise ValueError("A contract audit has no scenario input basis")
            result = audit_domain(out, agent_id)
            observed.update(status="invoked", invoked=True, outcome=result["status"], result_sha256=science.digest(result))
        elif backend == "science_runtime":
            packet = dict(schema=science.SCHEMA, tool=tool_id, binding=binding, inputs=deepcopy(request["inputs"]))
            if "basis" in request:
                packet["basis"] = deepcopy(request["basis"])
            requests = out.get("science_requests", [])
            if not isinstance(requests, list) or (packet not in requests and len(requests) >= science.MAX_REQUESTS):
                raise ValueError("Scientific request queue is full; split the explicit research plan")
            response = science.dispatch_request(out, packet)
            observed.update(response["receipt"])
            result = response.get("result")
            if response.get("ok") and tool_id.startswith("clinical."):
                out["clinical_intelligence"] = result["contract"]
            if response.get("ok") and tool_id == "commercial.evaluate":
                from commercial_bridge import attach
                out = attach(out, request["inputs"]["case"])
                out.setdefault("science_runtime", {})["commercial_input"] = deepcopy(request["inputs"]["case"])
            if response.get("ok") and packet not in requests:
                out["science_requests"] = deepcopy(requests) + [packet]
            out.setdefault("scientific_tool_results", []).append(response)
        elif backend == "lab_capabilities":
            import lab_capabilities as lab
            if "basis" not in request:
                raise ValueError("A lab request needs explicit assumptions/provenance; examples are never defaults")
            packet = dict(schema=lab.REQUEST, binding=lab.binding(out), method_id=spec["method_id"],
                          inputs=deepcopy(request["inputs"]), basis=deepcopy(request["basis"]))
            result = lab.execute_request(out, packet)
            observed.update(status="invoked" if result.get("invoked") else "blocked",
                            invoked=result.get("invoked") is True, outcome=result.get("status"),
                            reason=result.get("reason") or (result.get("result") or {}).get("reason"), result_sha256=result.get("result_sha256"))
            if result.get("status") in {"calculated", "documentary"}:
                existing = out.setdefault("lab_requests", [])
                if packet not in existing:
                    existing.append(packet)
        elif backend == "orchestra":
            if spec.get("kind") == "scoped_native_tool":
                raise ValueError("scoped_native_executor_required: this operation is bound by NativeOrchestra")
            if native_context is None:
                raise ValueError("Native source tool requires an explicit scoped executor context; acquisition remains queued")
            scope = (native_context.state.get("request") or {}).get("scope") or {}
            if scope.get("agent_research_binding") != binding:
                raise ValueError("Native executor context belongs to another dossier")
            from pharma_orchestra.tools import default_registry
            native_context.state["pending"] = dict(domain=task["domain"], owner=agent_id, task_id=task_id)
            result = default_registry().invoke(tool_id, deepcopy(request["inputs"]), native_context)
            observed.update(status="invoked", invoked=True, outcome=result.get("status"), result_sha256=science.digest(result))
        else:
            raise ValueError("Catalog-only or unadapted module cannot execute as a specialist tool")
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError) as exc:
        observed.update(outcome="rejected", reason=str(exc))
    observed["input_sha256"] = request_hash
    observed["elapsed_ms"] = round((time.monotonic()-started)*1000, 3)
    # Start/revalidate the ledger first. Preserve the actual attempt independently
    # of whether its outcome supplies enough evidence to close the task.
    from unified_decision import finalize_card as finalize_decision
    out = finalize_decision(out)
    ledger = out["agent_research"]
    session_id = ledger["sessions"][-1]["id"]
    entry = _receipt(observed, session_id, len(ledger["calls"]), binding, origin="agent_dispatch",
                     agent_id=agent_id, task_id=task_id, tool_id=tool_id)
    entry.update(permission_granted=permission, request=deepcopy(request) if request_hash is not None else None,
                 attempt_sha256=attempt_hash,
                 evidence_revision_sha256=evidence_revision,
                 result_summary_sha256=science.digest(result) if result is not None else None)
    ledger["calls"].append(entry)
    ledger["metrics"] = _metrics(ledger["tasks"], ledger["calls"], ledger["binding"], session_id)
    ledger.pop("ledger_sha256", None); ledger["ledger_sha256"] = science.digest(ledger)
    out["unified_decision"]["agent_research_sha256"] = ledger["ledger_sha256"]
    out["policy"]["agent_obligations"]["ledger_sha256"] = ledger["ledger_sha256"]
    ok = observed.get("outcome") not in {"rejected", "error"} and observed.get("status") in {"invoked", "cached", "retained"}
    return dict(schema=RESULT, ok=ok, agent_id=agent_id, task_id=task_id, tool_id=tool_id,
                binding=binding, result=result, receipt=entry, card=out,
                scientifically_complete=ledger["completion"]["scientifically_complete"])


def execute_task(card, task_id, tool_id, inputs, *, agent_id, basis=None, native_context=None):
    request = dict(schema=REQUEST, task_id=task_id, tool_id=tool_id, agent_id=agent_id,
                   binding=science.request_binding(card), inputs=inputs)
    if basis is not None:
        request["basis"] = basis
    return invoke(card, request, native_context=native_context)


def render_html(ledger):
    if not isinstance(ledger, dict) or ledger.get("schema") != VERSION:
        return ""
    def e(v):
        return escape(str(v if v is not None else "—"))
    c, m = ledger["completion"], ledger["metrics"]
    rows = ["<style>.agent-capability-ledger table{width:100%;table-layout:auto}"
            ".agent-capability-ledger td,.agent-capability-ledger th{word-break:normal!important;overflow-wrap:anywhere;vertical-align:top}"
            ".agent-capability-ledger td:nth-child(3){min-width:8em}"
            "@media(max-width:640px){.agent-capability-ledger table,.agent-capability-ledger tbody,.agent-capability-ledger tr,.agent-capability-ledger td{display:block;width:100%;box-sizing:border-box}"
            ".agent-capability-ledger thead{display:none}.agent-capability-ledger tr{border:1px solid #536a73;border-radius:8px;margin:12px 0;padding:8px}"
            ".agent-capability-ledger td{border:0;padding:6px 8px;min-width:0!important}"
            ".agent-capability-ledger td:before{content:attr(data-label);display:block;font-size:.8em;opacity:.75;margin-bottom:3px}}"
            "</style><details class=agent-capability-ledger><summary>Предметные агенты и обязательства · открыто ",
            e(c["open_required"]), "</summary><p>Научная завершённость: ",
            "обязательства закрыты, требуется приёмка" if c["scientifically_complete"] else "исследование не завершено",
            ". Фактических вызовов в текущей сессии: ", e(m["actual_tool_invocations"]), "; проверок контрактов: ",
            e(m["audit_invocations"]), ". Модельное качество этим счётчиком не измеряется.</p>",
            "<table><thead><tr><th>Специалист</th><th>Задача</th><th>Статус</th><th>Что осталось</th></tr></thead><tbody>"]
    labels = dict(clinical="Клиника", biostatistics="Биостатистика", molecular_pharmacology="Молекулярная фармакология",
                  literature="Литературный поиск", normalization="Нормализация", regulatory="Регуляторика",
                  patents="Патенты и права", manufacturing="Производство", economics="Экономика",
                  forecasting="Прогнозирование", strategy="Стратегия", evidence_integrity="Целостность доказательств")
    statuses = dict(completed="Подтверждено", completed_conditional="Рассчитано при указанных условиях",
                    blocked="Нужны данные или проверка", pending="Ожидает выполнения", queued="В очереди",
                    needs_classification="Нужно уточнить задачу")
    reasons = {
        "canonical_identity": "Подтвердить точное соответствие препарата и нормализованного названия",
        "normalization_receipt": "Проверить исходный пакет нормализации",
        "scope_preserved": "Подтвердить границы показания, когорты и переноса эффекта",
        "criteria.clinical": "Получить результаты эффективности для выбранной когорты",
        "criteria.safety": "Уточнить безопасность, знаменатели групп и сроки наблюдения",
        "criteria.literature": "Проверить покрытие поиска и содержание источников",
        "criteria.novelty": "Подтвердить новизну и молекулярный контекст",
        "criteria.regulatory": "Проверить датированные регуляторные документы",
        "criteria.rights": "Получить документы о патентах и правах",
        "criteria.production": "Подтвердить производственные условия для продукта",
        "criteria.need": "Документировать медицинскую потребность",
        "criteria.market": "Проверить размер и границы рынка",
        "criteria.funding": "Уточнить источники и условия финансирования",
        "criteria.economics": "Подтвердить исходные экономические данные",
        "criteria.competition": "Сопоставить актуальные альтернативы и конкурентов",
        "replay_valid": "Проверить воспроизводимость клинических данных",
        "quantitative_result": "Получить применимый расчёт с проверяемыми входами",
        "required_calculations": "Обеспечить входные данные для незавершённых расчётов",
        "lab_receipts": "Проверить результаты и происхождение вычислений",
        "molecular_mechanism": "Уточнить мишень, механизм и границы переноса молекулярных данных",
        "commercial_replay": "Проверить воспроизводимость экономической модели",
        "territorial_documented_gates": "Подтвердить условия для этого продукта и территории",
        "source_backed_inputs": "Получить источники популяции, цены и затрат",
        "cashflow_identified": "Определить денежные потоки; расход препарата не определяет NPV",
        "observed_temporal_backtest": "Проверить прогноз на датированной истории наблюдений",
        "independent_forecast_review": "Провести независимую проверку калибровки и утечки будущих данных",
        "clinical_contract": "Проверить связи клинических утверждений с источниками",
        "observations": "Составить перечень исходных наблюдений",
        "provenance_conflicts": "Разрешить противоречия происхождения данных",
        "lineage": "Связать показанные численные результаты с исходными наблюдениями",
        "bound_decision": "Проверить соответствие решения продукту, когорте и дате среза",
        "explicit_constraints": "Явно указать ограничения маршрутов и следующий шаг",
        "no_unconditional_launch": "Исключить автоматическое разрешение реализации",
        "needs_classification": "Уточнить предмет вопроса и ответственного специалиста",
    }
    for task in ledger["tasks"]:
        reason = task.get("reason")
        if isinstance(reason, str):
            reason = "; ".join(reasons.get(x.strip(), x.strip()) for x in reason.split(";"))
        rows.extend(["<tr><td data-label='Специалист'>",e(labels.get(task["agent_id"], task["agent_id"])),
                     "</td><td data-label='Задача'>",e(task["question"]),
                     "</td><td data-label='Статус'>",e(statuses.get(task["status"], task["status"])),
                     "</td><td data-label='Что осталось'>",e(reason),"</td></tr>"])
    rows.append("</tbody></table><p>Постановка следующего задания не означает получение источника или запуск модели. Полные квитанции и доступные инструменты сохранены в JSON досье.</p></details>")
    return "".join(rows)
