"""Escaped HTML for saved dossier summaries; no reads, searches or model calls."""
from __future__ import annotations

from html import escape
import math
import re

VERSION = "dossier-information-render/1"
_LABELS = {
    "population": "Популяция", "intervention": "Вмешательство / схема",
    "comparator": "Сравнение", "outcome": "Исход", "study_ids": "Исследования",
    "group_ids": "Группы", "territory": "Территория", "time": "Время",
    "as_of": "Дата среза", "period": "Период", "horizon": "Горизонт",
    "origin": "Начало отсчёта", "target": "Целевой период", "basis": "Основание",
    "analysis_set": "Анализируемая группа", "name": "Название",
    "status": "Сохранённый статус", "reason": "Причина",
    "source_path": "Путь в сохранённой записи", "input_path": "Путь входа",
    "source_id": "Источник", "locator": "Фрагмент источника",
    "requested_indication": "Запрошенное показание", "requested_qualifiers": "Уточнения",
    "transportability": "Переносимость", "source_title": "Заголовок источника",
    "missing_input": "Недостающие данные", "acceptance": "Критерий выполнения",
    "target_sources": "Где искать", "action": "Действие", "field": "Поле",
    "loaded": "Загружено по старому журналу", "total": "Всего по старому журналу",
    "unique": "Уникальных по старому журналу", "queries": "Запросов",
    "found": "Найдено", "processed": "Обработано", "excluded": "Исключено",
    "remaining": "Осталось", "pages": "Страниц", "raw_processed": "Обработано исходных записей",
    "unique_records": "Уникальных записей", "duplicates": "Повторов",
    "complete": "Обход завершён", "stage": "Этап", "source": "Источник",
    "retrieved_at": "Получено", "source_version": "Версия источника",
    "recorded_at": "Сохранено", "cutoff": "Дата отсечения",
    "requested_mode": "Запрошенный режим", "max_pages": "Лимит страниц",
    "max_records": "Лимит записей", "max_queries": "Лимит запросов",
    "per_source_records": "Лимит записей на источник",
}
_STATUSES = {
    "unknown": "Не установлено", "not_recorded": "Не сохранено",
    "restricted_terms": "Доступ ограничен условиями источника",
    "access_blocked": "Доступ заблокирован", "budget_exhausted": "Достигнут лимит поиска",
    "records_present": "Записи модели сохранены", "replaced_by_native": "Передано локальному исполнителю",
    "not_evaluated": "Не оценено", "recorded": "Сохранено",
    "source_reported": "Сообщено источником",
    "arithmetic_only": "Только арифметический расчёт",
    "saved_calculation_not_replayed": "Сохранённый расчёт без повторного выполнения",
    "conditional_only": "Условный сценарий", "context_only": "Исследовательский контекст",
    "completed": "Выполнено по журналу", "completed_conditional": "Выполнено условно",
    "cached": "Использован кеш", "cache_hit": "Использован кеш",
    "retained": "Сохранён прежний результат", "blocked": "Заблокировано",
    "abstained": "Воздержание", "model_error": "Ошибка модели",
    "failed": "Ошибка", "partial": "Частично", "complete": "Завершено по журналу",
    "unavailable": "Недоступно", "not_applicable": "Неприменимо",
    "not_invoked": "Не вызвано", "not_started": "Не начато",
    "no_required_calculations": "Обязательные расчёты не назначены",
    "engineering_prototype_not_clinically_validated": "Инженерный прототип",
    "diagnostic_only": "Диагностическая проверка",
}
_KINDS = {"observed": "Сообщённые данные", "derived": "Детерминированные расчёты",
          "scenario": "Условные сценарии", "forecast": "Модельные оценки",
          "llm_assessment": "Текстовые оценки LLM"}
_UNITS = {"months": "мес.", "days": "дней", "years": "лет", "ratio": "отношение",
          "participants": "участников", "Participants": "участников", "events": "событий", "percent": "%",
          "fraction": "доля (0–1)", "percentage_points": "п.п.", "RUB": "₽", "rub": "₽"}

