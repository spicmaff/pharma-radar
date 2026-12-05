"""Versioned specialist/tool competence registry, independent of model roles.

Reading or authorizing a registry entry performs no scientific computation,
network request, model inference, service operation or dossier mutation.
Only the existing bounded executor can produce an execution receipt.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from datetime import date
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "planning" / "agent_capability_registry.json"
SCHEMA = "agent-capability-registry/1"
AGENT_IDS = frozenset(("clinical", "biostatistics", "molecular_pharmacology",
                      "literature", "normalization", "regulatory", "patents",
                      "manufacturing", "economics", "forecasting", "strategy",
                      "evidence_integrity"))
EXECUTION_ROLES = ("planner", "researcher", "verifier", "critic", "synthesizer")
AVAILABILITY = frozenset(("executable", "catalog_only", "planned", "probe_only"))
BACKENDS = frozenset(("science_runtime", "lab_capabilities", "orchestra",
                     "agent_research", "direct", "none"))
TOP_KEYS = frozenset(("schema", "version", "as_of", "source_revision", "execution_roles",
                      "agents", "tools", "modules", "invariants", "limitations"))
AGENT_KEYS = frozenset(("agent_id", "title", "domains", "obligation_id", "responsibilities",
                       "completion_criteria", "limitations", "dependencies",
                       "accepted_input_contracts", "output_contracts", "execution_roles", "tool_ids"))
TOOL_KEYS = frozenset(("tool_id", "aliases", "owner", "allowed_agents", "availability",
                      "backend", "callable", "method_id", "kind", "input_schema",
                      "output_schema", "request_contract", "output_contract", "required_data",
                      "applicability", "dependencies", "completion_criteria", "limitations",
                      "schema_validation", "source"))
MODULE_KEYS = frozenset(("module", "owner", "classification", "sha256", "public_callables",
                        "dependencies", "description", "tool_ids", "coverage"))
NATIVE_CALLABLES = {
    "trial.search": "trial_search", "trial.fetch": "trial_fetch",
    "literature.search": "literature_search", "literature.fetch": "literature_fetch",
    "source.inspect": "source_inspect", "calculation.registry_safety": "registry_safety",
    "evidence.audit": "evidence_audit", "memory.recall": "memory_recall",
}

# These are separate scoped implementations, not aliases of unrestricted fetch
# or calculation tools. They exist only when NativeOrchestra registers exact
# snapshot/action IDs, with a pinned semantic and capability contract.
SCOPED_NATIVE_CALLABLES = {
    "source.acquire": "native_research.ScopedTools.acquire",
    "source.review": "native_research.ScopedTools.review_source",
    "science.execute": "native_research.ScopedTools.calculate",
    "retrieval.inspect": "native_research.ScopedTools.retrieval",
}


def _stamp():
    s = REGISTRY_PATH.stat()
    return s.st_mtime_ns, s.st_size


@lru_cache(maxsize=2)
def _load(stamp):
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def registry():
    """Return a detached snapshot. Entry presence is not execution evidence."""
    return deepcopy(_load(_stamp()))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _strings(value, *, nonempty=False, unique=False):
    return (isinstance(value, list) and (bool(value) or not nonempty)
            and all(_text(v) for v in value)
            and (not unique or len(set(value)) == len(value)))


def _safe_module(value):
    return (_text(value) and not Path(value).is_absolute()
            and ".." not in Path(value).parts and "\\" not in value)


def _finite(value):
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _finite(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_finite(v) for v in value)
    return value is None or isinstance(value, (str, int, bool))


def _validate_registry(value=None, *, check_sources=False):
    """Validate schema shape, ownership, permissions and cross-references.

    ``check_sources`` additionally compares the frozen file manifest with this
    checkout. It never imports modules or accepts an untrusted executable path.
    This validates a registry, not a specialist's scientific competence.
    """
    data = registry() if value is None else value
    errors = []
    def fail(where, reason):
        errors.append(where + ": " + reason)
    if not isinstance(data, dict):
        return {"valid": False, "errors": ["$: object required"]}
    if set(data) != TOP_KEYS:
        fail("$", "missing or unsupported top-level fields")
    if data.get("schema") != SCHEMA:
        fail("schema", "unsupported registry schema")
    if not _finite(data):
        fail("$", "non-JSON or non-finite value")
    for k in ("version", "as_of", "source_revision"):
        if not _text(data.get(k)):
            fail(k, "nonempty string required")
    try:
        date.fromisoformat(data.get("as_of", ""))
    except (ValueError, TypeError):
        fail("as_of", "ISO calendar date required")
    if data.get("execution_roles") != list(EXECUTION_ROLES):
        fail("execution_roles", "the five model roles must remain distinct from specialists")
    for k in ("invariants", "limitations"):
        if not _strings(data.get(k), nonempty=True):
            fail(k, "nonempty string array required")
    agents = data.get("agents")
    tools = data.get("tools")
    modules = data.get("modules")
    if not isinstance(agents, list) or not isinstance(tools, list) or not isinstance(modules, list):
        return {"valid": False, "errors": errors + ["agents/tools/modules: arrays required"]}
    agent_map = {}
    for i, a in enumerate(agents):
        p = "agents[" + str(i) + "]"
        if not isinstance(a, dict) or set(a) != AGENT_KEYS:
            fail(p, "missing or unsupported specialist fields")
            continue
        aid = a.get("agent_id")
        if not isinstance(aid, str) or aid not in AGENT_IDS or aid in agent_map:
            fail(p, "unknown or duplicate specialist")
            continue
        agent_map[aid] = a
        for k in ("title", "obligation_id"):
            if not _text(a.get(k)):
                fail(p + "." + k, "nonempty string required")
        for k in ("domains", "responsibilities", "completion_criteria", "limitations",
                  "accepted_input_contracts", "output_contracts", "execution_roles"):
            if not _strings(a.get(k), nonempty=True):
                fail(p + "." + k, "nonempty string array required")
        for k in ("dependencies", "tool_ids"):
            if not _strings(a.get(k), unique=True):
                fail(p + "." + k, "unique string array required")
        if a.get("execution_roles") != list(EXECUTION_ROLES):
            fail(p, "execution roles are not specialist identities")
        if isinstance(a.get("dependencies"), list) and any(d not in AGENT_IDS for d in a["dependencies"]):
            fail(p, "unknown specialist dependency")
    if set(agent_map) != AGENT_IDS:
        fail("agents", "all twelve named scientific responsibilities are required")
    tool_map, aliases = {}, {}
    for i, t in enumerate(tools):
        p = "tools[" + str(i) + "]"
        if not isinstance(t, dict) or set(t) != TOOL_KEYS:
            fail(p, "missing or unsupported tool fields")
            continue
        tid = t.get("tool_id")
        if not _text(tid) or tid in tool_map:
            fail(p, "missing or duplicate tool ID")
            continue
        tool_map[tid] = t
        if t.get("owner") not in AGENT_IDS:
            fail(p, "unknown owner")
        if (not _strings(t.get("allowed_agents"), nonempty=True, unique=True)
                or t.get("owner") not in t.get("allowed_agents", [])
                or any(a not in AGENT_IDS for a in t.get("allowed_agents", []))):
            fail(p, "owner and named competent collaborators must be authorized")
        if t.get("availability") not in AVAILABILITY or t.get("backend") not in BACKENDS:
            fail(p, "unknown availability/backend")
        if not _strings(t.get("aliases"), unique=True):
            fail(p, "aliases must be unique strings")
        else:
            for alias in t["aliases"]:
                if alias in aliases or alias == tid:
                    fail(p, "ambiguous or self alias")
                aliases[alias] = tid
        for k in ("kind", "request_contract", "output_contract", "schema_validation"):
            if not _text(t.get(k)):
                fail(p + "." + k, "nonempty string required")
        for k in ("required_data", "dependencies", "completion_criteria", "limitations"):
            if not _strings(t.get(k), nonempty=k in ("completion_criteria", "limitations")):
                fail(p + "." + k, "string array required")
        for k in ("input_schema", "output_schema"):
            if not isinstance(t.get(k), dict) or not t[k]:
                fail(p + "." + k, "explicit schema object required")
        app = t.get("applicability")
        if (not isinstance(app, dict) or set(app) != {"domains", "prerequisites"}
                or not _strings(app.get("domains"), nonempty=True, unique=True)
                or not _strings(app.get("prerequisites"), nonempty=True)):
            fail(p, "explicit applicability required")
        src = t.get("source")
        if (not isinstance(src, dict) or set(src) != {"module", "sha256", "commit", "included"}
                or not _safe_module(src.get("module")) or type(src.get("included")) is not bool
                or not _text(src.get("commit"))):
            fail(p, "invalid source manifest")
        elif src["included"] and not re.fullmatch(r"[0-9a-f]{64}", str(src.get("sha256"))):
            fail(p, "included source requires exact file SHA-256")
        elif src.get("sha256") is not None and not re.fullmatch(r"[0-9a-f]{64}", str(src.get("sha256"))):
            fail(p, "invalid source SHA-256")
        if t.get("availability") == "executable":
            backend = t.get("backend")
            if backend in {"direct", "none"} or not _text(t.get("callable")):
                fail(p, "unbound/catalog-only module cannot execute")
            if isinstance(src, dict) and not src.get("included"):
                fail(p, "executable source must be in the checked integration snapshot")
            if backend == "science_runtime" and (t.get("callable") != "science_runtime.dispatch_request"
                                                   or t.get("request_contract") != "science-tool-request/1"):
                fail(p, "science tools require the bound science dispatcher")
            if backend == "lab_capabilities":
                mid = t.get("method_id")
                if (not _text(mid) or tid != "lab." + mid.lower().replace("-", "_")
                        or t.get("callable") != "lab_capabilities.execute_request"
                        or t.get("request_contract") != "lab-bound-request/1"):
                    fail(p, "lab method ID/canonical ID or bounded executor mismatch")
            if backend == "orchestra":
                expected = SCOPED_NATIVE_CALLABLES.get(tid) or "pharma_orchestra.tools." + NATIVE_CALLABLES.get(tid, "unregistered")
                if t.get("callable") != expected:
                    fail(p, "unknown native Orchestra callable")
                if tid in SCOPED_NATIVE_CALLABLES:
                    if (t.get("source") or {}).get("module") != "native_research.py":
                        fail(p, "scoped native callable must bind native_research.py")
                    if (t.get("kind") != "scoped_native_tool" or
                            "scoped_native_executor_required" not in (t.get("applicability") or {}).get("prerequisites", [])):
                        fail(p, "scoped native callable requires its explicit scoped executor marker")
            if backend == "agent_research" and (tid != "dossier." + t.get("owner", "") + "_audit"
                                                or t.get("callable") != "agent_research.audit_domain"
                                                or t.get("request_contract") != "agent-tool-request/1"):
                fail(p, "domain audit must use the exact specialist-bound audit contract")
    for alias in aliases:
        if alias in tool_map:
            fail("aliases", "alias collides with canonical ID: " + alias)
    for aid, a in agent_map.items():
        expected = sorted(tid for tid, t in tool_map.items() if aid in t.get("allowed_agents", []))
        if a.get("tool_ids") != expected:
            fail("agents." + aid, "tool references differ from explicit allowed-agent ownership")
    module_names = set()
    for i, m in enumerate(modules):
        p = "modules[" + str(i) + "]"
        if not isinstance(m, dict) or set(m) != MODULE_KEYS:
            fail(p, "missing or unsupported module fields")
            continue
        name = m.get("module")
        if not _safe_module(name) or name in module_names:
            fail(p, "unsafe or duplicate module path")
            continue
        module_names.add(name)
        if m.get("owner") not in AGENT_IDS or not re.fullmatch(r"[0-9a-f]{64}", str(m.get("sha256"))):
            fail(p, "unknown owner or invalid module hash")
        if m.get("classification") not in {"scientific_or_domain", "runtime_or_support"}:
            fail(p, "invalid module classification")
        for k in ("public_callables", "dependencies", "tool_ids"):
            if not _strings(m.get(k)):
                fail(p + "." + k, "string array required")
        if isinstance(m.get("tool_ids"), list) and any(tid not in tool_map for tid in m["tool_ids"]):
            fail(p, "unknown tool reference")
    if check_sources:
        errors.extend(verify_source_files(data)["errors"])
    return {"valid": not errors, "errors": errors}


def validate_registry(value=None, *, check_sources=False):
    """Total fail-closed validation; malformed input returns errors, never permission."""
    try:
        return _validate_registry(value, check_sources=check_sources)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        return {"valid": False, "errors": ["Malformed registry: " + type(exc).__name__ + ": " + str(exc)[:300]]}


@lru_cache(maxsize=2)
def _indices(stamp):
    data = _load(stamp)
    result = validate_registry(data)
    if not result["valid"]:
        raise ValueError("Invalid capability registry: " + "; ".join(result["errors"][:8]))
    agents = {a["agent_id"]: a for a in data["agents"]}
    tools = {t["tool_id"]: t for t in data["tools"]}
    aliases = {alias: t["tool_id"] for t in data["tools"] for alias in t["aliases"]}
    return agents, tools, aliases


def agent(agent_id):
    agents, _, _ = _indices(_stamp())
    if not isinstance(agent_id, str) or agent_id not in agents:
        raise ValueError("Unknown scientific specialist: " + str(agent_id))
    return deepcopy(agents[agent_id])


def tool(tool_id):
    _, tools, aliases = _indices(_stamp())
    if not isinstance(tool_id, str):
        raise ValueError("A string tool ID is required")
    canonical = aliases.get(tool_id, tool_id)
    if canonical not in tools:
        raise ValueError("Unknown scientific tool: " + tool_id)
    return deepcopy(tools[canonical])


def tool_catalog(agent_id=None):
    """Inventory including honest unavailable states; caller must use authorize."""
    agents, tools, _ = _indices(_stamp())
    if agent_id is not None and (not isinstance(agent_id, str) or agent_id not in agents):
        raise ValueError("Unknown scientific specialist: " + str(agent_id))
    return [deepcopy(t) for t in tools.values()
            if agent_id is None or agent_id in t["allowed_agents"]]


def authorize(agent_id, tool_id, purpose=None):
    """Authorize competence/scope only; never execute or close an obligation."""
    a = agent(agent_id)
    t = tool(tool_id)
    if t["availability"] != "executable":
        raise ValueError(t["tool_id"] + " is " + t["availability"] + "; no executable agent contract")
    if agent_id not in t["allowed_agents"]:
        raise ValueError(agent_id + " is not authorized for " + t["tool_id"])
    if purpose is not None:
        if not _text(purpose) or purpose not in a["domains"] or purpose not in t["applicability"]["domains"]:
            raise ValueError("Tool/specialist is not applicable to purpose: " + str(purpose))
    return t


def verify_source_files(value=None):
    """Read-only source manifest comparison; no source imports or execution."""
    data = registry() if value is None else value
    errors, checked = [], set()
    for item in list(data.get("modules", [])) + [t.get("source", {}) for t in data.get("tools", [])]:
        if item.get("included") is False:
            continue
        module, expected = item.get("module"), item.get("sha256")
        if not _safe_module(module):
            errors.append("source: unsafe module path")
            continue
        key = (module, expected)
        if key in checked:
            continue
        checked.add(key)
        path = (ROOT / module).resolve()
        if ROOT not in path.parents or not path.is_file():
            errors.append("source: missing/outside snapshot " + module)
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            errors.append("source: hash changed " + module)
    return {"valid": not errors, "errors": errors, "files_checked": len(checked)}


def build_scoped_source_review(value=None):
    """Return a reviewed composite descriptor draft without writing the registry.

    Both components must already have the known executable contracts. Authority
    is their intersection; this function does not publish an action/menu, grant
    access to a source, refresh source hashes, or qualify merged execution.
    """
    data = registry() if value is None else deepcopy(value)
    baseline = validate_registry(data)
    if not baseline["valid"]:
        raise ValueError("Invalid component registry: " + "; ".join(baseline["errors"][:3]))
    review_id = "source.review"
    if any(review_id in t["aliases"] for t in data["tools"]):
        raise ValueError("Scoped source.review cannot be an alias of another tool")
    by_id = {t["tool_id"]: t for t in data["tools"]}
    if not {"source.acquire", "source.inspect"}.issubset(by_id):
        raise ValueError("Both source.acquire and source.inspect are required")
    acquire, inspect = by_id["source.acquire"], by_id["source.inspect"]
    expected = (
        (acquire, "native_research.ScopedTools.acquire", "scoped_native_tool", "native_research.py"),
        (inspect, "pharma_orchestra.tools.source_inspect", "bounded_tool", "pharma_orchestra/tools.py"),
    )
    for component, callable_name, kind, module in expected:
        if (component["availability"] != "executable" or component["backend"] != "orchestra"
                or component["callable"] != callable_name or component["kind"] != kind
                or component["source"]["module"] != module or not component["source"]["included"]):
            raise ValueError("Unsupported source component implementation")
        schema = component["input_schema"]
        if (set(schema) != {"type", "properties", "required", "additionalProperties"}
                or schema["type"] != "object" or schema["additionalProperties"] is not False
                or set(schema["properties"]) != {"source_id", "section", "offset"}):
            raise ValueError("Unsupported source component input contract")
    ap, ip = acquire["input_schema"]["properties"], inspect["input_schema"]["properties"]
    sections = ["protocol", "population", "arms", "endpoints", "safety", "limitations"]
    if (set(acquire["input_schema"]["required"]) != {"source_id"}
            or set(inspect["input_schema"]["required"]) != {"source_id", "section", "offset"}
            or ap["source_id"] != {"type": "string", "maxLength": 80}
            or ip["source_id"] != ap["source_id"]
            or ap["section"] != {"type": "string", "maxLength": 40, "enum": sections}
            or ip["section"] != {"type": "string", "maxLength": 80}
            or ap["offset"] != {"type": "integer", "minimum": 0, "maximum": 1000000}
            or ip["offset"] != ap["offset"]
            or acquire["output_schema"] != inspect["output_schema"]):
        raise ValueError("Incompatible source component schemas")
    if SCOPED_NATIVE_CALLABLES.get(review_id) != "native_research.ScopedTools.review_source":
        raise ValueError("Composite requires the canonical scoped review_source handler")
    allowed_agents = sorted(set(acquire["allowed_agents"]) & set(inspect["allowed_agents"]))
    domains = sorted(set(acquire["applicability"]["domains"]) & set(inspect["applicability"]["domains"]))
    owner = acquire["owner"]
    if not allowed_agents or not domains or owner not in allowed_agents:
        raise ValueError("Composite has no valid common authority")
    descriptor = deepcopy(acquire)
    descriptor.update(
        tool_id=review_id, aliases=[], owner=owner, allowed_agents=allowed_agents,
        callable=SCOPED_NATIVE_CALLABLES[review_id],
        input_schema=dict(type="object", properties=deepcopy(ap),
                          required=["source_id", "section", "offset"], additionalProperties=False),
        required_data=["source_id", "section", "offset", "exact_subject_bound_frozen_source"],
        applicability=dict(
            domains=domains,
            prerequisites=[
                "scoped_native_executor_required",
                "Explicitly allowed action for the same subject and frozen source ID",
                "Both component source/cutoff and original-byte checks must pass",
                "Acquire and inspect component receipts are retained separately",
            ]),
        dependencies=sorted(set(acquire["dependencies"]) | set(inspect["dependencies"]) | {"native_research.py"}),
        completion_criteria=[
            "actual_validated_receipt", "applicable_bound_inputs",
            "both_component_operations_recorded", "result_linked_to_obligation_or_explicit_abstention",
        ],
        limitations=[
            "Composite authority is no wider than source.acquire intersect source.inspect.",
            "Only source IDs and sections bound by the scoped executor; no arbitrary URL/path or subject.",
            "Registry presence does not add a ready action or expand a model menu.",
            "Engineering contract only; merged model/clinical qualification requires separate current receipts.",
        ],
    )
    descriptor["source"]["commit"] = "reviewed scoped source.review composition; exact bytes pinned by source.sha256"
    prior = by_id.get(review_id)
    if prior is not None and prior != descriptor:
        raise ValueError("Existing source.review descriptor differs; review the migration explicitly")
    if prior is None:
        data["tools"].append(descriptor)
        data["tools"].sort(key=lambda row: row["tool_id"])
    for specialist in data["agents"]:
        ids = set(specialist["tool_ids"])
        if specialist["agent_id"] in allowed_agents:
            ids.add(review_id)
        else:
            ids.discard(review_id)
        specialist["tool_ids"] = sorted(ids)
    for module in data["modules"]:
        ids = set(module["tool_ids"])
        if module["module"] == descriptor["source"]["module"] or module["module"] in descriptor["dependencies"]:
            ids.add(review_id)
        else:
            ids.discard(review_id)
        module["tool_ids"] = sorted(ids)
    result = validate_registry(data)
    if not result["valid"]:
        raise ValueError("Invalid composite draft: " + "; ".join(result["errors"][:3]))
    return data


def refresh_source_manifest(value=None):
    """Return a refreshed draft snapshot without writing anything.

    Use after the integration owner has reviewed changed code and contracts.
    Refreshing a hash is not scientific validation or schema compatibility proof.
    Domain audits become executable only when the actual audit callable exists.
    """
    data = registry() if value is None else deepcopy(value)
    for t in data["tools"]:
        src = t["source"]
        if not _safe_module(src["module"]):
            raise ValueError("Unsafe module path")
        path = (ROOT / src["module"]).resolve()
        present = ROOT in path.parents and path.is_file()
        src["included"] = present
        src["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest() if present else None
        if t["backend"] == "agent_research":
            parsed = ast.parse(path.read_text(encoding="utf-8")) if present else None
            ready = parsed is not None and any(isinstance(n, ast.FunctionDef) and n.name == "audit_domain" for n in parsed.body)
            t["availability"] = "executable" if ready else "catalog_only"
    known = {m["module"] for m in data["modules"]}
    for name in ("agent_capability_registry.py", "agent_research.py", "agent_observer.py"):
        if name not in known and (ROOT / name).is_file():
            data["modules"].append(dict(module=name, owner="strategy" if name == "agent_research.py" else "evidence_integrity", classification="runtime_or_support",
                                        sha256="", public_callables=[], dependencies=[], description="",
                                        tool_ids=[], coverage="source_inventory_not_execution_evidence"))
    for m in data["modules"]:
        if not _safe_module(m["module"]):
            raise ValueError("Unsafe module path")
        path = (ROOT / m["module"]).resolve()
        if ROOT not in path.parents or not path.is_file():
            raise ValueError("Missing source module: " + m["module"])
        m["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        if path.suffix == ".py":
            tree = ast.parse(path.read_text(encoding="utf-8"))
            m["public_callables"] = sorted(set(n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and not n.name.startswith("_")))
            m["dependencies"] = [ast.unparse(n) for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
            m["description"] = (ast.get_docstring(tree) or "")[:600]
        m["tool_ids"] = sorted(t["tool_id"] for t in data["tools"] if t["source"]["module"] == m["module"] or m["module"] in t["dependencies"])
    data["modules"].sort(key=lambda m: m["module"])
    return data
