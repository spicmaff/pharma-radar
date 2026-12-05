"""Adaptive resource admission, distinct from clinical value-of-information."""
from .contracts import ContractError


DEFAULTS = {
    "FAST": {"max_tool_calls": 8, "max_model_calls": 0, "max_tokens": 0, "max_seconds": 30},
    "FULL": {"max_tool_calls": 8, "max_model_calls": 8, "max_tokens": 30000, "max_seconds": 300},
    "DEEP": {"max_tool_calls": 16, "max_model_calls": 12, "max_tokens": 50000, "max_seconds": 600},
}


def configure(mode, supplied, domains):
    if not isinstance(supplied, dict) or set(supplied) - set(DEFAULTS[mode]):
        raise ContractError("unrecognized budget configuration")
    limits = dict(DEFAULTS[mode], **supplied)
    for key, value in limits.items():
        if type(value) is not int or value < 0 or value > 10000000:
            raise ContractError("budget limits must be bounded nonnegative integers")
    if mode != "FAST" and any(limits[k] == 0 for k in limits):
        raise ContractError("research budgets must be positive")
    return {"hard": limits, "soft_tool_allowance": min(limits["max_tool_calls"], max(6, domains * 2)),
            "extensions": [], "heuristic": "observed_source_novelty_and_unresolved_obligations; not calibrated EVSI"}


def exhausted(state, kind, token_reserve=0):
    budget, usage = state["budget"]["hard"], state["usage"]
    if charged_seconds(state) >= budget["max_seconds"]:
        return "walltime_budget"
    if kind == "model":
        if usage.get("model_attempts", usage["model_calls"]) >= budget["max_model_calls"]:
            return "model_call_budget"
        if usage["charged_tokens"] + token_reserve > budget["max_tokens"]:
            return "token_budget"
    if kind == "tool" and usage["tool_calls"] >= budget["max_tool_calls"]:
        return "tool_call_budget"
    return None


def charged_seconds(state):
    return state["usage"]["active_seconds"] + state["usage"].get("interrupted_seconds_reserve", 0.0)


def extend(state):
    """DEEP expands only after recorded information gain; hard ceilings never move."""
    b = state["budget"]
    if state["request"]["mode"] != "DEEP" or state["usage"]["tool_calls"] < b["soft_tool_allowance"]:
        return True
    last = b["extensions"][-1] if b["extensions"] else {}
    verified = len({(g["domain"], e["source_id"], e["quote"]) for g in state["gaps"].values() for e in g["evidence"]})
    calculations = len({c["result_hash"] for c in state["calculations"]})
    candidate = state["request"]["candidate"]["name"].casefold()
    ncts = set(state["request"]["scope"].get("nct_ids", []))
    cutoff = state["request"]["scope"]["as_of"]
    relevant = {s["url"] for s in state["sources"].values()
                if s.get("date") and s["date"] <= cutoff and
                (ncts.intersection(s.get("ncts", [])) or candidate in s["content"].casefold())}
    progress = 2*(verified-last.get("verified_units", 0)) + 2*(calculations-last.get("calculations", 0)) + len(relevant)-last.get("relevant_sources", 0)
    unresolved = sum(g["status"] != "supported_bounded" for g in state["gaps"].values())
    if progress <= 0 or unresolved == 0:
        return False
    increment = max(3, min(16, 2 * progress + unresolved))
    old = b["soft_tool_allowance"]
    new = min(b["hard"]["max_tool_calls"], old + increment)
    b["soft_tool_allowance"] = new
    b["extensions"].append({"at_tool_call": state["usage"]["tool_calls"], "from": old, "to": new,
                             "sources": len(state["sources"]), "verified_units": verified, "calculations": calculations,
                             "relevant_sources": len(relevant), "unresolved": unresolved,
                             "reason": "new admitted quotes, deterministic calculations or distinct scope-relevant source URLs"})
    return new > old
