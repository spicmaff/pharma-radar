"""Bounded read-only projection of saved research tasks.

The caller supplies current-card binding and clinical validation after its
query/source-right/archive guards. This module imports no project code and
performs no I/O, scientific calculation, model invocation or repair.
A projected task is a saved work item, not independently verified evidence.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
import re

SCHEMA = "dossier-next-steps/1"
SOURCE_SCHEMA = "unified-decision/1"
MAX_ITEMS = 12
PREVIEW_ITEMS = 3
MAX_INSPECTED = 128
PRIORITIES = {"blocking_condition", "unresolved_evidence"}
BINDING_KEYS = {"asset", "as_of", "scope_sha256"}
LIMITS = {
    "id": 192, "domain": 64, "missing_input": 128, "owner": 120,
    "question": 600, "action": 600,
    "acceptance": (6, 400), "target_sources": (8, 200),
    "requested_markets": (8, 8),
}


def _result(status="unavailable", reason=None):
    return {
        "schema": SCHEMA, "status": status, "reason": reason,
        "total_recorded": None, "inspected_count": 0, "projected_count": 0,
        "items": [], "truncated": False, "omitted_count": None,
        "withheld": [], "preview_limit": PREVIEW_ITEMS,
        "limitations": [
            "Сохранённые исследовательские задачи; их источники и приоритет отдельно не проверялись.",
            "Порядок и priority_basis сохранены; научная определённость и денежная ценность не вычислялись.",
        ],
        "automatic_external_action": False,
    }


def _binding_valid(value):
    if not isinstance(value, dict) or set(value) != BINDING_KEYS:
        return False
    asset, cutoff, scope = (value.get(k) for k in ("asset", "as_of", "scope_sha256"))
    if not isinstance(asset, str) or not asset or len(asset) > 512:
        return False
    try:
        asset.encode("utf-8")
    except UnicodeEncodeError:
        return False
    if not isinstance(cutoff, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", cutoff):
        return False
    if not isinstance(scope, str) or not re.fullmatch(r"[a-f0-9]{64}", scope):
        return False
    try:
        date.fromisoformat(cutoff)
    except ValueError:
        return False
    return True


def _text(value, limit, *, identifier=False):
    if value is None:
        return None, False, None
    if not isinstance(value, str):
        return None, False, "invalid_field_type"
    if identifier and len(value) > limit:
        return None, False, "identifier_limit"
    clipped = len(value) > limit
    text = value[:limit].strip()
    if clipped:
        text += "…"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return None, False, "invalid_unicode"
    return text or None, clipped, None


def _texts(value, count_limit, text_limit, *, allow_string=False):
    if value is None:
        return [], False, None
    if allow_string and isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return [], False, "invalid_list_type"
    truncated = len(value) > count_limit
    result = []
    for item in value[:count_limit]:
        if not isinstance(item, str):
            return [], False, "invalid_list_item"
        text, clipped, error = _text(item, text_limit)
        if error:
            return [], False, error
        truncated = truncated or clipped
        if text:
            result.append(text)
    return result, truncated, None


def _project_task(task, index, binding):
    if not isinstance(task, dict):
        return None, "task_not_object"
    if task.get("candidate_id") != binding["asset"]:
        return None, "candidate_mismatch"
    if task.get("as_of") != binding["as_of"]:
        return None, "as_of_mismatch"
    if task.get("automatic_external_action") is not False:
        return None, "automatic_action_not_disabled"
    priority = task.get("priority_basis")
    if priority is not None and (not isinstance(priority, str) or priority not in PRIORITIES):
        return None, "invalid_priority_basis"
    result, clipped_fields, missing_fields = {}, [], []
    for field in ("id", "domain", "question", "action", "missing_input", "owner"):
        text, clipped, error = _text(task.get(field), LIMITS[field],
                                     identifier=field in {"id", "domain", "missing_input"})
        if error:
            return None, field + ":" + error
        if field in {"action", "owner"} and field not in task:
            continue
        result[field] = text
        if clipped:
            clipped_fields.append(field)
        if text is None and field not in {"action", "owner"}:
            missing_fields.append(field)
    if not result.get("id"):
        return None, "task_id_missing"
    if not result.get("question") and not result.get("action"):
        return None, "task_question_missing"
    for field in ("acceptance", "target_sources", "requested_markets"):
        if field == "requested_markets" and field not in task:
            continue
        values, clipped, error = _texts(
            task.get(field), *LIMITS[field], allow_string=field == "acceptance")
        if error:
            return None, field + ":" + error
        result[field] = values
        if clipped:
            clipped_fields.append(field)
        if not values:
            missing_fields.append(field)
    result["priority_basis"] = priority
    if priority is None:
        missing_fields.append("priority_basis")
    result["source"] = {
        "kind": "saved_research_task",
        "path": "unified_decision.research_tasks",
        "index": index,
    }
    result["binding"] = dict(binding)
    result["automatic_external_action"] = False
    result["missing_fields"] = missing_fields
    result["truncated_fields"] = clipped_fields
    body = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    result["provenance"] = {
        "kind": "saved_task_projection",
        "projection_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "independent_task_verification": False,
    }
    return result, None


def build_next_steps(card, *, binding=None, clinical_status=None, max_items=MAX_ITEMS):
    """Project saved tasks up to the caller's bounded limit; never execute them.

    Missing caller verifications fail closed. clinical_status must come from
    the existing current-card validator, not a saved valid flag.
    Source-right/query/archive guards remain the caller's responsibility.
    """
    if type(max_items) is not int or not 1 <= max_items <= MAX_INSPECTED:
        raise ValueError("max_items must be an integer from 1 to 128")
    result = _result()
    if not isinstance(card, dict):
        result["reason"] = "card_not_object"
        return result
    if isinstance(clinical_status, dict) and clinical_status.get("present") is True and clinical_status.get("valid") is not True:
        result.update(status="needs_rebuild", reason="clinical_context_invalid")
        result["message"] = "Нужна явная пересборка клинического контекста по исходным данным; сохранённые задачи не показаны."
        return result
    if not isinstance(clinical_status, dict) or clinical_status.get("valid") is not True or clinical_status.get("present") is not True:
        result["reason"] = "current_clinical_verification_unavailable"
        return result
    if not _binding_valid(binding):
        result["reason"] = "current_binding_unavailable"
        return result
    if card.get("key") != binding["asset"]:
        result["reason"] = "card_asset_mismatch"
        return result
    unified = card.get("unified_decision")
    if not isinstance(unified, dict) or unified.get("schema") != SOURCE_SCHEMA:
        result["reason"] = "saved_decision_unavailable"
        return result
    if unified.get("binding") != binding:
        result["reason"] = "decision_binding_mismatch"
        return result
    tasks = unified.get("research_tasks")
    if not isinstance(tasks, list):
        result["reason"] = "saved_tasks_not_list"
        return result
    result["total_recorded"] = len(tasks)
    result["inspected_count"] = min(len(tasks), MAX_INSPECTED)
    candidates, id_indices = [], {}
    for index, task in enumerate(tasks[:MAX_INSPECTED]):
        item, error = _project_task(task, index, binding)
        if error:
            result["withheld"].append({"source_index": index, "reason": error})
            continue
        candidates.append(item)
        id_indices.setdefault(item["id"], []).append(index)
    duplicated = {key for key, indices in id_indices.items() if len(indices) > 1}
    eligible = []
    for item in candidates:
        if item["id"] in duplicated:
            result["withheld"].append({
                "source_index": item["source"]["index"], "reason": "duplicate_task_id"})
        else:
            eligible.append(item)
    result["withheld"].sort(key=lambda row: row["source_index"])
    result["items"] = eligible[:max_items]
    result["projected_count"] = len(result["items"])
    result["omitted_count"] = len(tasks) - len(result["items"])
    result["truncated"] = (
        len(tasks) > MAX_INSPECTED or len(eligible) > max_items
        or any(item["truncated_fields"] for item in result["items"])
    )
    if result["truncated"]:
        result["limitations"].append("Объём ограничен; показан ограниченный набор задач или фрагментов полей.")
    if len(tasks) > MAX_INSPECTED:
        result["limitations"].append("Задачи за пределом inspected_count не проверены, включая возможные повторные идентификаторы.")
    if result["withheld"]:
        result["limitations"].append("Некоторые задачи удержаны: см. source_index и reason в withheld.")
    result["status"] = (
        "empty" if not tasks else
        "unavailable" if not result["items"] else
        "partial" if result["truncated"] or result["withheld"] else "available"
    )
    result["reason"] = "no_admissible_saved_tasks" if tasks and not result["items"] else None
    return result
