"""Read-only projection of saved controller records for a dossier.

This module performs no inference, acquisition, scientific calculation or write.
It does not accept a precomputed ``execution_summary`` field as evidence.  A
consistent saved receipt is labelled as such, never as independent replay or
scientific validation.  The caller remains responsible for dossier integrity.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from html import escape
import hashlib
import ipaddress
import json
import re
from urllib.parse import parse_qsl, urlsplit

SCHEMA = "execution-summary/1"
LABELS = {
    "completed_conditional": "Условный расчёт выполнен",
    "completed": "Этап выполнен",
    "review_completed": "Проверка моделью выполнена",
    "reply_received": "Ответ модели сохранён",
    "no_result": "Результат не получен",
    "reused": "Использован сохранённый результат",
    "missing_inputs": "Не хватает входных данных",
    "unavailable": "Компонент недоступен",
    "budget_limited": "Достигнут лимит",
    "cancelled": "Остановлено",
    "not_executed": "Не выполнено",
    "not_required": "Не требуется в этом режиме",
    "not_selected": "Не назначено",
    "invalid_receipt": "Запись выполнения не согласована",
    "abstained": "Условия расчёта не выполнены",
    "partial": "Выполнено частично",
    "synthetic": "Учебный пример",
    "unknown": "Нет сведений о выполнении",
}
METHOD_LABELS = {"COM-01": "Динамика годовых продаж", "COM-04": "Первая точка окупаемости"}
STEP_LABELS = {
    "quantitative_analysis": "Расчёт показателей", "focused_literature": "Поиск публикаций по кандидату",
    "registry_archive": "Сохранённая версия реестра", "regulatory_label": "Маркировка FDA",
    "eu_registry": "Европейский реестр", "local_planner": "Выбор следующей проверки",
}
ERROR_REASONS = {
    "model_busy": "Локальная модель была занята; ответ не получен.",
    "gpu_probe_failed": "Доступность вычислительного ресурса не удалось установить.",
    "model_unavailable": "Локальная модель или её среда выполнения были недоступны.",
    "backend_unavailable": "Для этого запуска не настроена локальная модель.",
    "model_timeout": "Вызов модели не завершился в отведённое время.",
    "bounded_budget": "Оставшегося бюджета запуска не хватило для полного запроса.",
    "instruction_budget": "Полный запрос с обязательными инструкциями не поместился в лимит.",
}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _text(value, limit=1200):
    return value[:limit] if isinstance(value, str) else ""


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        return None
    return value


def _digest(value):
    try:
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                         separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    except (ValueError, TypeError, RecursionError):
        return None


def _public_url(value):
    if not isinstance(value, str) or len(value) > 4000 or any(ord(c) < 33 for c in value):
        return None
    try:
        u = urlsplit(value)
        host = u.hostname or ""
        if (u.scheme != "https" or not host or u.username or u.password or
                host.lower() == "localhost" or host.lower().endswith((".localhost", ".local"))):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            pass
        if any(re.search(r"token|secret|auth|api.?key|password|signature", k, re.I)
               for k, _ in parse_qsl(u.query)):
            return None
        return value
    except (ValueError, TypeError):
        return None


def _links(*values):
    out, seen = [], set()
    for value in values:
        for source in _rows(value):
            url = _public_url(source.get("url") or source.get("source_url"))
            if url and url not in seen:
                seen.add(url)
                out.append({"url": url, "label": _text(source.get("locator") or source.get("title"), 240) or "Источник"})
    return out[:8]


def _item(ident, kind, label, status, path, *, required=None, reason="", provenance="recorded_controller_event", **extra):
    return dict(id=ident, kind=kind, label=label, status=status,
                status_label=LABELS[status], required=required, reason=reason,
                provenance=provenance, source_path=path, links=[], **extra)


def _lab_binding(card):
    scope = _dict(card.get("research_scope"))
    cutoff = _dict(card.get("evidence")).get("as_of") or _dict(scope.get("query")).get("end") or _dict(card.get("economics")).get("as_of")
    if not card.get("key") or not cutoff:
        return None
    return dict(asset=card["key"], as_of=cutoff, scope_sha256=_digest({
        "name": card.get("name"), "research_scope": scope, "conditions": card.get("conditions"),
        "ncts": card.get("ncts"), "focus": _dict(card.get("evidence")).get("focus"), "roles": card.get("roles")}))


def _ordinary_audit(card):
    integration = _dict(card.get("integration_research"))
    return (integration.get("orchestra_execution_mode") == "FAST" and integration.get("route") ==
            "deterministic_audit_and_scoped_memory_with_optional_compact_local_critic")


def _lab_consistent(runtime, audit, task, row):
    """Check linkage/checksums only. Do not execute a scientific tool on read."""
    raw = _dict(row.get("result"))
    if not _sha(task.get("payload_sha256")):
        return False
    if task.get("kind") == "packet":
        payload = dict(schema="lab-bound-request/1", binding=row.get("binding"), method_id=row.get("method_id"),
                       inputs=row.get("inputs"), basis=row.get("input_basis"))
        if (task.get("payload_sha256") != _digest(payload) or
                row.get("provenance") != {"kind": "explicit_assumptions", "packet_sha256": _digest(payload)}):
            return False
    elif task.get("kind") == "automatic":
        payload = dict(inputs=row.get("inputs"), basis=row.get("input_basis"), provenance=row.get("provenance"))
        if task.get("payload_sha256") != _digest(payload):
            return False
    else:
        return False
    return bool(row and row.get("schema") == "lab-capabilities/1" and row.get("invoked") is True
                and row.get("obligation_id") == task.get("id")
                and row.get("method_id") == task.get("method_id")
                and row.get("binding") == audit.get("binding") == runtime.get("binding")
                and isinstance(row.get("binding"), dict)
                and row.get("methods_sha256") == runtime.get("methods_sha256")
                and _sha(row.get("methods_sha256"))
                and _sha(row.get("input_sha256")) and _sha(row.get("result_sha256"))
                and _sha(row.get("input_sha256")) == _digest(row.get("inputs"))
                and _sha(row.get("result_sha256")) == _digest(raw)
                and raw.get("id") == task.get("method_id")
                and raw.get("status") == row.get("status")
                and row.get("status") in {"calculated", "documentary", "abstained"}
                and row.get("implementation_allowed") is False
                and row.get("strategy_scores_changed") is False)


def _lab_items(card):
    runtime = _dict(card.get("lab_runtime"))
    audit = _dict(runtime.get("obligations"))
    known = (runtime.get("schema") == "lab-capabilities/1" and
             audit.get("schema") == "lab-obligations/1" and isinstance(audit.get("tasks"), list))
    if not known:
        return [], False, 0
    tasks = _rows(audit["tasks"])
    expected_binding = _lab_binding(card)
    binding_ok = bool(expected_binding and runtime.get("binding") == audit.get("binding") == expected_binding)
    executions = _rows(runtime.get("executions"))
    ids = Counter(_text(t.get("id")) for t in tasks)
    rows_by_id = {}
    for row in executions:
        rows_by_id.setdefault(_text(row.get("obligation_id")), []).append(row)
    items = []
    for index, task in enumerate(tasks):
        key, ident = _text(task.get("method_id"), 80), _text(task.get("id"), 100)
        rows = rows_by_id.get(ident, [])
        row = rows[0] if len(rows) == 1 else {}
        original = task.get("status")
        status = {"executed_conditional": "completed_conditional", "needs_inputs": "missing_inputs",
                  "not_executed": "not_executed", "blocked": "not_executed", "abstained": "abstained",
                  "invalid_receipt": "invalid_receipt", "inapplicable": "not_required"}.get(original, "unknown")
        reason = _text(task.get("reason"))
        if original in {"executed_conditional", "abstained"}:
            if not _lab_consistent(runtime, audit, task, row) or len(rows) != 1:
                status, reason = "invalid_receipt", "Отсутствует согласованная запись выполнения этого расчёта."
            elif _dict(row.get("result")).get("input_basis") == "synthetic_fixture":
                status, reason = "synthetic", "Учебный пример не закрывает задачу по данным досье."
            elif original == "executed_conditional" and (row.get("status") == "abstained" or
                                                          task.get("result_sha256") != row.get("result_sha256")):
                status, reason = "invalid_receipt", "Статус задачи не совпадает с сохранённым результатом."
        if not ident or ids[ident] != 1 or audit.get("integrity_errors") or not binding_ok:
            status, reason = "invalid_receipt", "Журнал обязательных расчётов содержит несогласованные записи."
        if status == "not_required" and not reason:
            status, reason = "unknown", "Для исключения метода не сохранено основание."
        if status == "missing_inputs":
            reason = {"COM-01": "Нет полного набора сопоставимых годовых продаж за последовательные периоды.",
                      "COM-04": "Нет полного набора первоначальных вложений и последовательных месячных денежных потоков."}.get(key,
                       "Нет допустимого пакета входных данных для обязательного метода.")
        item = _item("lab:" + (ident or str(index)), "calculation", METHOD_LABELS.get(key, key or "Расчёт"), status,
                     "/lab_runtime/obligations/tasks/" + str(index), required=status != "not_required",
                     reason=reason, provenance="saved_lab_obligation_and_receipt", method_id=key,
                     receipt_check="consistent_not_replayed" if _lab_consistent(runtime, audit, task, row) else "not_confirmed",
                     result_sha256=_sha(row.get("result_sha256")))
        item["links"] = _links(_dict(row.get("input_basis")).get("sources"),
                               _dict(row.get("provenance")).get("sources"), _dict(row.get("result")).get("sources"))
        if status in {"completed_conditional", "abstained", "synthetic"}:
            item["details"] = deepcopy({"inputs": row.get("inputs"), "result": row.get("result"),
                                        "basis": row.get("input_basis")})
        items.append(item)
    unselected = sum(r.get("status") == "not_selected" for r in _rows(runtime.get("inventory")))
    if len(tasks) != len(audit["tasks"]):
        items.append(_item("lab:malformed_obligation", "calculation", "Задача с повреждённой записью", "invalid_receipt",
                           "/lab_runtime/obligations/tasks", required=True, reason="Часть обязательных задач нельзя прочитать."))
    return items, True, unselected


def _orchestra_items(card):
    report = _dict(card.get("orchestra"))
    obligations = _dict(report.get("method_obligations"))
    if (_ordinary_audit(card) or report.get("schema") != "pharma-orchestra-report/1" or
            not isinstance(obligations.get("tasks"), list)):
        return [], False
    scope = _dict(report.get("scope"))
    expected_binding = _lab_binding(card)
    bind_ok = bool(expected_binding and scope.get("lab_binding") == expected_binding and scope.get("as_of") == expected_binding["as_of"])
    rows = _rows(report.get("method_executions"))
    tasks = _rows(obligations["tasks"])
    identities = Counter(_digest([t.get("method_id"), t.get("packet_sha256")]) for t in tasks)
    seen = set()
    result = []
    for index, task in enumerate(tasks):
        key, packet = _text(task.get("method_id"), 80), task.get("packet_sha256")
        identity = _digest([task.get("method_id"), packet])
        if identity in seen:
            continue
        seen.add(identity)
        found = [r for r in rows if r.get("method_id") == key and
                 (packet is None or r.get("packet_sha256") == packet) and
                 bind_ok and r.get("binding") == expected_binding and
                 r.get("status") == "replay_verified_conditional" and r.get("scientific_evidence") is False
                 and all(_sha(r.get(k)) for k in ("packet_sha256", "input_sha256", "result_sha256", "artifact_hash"))]
        distinct_packets = len({r.get("packet_sha256") for r in found}) == len(found)
        covered = bool(found) and distinct_packets and (packet is None or len(found) == 1)
        completed = task.get("status") == "executed_conditional" and covered and identities[identity] == 1
        status = "completed_conditional" if completed else "not_executed"
        if (task.get("status") == "executed_conditional" and not completed) or identities[identity] != 1:
            status = "invalid_receipt"
        row = found[0] if completed else {}
        result.append(_item("orchestra:method:" + str(index), "calculation",
                            METHOD_LABELS.get(key, key or "Расчёт") + " · исследовательский цикл", status,
                            "/orchestra/method_obligations/tasks/" + str(index), required=True,
                            reason="" if completed else "Исследовательский цикл не сохранил подтверждённое выполнение этой задачи.",
                            provenance="saved_orchestra_controller_report", method_id=key,
                            receipt_check="controller_record_not_replayed_here", result_sha256=row.get("result_sha256")))
    return result, True


def _orchestra_model_items(card):
    report = _dict(card.get("orchestra"))
    if _dict(_dict(card.get("integration_research")).get("native")).get("run_id"):
        return []
    if report.get("schema") != "pharma-orchestra-report/1" or _ordinary_audit(card):
        return []
    usage = _dict(report.get("usage"))
    calls = usage.get("model_calls")
    calls = calls if type(calls) is int and calls >= 0 else None
    prepared = len(_rows(report.get("instruction_calls")))
    if report.get("mode") == "FAST" and calls == 0 and not prepared:
        status, reason = "not_required", "Этот исследовательский проход выполнен в FAST без модели."
    else:
        status = "unknown"
        reason = ("В отчёте указано принятых ответов модели: " + str(calls) + ". " if calls is not None else "")
        reason += "Подтверждения отдельных ответов находятся в журнале запуска; подготовленные инструкции сами по себе не доказывают выполнение ролей."
    return [_item("model:orchestra", "model_review", "Модель исследовательского цикла", status,
                  "/orchestra/usage", required=False if status == "not_required" else None,
                  reason=reason, provenance="saved_aggregate_usage_without_response_artifacts",
                  recorded_model_calls=calls, prepared_requests=prepared)]


def _model_items(card):
    integration = _dict(card.get("integration_research"))
    review = _dict(integration.get("model_review"))
    if not review:
        return []
    original = review.get("status")
    if original == "replaced_by_native":
        return []
    error = _text(review.get("error")) or _text(original)
    reason = ERROR_REASONS.get(error, "")
    status = {"fast_deterministic": "not_required", "not_requested": "not_selected",
              "backend_unavailable": "unavailable", "instruction_budget": "budget_limited",
              "bounded_budget": "budget_limited", "cancelled": "cancelled", "blocked": "unavailable"}.get(original, "unknown")
    if original == "context_only":
        if type(review.get("model_calls")) is int and review["model_calls"] == 1 and _sha(review.get("request_hash")) and _sha(review.get("artifact_hash")):
            status = "reused" if integration.get("cache_hit") is True else "review_completed"
            reason = ("Сохранённая проверка контекста использована повторно; нового вызова модели не было."
                      if status == "reused" else "Проверены вопросы для дальнейшего исследования; клиническое заключение и расчёты этим не подтверждены.")
            if str(review.get("backend", "")).startswith(("synthetic", "test", "fake")):
                status, reason = "synthetic", "Сохранён ответ тестового backend; участие настоящей модели этим не подтверждено."
        else:
            reason = "В записи нет полного подтверждения вызова модели."
    if original == "fast_deterministic":
        reason = "На этом этапе FAST используется проверка по правилам без вызова модели."
    if original == "not_requested":
        reason = "Проверка локальной моделью не была запрошена; выполнение не заявляется."
    if original == "blocked" and error not in {"model_busy", "gpu_probe_failed", "model_unavailable"}:
        status = "not_executed"
        reason = reason or "Вызов модели не дал принятого результата."
    item = _item("model:compact_review", "model_review", "Проверка локальной моделью", status,
                 "/integration_research/model_review", required=False if status in {"not_required", "not_selected"} else None,
                 reason=reason, error=error or None, model_calls=review.get("model_calls") if type(review.get("model_calls")) is int else None)
    if status in {"review_completed", "reused"}:
        item["details"] = deepcopy({"model": review.get("model"), "backend": review.get("backend"),
                                    "content": review.get("content")})
    return [item]


def _native_items(card):
    integration = _dict(card.get("integration_research"))
    native = _dict(integration.get("native"))
    if not native.get("run_id"):
        return []
    ledger = _dict(card.get("agent_research"))
    verification = _dict(integration.get("native_ledger"))
    binding = _dict(ledger.get("binding"))
    summary = _dict(ledger.get("native_execution"))
    body = {k: v for k, v in ledger.items() if k != "ledger_sha256"}
    try:
        from science_runtime import request_binding
        bound = binding == request_binding(card)
    except (ValueError, TypeError, KeyError):
        bound = False
    consistent = (verification.get("status") in {"verified_current", "verified_prior"}
        and _sha(ledger.get("ledger_sha256")) == _digest(body)
        and bound
        and summary.get("run_id") == native["run_id"]
        and summary.get("events_hash") == verification.get("events_hash") == native.get("events_hash"))
    if not consistent:
        return [_item("native:unverified", "audit", "Исследовательский цикл", "invalid_receipt",
            "/integration_research/native_ledger", required=None,
            reason="Нет согласованной записи проверки событий; выполнение ролей и инструментов не засчитывается.")]
    session_id = "native:" + native["run_id"]
    sessions = [s for s in _rows(ledger.get("sessions")) if s.get("id") == session_id]
    if len(sessions) != 1:
        return [_item("native:session", "audit", "Исследовательский цикл", "invalid_receipt",
            "/agent_research/sessions", required=None, reason="Не установлена единственная связанная сессия.")]
    result = []
    for row in _rows(ledger.get("calls")):
        if row.get("session_id") != session_id:
            continue
        cached = row.get("invocation") == "cached_prior" or integration.get("cache_hit") is True
        status = {"completed":"completed", "abstained":"no_result", "blocked":"not_executed"}.get(row.get("status"), "unknown")
        if cached and status == "completed":
            status = "reused"
        result.append(_item("native:" + str(row.get("native_measurement_id")), "tool_execution",
            "Исследовательский инструмент · " + _text(row.get("tool_id"), 120), status,
            "/agent_research/calls", required=None, provenance="saved_event_store_verification",
            receipt_check="controller_verified_events_not_replayed_by_view",
            reason=("Показана историческая попытка с исходным статусом; нового вызова не было. " if cached else
                    "Сохранены событие выполнения и связанный результат. ") +
                   "Эта операция не закрывает научные обязательства.",
            result_sha256=row.get("result_sha256")))
    roles = {"researcher":"исследователь", "verifier":"проверяющий", "critic":"критик", "synthesizer":"синтез"}
    for index, row in enumerate(_rows(sessions[0].get("model_receipts"))):
        cached = row.get("invocation") == "cached_prior" or integration.get("cache_hit") is True
        received = row.get("reply_received") is True
        status = "reused" if cached and received else "reply_received" if received else "unavailable"
        role = _text(row.get("role"), 80)
        reason = ("Показан прежний ответ; нового обращения к модели не было." if cached and received else
                  "Показана прежняя попытка без полученного ответа; нового обращения к модели не было." if cached else
                  "Ответ связан с сохранённым артефактом вызова." if received else
                  "Ответ в этой попытке не получен; выполнение роли не подтверждено.")
        result.append(_item("native:model:" + str(index), "model_review",
            "Локальная модель" + (" · " + roles.get(role, role) if role else ""), status,
            "/agent_research/sessions", required=None, provenance="saved_event_store_verification",
            measurement_id=row.get("measurement_id"), reason=reason +
            (" Модельный ответ сохраняется как исследовательский контекст." if received else
             " Научные обязательства остаются открытыми.")))
    return result


def _research_items(card):
    plan = _dict(card.get("research_plan"))
    result = []
    for index, step in enumerate(_rows(plan.get("steps"))):
        tool, original = _text(step.get("tool"), 100), step.get("status")
        status = {"found": "completed", "not_found": "completed", "completed": "completed", "ok": "completed",
                  "unavailable": "unavailable", "limited": "partial", "partial": "partial",
                  "failed": "not_executed", "skipped": "not_executed", "selected": "not_executed",
                  "fallback": "not_executed"}.get(original, "unknown")
        reason = _text(step.get("goal"))
        if step.get("executed") is False and status == "completed":
            status, reason = "reused", "Нового обращения к источнику не было; использованы ранее полученные сведения."
        if original == "not_found" and status != "reused":
            reason = "Поиск выполнен; в пределах этого обращения совпадения не найдены."
        item = _item("research:" + str(index), "acquisition", STEP_LABELS.get(tool, tool or "Шаг исследования"), status,
                     "/research_plan/steps/" + str(index), reason=reason)
        item["links"] = _links([_dict(step.get("result"))])
        result.append(item)
    integration = _dict(card.get("integration_research"))
    audits = [e for e in _rows(integration.get("trace")) if e.get("event") == "evidence_audit_executed" or e.get("kind") == "evidence_audit_executed"]
    if audits:
        state = {"cancelled": "cancelled", "blocked": "not_executed", "paused": "partial",
                 "limited": "completed", "completed": "completed"}.get(audits[-1].get("status"), "unknown")
        result.append(_item("research:evidence_audit", "audit", "Проверка доказательств по правилам", state,
                            "/integration_research/trace", reason="Выполнен ограниченный аудит; открытые научные вопросы остаются в досье."
                            if state == "completed" else "Завершение проверки по правилам не подтверждено."))
    return result


def _science_items(card):
    """Explicit scientific responses, never a tool catalogue or a numeric claim."""
    requests = list({_digest(r): r for r in _rows(card.get("science_requests"))}.values())
    responses = _rows(card.get("scientific_tool_results"))
    items, seen = [], set()
    response_counts = Counter(_sha(_dict(r.get("receipt")).get("input_sha256")) for r in responses)
    for index, response in enumerate(responses):
        if response.get("schema") != "science-runtime/1":
            continue
        receipt = _dict(response.get("receipt"))
        tool = _text(response.get("tool"), 120) or _text(receipt.get("tool"), 120)
        input_hash = _sha(receipt.get("input_sha256"))
        request = next((r for r in requests if input_hash and _digest(r) == input_hash), None)
        required = request is not None
        if required:
            seen.add(input_hash)
        status = "unknown"
        reason = _text(receipt.get("reason"))
        if receipt.get("status") == "blocked" or receipt.get("outcome") == "rejected" or response.get("ok") is False:
            status = "not_executed"
        elif receipt.get("status") == "inapplicable" and reason:
            status = "not_required"
            required = False
        elif (response.get("ok") is True and response.get("result") is not None
              and _sha(receipt.get("result_sha256"))
              and receipt["result_sha256"] == _digest(response["result"])
              and receipt.get("tool") == tool
              and receipt.get("status") in {"invoked", "cached", "retained"}):
            outcome = receipt.get("outcome")
            native_status = _dict(response.get("result")).get("status")
            if tool.startswith("commercial.") and native_status in {"unknown", "insufficient_inputs"}:
                status, reason = "missing_inputs", "Оценщик выполнен, но входных данных для финансового результата недостаточно."
            elif tool.startswith("commercial.") and native_status == "partial_scenario":
                status, reason = "partial", "Рассчитана доступная часть условного сценария; остальные входы неизвестны."
            elif tool.startswith("commercial.") and native_status in {"no_admissible_cases", "exact_solver_limit_exceeded", "abstained"}:
                status, reason = "abstained", "Метод вызван, но допустимый итог не получен: " + native_status
            elif outcome == "calculated" or (tool.startswith("commercial.") and native_status in {
                    "scenario", "conditional", "conditional_simulation", "conditional_on_supplied_assumptions",
                    "specified_game_scenario_not_market_forecast", "evaluated_corners_only"}):
                status = "completed_conditional" if tool.startswith("commercial.") else "completed"
                if receipt["status"] in {"cached", "retained"}:
                    reason = "Сохранённый расчёт использован повторно; новый вызов вычислителя не заявляется."
            elif tool.startswith("commercial.") and outcome == "evaluated":
                status, reason = "partial", "Метод выполнен; сводный статус полноты финансового результата не представлен."
            elif outcome == "abstained":
                status = "abstained"
        if response.get("evidence_class") == "synthetic_fixture" or _dict(response.get("result")).get("input_basis") == "synthetic_fixture":
            status, reason = "synthetic", "Учебный пример не закрывает задачу по данным досье."
        if input_hash and response_counts[input_hash] > 1:
            if any(i.get("input_sha256") == input_hash for i in items):
                continue
            status, reason = "invalid_receipt", "Для одной задачи сохранено несколько записей; требуется сверка."
        item = _item("science:" + str(index), "calculation", tool or "Научный расчёт", status,
                     "/scientific_tool_results/" + str(index), required=required or None,
                     reason=reason, provenance="saved_science_dispatch_response",
                     input_sha256=input_hash, result_sha256=_sha(receipt.get("result_sha256")),
                     receipt_check="consistent_not_replayed" if status in {"completed", "completed_conditional"} else "not_confirmed")
        if status in {"completed", "completed_conditional"}:
            item["details"] = deepcopy({"inputs": _dict(request).get("inputs"), "result": response.get("result"),
                                        "basis": response.get("input_basis")})
        item["links"] = _links(_dict(response.get("input_basis")).get("sources"))
        items.append(item)
    for index, request in enumerate(requests):
        if _digest(request) not in seen:
            items.append(_item("science:request:" + str(index), "calculation", _text(request.get("tool"), 120) or "Научный расчёт",
                               "unknown", "/science_requests/" + str(index), required=True,
                               reason="Расчёт запрошен, но согласованная запись выполнения отсутствует."))
    return items, bool(requests)


def build_execution_summary(card):
    """Summarize saved execution only; never trust generated narrative/status totals."""
    card = _dict(card)
    lab, lab_known, unselected = _lab_items(card)
    orchestra, orchestra_known = _orchestra_items(card)
    science, science_known = _science_items(card)
    items = lab + orchestra + science + _research_items(card) + _model_items(card) + _orchestra_model_items(card) + _native_items(card)
    known_methods = {i.get("method_id") for i in items}
    requested = card.get("lab_required_methods")
    explicit = list(dict.fromkeys(x for x in requested if isinstance(x, str) and 0 < len(x) <= 80)) if isinstance(requested, list) else []
    for key in explicit:
        if key not in known_methods:
            items.append(_item("required:" + key, "calculation", METHOD_LABELS.get(key, key), "unknown",
                               "/lab_required_methods", required=True, method_id=key,
                               reason="Метод указан как обязательный, но запись его выполнения отсутствует."))
    known = lab_known or orchestra_known or science_known or bool(explicit)
    required = [i for i in items if i["kind"] == "calculation" and i["required"] is True]
    completed = sum(i["status"] in {"completed_conditional", "completed"} for i in required)
    counts = dict(known=known, required=len(required) if known else None,
                  completed=completed if known else None, open=len(required)-completed if known else None,
                  by_status=dict(Counter(i["status"] for i in required)))
    state = "unknown" if not known else ("no_required_calculations" if not required else
                                          "complete" if completed == len(required) else "partial")
    if not items:
        items.append(_item("legacy:unknown", "audit", "Журнал выполнения", "unknown", "",
                           provenance="missing_execution_records",
                           reason="В этой версии досье нет достаточного журнала; участие инструментов и модели не установлено."))
    integration = _dict(card.get("integration_research"))
    mode = _text(integration.get("requested_mode")) or _text(_dict(card.get("research_plan")).get("mode"))
    summary = ("Полнота выполнения обязательных расчётов не установлена." if not known else
               "Обязательные расчёты в сохранённом плане не назначены." if not required else
               "Выполнено обязательных расчётов: " + str(completed) + " из " + str(len(required)) +
               "; осталось: " + str(len(required) - completed) + ".")
    return dict(schema=SCHEMA, title="Что реально выполнено", summary=summary, mode=mode or None, state=state,
                counts=counts, items=items, unselected_catalog_methods=unselected,
                catalog_note="Неназначенные методы не считаются выполненными; их применимость не установлена.",
                provenance="projection_of_saved_controller_records", read_only=True,
                independent_replay_performed=False, scientific_validation=False,
                note="Сводка показывает сохранённые действия. Выполнение расчёта или проверки моделью не подтверждает клинические выводы.")


def _export_record_pointer(value):
    """Export only controller-generated dossier pointers, never a path or URL.

    These pointer shapes name the saved record collections used by this module.
    No user-provided field names, credentials or filesystem locations are copied.
    """
    if not isinstance(value, str):
        return None
    pattern = (r"/(?:lab_runtime/obligations/tasks(?:/[0-9]+)?|"
               r"orchestra/(?:method_obligations/tasks/[0-9]+|usage)|"
               r"integration_research/(?:model_review|native_ledger|trace)|"
               r"agent_research/(?:calls|sessions)|research_plan/steps/[0-9]+|"
               r"scientific_tool_results/[0-9]+|science_requests/[0-9]+|lab_required_methods)")
    return value if re.fullmatch(pattern, value) else None


def render_execution_summary(card):
    """Standalone export view with escaped values and vetted public source URLs."""
    value = build_execution_summary(card)
    e = lambda v: escape(str(v if v is not None else ""), quote=True)
    out = ['<details class="execution-summary"><summary>Что реально выполнено</summary>']
    counts = value["counts"]
    if counts["known"]:
        out.append('<p>Обязательных расчётов: ' + e(counts["required"]) + '; выполнено: ' +
                   e(counts["completed"]) + '; осталось: ' + e(counts["open"]) + '.</p>')
    else:
        out.append('<p>Полнота выполнения обязательных расчётов не установлена.</p>')
    for item in value["items"]:
        out.append('<div class="execution-summary-item" data-execution-status="' + e(item["status"]) + '"><p><b>' +
                   e(item["label"]) + '</b> · ' + e(item["status_label"]) + '. ' + e(item["reason"]) + '</p>')
        for link in item["links"]:
            out.append('<a href="' + e(link["url"]) + '" rel="noreferrer noopener">' + e(link["label"]) + '</a> ')
        pointer = _export_record_pointer(item.get("source_path"))
        result_hash = _sha(item.get("result_sha256"))
        if item.get("details") or pointer or result_hash:
            out.append('<details><summary>Исходные данные и сохранённый результат</summary>')
            if item.get("details"):
                text = json.dumps(item["details"], ensure_ascii=False, sort_keys=True, indent=2, default=str)
                clipped = len(text) > 16000
                out.append('<pre style="white-space:pre-wrap;overflow-wrap:anywhere">' + e(text[:16000]) + '</pre>' +
                           ('<p>Показан фрагмент; полная запись находится в данных досье.</p>' if clipped else ''))
            for label, saved_value in (("Запись в досье", pointer), ("SHA-256 результата", result_hash)):
                if saved_value:
                    out.append('<p style="overflow-wrap:anywhere">' + e(label) +
                               ': <code style="white-space:normal;overflow-wrap:anywhere">' + e(saved_value) + '</code></p>')
            out.append('</details>')
        out.append('</div>')
    if value["unselected_catalog_methods"]:
        out.append('<p>Других методов в каталоге, не назначенных этому досье: ' + e(value["unselected_catalog_methods"]) +
                   '. ' + e(value["catalog_note"]) + '</p>')
    return ''.join(out) + '<p>' + e(value["note"]) + '</p></details>'
