"""Ordinary-query bridge for independently gated corporate forecasts.

A plain research query normally lacks a precise corporate action target and
verified dated company intention. The same real predictor then returns an
explicit abstention. Clinical/MCDA scores never fill those missing inputs.
No acquisition, model, database or production service is touched here.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re
from zoneinfo import ZoneInfo

SCHEMA = "ordinary-decision-forecast-binding/1"


def _digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                                    separators=(",",":"),allow_nan=False).encode()).hexdigest()


def _empty_packet(compiled):
    cutoff = (compiled.get("retrieval") or {}).get("end") or compiled.get("as_of")
    return {"schema_version":"historical-forecast-packet-v1", "mode":"retrospective_reconstruction",
            "cutoff":cutoff, "target":{}, "sources":[], "evidence":[]}


def _scope_abstention(result, reasons):
    """Preserve validated input identity while withholding every scoped output.

    The pure policy may validate a supplied company statement independently of
    the medical query. That is not permission to apply it to an unresolved or
    mismatched query, card or horizon. No hypothetical action escapes this gate.
    """
    result = deepcopy(result)
    prediction = result["corporate_prediction"]
    prediction.update(action=None, basis="abstention", evidence_ids=[], condition_status=[],
                      reason_codes=list(dict.fromkeys(reasons + prediction.get("reason_codes", []))))
    result.update(status="abstained", supporting_sources=[], clinical_evidence=[],
        scenario_sensitivity={"scenarios":[], "total_constructible":0, "truncated":False,
            "probabilities_estimated":False, "causal_identification_claimed":False,
            "reason":"query_or_dossier_scope_not_established"},
        scientific_recommendations=[{"code":"clarify_forecast_scope",
            "text_ru":"Для прогноза нужно подтвердить компанию, препарат, показание, тип действия и горизонт, а также уточнить нерешённые условия запроса.",
            "evidence_ids":[], "role":"scientific_next_step_not_corporate_prediction"}])
    return result


def _scope_obligations(compiled):
    """Retain the actual compiler ledger rather than silently dropping terms."""
    return {"compiler_status":compiled.get("status"),
        "constraints":deepcopy(compiled.get("constraints") or []),
        "inherited_constraints":deepcopy(compiled.get("inherited_constraints") or []),
        "analysis_obligations":deepcopy((compiled.get("analysis") or {}).get("obligations") or []),
        "unresolved":deepcopy(compiled.get("unresolved") or [])}


def _capture_times(record):
    request = record.get("forecast_request")
    sources = (request.get("sources") or []) if isinstance(request, dict) else []
    sources = list(sources) + list((record.get("publication_evidence") or {}).get("snapshots") or [])
    return [datetime.fromisoformat(s["captured_at"].replace("Z", "+00:00"))
            for s in sources if isinstance(s, dict) and s.get("captured_at")]


def enrich_query(record):
    import historical_forecast
    out = deepcopy(record)
    compiled = out.get("semantic_query") or {}
    request = out.get("forecast_request")
    empty = _empty_packet(compiled)
    reasons = []
    if "schema" in compiled:
        import semantic_query
        if not semantic_query.validate(compiled)["valid"]:
            reasons.append("semantic_query_contract_invalid")
    # The medical compiler retains commercial instructions as obligations. It
    # does not establish actor/action/horizon alignment with a typed sidecar.
    # Until that separate binding exists, even plausible matching text stays
    # pending; a valid source plan cannot silently override the user's words.
    pending = [{"status":"not_verified", "reason":"commercial_user_constraint_not_bound",
                "obligation":deepcopy(item)}
               for item in (compiled.get("analysis") or {}).get("obligations", [])
               if isinstance(item,dict) and item.get("kind") == "commercial_assumptions"]
    if pending:
        reasons.append("forecast_commercial_obligations_not_verified")
    if compiled.get("status") != "admitted":
        reasons.append("semantic_query_not_admitted")
    elif compiled.get("unresolved"):
        reasons.append("semantic_query_unresolved_obligations")
    if request is None:
        reasons.append("explicit_corporate_target_and_dated_evidence_not_supplied")
    elif not isinstance(request,dict):
        reasons.append("forecast_request_not_an_object")
    elif request.get("cutoff") != empty["cutoff"]:
        reasons.append("forecast_cutoff_differs_from_user_query")
    elif not _target_matches_query(request.get("target") or {}, compiled):
        reasons.append("forecast_target_differs_from_user_query")
    # A legitimate typed request remains visible even when source retrieval or
    # medical interpretation is held. Scope admission is a separate veto; it
    # must not erase the actor/asset/horizon or turn a valid input into target={}.
    packet = deepcopy(request) if isinstance(request, dict) else empty
    extraction = None
    if not reasons:
        from historical_forecast_extraction import extract
        projected=extract(packet)
        packet,extraction=projected['packet'],projected['receipt']
    result = historical_forecast.predict(packet)
    if extraction is not None:result['literal_plan_extraction']=extraction
    if reasons:
        result = _scope_abstention(result, reasons)
    result["ordinary_binding"] = {"schema":SCHEMA,
        "interpretation_hash":compiled.get("interpretation_hash"),
        "question_sha256":_digest(out.get("question") or compiled.get("question") or ""),
        "cutoff":empty["cutoff"], "request_supplied":request is not None,
        "request_sha256":_digest(request), "input_rejections":reasons,
        "scope_status":"blocked" if reasons else "subject_and_cutoff_bound",
        "all_user_constraints_verified":False,
        "pending_obligations":pending,
        "scope_binding_limit":"Only named product/indication and cutoff are checked against the medical query; no general natural-language company/action/horizon binder is implemented.",
        "scope_obligations":_scope_obligations(compiled),
        "uses_triage_as_prediction":False, "uses_clinical_effect_as_company_action":False}
    prior = out.get("decision_forecast")
    if isinstance(prior,dict) and semantic_projection(prior)==semantic_projection(result):
        # A revalidated cached forecast retains its true original timestamp.
        # New inference is not claimed simply because an archive is reopened.
        old_stamp = prior.get("generated_at")
        try:
            old = datetime.fromisoformat(old_stamp.replace("Z","+00:00"))
            fresh = datetime.fromisoformat(result["generated_at"].replace("Z","+00:00"))
            captures = _capture_times(out)
            if (old.tzinfo is not None and old <= fresh
                    and all(c.tzinfo is not None and c <= old for c in captures)):
                result = deepcopy(prior)
        except (ValueError,TypeError,AttributeError):
            pass
    out["decision_forecast"] = result
    # Document review is a separate query attachment. It neither enters the
    # frozen prediction nor changes the identity of existing dossier archives.
    out.pop("forecast_document_review", None)
    if (isinstance(request, dict) and request.get("cutoff") == empty["cutoff"] and request.get("sources")
            and compiled.get("status") == "admitted" and "semantic_query_contract_invalid" not in reasons):
        target = request.get("target")
        products = (compiled.get("retrieval") or {}).get("products") or []
        if (isinstance(target, dict) and isinstance(target.get("asset_name"), str) and len(products) == 1
                and _names(target["asset_name"]).intersection(_names(products[0]))):
            from historical_forecast_extraction import filing_review
            review = filing_review(request)
            if review:
                out["forecast_document_review"] = review
    return out


def _names(label):
    from semantic_enforcement import aliases
    return {_plain(v) for v in aliases("product",label)} | {_plain(label)}


def _plain(value):
    return re.sub(r"\s+"," ",str(value or "").strip().casefold())


def _target_matches_query(target, compiled):
    if not isinstance(target, dict):
        return False
    products = (compiled.get("retrieval") or {}).get("products") or []
    name = target.get("asset_name")
    if not (name and len(products)==1 and _names(name).intersection(_names(products[0]))):
        return False
    conditions = (compiled.get("retrieval") or {}).get("conditions") or []
    if conditions:
        from semantic_enforcement import aliases
        target_names = {_plain(v) for v in aliases("disease",target.get("indication_name") or "")}
        if len(conditions)!=1 or not target_names.intersection(_plain(v) for v in aliases("disease",conditions[0])):
            return False
    return True


def attach_card(card, query_record):
    """Re-evaluate source-bound inputs for each newly built exact-subject card."""
    query_record = query_record or ((card.get("research_scope") or {}).get("query") or {})
    query = enrich_query(query_record)
    out = deepcopy(card)
    result = deepcopy(query["decision_forecast"])
    cutoff = (card.get("evidence") or {}).get("as_of")
    binding = result["ordinary_binding"]
    reasons = list(binding["input_rejections"])
    request = query_record.get("forecast_request")
    target = (request.get("target") or {}) if isinstance(request, dict) else {}
    target = target if isinstance(target, dict) else {}
    name = target.get("asset_name")
    if cutoff != binding["cutoff"]:
        reasons.append("forecast_dossier_cutoff_mismatch")
    if name and not _names(name).intersection(_names(card.get("name"))):
        reasons.append("forecast_dossier_asset_mismatch")
    if reasons != binding["input_rejections"]:
        # A detached forecast for another asset remains an explicit hold. It
        # cannot be moved into a similarly named combination or cell product.
        result = _scope_abstention(result, reasons)
        result["ordinary_binding"] = dict(binding,input_rejections=reasons,scope_status="blocked")
    result["ordinary_binding"]["dossier_key"] = card.get("key")
    out["decision_forecast"] = result
    out["decision_forecast_inputs"] = {k:deepcopy(query_record[k])
        for k in ("question","semantic_query","forecast_request") if k in query_record}
    return out


def semantic_projection(result):
    """Semantic identity excludes only the actual execution timestamp."""
    return {k:deepcopy(v) for k,v in result.items() if k != "generated_at"} if isinstance(result,dict) else result


def _verify_timestamp(result, record):
    created = datetime.fromisoformat(result["generated_at"].replace("Z", "+00:00"))
    if created.tzinfo is None or created > datetime.now(timezone.utc):
        raise ValueError("forecast_timestamp_invalid")
    if (result.get("mode") == "retrospective_reconstruction" and result.get("cutoff")
            and created.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat() < result["cutoff"]):
        raise ValueError("historical_reconstruction_backdated")
    if any(c.tzinfo is None or created < c for c in _capture_times(record)):
        raise ValueError("forecast_execution_precedes_source_capture")


def _verified_legacy_abstention(actual, inputs, card=None):
    """Replay early ordinary /1 archives only for an absent forecast request.

    The first /1 writer predated scope obligations. Recreate its whole saved
    answer from an empty corporate packet. No legacy action, source sidecar or
    changed output is eligible for this compatibility path.
    """
    if not isinstance(actual, dict) or inputs.get("forecast_request") is not None:
        return False
    binding = actual.get("ordinary_binding")
    if not isinstance(binding, dict) or "scope_status" in binding:
        return False
    compiled = inputs.get("semantic_query") or {}
    if card is not None:
        query = (card.get("research_scope") or {}).get("query") or {}
        if query.get("forecast_request") is not None:
            return False
    if "schema" in compiled:
        import semantic_query
        if not semantic_query.validate(compiled)["valid"]:
            return False
    from historical_forecast import predict
    packet = _empty_packet(compiled)
    expected = predict(packet)
    if expected["status"] != "abstained" or expected["corporate_prediction"]["action"] is not None:
        return False
    reasons = [] if compiled.get("status") == "admitted" else ["semantic_query_not_admitted"]
    reasons.append("explicit_corporate_target_and_dated_evidence_not_supplied")
    old_binding = {"schema":SCHEMA, "interpretation_hash":compiled.get("interpretation_hash"),
        "question_sha256":_digest(inputs.get("question") or compiled.get("question") or ""),
        "cutoff":packet["cutoff"], "request_supplied":False, "request_sha256":_digest(None),
        "input_rejections":reasons, "uses_triage_as_prediction":False,
        "uses_clinical_effect_as_company_action":False}
    if card is not None:
        if (card.get("evidence") or {}).get("as_of") != packet["cutoff"]:
            reasons.append("forecast_dossier_cutoff_mismatch")
        old_binding["dossier_key"] = card.get("key")
    expected["ordinary_binding"] = old_binding
    return _digest(semantic_projection(actual)) == _digest(semantic_projection(expected))


def verify_query(record):
    """Verify a query-level assessment without creating a clinical dossier."""
    try:
        actual = record.get("decision_forecast")
        if not isinstance(actual, dict):
            raise ValueError("forecast_query_assessment_missing")
        replay = enrich_query({k:deepcopy(v) for k,v in record.items()
                               if k not in ("decision_forecast", "forecast_document_review")})
        expected = replay["decision_forecast"]
        if "forecast_document_review" in record and record["forecast_document_review"] != replay.get("forecast_document_review"):
            raise ValueError("forecast_document_review_replay_mismatch")
        if (_digest(semantic_projection(actual)) != _digest(semantic_projection(expected))
                and not _verified_legacy_abstention(actual, record)):
            raise ValueError("forecast_query_input_replay_mismatch")
        _verify_timestamp(actual, record)
        return {"valid":True,"errors":[],"replayed":True,"clinical_or_corporate_accuracy_validated":False}
    except (ValueError,TypeError,KeyError,AttributeError) as error:
        return {"valid":False,"errors":[str(error)],"replayed":False}


def verify_card(card):
    """Replay original input and compare the entire deterministic assessment."""
    if "decision_forecast" not in card and "decision_forecast_inputs" not in card:
        return {"valid":True,"errors":[],"replayed":False}
    try:
        inputs=card.get("decision_forecast_inputs")
        if not isinstance(inputs,dict):
            raise ValueError("forecast_replay_inputs_missing")
        actual_query=((card.get("research_scope") or {}).get("query") or {})
        if _digest(actual_query.get("semantic_query")) != _digest(inputs.get("semantic_query")):
            raise ValueError("forecast_compiled_scope_binding_changed")
        expected=attach_card(card,inputs)["decision_forecast"]
        actual = card.get("decision_forecast")
        if (_digest(semantic_projection(expected)) != _digest(semantic_projection(actual))
                and not _verified_legacy_abstention(actual, inputs, card)):
            raise ValueError("forecast_source_replay_mismatch")
        _verify_timestamp(card["decision_forecast"], dict(inputs,
            publication_evidence=card.get("publication_evidence") or {}))
        return {"valid":True,"errors":[],"replayed":True,"clinical_or_corporate_accuracy_validated":False}
    except (ValueError,TypeError,KeyError,AttributeError) as error:
        return {"valid":False,"errors":[str(error)],"replayed":False}
