"""Dependency-free, explicit-denominator statistics for independent validation.

No function reads files, fetches sources, runs a model, or produces a composite
quality score. Binary labels are categorical bools or integer 0/1; bools are
rejected wherever a *number* is required (probability, count, time, measurement).
NaN and infinities are rejected. Undefined denominators produce None, not a
perfect score. Confidence intervals are descriptive, conditional on the supplied
sampling design; they cannot correct biased case selection.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import math
import random


def _number(value, name, *, minimum=None, maximum=None):
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite number, not a bool")
    try:
        value = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite") from exc
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}")
    return value


def _integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}, not a bool")
    return value


def _sequence(values, name):
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be a sequence")
    return values


def _identifier(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _binary(value, name):
    if type(value) is bool:
        return int(value)
    if type(value) is int and value in (0, 1):
        return value
    raise ValueError(f"{name} must be a binary label (bool or integer 0/1)")


def wilson(successes: int, total: int) -> dict:
    """Two-sided Wilson 95% interval; endpoints are exactly 0/1 at extremes.

    A zero denominator returns estimate/lower/upper=None, n=0. Counts must be
    integers with 0 <= successes <= total. Independence is an assumption, so
    correlated cases should use family cluster resampling instead.
    """
    _integer(successes, "successes")
    _integer(total, "total")
    if successes > total:
        raise ValueError("successes exceeds total")
    result = dict(estimate=None, lower=None, upper=None, n=total,
                  successes=successes, method="Wilson 95%")
    if not total:
        return result
    z = 1.959963984540054
    p = successes / total
    den = 1 + z * z / total
    center = (p + z * z / (2 * total)) / den
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / den
    result.update(estimate=p, lower=0.0 if successes == 0 else center - half,
                  upper=1.0 if successes == total else center + half)
    return result


def retrieval_metrics(retrieved, relevant, k=None) -> dict:
    """Set recall/precision/F1 plus ranked AP@K on canonical entity/document IDs.

    Precision denominator is the number of returned slots up to k. Duplicate
    IDs consume slots but receive no second hit. Recall denominator is the
    number of distinct relevant IDs. AP@K denominator is min(n_relevant, k),
    including when fewer than k results were returned. With k=None the horizon
    is the returned list length. No relevant gold -> recall/F1/AP=None; no
    returned results -> precision=None, recall/F1/AP=0 when gold is nonempty.
    The scorer does no entity normalization: canonicalization must be frozen
    before the outputs are seen.
    """
    _sequence(retrieved, "retrieved")
    if not isinstance(relevant, (set, frozenset, list, tuple)):
        raise ValueError("relevant must be a finite collection of IDs")
    for value in retrieved:
        _identifier(value, "retrieved ID")
    gold = {_identifier(value, "relevant ID") for value in relevant}
    limit = len(retrieved) if k is None else _integer(k, "k", 1)
    selected = list(retrieved[:limit])
    seen = set()
    hits = 0
    precision_sum = 0.0
    for rank, value in enumerate(selected, 1):
        if value in gold and value not in seen:
            hits += 1
            precision_sum += hits / rank
        seen.add(value)
    precision = hits / len(selected) if selected else None
    recall = hits / len(gold) if gold else None
    f1 = 2 * hits / (len(selected) + len(gold)) if gold else None
    ap_denominator = min(len(gold), limit)
    ap = precision_sum / ap_denominator if ap_denominator else (0.0 if gold else None)
    return dict(precision=precision, recall=recall, f1=f1, ap_at_k=ap,
                hits=hits, n_returned=len(selected), n_relevant=len(gold),
                duplicates=len(selected) - len(seen), k=limit,
                ap_denominator=ap_denominator,
                precision_denominator="returned_slots_including_duplicates",
                ap_denominator_definition="min(n_relevant,k)")


def ndcg_at_k(ranked, relevance, k: int) -> dict:
    """Graded NDCG@K, gains 2**relevance-1 and log2(rank+1) discounts.

    Missing IDs and repeated IDs have zero gain. All reference grades must be
    finite nonnegative numbers. IDCG uses the highest k grades in the full gold
    collection; an all-zero gold has undefined NDCG. Gains are scaled by a
    common factor to avoid overflow for large grades (the ratio is unchanged).
    """
    _sequence(ranked, "ranked")
    _integer(k, "k", 1)
    if not isinstance(relevance, Mapping):
        raise ValueError("relevance must be an ID-to-grade mapping")
    grades = {_identifier(key, "relevance ID"):
              _number(value, "relevance grade", minimum=0)
              for key, value in relevance.items()}
    for value in ranked:
        _identifier(value, "ranked ID")
    max_grade = max(grades.values(), default=0.0)

    def gain(grade):
        if not grade:
            return 0.0
        if max_grade < 1000:
            return math.expm1(grade * math.log(2)) * math.exp(-max_grade * math.log(2))
        return math.pow(2.0, grade - max_grade) - math.pow(2.0, -max_grade)

    seen = set()
    contributions = []
    for rank, key in enumerate(ranked[:k], 1):
        contributions.append((0.0 if key in seen else gain(grades.get(key, 0.0))) / math.log2(rank + 1))
        seen.add(key)
    dcg = math.fsum(contributions)
    ideal = math.fsum(gain(grade) / math.log2(rank + 1)
                      for rank, grade in enumerate(sorted(grades.values(), reverse=True)[:k], 1))
    return dict(ndcg=dcg / ideal if ideal else None, k=k,
                dcg_scaled=dcg, idcg_scaled=ideal,
                gain="2**grade-1; common power-of-two scale cancels",
                n_returned=min(k, len(ranked)), n_graded=len(grades))


def _quantile(sorted_values, probability):
    position = (len(sorted_values) - 1) * probability
    low = math.floor(position)
    high = math.ceil(position)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def paired_cluster_bootstrap(rows, *, seed=20261204, repetitions=2000) -> dict:
    """Paired A-minus-B CI, resampling whole families with equal family weight.

    Each input row is {'family': nonempty_str, 'a': finite_number,
    'b': finite_number}. The statistic averages paired differences within each
    family, then averages family means. Many tasks from one program therefore
    do not create extra independent evidence. Missing/unpaired values are an
    error, not silently deleted. Fewer than two families gives no interval.
    CI is the percentile interval of deterministic seeded bootstrap replicates;
    it describes this selected sample, not the general product population.
    """
    _sequence(rows, "rows")
    if type(seed) is not int:
        raise ValueError("seed must be an integer, not a bool")
    _integer(repetitions, "repetitions", 1)
    by_family = defaultdict(list)
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("each row must be a mapping")
        family = _identifier(row.get("family"), "family")
        difference = _number(row.get("a"), "a") - _number(row.get("b"), "b")
        by_family[family].append(_number(difference, "paired difference"))
    means = [math.fsum(by_family[key]) / len(by_family[key]) for key in sorted(by_family)]
    count = len(means)
    delta = math.fsum(means) / count if count else None
    result = dict(delta=delta, ci95=[None, None], n_cases=len(rows), n_clusters=count,
                  family_sizes={key: len(by_family[key]) for key in sorted(by_family)},
                  seed=seed, repetitions=0, status="insufficient_clusters",
                  estimator="mean_of_family_mean_paired_differences_a_minus_b",
                  interval_method="family_cluster_percentile_bootstrap_95pct")
    if count < 2:
        return result
    rng = random.Random(seed)
    samples = sorted(math.fsum(means[rng.randrange(count)] for _ in range(count)) / count
                     for _ in range(repetitions))
    result.update(ci95=[_quantile(samples, 0.025), _quantile(samples, 0.975)],
                  repetitions=repetitions, status="descriptive_interval")
    return result


def probability_metrics(probabilities, outcomes, *, epsilon=1e-15) -> dict:
    """Brier and natural-log loss for one prespecified binary target/horizon.

    Brier uses original probabilities. Log loss uses probabilities clipped to
    [epsilon, 1-epsilon], and reports this rule and the number clipped. Labels
    are bool or integer 0/1. This function requires observed labels; use
    horizon_probability_metrics to handle right-censored follow-up first.
    """
    _sequence(probabilities, "probabilities")
    _sequence(outcomes, "outcomes")
    if len(probabilities) != len(outcomes):
        raise ValueError("probabilities and outcomes have different lengths")
    epsilon = _number(epsilon, "epsilon")
    if not 0 < epsilon < 0.5 or 1 - epsilon == 1:
        raise ValueError("epsilon must be representable and between 0 and 0.5")
    pairs = [(_number(p, "probability", minimum=0, maximum=1), _binary(y, "outcome"))
             for p, y in zip(probabilities, outcomes)]
    clipped = [(min(1 - epsilon, max(epsilon, p)), y) for p, y in pairs]
    count = len(pairs)
    return dict(n=count,
                brier=math.fsum((p - y) ** 2 for p, y in pairs) / count if count else None,
                log_loss=math.fsum(-math.log(p) if y else -math.log1p(-p)
                                   for p, y in clipped) / count if count else None,
                positive_count=sum(y for _, y in pairs),
                log_loss_epsilon=epsilon,
                log_loss_clipped=sum(p != clipped[i][0] for i, (p, _) in enumerate(pairs)),
                log_base="e")


def horizon_probability_metrics(records, horizon_day=None, *, epsilon=1e-15) -> dict:
    """Construct event-by-horizon labels with explicit right censoring.

    Records: {'probability': number, 'event_day': number_or_None,
              'followup_day': number, 'outcome': optional_bool_or_0_1_or_None,
              'horizon_day': optional_number}.
    Days are relative to the locked cutoff. A known event at/before horizon is
    positive even if follow-up ends before horizon. A later event or event-free
    follow-up through horizon is negative. No event and shorter follow-up is
    censored and contributes no binary score. event_day cannot exceed followup.
    Optional outcome is a consistency check, never a substitute for follow-up.
    All records must use one horizon. A per-record horizon is required when the
    common argument is None. Missing records/competing targets must be tracked
    by the caller; this function never borrows a label from another endpoint.
    """
    _sequence(records, "records")
    common = None
    if horizon_day is not None:
        common = _number(horizon_day, "horizon_day")
        if common <= 0:
            raise ValueError("horizon_day must be positive")
    probabilities, outcomes, statuses = [], [], []
    for index, row in enumerate(records):
        if not isinstance(row, Mapping):
            raise ValueError("each record must be a mapping")
        p = _number(row.get("probability"), "probability", minimum=0, maximum=1)
        horizon = _number(row.get("horizon_day", common), "horizon_day")
        if horizon <= 0:
            raise ValueError("horizon_day must be positive")
        if common is None:
            common = horizon
        if horizon != common:
            raise ValueError("mixed horizons cannot be pooled")
        followup = _number(row.get("followup_day"), "followup_day", minimum=0)
        if "event_day" not in row:
            raise ValueError("event_day is required; use None for no observed event")
        event = row["event_day"]
        if event is not None:
            event = _number(event, "event_day", minimum=0)
            if event > followup:
                raise ValueError("event_day exceeds followup_day")
        declared = row.get("outcome")
        if declared is not None:
            declared = _binary(declared, "outcome")
        actual = 1 if event is not None and event <= horizon else 0 if followup >= horizon else None
        if declared is not None:
            if actual is not None and declared != actual:
                raise ValueError("declared outcome conflicts with event-by-horizon evidence")
            if declared == 1 and actual is None:
                raise ValueError("positive outcome requires an event observed by horizon")
        if actual is None:
            statuses.append(dict(index=index, status="right_censored", outcome=None))
        else:
            probabilities.append(p)
            outcomes.append(actual)
            statuses.append(dict(index=index, status="scored", outcome=actual))
    result = probability_metrics(probabilities, outcomes, epsilon=epsilon)
    result.update(total=len(records), scored=len(probabilities),
                  censored=len(records) - len(probabilities), horizon_day=common,
                  observed_coverage=len(probabilities) / len(records) if records else None,
                  rows=statuses,
                  limitation="Unweighted observed-case score; informative censoring may bias it. No IPCW estimate.")
    return result


def abstention_metrics(predictions, outcomes) -> dict:
    """Coverage and binary correctness, keeping explicit None abstentions.

    A missing model response should be recorded separately from an explicit
    abstention before calling this function. Accuracy among answers and correct
    answers among all eligible cases are both returned, never conflated.
    """
    _sequence(predictions, "predictions")
    _sequence(outcomes, "outcomes")
    if len(predictions) != len(outcomes):
        raise ValueError("predictions and outcomes have different lengths")
    matrix = {"0": {"0": 0, "1": 0, "abstain": 0},
              "1": {"0": 0, "1": 0, "abstain": 0}}
    correct = answered = 0
    for prediction, outcome in zip(predictions, outcomes):
        y = _binary(outcome, "outcome")
        p = None if prediction is None else _binary(prediction, "prediction")
        matrix[str(y)]["abstain" if p is None else str(p)] += 1
        if p is not None:
            answered += 1
            correct += p == y
    total = len(predictions)
    return dict(total=total, answered=answered, abstained=total - answered, correct=correct,
                coverage=answered / total if total else None,
                agreement_on_answered=correct / answered if answered else None,
                correct_of_all=correct / total if total else None, matrix=matrix)


def numeric_metrics(actual, predicted) -> dict:
    """MAE, RMSE and WAPE=sum(abs(error))/sum(abs(actual)); no unit conversion.

    Arrays must describe comparable quantities with the same unit and scale.
    WAPE is a ratio (multiply by 100 for percent); it is None when all actual
    values are zero, even if predictions are perfect. Empty arrays return None
    for all metrics. Overflowing differences are rejected explicitly.
    """
    _sequence(actual, "actual")
    _sequence(predicted, "predicted")
    if len(actual) != len(predicted):
        raise ValueError("actual and predicted have different lengths")
    truth = [_number(value, "actual value") for value in actual]
    estimates = [_number(value, "predicted value") for value in predicted]
    errors = [_number(p - y, "prediction error") for p, y in zip(estimates, truth)]
    count = len(errors)
    try:
        absolute_error = math.fsum(abs(value) for value in errors)
        absolute_truth = math.fsum(abs(value) for value in truth)
        rmse = math.hypot(*errors) / math.sqrt(count) if count else None
    except (ValueError, OverflowError) as exc:
        raise ValueError("numeric metric overflow") from exc
    if rmse is not None and not math.isfinite(rmse):
        raise ValueError("numeric metric overflow")
    return dict(n=count, mae=absolute_error / count if count else None,
                rmse=rmse, wape=absolute_error / absolute_truth if absolute_truth else None,
                absolute_error_sum=absolute_error, absolute_actual_sum=absolute_truth,
                wape_units="ratio")
