"""Bounded literal proposals for the frozen announced-intention policy.

No outcome labels, model, retrieval, alias generation or source authentication.
The target and source metadata remain explicit caller inputs. Every emitted
proposal must pass historical_forecast.validate against the original text.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re

import historical_forecast as hf

VERSION = "literal-company-plan-extraction/1"
MAX_SOURCES = 24
MAX_SOURCE_CHARACTERS = 100_000
MAX_TOTAL_CHARACTERS = 400_000
MAX_PROPOSALS = 60
_TIME = (r"(?:in \d{4}(?:-\d{2}(?:-\d{2})?)?|(?:in )?Q[1-4] \d{4}|"
         r"in (?:the )?(?:first|second) half of \d{4}|by \d{4}-\d{2}-\d{2})")
_CONDITION = (r"(?P<condition>,? if (?P<study>[A-Za-z0-9][A-Za-z0-9_-]{0,63}) "
              r"(?P<condition_verb>meets|does not meet|fails to meet) "
              r"(?:its|the) (?:prespecified |pre-specified )?primary endpoint)")


def _names(target, category):
    values = [target[category + "_name"], *target.get(category + "_aliases", [])]
    if any(not isinstance(v, str) or not 1 <= len(v) <= 200 for v in values):
        raise ValueError("target_mention_size_outside_extraction_budget")
    return "(?:" + "|".join(re.escape(v) for v in sorted(set(values), key=lambda v: (-len(v), v))) + ")"


_FIRST_PERSON_FILING = re.compile(
    r"\bwe\s+(?:now\s+)?(?:plan|intend|expect)\s+to\s+(?:file|submit)\b", re.I)
_FILING_PERIOD = re.compile(
    r"\b(?:in|during)\s+(?:the\s+)?(?:first|second)\s+half\s+of\s+\d{4}\b|"
    r"\b(?:in|during)\s+(?:Q[1-4]\s+)?\d{4}\b|\bby\s+\d{4}-\d{2}-\d{2}\b", re.I)
_FILING_CONTEXT = re.compile(
    r"\b(?:regulatory\s+(?:filings?|applications?|submissions?)|marketing\s+authori[sz]ation|"
    r"new\s+drug\s+application|biologics\s+licen[cs]e\s+application|(?:FDA|EMA)\s+(?:filing|submission))\b", re.I)


def filing_review(packet):
    """Return dated document passages for review, never predictor inputs."""
    if not isinstance(packet, dict) or not isinstance(packet.get("sources"), list):
        return None
    sources = packet["sources"]
    if not 0 < len(sources) <= MAX_SOURCES:
        return None
    sizes = [len(s["text"]) for s in sources if isinstance(s, dict) and isinstance(s.get("text"), str)]
    if (len(sizes) != len(sources) or max(sizes, default=0) > MAX_SOURCE_CHARACTERS
            or sum(sizes) > MAX_TOTAL_CHARACTERS or not hf.validate(packet)["valid"]):
        return None
    target = packet["target"]
    if target["action_scope"] not in ("regulatory_submission", "program_commitment"):
        return None
    cutoff = hf._day(packet["cutoff"])
    horizon = target["horizon"]
    try:
        asset = re.compile(r"(?<!\w)" + _names(target, "asset") + r"(?!\w)", re.I)
    except ValueError:
        return None
    passages = []
    for source in sources:
        text = source["text"]
        if not asset.search(text):
            continue
        for mention in _FIRST_PERSON_FILING.finditer(text):
            # A quoted or paraphrased plan needs attribution, an exact asset,
            # an indication, and authenticated edition before scientific use.
            left = max(0, mention.start() - 2500)
            stop = re.search(r"[.!?](?=\s|[\"”]|$)|\n\s*\n", text[mention.end():mention.end()+350])
            if stop is None and len(text) - mention.end() > 350:
                continue
            end = mention.end() + (stop.start() if stop else len(text) - mention.end())
            before = text[max(0, mention.start()-600):mention.start()]
            delimiters = list(re.finditer(r"[.!?](?=\s)|\n\s*\n", before))
            if not delimiters and mention.start() > 600:
                continue
            start = mention.start() - len(before) + (delimiters[-1].end() if delimiters else 0)
            while start < mention.start() and text[start] in ' \t\r\n"“':
                start += 1
            clause = text[start:end]
            if re.search(r"\b(?:false|untrue|den(?:y|ied)|incorrect(?:ly)?|misquot\w*)\b", text[start:mention.start()], re.I):
                continue
            if re.search(r"\b(?:annual reports?|tax returns?|tax forms?|financial statements?|patents?|lawsuits?)\b", clause, re.I):
                continue
            period = _FILING_PERIOD.search(clause)
            context = list(_FILING_CONTEXT.finditer(text, left, end))
            if not period or not context:
                continue
            phrase = " ".join(period[0].lower().split())
            window = hf._time_window(re.sub(r"^during\b", "in", phrase), cutoff)
            if not window or not (horizon["start"] <= window[0].isoformat() <= window[1].isoformat() <= horizon["end"]):
                continue
            if len(passages) >= MAX_PROPOSALS:
                return None
            descriptor = context[-1]
            passages.append({"source_id":source["id"], "source_sha256":source["sha256"],
                "quote":{"start":start, "end":end, "text":clause},
                "regulatory_context":{"start":descriptor.start(), "end":descriptor.end(), "text":descriptor[0]},
                "window_mentioned":[window[0].isoformat(), window[1].isoformat()],
                "historical_snapshot_verified":source["historical_snapshot_verified"],
                "issuer_matches_target":source.get("issuer_id")==target["company_id"],
                "official_source_type_supplied":source.get("source_type") in hf.POLICY["official_sources"]})
    if passages:
        return {"schema":"historical-filing-document-review/1", "status":"requires_source_review",
                "origin":"supplied_dated_packet", "cutoff":packet["cutoff"], "passages":passages,
                "request_target":{k:target[k] for k in ("company_name","asset_name","indication_name","action_scope")},
                "target_attribution_verified":False,
                "required_review":["speaker_and_issuer", "asset_and_indication", "historical_source_edition",
                                   "statement_polarity_and_conditions"],
                "admitted_evidence":False, "changes_forecast":False}


def extract(packet):
    """Return ``{packet, receipt}``; do not modify supplied evidence or inputs.

    Empty evidence permits proposals from exact matching source sentences.
    Conditional plans can be proposed, but no clinical condition is fabricated.
    Source/target/date failures and extraction budgets produce an empty proposal
    list with a reason; the caller still uses the frozen predictor for verdicts.
    """
    out = deepcopy(packet)
    receipt = {"schema": VERSION, "policy_sha256": hf.POLICY_SHA256,
               "status": "held", "emitted": 0, "attempted": 0,
               "rejections": [], "model_calls": 0, "network_requests": 0,
               "target_inferred": False, "source_authenticity_verified": False}
    answer = {"packet": out, "receipt": receipt}
    if not isinstance(out, dict):
        receipt["reason"] = "packet_object_required"
        return answer
    if out.get("evidence"):
        receipt.update(status="existing_evidence_preserved", reason="no_overwrite_or_reinterpretation")
        return answer
    sources = out.get("sources")
    if not isinstance(sources, list) or len(sources) > MAX_SOURCES:
        receipt["reason"] = "source_count_budget_or_structure"
        return answer
    sizes = [len(s.get("text", "")) if isinstance(s, dict) and isinstance(s.get("text"), str) else 0 for s in sources]
    if any(n > MAX_SOURCE_CHARACTERS for n in sizes) or sum(sizes) > MAX_TOTAL_CHARACTERS:
        receipt["reason"] = "source_text_budget"
        return answer
    validation = hf.validate(out)
    if not validation["valid"]:
        receipt.update(reason="packet_not_valid_before_extraction", validation_errors=validation["errors"])
        return answer
    target = out["target"]
    try:
        names = {key: _names(target, key) for key in ("company", "asset", "indication")}
    except (TypeError, ValueError, KeyError) as error:
        receipt["reason"] = str(error)
        return answer
    cutoff = hf._day(out["cutoff"])
    emitted, identities = [], set()
    for source in sources:
        for action_type, rule in hf.ACTION_RULES.items():
            if target["action_scope"] not in rule["scopes"]:
                continue
            action = rule["pattern"].replace("{asset}", "(?P<asset>" + names["asset"] + ")")
            pattern = (r"(?<!\w)(?P<actor>" + names["company"] + ") " + hf.INTENT_PATTERN + " " + action
                       + r" (?:for|in) (?:patients with )?(?P<indication>" + names["indication"] + ") "
                       + "(?P<time>" + _TIME + ")" + "(?:" + _CONDITION + ")?" + r"[.]?")
            for match in re.finditer(pattern, source["text"], flags=re.IGNORECASE):
                if receipt["attempted"] >= MAX_PROPOSALS:
                    # Unscanned text may contain a conflicting plan. Returning
                    # only the first plans would turn a resource cap into bias.
                    receipt.update(status="held", reason="proposal_budget_abstained",
                                   emitted=0, proposals_discarded=len(emitted))
                    out["evidence"] = []
                    return answer
                receipt["attempted"] += 1
                window = hf._time_window(match["time"], cutoff)
                if window is None:
                    continue
                identity = [source["id"], source["sha256"], match.start(), match.end(), action_type]
                eid = "literal-plan:" + hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
                if eid in identities:
                    continue
                identities.add(eid)
                condition = None
                if match["condition"]:
                    study = match["study"]
                    condition = {"kind": "primary_endpoint", "study_id": "literal-study:" + study.casefold(),
                                 "study_mention": study, "expected": "met" if match["condition_verb"].casefold() == "meets" else "not_met",
                                 "evidence_id": None}
                proposal = {"id": eid, "kind": "company_plan", "verification": "source_rule",
                            "source_id": source["id"], "source_sha256": source["sha256"],
                            "quote": {"start": match.start(), "end": match.end(), "text": match.group()},
                            "company_id": target["company_id"], "asset_id": target["asset_id"],
                            "indication_id": target["indication_id"], "actor_mention": match["actor"],
                            "asset_mention": match["asset"], "indication_mention": match["indication"],
                            "action": rule["action"], "action_type": action_type, "statement_status": "planned",
                            "timeframe": {"text": match["time"], "start": window[0].isoformat(), "end": window[1].isoformat()},
                            "condition": condition}
                checked = hf.validate({**out, "evidence": [proposal]})
                admitted = checked["valid"] and any(v["evidence_id"] == eid and v["status"] == "admitted" for v in checked["evidence_admission"])
                if admitted:
                    emitted.append(proposal)
                else:
                    receipt["rejections"].append({"source_id": source["id"], "span": list(match.span()),
                        "reasons": sorted({e["code"] for e in checked["errors"]} |
                                          {r for e in checked["evidence_admission"] for r in e["reason_codes"]})})
    out["evidence"] = emitted
    receipt.update(status="completed", emitted=len(emitted))
    return answer


__all__ = ["extract", "filing_review", "VERSION"]
