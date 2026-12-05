"""Literal participant counts in dated primary publications.

This is deliberately not a general medical text interpreter. Only an explicit
endpoint followed by an explicit numerator and denominator is admitted. The
source's cohort, dose, time and response definition stay attached verbatim.
Rounded percentages never create counts and selected cases never create risks.
"""
from __future__ import annotations

import re
from biomedical_normalization.contract import digest

VERSION = "literal-publication-observations/1"
_ONES = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), range(20)))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
_WORDS = "|".join([*_ONES, *_TENS])
_INT = r"(?:\d{1,7}|(?:" + _WORDS + r")(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?)"
# Different response definitions are intentionally different endpoints.
_ENDPOINT = (r"complete hematologic responses?|complete cytogenetic (?:responses?|remissions?)|"
             r"major cytogenetic responses?|objective responses?|overall responses?|"
             r"partial responses?|complete responses?|tumou?r regressions?|clinical responses?")
_COUNT = re.compile(r"(?P<endpoint>" + _ENDPOINT + r")\s+"
                    r"(?:(?:were|was)\s+)?(?:observed|seen|occurred|achieved|reported)\s+in\s+"
                    r"(?P<events>" + _INT + r")\s+(?:out\s+of|of)\s+"
                    r"(?P<total>" + _INT + r")\s+"
                    r"(?P<set>(?:(?:assessable|evaluable|evaluated|treated|randomi[sz]ed)\s+)?)"
                    r"(?:patients|participants|subjects)\b", re.I)


def _integer(value):
    value = value.casefold()
    if value.isdigit():
        return int(value)
    parts = re.split("[- ]", value)
    if len(parts) == 1:
        return _ONES.get(value, _TENS.get(value))
    if len(parts) == 2 and parts[0] in _TENS and parts[1] in _ONES and 1 <= _ONES[parts[1]] <= 9:
        return _TENS[parts[0]] + _ONES[parts[1]]
    return None


def _sentence(text, start, end):
    before = list(re.finditer(r"[.!?](?:\s|$)", text[:start]))
    lo = before[-1].end() if before else 0
    after = re.search(r"[.!?](?:\s|$)", text[end:])
    hi = end + after.end() if after else len(text)
    return lo, hi, text[lo:hi].strip()


def factuality_problem(sentence):
    """Bounded exclusion of explicit conditional/modelled claims, not an NLP proof."""
    if re.search(r"\b(?:if|would|could|might|hypothetical|hypothesized|hypothesised|assumed|simulated|simulation|projected|anticipated|expected|planned)\b|\bmay\s+(?:be|have|occur)|\bpower\s+calculations?\b", sentence, re.I):
        return "conditional_or_modelled_value_not_observed"
    if re.search(r"\b(?:false|incorrect|untrue)\s+that\b|\b(?:did|were|was)\s+not\s+(?:observe|observed|seen|report|reported)\b", sentence, re.I):
        return "negated_or_rejected_observation"
    return None


def foreign_products(product, text):
    from semantic_query import _entities, _pattern
    from semantic_enforcement import aliases
    patterns=[re.compile(_pattern(name),re.I) for name in aliases('product',product)]
    own_spans=[match.span() for pattern in patterns for match in pattern.finditer(text)]
    # Full names remain distinct: a naked antibody name inside an ADC label is
    # not an identity match. Conversely "rhuMAb" inside the complete controlled
    # alias "rhuMAb HER2" is not a second intervention. The covered token is
    # ignored only at that occurrence, never added as a global alias.
    own_name=lambda name:any(pattern.fullmatch(name) is not None for pattern in patterns)
    foreign=[e['term'] for e in _entities(text) if e['kind']=='product' and not own_name(e['term'])]
    for match in re.finditer(r"\b[a-z]{3,}(?:mab|nib|parib|cept|coxib|statin)\b",text,re.I):
        covered=any(start<=match.start() and match.end()<=end for start,end in own_spans)
        if not own_name(match.group()) and not covered:foreign.append(match.group())
    return list(dict.fromkeys(foreign))


def extract_counts(paragraphs, *, product, own_intervention_verified=False):
    """Return participant proportions; never orient a comparison or pool arms."""
    accepted, held = [], []
    if not own_intervention_verified:
        return [], []
    from semantic_enforcement import _matches
    # A title proves that a product is discussed, not which trial arm a count
    # belongs to. In a multi-arm trial an explicit local attribution is needed.
    methods=[p['text'] for p in paragraphs if re.search(r'methods|patients|participants',str(p.get('nlm_category') or p.get('label') or ''),re.I)]
    multiarm=any(re.search(r'\b(?:placebo|versus|vs|compared|comparison|control group|control arm)\b',t,re.I) or foreign_products(product,t) for t in methods)
    for paragraph in paragraphs:
        category = str(paragraph.get("nlm_category") or paragraph.get("label") or "").casefold()
        if category and not re.match(r"^(results|findings)(?:\b|$)", category):
            continue
        text = paragraph["text"]
        for match in _COUNT.finditer(text):
            events, total = _integer(match["events"]), _integer(match["total"])
            lo, hi, sentence = _sentence(text, *match.span())
            # A local attribution to another arm/study cannot be moved to the
            # candidate. A denominator alone cannot establish independence.
            reason = None
            if events is None or total is None or not 0 <= events <= total or total <= 0:
                reason = "invalid_literal_participant_counts"
            elif factuality_problem(sentence):
                reason = factuality_problem(sentence)
            elif foreign_products(product,sentence):
                reason = "count_other_named_product_or_multiple_arms"
            elif multiarm and not _matches('product',product,sentence):
                reason = "count_arm_not_explicit_in_multiarm_trial"
            elif re.search(r"\b(?:placebo|control (?:arm|group)|comparator|earlier|previous|prior|other study|pooled|meta-analysis|crossover|cross-over)\b", sentence, re.I):
                reason = "count_arm_or_study_not_uniquely_attributed"
            elif re.search(r"\b(?:not|no|never)\s+(?:\w+\s+){0,2}$", text[max(lo, match.start()-30):match.start()], re.I):
                reason = "negated_count_endpoint"
            if reason:
                held.append({"locator": paragraph["locator"], "span": list(match.span()),
                             "quote": match.group(), "reason": reason})
                continue
            endpoint = re.sub(r"\s+", " ", match["endpoint"].casefold()).rstrip("s")
            analysis_set = match["set"].strip() or "literal_source_denominator; cohort not expanded"
            row = {"kind": "endpoint_proportion", "value": {
                "endpoint": endpoint, "events": events, "total": total,
                "unit": "participants", "event_type": "descriptive_response",
                "analysis_set": analysis_set, "timeframe": None,
                "cohort_quote": sentence, "arm": None,
                "comparison": {"orientation_verified": False, "independent_review": False},
                "benefit": None, "population_transportability": "not_established",
                "denominator_basis": "explicit_in_same_source_clause",
                "pooled": False, "percentage_inverted_to_count": False,
            }, "extraction": {
                "locator": paragraph["locator"], "paragraph_sha256": digest(text),
                "span": list(match.span()), "quote": match.group(),
                "context_span": [lo, hi], "comparison_context": sentence,
                "endpoint_quote": match["endpoint"], "method": VERSION,
                "independent_review": False,
            }}
            row["observation_id"] = "publication-observation:" + digest(row)
            accepted.append(row)
    seen, unique = set(), []
    for row in accepted:
        key = digest([row["value"], row["extraction"]["quote"]])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique, held
