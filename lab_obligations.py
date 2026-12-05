"""Deterministic calculation obligations for the bounded legacy lab.

Build once from the dossier, trusted caller's explicit method requirements,
and actual eligible automatic adapters. The LLM may research missing inputs;
it cannot mark a computation as executed or drop a declared obligation.
No network access, no model, no mutation of dossier or external storage.
"""
from collections import Counter
from copy import deepcopy
import json

import decision_lab
from lab_method_guides import guide

SCHEMA = "lab-obligations/1"
AUTO_NEEDS = {
    "COM-01": ["complete consecutive 12-month annual revenue rows in RUB"],
    "COM-04": ["initial investment in RUB", "all consecutive monthly cash flows in RUB"],
}


def _id(lab, bind, kind, key, payload_hash):
    return lab.digest([SCHEMA, bind, kind, key, payload_hash])


def _request_fingerprint(lab, packet, ordinal):
    try:
        # Non-finite or otherwise malformed packets still become explicit tasks.
        return lab.digest(packet), None
    except (TypeError, ValueError, RecursionError):
        return lab.digest(["invalid_packet", ordinal]), "Packet is not finite JSON"


def build_plan(card, case, report, *, requests=None, required_methods=None):
    import lab_capabilities as lab
    bind = lab.binding(card)
    explicit = card.get("lab_requests", []) if requests is None else requests
    required = card.get("lab_required_methods", []) if required_methods is None else required_methods
    if not isinstance(explicit, list) or len(explicit) > lab.MAX_REQUESTS:
        raise ValueError("At most 16 explicit lab requests per dossier")
    if (not isinstance(required, list) or len(required) > len(decision_lab.METHODS)
            or any(not isinstance(k, str) or k not in decision_lab.METHODS for k in required)):
        raise ValueError("Required methods must be explicit known method IDs")
    tasks = []
    planned = lab.automatic_inputs(card, case, report)
    # A calculation is mandatory if an automatic adapter proves its inputs ready.
    # A missing automatic input is reported as open, not falsely inapplicable.
    for key in sorted(lab.AUTO):
        payload = planned.get(key)
        h = lab.digest(payload) if payload else None
        tasks.append(dict(id=_id(lab, bind, "automatic", key, h), method_id=key,
                          kind="automatic", required=True, ready=payload is not None,
                          payload=deepcopy(payload), payload_sha256=h,
                          reason=None if payload else "Automatic adapter lacks compatible complete inputs"))
    seen = set()
    duplicates = 0
    for ordinal, packet in enumerate(explicit):
        h, invalid = _request_fingerprint(lab, packet, ordinal)
        if h in seen:
            duplicates += 1
            continue
        seen.add(h)
        key = packet.get("method_id") if isinstance(packet, dict) else None
        key = key if isinstance(key, str) else None
        # Plan shape and binding only. The actual operator decides numeric admissibility.
        reason = invalid
        if reason is None:
            try:
                lab._exact(packet, {"schema", "binding", "method_id", "inputs", "basis"})
                if key not in decision_lab.METHODS or packet["schema"] != lab.REQUEST or packet["binding"] != bind:
                    raise ValueError("Unknown method or wrong request/dossier binding")
                lab._basis(packet["basis"])
                if not isinstance(packet["inputs"], dict):
                    raise ValueError("Explicit input object required")
                if len(json.dumps(packet, ensure_ascii=False, allow_nan=False).encode()) > lab.MAX_BYTES:
                    raise ValueError("Bound request exceeds byte limit")
            except (TypeError, ValueError, KeyError) as exc:
                reason = str(exc)
        tasks.append(dict(id=_id(lab, bind, "packet", key, h), method_id=key,
                          kind="packet", required=True, ready=reason is None,
                          payload=deepcopy(packet) if reason is None else None,
                          payload_sha256=h, reason=reason))
    # Explicit goals that have not obtained any usable packet remain obligations.
    ready_methods = {t["method_id"] for t in tasks if t["ready"]}
    for key in sorted(set(required) - ready_methods - lab.AUTO):
        tasks.append(dict(id=_id(lab, bind, "acquire", key, None), method_id=key,
                          kind="acquire", required=True, ready=False, payload=None,
                          payload_sha256=None, reason="Required method lacks a valid bound input packet"))
    plan = dict(schema=SCHEMA, binding=bind, method_manifest_sha256=lab.digest(lab._manifest()),
                requested_methods=sorted(set(required)), duplicate_packets=duplicates, tasks=tasks)
    return dict(plan, plan_sha256=lab.digest(plan))


