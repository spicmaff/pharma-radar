"""Pure adapters for legacy PHARMA RADAR data and an opt-in MCP service.

Importing this module never imports store, decision_hub, run_core, MCP, or a model.
A legacy report is context for new work; it is not admitted scientific evidence.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, time, timezone
from urllib.parse import urlsplit

ADAPTER_SCHEMA = "pharma-orchestra-adapter/1"
REQUIRED_DOMAINS = (
    "identity", "clinical", "safety", "literature", "regulatory", "competition",
    "need", "market", "rights", "production", "funding", "economics", "novelty",
)
_DOMAIN_ALIASES = {"cmc": "production", "population": "need", "patents": "rights"}
_GAP_DOMAINS = {
    "contrast": "clinical", "benefit": "clinical", "benefit_risk": "safety",
    "safety_counts": "safety", "ru_alternative": "competition", "access": "funding",
    "rights": "rights", "site": "production", "forecast": "economics",
    "regulatory_path": "regulatory", "novelty": "novelty",
    "registry_unavailable": "clinical", "protocol_verification": "clinical",
    "cohort_unverified": "clinical", "mixed_indications": "clinical",
    "regimen_identity": "identity", "dose_levels_unresolved": "identity",
    "source_url": "identity", "discovery_coverage": "literature",
    "primary_publication": "literature", "incomplete_search": "literature",
    "safety_evidence": "safety", "candidate_safety_missing": "safety",
    "safety_comparison_unavailable": "safety", "regulatory_scope": "regulatory",
    "eu_indication": "regulatory", "cohort_scope": "clinical",
}
_PRIVATE = {"private", "confidential", "restricted"}
_STATES = {"archived", "stale", "retracted", "withdrawn", "superseded", "unavailable",
           "source_verified", "verified", "accepted", "disputed", "synthetic"}


def _copy(value, label="value", *, byte_limit=8_000_000):
    """Reject non-JSON values and non-finite numbers; do not retain mutable aliases."""
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(label + " must be finite JSON data") from exc
    if len(encoded.encode("utf-8")) > byte_limit:
        raise ValueError(label + " exceeds adapter size limit")
    return json.loads(encoded)


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(label + " must be an object")
    # The local dossier service persists candidate cards up to 32 MiB.
    # Model prompts, reports, packets and external handoffs retain their own caps.
    return _copy(value, label, byte_limit=32*1024*1024 if label=="card" else 8_000_000)


def _dict(value):
    return value if isinstance(value, dict) else {}


def _text(value, maximum=4000):
    if not isinstance(value, str) or not value.strip():
        return None
    if len(value) > maximum:
        raise ValueError("Text exceeds adapter field limit")
    return value.strip()


def _strings(value):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(v.strip() for v in value if isinstance(v, str) and v.strip()))


def _mode(value):
    if not isinstance(value, str) or value.upper() not in ("FAST", "FULL", "DEEP"):
        raise ValueError("mode must be FAST, FULL or DEEP")
    return value.upper()


def _cutoff(value):
    if not isinstance(value, str):
        raise ValueError("An explicit ISO as_of cutoff is required")
    try:
        if len(value) == 10:
            return date.fromisoformat(value).isoformat()
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            raise ValueError("Naive time")
        return instant.isoformat()
    except ValueError as exc:
        raise ValueError("as_of must be an ISO date or timezone-aware timestamp") from exc


def _instant(value):
    normalized = _cutoff(value)
    if len(normalized) == 10:
        return datetime.combine(date.fromisoformat(normalized), time.max, timezone.utc)
    return datetime.fromisoformat(normalized).astimezone(timezone.utc)


def _known_by(row, cutoff):
    # Unknown availability remains unknown. Explicit future or malformed
    # knowledge-time metadata cannot pass a historical handoff.
    for key in ("available_at", "captured_at", "published_at", "retrieved_at"):
        value = row.get(key)
        if value is not None:
            try:
                if _instant(value) > cutoff:
                    return False
            except ValueError:
                return False
    return True


def _classification(row, inherited="unclassified"):
    """Public needs consistent source labels; a parent can only add restriction."""
    explicit = [row[k] for k in ("classification", "access") if k in row]
    if any(v in _PRIVATE for v in explicit if isinstance(v, str)):
        return "private"
    if explicit and all(isinstance(v, str) and v == "public" for v in explicit):
        return "public"
    # Missing, unknown, conflicting or malformed labels never inherit public.
    # Private containers may restrict an otherwise unclassified reference.
    return "private" if isinstance(inherited, str) and inherited in _PRIVATE else "unclassified"


def _domain(code, fallback="clinical"):
    code = str(code or "")
    if code in _GAP_DOMAINS:
        return _GAP_DOMAINS[code]
    if "safety" in code:
        return "safety"
    if "literature" in code or "publication" in code or "paper" in code:
        return "literature"
    if "economic" in code or "forecast" in code:
        return "economics"
    return fallback


def _reference(row, inherited="unclassified", origin="legacy_card"):
    """Project provenance only; legacy admission is deliberately not carried across."""
    if not isinstance(row, dict):
        return None
    nested = _dict(row.get("source"))
    raw = dict(nested, **row)
    url = _text(raw.get("url") or raw.get("source_url"), 4096)
    ident = _text(raw.get("id") or raw.get("source_id") or raw.get("observation_id"), 512)
    sha = raw.get("sha256") or raw.get("hash") or raw.get("source_snapshot_sha256")
    sha = sha.lower() if isinstance(sha, str) and re.fullmatch(r"[a-fA-F0-9]{64}", sha) else None
    if not any((url, ident, sha)):
        return None
    if ident is None:
        key = json.dumps([url, sha, raw.get("source_version")], ensure_ascii=False, sort_keys=True)
        ident = "legacy-ref-" + hashlib.sha256(key.encode()).hexdigest()[:20]
    item = {
        "id": ident, "url": url, "sha256": sha,
        "classification": _classification(raw, inherited),
        "status": "unverified", "verification_required": True, "origin": origin,
    }
    # Keep date axes separate. A bare date/source_version never proves availability.
    for target, keys in {
        "available_at": ("available_at",),
        "captured_at": ("captured_at", "captured", "archive_captured"),
        "published_at": ("published_at", "publication_time"),
        "event_at": ("event_at", "event_time", "effective_date"),
        "legacy_date": ("date",),
        "version": ("source_version", "version"),
        "locator": ("locator", "source_span"),
        "provider": ("provider",),
    }.items():
        value = next((raw.get(k) for k in keys if raw.get(k) is not None), None)
        if isinstance(value, str) and value:
            item[target] = _text(value)
    if "provider" not in item and isinstance(raw.get("source"), str):
        item["provider"] = _text(raw["source"], 200)
    old_state = raw.get("source_state") or raw.get("status")
    if isinstance(old_state, str) and old_state in _STATES:
        item["source_state"] = old_state
    if raw.get("synthetic") is True or raw.get("basis") == "synthetic" or origin == "closed_fixture":
        item["synthetic"] = True
    return item


def _references(groups, inherited="unclassified", origin="legacy_card"):
    found, seen = [], set()
    for rows in groups:
        if not isinstance(rows, list):
            continue
        for row in rows:
            ref = _reference(row, inherited, origin)
            if ref is None:
                continue
            # Multiple versions of the same URL stay distinct.
            key = (ref["id"], ref["url"], ref["sha256"], ref.get("version"),
                   ref.get("captured_at"), ref["classification"], ref.get("source_state"))
            if key not in seen:
                seen.add(key)
                found.append(ref)
    return found


def _set_seed_sources(request, sources):
    """Keep all distinct versions for audit and bound only the research seed list."""
    from .contracts import MAX_SEED_SOURCES, digest
    if len(sources) <= MAX_SEED_SOURCES:
        request["seed_sources"] = sources
        return request
    private_urls = {row["url"] for row in sources if row["url"] and row["classification"] == "private"}
    representatives, remaining, providers = [], [], set()
    for row in sources:
        # A private duplicate may lie outside the bounded list.
        if row["classification"] == "public" and row["url"] in private_urls:
            continue
        host = (row.get("url") or "").partition("://")[2].split("/", 1)[0].casefold()
        provider = row.get("provider") or host
        if provider and provider not in providers:
            representatives.append(row)
            providers.add(provider)
        else:
            remaining.append(row)
    selected = (representatives + remaining)[:MAX_SEED_SOURCES]
    request["seed_sources"] = selected
    # This local inventory is outside engine scope; the independent contract
    # normalizer sends only seed_sources to the engine.
    request["seed_source_inventory"] = dict(
        schema="research-seed-inventory/1", selection="first_per_provider_then_original_order",
        total=len(sources), selected=len(selected), deferred=len(sources)-len(selected),
        source_sha256=digest(sources), selected_sha256=digest(selected), references=sources)
    return request


def _gap(code, domain, reason, **extra):
    return dict(code=code, domain=domain, reason=reason, status="unverified",
                evidence_refs=[], **extra)


def _card_gaps(card, scope, sources):
    research = _dict(card.get("research_scope"))
    gaps = []
    for field in ("population", "comparator", "outcomes"):
        if not scope[field]:
            gaps.append(_gap("scope_" + field, "clinical",
                "The legacy dossier does not define the requested " + field + "; do not infer it from a broad indication."))
    for protocol in scope.get("protocols", []):
        if not re.fullmatch(r"NCT[0-9]{8}", protocol["id"]):
            gaps.append(_gap("protocol_identifier_invalid", "identity",
                "A legacy protocol identifier is not an exact NCT; do not normalize it without source evidence.",
                protocol_id=protocol["id"]))
    for row in research.get("unknowns") or []:
        if isinstance(row, dict) and _text(row.get("code")):
            gaps.append(_gap(row["code"], _domain(row["code"]),
                _text(row.get("text")) or "Legacy scope requires verification.",
                protocol_id=_text(row.get("nct"), 100)))
    plan = _dict(card.get("research_plan"))
    for row in plan.get("remaining") or []:
        if isinstance(row, dict) and _text(row.get("code")):
            gaps.append(_gap(row["code"], _domain(row["code"]),
                _text(row.get("text")) or "The previous bounded follow-up left this question open.",
                protocol_id=_text(row.get("nct"), 100)))
    quantitative = _dict(card.get("quantitative_analysis"))
    notes = quantitative.get("gaps") if isinstance(quantitative.get("gaps"), list) else []
    for i, code in enumerate(_strings(quantitative.get("gap_codes"))):
        gaps.append(_gap(code, _domain(code),
            _text(notes[i]) if i < len(notes) and _text(notes[i]) else "Quantitative input remains unverified."))
    gates = _dict(_dict(card.get("policy")).get("evidence_gates"))
    for code, gate in gates.items():
        gate = _dict(gate)
        if gate.get("status") in ("unknown", "disputed", "unavailable", "blocked", "conditional"):
            gaps.append(_gap("legacy_gate_" + code, _domain(code),
                "Legacy route gate remains " + gate["status"] + "; the adapter cannot admit evidence.",
                legacy_status=gate["status"]))
    economy = _dict(card.get("economics"))
    if economy.get("illustrative") is True or economy.get("status") == "illustrative" or economy.get("basis") in ("illustrative", "synthetic"):
        gaps.append(_gap("illustrative_economics", "economics",
            "The supplied scenario is illustrative, not an observed market forecast."))
    if not sources:
        gaps.append(_gap("source_references_missing", "identity",
            "No reusable source reference is present; source discovery is required."))
    existing = {g["domain"] for g in gaps}
    for domain in REQUIRED_DOMAINS:
        if domain not in existing:
            gaps.append(_gap("legacy_reverification_" + domain, domain,
                "Recheck scope and primary sources before using legacy " + domain + " evidence."))
    unique = {}
    for gap in gaps:
        unique.setdefault((gap["code"], gap["domain"], gap.get("protocol_id")), gap)
    return list(unique.values())


def request_from_card(card: dict, mode: str = "DEEP") -> dict:
    """Create a local research request without importing a business decision as fact.

    Broad disease labels are retained as indication; they do not fill population.
    context.comparator is a legacy Boolean role indicator and is never a comparator.
    An explicit daily cutoff is mandatory, including for old cards. Exact time
    cutoffs are rejected rather than silently broadened to a whole day.
    """
    card = _object(card, "card")
    research = _dict(card.get("research_scope"))
    query = _dict(research.get("query"))
    old_candidate = _dict(research.get("candidate"))
    candidate = {
        "id": _text(old_candidate.get("key") or card.get("key") or card.get("id"), 512),
        "name": _text(old_candidate.get("name") or card.get("name"), 1000),
        "kind": _text(old_candidate.get("kind") or card.get("modality") or card.get("kind"), 100),
        "identity_class": _text(old_candidate.get("identity_class"), 100) or "unresolved",
    }
    if not candidate["id"] and not candidate["name"]:
        raise ValueError("A candidate identifier or name is required")
    if not candidate["name"]:
        candidate["name"] = candidate["id"]
        candidate["name_origin"] = "identifier_only_not_scientific_name"
    explicit = _dict(card.get("scope"))
    as_of = _cutoff(query.get("end") or query.get("as_of") or explicit.get("as_of")
                    or card.get("as_of") or _dict(card.get("evidence")).get("as_of"))
    if len(as_of) != 10:
        raise ValueError("This engine requires an explicit daily cutoff; an exact instant must not be rounded to a later day boundary")
    scope = {
        "population": _text(explicit.get("population") or card.get("population")),
        "intervention": _text(explicit.get("intervention")) or candidate["name"],
        "comparator": _text(explicit.get("comparator") or card.get("comparator")),
        "outcomes": _strings(explicit.get("outcomes") or card.get("outcomes")),
        "as_of": as_of,
        "indication": _text(query.get("indication")),
        "conditions": _strings(research.get("conditions") or card.get("conditions")),
        "territories": _strings(query.get("countries")),
        "protocols": [], "nct_ids": [],
    }
    from .scope_contracts import capability_context
    scope["agent_capability_registry"] = capability_context()
    if "agent_research" in card:
        from agent_research import planning_context
        scope["agent_research"] = planning_context(card)
    # Requirements are controller data. No model or persisted status string
    # can declare these calculations executed on this new research run.
    from .instructions import required_methods_from_card
    required_methods = required_methods_from_card(card)
    if required_methods:
        scope["lab_required_methods"] = required_methods
    if card.get("lab_requests"):
        from .contracts import digest
        from lab_capabilities import binding
        scope["lab_binding"] = binding(card)
        scope["lab_required_packets"] = [{"method_id": p["method_id"], "packet_sha256": digest(p)}
                                          for p in card["lab_requests"]]
    statuses = _dict(research.get("cohort_status"))
    conditions = _dict(research.get("study_conditions"))
    names = _dict(research.get("protocol_names"))
    for nct in _strings(research.get("ncts") or card.get("ncts")):
        if re.fullmatch(r"NCT[0-9]{8}", nct):
            scope["nct_ids"].append(nct)
        scope["protocols"].append(dict(id=nct, cohort_status=_text(statuses.get(nct), 100) or "unverified",
            conditions=_strings(conditions.get(nct)), intervention_names=_strings(names.get(nct))))
    papers = _dict(card.get("papers"))
    groups = [research.get("sources"), card.get("inputs"), papers.get("sources"), papers.get("papers")]
    for section in _dict(card.get("industry")).values():
        if isinstance(section, dict):
            groups.append(section.get("sources"))
    sources = _references(groups)
    request = {
        "question": _text(query.get("question") or card.get("question"), 5000)
                    or "Review the evidence, unresolved questions and limitations for this candidate.",
        "candidate": candidate, "scope": scope, "mode": _mode(mode), "classification": "private",
        "required_domains": list(REQUIRED_DOMAINS), "initial_gaps": _card_gaps(card, scope, sources),
    }
    return _set_seed_sources(request, sources)


def request_from_packet(packet: dict, request: dict | None = None, mode: str = "DEEP") -> dict:
    """Read an already exported run_core packet; never open its database."""
    packet = _object(packet, "packet")
    request = _object(request or {}, "request")
    previous_scope = _dict(request.get("scope"))
    asset = _text(packet.get("asset_id"), 512)
    if not asset or previous_scope.get("asset_id") not in (None, asset):
        raise ValueError("Frozen packet and requested asset do not match")
    if packet.get("source_mode") not in ("stored_dossier", "closed_fixture"):
        raise ValueError("Unsupported frozen packet source_mode")
    cutoff = _cutoff(request.get("cutoff") or previous_scope.get("as_of") or packet.get("historical_cutoff"))
    population = _text(previous_scope.get("population"))
    if population == "unspecified":
        population = None
    card = {
        "key": asset, "name": packet.get("title") or asset,
        "scope": {"population": population, "as_of": cutoff},
        "research_scope": {"query": {
            "question": request.get("question"), "end": cutoff,
            "indication": previous_scope.get("indication") or packet.get("indication"),
            "countries": [previous_scope["territory"]] if previous_scope.get("territory") else [],
        }},
    }
    result = request_from_card(card, mode)
    sources = _references([packet.get("sources")],
        inherited=_classification(packet), origin=packet["source_mode"])
    _set_seed_sources(result, sources)
    result["initial_gaps"] = _card_gaps(card, result["scope"], sources)
    # Assumptions, gate_review records, reviews and decisions are not imported as facts.
    return result


def attach_result(card: dict, report: dict) -> dict:
    """Attach an isolated copy. No clinical/policy/metric field is recalculated."""
    result = _object(card, "card")
    attached = _object(report, "report")
    attached["_adapter"] = {
        "schema": ADAPTER_SCHEMA, "admission": "context_only",
        "business_decision_updated": False, "independent_review_required": True,
    }
    result["orchestra"] = attached
    return result


def run_core_attachment(report: dict) -> dict:
    """Reviewable sidecar export, not an accepted rk_task or a gate_review."""
    report = _object(report, "report")
    encoded = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return dict(schema="orchestra-run-core-sidecar/1", admission="context_only",
        report_sha256=hashlib.sha256(encoded.encode()).hexdigest(), report=report,
        creates_tasks=False, accepts_claims=False, review_required=True)


def _public_reference(url):
    """Conservative canonical IDs only: no arbitrary query, fragment or redirect URL."""
    if not isinstance(url, str) or any(ord(c) < 33 for c in url):
        return None
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.query
                or parsed.fragment or parsed.port is not None or not parsed.hostname):
            return None
    except ValueError:
        return None
    host = parsed.hostname.lower()
    patterns = {
        "clinicaltrials.gov": (r"/(?:study|api/v2/studies)/(NCT[0-9]{8})/?", "ClinicalTrials.gov"),
        "pubmed.ncbi.nlm.nih.gov": (r"/([1-9][0-9]{0,8})/?", "PubMed"),
        "pmc.ncbi.nlm.nih.gov": (r"/articles/(PMC[1-9][0-9]{0,9})/?", "PMC"),
        "europepmc.org": (r"/article/(?:MED/([1-9][0-9]{0,9})|PMC/(PMC[1-9][0-9]{0,9}))/?", "EuropePMC"),
        "arxiv.org": (r"/abs/([0-9]{4}\.[0-9]{4,5}(?:v[1-9][0-9]*)?)/?", "arXiv"),
    }
    rule = patterns.get(host)
    match = re.fullmatch(rule[0], parsed.path) if rule else None
    if not match:
        return None
    return dict(url="https://" + host + parsed.path, provider=rule[1],
                record_id=next(group for group in match.groups() if group is not None))


def external_handoff(request: dict, state: dict | None = None) -> dict:
    """Build a local, manually reviewable public-only handoff. No external call occurs.

    Free-text questions, candidate names, hypotheses, financial scenarios, model
    output, source text and private IDs are intentionally outside this contract.
    Newly added fields cannot silently become an egress channel.
    """
    request = _object(request, "request")
    state = _object(state or {}, "state")
    cutoff = _cutoff(_dict(request.get("scope")).get("as_of"))
    boundary = _instant(cutoff)
    rows = []
    for value in (request.get("seed_sources"), state.get("sources")):
        if isinstance(value, dict):
            value = list(value.values())
        if isinstance(value, list):
            rows.extend(r for r in value if isinstance(r, dict))
    denied = {r.get("url") for r in rows if isinstance(r.get("url"), str)
              and _classification(r) == "private"}
    selected, excluded = {}, 0
    for row in rows:
        public = _public_reference(row.get("url"))
        if (not public or _classification(row) != "public" or row.get("url") in denied
                or row.get("synthetic") is True or row.get("origin") == "closed_fixture"
                or row.get("source_state") in ("retracted", "withdrawn", "stale", "superseded", "synthetic")
                or not _known_by(row, boundary)):
            excluded += 1
            continue
        selected.setdefault(public["url"], public)
    domains = [d for d in _strings(request.get("required_domains")) if d in REQUIRED_DOMAINS]
    return {
        "schema": "orchestra-public-handoff/1", "classification": "public",
        "state": "ready_for_manual_review" if selected else "blocked_no_public_references",
        "mode": _mode(request.get("mode", "DEEP")),
        "as_of": cutoff,
        "question": "Review only the listed public records. Return dated source references, exact supporting spans, contradictions and unresolved questions. Do not infer commercial feasibility.",
        "required_domains": domains,
        "sources": [selected[k] for k in sorted(selected)],
        "excluded_source_count": excluded,
        "automatic_submission": False,
        "import_policy": {"default_status": "unverified", "local_refetch_required": True,
                          "scope_and_hash_verification_required": True,
                          "historical_availability_requires_verification": True,
                          "model_conclusions_are_evidence": False},
    }


def _number(value):
    if type(value) is int:
        return 0 <= value <= 2**63 - 1
    return type(value) is float and math.isfinite(value) and 0 <= value <= 2**63 - 1


def relay_events(value) -> list:
    """Project supplied journal entries only; never generate narrative agent activity."""
    if isinstance(value, dict):
        value = value.get("events", [])
    if not isinstance(value, list):
        raise ValueError("events must be a list or a report containing events")
    events = _copy(value, "events")
    projected, seen = [], {}
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("kind") or event.get("type")
        at = event.get("at") or event.get("timestamp")
        seq = event.get("seq")
        ident = event.get("id") or event.get("event_id")
        if not isinstance(kind, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", kind):
            continue
        if not _number(at):
            try:
                _cutoff(at)
            except ValueError:
                continue
        if not (type(seq) is int and seq >= 0) and not isinstance(ident, str):
            continue
        detail = _dict(event.get("detail") or event.get("payload"))
        out = {"kind": kind, "at": at, "origin": "orchestra_journal"}
        if type(seq) is int and seq >= 0:
            out["seq"] = seq
        if isinstance(ident, str):
            out["id"] = ident
        for key in ("run_id", "task_id", "attempt_id", "tool", "agent", "actor", "domain", "status", "model", "backend", "phase", "code"):
            item = event.get(key, detail.get(key))
            if isinstance(item, str):
                out[key] = item
        for key in ("elapsed_ms", "input_tokens", "output_tokens", "requests", "cache_hits"):
            item = event.get(key, detail.get(key))
            if _number(item):
                out[key] = item
        usage = _dict(event.get("usage") or detail.get("usage"))
        safe_usage = {k: v for k, v in usage.items()
                      if k in ("input_tokens", "output_tokens", "elapsed_ms") and _number(v)}
        if safe_usage:
            out["usage"] = safe_usage
        # A proposed/failed/skipped action is never converted into a successful one.
        signature = json.dumps(out, sort_keys=True, ensure_ascii=False)
        key = (out.get("run_id"), out.get("id"), out.get("seq"))
        if key in seen:
            if seen[key] != signature:
                raise ValueError("Conflicting journal events share an identifier")
            continue
        seen[key] = signature
        projected.append(out)
    return projected


def mcp_contracts() -> dict:
    """MCP hints describe behavior; server authorization remains mandatory."""
    result = {}
    for name in ("orchestra_create", "orchestra_advance", "orchestra_status", "orchestra_events"):
        readonly = name in ("orchestra_status", "orchestra_events")
        result[name] = {
            "description": {
                "orchestra_create": "Create an isolated local research run. Does not publish a business decision.",
                "orchestra_advance": "Advance an isolated run within its existing budget and tool policy.",
                "orchestra_status": "Read the persisted state of an isolated research run.",
                "orchestra_events": "Read actual persisted journal events after a sequence cursor.",
            }[name],
            "annotations": {"readOnlyHint": readonly, "destructiveHint": False,
                            "idempotentHint": readonly, "openWorldHint": name == "orchestra_advance"},
        }
    return result


def _run_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("Invalid isolated research run identifier")
    return value


def register_mcp(server, service) -> dict:
    """Register opt-in tools on an existing FastMCP-compatible server, without I/O.

    The service owns authentication, run ownership, budgets and source permissions.
    These synchronous handlers do not instantiate a server or import the MCP SDK.
    """
    if not callable(getattr(server, "tool", None)):
        raise ValueError("A server with a tool decorator is required")
    for name in ("create", "advance", "status", "events"):
        if not callable(getattr(service, name, None)):
            raise ValueError("Missing orchestra service method: " + name)

    def orchestra_create(request: dict) -> dict:
        return service.create(_object(request, "request"))

    def orchestra_advance(run_id: str, max_steps: int = 1) -> dict:
        if type(max_steps) is not int or not 1 <= max_steps <= 1000:
            raise ValueError("max_steps must be an integer from 1 to 1000")
        return service.advance(_run_id(run_id), max_steps=max_steps)

    def orchestra_status(run_id: str) -> dict:
        return service.status(_run_id(run_id))

    def orchestra_events(run_id: str, after: int = 0) -> list:
        if type(after) is not int or after < 0:
            raise ValueError("after must be a nonnegative sequence number")
        return service.events(_run_id(run_id), after=after)

    handlers = {fn.__name__: fn for fn in
                (orchestra_create, orchestra_advance, orchestra_status, orchestra_events)}
    for name, metadata in mcp_contracts().items():
        server.tool(name=name, description=metadata["description"],
                    annotations=metadata["annotations"])(handlers[name])
    return handlers
