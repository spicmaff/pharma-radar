"""Therapy-line and evidence-scope constraints, independent of lexical retrieval."""
from copy import deepcopy
import re

from .contract import SLOTS, empty_context, lexical_key


def normalize_therapy_line(value):
    raw = deepcopy(value)
    if isinstance(value, dict):
        lo, hi = value.get("line_min"), value.get("line_max")
        if type(lo) is int and lo >= 1 and (hi is None or type(hi) is int and hi >= lo):
            return dict(raw=raw, status="normalized", value=dict(line_min=lo, line_max=hi,
                setting=value.get("setting")), issues=[])
        return dict(raw=raw, status="invalid", value=None, issues=["invalid_therapy_line_bounds"])
    text = lexical_key(value)
    translated = {
        "first-line": 1, "first line": 1, "первая линия": 1, "1-я линия": 1,
        "second-line": 2, "second line": 2, "вторая линия": 2, "2-я линия": 2,
        "third-line": 3, "third line": 3, "третья линия": 3, "3-я линия": 3,
    }
    line = translated.get(text)
    match = re.fullmatch(r"(?:line\s+|линия\s+)?([1-9]\d*)(?:l|л|\s*(?:st|nd|rd|th)[- ]line)?", text)
    if match:
        line = int(match[1])
    if line:
        return dict(raw=raw, status="normalized", value=dict(line_min=line, line_max=line, setting=None), issues=[])
    match = re.fullmatch(r"([1-9]\d*)(?:l|л)?\+|([1-9]\d*)[- ](?:я\s+)?линия и (?:далее|позднее)", text)
    if match:
        return dict(raw=raw, status="normalized", value=dict(line_min=int(next(g for g in match.groups() if g)),
                    line_max=None, setting=None), issues=[])
    settings = {"adjuvant": "adjuvant", "адъювантная": "adjuvant",
                "neoadjuvant": "neoadjuvant", "неоадъювантная": "neoadjuvant",
                "maintenance": "maintenance", "поддерживающая": "maintenance"}
    if text in settings:
        return dict(raw=raw, status="normalized", value=dict(line_min=None, line_max=None,
                    setting=settings[text]), issues=["treatment_setting_does_not_determine_line"])
    return dict(raw=raw, status="ambiguous" if text else "invalid", value=None,
                issues=["line_not_inferred_from_relapse_or_prior_treatment"])


def bind_context(context_id, resolutions, *, source_ids=()):
    """Build all 16 dimensions; unresolved hypotheses are never 'known'."""
    context = empty_context(context_id, source_ids=source_ids)
    for kind, results in resolutions.items():
        if kind not in SLOTS:
            raise ValueError("Unsupported context dimension: " + kind)
        if isinstance(results, dict):
            results = [results]
        ids = sorted({r["canonical_id"] for r in results if r.get("canonical_id")})
        complete = bool(results) and all(r.get("status") == "resolved" for r in results)
        status = "known" if complete else ("conflict" if any(r.get("status") == "conflict" for r in results)
                    else "ambiguous" if results else "unknown")
        refs = sorted(set(source_ids) | {sid for r in results for sid in r.get("evidence_source_ids", [])})
        context["slots"][kind] = dict(status=status, entity_ids=ids, source_ids=refs)
    return context


def effect_scope_guard(observed, requested, *, required=None):
    """Permit reuse only inside an explicitly equal complete estimand scope.

    This checks scope compatibility, not causal validity, clinical benefit,
    independence of cohorts, or the validity of the original evidence gate.
    """
    core = ("indication", "cohort", "therapy_line", "protocol", "study_arm", "outcome")
    required = tuple(dict.fromkeys(core + tuple(required or ())))
    reasons = []
    left, right = observed.get("slots", {}), requested.get("slots", {})
    for kind in required:
        a, b = left.get(kind, {}), right.get(kind, {})
        if a.get("status") != "known" or b.get("status") != "known" or not a.get("entity_ids") or not b.get("entity_ids"):
            reasons.append("unknown_" + kind)
        elif set(a["entity_ids"]) != set(b["entity_ids"]):
            reasons.append("different_" + kind)
    active = ("combination", "product", "formulation", "molecule")
    kind_a = next((k for k in active if left.get(k, {}).get("status") == "known" and left[k].get("entity_ids")), None)
    kind_b = next((k for k in active if right.get(k, {}).get("status") == "known" and right[k].get("entity_ids")), None)
    if kind_a is None or kind_b is None:
        reasons.append("intervention_identity_unknown")
    elif kind_a != kind_b:
        reasons.append("different_intervention_granularity")
    elif set(left[kind_a]["entity_ids"]) != set(right[kind_b]["entity_ids"]):
        reasons.append("different_intervention")
    # Every explicitly populated intervention dimension constrains reuse.
    # A product cannot hide a contradictory formulation or an unresolved regimen.
    for kind in active:
        a, b = left.get(kind, {}), right.get(kind, {})
        populated = a.get("entity_ids") or b.get("entity_ids") or a.get("status") in ("ambiguous", "conflict") or b.get("status") in ("ambiguous", "conflict")
        if populated:
            if a.get("status") != "known" or b.get("status") != "known":
                reasons.append("unknown_or_conflicting_" + kind)
            elif set(a.get("entity_ids", [])) != set(b.get("entity_ids", [])):
                reasons.append("different_" + kind)
    for kind in ("biomarker", "target"):
        a, b = left.get(kind, {}), right.get(kind, {})
        if a.get("entity_ids") or b.get("entity_ids"):
            if a.get("status") != "known" or b.get("status") != "known":
                reasons.append("unknown_" + kind)
            elif set(a["entity_ids"]) != set(b["entity_ids"]):
                reasons.append("different_" + kind)
    # A caller cannot turn a previous admission failure into a successful claim.
    if observed.get("source_admission_ready") is not True:
        reasons.append("original_evidence_admission_not_confirmed")
    return dict(compatible=not reasons, effect_transfer_allowed=not reasons,
                reasons=reasons, proves_benefit=False, may_pool_populations=False)
