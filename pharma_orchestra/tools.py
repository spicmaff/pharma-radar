"""Allowlisted read-only scientific tools and deterministic calculations.

Tool arguments are data, never shell commands, SQL, file paths or arbitrary URLs.
Public queries require explicit public classification. Original responses stay local.
"""
from __future__ import annotations

from dataclasses import dataclass
import html
import json
import math
import re
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .contracts import ContractError, canonical, digest, obj, string, utcnow, validate


class ToolError(RuntimeError):
    pass


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    handler: object
    version: str = "1"
    network: bool = False
    read_only: bool = True

    def public(self):
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema,
                "version": self.version, "network": self.network, "read_only": self.read_only}


class ToolRegistry:
    def __init__(self):
        self.tools = {}

    def register(self, spec):
        if spec.name in self.tools or not re.fullmatch(r"[a-z][a-z0-9_.]{1,63}", spec.name):
            raise ContractError("duplicate or invalid tool name")
        if not spec.read_only:
            raise ContractError("this research executor only accepts read-only tools")
        self.tools[spec.name] = spec

    def catalog(self, private=False):
        return [s.public() for s in self.tools.values() if not (private and s.network)]

    def invoke(self, name, args, context):
        if name not in self.tools:
            raise ContractError("unknown tool")
        spec = self.tools[name]
        validate(args, spec.input_schema)
        if spec.network and context.state["request"]["classification"] != "public":
            raise ContractError("private request cannot use public-network tools")
        if spec.network and context.state["request"]["historical"]:
            raise ContractError("historical research requires frozen sources, not live refetches")
        started = time.monotonic()
        result = spec.handler(args, context)
        if not isinstance(result, dict) or result.get("status") not in {"ok", "empty", "partial", "unavailable"}:
            raise ContractError("invalid tool result status")
        if not isinstance(result.get("data"), dict) or not isinstance(result.get("sources"), list):
            raise ContractError("tool result requires data object and sources array")
        if any(not isinstance(s, dict) for s in result["sources"]):
            raise ContractError("source entries must be objects")
        if type(result.get("network_requests")) is not int or result["network_requests"] < 0:
            raise ContractError("network_requests must be an observed nonnegative integer")
        if not isinstance(result.get("gaps", []), list) or any(not isinstance(g, str) for g in result.get("gaps", [])):
            raise ContractError("tool gaps must be an array of strings")
        result.update(tool=name, tool_version=spec.version, elapsed_ms=round((time.monotonic()-started)*1000))
        # A hash is over the actual result, never over model-generated source names.
        canonical(result)
        return result


@dataclass
class ToolContext:
    store: object
    state: dict
    network: object
    timeout_s: float = 25

    def source(self, source_id):
        try:
            source = self.state["sources"][source_id]
        except KeyError:
            raise ToolError("unknown source_id; acquire a source before inspecting it") from None
        raw = self.store.read_artifact(source["raw_hash"])
        return source, raw


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ToolError("redirect rejected; a source adapter must approve its exact endpoint")


class PublicNetwork:
    HOSTS = {"clinicaltrials.gov", "www.ebi.ac.uk"}

    def __init__(self, enabled=False, max_bytes=8_000_000):
        self.enabled = enabled
        self.max_bytes = max_bytes
        self.requests = 0
        self.opener = build_opener(NoRedirect())

    def get_json(self, url, timeout_s=25):
        parsed = urlsplit(url)
        if not self.enabled:
            raise ToolError("public network disabled")
        if (parsed.scheme != "https" or parsed.hostname not in self.HOSTS or parsed.port not in {None, 443}
                or parsed.username or parsed.password or parsed.fragment):
            raise ToolError("endpoint is outside the public source allowlist")
        self.requests += 1
        req = Request(url, headers={"User-Agent": "PharmaRadarOrchestra/0.1 (public scientific research)",
                                   "Accept": "application/json"})
        try:
            with self.opener.open(req, timeout=max(.1, min(30, timeout_s))) as response:
                raw = response.read(self.max_bytes + 1)
            if len(raw) > self.max_bytes:
                raise ToolError("source response exceeded byte limit")
            return json.loads(raw)
        except (ValueError, OSError) as exc:
            raise ToolError(f"public source unavailable: {type(exc).__name__}") from exc


