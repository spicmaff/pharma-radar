"""Bounded, auditable execution of existing scientific contracts.

This module has no network client, model call, background job or data writer.
Availability is distinct from execution. Requests bind to a dossier and preserve
the difference between observations, deterministic calculations and scenarios.
"""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future
from copy import deepcopy
from datetime import date
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import threading
import time

SCHEMA = "science-tool-request/1"
VERSION = "science-runtime/1"
MAX_REQUESTS = 16
MAX_REQUEST_BYTES = 524288
MAX_MONTE_CARLO_DRAWS = 2000
CLINICAL_KINDS = {
    "binary_single": ["endpoint_proportion", "safety_counts"],
    "binary_comparison": ["endpoint_proportion", "safety_counts"],
    "published_ratio": ["contrast"],
    "landmark_comparison": ["published_endpoint"],
    "survival": ["individual_time_to_event"],
    "competing_risks": ["individual_competing_risks"],
    "meta_analysis": ["study_effect_estimate"],
    "bayesian_meta_analysis": ["study_effect_estimate"],
    "network_meta_analysis": ["network_contrast"],
}
# Required and optional keys; unknown fields fail closed instead of disappearing.
COMMERCIAL_INPUTS = {
    "evaluate": ({"case"}, set()),
    "sensitivity": ({"case", "changes"}, set()),
    "uncertainty": ({"case", "parameters", "n", "seed"}, {"correlation", "counterfactual"}),
    "range_scenarios": ({"case", "ranges"}, set()),
    "information_value": ({"states", "actions", "information_cost", "payoff_unit"}, {"signals"}),
    "real_option": ({"tree", "annual_discount_rate", "payoff_unit", "valuation_month"}, set()),
    "portfolio": ({"entries", "budget", "capacities", "objective"}, {"allow_conditional"}),
    "forecast_backtest": ({"history", "min_train", "unit", "observation_kind"},
                          {"count_scale", "rounding_resolution", "allow_rounded_proxy",
                           "prior_shape", "prior_rate", "interval_mass"}),
    "count_forecast": ({"counts", "future_exposure"}, {"exposures", "prior_shape", "prior_rate", "interval_mass"}),
    "game": ({"payoffs"}, set()),
    "course_consumption": ({"spec"}, set()),
    "price_terms": ({"payload", "sku", "year"}, set()),
    "population_funnel": ({"base", "conditional_factors"}, set()),
}
METHOD_FILES = (
    "agent_research.py", "agent_capability_registry.py", "agent_observer.py",
    "planning/agent_capability_registry.json",
    "science_runtime.py", "unified_decision.py", "clinical_intelligence.py", "clinical_statistics.py",
    "clinical_effect_context.py",
    "clinical_registry_results.py", "clinical_criterion_requirements.py",
    "commercial_intelligence.py", "commercial_methods.py", "commercial_bridge.py",
    "commercial_evidence.py", "commercial_portfolio.py", "economics_ledger.py",
    "price_bridge.py", "publication_evidence_runtime.py", "semantic_predicates.py",
    "publication_reported_observations.py",
)
_CACHE = OrderedDict()
_LOCK = threading.RLock()
_CLINICAL_PENDING = {}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=1)
def method_manifest():
    root = Path(__file__).parent
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in METHOD_FILES if (root / name).is_file()}


def clear_cache():
    with _LOCK:
        _CACHE.clear()
        _CLINICAL_PENDING.clear()
    method_manifest.cache_clear()


def _get(key):
    with _LOCK:
        if key not in _CACHE:
            return None
        _CACHE.move_to_end(key)
        return deepcopy(_CACHE[key])


def _put(key, value):
    with _LOCK:
        _CACHE[key] = deepcopy(value)
        _CACHE.move_to_end(key)
        while len(_CACHE) > 128:
            _CACHE.popitem(last=False)


def request_binding(card):
    cutoff = ((card.get("evidence") or {}).get("as_of")
              or (card.get("research_scope") or {}).get("query", {}).get("end")
              or (card.get("economics") or {}).get("as_of"))
    if not isinstance(card.get("key"), str) or not card["key"]:
        raise ValueError("A dossier asset is required")
    if not isinstance(cutoff, str):
        raise ValueError("An explicit dossier cutoff is required")
    date.fromisoformat(cutoff)
    scope = {"research_scope": card.get("research_scope"),
             "conditions": card.get("conditions"),
             "clinical": [{"nct": c.get("nct"), "role": c.get("role"),
                           "cohort_status": c.get("cohort_status"),
                           "conditions": c.get("conditions"), "cohort": c.get("cohort")}
                          for c in card.get("clinical", [])],
             "focus": (card.get("evidence") or {}).get("focus"),
             "normalization": card.get("normalization")}
    return {"asset": card["key"], "as_of": cutoff, "scope_sha256": digest(scope)}


