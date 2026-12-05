"""Small strict contracts; model output is always an untrusted proposal."""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone


class ContractError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def validate(value, schema, path="$"):
    """Validate the documented subset, fail closed for unknown schema keywords."""
    supported = {"type", "properties", "required", "additionalProperties", "items", "enum",
                 "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems", "description"}
    if set(schema) - supported:
        raise ContractError(f"{path}: unsupported schema keywords: {sorted(set(schema)-supported)}")
    kind = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    if kind not in types:
        raise ContractError(f"{path}: explicit supported type required")
    if not isinstance(value, types[kind]) or (kind in {"number", "integer"} and isinstance(value, bool)):
        raise ContractError(f"{path}: expected {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ContractError(f"{path}: value outside enum")
    if kind == "object":
        props = schema.get("properties", {})
        missing = set(schema.get("required", [])) - set(value)
        if missing:
            raise ContractError(f"{path}: missing {sorted(missing)}")
        if schema.get("additionalProperties", False) is False and set(value) - set(props):
            raise ContractError(f"{path}: unexpected {sorted(set(value)-set(props))}")
        for key in value:
            if key in props:
                validate(value[key], props[key], path + "." + key)
    elif kind == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 10000):
            raise ContractError(f"{path}: array length")
        for i, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{i}]")
    elif kind == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 100000):
            raise ContractError(f"{path}: string length")
    elif kind in {"integer", "number"}:
        if not math.isfinite(value) or not schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf):
            raise ContractError(f"{path}: number bounds")
    return value


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def string(limit=1000, enum=None):
    out = {"type": "string", "maxLength": limit}
    if enum is not None:
        out["enum"] = list(enum)
    return out


def array(item, maximum=20):
    return {"type": "array", "items": item, "maxItems": maximum}


PLAN_SCHEMA = obj(goals=array(obj(domain=string(80), question=string(500),
                                  priority={"type": "integer", "minimum": 1, "maximum": 5}), 24),
                  rationale=string(1200))
ACTION_SCHEMA = obj(tool=string(80), args_json=string(3000), domain=string(80), reason=string(700), stop={"type": "boolean"})
REVIEW_SCHEMA = obj(assessments=array(obj(domain=string(80), source_id=string(80), quote=string(900),
                                        status=string(20, ["supported", "insufficient", "contradicted"]), reason=string(700)), 16),
                    new_gaps=array(string(500), 12))
CRITIC_SCHEMA = obj(findings=array(obj(domain=string(80), severity=string(20, ["critical", "warning", "info"]),
                                    source_ids=array(string(80), 8), reason=string(900), next_question=string(500)), 12),
                   continue_research={"type": "boolean"}, reason=string(1000))
SYNTHESIS_SCHEMA = obj(conclusions=array(obj(domain=string(80), text=string(1200), source_ids=array(string(80), 12)), 20),
                      limitations=array(string(800), 24))

DEFAULT_DOMAINS = ["identity", "clinical", "safety", "literature", "ru_alternatives", "rights", "economics"]


MAX_SEED_SOURCES = 100


def normalize_request(request):
    if not isinstance(request, dict):
        raise ContractError("request must be an object")
    question = request.get("question")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 5000:
        raise ContractError("question must contain 1..5000 characters")
    candidate = request.get("candidate", {})
    if isinstance(candidate, str):
        candidate = {"name": candidate}
    if not isinstance(candidate, dict) or not isinstance(candidate.get("name"), str) or not candidate["name"].strip():
        raise ContractError("candidate.name required")
    scope = request.get("scope", {})
    if not isinstance(scope, dict):
        raise ContractError("scope must be an object")
    as_of = scope.get("as_of") or request.get("as_of")
    try:
        datetime.strptime(as_of, "%Y-%m-%d")
    except (ValueError, TypeError):
        raise ContractError("scope.as_of must be YYYY-MM-DD") from None
    mode = str(request.get("mode", "DEEP")).upper()
    if mode not in {"FAST", "FULL", "DEEP"}:
        raise ContractError("mode must be FAST, FULL or DEEP")
    domains = request.get("required_domains", DEFAULT_DOMAINS)
    if not isinstance(domains, list) or not domains or len(domains) > 24 or any(
        not isinstance(d, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", d) for d in domains
    ):
        raise ContractError("required_domains must contain 1..24 domain keys")
    classification = request.get("classification", "private")
    if classification not in {"public", "private"}:
        raise ContractError("classification must be public or private")
    initial_gaps = request.get("initial_gaps", [])
    seeds = request.get("seed_sources", [])
    if not isinstance(initial_gaps, list) or len(initial_gaps) > 100 or any(not isinstance(x, dict) for x in initial_gaps):
        raise ContractError("initial_gaps must be a bounded list of objects")
    if not isinstance(seeds, list) or len(seeds) > MAX_SEED_SOURCES or any(not isinstance(x, dict) for x in seeds):
        raise ContractError("seed_sources must be a bounded list of objects")
    if classification == "public" and any(s.get("classification") != "public" for s in seeds):
        raise ContractError("public research cannot include private or unclassified seed material")
    ncts = scope.get("nct_ids", [])
    if not isinstance(ncts, list) or any(not isinstance(n, str) or not re.fullmatch(r"NCT[0-9]{8}", n) for n in ncts):
        raise ContractError("scope.nct_ids must be exact NCT identifiers")
    if "historical" in request and type(request["historical"]) is not bool:
        raise ContractError("historical must be boolean")
    policy = request.get("runtime_policy", {})
    if not isinstance(policy, dict) or set(policy) - {"context_char_limit", "output_tokens", "reserve_final_roles"}:
        raise ContractError("unknown runtime policy")
    for key, lower, upper in (("context_char_limit", 2000, 40000), ("output_tokens", 200, 1900)):
        if key in policy and (type(policy[key]) is not int or not lower <= policy[key] <= upper):
            raise ContractError("invalid bounded runtime policy: " + key)
    if "reserve_final_roles" in policy and type(policy["reserve_final_roles"]) is not bool:
        raise ContractError("reserve_final_roles must be boolean")
    # Arbitrary nested values must still be serializable finite JSON before any state is created.
    canonical(request)
    # Only public, explicitly identified queries may reach public information providers.
    return {"schema_version": 1, "question": question.strip(), "candidate": candidate,
            "scope": dict(scope, as_of=as_of), "mode": mode, "required_domains": list(dict.fromkeys(domains)),
            "classification": classification, "initial_gaps": initial_gaps,
            "seed_sources": seeds, "historical": request.get("historical", False),
            "budget": request.get("budget", {}), "runtime_policy": dict(policy)}


def scope_key(request):
    return digest({k: request[k] for k in ("question", "candidate", "scope", "classification", "historical", "required_domains")})