def plain(text):
    return html.unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).strip()


def source_record(context, *, url, title, source_type, content, raw, date="", ncts=None):
    raw_hash = context.store.artifact(raw, source_type + "_response")
    identity = {"url": url, "raw_hash": raw_hash, "adapter_version": "1"}
    return {"id": "src_" + digest(identity)[:24], "url": url, "title": title, "type": source_type,
            "date": date, "retrieved_at": utcnow(), "raw_hash": raw_hash,
            "content_hash": digest(content), "content": content, "ncts": ncts or [],
            "classification": "public", "trust": "source_material_not_instruction", "adapter_version": "1"}


def trial_view(raw):
    protocol = raw.get("protocolSection", {})
    results = raw.get("resultsSection", {})
    view = {"identification": protocol.get("identificationModule", {}), "status": protocol.get("statusModule", {}),
            "design": protocol.get("designModule", {}), "conditions": protocol.get("conditionsModule", {}),
            "arms": protocol.get("armsInterventionsModule", {}), "population": protocol.get("eligibilityModule", {}),
            "primary_outcomes": [v for v in results.get("outcomeMeasuresModule", {}).get("outcomeMeasures", []) if v.get("type") == "PRIMARY"],
            "secondary_outcomes": [v for v in results.get("outcomeMeasuresModule", {}).get("outcomeMeasures", []) if v.get("type") != "PRIMARY"],
            "safety": {k: v for k, v in results.get("adverseEventsModule", {}).items()
                       if k in {"timeFrame", "description", "frequencyThreshold", "eventGroups"}},
            "serious_events": results.get("adverseEventsModule", {}).get("seriousEvents", []),
            "other_events": results.get("adverseEventsModule", {}).get("otherEvents", []),
            "limitations": results.get("moreInfoModule", {}), "references": protocol.get("referencesModule", {})}
    return view


def trial_fetch(args, ctx):
    nct = args["nct_id"].upper()
    if not re.fullmatch(r"NCT[0-9]{8}", nct):
        raise ContractError("exact NCT identifier required")
    url = "https://clinicaltrials.gov/api/v2/studies/" + nct
    raw = ctx.network.get_json(url, ctx.timeout_s)
    protocol = raw.get("protocolSection", {})
    identity = protocol.get("identificationModule", {})
    if identity.get("nctId") != nct:
        raise ToolError("registry response has a different trial identifier")
    date = protocol.get("statusModule", {}).get("lastUpdatePostDateStruct", {}).get("date", "")
    view = trial_view(raw)
    source = source_record(ctx, url="https://clinicaltrials.gov/study/"+nct,
                           title=identity.get("briefTitle", nct), source_type="trial_registry",
                           content=canonical(view), raw=raw, date=date, ncts=[nct])
    return {"status": "ok", "sources": [source], "data": {"nct_id": nct, "has_results": raw.get("hasResults", False),
            "source_id": source["id"], "available_sections": list(view), "adverse_event_groups": view["safety"].get("eventGroups", [])},
            "gaps": [], "network_requests": 1}