def market_scope(card):
    query = (card.get("research_scope") or {}).get("query") or {}
    present = "semantic_query" in query or "semantic_query" in card
    semantic = query.get("semantic_query") if "semantic_query" in query else card.get("semantic_query")
    if not present:
        return {"requested_markets": ["RU"], "supported_markets": ["RU"], "evaluation_allowed": True,
                "basis": "legacy_RU_scope_without_semantic_market_contract", "reason": None}
    retrieval = semantic.get("retrieval") if isinstance(semantic, dict) else None
    markets = retrieval.get("market_countries") if isinstance(retrieval, dict) else None
    valid = isinstance(markets, list) and bool(markets) and all(isinstance(m, str) for m in markets)
    requested = sorted(set(markets)) if valid else []
    allowed = requested == ["RU"]
    return {"requested_markets": requested, "supported_markets": ["RU"], "evaluation_allowed": allowed,
            "basis": "semantic_query.retrieval.market_countries",
            "reason": None if allowed else "market_scope_not_supported: existing commercial evaluator is scoped to RU; requested " + ",".join(requested or ["unresolved"])}


def tool_catalog():
    tools = []
    for operation, kinds in CLINICAL_KINDS.items():
        tools.append({"tool": "clinical." + operation, "input_contract": "clinical-intelligence/1",
                      "accepted_claim_kinds": list(kinds), "execution": "explicit_bound_request",
                      "required": ["input_claim_ids", "parameters"],
                      "automatic_observation_projection": operation in {
                          "binary_single", "binary_comparison", "published_ratio", "landmark_comparison"}})
    for operation, (required, optional) in COMMERCIAL_INPUTS.items():
        tools.append({"tool": "commercial." + operation,
                      "input_contract": "commercial-case/1" if "case" in required else SCHEMA,
                      "required": sorted(required), "optional": sorted(optional),
                      "execution": "explicit_bound_request",
                      "output_is_validated_forecast": False})
    return {"schema": VERSION, "tools": tools, "request_schema": SCHEMA,
            "max_requests_per_card": MAX_REQUESTS,
            "max_request_bytes": MAX_REQUEST_BYTES,
            "max_monte_carlo_draws": MAX_MONTE_CARLO_DRAWS}


def event(tool, status, *, outcome=None, reason=None, input_hash=None, result_hash=None, **extra):
    if status not in {"invoked", "blocked", "inapplicable", "cached", "retained"}:
        raise ValueError("Unknown execution status")
    return dict(tool=tool, status=status, invoked=status == "invoked", outcome=outcome,
                reason=reason, input_sha256=input_hash, result_sha256=result_hash,
                method_manifest_sha256=digest(method_manifest()), **extra)


def _verified_replay(key, contract, verifier):
    """Share only deterministic calculation work. Every reader validates its own context."""
    with _LOCK:
        saved = _get(key)
        if saved is not None:
            return saved, True
        flight = _CLINICAL_PENDING.get(key)
        leader = flight is None
        if leader:
            flight = Future()
            _CLINICAL_PENDING[key] = flight
    if not leader:
        return deepcopy(flight.result()), True
    try:
        result = verifier(contract, recompute=True)
        with _LOCK:
            # An explicit cache reset detaches prior work from the new cache.
            if _CLINICAL_PENDING.get(key) is flight:
                _put(key, result)
        flight.set_result(deepcopy(result))
        return result, False
    except BaseException as exc:
        flight.set_exception(exc)
        raise
    finally:
        with _LOCK:
            if _CLINICAL_PENDING.get(key) is flight:
                del _CLINICAL_PENDING[key]