def _validate_plan(card, plan):
    import lab_capabilities as lab
    if (not isinstance(plan, dict) or plan.get("schema") != SCHEMA
            or plan.get("binding") != lab.binding(card)
            or plan.get("method_manifest_sha256") != lab.digest(lab._manifest())
            or plan.get("plan_sha256") != lab.digest({k:v for k,v in plan.items() if k != "plan_sha256"})):
        raise ValueError("Invalid or stale obligation plan")
    tasks = plan.get("tasks", [])
    if not isinstance(tasks, list) or len({t["id"] for t in tasks}) != len(tasks):
        raise ValueError("Duplicate or invalid obligation identity")
    for t in tasks:
        if t["id"] != _id(lab, plan["binding"], t["kind"], t["method_id"], t["payload_sha256"]):
            raise ValueError("Obligation identity mismatch")
        if t["ready"] and lab.digest(t["payload"]) != t["payload_sha256"]:
            raise ValueError("Obligation payload mismatch")


def run_plan(card, plan):
    """Mandatory dispatcher. Never consults model preference or tool selection."""
    import lab_capabilities as lab
    _validate_plan(card, plan)
    outputs = []
    for task in plan["tasks"]:
        if not task["ready"]:
            # An invalid supplied packet is reported, not silently deleted.
            if task["kind"] == "packet":
                outputs.append(dict(schema=lab.VERSION, method_id=task["method_id"],
                                    status="blocked", invoked=False, reason=task["reason"], result=None,
                                    obligation_id=task["id"], strategy_scores_changed=False,
                                    implementation_allowed=False))
            continue
        payload = task["payload"]
        if task["kind"] == "automatic":
            row = lab._execute(task["method_id"], payload["inputs"], plan["binding"],
                               payload["basis"], payload["provenance"])
        elif task["kind"] == "packet":
            row = lab.execute_request(card, payload)
        else:
            raise ValueError("Unknown ready obligation type")
        outputs.append(dict(row, obligation_id=task["id"]))
    return outputs


def _receipt_ok(lab, plan, task, row):
    if (row.get("invoked") is not True or row.get("status") not in
            ("calculated", "documentary", "abstained")
            or row.get("binding") != plan["binding"]
            or row.get("method_id") != task["method_id"]
            or row.get("methods_sha256") != plan["method_manifest_sha256"]
            or row.get("inputs") != task["payload"]["inputs"]
            or row.get("input_sha256") != lab.digest(task["payload"]["inputs"])
            or row.get("input_basis") != task["payload"]["basis"]
            or row.get("result_sha256") != lab.digest(row.get("result"))):
        return False
    if task["kind"] == "packet":
        if row.get("provenance") != {"kind":"explicit_assumptions",
                                     "packet_sha256":task["payload_sha256"]}:
            return False
    elif row.get("provenance") != task["payload"]["provenance"]:
        return False
    raw = row.get("result") or {}
    if not isinstance(raw, dict):
        return False
    if not (raw.get("id") == task["method_id"] and raw.get("status") == row["status"]
            and raw.get("input_basis") != "synthetic_fixture"
            and row.get("implementation_allowed") is False
            and row.get("strategy_scores_changed") is False):
        return False
    # Recompute the actual legacy operator, so a valid-looking receipt with
    # a modified result and freshly computed hash still cannot close a task.
    return raw == decision_lab.execute(task["method_id"], task["payload"]["inputs"])