CSS = """
.radar-information{background:#f5f8fa;color:#172c35;border:1px solid #cedae0;border-radius:12px;padding:20px;margin:18px 0;font:15px/1.5 system-ui,sans-serif;overflow-wrap:anywhere;box-sizing:border-box}
.radar-information *{box-sizing:border-box}.radar-information h3{margin:0 0 10px;font-size:21px;color:#142f3b}.radar-information h4{margin:0 0 8px;color:#173c4a;font-size:17px}
.radar-information p{margin:8px 0}.radar-information small,.radar-information .ri-note{font-size:13px;color:#435b65}
.radar-information .ri-types{display:flex;flex-wrap:wrap;gap:7px;margin:12px 0}.radar-information .ri-types span{border:1px solid #c8d7de;border-radius:6px;padding:5px 8px;background:#fff}
.radar-information .ri-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:12px;margin:12px 0}.radar-information article{background:#fff;border:1px solid #cbd9df;border-radius:8px;padding:14px;min-width:0}
.radar-information .ri-value{font-size:22px;font-weight:650;color:#123d4c}.radar-information details{background:transparent;border:0;padding:0;margin:10px 0}
.radar-information summary{cursor:pointer;color:#164e63;font-weight:600;white-space:normal}.radar-information summary:focus-visible,.radar-information a:focus-visible{outline:2px solid #167589;outline-offset:3px}
.radar-information dl{margin:8px 0}.radar-information dl>div{display:grid;grid-template-columns:minmax(90px,30%) minmax(0,1fr);gap:10px;margin:5px 0}
.radar-information dt{color:#48616b;font-weight:500}.radar-information dd{margin:0;min-width:0}.radar-information ul,.radar-information ol{padding-left:22px}.radar-information li{margin:6px 0}
.radar-information .ri-table{overflow-x:auto;margin:10px 0}.radar-information table{width:100%;border-collapse:collapse;font:13px/1.45 system-ui,sans-serif;background:#fff}
.radar-information th,.radar-information td{border-bottom:1px solid #d5e0e5;padding:8px;text-align:left;vertical-align:top;color:#203943;white-space:normal}
.radar-information th{background:#e8f0f4;color:#244451}.radar-information a{color:#075b74}.radar-information .ri-warning{border-left:3px solid #a47722;padding-left:10px}
.radar-information code{font-size:12px;color:#334e5b;white-space:normal}.radar-information .ri-subsection{margin-top:20px}
@media(max-width:500px){.radar-information{padding:12px}.radar-information dl>div{grid-template-columns:1fr;gap:1px}.radar-information th,.radar-information td{padding:5px}}
@media print{.radar-information{break-inside:auto;background:#fff;border:1px solid #aaa;color:#111;font-size:10pt}.radar-information article{break-inside:avoid}.radar-information details>*{display:block}.radar-information .ri-metrics{display:block}.radar-information article{margin:8px 0}.radar-information .ri-table{overflow:visible}}
"""

def _dict(value):
    return value if type(value) is dict else {}


def _list(value):
    return value if type(value) is list else []


def _text(value):
    if value is None:
        return "Не установлено"
    if type(value) is bool:
        return "Да" if value else "Нет"
    if type(value) is float:
        return format(value, ".12g") if math.isfinite(value) else "Недопустимое значение"
    if type(value) in (str, int):
        return str(value)
    return "Не представлено"


def _e(value):
    return escape(_text(value), quote=True)


def _status(value):
    return _STATUSES.get(value, value or "Не установлено") if type(value) in (str, type(None)) else "Не установлено"


def _content(value, depth=0):
    if depth > 7:
        return "Подробности находятся в исходной записи."
    if type(value) is dict:
        body = "<dl>" + "".join("<div><dt>" + _e(_LABELS.get(k, k)) + "</dt><dd>" + _content(_status(v) if k == "status" else v, depth+1) + "</dd></div>"
                                  for k, v in list(value.items())[:30]) + "</dl>"
        return body + ("<p class=\"ri-note\">Показано 30 из " + str(len(value)) + " полей; полный контекст сохранён в results.json.</p>" if len(value) > 30 else "")
    if type(value) is list:
        body = "<ul>" + "".join("<li>" + _content(v, depth+1) + "</li>" for v in value[:30]) + "</ul>" if value else "Не сохранено"
        return body + ("<p class=\"ri-note\">Показано 30 из " + str(len(value)) + " элементов; полный контекст сохранён в results.json.</p>" if len(value) > 30 else "")
    return _e(value)


def _details(title, body):
    return "<details><summary>" + _e(title) + "</summary>" + body + "</details>"


