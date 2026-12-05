"""Operational lab receipts, separate from admitted scientific evidence."""
from __future__ import annotations

import re

from .contracts import digest
from .instructions import required_methods


def validate_required_packets(request):
    packets = request["scope"].get("lab_required_packets", [])
    methods = set(required_methods(request))
    if not isinstance(packets, list) or len(packets) > 16:
        raise ValueError("A bounded required-packet list is required")
    for row in packets:
        if (not isinstance(row, dict) or set(row) != {"method_id", "packet_sha256"}
                or row["method_id"] not in methods or not isinstance(row["packet_sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", row["packet_sha256"])):
            raise ValueError("Invalid mandatory calculation packet identity")
    return packets


def verified_execution(request, tool, result, result_hash, domain):
    """Replay a prebound legacy operator; never manufacture source evidence."""
    if not isinstance(tool, str) or not tool.startswith("lab.") or not isinstance(result, dict) or result.get("status") != "ok":
        return None
    import decision_lab
    import lab_capabilities as lab
    import lab_method_guides
    row = result.get("data") or {}
    if not isinstance(row, dict):
        return None
    try:
        key = row["method_id"]
        if (key not in decision_lab.METHODS or tool != "lab."+key.lower().replace("-", "_")
                or domain not in lab_method_guides.guide(key)["allowed_domains"]
                or row.get("schema") != lab.VERSION or row.get("invoked") is not True
                or row.get("binding") != request["scope"].get("lab_binding")
                or not isinstance(row.get("binding"), dict)
                or row["binding"].get("as_of") != request["scope"]["as_of"]
                or row.get("methods_sha256") != lab.digest(lab._manifest())
                or row.get("status") not in {"calculated", "documentary"}
                or row.get("strategy_scores_changed") is not False
                or row.get("implementation_allowed") is not False):
            return None
        lab._basis(row["input_basis"])
        if not isinstance(row["inputs"], dict):
            return None
        packet = dict(schema=lab.REQUEST, binding=row["binding"], method_id=key,
                      inputs=row["inputs"], basis=row["input_basis"])
        packet_hash = lab.digest(packet)
        if (row.get("provenance") != {"kind": "explicit_assumptions", "packet_sha256": packet_hash}
                or row.get("input_sha256") != lab.digest(row["inputs"])
                or row.get("result_sha256") != lab.digest(row.get("result"))
                or not isinstance(row.get("result"), dict)
                or row["result"].get("status") != row["status"]
                or row["result"].get("id") != key
                or row.get("result") != decision_lab.execute(key, row["inputs"])):
            return None
        identity = digest([row["binding"], key, row["input_sha256"], packet_hash])
        return dict(id=identity, method_id=key, domain=domain, binding=row["binding"],
                    packet_sha256=packet_hash, input_sha256=row["input_sha256"],
                    result_sha256=row["result_sha256"], artifact_hash=result_hash,
                    status="replay_verified_conditional", scientific_evidence=False)
    except (ValueError, KeyError, TypeError, ArithmeticError, RecursionError):
        return None


def coverage(state):
    """Re-read and replay persisted artifacts before accepting a completion gate."""
    methods = required_methods(state["request"])
    packets = validate_required_packets(state["request"])
    # Called by the engine only after replaying actual artifacts; user-supplied
    # statuses in request.scope or a source can never supply these rows.
    rows = state.get("_verified_method_executions", [])
    packet_methods = {p["method_id"] for p in packets}
    tasks = []
    for packet in packets:
        found = any(r["method_id"] == packet["method_id"] and r["packet_sha256"] == packet["packet_sha256"] for r in rows)
        tasks.append(dict(packet, status="executed_conditional" if found else "open"))
    for key in methods:
        if key not in packet_methods:
            found = any(r["method_id"] == key for r in rows)
            tasks.append(dict(method_id=key, packet_sha256=None,
                              status="executed_conditional" if found else "open"))
    # Identical requests are one obligation; different scenarios stay separate.
    unique = {digest(row): row for row in tasks}
    tasks = list(unique.values())
    return dict(required_count=len(tasks), fulfilled_count=sum(t["status"] == "executed_conditional" for t in tasks),
                open_count=sum(t["status"] == "open" for t in tasks), tasks=tasks,
                scientific_validation=False)
