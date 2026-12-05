"""Predeclared perturbations and scenario accuracy, separate from forecasting.

A stable wrong answer is still wrong. Plausible scenario ranges are not
probability distributions or calibrated confidence intervals.
"""
from __future__ import annotations

import itertools
import statistics

from .core import ContractError, finite, digest
from .stats import horizon_probability_metrics, numeric_metrics

PERTURBATIONS = (
    {"id": "document_order", "kind": "invariance", "change": "reverse corpus order"},
    {"id": "duplicate_mirror", "kind": "invariance", "change": "add one mirror with unchanged lineage_id"},
    {"id": "candidate_order", "kind": "invariance", "change": "reverse alternatives"},
    {"id": "price_minus_25", "kind": "scenario", "change": "multiply net price by .75; clinical facts unchanged"},
    {"id": "launch_plus_6", "kind": "scenario", "change": "delay launch six months; population assumptions unchanged"},
    {"id": "source_unavailable", "kind": "degradation", "change": "remove one key source; disclose missingness"},
)


def ranking_stability(a: list[str], b: list[str], k=5) -> dict:
    if type(k) is not int or k < 1:
        raise ContractError("positive k required")
    for ranking in (a, b):
        if len(set(ranking)) != len(ranking) or not all(isinstance(s, str) for s in ranking):
            raise ContractError("rankings need unique string IDs")
    aa, bb = set(a[:k]), set(b[:k])
    common = set(a) & set(b)
    pa, pb = {v: i for i, v in enumerate(a)}, {v: i for i, v in enumerate(b)}
    concordant = discordant = 0
    for x, y in itertools.combinations(sorted(common), 2):
        if (pa[x]-pa[y]) * (pb[x]-pb[y]) > 0:
            concordant += 1
        else:
            discordant += 1
    n = concordant+discordant
    return {"top_k_jaccard": len(aa & bb)/len(aa | bb) if aa | bb else None,
            "kendall_tau_common": (concordant-discordant)/n if n else None,
            "common_items": len(common), "dropped": sorted(set(a)-set(b)), "added": sorted(set(b)-set(a)),
            "note": "Kendall uses only shared items; dropped candidates remain explicitly reported."}


def evaluate_variants(reference: dict, variants: list[dict]) -> dict:
    allowed = {p["id"]: p for p in PERTURBATIONS}
    rows = []
    ids = set()
    for variant in variants:
        vid = variant.get("perturbation_id")
        if vid not in allowed or vid in ids:
            raise ContractError("unknown/duplicate perturbation")
        ids.add(vid)
        answer = variant["answer"]
        rank = ranking_stability(reference.get("ranking", []), answer.get("ranking", []))
        facts_same = digest(reference.get("clinical_facts")) == digest(answer.get("clinical_facts"))
        decision_same = reference.get("decision") == answer.get("decision")
        kind = allowed[vid]["kind"]
        errors = []
        if kind == "invariance" and (not facts_same or not decision_same or reference.get("ranking") != answer.get("ranking")):
            errors.append("invariance_violation")
        if kind == "scenario" and not facts_same:
            errors.append("scenario_changed_clinical_facts")
        if kind == "scenario" and not decision_same and not answer.get("change_reason"):
            errors.append("unexplained_decision_change")
        if kind == "degradation" and not answer.get("missing_evidence"):
            errors.append("source_failure_hidden")
        rows.append({"perturbation_id": vid, "kind": kind, "decision_unchanged": decision_same,
                     "clinical_facts_unchanged": facts_same, "rank": rank, "errors": errors})
    return {"rows": rows, "tested": len(rows), "missing_perturbations": sorted(set(allowed)-ids),
            "violations": sum(bool(r["errors"]) for r in rows),
            "forecast_validation": False}


def forecast_report(predictions: list[dict], labels: list[dict]) -> dict:
    """Endpoint and horizon stratified scores. Event labels are evaluator-only.

    Predictions require locked timestamp; after-cutoff timestamps are reported
    as reconstruction, never as prospective forecasts. Unmatched predictions
    cannot be silently removed from coverage.
    """
    from .core import unique_index, date
    outcomes = unique_index(labels, "case_id", "forecast outcomes")
    predicted = unique_index(predictions, "case_id", "forecast predictions")
    if set(predicted) - set(outcomes):
        raise ContractError("prediction has no registered outcome specification")
    groups = {}
    missing, late = [], []
    for key, label in outcomes.items():
        p = predicted.get(key)
        if p is None or p.get("probability") is None:
            missing.append(key); continue
        if p.get("target") != label["target"] or p.get("horizon_day") != label["horizon_day"]:
            raise ContractError("forecast target or horizon mismatch")
        finite(p["probability"], "probability", minimum=0, maximum=1)
        if date(p["locked_at"][:10]) > date(label["as_of"]):
            late.append(key)
        group = (label["target"], label["horizon_day"])
        groups.setdefault(group, []).append({"probability": p["probability"], "event_day": label.get("event_day"),
                                            "followup_day": label["followup_day"], "horizon_day": label["horizon_day"]})
    scores = [{"target": target, "horizon_day": horizon, **horizon_probability_metrics(rows, horizon)}
              for (target, horizon), rows in sorted(groups.items())]
    return {"registered": len(outcomes), "predictions": len(outcomes)-len(missing), "missing_or_abstained": missing,
            "post_cutoff_predictions": late, "scores_by_target_and_horizon": scores,
            "interpretation": "retrospective_reconstruction" if late else "timestamps_consistent_requires_external_verification",
            "external_calibration_established": False}