def _interval(value):
    v = _dict(value)
    if not v:
        return "Интервал неопределённости не сохранён."
    names = {"confidence_interval": "Доверительный интервал",
             "credible_interval": "Байесовский интервал", "prediction_interval": "Предиктивный интервал",
             "scenario_range": "Сценарный диапазон"}
    label = names.get(v.get("kind"), "Интервал")
    level = v.get("level")
    if type(level) in (float, int) and 0 < level < 1:
        label += " " + format(level * 100, ".6g") + "%"
    return _e(label) + ": " + _e(v.get("lower")) + " — " + _e(v.get("upper"))


def _scope(scope):
    scope = _dict(scope)
    keys = ("population", "intervention", "comparator", "outcome", "study_ids", "time")
    return _content({k: scope.get(k) for k in keys}) + _details("Все сохранённые границы показателя", _content(scope))


def _metric(row, anchors):
    r = _dict(row)
    body = "<article><h4>" + _e(r.get("title")) + "</h4><p class=\"ri-note\">" + _e(r.get("kind_label") or _KINDS.get(r.get("kind"))) + "</p>"
    body += "<p class=\"ri-value\">" + _e(r.get("value")) + " " + _e(_UNITS.get(r.get("unit"), r.get("unit") or "единица не установлена")) + "</p>"
    body += "<p>" + _interval(r.get("uncertainty")) + "</p>"
    body += "<p class=\"ri-note\">Проверка: " + _e(_status(r.get("validation_status"))) + ". Использование: " + _e(_status(r.get("eligibility_status"))) + ".</p>"
    scope = _dict(r.get("scope"))
    body += '<div class="ri-note">Исследование: ' + _content(scope.get("study_ids")) + '</div>'
    context = _dict(r.get("context"))
    group = context.get("arm") or context.get("group_label") or scope.get("intervention")
    if not group:
        names = [context.get(k) for k in ("candidate_arm", "other_arm") if type(context.get(k)) is str]
        if not names:
            names = [g.get("label") or g.get("title") for g in _list(context.get("groups")) if type(g) is dict and (g.get("label") or g.get("title"))]
        group = names or None
    body += '<div class="ri-note">Группа / схема: ' + _content(group) + '</div>'
    denominator = _dict(context.get("denominator"))
    if denominator.get("value") is not None:
        body += '<p class="ri-note">Знаменатель: ' + _e(denominator["value"]) + ' ' + _e(_UNITS.get(denominator.get("unit"), denominator.get("unit") or "единица не установлена")) + '.</p>'
    body += '<div class="ri-note">Исход: ' + _content(scope.get("outcome")) + '</div>'
    body += '<div class="ri-note">Срок: ' + _content(scope.get("time")) + '</div>'
    if r.get("unit") == "ratio":
        body += '<div class="ri-note">Направление отношения: ' + _content(context.get("orientation")) + '</div>'
    body += _details("Популяция, сравнение и срок", _scope(scope))
    if context:
        body += _details("Определение показателя и знаменатели", _content(context))
    if r.get("method") or r.get("validation"):
        body += _details("Метод и проверка", _content({k: r.get(k) for k in ("method", "validation", "execution_evidence")}))
    caveats = _list(r.get("limitations")) + _list(r.get("missing"))
    if caveats:
        body += "<div class=\"ri-warning\">" + _content(caveats) + "</div>"
    body += _details("Основание и точные фрагменты", _content(r.get("provenance") or []))
    anchor = _dict(anchors).get(r.get("result_id"))
    if type(anchor) is str and re.fullmatch(r"result-[0-9]+", anchor):
        body += '<a href="#' + anchor + '">Полная строка результата →</a>'
    return body + "</article>"