def verify_clinical(card):
    """Replay once per complete contract/method hash; never trust a saved valid flag."""
    import clinical_intelligence as ci
    contract = card.get("clinical_intelligence")
    if not isinstance(contract, dict):
        return {"valid": False, "errors": ["clinical_contract_missing"], "recomputed": False}, False
    if (contract.get("assessments") or {}).get("extraction_mode") == "frozen_publication_benchmark":
        return {"valid": False, "errors": ["standalone_benchmark_not_dossier"], "recomputed": False}, False
    try:
        binding = request_binding(card)
        if contract.get("asset") != binding["asset"] or contract.get("as_of") != binding["as_of"]:
            return {"valid": False, "errors": ["clinical_contract_scope_mismatch"], "recomputed": False}, False
        context = ci.validate_dossier_binding(contract, card)
        if not context["valid"]:
            return dict(context, recomputed=False), False
        if card.get("publication_evidence") or any(c.get("publication_binding") or c.get("source", {}).get("source_type") == "primary_publication" for c in contract.get("claims", [])):
            from publication_evidence_runtime import verify_attached
            publication_verdict = verify_attached(card)
            if not publication_verdict["valid"]:
                return {"valid": False, "errors": publication_verdict["errors"], "recomputed": False}, False
        current_claims = {c.get("id"): c for c in (card.get("evidence") or {}).get("claims", [])
                          if isinstance(c, dict)}
        statuses = (card.get("research_scope") or {}).get("cohort_status") or {}
        clinical_rows = {c.get("nct"): c for c in card.get("clinical", []) if isinstance(c, dict)}
        for claim in contract.get("claims", []):
            origin = claim.get("origin_claim_id")
            if origin:
                source = current_claims.get(origin)
                if source is None or any(source.get(k) != claim.get(k)
                                         for k in ("study", "population", "scope", "source", "kind")):
                    return {"valid": False, "errors": ["dossier_evidence_changed"], "recomputed": False}, False
                if any(claim.get("value", {}).get(k) != v and not (k == "benefit" and claim.get("value", {}).get(k) is None)
                       for k, v in (source.get("value") or {}).items()):
                    return {"valid": False, "errors": ["dossier_evidence_changed"], "recomputed": False}, False
            row = clinical_rows.get(claim.get("study"))
            publication = (claim.get("publication_binding")
                           or claim.get("source", {}).get("source_type") == "primary_publication")
            if not publication and row is None:
                return {"valid": False, "errors": ["clinical_study_row_missing"], "recomputed": False}, False
            if row and claim.get("population") != row.get("conditions"):
                return {"valid": False, "errors": ["clinical_population_changed"], "recomputed": False}, False
            if row and (row.get("role") != "EXPERIMENTAL"
                        or statuses.get(claim.get("study"), row.get("cohort_status", "in_scope")) != "in_scope"
                        or row.get("protocol_integrity")):
                return {"valid": False, "errors": ["clinical_scope_changed"], "recomputed": False}, False
        # The outer research trace is added after verification and hashes this
        # receipt itself. Every source-bearing evidence field remains in the key.
        evidence={k:v for k,v in (card.get("evidence") or {}).items() if k!="research_trace_binding"}
        key = "verify:" + digest([VERSION, method_manifest(), binding, contract,
                                  evidence, card.get("publication_evidence")])
        return _verified_replay(key, contract, ci.validate_contract)
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError, RecursionError) as exc:
        return {"valid": False, "errors": [str(exc)], "recomputed": False}, False


