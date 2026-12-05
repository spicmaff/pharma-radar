"""Deterministic specialist assignment and conservative source/arm scope gates.

These checks are controller rules, not model competence or independent review.
Unknown scope and unknown question types remain open.
"""
from __future__ import annotations

import re
from copy import deepcopy
from functools import lru_cache

DOMAIN_OWNERS = {
    "identity": "normalization", "normalization": "normalization",
    "protocol": "clinical", "clinical": "clinical", "safety": "clinical",
    "safety_calculation": "biostatistics", "biostatistics": "biostatistics",
    "literature": "literature", "regulatory": "regulatory", "rights": "patents",
    "patents": "patents", "production": "manufacturing", "manufacturing": "manufacturing",
    "market": "economics", "need": "economics", "funding": "economics",
    "economics": "economics", "economic_calculation": "economics",
    "forecast": "forecasting", "strategy": "strategy", "competition": "strategy",
    "ru_alternatives": "regulatory", "novelty": "molecular_pharmacology",
    "molecular_pharmacology": "molecular_pharmacology", "limitations": "evidence_integrity",
    "provenance": "evidence_integrity",
}
CLINICAL_DOMAINS = {"identity", "protocol", "clinical", "safety", "safety_calculation"}
KEYWORDS = {
    "identity": r"\bidentity\b|\balias|нормализ|идентич|синоним",
    "safety": r"\bsafety\b|adverse|toxicity|безопас|нежелательн|токсич",
    "clinical": r"efficacy|survival|clinical effect|эффективност|выживаем|клиническ",
    "literature": r"publication|literature|full.text|публикац|литератур|полнотекст",
    "regulatory": r"regulat|approval|регулятор|регистраци",
    "rights": r"patent|licen[cs]|патент|лицензи|territorial rights|территориальн.*прав",
    "production": r"manufactur|\bcmc\b|производ|масштабир",
    "economics": r"\bnpv\b|economic|revenue|price|cost|эконом|выручк|цен[ауы]|затрат",
    "forecast": r"forecast|calibrat|прогноз|калибров",
    "competition": r"competit|конкурент|alternative|альтернатив",
    "novelty": r"molecular|target engagement|mechanism|молекуляр|механизм|мишен",
}


def normalize(value):
    return " ".join(re.findall(r"\w+", str(value or "").casefold(), re.UNICODE))


def classify_question(question):
    matches = [domain for domain, pattern in KEYWORDS.items() if re.search(pattern, question, re.I)]
    return matches[0] if len(matches) == 1 else None


def task_domain(gap):
    return gap.get("evidence_domain") or (gap.get("domain") if gap.get("domain") in DOMAIN_OWNERS else None)


def owner_for(domain):
    return DOMAIN_OWNERS.get(domain, "evidence_integrity")


@lru_cache(maxsize=4)
def _registry_digest_at(stamp):
    from .contracts import digest
    from agent_capability_registry import registry
    return digest(registry())


def _registry_digest():
    from agent_capability_registry import REGISTRY_PATH
    st = REGISTRY_PATH.stat()
    return _registry_digest_at((str(REGISTRY_PATH), st.st_mtime_ns, st.st_size))


def capability_context():
    try:
        return {"enforcement": "required", "registry_sha256": _registry_digest()}
    except (ImportError, OSError):
        return {"enforcement": "required", "registry_sha256": None, "status": "unavailable"}


def authorize_call(request, tool_name, domain):
    """New dossier runs enforce all tools. Legacy custom registries stay explicit."""
    owner = owner_for(domain)
    required = (request.get("scope") or {}).get("agent_capability_registry", {}).get("enforcement") == "required"
    production_tool = tool_name.startswith(("trial.", "literature.", "source.", "calculation.", "evidence.", "memory.", "clinical.", "commercial.", "lab."))
    if not required and not production_tool:
        return {"agent_id": owner, "tool_id": tool_name, "authorization": "legacy_custom_registry_not_production_qualified"}
    if not domain or domain not in DOMAIN_OWNERS:
        raise ValueError("An explicitly classified specialist task is required before tool invocation")
    try:
        from agent_capability_registry import authorize
    except ImportError as exc:
        raise ValueError("Agent Capability Registry is unavailable; production tool call blocked") from exc
    if required and request["scope"]["agent_capability_registry"].get("registry_sha256") != _registry_digest():
        raise ValueError("Capability registry differs from the pinned research scope; create a newly planned run")
    authorize(owner, tool_name, purpose=domain)
    return {"agent_id": owner, "tool_id": tool_name, "purpose": domain, "authorization": "registry_authorized"}


def candidate_names(request):
    candidate = request.get("candidate") or {}
    values = [candidate.get("name")]
    if isinstance(candidate.get("aliases"), list):
        values += [x for x in candidate["aliases"] if isinstance(x, str)]
    return {normalize(x) for x in values if normalize(x)}