def _tasks(steps):
    data = _dict(steps)
    rows = _list(data.get("items")) if data else _list(steps)
    provided_count = len(rows)
    rows = rows[:128]
    def item(row):
        r = _dict(row)
        text = "<li><strong>" + _e(r.get("question") or r.get("action") or "Уточнить недостающие данные") + "</strong>"
        fields = {k: r.get(k) or "Не сохранено" for k in ("missing_input", "acceptance", "target_sources")}
        text += _content(fields)
        if r.get("reason"):
            text += "<p>" + _e(r["reason"]) + "</p>"
        if r.get("missing_fields") or r.get("truncated_fields"):
            text += '<p class="ri-note">Пробелы или сокращения в сохранённой задаче:</p>' + _content({k: r.get(k) for k in ("missing_fields", "truncated_fields") if r.get(k)})
        return text + "</li>"
    body = '<div class="ri-subsection"><h4>Что нужно выяснить следующим</h4>'
    if rows:
        body += "<ol>" + "".join(item(r) for r in rows[:3]) + "</ol>"
        if len(rows) > 3:
            body += _details("Остальные сохранённые задачи (" + str(len(rows)-3) + ")", "<ol start=\"4\">" + "".join(item(r) for r in rows[3:128]) + "</ol>")
    else:
        body += "<p>Согласованный список следующих задач не сохранён. Основной следующий шаг указан в заключении карточки.</p>"
    if data.get("reason"):
        reasons = {"current_clinical_verification_unavailable": "Для списка задач нет подтверждённого клинического контекста.",
                   "current_binding_unavailable": "Текущая привязка задачи не подтверждена.",
                   "saved_decision_unavailable": "Согласованное исследовательское решение не сохранено.",
                   "decision_binding_mismatch": "Задачи относятся к другому контексту или дате.",
                   "no_admissible_saved_tasks": "Сохранённые задачи не прошли проверку привязки.",
                   "clinical_context_invalid": "Нужна явная пересборка клинического контекста."}
        body += '<p class="ri-warning">' + _e(reasons.get(data["reason"], data.get("message") or "Привязка сохранённых задач не подтверждена.")) + "</p>"
    if data.get("withheld"):
        body += _details("Задачи, удержанные проверкой", _content(data["withheld"]))
    if provided_count > len(rows):
        body += '<p class="ri-note">Показано ' + str(len(rows)) + ' из ' + str(provided_count) + ' переданных задач; полная запись находится в results.json.</p>'
    if data.get("truncated"):
        body += "<p class=\"ri-note\">Показана ограниченная проекция задач; полный перечень сохранён в исходной карточке.</p>"
    return body + "</div>"


def render_search_coverage(coverage):
    c = _dict(coverage)
    body = '<div class="ri-subsection"><h4>Что охватил поиск</h4><p class="ri-note">Эта сводка относится ко всему запросу до отбора кандидата. Счётчики источников и этапов пересекаются; их нельзя складывать. Полнота относительно всех мировых баз не измерена.</p>'
    if not c or c.get("status") == "not_recorded":
        return body + "<p>Сопоставимый журнал охвата для этого выпуска не сохранён.</p></div>"
    lanes = _list(c.get("lanes"))
    def table(rows):
        out = '<div class="ri-table"><table><thead><tr><th>Источник / этап</th><th>Найдено</th><th>Обработано</th><th>Исключено</th><th>Осталось</th></tr></thead><tbody>'
        for row in rows:
            r = _dict(row)
            title = r.get("source") or r.get("source_id") or "Источник не указан"
            out += "<tr><th scope=\"row\">" + _e(title) + "<br><small>" + _e(r.get("stage")) + " · " + _e(_status(r.get("status"))) + "</small></th>"
            for key in ("found", "processed", "excluded", "remaining"):
                out += "<td>" + _e(r.get(key)) + "</td>"
            out += "</tr>"
        return out + "</tbody></table></div>"
    if lanes:
        body += table(lanes[:8])
        if len(lanes) > 8:
            body += _details("Другие этапы поиска (" + str(len(lanes)-8) + ")", table(lanes[8:]))
        body += "<p class=\"ri-note\">«Не установлено» означает отсутствие сопоставимого счётчика, а не ноль найденных записей.</p>"
        proof = [{k: r.get(k) for k in ("source", "stage", "pages", "complete", "denominator", "counter_semantics", "source_version", "warnings", "errors", "provenance") if r.get(k) is not None}
                 for r in lanes if type(r) is dict]
        body += _details("Определения счётчиков и ограничения этапов", _content(proof))
    else:
        body += "<p>Единая статистика этапов не сохранена; доступные сведения старого журнала приведены отдельно.</p>"
    for key, title in (("sources", "Сохранённый инвентарь источников"),
                       ("legacy_channels", "Счётчики прежнего формата"),
                       ("publication_screening", "Отбор публикаций"), ("limits", "Лимиты поиска")):
        if c.get(key):
            body += _details(title, _content(c[key]))
    body += _details("Дата и привязка сводки", _content({k: c.get(k) for k in ("question_id", "as_of", "cutoff", "requested_mode", "recorded_status", "question_sha256")}))
    warnings = _list(c.get("warnings"))
    if warnings:
        body += _details("Оговорки об охвате", _content(warnings))
    truncated = _dict(_dict(c.get("projection")).get("truncated"))
    if truncated:
        body += '<p class="ri-warning">Проекция охвата ограничена по объёму. Пропущенные элементы:</p>' + _content(truncated)
    return body + "</div>"


