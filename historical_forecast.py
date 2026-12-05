"""Dated, source-bound corporate-intention baseline; no learned probabilities.

This module does not retrieve sources, infer entity aliases, authenticate archives,
or predict an unobserved trial result. ``validate`` and ``predict`` are total
functions over ordinary JSON-compatible inputs. Neither performs I/O. See
docs/HISTORICAL_FORECAST_PROTOCOL_RU.md for the deliberately narrow trust boundary.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any


PACKET_SCHEMA = "historical-forecast-packet-v1"
RESULT_SCHEMA = "historical-forecast-result-v1"
POLICY_VERSION = "announced-intent-baseline-1.0"

# These are literal source grammars, not weights fitted to historical outcomes.
# {asset} is substituted with an escaped, explicitly declared target mention.
ACTION_RULES = {
    "continue_development": {
        "action": "advance", "scopes": ["development", "program_commitment"],
        "pattern": r"continue (?:the )?(?:clinical )?development of {asset}",
    },
    "initiate_trial": {
        "action": "advance", "scopes": ["trial", "development", "program_commitment"],
        "pattern": r"(?:initiate|start|begin) (?:a |the )?(?:phase [1-4ivx]+ )?(?:clinical )?(?:trial|study) (?:of|for|with) {asset}",
    },
    "submit_application": {
        "action": "advance", "scopes": ["regulatory_submission", "program_commitment"],
        "pattern": r"(?:submit|file) (?:a |an |the |its )?(?:(?:regulatory|marketing authorization|marketing|new drug|biologics license) )?application for {asset}",
    },
    "license_rights": {
        "action": "advance", "scopes": ["licensing", "program_commitment"],
        "pattern": r"(?:license|acquire) (?:the )?(?:(?:development|commercialization|marketing) )?rights (?:to|for) {asset}",
    },
    "launch_product": {
        "action": "advance", "scopes": ["commercialization", "program_commitment"],
        "pattern": r"(?:launch|commercialize|market) {asset}",
    },
    "resume_marketing": {
        "action": "advance", "scopes": ["commercialization", "program_commitment"],
        "pattern": r"resume (?:marketing|sales|commercialization) of {asset}",
    },
    "discontinue_development": {
        "action": "stop", "scopes": ["development", "program_commitment"],
        "pattern": r"(?:discontinue|terminate|stop) (?:the )?(?:clinical )?development of {asset}",
    },
    "terminate_trial": {
        "action": "stop", "scopes": ["trial", "development", "program_commitment"],
        "pattern": r"(?:terminate|discontinue|stop) (?:the |a )?(?:phase [1-4ivx]+ )?(?:clinical )?(?:trial|study) (?:of|for|with) {asset}",
    },
    "withdraw_application": {
        "action": "stop", "scopes": ["regulatory_submission", "program_commitment"],
        "pattern": r"withdraw (?:a |an |the |its )?(?:(?:regulatory|marketing authorization|marketing|new drug|biologics license) )?application for {asset}",
    },
    "terminate_license": {
        "action": "stop", "scopes": ["licensing", "program_commitment"],
        "pattern": r"(?:terminate|end) (?:the |its )?(?:license|licensing agreement) (?:for|to) {asset}",
    },
    "withdraw_product": {
        "action": "stop", "scopes": ["commercialization", "program_commitment"],
        "pattern": r"withdraw {asset} from (?:the )?market",
    },
    "discontinue_marketing": {
        "action": "stop", "scopes": ["commercialization", "program_commitment"],
        "pattern": r"(?:discontinue|stop|terminate) (?:marketing|sales|commercialization) of {asset}",
    },
}
INTENT_PATTERN = r"(?:plans to|intends to|expects to|is planning to|has announced plans to|will)"
SCOPES = sorted({scope for rule in ACTION_RULES.values() for scope in rule["scopes"]})
POLICY = {
    "version": POLICY_VERSION,
    "target": "future_observed_corporate_action_for_exact_actor_asset_indication_scope_window",
    "action_rules": ACTION_RULES,
    "intent_pattern": INTENT_PATTERN,
    "source_rule": "english_single_clause_actor_intent_action_asset_indication_window_v1",
    "quote_boundary_rule": "sentence_or_paragraph_boundary_no_soft_line_break_fragment_v1",
    "official_sources": ["company_release", "company_filing"],
    "clinical_sources": ["primary_publication", "trial_registry", "company_release", "company_filing", "regulator_document"],
    "time_rule": "explicit_in_year_month_day_quarter_half_or_by_day_v1",
    "condition_rule": "single_named_trial_primary_endpoint_met_or_not_met_v1",
    "conflict_rule": "opposite_admissible_active_intentions_abstain_without_supersession_inference",
    "probability": "not_estimated",
    "clinical_to_corporate_mapping": "prohibited_without_explicit_company_condition",
    "source_authentication": "outside_module",
    "scenario_rule": "leave_one_supporting_source_out_and_single_condition_hypotheses_v1",
    "max_sources": 100,
    "max_evidence": 200,
    "max_source_characters": 2_000_000,
    "max_quote_characters": 1000,
    "max_scenarios": 20,
}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_text(text: str) -> str:
    """Digest the exact UTF-8 text used by quote offsets (not original HTML/PDF)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


