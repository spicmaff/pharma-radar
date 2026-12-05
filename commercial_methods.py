"""Auditable commercial methods; no network calls or empirical success priors.

Computational functions do not perform I/O; the optional CLI writes one JSON report.
All scenario probabilities, marginal distributions and payoffs are supplied by
the caller. Outputs are conditional calculations, not validated drug forecasts.
See docs/commercial/METHODS_RU.md for equations, sources and applicability.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
import hashlib
import json
import math
import random
import statistics

VERSION = "commercial-methods-1.0"
STATUS = "conditional_on_supplied_assumptions"


def _number(value, name, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}: finite numeric value required")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name}: finite numeric value required")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name}: below {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name}: above {maximum}")
    return value


def _integer(value, name, low=0, high=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name}: integer required")
    if value < low or (high is not None and value > high):
        raise ValueError(f"{name}: outside supported range")
    return value


def _name(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}: nonempty string required")
    return value


def _receipt(value):
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False).encode()).hexdigest()


def _probabilities(values, label="probabilities"):
    if not isinstance(values, Mapping) or not values:
        raise ValueError(f"{label}: nonempty mapping required")
    out = {_name(k, label): _number(v, f"{label}.{k}", 0, 1)
           for k, v in values.items()}
    total = math.fsum(out.values())
    if not math.isclose(total, 1.0, rel_tol=0, abs_tol=1e-10):
        raise ValueError(f"{label}: probabilities must sum to one")
    # Only floating-point roundoff is normalized, never missing probability mass.
    return {k: v / total for k, v in sorted(out.items())}


def _quantile(sorted_values, p):
    index = (len(sorted_values) - 1) * p
    lo = int(math.floor(index))
    hi = int(math.ceil(index))
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (index-lo)


def summarize_samples(values):
    """Empirical summaries of supplied draws; fractions are NOT calibrated odds."""
    samples = sorted(_number(v, "sample") for v in values)
    if not samples:
        raise ValueError("at least one sample required")
    return {
        "count": len(samples), "mean": statistics.fmean(samples),
        "sd": statistics.stdev(samples) if len(samples) > 1 else 0.0,
        "min": samples[0], "max": samples[-1],
        "p05": _quantile(samples, .05), "p50": _quantile(samples, .50),
        "p95": _quantile(samples, .95),
        "fraction_positive": sum(x > 0 for x in samples) / len(samples),
        "interpretation": "sample_distribution_conditional_on_input_law",
    }


def _correlation_cholesky(matrix):
    """PSD Cholesky, allowing singular matrices such as perfect correlation."""
    n = len(matrix)
    if any(not isinstance(row, (list, tuple)) or len(row) != n for row in matrix):
        raise ValueError("correlation: square matrix required")
    a = [[_number(v, "correlation", -1, 1) for v in row] for row in matrix]
    for i in range(n):
        if not math.isclose(a[i][i], 1, abs_tol=1e-12, rel_tol=0):
            raise ValueError("correlation: diagonal must be one")
        for j in range(i):
            if not math.isclose(a[i][j], a[j][i], abs_tol=1e-12, rel_tol=0):
                raise ValueError("correlation: symmetric matrix required")
    lower = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i+1):
            residual = a[i][j] - math.fsum(lower[i][k]*lower[j][k]
                                         for k in range(j))
            if i == j:
                if residual < -1e-10:
                    raise ValueError("correlation: matrix is not positive semidefinite")
                lower[i][j] = math.sqrt(max(0.0, residual))
            elif lower[j][j] > 1e-12:
                lower[i][j] = residual / lower[j][j]
            elif abs(residual) > 1e-10:
                raise ValueError("correlation: matrix is not positive semidefinite")
    return lower


def _marginal(spec):
    if not isinstance(spec, Mapping):
        raise ValueError("each parameter requires a distribution specification")
    _name(spec.get("unit"), "parameter unit")
    kind = spec.get("distribution")
    if kind == "fixed":
        return kind, (_number(spec.get("value"), "fixed.value"),)
    if kind in {"uniform", "triangular"}:
        lo = _number(spec.get("low"), "low")
        hi = _number(spec.get("high"), "high")
        if hi <= lo:
            raise ValueError("use fixed for a degenerate range; high must exceed low")
        if kind == "uniform":
            return kind, (lo, hi)
        mode = _number(spec.get("mode"), "mode", lo, hi)
        return kind, (lo, mode, hi)
    if kind == "lognormal":
        mu = _number(spec.get("log_mu"), "log_mu")
        sigma = _number(spec.get("log_sigma"), "log_sigma", 0)
        return kind, (mu, sigma)
    raise ValueError("distribution must be fixed, uniform, triangular or lognormal")


def joint_draws(parameters, n=1000, seed=0, correlation=None):
    """Seeded Gaussian-copula draws, preserving names and explicit physical units.

    correlation is None (independence assumed) or
    {'order': [parameter names], 'matrix': [[latent-normal correlations]]}.
    Matrix correlations are NOT the resulting physical-scale correlations.
    Lognormal parameters are the mean and SD of log(value / one physical unit).
    Reuse the returned draws to compare scenarios using common random numbers.
    """
    if not isinstance(parameters, Mapping) or not 1 <= len(parameters) <= 24:
        raise ValueError("one to 24 named parameters required")
    keys = sorted(_name(k, "parameter name") for k in parameters)
    n = _integer(n, "n", 1, 100000)
    _integer(seed, "seed", 0, 2**64-1)
    marginals = {k: _marginal(parameters[k]) for k in keys}
    if correlation is None:
        matrix = [[float(i == j) for j in range(len(keys))] for i in range(len(keys))]
        dependence = "independence_assumed"
    else:
        if not isinstance(correlation, Mapping):
            raise ValueError("correlation requires explicit order and matrix")
        order = correlation.get("order")
        matrix0 = correlation.get("matrix")
        if (not isinstance(order, list) or len(order) != len(keys)
                or any(not isinstance(k, str) for k in order)
                or len(set(order)) != len(order) or set(order) != set(keys)):
            raise ValueError("correlation order must contain each parameter once")
        if (not isinstance(matrix0, list) or len(matrix0) != len(keys)
                or any(not isinstance(row, (list, tuple)) or len(row) != len(keys)
                       for row in matrix0)):
            raise ValueError("correlation: matrix dimension mismatch")
        idx = [order.index(k) for k in keys]
        matrix = [[matrix0[i][j] for j in idx] for i in idx]
        dependence = "specified_gaussian_copula_not_estimated"
    lower = _correlation_cholesky(matrix)
    rng = random.Random(seed)
    normal = statistics.NormalDist()
    draws = []
    for _ in range(n):
        independent = [rng.gauss(0, 1) for k in keys]
        latent = [math.fsum(lower[i][j]*independent[j] for j in range(i+1))
                  for i in range(len(keys))]
        row = {}
        for i, key in enumerate(keys):
            kind, args = marginals[key]
            z = latent[i]
            u = min(1-2**-53, max(2**-53, normal.cdf(z)))
            if kind == "fixed":
                value = args[0]
            elif kind == "uniform":
                lo, hi = args
                value = lo + u*(hi-lo)
            elif kind == "triangular":
                lo, mode, hi = args
                split = (mode-lo)/(hi-lo)
                value = (lo + math.sqrt(u*(hi-lo)*(mode-lo)) if u < split else
                         hi - math.sqrt((1-u)*(hi-lo)*(hi-mode)))
            else:
                mu, sigma = args
                try:
                    value = math.exp(mu + sigma*z)
                except OverflowError as exc:
                    raise ValueError("lognormal draw exceeds floating point range") from exc
            row[key] = _number(value, key)
        draws.append(row)
    return {
        "method": VERSION, "status": STATUS, "seed": seed, "n": n,
        "parameter_order": keys, "units": {k: parameters[k]["unit"] for k in keys},
        "dependence": dependence, "latent_correlation": matrix,
        "assumption_status": "specified_distributions_not_empirically_validated",
        "draws": draws, "draws_sha256": _receipt(draws),
        "limitations": [
            "Nondegenerate Gaussian copulas have no asymptotic tail dependence.",
            "A supplied range does not by itself justify a probability distribution.",
            "Fractions across draws are conditional scenario probabilities.",
            "Common random numbers require reusing this draw set and parameter names.",
        ],
    }


def _nb_interval(shape, rate, exposure, mass):
    """Negative-binomial quantiles by PMF recurrence around the mode.

    Accumulation is cut only after geometric tail bounds are below 1e-13.
    Mode-centred recurrence avoids underflow of the zero-count probability.
    Failure to converge is explicit; a Gaussian interval is never substituted.
    """
    p = rate / (rate + exposure)
    q = exposure / (rate + exposure)
    mode = max(0, int(math.floor((shape-1)*exposure/rate)))
    if mode > 10**12:
        raise ValueError("predictive count exceeds numeric contract")
    log_peak = (math.lgamma(mode+shape)-math.lgamma(shape)-math.lgamma(mode+1)
                + shape*math.log(p) + mode*math.log(q))
    peak = math.exp(log_peak)
    if not peak or not math.isfinite(peak):
        raise ValueError("predictive probability underflow")
    weights = {mode: peak}
    x, term = mode, peak
    for _ in range(250000):
        if x == 0:
            break
        ratio = x / ((x-1+shape)*q)
        term *= ratio
        x -= 1
        weights[x] = term
        next_ratio = x / ((x-1+shape)*q) if x else 0
        if next_ratio < 1 and term*next_ratio/max(1e-300, 1-next_ratio) < 1e-13:
            break
    else:
        raise ValueError("predictive interval exceeds recurrence budget")
    x, term = mode, peak
    for _ in range(250000):
        term *= (x+shape)/(x+1)*q
        x += 1
        weights[x] = term
        next_ratio = (x+shape)/(x+1)*q
        # For shape < 1 the ratios increase towards q, so q is the safe bound.
        bound_ratio = max(next_ratio, q)
        if bound_ratio < 1 and term*bound_ratio/(1-bound_ratio) < 1e-13:
            break
    else:
        raise ValueError("predictive interval exceeds recurrence budget")
    total = math.fsum(weights.values())
    if not math.isclose(total, 1, abs_tol=2e-6, rel_tol=0):
        raise ValueError("predictive recurrence failed mass conservation")
    thresholds = ((1-mass)/2, 1-(1-mass)/2)
    result = []
    cumulative = 0.0
    for x in sorted(weights):
        cumulative += weights[x] / total
        while len(result) < 2 and cumulative >= thresholds[len(result)]:
            result.append(x)
    return result


def gamma_poisson_forecast(counts, exposures=None, *, prior_shape=.5,
                           prior_rate=1e-6, future_exposure=1, interval_mass=.9):
    """Constant-rate conjugate model; counts must be nonnegative INTEGER events.

    Poisson(lambda * exposure), Gamma prior uses shape/rate, not shape/scale.
    This is a comparator, with no trend, overdispersion or structural breaks.
    """
    if not isinstance(counts, (list, tuple)) or not counts:
        raise ValueError("nonempty count history required")
    counts = [_integer(x, "count", 0, 10**10) for x in counts]
    exposures = [1.0]*len(counts) if exposures is None else list(exposures)
    if len(exposures) != len(counts):
        raise ValueError("exposure/count length mismatch")
    exposures = [_number(x, "exposure", 1e-12) for x in exposures]
    alpha0 = _number(prior_shape, "prior_shape", 1e-12)
    beta0 = _number(prior_rate, "prior_rate", 1e-12)
    exposure = _number(future_exposure, "future_exposure", 1e-12)
    mass = _number(interval_mass, "interval_mass", 1e-6, 1-1e-6)
    alpha, beta = alpha0 + sum(counts), beta0 + math.fsum(exposures)
    mean = alpha/beta*exposure
    variance = mean + alpha*exposure**2/beta**2
    try:
        interval = _nb_interval(alpha, beta, exposure, mass)
        interval_status = "negative_binomial_predictive_under_constant_rate_model"
    except (ValueError, OverflowError) as exc:
        interval, interval_status = None, "unavailable_numeric_contract"
        interval_error = str(exc)
    result = {
        "method": "gamma_poisson_constant_rate", "status": STATUS,
        "prior": {"shape": alpha0, "rate": beta0},
        "posterior": {"shape": alpha, "rate": beta},
        "mean": mean, "variance": variance, "interval": interval,
        "nominal_coverage": mass, "interval_status": interval_status,
        "assumptions": ["conditionally independent Poisson event counts",
                        "constant rate per supplied exposure",
                        "prior fixed before evaluation; no fitted hyperparameters",
                        "no trend, registry revision, measurement error or structural break"],
    }
    if interval is None:
        result["interval_error"] = interval_error
    return result


def rolling_origin_backtest(history, min_train=3, *, unit="count",
                           observation_kind="count", count_scale=1,
                           rounding_resolution=0, allow_rounded_proxy=False,
                           prior_shape=.5, prior_rate=1e-6, interval_mass=.9):
    """One-step expanding-window diagnostics from a chronological single vintage.

    history = [{'period': integer consecutive year/month-index, 'value': number,
                'exposure': positive number (default 1)}, ...].
    A revised retrospective table is not an ex-ante archive of available inputs.
    Counts transformed from rounded tables require explicit proxy authorization.
    """
    _name(unit, "unit")
    _integer(min_train, "min_train", 3)
    if not isinstance(history, (list, tuple)) or len(history) <= min_train:
        raise ValueError("need at least min_train + one held-out observation")
    if observation_kind not in {"count", "rounded_count", "continuous"}:
        raise ValueError("unsupported observation_kind")
    scale = _number(count_scale, "count_scale", 1e-12)
    resolution = _number(rounding_resolution, "rounding_resolution", 0)
    if not isinstance(allow_rounded_proxy, bool):
        raise ValueError("allow_rounded_proxy must be boolean")
    if observation_kind == "rounded_count" and resolution <= 0:
        raise ValueError("rounded counts require positive rounding_resolution")
    if observation_kind == "count" and resolution != 0:
        raise ValueError("exact count contract cannot carry rounding_resolution")
    mass = _number(interval_mass, "interval_mass", 1e-6, 1-1e-6)
    prior_shape = _number(prior_shape, "prior_shape", 1e-12)
    prior_rate = _number(prior_rate, "prior_rate", 1e-12)
    rows = []
    for row in history:
        if not isinstance(row, Mapping):
            raise ValueError("history rows must be mappings")
        rows.append({
            "period": _integer(row.get("period"), "period"),
            "value": _number(row.get("value"), "value", 0),
            "exposure": _number(row.get("exposure", 1), "exposure", 1e-12),
        })
    if any(b["period"]-a["period"] != 1 for a, b in zip(rows, rows[1:])):
        raise ValueError("periods must be unique, ordered and consecutive")
    use_gp = observation_kind == "count" or (
        observation_kind == "rounded_count" and allow_rounded_proxy)
    if observation_kind == "count":
        for row in rows:
            count = row["value"]*scale
            if abs(count-round(count)) > 1e-7:
                raise ValueError("count scale does not produce integer observations")
    model_names = ["naive", "drift"] + (["gamma_poisson"] if use_gp else [])
    metrics = {name: {"errors": [], "covered": [], "widths": []} for name in model_names}
    folds = []
    z = statistics.NormalDist().inv_cdf((1+mass)/2)
    for i in range(min_train, len(rows)):
        train, actual = rows[:i], rows[i]
        # Rate-based baselines preserve exposure comparability.
        values = [x["value"]/x["exposure"] for x in train]
        diffs = [b-a for a, b in zip(values, values[1:])]
        slope = (values[-1]-values[0])/(len(values)-1)
        sigma_naive = math.sqrt(math.fsum(d*d for d in diffs)/len(diffs))
        sigma_drift = math.sqrt(math.fsum((d-slope)**2 for d in diffs) /
                               max(1, len(diffs)-1)) * math.sqrt(1+1/len(diffs))
        predictions = {}
        for name, point, sigma in (
                ("naive", values[-1], sigma_naive),
                ("drift", values[-1]+slope, sigma_drift)):
            point = max(0, point)*actual["exposure"]
            radius = z*sigma*actual["exposure"]
            predictions[name] = {
                "mean": point, "interval": [max(0, point-radius), point+radius],
                "interval_status": "Gaussian_increment_assumption_not_calibrated",
            }
        if use_gp:
            gp = gamma_poisson_forecast(
                [round(x["value"]*scale) for x in train],
                [x["exposure"] for x in train], prior_shape=prior_shape,
                prior_rate=prior_rate, future_exposure=actual["exposure"],
                interval_mass=mass)
            predictions["gamma_poisson"] = {
                "mean": gp["mean"]/scale,
                "interval": [x/scale for x in gp["interval"]] if gp["interval"] else None,
                "interval_status": gp["interval_status"],
                "posterior": gp["posterior"],
                "rounded_count_proxy": observation_kind == "rounded_count",
            }
        for name, pred in predictions.items():
            bucket = metrics[name]
            bucket["errors"].append(pred["mean"]-actual["value"])
            if pred["interval"] is not None:
                low, high = pred["interval"]
                bucket["covered"].append(low <= actual["value"] <= high)
                bucket["widths"].append(high-low)
        folds.append({
            "train_periods": [x["period"] for x in train],
            "train_end": train[-1]["period"], "test_period": actual["period"],
            "actual": actual["value"], "predictions": predictions,
        })
    total_actual = math.fsum(x["actual"] for x in folds)
    summaries = {}
    for name, bucket in metrics.items():
        errors = bucket["errors"]
        absolute = math.fsum(abs(x) for x in errors)
        summaries[name] = {
            "n": len(errors), "mae": absolute/len(errors),
            "wape": absolute/total_actual if total_actual else None,
            "bias": statistics.fmean(errors),
            "interval_coverage": (statistics.fmean(bucket["covered"])
                                  if bucket["covered"] else None),
            "interval_n": len(bucket["covered"]),
            "mean_interval_width": (statistics.fmean(bucket["widths"])
                                    if bucket["widths"] else None),
            "unit": unit, "bias_definition": "prediction_minus_actual",
        }
    warnings = [
        "Single-vintage retrospective diagnostic; historical availability is not verified.",
        "No sales, penetration, target subgroup or investment accuracy validation.",
        "Small numbers of folds cannot establish predictive calibration.",
        "Aggregate annual counts may contain changes in recording and scope.",
    ]
    if observation_kind == "rounded_count":
        warnings.append("Rounded figures are not exact event counts; GP proxy ignores measurement rounding."
                        if use_gp else "Gamma-Poisson skipped: rounded-count proxy not authorized.")
    if observation_kind == "continuous":
        warnings.append("Gamma-Poisson skipped: continuous values are not event counts.")
    return {
        "method": VERSION, "validation_status": "retrospective_rolling_origin_diagnostic",
        "unit": unit, "observation_kind": observation_kind, "count_scale": scale,
        "rounding_resolution": resolution, "folds": folds, "metrics": summaries,
        "nominal_interval_coverage": mass, "warnings": warnings,
        "input_sha256": _receipt(rows),
        "priors": {"shape": prior_shape, "rate": prior_rate},
    }


def finite_information_value(states, actions, signals=None, information_cost=0,
                             *, payoff_unit="RUB present value"):
    """Exact finite-state EVPI/EVSI. signals[signal][state] is P(signal | state).

    Every action must include every mutually exclusive and exhaustive joint state.
    All payoffs and information cost must use one valuation date, horizon and unit.
    No signal model means EVSI and ENBS are unknown, not zero.
    """
    probabilities = _probabilities(states, "states")
    _name(payoff_unit, "payoff_unit")
    cost = _number(information_cost, "information_cost", 0)
    if not isinstance(actions, Mapping) or not actions:
        raise ValueError("nonempty action payoff mapping required")
    payoff = {}
    for action, values in actions.items():
        _name(action, "action")
        if not isinstance(values, Mapping) or set(values) != set(probabilities):
            raise ValueError("each action must cover exactly all states")
        payoff[action] = {s: _number(values[s], f"payoff.{action}.{s}")
                          for s in probabilities}
    expected = {a: math.fsum(probabilities[s]*values[s] for s in probabilities)
                for a, values in payoff.items()}
    baseline = max(expected.values())
    perfect = math.fsum(probabilities[s]*max(values[s] for values in payoff.values())
                        for s in probabilities)
    result = {
        "method": VERSION, "status": STATUS, "payoff_unit": payoff_unit,
        "state_probabilities": probabilities, "expected_payoff": expected,
        "baseline_value": baseline,
        "baseline_actions": sorted(a for a, v in expected.items() if v == baseline),
        "perfect_information_value": perfect, "evpi": max(0, perfect-baseline),
        "evsi": None, "enbs": None, "information_cost": cost, "signals": [],
        "interpretation": "value of specified information under supplied joint-state law",
    }
    if signals is None:
        result["missing"] = ["signal_likelihood_model"]
        return result
    if not isinstance(signals, Mapping) or not signals:
        raise ValueError("signals must be a nonempty likelihood mapping")
    likelihoods = {}
    for signal, values in signals.items():
        _name(signal, "signal")
        if not isinstance(values, Mapping) or set(values) != set(probabilities):
            raise ValueError("each signal must cover all states")
        likelihoods[signal] = {s: _number(values[s], "signal likelihood", 0, 1)
                               for s in probabilities}
    for state in probabilities:
        # Validated per state; do not normalize rows in the wrong direction.
        total = math.fsum(v[state] for v in likelihoods.values())
        if not math.isclose(total, 1, abs_tol=1e-10, rel_tol=0):
            raise ValueError("signal likelihoods must sum to one for each state")
        for signal in likelihoods:
            likelihoods[signal][state] /= total
    after = 0.0
    for signal in sorted(likelihoods):
        joint = {s: probabilities[s]*likelihoods[signal][s] for s in probabilities}
        psignal = math.fsum(joint.values())
        if psignal == 0:
            result["signals"].append({"signal": signal, "probability": 0,
                                      "posterior": None, "actions": [], "value": None})
            continue
        posterior = {s: joint[s]/psignal for s in probabilities}
        values = {a: math.fsum(posterior[s]*v[s] for s in probabilities)
                  for a, v in payoff.items()}
        best = max(values.values())
        after += psignal*best
        result["signals"].append({
            "signal": signal, "probability": psignal, "posterior": posterior,
            "actions": sorted(a for a, v in values.items() if v == best),
            "value": best,
        })
    evsi = after-baseline
    # Roundoff only; mathematical EVSI is bounded by EVPI.
    tolerance = 1e-9*max(1, abs(baseline), abs(perfect))
    if evsi < -tolerance or evsi > result["evpi"]+tolerance:
        raise ArithmeticError("information-value bounds violated")
    result.update({
        "post_signal_value": after, "evsi": min(result["evpi"], max(0, evsi)),
        "missing": [],
    })
    result["enbs"] = result["evsi"]-cost
    result["information_cost_break_even"] = result["evsi"]
    result["research_value_positive"] = result["enbs"] > 0
    return result


def real_option_tree(tree, annual_discount_rate, *, payoff_unit="RUB",
                     valuation_month=0):
    """Finite decision/chance tree discounted to one declared valuation month.

    Nodes require type, month and cashflow. A terminal has no children; a decision
    has options={name: node}; a chance has branches=[{state, probability, node}].
    A chance preceding a later decision must explicitly declare
    observed_before_decision=True and a nonempty information_basis. This prevents
    silently granting a future decision perfect foresight.
    """
    rate = _number(annual_discount_rate, "annual_discount_rate")
    if rate <= -1:
        raise ValueError("discount rate must exceed -1")
    _name(payoff_unit, "payoff_unit")
    valuation = _integer(valuation_month, "valuation_month", 0, 1200)
    visited = 0
    information = []

    def has_decision(node, depth=0):
        if depth > 40 or not isinstance(node, Mapping):
            raise ValueError("invalid or excessively deep tree")
        if node.get("type") == "decision":
            return True
        if node.get("type") == "chance":
            branches = node.get("branches")
            if not isinstance(branches, list) or not branches:
                raise ValueError("chance requires branches")
            if any(not isinstance(x, Mapping) for x in branches):
                raise ValueError("chance branches must be mappings")
            return any(has_decision(x.get("node"), depth+1) for x in branches)
        return False

    def solve(node, earliest, path, depth=0):
        nonlocal visited
        visited += 1
        if visited > 10000 or depth > 40 or not isinstance(node, Mapping):
            raise ValueError("invalid tree or node/depth budget exceeded")
        month = _integer(node.get("month"), f"{path}.month", earliest, 1200)
        flow = _number(node.get("cashflow"), f"{path}.cashflow")
        try:
            pv = flow/(1+rate)**((month-valuation)/12)
        except (OverflowError, ZeroDivisionError) as exc:
            raise ValueError("discount exceeds numerical contract") from exc
        pv = _number(pv, f"{path}.present_value")
        kind = node.get("type")
        if kind == "terminal":
            if "options" in node or "branches" in node:
                raise ValueError("terminal cannot have children")
            return {"type": kind, "month": month, "value": pv, "cashflow_pv": pv}
        if kind == "decision":
            options = node.get("options")
            if not isinstance(options, Mapping) or not options or "branches" in node:
                raise ValueError("decision requires nonempty named options")
            for option in options:
                _name(option, "option")
            results = {k: solve(v, month, path+"/"+k, depth+1)
                       for k, v in sorted(options.items())}
            best = max(v["value"] for v in results.values())
            return {"type": kind, "month": month, "value": pv+best, "cashflow_pv": pv,
                    "optimal_options": [k for k, v in results.items() if v["value"] == best],
                    "options": results}
        if kind != "chance":
            raise ValueError("node type must be terminal, decision or chance")
        branches = node.get("branches")
        if not isinstance(branches, list) or not branches or "options" in node:
            raise ValueError("chance requires a nonempty branch list")
        if any(not isinstance(b, Mapping) for b in branches):
            raise ValueError("each branch must be a mapping")
        labels = [_name(b.get("state"), "state") for b in branches]
        if len(set(labels)) != len(labels):
            raise ValueError("duplicate chance state")
        probabilities = _probabilities(
            {b["state"]: b.get("probability") for b in branches}, "chance probabilities")
        if any(has_decision(b.get("node")) for b in branches):
            if node.get("observed_before_decision") is not True:
                raise ValueError("future decision requires explicit state revelation")
            basis = _name(node.get("information_basis"), "information_basis")
            information.append({"path": path, "month": month, "basis": basis})
        solved = []
        for b in branches:
            child = solve(b.get("node"), month, path+"/"+b["state"], depth+1)
            solved.append({"state": b["state"], "probability": probabilities[b["state"]],
                           "node": child})
        return {"type": kind, "month": month, "cashflow_pv": pv,
                "value": pv+math.fsum(b["probability"]*b["node"]["value"] for b in solved),
                "branches": solved}

    policy = solve(tree, valuation, "root")
    return {"method": VERSION, "status": STATUS, "payoff_unit": payoff_unit,
            "valuation_month": valuation, "annual_discount_rate": rate,
            "value": policy["value"], "policy": policy, "nodes": visited,
            "information_assumptions": information,
            "limitations": ["Decision tree value under supplied physical probabilities.",
                            "Not an arbitrage price or calibrated real-option valuation.",
                            "Cashflows must include delay costs, option fees and failed-path costs."]}


def _cvar_loss(state_values, probabilities, confidence):
    """Upper-tail expected loss (loss = -NPV), fractional tail mass at atoms."""
    tail = 1-confidence
    remaining, total = tail, 0.0
    for loss, probability in sorted(
            ((-state_values[s], probabilities[s]) for s in probabilities), reverse=True):
        weight = min(remaining, probability)
        total += weight*loss
        remaining -= weight
        if remaining <= 1e-14:
            break
    if remaining > 1e-9:
        raise ArithmeticError("insufficient probability mass for CVaR")
    return total/tail


def exact_portfolio(items, budget, capacities=None, *, state_probabilities=None,
                    cvar_confidence=.95, max_cvar_loss=None,
                    payoff_unit="RUB present value", budget_unit="RUB"):
    """Small exact multi-resource portfolio; independent values are never imputed.

    Each item: id, cost, eligible (bool), value OR scenario_values keyed by all
    supplied joint states, resources={}, requires=[], exclusive_groups=[].
    Additivity is a model assumption; common scenario labels preserve joint shocks.
    Unlike portfolio_frontier this extension supports multiple capacities,
    dependencies and a CVaR constraint. The empty portfolio is included.
    """
    if not isinstance(items, (list, tuple)) or len(items) > 18:
        raise ValueError("at most 18 items supported by exact enumeration")
    _name(payoff_unit, "payoff_unit")
    _name(budget_unit, "budget_unit")
    budget_d = Decimal(str(_number(budget, "budget", 0)))
    capacities = {} if capacities is None else capacities
    if not isinstance(capacities, Mapping):
        raise ValueError("capacities must be a mapping")
    for resource in capacities:
        _name(resource, "resource")
    caps = {k: Decimal(str(_number(v, "capacity", 0)))
            for k, v in sorted(capacities.items())}
    probs = _probabilities(state_probabilities, "joint states") if state_probabilities is not None else None
    confidence = _number(cvar_confidence, "cvar_confidence", 0, 1-1e-9)
    loss_limit = (None if max_cvar_loss is None else
                  _number(max_cvar_loss, "max_cvar_loss", 0))
    if loss_limit is not None and probs is None:
        raise ValueError("CVaR constraint requires joint state probabilities")
    data = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise ValueError("items must be mappings")
        key = _name(item.get("id"), "item.id")
        if key in data:
            raise ValueError("duplicate item id")
        if not isinstance(item.get("eligible"), bool):
            raise ValueError("each item requires explicit boolean eligibility")
        resources = item.get("resources", {})
        if not isinstance(resources, Mapping) or not set(resources) <= set(caps):
            raise ValueError("resource usage must refer to declared capacities")
        use = {k: Decimal(str(_number(resources.get(k, 0), "resource usage", 0)))
               for k in caps}
        requires = item.get("requires", [])
        groups = item.get("exclusive_groups", [])
        for entries, label in ((requires, "requires"), (groups, "exclusive_groups")):
            if not isinstance(entries, list):
                raise ValueError(f"{label} must be a list")
            if any(not isinstance(k, str) or not k.strip() for k in entries) or len(set(entries)) != len(entries):
                raise ValueError(f"{label} must contain unique nonempty names")
        if probs is not None:
            values = item.get("scenario_values")
            if not isinstance(values, Mapping) or set(values) != set(probs):
                raise ValueError("every item needs a value for every joint state")
            if "value" in item:
                raise ValueError("supply scenario_values or value, not both")
            values = {s: _number(values[s], "scenario value") for s in probs}
            value = math.fsum(probs[s]*values[s] for s in probs)
        else:
            if "scenario_values" in item:
                raise ValueError("scenario values require probabilities")
            value = _number(item.get("value"), "item.value")
            values = None
        data[key] = {"id": key, "cost": Decimal(str(_number(item.get("cost"), "item.cost", 0))),
                     "value": value, "scenario_values": values, "resources": use,
                     "requires": set(requires), "groups": set(groups),
                     "eligible": item["eligible"]}
    keys = sorted(data)
    for key, item in data.items():
        if not item["requires"] <= set(keys) or key in item["requires"]:
            raise ValueError("unknown or self prerequisite")

    def visit(key, ancestors, complete):
        if key in ancestors:
            raise ValueError("cyclic project prerequisites")
        if key not in complete:
            for dep in data[key]["requires"]:
                visit(dep, ancestors | {key}, complete)
            complete.add(key)
    complete = set()
    for key in keys:
        visit(key, set(), complete)

    def evaluate(selected):
        chosen = [data[k] for k in selected]
        cost = sum((x["cost"] for x in chosen), Decimal(0))
        use = {r: sum((x["resources"][r] for x in chosen), Decimal(0)) for r in caps}
        reasons = []
        if not all(x["eligible"] for x in chosen):
            reasons.append("ineligible")
        if cost > budget_d:
            reasons.append("budget")
        if any(use[r] > caps[r] for r in caps):
            reasons.append("capacity")
        if any(not x["requires"] <= set(selected) for x in chosen):
            reasons.append("prerequisite")
        groups = [g for x in chosen for g in x["groups"]]
        if len(groups) != len(set(groups)):
            reasons.append("mutual_exclusion")
        values = ({s: math.fsum(x["scenario_values"][s] for x in chosen) for s in probs}
                  if probs is not None else None)
        cvar = _cvar_loss(values, probs, confidence) if probs is not None else None
        if loss_limit is not None and cvar > loss_limit+1e-9:
            reasons.append("cvar")
        value = (math.fsum(probs[s]*values[s] for s in probs) if probs is not None else
                 math.fsum(x["value"] for x in chosen))
        return {"selected": list(selected), "value": value, "cost": float(cost),
                "resources": {k: float(v) for k, v in use.items()},
                "scenario_values": values, "cvar_loss": cvar,
                "feasible": not reasons, "reasons": reasons}

    def ordering(row):
        return (-row["value"], row["cost"], tuple(row["resources"].values()),
                len(row["selected"]), tuple(row["selected"]))
    best, feasible_count, rejected = None, 0, {}
    for mask in range(1 << len(keys)):
        chosen = tuple(keys[i] for i in range(len(keys)) if mask & (1 << i))
        row = evaluate(chosen)
        if row["feasible"]:
            feasible_count += 1
            if best is None or ordering(row) < ordering(best):
                best = row
        else:
            for reason in row["reasons"]:
                rejected[reason] = rejected.get(reason, 0)+1
    # This intentionally simple comparator is not an alternate optimizer.
    greedy_ids = []
    def ratio(key):
        p = data[key]
        return math.inf if p["cost"] == 0 and p["value"] > 0 else (
            p["value"]/float(p["cost"]) if p["cost"] else -math.inf)
    for key in sorted(keys, key=lambda k: (-ratio(k), k)):
        if data[key]["value"] <= 0:
            continue
        attempt = sorted(greedy_ids+[key])
        if evaluate(attempt)["feasible"]:
            greedy_ids = attempt
    greedy = evaluate(greedy_ids)
    return {
        "method": VERSION, "status": STATUS, "optimal": best, "greedy_baseline": greedy,
        "optimal_minus_greedy": best["value"]-greedy["value"],
        "enumerated": 1 << len(keys), "feasible_count": feasible_count,
        "rejection_counts": rejected, "state_probabilities": probs,
        "cvar_confidence": confidence if probs is not None else None,
        "max_cvar_loss": loss_limit, "payoff_unit": payoff_unit, "budget_unit": budget_unit,
        "assumptions": ["Additive project present values on one common horizon and date.",
                        "No unstated synergies, overlap in patients or shared fixed costs.",
                        "Probabilities of joint states supplied, not inferred.",
                        "Resources measured in the corresponding declared capacity units."],
    }


def finite_game(payoffs):
    """Pure Nash and conservative Stackelberg diagnostics of a specified 2-player game.

    payoffs[our_action][competitor_action] = [our_present_value, competitor_value].
    No payoff estimation, causal demand model or equilibrium selection is implied.
    An empty pure equilibrium set says nothing about mixed equilibria.
    """
    if not isinstance(payoffs, Mapping) or not payoffs:
        raise ValueError("nonempty payoff matrix required")
    rows = sorted(_name(k, "row action") for k in payoffs)
    if not isinstance(payoffs[rows[0]], Mapping) or not payoffs[rows[0]]:
        raise ValueError("nonempty column mapping required")
    cols = sorted(_name(k, "column action") for k in payoffs[rows[0]])
    data = {}
    for row in rows:
        if not isinstance(payoffs[row], Mapping) or set(payoffs[row]) != set(cols):
            raise ValueError("rectangular payoff matrix required")
        data[row] = {}
        for col in cols:
            value = payoffs[row][col]
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise ValueError("each cell needs two player payoffs")
            data[row][col] = [_number(v, "payoff") for v in value]
    equilibria = []
    followers = {}
    for row in rows:
        best_follow = max(data[row][c][1] for c in cols)
        response = [c for c in cols if data[row][c][1] == best_follow]
        followers[row] = {
            "best_responses": response,
            "leader_value_under_adverse_tie": min(data[row][c][0] for c in response),
        }
        for col in response:
            if data[row][col][0] == max(data[r][col][0] for r in rows):
                equilibria.append({"our_action": row, "competitor_action": col,
                                   "payoffs": data[row][col]})
    leader_value = max(v["leader_value_under_adverse_tie"] for v in followers.values())
    worst = {row: min(data[row][col][0] for col in cols) for row in rows}
    return {
        "method": VERSION, "status": "specified_game_scenario_not_market_forecast",
        "pure_nash": equilibria,
        "pure_equilibrium_exists": bool(equilibria),
        "stackelberg": {
            "leader_actions": [r for r in rows if followers[r]["leader_value_under_adverse_tie"] == leader_value],
            "leader_value": leader_value, "follower_responses": followers,
            "tie_rule": "competitor selects least favourable best response for leader",
        },
        "maximin": {"actions": [r for r in rows if worst[r] == max(worst.values())],
                    "value": max(worst.values())},
        "limitations": ["Matrix payoffs and information structure must be evidenced or labelled scenarios.",
                        "No inference of real competitor strategies or probabilities.",
                        "No mixed-strategy solver; no pure equilibrium does not imply no equilibrium.",
                        "Bertrand/Cournot demand and cost identification is outside this finite game."],
    }


def reference_experiments(history_fixture):
    """Reproducible public-history diagnostics plus explicitly synthetic arithmetic.

    Historical tests assess the forecasting pipeline on aggregate oncology counts.
    All MC, VOI, portfolio and game numbers below are mathematical examples.
    They must never be attached to a real candidate as observed commercial data.
    """
    if (not isinstance(history_fixture, Mapping)
            or history_fixture.get("schema_version") != "commercial-history-1.0"):
        raise ValueError("unsupported history fixture schema")
    histories = {}
    for series in history_fixture["series"]:
        result = rolling_origin_backtest(
            series["history"], min_train=3, unit=series["unit"],
            observation_kind=series["observation_kind"],
            count_scale=series["count_scale"],
            rounding_resolution=series["rounding_resolution"],
            prior_shape=.5, prior_rate=1e-6, interval_mass=.9)
        result["source_metric"] = {
            k: series[k] for k in ("metric", "territory", "table", "print_page",
                                  "pdf_page_index", "icd10")}
        result["lowest_mae_in_this_sample"] = min(
            result["metrics"], key=lambda k: result["metrics"][k]["mae"])
        histories[series["id"]] = result
    drawset = joint_draws({
        "price": {"distribution":"triangular","low":20,"mode":30,"high":50,"unit":"RUB/unit"},
        "cost": {"distribution":"uniform","low":8,"high":16,"unit":"RUB/unit"},
        "access": {"distribution":"uniform","low":.2,"high":.8,"unit":"fraction"},
    }, n=4000, seed=20261204,
        correlation={"order":["price","cost","access"],
                     "matrix":[[1,.3,-.4],[.3,1,0],[-.4,0,1]]})
    base = [(r["price"]-r["cost"])*1000*r["access"]-10000 for r in drawset["draws"]]
    price_cut = [(r["price"]*.75-r["cost"])*1000*r["access"]-10000
                 for r in drawset["draws"]]
    voi = finite_information_value(
        {"good":.6,"bad":.4},
        {"invest":{"good":100,"bad":-80},"stop":{"good":0,"bad":0}},
        {"positive":{"good":.8,"bad":.2},"negative":{"good":.2,"bad":.8}},
        information_cost=10, payoff_unit="synthetic value units")
    items = [
        {"id":"A","cost":6,"value":12,"eligible":True},
        {"id":"B","cost":5,"value":9.5,"eligible":True},
        {"id":"C","cost":5,"value":9.5,"eligible":True},
    ]
    portfolio = exact_portfolio(items,10, payoff_unit="synthetic value units",
                                budget_unit="synthetic budget units")
    game = finite_game({"high":{"high":[4,4],"low":[1,5]},
                        "low":{"high":[5,1],"low":[2,2]}})
    def terminal(month, flow):
        return {"type":"terminal", "month":month, "cashflow":flow}
    immediate_tree = {
        "type":"chance", "month":0, "cashflow":-40,
        "branches":[{"state":"good","probability":.5,"node":terminal(12,120)},
                    {"state":"bad","probability":.5,"node":terminal(12,0)}]}
    delayed_chance = {
        "type":"chance", "month":12, "cashflow":0,
        "observed_before_decision":True,
        "information_basis":"synthetic study reveals technical state after 12 months",
        "branches":[]}
    for state, payoff in (("good",120),("bad",0)):
        choice = {"type":"decision", "month":12, "cashflow":0, "options":{
            "stop":terminal(12,0),
            "invest":{"type":"decision","month":12,"cashflow":-40,
                      "options":{"proceed":terminal(24,payoff)}}}}
        delayed_chance["branches"].append({"state":state,"probability":.5,"node":choice})
    delayed_tree = {"type":"decision","month":0,"cashflow":-5,
                    "options":{"study":delayed_chance}}
    immediate = real_option_tree(immediate_tree,.1,payoff_unit="synthetic value units")
    delayed = real_option_tree(delayed_tree,.1,payoff_unit="synthetic value units")
    option_experiment = {"immediate_commitment":immediate,
                         "research_then_decide":delayed,
                         "difference_including_fee_and_one_year_delay":delayed["value"]-immediate["value"]}
    return {
        "method": VERSION,
        "public_history": {"source": history_fixture["source"],
                           "fixture_sha256": _receipt(history_fixture),
                           "vintage_status": history_fixture["vintage_status"],
                           "exclusions": history_fixture["exclusions"],
                           "series": histories},
        "synthetic_only": {
            "status":"mathematical_examples_not_drug_evidence",
            "mc": {
                "inputs": {k:v for k,v in drawset.items() if k != "draws"},
                "formula":"one_period_net_benefit=(price-cost)*1000*access-10000",
                "unit":"synthetic RUB", "baseline":summarize_samples(base),
                "price_minus_25_percent":summarize_samples(price_cut),
                "paired_difference":summarize_samples([b-a for a,b in zip(base,price_cut)]),
            },
            "information_value":voi, "real_options":option_experiment,
            "portfolio":portfolio, "competition_game":game,
        },
        "deployment_decision": "not_validated_for_candidate_sales_or_investment",
    }


def _main():
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", required=True, help="Public history JSON fixture")
    parser.add_argument("--output", required=True, help="New experiment JSON path")
    args = parser.parse_args()
    fixture = json.loads(Path(args.history).read_text(encoding="utf-8"))
    report = reference_experiments(fixture)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
                           + "\n", encoding="utf-8")
    print(json.dumps({"output":str(destination), "report_sha256":_receipt(report),
                      "status":report["deployment_decision"]}, ensure_ascii=False))


if __name__ == "__main__":
    _main()