def render_information(info, *, search_coverage=None, next_steps=None, anchors=None, include_style=True):
    """Format a bounded projection; every supplied value is escaped, links are local."""
    info = _dict(info)
    if info.get("schema") != "radar.dossier-information/1":
        raise ValueError("Unsupported dossier information projection")
    overview = _dict(info.get("overview"))
    body = ("<style>" + CSS + "</style>") if include_style else ""
    body += '<section class="radar-information" aria-label="Сводка полезной информации"><h3>Сводка для разбора кандидата</h3><p class="ri-note">Сохранённые данные и расчёты имеют разное происхождение. Эта сводка помогает читать выпуск и не присваивает уровень научной определённости.</p>'
    context = _dict(info.get("context"))
    scope = _dict(context.get("scope"))
    study_ids = _list(scope.get("study_ids"))
    body += '<p><strong>' + _e(_dict(context.get("candidate")).get("name")) + '</strong> · дата среза: ' + _e(_dict(scope.get("time")).get("as_of")) + '</p>'
    body += '<div class="ri-note">Сохранённые идентификаторы исследований: ' + _content(study_ids) + '</div>'
    task = _dict(info.get("research_task"))
    if task.get("question"):
        body += "<h4>Исследовательская задача</h4><p>" + _e(task["question"]) + "</p>"
        if task.get("status") == "recorded":
            label = ("Обязательные задачи закрыты по журналу. Требуется экспертная приёмка."
                     if task.get("scientifically_complete") else "Исследование не завершено.")
            body += '<p class="ri-warning"><strong>' + label + "</strong> Открыто обязательных задач: " + _e(task.get("open")) + " из " + _e(task.get("required")) + ".</p>"
        else:
            body += '<p class="ri-warning">Научная завершённость задачи не установлена.</p>'
    kinds = _dict(overview.get("by_kind"))
    body += '<div class="ri-types">' + "".join("<span>" + _e(label) + ": <strong>" + _e(_dict(kinds.get(kind)).get("rows") if type(kinds.get(kind)) is dict else kinds.get(kind, 0)) + "</strong></span>"
                                               for kind, label in _KINDS.items()) + "</div>"
    body += '<p class="ri-note">Это число строк в досье, а не независимых исследований или выполненных инструментов. Пустых значений: ' + _e(overview.get("missing_values")) + ".</p>"
    rows = _list(info.get("key_results"))
    body += "<h4>Показатели для чтения</h4>"
    if rows:
        body += '<div class="ri-metrics">' + "".join(_metric(r, anchors) for r in rows[:6]) + "</div>"
        body += '<p class="ri-note">Выборка ограничена шестью строками и не заменяет просмотр всех исходов, включая вред. Числа разных исследований, популяций и сроков не объединены.</p>'
    else:
        body += "<p>Сопоставимые численные строки для краткого обзора не выделены. Причины отсутствия данных сохраняются в полном досье.</p>"
    gaps = _list(info.get("gaps"))
    if gaps:
        body += _details("Недостающие сведения", _content(gaps[:12]))
    body += _tasks(next_steps if next_steps is not None else info.get("next_steps"))
    body += render_search_coverage(search_coverage)
    execution = _dict(info.get("execution"))
    body += '<div class="ri-subsection"><h4>Что выполнено и где есть ограничения</h4><p>' + _e(execution.get("summary") or "Достаточный журнал выполнения не сохранён.") + "</p>"
    body += '<p class="ri-note">Выполнение, кеш и остановка описывают работу системы. Они не измеряют достоверность выводов или точность модели.</p>'
    for key, title in (("items", "Сохранённые действия и причины остановки"), ("model_status", "Сведения о модели"),
                       ("native_status", "Статус локального исполнителя"), ("limitations", "Ограничения журнала")):
        if execution.get(key):
            body += _details(title, _content(execution[key]))
    body += "</div></section>"
    return body