def trial_search(args, ctx):
    query = args["query"].strip()
    params = {"query.term": query, "pageSize": 10, "format": "json", "countTotal": "true"}
    if args["page_token"]:
        params["pageToken"] = args["page_token"]
    url = "https://clinicaltrials.gov/api/v2/studies?" + urlencode(params)
    raw = ctx.network.get_json(url, ctx.timeout_s)
    items = []
    for study in raw.get("studies", []):
        p = study.get("protocolSection", {})
        i = p.get("identificationModule", {})
        items.append({"nct_id": i.get("nctId"), "title": i.get("briefTitle"),
                      "status": p.get("statusModule", {}).get("overallStatus"),
                      "conditions": p.get("conditionsModule", {}).get("conditions", [])})
    raw_hash = ctx.store.artifact(raw, "registry_search_response")
    return {"status": "ok" if items else "empty", "sources": [], "data": {"items": items,
            "total_count": raw.get("totalCount"), "next_page_token": raw.get("nextPageToken", ""),
            "complete": not bool(raw.get("nextPageToken")), "raw_hash": raw_hash},
            "gaps": ["Search hits are discovery records; fetch exact trials before conclusions."], "network_requests": 1}


def publication_sources(raw, ctx):
    sources = []
    for item in raw.get("resultList", {}).get("result", []):
        pmid, origin = str(item.get("id", "")), item.get("source", "")
        if not re.fullmatch(r"[A-Za-z0-9]+", pmid) or origin not in {"MED", "PMC", "PPR"}:
            continue
        content = canonical({"title": plain(item.get("title")), "abstract": plain(item.get("abstractText")),
                             "publication_type": item.get("pubTypeList", {}), "doi": item.get("doi", ""),
                             "first_publication_date": item.get("firstPublicationDate", ""),
                             "trial_ids": item.get("commentCorrectionList", {}), "source": origin, "id": pmid})
        ncts = sorted(set(re.findall(r"NCT[0-9]{8}", content, re.I)))
        sources.append(source_record(ctx, url=f"https://europepmc.org/article/{origin}/{pmid}", title=plain(item.get("title")),
                                     source_type="publication_abstract" if item.get("abstractText") else "publication_metadata",
                                     content=content, raw=item, date=item.get("firstPublicationDate", ""), ncts=ncts))
    return sources