def audit_plan(card, plan, executions):
    """Account per obligation, not just tool names or claimed success.

    This checks local executor receipts, not an independent scientific review.
    The persisted dossier research_trace binds the entire report.
    """
    import lab_capabilities as lab
    _validate_plan(card, plan)
    if not isinstance(executions, list):
        raise ValueError("Execution receipts must be a list")
    by_id = {}
    errors = []
    expected = {t["id"] for t in plan["tasks"]}
    for row in executions:
        key = row.get("obligation_id") if isinstance(row, dict) else None
        if key not in expected or key in by_id:
            errors.append("Unexpected or duplicate receipt")
        else:
            by_id[key] = row
    records, research_tasks = [], []
    replay_verified = 0
    for t in plan["tasks"]:
        key, row = t["method_id"], by_id.get(t["id"])
        reason = t["reason"]
        if not t["ready"]:
            state = "blocked" if t["kind"] == "packet" else "needs_inputs"
            if row and row.get("invoked"):
                errors.append("Execution without ready inputs")
        elif row is None:
            state, reason = "not_executed", "Ready mandatory calculation has no execution receipt"
        else:
            try:
                valid = _receipt_ok(lab, plan, t, row)
            except (ValueError, KeyError, TypeError, ArithmeticError, RecursionError):
                valid = False
            if not valid:
                state, reason = "invalid_receipt", row.get("reason") or "Receipt does not match the bound obligation"
            elif row["status"] == "abstained":
                replay_verified += 1
                state, reason = "abstained", (row.get("result") or {}).get("reason") or "Scientific precondition failed"
            else:
                replay_verified += 1
                state, reason = "executed_conditional", None
        records.append(dict(id=t["id"], method_id=key, kind=t["kind"], ready=t["ready"],
                            status=state, reason=reason, payload_sha256=t["payload_sha256"],
                            result_sha256=(row or {}).get("result_sha256") if state=="executed_conditional" else None))
        if state != "executed_conditional" and key in decision_lab.METHODS:
            g = guide(key)
            research_tasks.append(dict(id="lab:"+t["id"], obligation_id=t["id"],
                method_id=key, owner=lab._owner(key), binding=deepcopy(plan["binding"]),
                allowed_domains=g["allowed_domains"],
                question=g["question"], required_inputs=g["required_inputs"],
                target_sources=g["acquisition_sources"], applicability=g["applicability"],
                prohibited_inference=g["prohibited_inference"],
                reason=reason, adapter_requirements=AUTO_NEEDS.get(key,[]) if t["kind"]=="automatic" else [],
                task_kind="retry_calculation" if state in ("not_executed","invalid_receipt") else "acquire_or_review_inputs",
                automatic_external_action=False))
    counts = dict(Counter(r["status"] for r in records))
    fulfilled = counts.get("executed_conditional",0)
    ready = sum(t["ready"] for t in plan["tasks"])
    # Both gates remain explicit; missing data cannot be masked by "all ready ran".
    ready_fulfilled = sum(r["ready"] and r["status"]=="executed_conditional" for r in records)
    return dict(schema=SCHEMA, binding=deepcopy(plan["binding"]), plan_sha256=plan["plan_sha256"],
        required_count=len(records), ready_count=ready, fulfilled_count=fulfilled,
        open_count=len(records)-fulfilled, counts=counts, duplicate_packets=plan["duplicate_packets"],
        ready_calculations_completed=ready==ready_fulfilled and not errors,
        calculation_obligations_completed=len(records)==fulfilled and not errors,
        integrity_errors=errors, replay_verified_count=replay_verified,
        tasks=records, research_tasks=research_tasks,
        scientific_obligations_closed=False, implementation_allowed=False)
