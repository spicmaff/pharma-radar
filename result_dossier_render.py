"""Pure, offline HTML renderer for the radar.result-view/1 display contract.

No scientific values, candidates, model outputs or scenarios are supplied by
this module. It only formats the records passed by the saved-data adapter.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import math
import re
import unicodedata
from collections import OrderedDict
from collections.abc import Mapping
from urllib.parse import unquote, urlsplit

RENDERER_VERSION = "result-dossier-render/1.1"
SCHEMA_VERSION = "radar.result-view/1"
_SECTIONS = OrderedDict((('results', 'Результаты'), ('models', 'Прогнозы и модели'), ('economy', 'Экономика')))
_KINDS = {
    'observed': 'Данные источника', 'derived': 'Детерминированный расчёт',
    'forecast': 'Модельная оценка', 'scenario': 'Условный сценарий',
    'llm_assessment': 'Текстовая оценка LLM',
}
_UNITS = {'ratio': 'отношение', 'months': 'мес.', 'month': 'мес.', 'years': 'лет',
          'days': 'дней', 'participants': 'участников', 'participants_at_risk': 'участников',
          'events': 'событий', 'neoplasm_cases': 'новообразований', 'rub': '₽', 'RUB': '₽',
          'packs': 'упаковок', 'percent': '%', 'percentage_points': 'п.п.',
          'fraction': 'доля (0–1)', 'date': '', 'treatment_starts': 'начатых курсов',
          'sku_units': 'единиц SKU'}
_LABELS = {
    'population': 'Популяция', 'intervention': 'Вмешательство / схема', 'comparator': 'Сравнение',
    'outcome': 'Исход', 'study_ids': 'Исследования', 'group_ids': 'Группы', 'territory': 'Территория',
    'time': 'Время', 'basis': 'Основание области', 'as_of': 'Дата среза', 'period': 'Период',
    'origin': 'Происхождение', 'target': 'Целевая величина / период', 'horizon': 'Горизонт',
    'name': 'Название', 'version': 'Версия', 'parameters': 'Параметры', 'status': 'Сохранённый статус',
    'protocol': 'Протокол проверки', 'metrics': 'Метрики проверки', 'limitations': 'Ограничения',
    'numerator': 'Числитель', 'denominator': 'Знаменатель', 'population_basis': 'Популяционная основа',
    'event_definition': 'Определение события', 'inputs': 'Входы', 'amount_period': 'Период суммы',
    'horizon_role': 'Назначение горизонта', 'count_basis': 'Основа подсчёта',
    'flow_or_stock': 'Поток или запас', 'value': 'Значение', 'unit': 'Единица', 'label': 'Подпись',
    'method': 'Метод', 'model': 'Модель', 'run_id': 'Запуск', 'mode': 'Режим',
    'stop_reason': 'Причина завершения', 'evidence': 'Сведения о выполнении',
    'path': 'Путь в сохранённой карточке', 'schema': 'Исходная схема', 'type': 'Тип происхождения',
    'field': 'Поле', 'reason': 'Причина', 'input_path': 'Путь входа', 'source_id': 'Источник',
    'record_id': 'Запись источника', 'locator': 'Точный фрагмент', 'sha256': 'SHA-256',
    'mae': 'MAE', 'wape': 'WAPE', 'n': 'Число наблюдений', 'interval_n': 'Число интервалов',
    'interval_coverage': 'Измеренное покрытие', 'nominal_interval_coverage': 'Номинальное покрытие',
    'bias': 'Смещение', 'bias_definition': 'Определение смещения', 'train_periods': 'Обучающие периоды',
    'test_period': 'Проверочный период', 'actual': 'Факт', 'mean': 'Оценка',
    'source_value': 'Исходный признак допуска', 'illustrative': 'Учебный пример',
    'verified': 'Проверено', 'availability': 'Доступность', 'explanation': 'Пояснение',
    'hash_basis': 'Основа контрольной суммы', 'normalized_sha256': 'SHA-256 нормализованных данных',
    'input_paths': 'Пути в сохранённой карточке', 'execution': 'Сведения о выполнении',
    'requested_indication': 'Запрошенное показание', 'requested_qualifiers': 'Уточнения популяции',
    'transportability': 'Переносимость', 'source_title': 'Название исходного материала',
    'source_abstract': 'Исходный абстракт', 'formula': 'Формула', 'scenario_name': 'Название сценария',
}
_STATUSES = {
    'unknown': 'Не установлено', 'unverified': 'Не проверено', 'not_reviewed': 'Не рассмотрено',
    'not_found': 'Не найдено при указанном поиске', 'not_searched': 'Не исследовано',
    'unavailable': 'Недоступно', 'not_applicable': 'Неприменимо', 'conflicting': 'Есть несогласованность',
    'accepted': 'Принято исходным процессом; экспертное одобрение не подразумевается',
    'context_only': 'Только исследовательский контекст', 'needs_review': 'Требует проверки',
    'retrospective_rolling_origin_diagnostic': 'Ретроспективная диагностика',
    'engineering_prototype_not_clinically_validated': 'Инженерный прототип без клинической валидации',
    'illustrative': 'Учебный пример', 'not_resolved': 'Архивный снимок не разрешён',
    'verified': 'Проверено исходным процессом',
    'source_reported': 'Сообщено источником', 'recorded_only': 'Сохранённые сведения; первоисточник не перепроверен', 'arithmetic_only': 'Только арифметический расчёт',
    'not_evaluated': 'Не оценено', 'conditional_only': 'Условный сценарий',
    'saved_calculation_not_replayed': 'Сохранённый расчёт; повторно не выполнен',
    'saved_calculation_deterministically_verified': 'Сохранённый расчёт воспроизведён; независимая научная валидация не выполнена',
    'verified_saved_calculations': 'Детерминированная сверка сохранённых расчётов пройдена',
    'archived_unverified': 'Архивная проекция без текущего клинического допуска',
    'not_verified_historical_projection': 'Сохранённые строки для аудита; клинический допуск не проверен',
    'not_estimable': 'Не поддаётся оценке', 'not_reached': 'Не достигнута',
    'diagnostic_only': 'Только диагностическая проверка',
    'recorded_not_independently_verified': 'Сохранено; независимо не проверено',
    'model_error': 'Ошибка модели', 'blocked': 'Заблокировано',
}
_INTERVALS = {'confidence_interval': 'Доверительный интервал', 'prediction_interval': 'Предиктивный интервал',
              'credible_interval': 'Байесовский интервал параметра', 'scenario_range': 'Сценарный диапазон'}


def _text(value):
    if value is None:
        return 'Не установлено'
    if isinstance(value, bool):
        return 'Да' if value else 'Нет'
    return str(value)


def _esc(value):
    return html.escape(_text(value), quote=True)


def _known(value):
    return value is not None and value != '' and value != [] and value != {}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('Numeric display values must be finite numbers, not booleans')
    if isinstance(value, int):
        return format(value, ',').replace(',', '\u00a0')
    raw = format(value, '.12g')
    if 'e' in raw.lower():
        return raw.replace('.', ',')
    sign = '−' if raw.startswith('-') else ''
    raw = raw.lstrip('-')
    integer, sep, fraction = raw.partition('.')
    grouped = format(int(integer), ',').replace(',', '\u00a0')
    return sign + grouped + (',' + fraction if sep else '')


def _unit(value):
    return _UNITS.get(str(value), str(value)) if _known(value) else ''


def _value(value, unit=None):
    if value is None:
        return '<span class="rd-unknown">Не установлено</span>'
    if isinstance(value, bool):
        display = _text(value)
    elif isinstance(value, (int, float)):
        display = _number(value)
    else:
        display = str(value) if str(value) else 'Не указано'
    suffix = (' <span class="rd-unit">' + _esc(_unit(unit)) + '</span>') if _known(unit) else ''
    return _esc(display) + suffix


def _json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def _safe_source_url(value):
    if not isinstance(value, str) or not value or len(value) > 4096:
        return None
    decoded = unquote(value)
    if (any(c.isspace() for c in value) or
            any(unicodedata.category(c).startswith('C') for c in decoded) or '\\' in decoded):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username is not None or parts.password is not None:
            return None
        _ = parts.port
    except ValueError:
        return None
    return value


def _archive_url(source):
    archive = source.get('archive')
    if not isinstance(archive, Mapping) or archive.get('availability') != 'verified':
        return None
    path = archive.get('relative_url')
    match = re.fullmatch(r'sources/([a-f0-9]{64})\.json', path) if isinstance(path, str) else None
    if not match or archive.get('sha256') != match.group(1):
        return None
    return path


def _status(value):
    return _STATUSES.get(str(value), _text(value))


def _details(title, content, *, opened=False, extra=''):
    return '<details class="rd-details"' + (' open' if opened else '') + extra + '><summary>' + _esc(title) + '</summary>' + content + '</details>'


def _kv(value, depth=0):
    """Retain unknown fields without interpreting their scientific semantics."""
    if isinstance(value, Mapping):
        if not value:
            return '<p class="rd-muted">Не указано</p>'
        if depth > 3:
            return '<pre>' + _esc(_json_text(value)) + '</pre>'
        if 'value' in value and set(value) <= {'value', 'unit', 'label'}:
            label = '<span class="rd-muted">' + _esc(value.get('label')) + ': </span>' if _known(value.get('label')) else ''
            return label + _value(value.get('value'), value.get('unit'))
        rows = []
        for key, entry in value.items():
            label = _LABELS.get(str(key), str(key).replace('_', ' '))
            rendered = _esc(_status(entry)) if key == 'status' and not isinstance(entry, (dict, list)) else _kv(entry, depth + 1)
            rows.append('<div><dt>' + _esc(label) + '</dt><dd>' + rendered + '</dd></div>')
        return '<dl class="rd-kv">' + ''.join(rows) + '</dl>'
    if isinstance(value, list):
        if not value:
            return '<span class="rd-unknown">Не указано</span>'
        return '<ul class="rd-list">' + ''.join('<li>' + _kv(item, depth + 1) + '</li>' for item in value) + '</ul>'
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _esc(_number(value))
    return _esc(value)


def _items(items, *, warning=False):
    if not items:
        return ''
    return '<div class="' + ('rd-warning' if warning else 'rd-notes') + '">' + _kv(items) + '</div>'


def _scope(scope):
    present = {key: value for key, value in scope.items() if _known(value)}
    if not present:
        return '<p class="rd-warning">Область применения не установлена в сохранённых данных. Совпадение оформления не делает результаты сопоставимыми.</p>'
    return '<div class="rd-scope">' + _kv(present) + '</div>'


def _provenance(entries, sources, *, title='Основание результата'):
    if not entries:
        return '<p class="rd-source-note">' + _esc(title) + ': источник или путь входа не указан.</p>'
    rows = []
    for entry in entries:
        sid = entry.get('source_id')
        known = sources.get(str(sid)) if sid is not None else None
        if known:
            source, anchor = known
            name = source.get('title') or 'Источник ' + str(sid)
            head = '<a href="#' + anchor + '">' + _esc(name) + '</a>'
            path = _archive_url(source)
            if path:
                head += ' · <a href="' + _esc(path) + '" download>Точный сохранённый JSON</a>'
        elif sid is not None:
            head = '<span class="rd-warning-text">Источник ' + _esc(sid) + ' отсутствует в перечне</span>'
        else:
            head = '<span class="rd-muted">Сохранённый вход</span>'
        locators = []
        for key in ['field', 'locator', 'input_path']:
            if _known(entry.get(key)):
                locators.append('<span>' + _esc(_LABELS.get(key, key)) + ': <code>' + _esc(entry[key]) + '</code></span>')
        rows.append('<li>' + head + ('<div class="rd-locator">' + ''.join(locators) + '</div>' if locators else '') + '</li>')
    return '<div class="rd-provenance"><span class="rd-label">' + _esc(title) + '</span><ul class="rd-list">' + ''.join(rows) + '</ul></div>'


def _interval(record):
    uncertainty = record.get('uncertainty')
    if not uncertainty:
        return ''
    kind = uncertainty.get('kind')
    label = _INTERVALS.get(kind, 'Сохранённый интервал (' + _text(kind) + ')')
    level = uncertainty.get('level')
    if level is not None:
        label = _number(level * 100) + '% · ' + label
    lower, upper = uncertainty.get('lower'), uncertainty.get('upper')
    interval = _value(lower, record.get('unit')) + ' — ' + _value(upper, record.get('unit'))
    out = '<div class="rd-uncertainty"><span class="rd-label">' + _esc(label) + '</span><strong>' + interval + '</strong>'
    note = {key: uncertainty.get(key) for key in ['method', 'status'] if _known(uncertainty.get(key))}
    if note:
        out += '<div class="rd-small">' + _kv(note) + '</div>'
    value = record.get('value')
    numeric = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if numeric(lower) and numeric(upper) and numeric(value) and lower < upper and lower <= value <= upper:
        minimum, maximum = lower, upper
        position = lambda v: 100 * (v - minimum) / (maximum - minimum)
        aria = label + ': ' + _number(lower) + ' — ' + _number(upper) + '; оценка ' + _number(value) + ' ' + _unit(record.get('unit'))
        out += ('<div class="rd-interval" role="img" aria-label="' + _esc(aria) + '"><span class="rd-rail"></span>'
                '<span class="rd-range" style="left:' + str(position(lower)) + '%;width:' + str(position(upper)-position(lower)) + '%"></span>'
                '<span class="rd-point" style="left:' + str(position(value)) + '%"></span></div>')
        out += '<div class="rd-scale"><span>' + _esc(_number(lower)) + '</span><span>' + _esc(_unit(record.get('unit'))) + '</span><span>' + _esc(_number(upper)) + '</span></div>'
    return out + '</div>'


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _register(index, value, prefix):
    key = _canonical(value)
    if key not in index:
        index[key] = (prefix + str(len(index) + 1), value)
    return index[key][0]


def _record_notes(record):
    validation = record.get('validation') or {}
    eligibility = record.get('eligibility') or {}
    entries = list(record.get('limitations') or []) + list(validation.get('limitations') or [])
    if _known(eligibility.get('reason')):
        entries.append(eligibility['reason'])
    entries += list(record.get('missing') or [])
    return list(OrderedDict((_canonical(item), item) for item in entries).values())


def _validation_passport(record):
    value = record.get('validation') or {}
    return {key: value.get(key) for key in ['status', 'metrics', 'protocol'] if _known(value.get(key))}


def _note_refs(entries, notes):
    links = []
    for item in entries:
        identifier, _ = notes[_canonical(item)]
        links.append('<a href="#' + identifier + '" class="rd-note-ref">' + identifier.upper() + '</a>')
    return ', '.join(links)


def _source_refs(entries, source_index):
    links, seen = [], set()
    for entry in entries:
        sid = entry.get('source_id')
        if sid in seen:
            continue
        seen.add(sid)
        source = source_index.get(sid)
        if source:
            value, anchor = source
            code = 'S' + anchor.split('-')[-1]
            links.append('<a href="#' + anchor + '" title="' + _esc(value.get('title')) + '">' + code + '</a>')
        elif sid is not None:
            links.append('<span class="rd-warning-text">Источник не разрешён: ' + _esc(sid) + '</span>')
    return ', '.join(links) or '<span class="rd-muted">Источник не указан</span>'


def _scope_brief(scope):
    """Present every scalar scope field and disclose structured population details.

    Source abstracts and provenance inside structured population objects remain
    available in the full HTML passport / JSON instead of repeating in print.
    The full, unprojected scope is used for grouping.
    """
    summary = {}
    for key, value in scope.items():
        if not _known(value):
            continue
        if key == 'population' and isinstance(value, Mapping):
            selected = {k: v for k, v in value.items() if k in {
                'requested_indication', 'label', 'name', 'source_title', 'transportability'} and _known(v)}
            qualifiers = value.get('requested_qualifiers')
            if isinstance(qualifiers, list):
                selected['requested_qualifiers'] = [
                    {k: item.get(k) for k in ['kind', 'polarity', 'value'] if _known(item.get(k))}
                    if isinstance(item, Mapping) else item for item in qualifiers]
            summary[key] = selected or 'Структурированное описание — полный паспорт в HTML и results.json'
        elif key == 'time' and isinstance(value, Mapping):
            present = {k: v for k, v in value.items() if _known(v)}
            if present:
                summary[key] = present
        else:
            summary[key] = value
    if not summary:
        return '<p class="rd-warning-text">Область применения не установлена.</p>'
    return '<div class="rd-scope-brief">' + _kv(summary) + '</div>'


def _interval_text(record):
    uncertainty = record.get('uncertainty')
    if not uncertainty:
        return ''
    kind = uncertainty.get('kind')
    label = _INTERVALS.get(kind, 'Сохранённый интервал (' + _text(kind) + ')')
    level = uncertainty.get('level')
    if level is not None:
        label = _number(level * 100) + '% · ' + label
    out = '<div class="rd-interval-text"><span>' + _esc(label) + '</span><strong>'
    out += _value(uncertainty.get('lower')) + ' — ' + _value(uncertainty.get('upper')) + '</strong></div>'
    if _known(uncertainty.get('method')):
        out += '<div class="rd-small">Метод интервала: ' + _esc(uncertainty['method']) + '</div>'
    if _known(uncertainty.get('status')):
        out += '<div class="rd-small">Статус интервала: ' + _esc(_status(uncertainty['status'])) + '</div>'
    return out


def _result_row(record, source_index, anchor, notes):
    title = record.get('title') or record.get('metric') or 'Показатель без названия'
    eligibility = record.get('eligibility') or {}
    admitted = eligibility.get('decision_eligible')
    admission = 'Допуск указан в данных' if admitted is True else 'Не допущено' if admitted is False else 'Допуск не установлен'
    out = '<tr class="rd-data-row" id="' + anchor + '"><th scope="row">' + _esc(title)
    out += '<small class="rd-record-id">R' + anchor.split('-')[-1] + '</small></th>'
    out += '<td><div class="rd-cell-value">' + _value(record.get('value'), record.get('unit')) + '</div>' + _interval_text(record)
    attrs = record.get('attributes') or {}
    ratio_inputs = {k: attrs.get(k) for k in ['numerator', 'denominator'] if _known(attrs.get(k))}
    if ratio_inputs:
        out += '<div class="rd-ratio-inputs">' + _kv(ratio_inputs) + '</div>'
    if _known(attrs.get('scenario_name')):
        out += '<p>Сценарий: ' + _esc(attrs['scenario_name']) + '</p>'
    out += '</td><td><span class="rd-eligibility">' + admission + '</span>'
    note_links = _note_refs(_record_notes(record), notes)
    if note_links:
        out += '<div class="rd-note-links">Ограничения / пробелы: ' + note_links + '</div>'
    out += '</td><td>' + _source_refs(record.get('provenance') or [], source_index) + '</td></tr>'
    trace = {key: record.get(key) for key in ['metric', 'attributes', 'validation', 'eligibility', 'origin', 'execution_evidence'] if _known(record.get(key))}
    detail = _provenance(record.get('provenance') or [], source_index)
    detail += _kv(trace)
    out += '<tr class="rd-detail-row"><td colspan="4">' + _details('Паспорт результата R' + anchor.split('-')[-1] + ': входы, проверка и точные пути', detail, extra=' data-technical="true"') + '</td></tr>'
    return out


def _result_groups(identifiers, records, anchors, source_index, methods, validations, notes, *, large=False):
    scopes = OrderedDict()
    for identifier in identifiers:
        record = records[identifier]
        scopes.setdefault(_canonical(record.get('scope') or {}), []).append(record)
    output = []
    for index, (_, scope_records) in enumerate(scopes.items(), 1):
        scope = scope_records[0].get('scope') or {}
        scope_hash = hashlib.sha256(_canonical(scope).encode()).hexdigest()[:12]
        nct = ', '.join(str(x) for x in (scope.get('study_ids') or []))
        summary = 'Область ' + str(index) + (' · ' + nct if nct else '') + ' · результатов: ' + str(len(scope_records))
        out = '<details class="rd-scope-group" data-scope-group' + (' open' if not large or index <= 2 else '') + '><summary>' + _esc(summary) + '</summary>'
        out += '<div class="rd-group-passport"><span class="rd-label">Точный scope: ' + scope_hash + '</span>' + _scope_brief(scope)
        out += _details('Полный паспорт области (включая исходные тексты)', _scope(scope), extra=' data-technical="true"') + '</div>'
        subgroups = OrderedDict()
        for record in scope_records:
            validation = record.get('validation') or {}
            key = (record['kind'], _canonical(record.get('method') or {}), _canonical(_validation_passport(record)))
            subgroups.setdefault(key, []).append(record)
        for (kind, method_key, _), group in subgroups.items():
            mid, method = methods[method_key]
            status = (group[0].get('validation') or {}).get('status')
            vid, _ = validations[_canonical(_validation_passport(group[0]))]
            out += '<div class="rd-subgroup" data-subgroup><h3>' + _esc(_KINDS[kind]) + '</h3>'
            out += '<p class="rd-group-method">Метод <a href="#' + mid + '">' + mid.upper() + '</a>: ' + _esc(method.get('name') or 'Не указан')
            out += ' · Проверка: ' + _esc(_status(status)) + ' (<a href="#' + vid + '">' + vid.upper() + '</a>)</p>'
            out += '<table class="rd-results-table"><colgroup><col style="width:28%"><col style="width:31%"><col style="width:27%"><col style="width:14%"></colgroup><thead><tr><th>Показатель</th><th>Значение / интервал</th><th>Применимость</th><th>Источник</th></tr></thead><tbody>'
            out += ''.join(_result_row(r, source_index, anchors[r['id']], notes) for r in group)
            out += '</tbody></table></div>'
        output.append(out + '</details>')
    return ''.join(output)


def _print_table(identifiers, records, anchors, source_index, scopes, methods, validations, notes):
    """Dense print appendix, with every result and explicit dictionary references."""
    out = '<div class="rd-print-results"><p class="rd-print-legend">ДИ — доверительный интервал; ПИ — предиктивный; БИ — байесовский; СД — сценарный диапазон. n — числитель, N — знаменатель; единицы сохранены. C — точная область, M — метод, V — проверка; паспорта приведены в приложении.</p>'
    out += '<table class="rd-print-table"><colgroup><col style="width:25%"><col style="width:29%"><col style="width:19%"><col style="width:19%"><col style="width:8%"></colgroup><thead><tr><th>Результат / показатель</th><th>Значение / интервал</th><th>Область / метод / проверка</th><th>Применимость</th><th>Ист.</th></tr></thead><tbody>'
    grouped = OrderedDict()
    for identifier in identifiers:
        record = records[identifier]
        key = (_canonical(record.get('scope') or {}), record['kind'], _canonical(record.get('method') or {}), _canonical(_validation_passport(record)))
        grouped.setdefault(key, []).append(record)
    kinds = {'observed': 'Данные источника', 'derived': 'Расчёт', 'forecast': 'Модельная оценка', 'scenario': 'Сценарий', 'llm_assessment': 'Оценка LLM'}
    interval_kinds = {'confidence_interval': 'ДИ', 'prediction_interval': 'ПИ', 'credible_interval': 'БИ', 'scenario_range': 'СД'}
    for group in grouped.values():
        for record in group:
            anchor = anchors[record['id']]
            rid = 'R' + anchor.split('-')[-1]
            cid, _ = scopes[_canonical(record.get('scope') or {})]
            mid, _ = methods[_canonical(record.get('method') or {})]
            vid, _ = validations[_canonical(_validation_passport(record))]
            out += '<tr class="rd-print-row"><th scope="row"><b>' + rid + '</b> · ' + _esc(record.get('title') or record.get('metric') or 'Без названия') + '</th><td><span class="rd-print-value">' + _value(record.get('value'), record.get('unit')) + '</span>'
            uncertainty = record.get('uncertainty') or {}
            if uncertainty:
                level = uncertainty.get('level')
                name = interval_kinds.get(uncertainty.get('kind'), str(uncertainty.get('kind') or 'Интервал'))
                label = (_number(level * 100) + '% ' if level is not None else '') + name
                out += '<div class="rd-print-interval">' + _esc(label) + ': ' + _value(uncertainty.get('lower')) + ' — ' + _value(uncertainty.get('upper')) + '</div>'
                info = [str(uncertainty[key]) for key in ['method', 'status'] if _known(uncertainty.get(key))]
                if info:
                    out += '<div class="rd-print-interval-note">' + _esc('; '.join(info)) + '</div>'
            attrs = record.get('attributes') or {}
            counts = []
            for key, prefix in [('numerator', 'n'), ('denominator', 'N')]:
                count = attrs.get(key)
                if isinstance(count, Mapping):
                    counts.append(prefix + '=' + _value(count.get('value'), count.get('unit')))
            if counts:
                out += '<div>' + '; '.join(counts) + '</div>'
            for key in ['scenario_name', 'amount_period', 'horizon_role', 'count_basis', 'flow_or_stock']:
                if _known(attrs.get(key)):
                    out += '<div>' + _esc(_LABELS.get(key, key)) + ': ' + _kv(attrs[key]) + '</div>'
            out += '</td><td>' + _esc(kinds[record['kind']]) + '<br>'
            for label, identifier in [('C', cid), ('M', mid), ('V', vid)]:
                out += '<a href="#' + identifier + '">' + label + identifier.split('-')[-1] + '</a> '
            admitted = (record.get('eligibility') or {}).get('decision_eligible')
            label = 'Допуск указан в данных' if admitted is True else 'Не допущено' if admitted is False else 'Допуск не установлен'
            out += '</td><td>' + label
            refs = _note_refs(_record_notes(record), notes)
            if refs:
                out += '<div>' + refs + '</div>'
            out += '</td><td>' + _source_refs(record.get('provenance') or [], source_index) + '</td></tr>'
    return out + '</tbody></table></div>'


def _sources(inventory):
    if not inventory:
        return '<p class="rd-empty">Перечень источников не представлен в сохранённых данных.</p>'
    groups = OrderedDict()
    for index, source in enumerate(inventory, 1):
        passport = {key: value for key, value in source.items() if key not in {'id', 'locator', 'input_paths'}}
        groups.setdefault(_canonical(passport), []).append((index, source))
    rows = []
    for members in groups.values():
        source = members[0][1]
        name = source.get('title') or 'Источник без названия'
        out = '<article class="rd-source-group"><h3>' + _esc(name) + ' · фрагментов: ' + str(len(members)) + '</h3>'
        metadata = {key: source.get(key) for key in ['version', 'record_id', 'status', 'hash_basis'] if _known(source.get(key))}
        out += _kv(metadata) if metadata else '<p class="rd-muted">Дата и версия источника не указаны</p>'
        url = _safe_source_url(source.get('url'))
        archive_url = _archive_url(source)
        links = []
        if url:
            links.append('<a href="' + _esc(url) + '" target="_blank" rel="noopener noreferrer">Первоисточник ↗</a>')
        elif _known(source.get('url')):
            links.append('<span class="rd-warning-text">Недопустимый формат внешней ссылки</span>')
        if archive_url:
            links.append('<a href="' + _esc(archive_url) + '" download>Точный сохранённый JSON</a>')
        if links:
            out += '<div class="rd-source-links">' + ' · '.join(links) + '</div>'
        if not archive_url:
            archive = source.get('archive') or {}
            availability = archive.get('availability')
            out += '<p class="rd-source-note">Архивный файл не включён в это представление' + (' · ' + _esc(_status(availability)) if _known(availability) else '') + '.</p>'
        if _known(source.get('sha256')):
            out += '<p class="rd-source-note">Контрольная сумма из метаданных; основа указана выше</p><code>' + _esc(source['sha256']) + '</code>'
        if archive_url:
            out += '<p class="rd-source-note">SHA-256 точных байтов файла в комплекте</p><code>' + _esc(source['archive']['sha256']) + '</code>'
        extra = {key: source.get(key) for key in ['normalized_sha256'] if _known(source.get(key))}
        if extra:
            out += _details('Дополнительные метаданные источника', _kv(extra), extra=' data-technical="true"')
        out += '<table class="rd-source-table"><thead><tr><th>Источник</th><th>Точный фрагмент / пути в сохранённых данных</th></tr></thead><tbody>'
        for index, member in members:
            code = 'S' + str(index)
            out += '<tr class="rd-source" id="source-' + str(index) + '" data-source-code="' + code + '"><th scope="row">' + code + '</th><td>'
            out += _esc(member.get('locator') or 'Фрагмент не указан')
            if member.get('input_paths'):
                out += _details('Пути в сохранённой карточке', _kv(member['input_paths']), extra=' data-technical="true"')
            out += '</td></tr>'
        rows.append(out + '</tbody></table></article>')
    return ''.join(rows)


def _validate(view):
    if not isinstance(view, Mapping) or view.get('schema_version') != SCHEMA_VERSION:
        raise ValueError('Expected schema_version radar.result-view/1')
    json.dumps(view, ensure_ascii=False, allow_nan=False)
    if view.get('view_type', 'candidate') not in {'candidate', 'archived_demo'}:
        raise ValueError('Unsupported view_type')
    for key in ['candidate', 'scope', 'executive', 'execution', 'metadata']:
        if view.get(key) is not None and not isinstance(view[key], Mapping):
            raise ValueError(key + ' must be an object')
    executive = view.get('executive') or {}
    if not isinstance(executive.get('provenance', []), list) or any(not isinstance(p, Mapping) for p in executive.get('provenance', [])):
        raise ValueError('Executive provenance must be an array of objects')
    for key in ['missing', 'limitations']:
        if view.get(key) is not None and not isinstance(view[key], list):
            raise ValueError(key + ' must be an array')
    records = view.get('results', [])
    inventory = view.get('source_inventory', [])
    if not isinstance(records, list) or not isinstance(inventory, list):
        raise ValueError('results and source_inventory must be arrays')
    identifiers, source_ids = set(), set()
    for source in inventory:
        if not isinstance(source, Mapping) or not isinstance(source.get('id'), str) or not source['id'] or source['id'] in source_ids:
            raise ValueError('Source IDs must be unique nonempty strings')
        source_ids.add(source['id'])
        if source.get('archive') is not None and not isinstance(source['archive'], Mapping):
            raise ValueError('Source archive must be an object')
    for record in records:
        if not isinstance(record, Mapping) or not isinstance(record.get('id'), str) or not record['id'] or record['id'] in identifiers:
            raise ValueError('Result IDs must be unique nonempty strings')
        identifiers.add(record['id'])
        if record.get('kind') not in _KINDS:
            raise ValueError('Unsupported result kind')
        if not isinstance(record.get('scope', {}), Mapping):
            raise ValueError('Result scope must be an object')
        for key in ['method', 'validation', 'eligibility', 'origin', 'execution_evidence', 'attributes']:
            if record.get(key) is not None and not isinstance(record[key], Mapping):
                raise ValueError(key + ' must be an object')
        validation = record.get('validation') or {}
        if validation.get('limitations') is not None and not isinstance(validation['limitations'], list):
            raise ValueError('Validation limitations must be an array')
        scope = record.get('scope') or {}
        if scope.get('study_ids') is not None and not isinstance(scope['study_ids'], list):
            raise ValueError('scope.study_ids must be an array')
        if record.get('value') is not None and not isinstance(record['value'], (str, int, float, bool)):
            raise ValueError('Result value must be scalar or null')
        uncertainty = record.get('uncertainty')
        if uncertainty is not None:
            if not isinstance(uncertainty, Mapping):
                raise ValueError('uncertainty must be an object or null')
            level = uncertainty.get('level')
            if level is not None and (isinstance(level, bool) or not isinstance(level, (int, float)) or not 0 <= level <= 1):
                raise ValueError('uncertainty.level must be a fraction in 0..1')
            lower, upper = uncertainty.get('lower'), uncertainty.get('upper')
            for bound in [lower, upper]:
                if bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, float))):
                    raise ValueError('Interval bounds must be numeric or null')
            if lower is not None and upper is not None and lower > upper:
                raise ValueError('Interval lower bound exceeds upper bound')
        for name in ['provenance', 'limitations', 'missing']:
            if record.get(name) is not None and not isinstance(record[name], list):
                raise ValueError(name + ' must be an array')
        if any(not isinstance(p, Mapping) for p in (record.get('provenance') or [])):
            raise ValueError('Provenance entries must be objects')
        if any(p.get('source_id') is not None and not isinstance(p['source_id'], str) for p in (record.get('provenance') or [])):
            raise ValueError('source_id must be a string or null')
    sections = view.get('sections', {})
    if not isinstance(sections, Mapping):
        raise ValueError('sections must be an object')
    assigned = set()
    for key in _SECTIONS:
        ids = sections.get(key, [])
        if not isinstance(ids, list):
            raise ValueError('Section references must be arrays')
        for identifier in ids:
            if not isinstance(identifier, str) or identifier not in identifiers or identifier in assigned:
                raise ValueError('Unknown or repeated result reference in sections')
            assigned.add(identifier)
    if assigned != identifiers:
        raise ValueError('Every result must belong to exactly one section')


def render_result_dossier(view) -> str:
    """Return a self-contained, no-fetch HTML document from the display contract."""
    _validate(view)
    candidate = view.get('candidate') or {}
    name = candidate.get('name') or 'Кандидат не указан'
    scope = view.get('scope') or {}
    execution = view.get('execution') or {}
    records = {record['id']: record for record in view.get('results', [])}
    anchors = {identifier: 'result-' + str(i) for i, identifier in enumerate(records, 1)}
    source_index = {str(source['id']): (source, 'source-' + str(i)) for i, source in enumerate(view.get('source_inventory', []), 1)}
    scopes, methods, validations, notes = OrderedDict(), OrderedDict(), OrderedDict(), OrderedDict()
    for record in records.values():
        _register(scopes, record.get('scope') or {}, 'scope-')
        _register(methods, record.get('method') or {}, 'method-')
        _register(validations, _validation_passport(record), 'validation-')
        for item in _record_notes(record):
            _register(notes, item, 'note-')
    label = 'Архивный демонстрационный срез' if view.get('view_type') == 'archived_demo' else 'Досье кандидата · сохранённые результаты'
    metadata = {key: execution.get(key) for key in ['run_id', 'mode', 'status', 'stop_reason'] if _known(execution.get(key))}
    as_of = (scope.get('time') or {}).get('as_of') if isinstance(scope.get('time'), Mapping) else None
    body = '<div class="rd-app" id="radar-result-view"><header class="rd-head"><div class="rd-logo">Pharma <b>RADAR</b></div><span>Изварино Фарма</span></header><main>'
    body += '<div class="rd-kicker">' + _esc(label) + '</div><h1>' + _esc(name) + '</h1>'
    body += '<p class="rd-meta">Дата среза: ' + _esc(as_of) + '</p>'
    window = view.get('display_window') or {}
    if window:
        body += '<p class="rd-source-note">Показано строк для чтения: ' + _esc(window['shown']) + ' из ' + _esc(window['total']) + '. Полная таблица результатов и все ссылки на источники сохранены в results.json внутри архива.</p>'
    body += _details('Предмет оценки и сохранённый запуск', _scope(scope) + _kv(metadata), opened=False, extra=' data-technical="true"')
    executive = view.get('executive') or {}
    exec_fields = [('label', 'Сохранённый вывод'), ('reason', 'Основание'), ('main_gap', 'Главный пробел'), ('next', 'Следующий шаг')]
    body += '<section class="rd-executive" aria-label="Сохранённое заключение"><h2>Что следует из сохранённой карточки</h2><dl class="rd-kv">'
    for key, title in exec_fields:
        value = executive.get(key)
        if not _known(value):
            value = 'Не выделен в сохранённых данных' if key == 'main_gap' else 'Не указано в сохранённых данных'
        body += '<div><dt>' + _esc(title) + '</dt><dd>' + _kv(value) + '</dd></div>'
    body += '</dl>'
    trace = _provenance(executive.get('provenance') or [], source_index, title='Происхождение заключения')
    if _known(executive.get('origin')):
        trace += _kv(executive['origin'])
    if _known(executive.get('change_if')):
        trace = '<div><strong>Условие пересмотра:</strong> ' + _kv(executive['change_if']) + '</div>' + trace
    body += _details('Условие пересмотра и происхождение', trace) + '</section>'
    from dossier_information import build_information
    from dossier_information_render import render_information
    try:
        information = build_information(view)
    except ValueError:
        # Legacy display-only views have a looser renderer contract. Keep their
        # existing escaped report readable, without granting summary admission.
        body += '<p class="rd-source-note">Краткая сводка недоступна: в этом представлении нет полного проверяемого контракта сохранённых результатов.</p>'
    else:
        body += render_information(information,
            search_coverage=view.get('search_coverage'), next_steps=view.get('next_steps'), anchors=anchors)
    body += _items(view.get('limitations') or [], warning=True)
    body += '<p class="rd-summary-count">' + str(len(records)) + ' записей результатов · ' + str(len(source_index)) + ' записей источников. Это счётчики сохранённых записей, а не число независимых исследований.</p>'
    if metadata:
        body += '<div class="rd-run-summary">' + _kv(metadata) + '</div>'
    body += '<p class="rd-print-policy">Все значения, интервалы, статусы и ссылки на ограничения включены в таблицы. Полные входы, исходные тексты, технические пути и дополнительные метаданные доступны в раскрытиях HTML и файле results.json из экспортного комплекта; в печати они не повторяются. Числа отображаются с точностью до 12 значащих цифр; исходная точность сохранена в results.json. Экспорт не выполняет независимую проверку или допуск результатов.</p>'
    body += '<div class="rd-filter"><label for="rd-filter">Поиск по областям, показателям и сохранённым деталям</label><input id="rd-filter" type="search" autocomplete="off" placeholder="Показатель, исследование, популяция…"><p id="rd-match-count" role="status">Результатов в выборке: ' + str(len(records)) + ' из ' + str(len(records)) + '.</p></div>'
    body += '<nav class="rd-tabs" aria-label="Разделы досье">'
    for key, title in list(_SECTIONS.items()) + [('sources', 'Данные и источники')]:
        body += '<button type="button" data-section="' + key + '" aria-controls="rd-' + key + '" aria-pressed="' + ('true' if key == 'results' else 'false') + '">' + title + '</button>'
    body += '</nav>'
    for key, title in _SECTIONS.items():
        body += '<section class="rd-section" id="rd-' + key + '" data-panel="' + key + '"' + (' hidden' if key != 'results' else '') + '><h2>' + title + '</h2>'
        identifiers = (view.get('sections') or {}).get(key, [])
        if not identifiers:
            empty = {'results': 'Результаты не представлены в сохранённых данных.', 'models': 'Модельные результаты не представлены в этом разделе. Фактические вызовы и ошибки смотрите в журнале выполнения.', 'economy': 'Экономические результаты не представлены. Отсутствующие величины не заменены нулями.'}[key]
            body += '<p class="rd-empty">' + empty + '</p>'
        else:
            body += '<p class="rd-section-count">Записей в разделе: ' + str(len(identifiers)) + '. Каждая группа имеет свой точный scope; результаты между группами не объединяются.</p>'
            body += '<div class="rd-screen-results">' + _result_groups(identifiers, records, anchors, source_index, methods, validations, notes, large=len(records) > 80) + '</div>'
            body += _print_table(identifiers, records, anchors, source_index, scopes, methods, validations, notes)
        body += '</section>'
    body += '<section class="rd-section" id="rd-sources" data-panel="sources" hidden><h2>Данные и источники</h2>'
    if notes:
        body += '<section class="rd-note-catalog"><h3>Ограничения и недостающие сведения</h3><p class="rd-source-note">Одинаковые пояснения приведены один раз. Ссылки NOTE в таблицах относятся к конкретным строкам.</p>'
        for identifier, item in notes.values():
            body += '<div class="rd-catalog-entry" id="' + identifier + '"><strong>' + identifier.upper() + '</strong> ' + _kv(item) + '</div>'
        body += '</section>'
    if methods:
        body += '<section class="rd-method-catalog"><h3>Методы и версии</h3>'
        for identifier, method in methods.values():
            body += '<div class="rd-catalog-entry" id="' + identifier + '"><strong>M' + identifier.split('-')[-1] + ' · ' + identifier.upper() + '</strong>' + _kv(method) + '</div>'
        body += '</section>'
    if validations:
        body += '<section class="rd-validation-catalog"><h3>Паспорта проверки и модельные метрики</h3>'
        for identifier, validation in validations.values():
            code = 'V' + identifier.split('-')[-1]
            body += '<div class="rd-catalog-entry" id="' + identifier + '"><strong>' + code + ' · ' + identifier.upper() + '</strong>' + _kv(validation) + '</div>'
        body += '</section>'
    if scopes:
        body += '<section class="rd-print-only rd-scope-catalog"><h3>Точные области результатов</h3><p class="rd-source-note">Разные коды C обозначают разные полные scope, даже если краткое описание совпадает. Полные структурированные популяции и исходные тексты сохранены в HTML и results.json.</p><table class="rd-scope-table"><thead><tr><th>Код</th><th>Область</th></tr></thead><tbody>'
        for identifier, scope_value in scopes.values():
            code = 'C' + identifier.split('-')[-1]
            fingerprint = hashlib.sha256(_canonical(scope_value).encode()).hexdigest()[:12]
            body += '<tr id="' + identifier + '"><th scope="row">' + code + '<br><span class="rd-small">' + fingerprint + '</span></th><td>' + _scope_brief(scope_value) + '</td></tr>'
        body += '</tbody></table></section>'
    body += '<h3 class="rd-catalog-heading">Перечень источников</h3>' + _sources(view.get('source_inventory') or [])
    if view.get('missing'):
        body += '<section class="rd-missing"><h3>Общие недостающие сведения</h3>' + _kv(view['missing']) + '</section>'
    if execution:
        body += _details('Журнал / сведения о выполнении', _kv(execution), extra=' data-technical="true"')
    if view.get('metadata'):
        body += _details('Метаданные проекции', _kv(view['metadata']), extra=' data-technical="true"')
    body += '</section><footer>PHARMA RADAR · ' + _esc(RENDERER_VERSION) + '<br>Представление сохранённых данных. Новые научные выводы или прогнозы при экспорте не создавались.</footer></main></div>'
    script_hash = base64.b64encode(hashlib.sha256(_JS.encode()).digest()).decode()
    csp = "default-src 'none'; script-src 'sha256-" + script_hash + "'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; font-src 'none'; base-uri 'none'; form-action 'none'; frame-src 'none'"
    return '<!doctype html>\n<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="' + _esc(csp) + '"><title>' + _esc(name) + ' — PHARMA RADAR</title><style>' + _CSS + '</style></head><body>' + body + '<script>' + _JS + '</script></body></html>\n'


_CSS = r'''
html{color-scheme:dark}body{margin:0;background:#101414}
.rd-app{--bg:#101414;--panel:#161e1e;--soft:#1a2a28;--ink:#f2f1e9;--muted:#b8c2bd;--lime:#dffc84;--ice:#9bbffc;--violet:#d5b3f5;--warn:#ffc2a2;--line:#344340;--mono:Consolas,"Liberation Mono",monospace;max-width:1280px;margin:auto;padding:0 clamp(14px,4vw,48px);background:var(--bg);color:var(--ink);font:16px/1.45 "Segoe UI",Arial,sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.rd-app *{box-sizing:border-box}.rd-app [hidden]{display:none!important}.rd-app h1,.rd-app h2,.rd-app h3,.rd-app p,.rd-app dl,.rd-app dd{margin:0}.rd-app a{color:var(--ice)}.rd-app a:hover{color:var(--lime)}.rd-app :focus-visible{outline:2px solid var(--ice);outline-offset:3px}.rd-app button{font:14px/1.4 "Segoe UI",Arial,sans-serif;color:var(--ink);border:1px solid #485653;background:#192220;border-radius:4px;min-height:38px;padding:8px 12px;cursor:pointer}.rd-app button[aria-pressed=true]{color:#101414;background:var(--lime);border-color:var(--lime);font-weight:600}.rd-head{min-height:78px;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:13px;color:var(--muted)}.rd-logo{font-size:21px;font-weight:800;letter-spacing:-.035em;color:var(--ink)}.rd-logo b{color:var(--lime)}.rd-app main{padding-top:27px}.rd-kicker{font:12px/1.45 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--lime)}.rd-app h1{font:bold clamp(34px,4.2vw,62px)/1.07 "Arial Narrow",Calibri,Arial,sans-serif;letter-spacing:-.045em;margin:10px 0}.rd-app h2{font-size:clamp(23px,2.4vw,30px);line-height:1.2;letter-spacing:-.03em}.rd-app h3{font-size:20px;line-height:1.3;letter-spacing:-.02em}.rd-meta,.rd-muted,.rd-unknown{color:var(--muted)}.rd-meta{font:12px/1.5 var(--mono)}.rd-tabs{display:flex;gap:6px;flex-wrap:wrap;margin:23px 0}.rd-executive{margin-top:20px;padding:16px 19px;background:var(--soft);border-left:3px solid var(--lime)}.rd-executive h2{font-size:23px;margin-bottom:12px}.rd-kv{display:grid;gap:8px;font-size:13px;min-width:0}.rd-app dl.rd-kv{margin:8px 0}.rd-kv>div{display:grid;grid-template-columns:minmax(110px,29%) minmax(0,1fr);gap:8px 15px}.rd-kv dt{color:var(--muted)}.rd-kv dd{min-width:0}.rd-list{padding-left:19px;margin:6px 0}.rd-list li+li{margin-top:7px}.rd-list p{margin:0}.rd-scope{padding:10px 0 15px;border-bottom:1px solid var(--line)}.rd-scope-group{margin-top:24px;padding-top:18px;border-top:1px solid var(--line)}.rd-group-head,.rd-result-top{display:flex;align-items:baseline;justify-content:space-between;gap:10px 20px;flex-wrap:wrap}.rd-group-head>span,.rd-kind{font:12px/1.4 var(--mono);color:var(--ice)}.rd-result{padding:21px 0;border-bottom:1px solid var(--line)}.rd-result h3{max-width:850px}.rd-value{font:bold clamp(28px,3vw,40px)/1.2 "Arial Narrow",Arial,sans-serif;margin:12px 0 8px;letter-spacing:-.025em}.rd-unit{font:400 16px/1.4 "Segoe UI",Arial,sans-serif;color:var(--muted);letter-spacing:0}.rd-value-text{font:400 16px/1.55 "Segoe UI",Arial,sans-serif;letter-spacing:0;white-space:pre-wrap}.rd-value .rd-unknown{font:400 20px/1.4 "Segoe UI",Arial,sans-serif}.rd-label{display:block;color:var(--muted);font:12px/1.4 var(--mono);margin-bottom:5px}.rd-uncertainty{margin:14px 0;padding:13px 15px;background:linear-gradient(155deg,#192c29,#101b1c);border:1px solid var(--line);border-radius:8px;max-width:760px}.rd-uncertainty strong{font-size:16px}.rd-small{font-size:12px}.rd-interval{position:relative;height:28px;margin-top:8px}.rd-rail{position:absolute;left:0;right:0;top:14px;border-top:1px solid var(--line)}.rd-range{position:absolute;top:12px;height:4px;background:var(--violet)}.rd-point{position:absolute;top:10px;width:9px;height:9px;margin-left:-4px;border-radius:50%;background:var(--lime)}.rd-scale{display:flex;justify-content:space-between;gap:8px;color:var(--muted);font:12px/1.4 var(--mono)}.rd-status,.rd-eligibility{font-size:13px;line-height:1.5;color:var(--muted);margin:7px 0!important}.rd-method{margin:15px 0}.rd-provenance{margin:15px 0;font-size:13px}.rd-locator{display:flex;flex-direction:column;gap:4px;color:var(--muted);margin-top:4px}.rd-source-note{font-size:12px;color:var(--muted);margin:10px 0!important}.rd-warning{margin:14px 0;padding:12px 15px;background:#2b2922;border-left:3px solid var(--warn);font-size:13px;color:var(--warn)}.rd-warning-text{color:var(--warn)}.rd-notes{margin:14px 0;color:var(--muted);font-size:13px}.rd-missing{margin-top:18px}.rd-details{margin:14px 0 0;padding:0;border:0;border-top:1px solid var(--line)}.rd-details summary{padding:12px 0;color:var(--ice);font-size:14px;cursor:pointer;list-style:none;display:flex;gap:9px}.rd-details summary::before{content:'+'}.rd-details[open] summary::before{content:'−'}.rd-details summary::-webkit-details-marker{display:none}.rd-details>p{margin:8px 0}.rd-app code,.rd-app pre{font:12px/1.6 var(--mono);color:var(--muted);background:transparent;overflow-wrap:anywhere;white-space:pre-wrap;margin:5px 0}.rd-app code{display:inline}.rd-app pre{display:block}.rd-source{padding:22px 0;border-bottom:1px solid var(--line)}.rd-source-links{display:flex;flex-wrap:wrap;gap:7px 15px;font-size:14px;margin-top:12px}.rd-empty{color:var(--muted);padding:22px 0}.rd-app footer{margin-top:28px;padding:19px 0 28px;border-top:1px solid var(--line);font:12px/1.6 var(--mono);color:var(--muted)}
@media(max-width:600px){.rd-kv>div{grid-template-columns:1fr;gap:3px}.rd-app button{min-height:44px}.rd-tabs{display:grid;grid-template-columns:1fr 1fr}.rd-executive{padding:13px}.rd-head{padding:13px 0}.rd-uncertainty{padding:12px}.rd-group-head{align-items:flex-start}}
.rd-summary-count,.rd-section-count,.rd-print-policy{font-size:13px;color:var(--muted);margin:15px 0!important}.rd-run-summary{margin:12px 0}.rd-filter{margin:18px 0;padding:14px 0;border-block:1px solid var(--line);font-size:13px}.rd-filter label{display:block;color:var(--muted);margin-bottom:7px}.rd-filter input{display:block;width:100%;max-width:680px;background:#192220;color:var(--ink);border:1px solid #485653;border-radius:4px;padding:10px 12px;font:16px/1.4 "Segoe UI",Arial,sans-serif}.rd-filter p{margin-top:7px;color:var(--muted)}.rd-scope-group{margin:12px 0;border-top:1px solid var(--line);padding:0}.rd-scope-group>summary{cursor:pointer;padding:15px 0;font-size:16px;font-weight:600;color:var(--ice)}.rd-group-passport{padding:10px 14px;background:var(--soft);border-left:2px solid var(--line)}.rd-scope-brief .rd-kv{font-size:12px;gap:4px}.rd-scope-brief .rd-list{margin:0}.rd-scope-brief .rd-list li+li{margin-top:2px}.rd-subgroup{margin-top:18px}.rd-subgroup h3{font-size:17px}.rd-group-method{font-size:12px;color:var(--muted);margin:6px 0 10px!important}.rd-results-table{width:100%;border-collapse:collapse;table-layout:fixed;font-size:13px;line-height:1.45}.rd-results-table th,.rd-results-table td{vertical-align:top;text-align:left;padding:10px 9px;border-bottom:1px solid var(--line);overflow-wrap:anywhere;word-break:normal}.rd-results-table thead th{color:var(--muted);font-size:12px;font-weight:400}.rd-results-table th[scope=row]{font-weight:500}.rd-record-id{display:block;font:11px/1.5 var(--mono);color:var(--muted);margin-top:5px}.rd-cell-value{font-size:16px;font-weight:600;white-space:pre-wrap}.rd-cell-value .rd-unit{font-size:12px;font-weight:400}.rd-cell-value .rd-unknown{font-size:14px;font-weight:400}.rd-interval-text{margin-top:9px;font-size:12px;color:var(--muted)}.rd-interval-text span,.rd-interval-text strong{display:block}.rd-interval-text strong{font-size:14px;font-weight:500;color:var(--ink);margin-top:3px}.rd-ratio-inputs{font-size:12px;margin-top:8px}.rd-ratio-inputs .rd-kv>div{grid-template-columns:1fr;gap:1px}.rd-ratio-inputs .rd-kv{font-size:11px}.rd-note-links{margin-top:7px;font-size:12px}.rd-detail-row td{padding:0 9px 5px}.rd-detail-row details{margin:0;border:0}.rd-detail-row details>summary{font-size:12px;padding:8px 0}.rd-detail-row .rd-kv{font-size:12px}.rd-catalog-entry{padding:12px 0;border-bottom:1px solid var(--line);font-size:13px}.rd-catalog-entry>strong{display:block;font:12px/1.6 var(--mono);color:var(--ice);margin-bottom:6px}.rd-note-catalog,.rd-method-catalog{margin:20px 0 30px}.rd-catalog-heading{margin-top:30px!important}.rd-source h3{font-size:17px}.rd-source{padding:15px 0}.rd-source .rd-kv{font-size:12px}
@media(max-width:600px){.rd-results-table,.rd-results-table tbody,.rd-results-table tr,.rd-results-table th,.rd-results-table td{display:block;width:100%}.rd-results-table colgroup,.rd-results-table thead{display:none}.rd-results-table th,.rd-results-table td{border-bottom:0;padding:5px 0}.rd-results-table .rd-data-row{border-top:1px solid var(--line);padding:12px 0 4px}.rd-results-table .rd-detail-row{padding-bottom:10px}.rd-results-table td:nth-child(4)::before{content:'Источники: ';color:var(--muted)}.rd-results-table .rd-detail-row td::before{content:none}.rd-group-passport{padding:9px}.rd-scope-brief .rd-kv>div{grid-template-columns:1fr}.rd-cell-value{font-size:18px}}
.rd-print-results,.rd-print-only{display:none}.rd-validation-catalog{margin:20px 0 30px}.rd-source-group{margin:20px 0 28px;padding-top:15px;border-top:1px solid var(--line)}.rd-source-group h3{font-size:18px}.rd-source-table{width:100%;border-collapse:collapse;table-layout:fixed;margin:14px 0;font-size:12px}.rd-source-table th,.rd-source-table td{padding:9px 10px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.rd-source-table th:first-child{width:85px}.rd-source-table thead th{font-weight:400;color:var(--muted)}.rd-source-table details{margin:7px 0 0}.rd-source-table details summary{font-size:12px;padding:5px 0}.rd-source-table th[scope=row]{font-family:var(--mono)}
@media print{@page{size:A4;margin:14mm}html{color-scheme:light}body{margin:0;background:white}.rd-app{--bg:#fff;--panel:#fff;--soft:#f1f5f2;--ink:#182320;--muted:#42554b;--lime:#355523;--ice:#244c70;--violet:#645780;--warn:#79451e;--line:#b8c6be;width:182mm;max-width:100%;padding:0;background:white;color:var(--ink);font-size:11pt}.rd-head{min-height:36px}.rd-app main{padding-top:15px}.rd-app h1{font-size:27pt}.rd-app h2{font-size:19pt}.rd-app h3{font-size:14pt}.rd-tabs{display:none}.rd-app [data-panel],.rd-app [data-panel][hidden]{display:block!important}.rd-section:not(#rd-results){break-before:page;padding-top:10px}.rd-kv>div{grid-template-columns:minmax(110px,29%) minmax(0,1fr)}.rd-executive,.rd-warning,.rd-uncertainty{background:#f6f7f3;border-radius:0;print-color-adjust:exact;-webkit-print-color-adjust:exact}.rd-warning{background:#f6efe7}.rd-uncertainty{break-inside:avoid}.rd-source{break-inside:avoid}.rd-result-top,.rd-group-head,h1,h2,h3{break-after:avoid}.rd-kv>div{break-inside:avoid}.rd-range,.rd-point{print-color-adjust:exact;-webkit-print-color-adjust:exact}.rd-app footer{padding-bottom:0}.rd-app code,.rd-app pre,.rd-label,.rd-scale,.rd-meta,.rd-kind{font-size:9pt}}
@media print{.rd-filter,.rd-detail-row,.rd-app [data-technical]{display:none!important}.rd-scope-group{margin:9px 0;border-top:1px solid var(--line);break-inside:auto}.rd-scope-group>summary{display:block;padding:7px 0;font-size:10pt;break-after:avoid}.rd-group-passport{background:#f5f7f4;padding:6px 9px;print-color-adjust:exact;-webkit-print-color-adjust:exact}.rd-scope-brief .rd-kv{font-size:8.5pt;gap:2px}.rd-scope-brief .rd-kv>div{grid-template-columns:95px minmax(0,1fr);gap:8px}.rd-scope-brief .rd-kv>div .rd-kv>div{grid-template-columns:80px minmax(0,1fr)}.rd-subgroup{margin-top:10px}.rd-subgroup h3{font-size:10pt}.rd-group-method{font-size:8.5pt;line-height:1.4;margin:3px 0 6px!important}.rd-results-table{display:table;width:100%;font-size:9pt;table-layout:fixed}.rd-results-table tbody{display:table-row-group}.rd-results-table tr{display:table-row;break-inside:avoid}.rd-results-table th,.rd-results-table td{display:table-cell;width:auto;padding:6px 5px}.rd-results-table thead{display:table-header-group}.rd-results-table thead th{font-size:8.5pt}.rd-results-table colgroup{display:table-column-group}.rd-results-table .rd-data-row{padding:0}.rd-results-table td::before{content:none!important}.rd-cell-value{font-size:10pt}.rd-cell-value .rd-unit,.rd-cell-value .rd-unknown,.rd-record-id,.rd-note-links,.rd-interval-text,.rd-ratio-inputs .rd-kv,.rd-small{font-size:8.5pt}.rd-interval-text strong{font-size:9.5pt}.rd-eligibility{font-size:9pt}.rd-ratio-inputs .rd-kv>div{grid-template-columns:1fr;gap:0}.rd-print-policy,.rd-section-count,.rd-summary-count{font-size:9pt}.rd-catalog-entry{font-size:9pt;break-inside:avoid;padding:7px 0}.rd-catalog-entry>strong,.rd-source .rd-kv,.rd-source-note{font-size:8.5pt}.rd-source h3{font-size:10pt}.rd-source{padding:8px 0}.rd-source-links{font-size:9pt}.rd-kv>div{break-inside:auto}}
@media print{.rd-screen-results{display:none!important}.rd-print-results,.rd-print-only{display:block}.rd-print-legend{font-size:8.5pt;line-height:1.4;margin:8px 0 12px!important}.rd-print-table,.rd-scope-table{border-collapse:collapse;width:100%;table-layout:fixed;font-size:8.5pt;line-height:1.3}.rd-print-table thead,.rd-scope-table thead{display:table-header-group}.rd-print-table th,.rd-print-table td,.rd-scope-table th,.rd-scope-table td{padding:5px 4px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;overflow-wrap:anywhere}.rd-print-table th[scope=row]{font-weight:400}.rd-print-table tr,.rd-scope-table tr{break-inside:avoid}.rd-print-table .rd-unit{font-size:8.5pt;line-height:1.3}.rd-print-value{font-size:9pt}.rd-print-interval{margin-top:3px}.rd-print-interval-note{color:var(--muted);font-size:8.5pt}.rd-print-table td div{margin-top:3px}.rd-scope-table th:first-child{width:100px}.rd-scope-table .rd-small{font-size:8.5pt;font-weight:400}.rd-scope-catalog{break-before:page;margin-top:12px}.rd-scope-catalog>h3{margin-bottom:10px}.rd-scope-table .rd-scope-brief .rd-kv{font-size:8.5pt;line-height:1.3;margin:0!important;gap:1px}.rd-scope-table .rd-scope-brief .rd-kv>div{grid-template-columns:85px minmax(0,1fr)}.rd-source-group{padding:8px 0;margin:12px 0;break-inside:auto}.rd-source-group h3{font-size:10pt}.rd-source-group>.rd-kv{font-size:8.5pt}.rd-source-table{font-size:8.5pt;line-height:1.3}.rd-source-table th,.rd-source-table td{padding:5px 6px}.rd-source-table th:first-child{width:50px}.rd-source-table thead{display:table-header-group}.rd-source-table tr{break-inside:avoid}.rd-source-table .rd-source{padding:0}.rd-validation-catalog .rd-catalog-entry .rd-kv{font-size:9pt}}
'''

_JS = r'''
(()=>{
 const root=document.getElementById('radar-result-view');
 if(!root)return;
 let active='results',printState=null;
 const buttons=[...root.querySelectorAll('[data-section]')];
 const panels=[...root.querySelectorAll('[data-panel]')];
 const groups=[...root.querySelectorAll('[data-scope-group]')];
 const subgroups=[...root.querySelectorAll('[data-subgroup]')];
 const rows=[...root.querySelectorAll('.rd-data-row')];
 const filter=document.getElementById('rd-filter'),count=document.getElementById('rd-match-count');
 const normalize=value=>value.toLocaleLowerCase().replace(/\s+/g,' ').trim();
 const searchRows=rows.map(row=>({row,detail:row.nextElementSibling,text:normalize(row.textContent+' '+row.nextElementSibling.textContent+' '+row.closest('[data-scope-group]').querySelector('.rd-group-passport').textContent+' '+row.closest('[data-subgroup]').querySelector('.rd-group-method').textContent)}));
 function activate(section){active=section;buttons.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.section===section)));panels.forEach(p=>p.hidden=p.dataset.panel!==section);}
 buttons.forEach(b=>b.addEventListener('click',()=>activate(b.dataset.section)));
 root.querySelectorAll('a[href^="#source-"],a[href^="#note-"],a[href^="#method-"],a[href^="#validation-"]').forEach(a=>a.addEventListener('click',()=>activate('sources')));
 filter.addEventListener('input',()=>{const query=normalize(filter.value);let n=0;searchRows.forEach(item=>{const show=!query||item.text.includes(query);item.row.hidden=!show;item.detail.hidden=!show;if(show)n++;});subgroups.forEach(g=>g.hidden=![...g.querySelectorAll('.rd-data-row')].some(r=>!r.hidden));groups.forEach(g=>{g.hidden=![...g.querySelectorAll('.rd-data-row')].some(r=>!r.hidden);if(query&&!g.hidden)g.open=true;});count.textContent='Результатов в выборке: '+n+' из '+rows.length+'.';});
 window.addEventListener('beforeprint',()=>{if(printState)return;const hiddenElements=[...panels,...groups,...subgroups,...rows,...root.querySelectorAll('.rd-detail-row')];printState={active,hidden:hiddenElements.map(e=>[e,e.hidden]),details:[...root.querySelectorAll('details')].map(e=>[e,e.open])};hiddenElements.forEach(e=>e.hidden=false);root.querySelectorAll('details').forEach(e=>e.open=true);});
 window.addEventListener('afterprint',()=>{if(!printState)return;const saved=printState;printState=null;saved.hidden.forEach(([e,hidden])=>e.hidden=hidden);saved.details.forEach(([e,open])=>e.open=open);activate(saved.active);});
})();
'''
