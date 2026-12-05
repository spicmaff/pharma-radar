"""Compact read-only information projection over an already validated result view.

The caller must validate radar.result-view/1 and perform its delivery/source guards.
This module reads no files, calls no tools and executes no scientific method.
Counts describe saved records. Reading order is not a quality or benefit ranking.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import json
import math

SCHEMA = "radar.dossier-information/1"
INPUT_SCHEMA = "radar.result-view/1"
from result_dossier_contract import MAX_VIEW_NODES as MAX_NODES
MAX_DEPTH = 48
MAX_RESULTS = 10_000
MAX_KEY_BYTES = 16_000
MAX_GAPS = 8
MAX_STEPS = 6
MAX_EXECUTION_ITEMS = 8
KIND_LABELS = {
    "observed": "Данные источника",
    "derived": "Детерминированный расчёт",
    "scenario": "Условный сценарий",
    "forecast": "Модельная оценка",
    "llm_assessment": "Текстовая оценка LLM",
}
CLINICAL_EFFECTS = frozenset({
    "reported_contrast", "published_endpoint", "saved_difference_pp",
    "risk_difference", "risk_ratio", "odds_ratio", "hazard_ratio",
    "mean_difference", "rmst_difference", "rate_ratio", "rr", "or", "hr",
    "survival_probability", "landmark_difference",
})
CLINICAL_RISKS = frozenset({
    "single_group_proportion", "saved_single_group_percent", "proportion",
    "exact_proportion", "affected_participants", "source_event_count",
})
ADMIN_METRICS = frozenset({
    "enrollment", "record_count", "result_count", "study_count", "source_count",
    "report_count", "report_rows", "records", "rows", "n", "sample_size",
})


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _guard_json(value):
    """Bound even accidental unvalidated/cyclic caller input; never coerce numbers."""
    active, nodes = set(), 0

    def visit(item, depth):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError("Information input exceeds its structure limit")
        if item is None or type(item) in (str, bool, int, float):
            if type(item) is str and len(item) > 250_000:
                raise ValueError("Information input string is too long")
            if type(item) is int and item.bit_length() > 1024:
                raise ValueError("Information input integer is too large")
            if type(item) is float and not math.isfinite(item):
                raise ValueError("Non-finite values cannot be information results")
            return
        if type(item) not in (dict, list):
            raise ValueError("Information input must contain plain JSON values")
        if id(item) in active:
            raise ValueError("Cyclic information input")
        active.add(id(item))
        if type(item) is dict:
            for key, child in item.items():
                if type(key) is not str or key in ("__proto__", "prototype", "constructor"):
                    raise ValueError("Invalid information object key")
                visit(key, depth + 1)
                visit(child, depth + 1)
        else:
            for child in item:
                visit(child, depth + 1)
        active.remove(id(item))

    visit(value, 0)


def _object(value):
    return value if type(value) is dict else {}


def _rows(value):
    return [row for row in value if type(row) is dict] if type(value) is list else []


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _compact(value, depth=0):
    """Short text/receipt previews carry explicit truncation; source rows stay intact."""
    if type(value) is str:
        return (value[:1000] + "…", True) if len(value) > 1000 else (value, False)
    if type(value) not in (dict, list):
        return value, False
    if depth >= 6:
        return None, True
    pairs = list(value.items()) if type(value) is dict else list(enumerate(value))
    clipped = len(pairs) > 12
    out = {} if type(value) is dict else []
    for key, child in pairs[:12]:
        projected, truncated = _compact(child, depth + 1)
        clipped |= truncated
        if type(out) is dict:
            out[key] = projected
        else:
            out.append(projected)
    return out, clipped


def _fields(row, names):
    out, truncated = {}, []
    for key in names:
        if key in row:
            out[key], clipped = _compact(row[key])
            if clipped:
                truncated.append(key)
    if truncated:
        recorded = out.get("truncated_fields") if type(out.get("truncated_fields")) is list else []
        out["truncated_fields"] = list(dict.fromkeys([v for v in recorded if type(v) is str] + truncated))
    return out


def _validate_input(view):
    _guard_json(view)
    if (type(view) is not dict or view.get("schema_version") != INPUT_SCHEMA
            or _object(view.get("metadata")).get("read_only") is not True):
        raise ValueError("An already validated read-only radar.result-view/1 is required")
    if type(view.get("results")) is not list or len(view["results"]) > MAX_RESULTS:
        raise ValueError("Result rows are missing or exceed the information bound")
    source_ids = [r.get("id") for r in _rows(view.get("source_inventory"))]
    if any(type(x) is not str for x in source_ids) or len(source_ids) != len(set(source_ids)):
        raise ValueError("Source references must have unique string IDs")
    allowed_sources, seen = set(source_ids), set()
    for row in view["results"]:
        if type(row) is not dict or type(row.get("id")) is not str or row["id"] in seen:
            raise ValueError("Results must have unique string IDs")
        seen.add(row["id"])
        if row.get("kind") not in KIND_LABELS or type(row.get("scope")) is not dict:
            raise ValueError("Result kind and preserved scope are required")
        eligibility = _object(row.get("eligibility"))
        if eligibility.get("decision_eligible") is not False or eligibility.get("status") != "context_only":
            raise ValueError("Information projection cannot grant decision eligibility")
        refs = row.get("provenance")
        if not refs or type(refs) is not list or any(
                type(r) is not dict or r.get("source_id") not in allowed_sources for r in refs):
            raise ValueError("Result provenance must resolve within the view")
        if row.get("value") is not None and type(row["value"]) not in (str, bool, int, float):
            raise ValueError("Result value must be scalar or null")


def _reading_priority(row):
    """Explicit metric names, then explicitly scoped outcomes; never effect magnitude."""
    metric, kind = str(row.get("metric", "")).lower(), row["kind"]
    if kind in ("observed", "derived"):
        if metric in CLINICAL_EFFECTS:
            return 0
        if metric in CLINICAL_RISKS:
            return 1
        if metric not in ADMIN_METRICS and row["scope"].get("outcome") not in (None, "", []):
            return 2
    if kind in ("scenario", "forecast"):
        return 3
    return 6 if metric in ADMIN_METRICS else 4


def _explicit_harm(row):
    """Recognize only recorded harm endpoints for a display slot, not a safety verdict."""
    names = {
        "participants_with_serious_adverse_events", "serious_adverse_events",
        "serious adverse events", "participants with serious adverse events",
        "adverse events", "grade 3 or higher adverse events", "тяжёлые нежелательные явления",
        "тяжелые нежелательные явления",
    }
    attributes = _object(row.get("attributes"))
    return row.get("kind") in ("observed", "derived") and any(
        type(value) is str and value.strip().casefold() in names
        for value in (row["scope"].get("outcome"), attributes.get("event_definition")))


def _key_result(row, index):
    names = ("title", "metric", "kind", "value", "unit", "scope", "uncertainty",
             "method", "provenance", "limitations", "missing", "eligibility", "execution_evidence", "validation", "origin")
    result = {k: deepcopy(row.get(k)) for k in names}
    result.update(result_id=row["id"], kind_label=KIND_LABELS[row["kind"]],
                  source_path="/results/" + str(index), validation_status=_object(row.get("validation")).get("status"),
                  eligibility_status=_object(row.get("eligibility")).get("status"))
    attrs = _object(row.get("attributes"))
    result["context"] = {key: deepcopy(attrs[key]) for key in (
        "numerator", "denominator", "group_label", "population_basis", "event_definition",
        "arm", "category", "stratum", "analysis_set", "estimand", "time_origin",
        "intercurrent_strategy", "candidate_arm", "other_arm", "groups",
        "candidate_group_id", "other_group_id",
        "input_scope_binding", "input_scopes", "input_count_units", "input_claim_ids", "orientation", "source_flags",
        "benefit_established", "number_needed_authorized", "recorded_status") if key in attrs}
    # Never clip population, intervals, missing reasons or limitations around a number.
    return result if len(_canonical(result).encode("utf-8")) <= MAX_KEY_BYTES else None


def _key_results(rows, maximum):
    numerical = [(i, row) for i, row in enumerate(rows) if type(row.get("value")) in (int, float)]
    ordered = sorted(numerical, key=lambda pair: (_reading_priority(pair[1]), pair[0]))
    # Keep one explicitly named harm/risk record visible among multiple effects.
    featured = []
    if maximum >= 2:
        effect = next((pair for pair in ordered if _reading_priority(pair[1]) == 0), None)
        harm = next((pair for pair in ordered if _explicit_harm(pair[1])), None)
        risk = harm or next((pair for pair in ordered if _reading_priority(pair[1]) == 1), None)
        for first in (effect, risk):
            if first is not None and first not in featured:
                featured.append(first)
    featured_indices = {pair[0] for pair in featured}
    ordered = featured + [pair for pair in ordered if pair[0] not in featured_indices]
    chosen, deferred, groups, oversized = [], [], set(), []
    for index, row in ordered:
        if len(chosen) >= maximum:
            break
        item = _key_result(row, index)
        if item is None:
            oversized.append(row["id"])
            continue
        key = _canonical([row["scope"], row.get("metric"), row.get("unit")])
        if key in groups:
            deferred.append(item)
        else:
            groups.add(key)
            chosen.append(item)
    # This is display diversity only. No result rows or source groups are merged.
    chosen.extend(deferred[:maximum - len(chosen)])
    return chosen, oversized, len(numerical)


def _execution(view):
    execution = _object(view.get("execution"))
    saved = _object(execution.get("saved_summary"))
    valid = saved.get("schema") == "execution-summary/1"
    all_items = _rows(saved.get("items")) if valid else []
    raw_counts = _object(saved.get("counts")) if valid else {}
    counts = {key: _count(raw_counts.get(key)) for key in ("required", "completed", "open")}
    counts["known"] = raw_counts.get("known") if type(raw_counts.get("known")) is bool else False
    counts["by_status"] = {k: _count(v) for k, v in _object(raw_counts.get("by_status")).items()}
    item_fields = ("id", "kind", "label", "status", "status_label", "required", "reason",
                   "method_id", "tool", "source_path", "provenance", "invocation",
                   "input_sha256", "result_sha256", "receipt_check")
    # Open required calculations first, preserving original order within each group.
    ordered = sorted(enumerate(all_items), key=lambda pair: (
        0 if pair[1].get("kind") == "calculation" and pair[1].get("required") is True
             and pair[1].get("status") not in ("completed", "completed_conditional") else
        1 if pair[1].get("kind") == "calculation" else 2, pair[0]))
    models = [r for r in all_items if r.get("kind") == "model_review"]
    native, model = _object(execution.get("native")), _object(execution.get("model"))
    summary, clipped = _compact(saved.get("summary")) if valid else (
        "Достаточной сохранённой сводки выполнения нет; участие методов и модели не установлено.", False)
    out = dict(
        status=saved.get("state") or "unknown" if valid else "unknown",
        summary=summary, summary_truncated=clipped, counts=counts,
        items=[_fields(row, item_fields) for _, row in ordered[:MAX_EXECUTION_ITEMS]],
        items_total=len(all_items) if valid else None,
        items_truncated=valid and len(all_items) > MAX_EXECUTION_ITEMS,
        model_status="records_present" if models else model.get("status") or "unknown",
        model_records=[_fields(row, item_fields) for row in models[:MAX_STEPS]],
        model_records_total=len(models) if valid else None,
        native_status=native.get("status") or "unknown",
        native=_fields(native, ("schema", "status", "mode", "model_calls", "stop_reason", "reason", "error")),
        provenance=saved.get("provenance") if valid else None,
        counts_meaning="Сохранённые обязательные расчёты; вызовы и ответы модели в этот знаменатель не добавляются.",
        limitations=[
            "Отсутствие результата в разделе не доказывает, что модель или инструмент не вызывались.",
            "Каталог методов и успешный вызов не подтверждают применимость, качество прогноза или клинический эффект.",
            "Текущие и повторно использованные действия различаются исходными статусами; независимое повторение не выполнялось.",
        ],
    )
    return out


def _gaps(view, key_results):
    candidates = []
    for row in _rows(view.get("missing")):
        candidates.append(dict(row, result_id=None))
    by_id = {row["id"]: row for row in view["results"]}
    ordered_ids = [row["result_id"] for row in key_results]
    ordered_ids += [row["id"] for row in view["results"] if row["id"] not in ordered_ids]
    for ident in ordered_ids:
        candidates.extend(dict(row, result_id=ident) for row in _rows(by_id[ident].get("missing")))
    seen, selected, total = set(), [], 0
    for row in candidates:
        signature = _canonical([row.get("field"), row.get("reason"), row.get("result_id")])
        if signature in seen:
            continue
        seen.add(signature)
        total += 1
        if len(selected) < MAX_GAPS:
            selected.append(_fields(row, ("field", "reason", "reason_codes", "result_id")))
    return selected, total


def _next_steps(view):
    block = _object(view.get("next_steps"))
    rows = _rows(block.get("items")) if block else _rows(view.get("next_steps"))
    names = ("id", "domain", "question", "action", "missing_input", "acceptance", "target_sources",
             "priority_basis", "status", "reason", "required", "owner", "requested_markets",
             "source_path", "source_index", "source", "binding", "provenance",
             "automatic_external_action", "missing_fields", "truncated_fields")
    return ([_fields(row, names) for row in rows[:MAX_STEPS]],
            dict(status=block.get("status") or ("recorded" if rows else "unknown"),
                 total_recorded=_count(block.get("total_recorded")),
                 input_items=len(rows), truncated=bool(block.get("truncated")) or len(rows) > MAX_STEPS,
                 limitations=_compact(block.get("limitations") or [])[0],
                 withheld=_compact(block.get("withheld"))[0]))


def _coverage(view):
    block = _object(view.get("search_coverage"))
    status = block.get("status") or "unknown"
    present = bool(block) and status != "not_recorded"
    source_rows = len(_rows(block.get("sources"))) if type(block.get("sources")) is list else None
    lane_rows = len(_rows(block.get("lanes"))) if type(block.get("lanes")) is list else None
    summary = block.get("summary")
    if summary is None and status == "recorded":
        summary = ("Охват исходного запроса до отбора кандидата. Сохранённое состояние: "
                   + str(block.get("recorded_status") or "не установлено") + ".")
    return dict(present=present, schema=block.get("schema"), status=status,
                scope=_compact(block.get("scope"))[0], summary=_compact(summary)[0],
                source_count=_count(block.get("source_count")),
                source_record_rows=source_rows, lane_rows=lane_rows,
                truncated=bool(_object(block.get("projection")).get("truncated")),
                interpretation="Строки покрытия источников и поисковые каналы; не число интегрированных баз, доля мировых данных или независимые исследования.",
                source_path="/search_coverage")


def build_information(view, *, max_results=6):
    """Summarize an admitted presentation snapshot; never inspect a raw dossier.

    The caller owns validation/delivery/rights. This function preserves saved
    epistemic kinds and context-only eligibility; it does not create admission.
    Result references are exact IDs into view.results, at most six numerical rows.
    """
    if type(max_results) is not int or not 0 <= max_results <= 6:
        raise ValueError("max_results must be an integer from 0 to 6")
    _validate_input(view)
    rows = view["results"]
    selected, oversized, numeric_count = _key_results(rows, max_results)
    kinds = {}
    for kind, label in KIND_LABELS.items():
        group = [r for r in rows if r["kind"] == kind]
        kinds[kind] = dict(label=label, rows=len(group),
                           available_values=sum(r.get("value") is not None for r in group),
                           numeric_values=sum(type(r.get("value")) in (int, float) for r in group),
                           missing_values=sum(r.get("value") is None for r in group))
    gaps, gap_count = _gaps(view, selected)
    next_steps, step_meta = _next_steps(view)
    context = _fields(view, ("candidate", "scope", "view_type"))
    context["run_id"] = _object(view.get("execution")).get("run_id")
    return dict(
        schema=SCHEMA, read_only=True, recalculated=False,
        scientific_validation=False, decision_eligibility_changed=False,
        context=context, research_task=_fields(_object(view.get("research_task_status")),
            ("question", "status", "scientifically_complete", "required", "open")),
        overview=dict(result_rows=len(rows), available_values=sum(r.get("value") is not None for r in rows),
                      missing_values=sum(r.get("value") is None for r in rows), by_kind=kinds,
                      numeric_values=numeric_count, uncertainty_rows=sum(type(r.get("uncertainty")) is dict for r in rows),
                      source_records=len(_rows(view.get("source_inventory"))),
                      scope_groups=len({_canonical(r["scope"]) for r in rows}),
                      count_meaning="Сохранённые записи и различные точные области; не независимые исследования и не оценка качества."),
        key_results_label="Показатели для чтения", key_results=selected,
        execution=_execution(view), gaps=gaps, gaps_total=gap_count, gaps_truncated=gap_count > len(gaps),
        next_steps=next_steps, next_steps_meta=step_meta, coverage=_coverage(view),
        limitations=[
            "Порядок чтения отдаёт приоритет явно названным исходам, сравнениям и безопасности; величина, знак и значимость эффекта не ранжируются.",
            "Данные источника включают сообщённые оценки; это не автоматическое подтверждение их достоверности.",
            "Популяции, временные точки, единицы, интервалы и виды результатов не объединяются.",
            "Условия применения метода должны быть проверены исходным процессом; наличие числа и запись в каталоге не закрывают пробел.",
        ],
        limits=dict(max_key_results=max_results, max_gaps=MAX_GAPS, max_next_steps=MAX_STEPS,
                    max_execution_items=MAX_EXECUTION_ITEMS, oversized_result_refs=oversized[:6],
                    oversized_result_refs_count=len(oversized),
                    result_context_truncated=False,
                    selection_scope="Reading-order preview only; full saved rows remain available by result_id"),
    )
