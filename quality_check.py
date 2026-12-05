"""Audit typed references and route admission against the same frozen packet."""
from collections import defaultdict
import hashlib
import json

from run_evidence import QUALIFIED_REVIEW, qualified_gate, threshold


VERSION = "evidence-graph/2"
# Each result field has an explicit namespace. A source, record and knowledge
# node can share a raw ID (e.g. a materialized ClaimVersion and its projection).
REFERENCE_TYPES = {
    "evidence_ids": (("r:", None), ("s:", None)),
    "observation_ids": (("r:", ("observation",)),),
    "admitted_claim_ids": (("r:", ("admitted_claim_version",)),),
    "contested_claim_ids": (("r:", ("admitted_claim_version",)),),
    "attributed_evidence_ids": (("r:", ("attestation",)),),
    "inactive_claim_ids": (("k:", ("ClaimVersion",)),),
    "binding_ids": (("k:", ("ParameterBinding",)),),
    "stale_financial_ids": (("k:", ("ParameterBinding", "Calculation")),),
    "unbound_calculation_ids": (("k:", ("Calculation",)),),
    "calculation_id": (("k:", ("Calculation",)),),
    "assumption_id": (("p:", None),),
}
# Diagnostic references must resolve, but describing a retired claim is
# different from using it to support a decision.
SUPPORT_FIELDS = {"evidence_ids", "observation_ids", "admitted_claim_ids",
                  "binding_ids", "calculation_id", "assumption_id"}
INACTIVE = {"stale", "disputed", "conflict", "contested", "withdrawn", "retracted",
            "superseded", "withheld", "insufficient", "rejected"}


def digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _threshold_supported(result, assumption, scope):
    if (scope is None or not assumption or assumption.get("scope") != scope
            or assumption.get("kind") != "route_threshold" or not result.get("assumption_id")
            or result.get("state") != "conditional" or result.get("reason") != "meets_threshold"):
        return False
    try:
        derived = threshold(assumption)
    except (ValueError, KeyError, TypeError):
        return False
    return derived["status"] == "meets_threshold" and derived == result.get("calculation")