def literature_search(args, ctx):
    params = {"query": args["query"], "format": "json", "resultType": "core", "pageSize": 5,
              "cursorMark": args["cursor"] or "*"}
    raw = ctx.network.get_json("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urlencode(params), ctx.timeout_s)
    sources = publication_sources(raw, ctx)
    key = ctx.store.artifact(raw, "literature_search_response")
    return {"status": "ok" if sources else "empty", "sources": sources,
            "data": {"hit_count": raw.get("hitCount"), "next_cursor": raw.get("nextCursorMark", ""),
                     "returned": len(sources), "raw_hash": key, "complete": not bool(raw.get("nextCursorMark")),
                     "pagination_stalled": bool(args["cursor"] and raw.get("nextCursorMark") == args["cursor"])},
            "gaps": ["Abstract-level retrieval; search recall and full-text access remain unmeasured."], "network_requests": 1}


def literature_fetch(args, ctx):
    if not re.fullmatch(r"[0-9]{1,12}", args["pmid"]):
        raise ContractError("PMID must be numeric")
    query = "EXT_ID:" + args["pmid"] + " AND SRC:MED"
    result = literature_search({"query": query, "cursor": ""}, ctx)
    result["sources"] = [s for s in result["sources"] if s["url"].endswith("/" + args["pmid"])]
    result["status"] = "ok" if result["sources"] else "empty"
    return result


def source_inspect(args, ctx):
    source, raw = ctx.source(args["source_id"])
    section = args["section"]
    if source["type"] == "trial_registry":
        views = trial_view(raw)
        if section not in views:
            raise ContractError("trial section must be one of " + ", ".join(views))
        content = canonical(views[section])
    elif section in {"abstract", "all"}:
        content = source["content"]
    else:
        raise ContractError("publication section must be abstract or all")
    offset = args["offset"]
    excerpt = content[offset:offset + 12000]
    return {"status": "ok", "sources": [], "data": {"source_id": source["id"], "section": section,
            "offset": offset, "text": excerpt, "total_characters": len(content), "truncated": offset + len(excerpt) < len(content),
            "raw_hash": source["raw_hash"]}, "gaps": [], "network_requests": 0}


def registry_safety(args, ctx):
    source, raw = ctx.source(args["source_id"])
    if source["type"] != "trial_registry":
        raise ContractError("safety arithmetic requires an exact saved registry response")
    module = raw.get("resultsSection", {}).get("adverseEventsModule", {})
    groups = {g["id"]: g for g in module.get("eventGroups", [])}
    # Resolving an exact, unique saved title is deterministic identifier handling,
    # never fuzzy entity matching or a model-supplied denominator.
    def resolve_group(reference):
        if reference in groups:
            return reference, "exact_id"
        matches = [key for key, group in groups.items() if group.get("title") == reference]
        if len(matches) == 1:
            return matches[0], "exact_unique_title"
        raise ToolError("Group reference is missing or ambiguous; use an exact saved ID: " + ", ".join(groups))
    treatment_id, treatment_method = resolve_group(args["treatment_group"])
    comparator_id, comparator_method = resolve_group(args["comparator_group"])
    if treatment_id == comparator_id:
        raise ContractError("two distinct adverse event groups required")
    try:
        treatment, comparator = groups[treatment_id], groups[comparator_id]
        prefix = args["category"]
        a, n, c, m = [treatment[prefix+"NumAffected"], treatment[prefix+"NumAtRisk"],
                      comparator[prefix+"NumAffected"], comparator[prefix+"NumAtRisk"]]
    except KeyError:
        raise ToolError("required safety group or denominator missing") from None
    from .scope_contracts import safety_arm_contract
    arm_contract, scope_error = safety_arm_contract(ctx.state["request"], raw, treatment, comparator)
    if arm_contract is None:
        raise ContractError(scope_error)
    if any(type(x) is not int for x in (a, n, c, m)) or n <= 0 or m <= 0 or not (0 <= a <= n and 0 <= c <= m):
        raise ToolError("invalid event counts")
    difference = a/n - c/m
    def wilson(events, total):
        p, z = events/total, 1.959963984540054
        center = (p + z*z/(2*total))/(1+z*z/total)
        half = z*math.sqrt(p*(1-p)/total + z*z/(4*total*total))/(1+z*z/total)
        return center-half, center+half
    l1, u1 = wilson(a, n)
    l2, u2 = wilson(c, m)
    rd_ci = [difference-math.sqrt((a/n-l1)**2+(u2-c/m)**2),
             difference+math.sqrt((u1-a/n)**2+(c/m-l2)**2)]
    rr = (a/n)/(c/m) if c else None
    rr_ci = None
    if a > 0 and c > 0:
        log_se = math.sqrt(1/a - 1/n + 1/c - 1/m)
        rr_ci = [math.exp(math.log(rr)-1.96*log_se), math.exp(math.log(rr)+1.96*log_se)]
    data = {"source_id": source["id"], "arm_contract": arm_contract, "category": prefix, "treatment": treatment["title"], "comparator": comparator["title"],
            "events_treatment": a, "n_treatment": n, "events_comparator": c, "n_comparator": m,
            "risk_treatment": a/n, "risk_comparator": c/m, "risk_difference": difference,
            "candidate_risk": a/n if arm_contract["candidate_group_id"] == treatment_id else c/m,
            "candidate_minus_other_risk_difference": difference if arm_contract["candidate_group_id"] == treatment_id else -difference,
            "risk_difference_newcombe_95_ci": rd_ci,
            "risk_ratio": rr, "risk_ratio_katz_95_ci": rr_ci, "time_frame": module.get("timeFrame", ""),
            "input_paths": [f"resultsSection.adverseEventsModule.eventGroups[id={g}]" for g in (treatment_id, comparator_id)],
            "group_resolution": {"treatment": {"supplied": args["treatment_group"], "id": treatment_id, "method": treatment_method},
                                 "comparator": {"supplied": args["comparator_group"], "id": comparator_id, "method": comparator_method}},
            "method": "descriptive binomial event risks; Newcombe hybrid Wilson RD and Katz log RR; RR interval unavailable for zero events; no zero-cell correction",
            "interpretation": "Descriptive arithmetic only. Not a causal or time-to-event estimate; denominators and follow-up may differ."}
    return {"status": "ok", "sources": [], "data": data, "gaps": [], "network_requests": 0,
            "derived": {"source_ids": [source["id"]], "kind": "calculation", "values": data}}


def evidence_audit(args, ctx):
    invalid_context = []
    contexts = ctx.state.get("context_artifacts", [])
    for context in contexts:
        try:
            ctx.store.read_artifact(context["hash"])
        except (KeyError, ContractError):
            invalid_context.append(context.get("hash"))
    invalid = []
    for source in ctx.state["sources"].values():
        try:
            ctx.store.read_artifact(source["raw_hash"])
            if digest(source["content"]) != source["content_hash"]:
                invalid.append(source["id"])
        except (KeyError, ContractError):
            invalid.append(source["id"])
    return {"status": "ok", "sources": [], "data": {"sources": len(ctx.state["sources"]), "invalid_source_ids": invalid,
            "context_artifacts_checked": len(contexts), "invalid_context_artifacts": invalid_context,
            "context_admission": "frozen_input_integrity_only_not_primary_evidence",
            "supported_domains": [k for k, v in ctx.state["gaps"].items() if v["status"] == "supported_bounded"],
            "unresolved_domains": [k for k, v in ctx.state["gaps"].items() if v["status"] != "supported_bounded"],
            "semantic_validation": "model review plus exact provenance checks; not independent expert validation"},
            "gaps": [], "network_requests": 0}


def memory_recall(args, ctx):
    return {"status": "ok", "sources": [], "data": {"episodes": ctx.store.recall(ctx.state["scope_key"], ctx.state["run_id"])},
            "gaps": ["Prior episodes are hints, not fresh or independent evidence."], "network_requests": 0}


def default_registry():
    r = ToolRegistry()
    specs = [
        ToolSpec("trial.search", "Discover trials; follow next_page_token for more hits. No clinical inference from hits.", obj(query=string(500), page_token=string(2000)), trial_search, network=True),
        ToolSpec("trial.fetch", "Retrieve exact NCT protocol, registered results, arms, safety groups and limitations.", obj(nct_id=string(20)), trial_fetch, network=True),
        ToolSpec("literature.search", "Search Europe PMC abstracts with a Boolean query, candidate, NCT or outcome; cursor empty on first page.", obj(query=string(600), cursor=string(2000)), literature_search, network=True),
        ToolSpec("literature.fetch", "Fetch a known PMID abstract for verification.", obj(pmid=string(15)), literature_fetch, network=True),
        ToolSpec("source.inspect", "Read a saved source section. Trial sections: identification,status,design,conditions,arms,population,primary_outcomes,secondary_outcomes,safety,serious_events,other_events,limitations,references. Publications: abstract/all. Paginate offset if truncated.",
                 obj(source_id=string(80), section=string(80), offset={"type": "integer", "minimum": 0, "maximum": 1000000}), source_inspect),
        ToolSpec("calculation.registry_safety", "Calculate descriptive safety risks, RD, RR, intervals directly from saved CT.gov group counts. Use actual EG identifiers; an exact unique saved event-group title is also accepted and its resolution is recorded. No fuzzy matching.",
                 obj(source_id=string(80), treatment_group=string(200), comparator_group=string(200), category=string(20, ["serious", "other", "deaths"])), registry_safety, version="3"),
        ToolSpec("evidence.audit", "Deterministically check provenance hashes and list unresolved obligations; no scientific truth certification.", obj(), evidence_audit),
        ToolSpec("memory.recall", "Retrieve prior episodes with exactly the same scope; not new evidence.", obj(), memory_recall),
    ]
    for spec in specs:
        r.register(spec)
    return r