def trial_scope(request, raw, *, require_cohort=True):
    """Exact structured intervention and cohort binding; no title-name guessing."""
    p = raw.get("protocolSection") or {}
    nct = (p.get("identificationModule") or {}).get("nctId")
    wanted_ncts = (request.get("scope") or {}).get("nct_ids") or []
    if not nct or wanted_ncts and nct not in wanted_ncts:
        return None, "Registry protocol is missing or outside the requested NCT scope"
    arms_module = p.get("armsInterventionsModule") or {}
    names = candidate_names(request)
    matches = [item for item in arms_module.get("interventions", [])
               if isinstance(item, dict) and names & {normalize(v) for v in [item.get("name"), *(item.get("otherNames") or [])] if normalize(v)}]
    if len(matches) != 1:
        return None, "Candidate lacks one exact structured intervention/alias binding in this protocol"
    intervention = matches[0]
    scope = request.get("scope") or {}
    wanted_conditions = {normalize(x) for x in scope.get("conditions", []) if normalize(x)}
    if scope.get("indication"):
        wanted_conditions.add(normalize(scope["indication"]))
    conditions = {normalize(x) for x in (p.get("conditionsModule") or {}).get("conditions", []) if normalize(x)}
    reviewed = [v for v in scope.get("protocols", []) if isinstance(v, dict) and v.get("id") == nct
                and v.get("cohort_status") in {"verified", "included", "matched", "confirmed", "in_scope", "eligible"}]
    eligibility = (p.get("eligibilityModule") or {}).get("eligibilityCriteria", "")
    exact_population = bool(scope.get("population") and normalize(scope["population"]) == normalize(eligibility))
    whole_protocol_requested = bool(wanted_ncts and nct in wanted_ncts and not wanted_conditions and not scope.get("population"))
    cohort_ok = bool(reviewed or whole_protocol_requested or (wanted_conditions and wanted_conditions <= conditions) or exact_population)
    if require_cohort and not cohort_ok:
        return None, "Candidate protocol found, but exact population/condition scope remains unverified"
    # Explicit mismatches remain mismatches, even if a generic population was supplied.
    if wanted_conditions and not wanted_conditions <= conditions and not reviewed:
        return None, "Requested conditions do not match the structured protocol cohort"
    return {"nct_id": nct, "candidate": request["candidate"]["name"],
            "intervention": intervention.get("name"),
            "candidate_names": sorted({normalize(v) for v in [intervention.get("name"), *(intervention.get("otherNames") or [])] if normalize(v)}),
            "arm_labels": deepcopy(intervention.get("armGroupLabels") or []),
            "cohort_verified": cohort_ok, "conditions": sorted(conditions)}, None


def safety_arm_contract(request, raw, treatment, comparator):
    """Use the existing checked protocol/result-group mapper, not group order."""
    scope, reason = trial_scope(request, raw, require_cohort=True)
    if scope is None:
        return None, reason
    from clinical_arm_scope import protocol, group_arms, binding, label
    p = raw.get("protocolSection") or {}
    m = p.get("armsInterventionsModule") or {}
    arms = m.get("armGroups") or []
    by_label = {label(a.get("label")): a for a in arms}
    interventions = []
    for i in m.get("interventions") or []:
        labels = i.get("armGroupLabels") or []
        roles = {by_label.get(label(v), {}).get("type") for v in labels}
        interventions.append({"name": i.get("name", ""), "aliases": i.get("otherNames") or [],
                              "arms": labels, "role": "EXPERIMENTAL" if roles == {"EXPERIMENTAL"} else "CONTROL_OR_SHARED"})
    study = {"interventions": interventions,
             "arms": [{"name": a.get("label", ""), "role": a.get("type", "UNKNOWN"),
                       "interventions": a.get("interventionNames") or []} for a in arms],
             "design": (p.get("designModule") or {}).get("designInfo", {}).get("interventionModel", ""),
             "url": "https://clinicaltrials.gov/study/" + scope["nct_id"]}
    checked = protocol(study, scope["intervention"])
    mapping = group_arms({treatment["id"]: treatment.get("title", ""), comparator["id"]: comparator.get("title", "")}, checked)
    result = binding([treatment["id"], comparator["id"]], mapping)
    if not result:
        return None, "Safety contrast does not bind the candidate experimental arm to a distinct comparator"
    return dict(result, **scope, candidate_orientation="treatment" if result["candidate_group_id"] == treatment["id"] else "comparator"), None


def criticism_predicate(question):
    if re.search(r"denominator|at.risk|знаменател", question, re.I):
        return "candidate_safety_denominators"
    if re.search(r"enrol|sample.size|набор|числ[оа].участник", question, re.I):
        return "actual_enrollment"
    if re.search(r"study.status|protocol.status|статус.*исслед|статус.*протокол|terminat|прекращ", question, re.I):
        return "protocol_status"
    return "requires_typed_review"


def criticism_answered(finding, source, raw, calculations, quote):
    """Only a supported explicit predicate closes one finding, never its siblings."""
    kind = criticism_predicate(finding.get("next_question") or finding.get("reason", ""))
    p = raw.get("protocolSection") or {}
    if kind == "actual_enrollment":
        enrollment = (p.get("designModule") or {}).get("enrollmentInfo") or {}
        count = enrollment.get("count")
        ok = type(count) is int and count >= 0 and enrollment.get("type") == "ACTUAL" and bool(re.search(r"(?<!\d)" + str(count) + r"(?!\d)", quote))
        return ok, kind
    if kind == "protocol_status":
        status = (p.get("statusModule") or {}).get("overallStatus")
        return bool(status and normalize(status) in normalize(quote)), kind
    if kind == "candidate_safety_denominators":
        for c in calculations:
            v = c.get("values") or {}
            if source["id"] in c.get("source_ids", []) and v.get("arm_contract") and all(type(v.get(k)) is int and v[k] > 0 for k in ("n_treatment", "n_comparator")):
                return True, kind
    return False, kind