def _keys(value, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError("inputs must be an object")
    missing, extra = set(required) - set(value), set(value) - set(required) - set(optional)
    if missing or extra:
        raise ValueError("Input fields: missing=" + ",".join(sorted(missing)) +
                         "; unsupported=" + ",".join(sorted(extra)))


def _basis(request, cutoff):
    """A general numerical table is a scenario unless dated sources are supplied."""
    basis = request.get("basis")
    if not isinstance(basis, dict):
        raise ValueError("An explicit basis with status, owner and reason is required")
    _keys(basis, {"status", "owner", "reason"}, {"sources"})
    if not all(isinstance(basis.get(k), str) and basis[k].strip() for k in ("owner", "reason")):
        raise ValueError("Input basis needs an owner and reason")
    if basis.get("status") not in {"assumption", "observed"}:
        raise ValueError("Unknown/disputed inputs cannot be made numeric by a tool")
    if basis["status"] == "observed":
        sources = basis.get("sources")
        if not isinstance(sources, list) or not sources:
            raise ValueError("Observed numerical tables require dated source provenance")
        for source in sources:
            if not isinstance(source, dict) or not source.get("locator"):
                raise ValueError("Missing source locator")
            if not str(source.get("url", "")).startswith(("https://", "local:")):
                raise ValueError("Source URL/identifier is required")
            sha = source.get("sha256", "")
            if not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
                raise ValueError("Source SHA256 is required")
            dates = [date.fromisoformat(source[k]) for k in ("document_date", "available_by", "retrieved_at")]
            if not dates[0] <= dates[1] <= dates[2] or dates[1] > date.fromisoformat(cutoff):
                raise ValueError("Source dates are inconsistent or after cutoff")
    return deepcopy(basis)


def _bound_case(card, case):
    from commercial_bridge import scope_for_card
    market = market_scope(card)
    if not market["evaluation_allowed"]:
        raise ValueError(market["reason"])
    if not isinstance(case, dict) or case.get("schema") != "commercial-case/1":
        raise ValueError("A commercial-case/1 is required")
    expected = scope_for_card(card)
    if any((case.get("scope") or {}).get(k) != v for k, v in expected.items()):
        raise ValueError("Commercial case asset/cohort/territory/cutoff mismatch")
    return case


def _commercial_gate(card, operation, inputs):
    """Preflight does not count as invoking the scientific calculator."""
    if "case" in inputs:
        _bound_case(card, inputs["case"])
    if operation == "sensitivity":
        changes = inputs["changes"]
        if not isinstance(changes, dict) or sum(len(v) if isinstance(v, list) else 10000 for v in changes.values()) > 64:
            raise ValueError("Sensitivity needs at most 64 explicitly listed alternatives")
    elif operation == "uncertainty":
        if type(inputs["n"]) is not int or not 1 <= inputs["n"] <= MAX_MONTE_CARLO_DRAWS:
            raise ValueError("Monte Carlo draw budget exceeded")
        if type(inputs["seed"]) is not int:
            raise ValueError("An integer Monte Carlo seed is required")
    elif operation == "portfolio":
        entries = inputs["entries"]
        if not isinstance(entries, list) or not 1 <= len(entries) <= 20:
            raise ValueError("Portfolio requires 1..20 explicit cases")
        if not all(isinstance(e, dict) and isinstance(e.get("case"), dict) for e in entries):
            raise ValueError("Every portfolio entry requires an explicit case")
        expected = request_binding(card)
        if not any((e["case"].get("scope") or {}).get("candidate_id") == expected["asset"] for e in entries):
            raise ValueError("Portfolio does not include the bound dossier")
        for e in entries:
            scope = e["case"].get("scope") or {}
            if scope.get("as_of") != expected["as_of"] or scope.get("territory") != "RU":
                raise ValueError("Portfolio cases require the same cutoff and territory")
            if scope.get("candidate_id") == expected["asset"]:
                _bound_case(card, e["case"])


def _commercial(card, operation, inputs):
    import commercial_intelligence as ci
    import commercial_methods as cm
    import commercial_evidence as ce
    if operation == "evaluate":
        return ci.evaluate_case(inputs["case"])
    if operation == "sensitivity":
        return ci.sensitivity(**inputs)
    if operation == "uncertainty":
        return ci.uncertainty(**inputs)
    if operation == "range_scenarios":
        return ci.range_scenarios(**inputs)
    if operation == "information_value":
        return cm.finite_information_value(**inputs)
    if operation == "real_option":
        return cm.real_option_tree(**inputs)
    if operation == "portfolio":
        from commercial_portfolio import portfolio_from_cases
        return portfolio_from_cases(**inputs)
    if operation == "forecast_backtest":
        return cm.rolling_origin_backtest(**inputs)
    if operation == "count_forecast":
        return cm.gamma_poisson_forecast(**inputs)
    if operation == "game":
        return cm.finite_game(**inputs)
    if operation == "course_consumption":
        return ce.course_consumption(**inputs)
    if operation == "price_terms":
        return ce.manufacturer_price_terms(**inputs)
    if operation == "population_funnel":
        return ci.population_funnel(**inputs)
    raise ValueError("Unsupported scientific operation")


def commercial_receipt_fields(result):
    """Keep function execution distinct from the scientific/financial result."""
    native_status = result.get("status") if isinstance(result, dict) else None
    outcome = native_status if isinstance(native_status, str) and native_status else "evaluated"
    return {"outcome": outcome, "result_status": native_status}


def dispatch_request(card, request):
    """Execute one strict request; return result + honest runtime receipt.

    This function never persists or mutates a dossier. Clinical outputs contain
    a new checked contract. Commercial outputs remain labelled scenario results.
    """
    started = time.monotonic()
    tool = request.get("tool") if isinstance(request, dict) else None
    invoked = False
    input_hash = None
    try:
        _keys(request, {"schema", "tool", "binding", "inputs"}, {"basis", "request_id"})
        raw = json.dumps(request, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > MAX_REQUEST_BYTES:
            raise ValueError("Scientific request byte budget exceeded")
        if request["schema"] != SCHEMA or request["binding"] != request_binding(card):
            raise ValueError("Scientific request schema or dossier binding mismatch")
        if not isinstance(tool, str) or tool.count(".") != 1:
            raise ValueError("A registered scientific tool is required")
        family, operation = tool.split(".")
        inputs = request["inputs"]
        input_hash = digest(request)
        basis = None
        if family == "clinical":
            if operation not in CLINICAL_KINDS:
                raise ValueError("Unsupported clinical operation")
            _keys(inputs, {"input_claim_ids", "parameters"})
            if "basis" in request:
                raise ValueError("Clinical inputs come from admitted claims, not request-level scenario data")
            if not isinstance(inputs["input_claim_ids"], list) or not inputs["input_claim_ids"]:
                raise ValueError("Explicit clinical claim IDs are required")
            if not isinstance(inputs["parameters"], dict):
                raise ValueError("Clinical parameters must be an object")
            valid, _ = verify_clinical(card)
            if not valid["valid"]:
                raise ValueError("Invalid clinical contract: " + ",".join(valid["errors"]))
            contract = card["clinical_intelligence"]
            anchor = contract
        elif family == "commercial" and operation in COMMERCIAL_INPUTS:
            _keys(inputs, *COMMERCIAL_INPUTS[operation])
            if "case" not in inputs:
                basis = _basis(request, request["binding"]["as_of"])
            elif "basis" in request:
                basis = _basis(request, request["binding"]["as_of"])
            _commercial_gate(card, operation, inputs)
            anchor = card.get("commercial"), request["binding"]
        else:
            raise ValueError("Unsupported scientific tool")
        key = "dispatch:" + digest([request, anchor, method_manifest()])
        cached = _get(key)
        if cached is not None:
            cached["receipt"]["status"] = "cached"
            cached["receipt"]["invoked"] = False
            cached["receipt"]["elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)
            return cached
        receipt_extra = {}
        if family == "clinical":
            import clinical_intelligence as ci
            existing = next((c for c in contract.get("calculations", [])
                             if c.get("operation") == operation
                             and c.get("input_claim_ids") == inputs["input_claim_ids"]
                             and c.get("parameters") == inputs["parameters"]), None)
            if existing is not None:
                result = {"contract": deepcopy(contract), "calculation": deepcopy(existing)}
                outcome, status = existing["status"], "retained"
            else:
                invoked = True
                extended = ci.calculate_request(contract, operation, **inputs)
                check = ci.validate_contract(extended, recompute=True)
                if not check["valid"]:
                    raise ValueError("Returned clinical contract failed replay: " + ",".join(check["errors"]))
                result = {"contract": extended, "calculation": extended["calculations"][-1]}
                outcome, status = result["calculation"]["status"], "invoked"
            evidence_class = "reproducible_calculation_from_admitted_claims"
        else:
            invoked = True
            result = _commercial(card, operation, inputs)
            receipt_extra = commercial_receipt_fields(result)
            outcome, status = receipt_extra.pop("outcome"), "invoked"
            evidence_class = "conditional_computation_not_validated_forecast"
        result_hash = digest(result)
        response = {"schema": VERSION, "ok": True, "tool": tool, "result": result,
                    "evidence_class": evidence_class, "input_basis": basis,
                    "implementation_allowed": False, "persisted": False,
                    "receipt": event(tool, status, outcome=outcome, input_hash=input_hash,
                                     result_hash=result_hash,
                                     elapsed_ms=round((time.monotonic() - started) * 1000, 3),
                                     **receipt_extra)}
        _put(key, response)
        return response
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, RecursionError) as exc:
        return {"schema": VERSION, "ok": False, "tool": tool, "result": None,
                "implementation_allowed": False, "persisted": False,
                "receipt": event(tool or "unrecognized", "invoked" if invoked else "blocked",
                                 outcome="rejected", reason=str(exc), input_hash=input_hash,
                                 elapsed_ms=round((time.monotonic() - started) * 1000, 3))}


def execute_requests(card, requests=None):
    """Execute a bounded batch on a copy; reject an oversized batch as a whole."""
    out = deepcopy(card)
    requests = out.get("science_requests", []) if requests is None else requests
    if not isinstance(requests, list) or len(requests) > MAX_REQUESTS:
        return out, [{"schema": VERSION, "ok": False, "result": None,
                      "receipt": event("science.batch", "blocked", outcome="rejected",
                                       reason="Expected a list of at most 16 scientific requests")}]
    responses = []
    for request in requests:
        result = dispatch_request(out, request)
        responses.append(result)
        if result["ok"] and str(result["tool"]).startswith("clinical."):
            out["clinical_intelligence"] = result["result"]["contract"]
            out.setdefault("policy", {})["scientific_evidence"] = {
                **out["clinical_intelligence"]["decision_projection"],
                "contract_hash": out["clinical_intelligence"]["contract_hash"],
                "evidence_validation": out["clinical_intelligence"]["evidence_validation"]}
    return out, responses