def verify(packet, results, domains, tasks=(), *, scope=None):
    domains = tuple(domains)
    nodes, metadata, edges, metrics = {}, {}, [], {}
    faults, flags, blockers, bad_refs = set(), set(), set(), set()
    support_parents, used = defaultdict(set), defaultdict(set)
    tasks = list(tasks)

    def add(key, kind, state, data):
        if key in nodes:
            faults.add("duplicate:" + key)
        nodes[key] = dict(id=key, type=kind, state=state)
        metadata[key] = data

    def edge(parent, child, relation, *, supports=False):
        edges.append([parent, child, relation])
        if supports:
            support_parents[child].add(parent)

    for source in packet["sources"]:
        add("s:" + source["id"], "source", source["integrity"], source)
    for record in packet["records"]:
        key = "r:" + record["id"]
        add(key, "record", record.get("status"), record)
        edge("s:" + record["source_id"], key, "origin", supports=True)
    for item in packet.get("knowledge", []):
        key = "k:" + item["id"]
        add(key, item["kind"], item["status"], item)
        for dep in item.get("dependencies", []):
            if (not isinstance(dep, dict) or not isinstance(dep.get("parent"), str)
                    or not dep["parent"].strip() or not isinstance(dep.get("relation"), str) or not dep["relation"]):
                faults.add("malformed:" + key + "/dependencies")
                continue
            parent = dep["parent"]
            edge(parent if parent.startswith("s:") else "k:" + parent, key, dep["relation"],
                 supports=dep["relation"] not in ("refute", "cites_unverified", "context_only"))
        if item["status"] in INACTIVE:
            flags.add(key)
        projection = "r:" + item["id"]
        if item["kind"] == "ClaimVersion" and metadata.get(projection, {}).get("kind") == "admitted_claim_version":
            edge(key, projection, "projection", supports=True)
    assumption = packet.get("assumptions")
    if assumption:
        key = assumption.get("revision_id") if assumption.get("kind") == "saved_projection" else digest(assumption)
        if key:
            add("p:" + key, "assumption", "conditional", assumption)

    add("audit", "audit", "review", {})
    outputs = dict(results)
    for task in tasks:
        if task["domain"] != "audit" and task["result"] and task["status"] in ("accepted", "reused"):
            outputs[task["domain"]] = json.loads(task["result"])
    for domain, output in outputs.items():
        key = "a:" + domain
        state = output.get("state")
        add(key, "agent", state or "argument", output)
        edge(key, "audit", "submitted")
        metrics[domain] = dict(hash=digest(output), values=output)
        if state in ("disputed", "adverse_review", "blocked"):
            flags.add(domain)
        for field, raw in output.items():
            if field not in REFERENCE_TYPES:
                continue
            single = field in ("calculation_id", "assumption_id")
            if (single and not isinstance(raw, str)) or (not single and not isinstance(raw, list)):
                faults.add("malformed:" + key + "/" + field)
                continue
            for value in ([raw] if single else raw):
                if not isinstance(value, str) or not value.strip():
                    faults.add("malformed:" + key + "/" + field)
                    continue
                choices = [prefix + value for prefix, kinds in REFERENCE_TYPES[field]
                           if prefix + value in nodes and
                           (kinds is None or metadata[prefix + value].get("kind") in kinds)]
                if len(choices) != 1:
                    faults.add(("ambiguous:" if choices else "unresolved:") + key + "/" + field + "/" + value)
                    bad_refs.add(value)
                    edge("?:" + value, key, field)
                    continue
                ref = choices[0]
                edge(ref, key, field)
                if domain in domains and field in SUPPORT_FIELDS:
                    used[domain].add(ref)
                    if field == "evidence_ids" and state == "supported" and domain in QUALIFIED_REVIEW:
                        review = metadata[ref]
                        if scope is None or not qualified_gate(review, domain, scope) or review.get("value") is not True:
                            blockers.add("scope_or_gate:" + domain + "/" + ref)
        if domain in ("support_case", "challenge_case"):
            for field in ("premises", "verified_blockers", "missing_or_contested"):
                for parent in output.get(field, []):
                    edge("a:" + parent, key, field)

    for task in tasks:
        if task["domain"] in outputs:
            for dep in json.loads(task["deps"]):
                edge("a:" + dep, "a:" + task["domain"], "requires")
    for parent, child, relation in edges:
        if parent not in nodes or child not in nodes:
            message = parent + "→" + child
            flags.add(message)
            faults.add(message)
            bad_refs.add((parent if parent not in nodes else child).split(":", 1)[-1])

    missing = [d for d in domains if d not in outputs]
    for domain in domains:
        output = outputs.get(domain, {})
        if domain == "economics":
            closed = _threshold_supported(output, assumption, scope)
        else:
            closed = output.get("state") == "supported" and bool(output.get("evidence_ids"))
        if not closed:
            blockers.add("gate:" + domain + "/" + str(output.get("state", "unexecuted")))
        # Check all ancestors of support actually used by this domain once.
        pending, seen = list(used[domain]), set()
        while pending:
            ref = pending.pop()
            if ref in seen or ref not in nodes:
                continue
            seen.add(ref)
            node, data = nodes[ref], metadata[ref]
            if node["type"] == "source" and node["state"] != "verified":
                faults.add("unverified:" + ref)
            if (node["state"] in INACTIVE or data.get("status") in INACTIVE
                    or data.get("valid_at_cutoff") is False):
                blockers.add("inactive:" + domain + "/" + ref)
            if scope is not None:
                if node["type"] in ("ParameterBinding", "ClinicalCohort", "Calculation") and data.get("assessment_scope") != scope:
                    blockers.add("scope:" + domain + "/" + ref)
                if node["type"] == "assumption" and data.get("kind") == "route_threshold" and data.get("scope") != scope:
                    blockers.add("scope:" + domain + "/" + ref)
                if node["type"] == "record" and data.get("domain", domain) != domain:
                    blockers.add("domain:" + domain + "/" + ref)
            pending.extend(support_parents[ref] - seen)

    integrity = not faults
    if not integrity:
        blockers.add("integrity")
    ready = bool(domains) and integrity and not blockers
    state = "incomplete" if missing or faults or flags else "linked"
    nodes["audit"]["state"] = state
    return dict(version=VERSION, nodes=list(nodes.values()), edges=edges, metrics=metrics, missing=missing,
                flags=sorted(flags), faults=sorted(faults), dangling_refs=sorted(bad_refs), state=state,
                integrity_valid=integrity, admission_ready=ready, admission_blockers=sorted(blockers),
                fingerprint=digest([VERSION, scope, digest(packet), nodes, edges, metrics, sorted(faults), sorted(blockers)]))


def apply_admission(result, audit):
    """Keep the partial report and verified adverse decisions, fail closed for promotion."""
    ready = bool(audit and audit.get("integrity_valid") is True and audit.get("admission_ready") is True)
    if result["disposition"] == "shortlist_for_review" and not ready:
        reason = "audit_integrity_failure" if not audit or not audit.get("integrity_valid") else "audit_open_gate"
        result.update(disposition="request_expert", stop_reason=reason)
    result["admission_ready"] = ready
    return result