POLICY_SHA256 = sha256_text(_canonical(POLICY))


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _day(value: Any) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _date_bounds(value: Any) -> tuple[date, date] | None:
    """Conservative upper bound for dated metadata; never guess a partial day."""
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}", value):
            year = int(value)
            return date(year, 1, 1), date(year, 12, 31)
        if re.fullmatch(r"\d{4}-\d{2}", value):
            year, month = map(int, value.split("-"))
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
        exact = _day(value)
        return (exact, exact) if exact else None
    except (ValueError, OverflowError):
        return None


def _instant(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            return None
        return instant.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _issue(code: str, path: str) -> dict[str, str]:
    return {"code": code, "path": path}


def _target_display(target: Any) -> dict[str, Any]:
    if not isinstance(target, dict):
        return {}
    allowed = ("company_id", "company_name", "asset_id", "asset_name", "indication_id", "indication_name", "action_scope", "horizon")
    result = {key: target[key] for key in allowed if key != "horizon" and isinstance(target.get(key), str)}
    horizon = target.get("horizon")
    if isinstance(horizon, dict):
        result["horizon"] = {key: horizon[key] for key in ("start", "end") if _day(horizon.get(key))}
    return result


def _allowed_mention(target: dict[str, Any], category: str, mention: Any) -> bool:
    if not _text(mention):
        return False
    aliases = target.get(category + "_aliases", [])
    names = [target.get(category + "_name")] + (aliases if isinstance(aliases, list) else [])
    return any(isinstance(name, str) and mention.casefold() == name.casefold() for name in names)


def _time_window(text: Any, cutoff: date) -> tuple[date, date, str] | None:
    """Parse only an explicit literal window. 'By' starts after the cutoff."""
    if not isinstance(text, str):
        return None
    phrase = text.casefold()
    try:
        match = re.fullmatch(r"in (\d{4}(?:-\d{2}(?:-\d{2})?)?)", phrase)
        if match:
            bounds = _date_bounds(match.group(1))
            return (*bounds, "literal_calendar_window") if bounds else None
        match = re.fullmatch(r"(?:in )?q([1-4]) (\d{4})", phrase)
        if match:
            quarter, year = map(int, match.groups())
            first = (quarter - 1) * 3 + 1
            last = first + 2
            return date(year, first, 1), date(year, last, calendar.monthrange(year, last)[1]), "literal_calendar_window"
        match = re.fullmatch(r"in (?:the )?(first|second) half of (\d{4})", phrase)
        if match:
            year = int(match.group(2))
            first = 1 if match.group(1) == "first" else 7
            last = first + 5
            return date(year, first, 1), date(year, last, calendar.monthrange(year, last)[1]), "literal_calendar_window"
        match = re.fullmatch(r"by (\d{4}-\d{2}-\d{2})", phrase)
        if match:
            last = _day(match.group(1))
            return (cutoff + timedelta(days=1), last, "deadline_with_start_after_cutoff") if last else None
    except (ValueError, OverflowError):
        return None
    return None


def _quote_binding(evidence: dict[str, Any], source: dict[str, Any]) -> list[str]:
    errors = []
    if evidence.get("source_sha256") != source.get("sha256"):
        errors.append("source_digest_mismatch")
    quote = evidence.get("quote")
    if not isinstance(quote, dict):
        return errors + ["quote_required"]
    start, end, text = quote.get("start"), quote.get("end"), quote.get("text")
    source_text = source.get("text", "")
    if type(start) is not int or type(end) is not int or not _text(text):
        return errors + ["quote_span_invalid"]
    if not 0 <= start < end <= len(source_text) or source_text[start:end] != text:
        errors.append("quote_not_exact_source_span")
    else:
        before, after = source_text[:start], source_text[end:]
        # A single newline can be a PDF/HTML line wrap inside "It is false
        # that ..."; it does not by itself establish a new assertion.
        start_ok = start == 0 or re.search(r"(?:[.!?]\s+|\n[ \t]*\n[ \t]*|^[ \t]*)$", before) is not None
        end_ok = (end == len(source_text)
                  or (text.endswith((".", "!", "?")) and bool(after) and after[0].isspace())
                  or re.match(r"[.!?](?:\s|$)", after) is not None)
        if not start_ok or not end_ok:
            errors.append("quote_is_embedded_or_truncated_fragment")
    if len(text) > POLICY["max_quote_characters"]:
        errors.append("quote_too_long")
    return errors


def _entity_reasons(evidence: dict[str, Any], target: dict[str, Any], company: bool) -> list[str]:
    reasons = []
    categories = ["asset", "indication"] + (["company"] if company else [])
    for category in categories:
        if evidence.get(category + "_id") != target.get(category + "_id"):
            reasons.append(category + "_target_mismatch")
        mention_key = "actor_mention" if category == "company" else category + "_mention"
        if not _allowed_mention(target, category, evidence.get(mention_key)):
            reasons.append(category + "_mention_unbound")
    return reasons


def _plan_admission(evidence: dict[str, Any], source: dict[str, Any], target: dict[str, Any], cutoff: date) -> dict[str, Any]:
    reasons = _entity_reasons(evidence, target, company=True)
    if source.get("source_type") not in POLICY["official_sources"]:
        reasons.append("company_intention_requires_official_source")
    if source.get("issuer_id") != target.get("company_id"):
        reasons.append("source_issuer_target_mismatch")
    if evidence.get("statement_status") != "planned":
        reasons.append("completed_or_unclassified_action_not_forecast")
    rule = ACTION_RULES.get(evidence.get("action_type")) if isinstance(evidence.get("action_type"), str) else None
    if not rule:
        reasons.append("unsupported_action_type")
    else:
        if evidence.get("action") != rule["action"]:
            reasons.append("action_label_contradicts_source_rule")
        if target.get("action_scope") not in rule["scopes"]:
            reasons.append("action_scope_mismatch")
    timeframe = evidence.get("timeframe")
    timeframe = timeframe if isinstance(timeframe, dict) else {}
    window = _time_window(timeframe.get("text"), cutoff)
    if window is None:
        reasons.append("explicit_supported_timeframe_required")
    else:
        first, last, _ = window
        if timeframe.get("start") != first.isoformat() or timeframe.get("end") != last.isoformat():
            reasons.append("timeframe_bounds_not_source_derived")
        horizon = target.get("horizon", {})
        lower, upper = _day(horizon.get("start")), _day(horizon.get("end"))
        if first <= cutoff or first > last:
            reasons.append("plan_window_not_strictly_future_at_cutoff")
        if lower is None or upper is None or first < lower or last > upper:
            reasons.append("plan_window_not_contained_in_target_horizon")
    condition = evidence.get("condition")
    condition_pattern = ""
    if condition is not None:
        if not isinstance(condition, dict):
            reasons.append("condition_invalid")
        elif condition.get("kind") != "primary_endpoint" or condition.get("expected") not in ("met", "not_met") or not _text(condition.get("study_id")) or not _text(condition.get("study_mention")):
            reasons.append("condition_unsupported")
        elif condition.get("evidence_id") is not None and not _text(condition.get("evidence_id")):
            reasons.append("condition_evidence_id_invalid")
        else:
            positive = r"meets (?:its|the) (?:prespecified |pre-specified )?primary endpoint"
            negative = r"(?:does not meet|fails to meet) (?:its|the) (?:prespecified |pre-specified )?primary endpoint"
            condition_pattern = r",? if " + re.escape(condition["study_mention"]) + " " + (positive if condition["expected"] == "met" else negative)
    if not reasons:
        # Full-string matching is deliberate: arbitrary nearby company/drug words
        # cannot bind a plan about another actor, product, or indication.
        action_pattern = rule["pattern"].replace("{asset}", re.escape(evidence["asset_mention"]))
        pattern = (re.escape(evidence["actor_mention"]) + " " + INTENT_PATTERN + " " + action_pattern
                   + r" (?:for|in) (?:patients with )?" + re.escape(evidence["indication_mention"])
                   + " " + re.escape(timeframe["text"]) + condition_pattern + r"[.]?")
        if re.fullmatch(pattern, evidence["quote"]["text"], flags=re.IGNORECASE) is None:
            reasons.append("literal_company_intention_rule_not_satisfied")
    return {
        "reason_codes": reasons,
        "action": rule["action"] if rule else None,
        "action_type": evidence.get("action_type"),
        "source_rule": POLICY["source_rule"],
        "time_window": {"start": window[0].isoformat(), "end": window[1].isoformat(), "derivation": window[2]} if window else None,
        "condition": condition if isinstance(condition, dict) else None,
    }


def _clinical_admission(evidence: dict[str, Any], source: dict[str, Any], target: dict[str, Any], cutoff: date) -> dict[str, Any]:
    reasons = _entity_reasons(evidence, target, company=False)
    if source.get("source_type") not in POLICY["clinical_sources"]:
        reasons.append("unsupported_clinical_source_type")
    study = evidence.get("study_mention")
    if not _text(evidence.get("study_id")) or not _text(study):
        reasons.append("explicit_study_identity_required")
    observed = _date_bounds(evidence.get("observed_at"))
    if not observed or observed[1] > cutoff:
        reasons.append("clinical_observation_date_missing_or_future")
    # Outcome date and source availability are separate checks, both mandatory.
    available = _date_bounds(source.get("available_at"))
    if observed and available and observed[1] > available[1]:
        reasons.append("clinical_observation_after_source_availability")
    kind, value = evidence.get("kind"), evidence.get("value")
    if kind == "clinical_primary_endpoint":
        if value == "met":
            verb = r"met (?:its|the) (?:prespecified |pre-specified )?primary endpoint"
        elif value == "not_met":
            verb = r"(?:did not meet|failed to meet) (?:its|the) (?:prespecified |pre-specified )?primary endpoint"
        else:
            verb = ""
            reasons.append("unsupported_primary_endpoint_value")
    elif kind == "clinical_safety_signal":
        verb = r"reported (?:a serious safety signal|a safety signal|serious adverse events)"
        if value != "present":
            reasons.append("unsupported_safety_value")
    else:
        verb = ""
        reasons.append("unsupported_evidence_kind")
    if not reasons:
        pattern = (re.escape(study) + " " + verb + r" (?:for|with) " + re.escape(evidence["asset_mention"])
                   + r" (?:for|in) (?:patients with )?" + re.escape(evidence["indication_mention"]) + r"[.]?")
        if re.fullmatch(pattern, evidence["quote"]["text"], flags=re.IGNORECASE) is None:
            reasons.append("literal_clinical_rule_not_satisfied")
    return {"reason_codes": reasons, "value": value, "study_id": evidence.get("study_id"), "observed_at": evidence.get("observed_at"), "source_rule": "explicit_named_study_endpoint_or_safety_sentence_v1"}


def _validate(packet: Any, now: datetime) -> dict[str, Any]:
    report: dict[str, Any] = {"valid": False, "errors": [], "warnings": [], "evidence_admission": [], "input_sha256": None}
    errors, warnings = report["errors"], report["warnings"]
    if not isinstance(packet, dict):
        errors.append(_issue("packet_object_required", "packet"))
        return report
    try:
        report["input_sha256"] = sha256_text(_canonical(packet))
    except (TypeError, ValueError, OverflowError, RecursionError):
        errors.append(_issue("packet_must_be_finite_json", "packet"))
        return report
    allowed_packet = {"schema_version", "mode", "cutoff", "target", "sources", "evidence", "synthetic_example", "id", "request_id"}
    if set(packet) - allowed_packet:
        errors.append(_issue("unknown_packet_fields", "packet"))
    if packet.get("schema_version") != PACKET_SCHEMA:
        errors.append(_issue("packet_schema_unsupported", "schema_version"))
    if packet.get("mode") not in ("retrospective_reconstruction", "prospective"):
        errors.append(_issue("explicit_forecast_mode_required", "mode"))
    cutoff = _day(packet.get("cutoff"))
    if cutoff is None:
        errors.append(_issue("exact_cutoff_date_required", "cutoff"))
    elif cutoff > now.date():
        errors.append(_issue("cutoff_in_future_at_execution", "cutoff"))
    target = packet.get("target")
    if not isinstance(target, dict):
        target = {}
        errors.append(_issue("explicit_corporate_target_required", "target"))
    required = ("company_id", "company_name", "asset_id", "asset_name", "indication_id", "indication_name")
    for field in required:
        if not _text(target.get(field)):
            errors.append(_issue("target_field_missing", "target." + field))
    for category in ("company", "asset", "indication"):
        aliases = target.get(category + "_aliases", [])
        if not isinstance(aliases, list) or len(aliases) > 20 or any(not _text(item) for item in aliases):
            errors.append(_issue("target_aliases_invalid", "target." + category + "_aliases"))
    allowed_target = set(required) | {"company_aliases", "asset_aliases", "indication_aliases", "action_scope", "horizon"}
    if set(target) - allowed_target:
        errors.append(_issue("unknown_target_fields", "target"))
    if target.get("action_scope") not in SCOPES:
        errors.append(_issue("explicit_action_scope_required", "target.action_scope"))
    horizon = target.get("horizon")
    horizon = horizon if isinstance(horizon, dict) else {}
    first, last = _day(horizon.get("start")), _day(horizon.get("end"))
    if first is None or last is None or first > last or (cutoff and first <= cutoff):
        errors.append(_issue("explicit_future_horizon_required", "target.horizon"))
    if set(horizon) - {"start", "end"}:
        errors.append(_issue("unknown_horizon_fields", "target.horizon"))
    if packet.get("mode") == "prospective" and first and first <= now.date():
        errors.append(_issue("prospective_window_already_started", "target.horizon.start"))
    sources = packet.get("sources")
    evidence_list = packet.get("evidence")
    if not isinstance(sources, list) or len(sources) > POLICY["max_sources"]:
        errors.append(_issue("sources_list_required_or_limit_exceeded", "sources"))
        sources = []
    if not isinstance(evidence_list, list) or len(evidence_list) > POLICY["max_evidence"]:
        errors.append(_issue("evidence_list_required_or_limit_exceeded", "evidence"))
        evidence_list = []
    source_map: dict[str, dict[str, Any]] = {}
    for index, source in enumerate(sources):
        path = f"sources[{index}]"
        if not isinstance(source, dict) or not _text(source.get("id")):
            errors.append(_issue("source_id_required", path))
            continue
        sid = source["id"]
        if sid in source_map:
            errors.append(_issue("duplicate_source_id", path))
            continue
        source_map[sid] = source
        if not _text(source.get("uri")):
            errors.append(_issue("source_uri_required", path + ".uri"))
        text = source.get("text")
        if not _text(text) or len(text) > POLICY["max_source_characters"]:
            errors.append(_issue("source_text_missing_or_limit_exceeded", path + ".text"))
        elif source.get("sha256") != sha256_text(text):
            errors.append(_issue("source_text_digest_mismatch", path + ".sha256"))
        pub, available = _date_bounds(source.get("published_at")), _date_bounds(source.get("available_at"))
        if pub is None or available is None:
            errors.append(_issue("source_publication_and_availability_dates_required", path))
        else:
            if cutoff and (pub[1] > cutoff or available[1] > cutoff):
                errors.append(_issue("source_not_demonstrably_available_by_cutoff", path))
            if available[1] < pub[0]:
                errors.append(_issue("availability_before_publication_inconsistent", path))
        captured = _instant(source.get("captured_at"))
        if captured is None:
            errors.append(_issue("actual_timezone_aware_capture_time_required", path + ".captured_at"))
        elif captured > now:
            errors.append(_issue("capture_time_in_future", path + ".captured_at"))
        elif available and captured.date() < available[0]:
            errors.append(_issue("capture_before_availability_inconsistent", path + ".captured_at"))
        if type(source.get("historical_snapshot_verified")) is not bool:
            errors.append(_issue("explicit_snapshot_status_required", path))
        elif not source["historical_snapshot_verified"]:
            warnings.append(_issue("historical_edition_not_verified", path))
        else:
            warnings.append(_issue("archive_verification_is_operator_assertion", path))
        if captured and cutoff and captured.date() > cutoff:
            warnings.append(_issue("source_captured_after_historical_cutoff", path))
    seen = set()
    # Structural/source/date failures close the entire packet, not only one
    # inconvenient reference; a future source cannot be silently ignored.
    structural_valid = not errors
    for index, evidence in enumerate(evidence_list):
        path = f"evidence[{index}]"
        if not isinstance(evidence, dict) or not _text(evidence.get("id")):
            errors.append(_issue("evidence_id_required", path))
            continue
        eid = evidence["id"]
        if eid in seen:
            errors.append(_issue("duplicate_evidence_id", path))
            continue
        seen.add(eid)
        admission: dict[str, Any] = {"evidence_id": eid, "source_id": evidence.get("source_id"), "kind": evidence.get("kind"), "status": "held", "reason_codes": []}
        report["evidence_admission"].append(admission)
        source_id = evidence.get("source_id")
        source = source_map.get(source_id) if isinstance(source_id, str) else None
        if source is None:
            errors.append(_issue("evidence_source_missing", path))
            admission["reason_codes"].append("evidence_source_missing")
            continue
        if not structural_valid or not isinstance(source.get("text"), str):
            admission["reason_codes"].append("packet_structure_or_source_invalid")
            continue
        binding_errors = _quote_binding(evidence, source)
        if binding_errors:
            errors.extend(_issue(code, path) for code in binding_errors)
            admission["reason_codes"].extend(binding_errors)
            continue
        if evidence.get("verification") not in ("source_rule", "human_verified"):
            admission["reason_codes"].append("unverified_curated_statement")
            continue
        if evidence.get("kind") == "company_plan":
            admission.update(_plan_admission(evidence, source, target, cutoff))
        elif evidence.get("kind") in ("clinical_primary_endpoint", "clinical_safety_signal"):
            admission.update(_clinical_admission(evidence, source, target, cutoff))
        else:
            admission["reason_codes"].append("unsupported_evidence_kind")
        if not admission["reason_codes"]:
            admission["status"] = "admitted"
        else:
            warnings.extend(_issue(code, path) for code in admission["reason_codes"])
    report["valid"] = not errors
    return report


def validate(packet: Any) -> dict[str, Any]:
    """Validate date/source binding and bounded semantics; malformed input holds."""
    try:
        return _validate(packet, _utc_now())
    except (TypeError, ValueError, KeyError, AttributeError, IndexError, OverflowError, RecursionError):
        return {"valid": False, "errors": [_issue("malformed_packet", "packet")], "warnings": [], "evidence_admission": [], "input_sha256": None}


def _decision(admissions: list[dict[str, Any]], excluded_sources: set[str] | None = None, overrides: dict[str, str] | None = None) -> dict[str, Any]:
    excluded_sources = excluded_sources or set()
    overrides = overrides or {}
    admitted = [item for item in admissions if item["status"] == "admitted" and item.get("source_id") not in excluded_sources]
    clinical = {item["evidence_id"]: item for item in admitted if item["kind"] == "clinical_primary_endpoint"}
    active, condition_status = [], []
    for plan in (item for item in admitted if item["kind"] == "company_plan"):
        condition = plan.get("condition")
        if not condition:
            active.append(plan)
            continue
        status = "unknown"
        observed = clinical.get(condition.get("evidence_id"))
        if plan["evidence_id"] in overrides:
            value = overrides[plan["evidence_id"]]
            status = "hypothetical_satisfied" if value == condition["expected"] else "hypothetical_not_satisfied"
        elif observed and observed.get("study_id") == condition.get("study_id"):
            value = observed["value"]
            # Conflicting contemporaneous statements about the same named trial
            # cannot be resolved by selecting a convenient evidence ID.
            values = {item["value"] for item in clinical.values() if item.get("study_id") == condition["study_id"]}
            status = "conflicting_observations" if len(values) > 1 else ("satisfied" if value == condition["expected"] else "not_satisfied")
        condition_status.append({"evidence_id": plan["evidence_id"], "study_id": condition.get("study_id"), "status": status, "supporting_evidence_id": observed["evidence_id"] if observed else None})
        if status in ("satisfied", "hypothetical_satisfied"):
            active.append(plan)
    directions = {item["action"] for item in active}
    if len(directions) > 1:
        return {"action": None, "basis": "abstention", "reason_codes": ["conflicting_company_intentions"], "evidence_ids": [], "condition_status": condition_status}
    if not active:
        reason = "conditional_plan_not_established" if condition_status else "no_admissible_company_intention"
        return {"action": None, "basis": "abstention", "reason_codes": [reason], "evidence_ids": [], "condition_status": condition_status}
    support_ids = {item["evidence_id"] for item in active}
    for item in condition_status:
        if item["status"] == "satisfied" and item["supporting_evidence_id"]:
            support_ids.add(item["supporting_evidence_id"])
    return {"action": next(iter(directions)), "basis": "explicit_company_intention_baseline", "reason_codes": [], "evidence_ids": sorted(support_ids), "condition_status": condition_status}


def _recommendations(admissions: list[dict[str, Any]], action: str | None) -> list[dict[str, Any]]:
    admitted = [item for item in admissions if item["status"] == "admitted"]
    result = []
    negative = [item["evidence_id"] for item in admitted if item["kind"] == "clinical_primary_endpoint" and item.get("value") == "not_met"]
    safety = [item["evidence_id"] for item in admitted if item["kind"] == "clinical_safety_signal"]
    if negative:
        result.append({"code": "review_failed_primary_endpoint", "text_ru": "Проверить протокол, первичную конечную точку, популяцию и причины расхождения результатов; отдельное исследование не определяет действие компании.", "evidence_ids": negative})
    if safety:
        result.append({"code": "review_safety_signal", "text_ru": "Провести предметную оценку сигнала безопасности, экспозиции, знаменателей и возможных смешивающих факторов; это исследовательская задача, а не указание по лечению.", "evidence_ids": safety})
    if action is None:
        result.append({"code": "obtain_dated_company_intention", "text_ru": "Уточнить компанию, актив, показание, тип действия и горизонт; найти доступное на дату отсечения прямое намерение компании либо сохранить отказ от прогноза.", "evidence_ids": []})
    result.append({"code": "separate_investment_appraisal", "text_ru": "Оценивать права, затраты, спрос, производство и альтернативы отдельно; объявленное намерение не доказывает клиническую пользу или экономическую целесообразность.", "evidence_ids": []})
    for item in result:
        item["role"] = "scientific_next_step_not_corporate_prediction"
    return result


def _sensitivity(admissions: list[dict[str, Any]], baseline: dict[str, Any]) -> dict[str, Any]:
    scenarios = []
    by_id = {item["evidence_id"]: item for item in admissions}
    support_sources = sorted({by_id[eid]["source_id"] for eid in baseline["evidence_ids"] if eid in by_id})
    for sid in support_sources:
        result = _decision(admissions, excluded_sources={sid})
        scenarios.append({"id": "remove_source:" + sid, "type": "evidence_removal", "assumption": {"source_removed": sid}, "action": result["action"], "reason_codes": result["reason_codes"], "differs_from_baseline": result["action"] != baseline["action"], "interpretation": "robustness_to_evidence_availability_not_causal_effect"})
    for plan in admissions:
        if plan["status"] != "admitted" or plan["kind"] != "company_plan" or not plan.get("condition"):
            continue
        for value in ("met", "not_met"):
            result = _decision(admissions, overrides={plan["evidence_id"]: value})
            scenarios.append({"id": "condition:" + plan["evidence_id"] + ":" + value, "type": "hypothetical_condition_not_observed", "assumption": {"plan_evidence_id": plan["evidence_id"], "study_id": plan["condition"]["study_id"], "primary_endpoint": value}, "action": result["action"], "reason_codes": result["reason_codes"], "differs_from_baseline": result["action"] != baseline["action"], "interpretation": "rule_sensitivity_not_probability_or_causal_effect"})
    count = len(scenarios)
    return {"scenarios": scenarios[:POLICY["max_scenarios"]], "total_constructible": count, "truncated": count > POLICY["max_scenarios"], "probabilities_estimated": False, "causal_identification_claimed": False}


def predict(packet: Any) -> dict[str, Any]:
    """Return a dated prediction or structured abstention, never a backdated run.

    An admitted plan is a public intention baseline, not an estimate of latent
    trial success or expected commercial utility. ``probability`` is always None.
    """
    now = _utc_now()
    try:
        validation = _validate(packet, now)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError, OverflowError, RecursionError):
        validation = {"valid": False, "errors": [_issue("malformed_packet", "packet")], "warnings": [], "evidence_admission": [], "input_sha256": None}
    obj = packet if isinstance(packet, dict) else {}
    admissions = validation["evidence_admission"] if validation["valid"] else []
    decision = _decision(admissions) if validation["valid"] else {"action": None, "basis": "abstention", "reason_codes": sorted({item["code"] for item in validation["errors"]}), "evidence_ids": [], "condition_status": []}
    clinical = [{key: item[key] for key in ("evidence_id", "source_id", "kind", "study_id", "value", "observed_at") if key in item} for item in admissions if item["status"] == "admitted" and item["kind"].startswith("clinical_")]
    result = {
        "schema_version": RESULT_SCHEMA,
        "policy_version": POLICY_VERSION,
        "policy_sha256": POLICY_SHA256,
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "mode": obj.get("mode") if obj.get("mode") in ("retrospective_reconstruction", "prospective") else None,
        "cutoff": obj.get("cutoff") if _day(obj.get("cutoff")) else None,
        "status": "predicted" if decision["action"] is not None else "abstained",
        "corporate_prediction": {
            **decision,
            "target": _target_display(obj.get("target")),
            "probability": None,
            "probability_status": "not_estimated",
            "validation_status": "unvalidated_plan_based_baseline",
            "clinical_outcome_prediction": None,
            "investment_recommendation": None,
        },
        "clinical_evidence": clinical,
        "scientific_recommendations": _recommendations(admissions, decision["action"]),
        "scenario_sensitivity": _sensitivity(admissions, decision) if validation["valid"] else {"scenarios": [], "total_constructible": 0, "truncated": False, "probabilities_estimated": False, "causal_identification_claimed": False},
        "validation": validation,
        "provenance": {"input_sha256": validation["input_sha256"], "policy_sha256": POLICY_SHA256, "source_text_binding_checked": validation["valid"], "source_authenticity_verified": False, "surrounding_discourse_validated": False, "strict_vintage_eligible": False, "prospective_accuracy_validated": False, "historical_reconstruction_is_not_prospective_forecast": obj.get("mode") == "retrospective_reconstruction"},
    }
    # Return only admitted support spans; no complete source text is duplicated.
    evidence = obj.get("evidence") if isinstance(obj.get("evidence"), list) else []
    source_list = obj.get("sources") if isinstance(obj.get("sources"), list) else []
    source_map = {source["id"]: source for source in source_list if isinstance(source, dict) and isinstance(source.get("id"), str)}
    support = set(decision["evidence_ids"])
    result["supporting_sources"] = []
    for item in evidence:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in support:
            continue
        source = source_map.get(item.get("source_id"), {})
        result["supporting_sources"].append({"evidence_id": item["id"], "source_id": source.get("id"), "uri": source.get("uri"), "source_sha256": source.get("sha256"), "published_at": source.get("published_at"), "available_at": source.get("available_at"), "captured_at": source.get("captured_at"), "historical_snapshot_verified_by_operator": source.get("historical_snapshot_verified"), "quote": item.get("quote")})
    return result


__all__ = ["validate", "predict", "sha256_text", "PACKET_SCHEMA", "RESULT_SCHEMA", "POLICY_VERSION", "POLICY_SHA256", "POLICY", "SCOPES"]
