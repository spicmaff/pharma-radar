"""Independent consistency review of a dossier snapshot. No network or scoring calls.
paired and supported count analyses in the selected study only. Supported means
a named contrast with an estimate and a coherent interval, never a benefit.
"""
import clinical_arm_scope as arm_scope
from datetime import date
import math
import re
from urllib.parse import urlsplit


def _obj(v):
    return v if isinstance(v, dict) else {}


def _list(v):
    return v if isinstance(v, list) else []


def _rows(v):
    return [x for x in _list(v) if isinstance(x, dict)]


def _num(v):
    if type(v) not in (int, float, str):
        return None
    try:
        x = float(str(v).strip().replace(',', '.'))
        return x if math.isfinite(x) else None
    except (ValueError, OverflowError):
        return None


def _date(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _url(v):
    try:
        u = urlsplit(str(v))
        return u if u.scheme in ('http', 'https') and u.hostname else None
    except ValueError:
        return None


def review(dossier):
    a = _obj(dossier)
    t = _obj(a.get('triage'))
    k = str(t.get('study') or '').strip().upper()
    studies = {str(c['nct']).strip().upper(): c for c in _rows(a.get('clinical')) if c.get('nct')}
    c = studies.get(k, {})
    m = _obj(c.get('metrics'))
    findings = []

    def add(code, domain, severity, text, action, nct=k):
        findings.append(dict(code=code, domain=domain, severity=severity, text=text, action=action, nct=nct))

    if not c:
        add('study_missing', 'Реестр', 'gap', 'В досье нет таблиц выбранного протокола.' if k else 'Опорное исследование не выбрано.',
            'Сопоставить продукт, показание и номер протокола.')
    else:
        urls = [_url(x.get('url')) for x in _rows(c.get('sources'))]
        ids = {v.upper() for u in urls if u and u.hostname in ('clinicaltrials.gov','www.clinicaltrials.gov')
               for v in re.findall(r'\bNCT\d{8}\b', u.path, re.I)}
        if ids and k not in ids:
            add('source_mismatch', 'Реестр', 'conflict', 'Ссылки ведут к другим протоколам — '+', '.join(sorted(ids))+'.',
                'Исправить привязку источника и повторить извлечение.')
        elif not ids:
            add('registry_link', 'Реестр', 'gap', 'В клиническом блоке нет проверяемой ссылки на протокол.',
                'Добавить ссылку на запись реестра для сверки исходов.')
        roles = {x.strip().upper() for v in [c.get('role'), m.get('role'), _obj(a.get('roles')).get(k), *_list(c.get('roles'))]
                 for x in str(v or '').split('/')} - {'', 'UNKNOWN'}
        control = bool(roles & {'NO_INTERVENTION','ACTIVE_COMPARATOR','PLACEBO_COMPARATOR','SHAM_COMPARATOR'})
        if 'EXPERIMENTAL' in roles and control:
            add('mixed_roles','Идентичность','gap','Одно название связано и с контролем, и с экспериментальной группой.',
                'Сверить названия, дозировки и состав каждой группы.')
        elif roles != {'EXPERIMENTAL'}:
            add('role','Идентичность','gap','Самостоятельная экспериментальная роль не подтверждена.',
                'Проверить вмешательство по группам протокола.')
        if c.get('status_trial') in ('TERMINATED','WITHDRAWN','SUSPENDED'):
            add('stopped','Реестр','caution','В реестре исследование остановлено или отозвано. '+('Причина — '+c['why_stopped']+'.' if c.get('why_stopped') else ''),
                'Выяснить причину и проверить полноту опубликованных данных.')

    scope = arm_scope.dossier_scope(a, c)
    if c and not scope:
        add('arm_scope','Атрибуция','gap','Для кандидата не подтверждена связь групп результата с группами протокола.',
            'Повторить извлечение из датированной записи и проверить состав каждой группы.')
    paired = supported = invalid = unresolved = 0
    combo = bool(t.get('combined'))
    posted = [o for o in _rows(c.get('primary')) if o.get('reporting') == 'POSTED']
    for o in posted:
        groups = _obj(o.get('groups'))
        mapping = arm_scope.group_arms(groups, scope, o.get("group_descriptions"))
        combo |= bool(o.get('regimen_analyses'))
        for z in _rows(o.get('analyses')):
            ids = _list(z.get('groupIds'))
            if len(ids) != 2:
                continue
            names = [str(groups.get(i) or '').strip().casefold() for i in ids if isinstance(i,str) and i.strip()]
            if len(names) != 2 or not all(names) or names[0] == names[1]:
                unresolved += 1
                continue
            if not arm_scope.product_pair(z, mapping):
                unresolved += 1
                continue
            paired += 1
            combo |= any(re.search(r'\bplus\b|\w\s*\+\s*[a-zа-я]|комбинаци', s) is not None for s in names)
            lo, hi = (_num(z.get(key)) for key in ('ciLowerLimit','ciUpperLimit'))
            if lo is not None and hi is not None and lo > hi:
                invalid += 1
            elif o.get('title') and arm_scope.has_interval(z):
                supported += 1
    if combo:
        if supported:
            add('component','Атрибуция','caution','В протоколе есть прямое сравнение препарата с интервалом. Другие группы содержат комбинации.',
                'Для каждого результата сверить конкретные группы и популяцию анализа.')
        else:
            add('component','Атрибуция','gap','Для сравнений многокомпонентных схем вклад выбранного вещества отдельно не подтверждён.',
                'Найти сравнение, в котором различается только выбранный компонент.')
    if invalid:
        add('interval_order','Исходы','conflict',f'Нижняя граница интервала выше верхней в {invalid} сравнениях.',
            'Сверить границы с таблицей исхода.')
    if unresolved:
        add('arm_mapping','Исходы','gap',f'Не удалось различить группы в {unresolved} парных анализах.',
            'Сопоставить идентификаторы с названиями групп в той же таблице.')
    if c and not supported:
        add('effect','Исходы','gap','Нет парной оценки первичного исхода с проверяемым двусторонним интервалом.' if posted else 'Нет опубликованных таблиц первичных исходов в досье.',
            'Проверить первичный отчёт, группы, меру эффекта и границы интервала.')
    if supported:
        add('interpretation','Исходы','caution',f'Из {paired} парных сравнений у {supported} есть оценка с интервалом. Преимущество не установлено.',
            'Сверить референсную группу, направление шкалы, гипотезу и поправки на множественность.')
    if c and m.get('randomized') is not True:
        add('design','Дизайн','gap','Рандомизация не подтверждена в досье.','Сверить способ распределения участников и возможные источники смещения.')
    if c and type(m.get('primary_planned')) is int and m['primary_planned'] > len(posted):
        add('incomplete','Исходы','gap',f"Заявлено первичных исходов — {m['primary_planned']}, опубликованных таблиц в досье — {len(posted)}.",
            'Сопоставить названия и сроки исходов с протоколом. Одна таблица может включать несколько исходов.')
    if c:
        counts = [(g.get('seriousNumAffected'),g.get('seriousNumAtRisk')) for g in arm_scope.product_safety(c, scope)]
        counts = [(x,y) for x,y in counts if type(x) is int and type(y) is int]
        if any(x < 0 or y < 0 or x > y for x,y in counts):
            add('sae_counts','Безопасность','conflict','Есть несовместимые числитель и знаменатель серьёзных событий.',
                'Сверить число участников с событиями и размер группы риска.')
        if not any(0 <= x <= y and y > 0 for x,y in counts):
            add('sae_missing','Безопасность','gap','Нет проверяемой доли участников с серьёзными событиями.',
                'Получить числители, знаменатели и период наблюдения по группам.')

    papers = _obj(a.get('papers'))
    cutoff = _date(papers.get('cutoff'))
    linked = set()
    future = False
    for p in _rows(papers.get('papers')):
        if not k or k not in _list(p.get('matched_ncts')):
            continue
        day = _date(p.get('date'))
        if cutoff and day and day > cutoff:
            future = True
        elif day and _url(p.get('url')):
            linked.add(str(p.get('pmid') or p['url']))
    if future:
        add('cutoff','Публикации','conflict','Связанная публикация датирована позже среза и исключена из подсчёта.',
            'Проверить дату первой публикации и дату среза.')
    if k and not linked:
        add('paper','Публикации','gap','Поиск публикаций недоступен.' if papers.get('status') == 'unavailable' else 'В выборке нет датированной статьи со ссылкой и номером выбранного протокола.',
            'Проверить первичный отчёт по номеру протокола и синонимам продукта.')
    elif linked:
        add('replication','Публикации','caution',f'Связанных публикаций — {len(linked)}. Совпадение номера протокола не доказывает независимую репликацию.',
            'Сверить состав выборок, даты и идентификаторы других исследований.')

    ind = _obj(a.get('industry'))
    def field(section, key):
        return _obj(_obj(ind.get(section)).get('metrics')).get(key)
    missing = [label for section,key,label in [('rights','rf_fto','свобода действий в РФ'),('regulatory','rf_registered','регистрация в РФ'),
               ('production','site_confirmed','площадка'),('production','capacity_confirmed','мощности')] if field(section,key) is not True]
    if missing:
        add('local','Реализация','gap','Требуют проверки — '+', '.join(missing)+'.',
            'Сверить документы по конкретной форме продукта, показанию и территории.', '')
    quality = _obj(_obj(a.get('economics')).get('quality'))
    if quality.get('verified_market') is not True or quality.get('verified_funding') is not True:
        add('market','Экономика','gap','Документальная проверка рынка и финансирования неполна.',
            'Подтвердить размер целевой группы, чистую цену и источник оплаты.', '')
    policy = _obj(a.get('policy'))
    if policy.get('leader') and _obj(policy.get('disagreement')).get('robust') is False:
        add('sensitivity','Стратегия','caution','Лидер сценариев не прошёл проверку устойчивости.',
            'Сверить пропуски и проверить, при каких весах меняется лидер.', '')
    if t.get('authorized') is True or _obj(policy.get('implementation')).get('allowed') is True:
        if any(f['severity'] != 'caution' for f in findings):
            add('authorization','Стратегия','conflict','В досье указано разрешение при незакрытых вопросах.',
                'Передать расхождения ответственному эксперту.', '')
    order = {'conflict':0,'gap':1,'caution':2}
    findings.sort(key=lambda f: order[f['severity']])
    conflicts, gaps = [sum(f['severity'] == s for f in findings) for s in ('conflict','gap')]
    metrics = dict(studies=len(studies), paired=paired, supported=supported, linked=len(linked), conflicts=conflicts, gaps=gaps)
    summary = (f'Расхождений — {conflicts}, пробелов — {gaps}. ' +
               (f'{k} · парных сравнений с оценкой и интервалом — {supported} из {paired}.' if k else 'Опорный протокол не выбран.'))
    return dict(status='conflict' if conflicts else 'limited' if gaps else 'checked', summary=summary,
                findings=findings, metrics=metrics, product_inference=False, authorized=False)
