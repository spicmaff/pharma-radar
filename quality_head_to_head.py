"""Public, reproducible paired comparison. Building the site never calls a model or a network."""
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
from statistics import median

from checks.quality_pair_benchmark import prompt, score_case


FIXTURES = Path(__file__).with_name('fixtures')
SYSTEMS = {'radar': ('Pharma Radar', 'radar'), 'chatgpt': ('ChatGPT, веб', 'web'),
           'local': ('Qwen, локально', 'local')}
AXES = {'attribution': 'Принадлежность эффекта', 'estimate': 'Оценка и интервал',
        'safety': 'Серьёзные нежелательные явления', 'registry': 'Поля реестра'}
ENCODING = 'o200k_base'
VOCAB_SHA = '446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d'
SOURCES = [
    dict(title='ClinicalTrials.gov · описание полей API', url='https://clinicaltrials.gov/data-api/about-api/study-data-structure'),
    dict(title='Yun и соавт., 2024 · числа, группы сравнения и исход', url='https://proceedings.mlr.press/v252/yun24a.html'),
    dict(title='Yisha и соавт., 2026 · единый запрос, отдельная сессия и проверка первого ответа', url='https://pubmed.ncbi.nlm.nih.gov/41535766/'),
    dict(title='Liang и соавт. · Holistic Evaluation of Language Models', url='https://arxiv.org/abs/2211.09110'),
    dict(title='OpenAI · учёт токенов', url='https://help.openai.com/en/articles/4936856-understanding-and-counting-tokens'),
    dict(title='OpenAI tiktoken · версия 0.12.0', url='https://github.com/openai/tiktoken/tree/0.12.0'),
]


def fingerprint(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def read_optional(path):
    if not path.is_file():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('Ожидается объект JSON.')
        return data, None
    except (OSError, ValueError) as exc:
        return {}, type(exc).__name__


def _integer(value):
    return type(value) is int and value >= 0


def _seconds(value):
    return value if type(value) in (float, int) and math.isfinite(value) and value >= 0 else None


def _timestamp(value):
    try:
        return isinstance(value, str) and datetime.fromisoformat(value.replace('Z', '+00:00')).utcoffset() is not None
    except ValueError:
        return False


def validated_records(capture, prompts):
    """Reject duplicate or unverifiable captures without discarding other valid tasks."""
    rows = capture.get('records', [])
    if not isinstance(rows, list):
        return {}, ['Некорректный список записей']
    ids = Counter(r['task_id'] for r in rows if isinstance(r, dict) and isinstance(r.get('task_id'), str))
    known, errors = {}, []
    for row in rows:
        key = row.get('task_id') if isinstance(row, dict) else None
        if not isinstance(key, str) or key not in prompts:
            errors.append('Неизвестный идентификатор задания')
            continue
        if ids[key] != 1:
            errors.append(key + ' · несколько записей для одного повтора')
            continue
        raw = row.get('raw_answer')
        if (row.get('prompt_sha256') != fingerprint(prompts[key]) or not isinstance(raw, str)
                or row.get('answer_sha256') != fingerprint(raw) or not _timestamp(row.get('captured_at'))):
            errors.append(key + ' · текст, хеш или время фиксации не подтверждены')
            continue
        known[key] = row
    return known, sorted(set(errors))


def _quality(scores):
    by_axis = {}
    for case in scores:
        for field in case['fields']:
            axis = field['axis']
            result = by_axis.setdefault(axis, dict(label=AXES.get(axis, axis), correct=0, total=0))
            result['correct'] += int(field['correct'])
            result['total'] += 1
    total = sum(v['total'] for v in by_axis.values())
    correct = sum(v['correct'] for v in by_axis.values()) if total else None
    return dict(correct=correct, total=total, rate=correct/total if total else None,
                by_axis=list(by_axis.values()), tasks=len(scores), semantic_correct=correct,
                strict_correct=sum(c['strict_correct'] for c in scores) if scores else None,
                initial_correct=sum(c['initial_correct'] for c in scores) if scores else None,
                literal_correct=sum(c['literal_correct'] for c in scores) if scores else None,
                format_ok_tasks=sum(c['format_ok'] for c in scores) if scores else None,
                confirmed_absence=sum(c['confirmed_absence'] for c in scores) if scores else None,
                explicit_unjustified_abstention=sum(c['explicit_unjustified_abstention'] for c in scores) if scores else None,
                missing=sum(c['missing'] for c in scores) if scores else None,
                value_correct=sum(c['value_correct'] for c in scores) if scores else None,
                source_correct=sum(c['source_correct'] for c in scores) if scores else None)


def _observation(row):
    seconds = _seconds(row.get('seconds'))
    repeat = row.get('timing_repeat')
    if not repeat:
        return seconds, [seconds, seconds] if seconds is not None else None, False
    if not isinstance(repeat, dict):
        return None, None, False
    bounds = repeat.get('primary_interval_s')
    bounds_ok = (isinstance(bounds, list) and len(bounds) == 2 and
                 all(_seconds(v) is not None for v in bounds) and bounds[0] <= bounds[1])
    verified = (seconds is not None and _seconds(repeat.get('seconds')) == seconds
                and repeat.get('raw_answer') == row['raw_answer']
                and repeat.get('answer_sha256') == row['answer_sha256']
                and _timestamp(repeat.get('captured_at'))
                and datetime.fromisoformat(repeat['captured_at'].replace('Z', '+00:00')) >=
                    datetime.fromisoformat(row['captured_at'].replace('Z', '+00:00')))
    return seconds if verified else None, bounds if bounds_ok else None, verified


def _timing(capture, records, keys, all_keys):
    observations = [_observation(records[key]) for key in keys]
    seconds = [entry[0] for entry in observations]
    measured = [v for v in seconds if v is not None]
    scope = (capture.get('timing_scope') or capture.get('task_timing_scope') or capture.get('seconds_scope')
             or 'Границы индивидуального измерения не указаны.')
    # A pass clock includes the whole captured batch and cannot stand in for its subset.
    batch = _seconds(capture.get('batch_seconds')) if keys and set(keys) == set(all_keys) and len(capture.get('records', [])) == len(keys) else None
    total = batch
    kind = 'batch_elapsed'
    if batch is not None:
        scope = (capture.get('batch_scope') or 'Измерено время полного прохода.') + ' ' + scope
    elif keys and len(measured) == len(keys):
        total, kind = math.fsum(measured), 'sum_request_intervals'
        scope += ' Итог равен сумме измеренных интервалов задач. Общий секундомер пакета отсутствует.'
    else:
        kind = 'incomplete'
        scope += ' Для итога недостаточно измерений.'
    bounds = [entry[1] for entry in observations]
    repeat_ids = [k for k, entry in zip(keys, observations) if entry[2]]
    primary_sum = None
    if bounds and all(b is not None for b in bounds):
        primary_sum = [math.fsum(b[i] for b in bounds) for i in (0, 1)]
    if repeat_ids and primary_sum:
        interval = '–'.join(f'{v:.2f}'.replace('.', ',') for v in primary_sum)
        scope += f' Сумма длительностей первых ответов лежит в интервале {interval} с.'
    return dict(total_s=total, total_kind=kind, batch_elapsed_s=batch, timed_repeat_ids=repeat_ids,
                primary_sum_interval_s=primary_sum,
                median_s=median(measured) if measured else None, n=len(measured),
                sum_observed_s=math.fsum(measured) if measured else None, scope=scope)


def _token_index(counts):
    if counts.get('encoding') != ENCODING or counts.get('vocab_sha256') != VOCAB_SHA:
        return {}
    rows = counts.get('records', [])
    if not isinstance(rows, list):
        return {}
    index = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = (row.get('system'), row.get('task_id'))
        if not all(isinstance(v, str) for v in key):
            continue
        # A conflicting or duplicated count must never be selected on file order.
        index[key] = None if key in index else row
    return index


def compact_visible_json(raw):
    """Remove only JSON formatting whitespace, preserving string escapes and numeric spelling."""
    try:
        json.loads(raw)
    except (ValueError, RecursionError):
        return None
    kept = []
    quoted = escaped = False
    for ch in raw:
        if quoted:
            kept.append(ch)
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                quoted = False
        elif ch not in ' \t\n\r':
            kept.append(ch)
            quoted = ch == '"'
    return ''.join(kept)


def _tokens(system, records, keys, counts, compact_counts=None):
    visible = []
    for key in keys:
        row = records[key]
        saved = counts.get((system, key))
        if (saved and saved.get('prompt_sha256') == row['prompt_sha256']
                and saved.get('answer_sha256') == row['answer_sha256']
                and _integer(saved.get('visible_input')) and _integer(saved.get('visible_output'))):
            visible.append(saved)
    complete = bool(keys) and len(visible) == len(keys)
    usage = [records[k] for k in keys]
    reported = system != 'chatgpt' and bool(usage) and all(
        _integer(r.get('model_input')) and _integer(r.get('model_output')) for r in usage)
    model_in = sum(r['model_input'] for r in usage) if reported else None
    model_out = sum(r['model_output'] for r in usage) if reported else None
    kind = 'not_exposed' if system == 'chatgpt' else 'unavailable'
    if reported:
        no_calls = (system == 'radar' and model_in + model_out == 0 and
                    all(isinstance(r.get('calls'), dict) and r['calls'].get('llm_calls') == 0 for r in usage))
        kind = 'no_llm_calls' if no_calls else 'measured_usage'
    stripped = complete and all(v.get('input_without_final_lf') == v['visible_input'] for v in visible)
    whitespace_note = (' Замороженный текст включает последний перевод строки. '
                       'Его удаление сохраняет число токенов на каждом задании.' if stripped else '')
    result = dict(model_input=model_in, model_output=model_out,
                model_total=model_in+model_out if reported else None, kind=kind,
                visible_input=sum(v['visible_input'] for v in visible) if complete else None,
                visible_output=sum(v['visible_output'] for v in visible) if complete else None,
                encoding=ENCODING, n=len(visible),
                scope='Для видимых заданий и ответов используется одна кодировка. Длина ответа включает пробелы, оформление и структуру JSON. '
                      + ('Служебные сообщения, внутренние вычисления и фактический расход веб-сервиса неизвестны.'
                         if system == 'chatgpt' else 'Счётчик вызванной модели указан отдельно, если его дал исполнитель.') + whitespace_note)
    if compact_counts and complete:
        compact_total = 0
        for key in keys:
            x = compact_counts.get((system, key))
            raw = records[key]
            compact = compact_visible_json(raw['raw_answer'])
            if (not x or compact is None or x.get('raw_sha256') != raw['answer_sha256'] or
                    x.get('compact_sha256') != fingerprint(compact) or
                    x.get('supplied_tokens') != counts[system, key]['visible_output'] or
                    not _integer(x.get('compact_tokens'))):
                break
            compact_total += x['compact_tokens']
        else:
            result['compact_visible_output'] = compact_total
            result['scope'] += f' При едином компактном JSON число токенов в видимом ответе равно {compact_total}.'
    return result


def dataset_paths(fixtures, group='baseline'):
    base = Path(fixtures)
    if group not in ('baseline', 'retest', 'holdout'):
        raise ValueError('Неизвестный набор сравнения.')
    folder = base if group == 'baseline' else base / ('quality_pair_' + group)
    task_prefix = 'quality_holdout_' if group == 'holdout' else 'quality_pair_'
    paths = dict(tasks=base/(task_prefix+'tasks.json'), gold=base/(task_prefix+'gold.json'),
                 tokens=folder/'quality_pair_tokens.json', compact=folder/'quality_pair_compact_tokens.json')
    for system, (_, tag) in SYSTEMS.items():
        location = base if group == 'retest' and system == 'chatgpt' else folder
        paths[system] = location/f'quality_pair_{tag}.json'
    return paths


def _board(paths, group):
    packet, pack_error = read_optional(paths['tasks'])
    gold, gold_error = read_optional(paths['gold'])
    tasks = packet.get('tasks', [])
    prompts = {t['task_id']: prompt(packet['instructions'], t) for t in tasks}
    rubric = gold.get('records', {})
    cached_counts, count_error = read_optional(paths['tokens'])
    pack_sha = hashlib.sha256(paths['tasks'].read_bytes()).hexdigest() if paths['tasks'].is_file() else None
    gold_sha = hashlib.sha256(paths['gold'].read_bytes()).hexdigest() if paths['gold'].is_file() else None
    if cached_counts.get('task_pack_sha256') != pack_sha:
        cached_counts = {}
    counts = _token_index(cached_counts)
    compact_counts = {}
    if group != 'baseline':
        compact_doc, _ = read_optional(paths['compact'])
        if compact_doc.get('task_pack_sha256') == pack_sha:
            compact_counts = _token_index(compact_doc)
    problems = []
    frozen = packet.get('frozen_utc')
    if group == 'holdout':
        prompt_hashes = gold.get('prompt_sha256', {})
        freeze_ok = (_timestamp(frozen) and gold.get('frozen_utc') == frozen
                     and gold.get('task_pack_sha256') == pack_sha and isinstance(prompt_hashes, dict)
                     and all(prompt_hashes.get(k, prompt_hashes.get(k+'.txt')) == fingerprint(p) for k,p in prompts.items()))
        if not freeze_ok:
            rubric = {}
            problems.append('Проверка времени предфиксации и хешей новых заданий не прошла.')
    if pack_error or gold_error or not tasks or not rubric:
        problems.append('Замороженный пакет заданий или эталон недоступен.')
    if count_error:
        problems.append('Не удалось прочитать сопоставимый токен-счётчик.')
    captures, records, scores, invalid = {}, {}, {}, {}
    systems = [k for k in SYSTEMS if k != 'local' or group == 'baseline' or paths[k].is_file()]
    for system in systems:
        label = SYSTEMS[system][0]
        data, error = read_optional(paths[system])
        captures[system] = data
        records[system], issues = validated_records(data, prompts)
        for tag, actual in (('task_pack_sha256', pack_sha), ('gold_sha256', gold_sha)):
            if data.get(tag) is not None and data[tag] != actual:
                issues.append('Не совпадает хеш зафиксированных заданий или эталона.')
                records[system] = {}
        if group == 'holdout' and _timestamp(frozen):
            freeze_time = datetime.fromisoformat(frozen.replace('Z', '+00:00'))
            for key, row in list(records[system].items()):
                if datetime.fromisoformat(row['captured_at'].replace('Z', '+00:00')) < freeze_time:
                    del records[system][key]
                    issues.append(key+' · ответ зарегистрирован до предфиксации задания.')
        invalid[system] = bool(error or issues)
        if error or issues:
            problems.append(label + ' · ' + (', '.join(issues) or 'ошибка чтения протокола'))
        scores[system] = {t['task_id']: score_case(t, records[system][t['task_id']]['raw_answer'], rubric[t['task_id']])
                          for t in tasks if t['task_id'] in records[system] and t['task_id'] in rubric}

    paired = [k for k in prompts if k in scores['radar'] and k in scores['chatgpt']]
    results = []
    for system in systems:
        label = SYSTEMS[system][0]
        keys = [k for k in paired if k in scores[system]]
        n = len(records[system])
        status = 'complete' if n and n == len(tasks) else 'partial' if n else 'missing'
        if invalid[system]:
            status = 'partial' if n else 'invalid'
        results.append(dict(id=system, label=label, status=status,
            profile=captures[system].get('profile') or 'Профиль исполнения не указан.',
            git_commit=captures[system].get('git_commit'), code_sha256=captures[system].get('code_sha256'),
            tasks_completed=n, tasks_total=len(tasks), quality=_quality([scores[system][k] for k in keys]),
            timing=_timing(captures[system], records[system], keys, prompts),
            tokens=_tokens(system, records[system], keys, counts, compact_counts)))
    pairs = []
    for task in tasks:
        key = task['task_id']
        answers = []
        for system in systems:
            if key not in scores[system]:
                continue
            row, scored = records[system][key], scores[system][key]
            checks = [dict(label=task['questions'][f['key']], passed=f['correct'],
                           key=f['key'], value_ok=f['value_ok'], source_ok=f['source_ok'], missing=f['missing'],
                           confirmed_absence=f['confirmed_absence'],
                           explicit_unjustified_abstention=f['explicit_unjustified_abstention'],
                           expected_value=f['expected_value'], actual_value=f['actual_value'],
                           accepted_sources=f['accepted_sources'], actual_source=f['actual_source'])
                      for f in scored['fields']]
            observed, interval, from_repeat = _observation(row)
            answers.append(dict(system=system, display=row['raw_answer'], correct=scored['correct'], total=scored['total'],
                                seconds=observed, primary_seconds_interval=interval, timed_repeat=from_repeat,
                                timing_note=row.get('notes', ''), captured_at=row['captured_at'],
                                answer_sha256=row['answer_sha256'], format_ok=scored['format_ok'],
                                strict_correct=scored['strict_correct'], initial_correct=scored['initial_correct'],
                                literal_correct=scored['literal_correct'], checks=checks))
        pairs.append(dict(id=key, title=task['candidate']+' · '+task['study_id'],
                          source_url='https://clinicaltrials.gov/study/'+task['study_id'], prompt=prompts[key],
                          prompt_sha256=fingerprint(prompts[key]), paired=key in paired, answers=answers))
    rad, web = results[0]['quality'], results[1]['quality']
    findings = []
    if paired:
        if rad['correct'] == web['correct']:
            findings.append(f"На {len(paired)} общих заданиях результаты равны. Обе системы подтвердили "
                            f"по {rad['correct']} из {rad['total']} фактов с верной ссылкой на поле реестра.")
        else:
            findings.append(f"На {len(paired)} общих заданиях у Pharma Radar {rad['correct']} из {rad['total']} "
                            f"верных фактов со ссылкой, у веб-ChatGPT {web['correct']} из {web['total']}.")
    else:
        findings.append('Общие проверенные ответы Pharma Radar и веб-ChatGPT пока отсутствуют.')
    limits = ['Сравнивается извлечение из переданных фрагментов реестра. Досье целиком, поиск литературы и выбор продукта требуют отдельных испытаний.',
              'Примеры отобраны вручную. Результат относится к этому пакету и указанным версиям систем.',
              'Ключ фактов зафиксирован до ответов. После просмотра локальных и веб-ответов добавлена единая проверка равнозначных путей, именованных чисел и состава групп. Основной содержательный и исходный строгий зачёты доступны для всех систем.',
              'Время описывает конкретные среды и границы измерения. Видимые токены характеризуют объём публичного текста.']
    if group == 'holdout':
        limits[2] = ('К новым записям применена содержательная шкала, уточнённая на исходном наборе. '
                     'Время предфиксации, хеши заданий и эталон проверяются отдельно.')
    if all('compact_visible_output' in r['tokens'] for r in results[:2]):
        first, second = [r['tokens'] for r in results[:2]]
        limits.append(f"При едином компактном JSON число токенов видимого ответа равно {first['compact_visible_output']} "
                      f"у Pharma Radar и {second['compact_visible_output']} у веб-ChatGPT. Удалены только пробелы "
                      "и переводы строк вне строковых значений. Внутренний расход веб-модели неизвестен.")
    repeat = captures['radar'].get('technical_repeat')
    if group != 'baseline' and isinstance(repeat, dict) and repeat.get('answers_identical') is True:
        limits.append('Замер повторён на выпускаемой версии после технической правки. Содержимое ответов совпало с первым замером.')
    return dict(title='Сопоставление на одних и тех же записях', as_of=max((t['as_of'] for t in tasks),default=None),
                protocol='Каждая система получает один и тот же публичный фрагмент и вопросы. '
                         'Для зачёта требуются и верное значение, и точный источник. '
                         'Явно указанное отсутствие данных оценивается по эталону.',
                pair_definition=('Пара — один зафиксированный текст задания и по одному проверяемому ответу Pharma Radar и веб-ChatGPT.'
                                 + (' Локальная модель показана отдельно на доступном подмножестве тех же пар.' if 'local' in systems else '')),
                results=results, pairs=pairs, takeaways=findings, limits=limits+problems, sources=list(SOURCES),
                provenance=dict(task_pack_sha256=pack_sha, gold_sha256=gold_sha, frozen_utc=frozen))


FOLLOWUP_GROUPS = {
    'retest': ('Исправленная версия на известных задачах',
               'Повтор тех же четырёх случаев после разбора ошибок. Веб-ответы взяты из исходного замера.'),
    'holdout': ('Новые контрольные задачи',
                'Отдельный набор регистрационных записей. Каждая сторона получает тот же текст нового задания.')
}


def build(fixtures=None):
    base = Path(fixtures) if fixtures else FIXTURES
    result = _board(dataset_paths(base), 'baseline')
    original = {p['source_url'] for p in result['pairs']}
    groups = []
    for group, (title, description) in FOLLOWUP_GROUPS.items():
        paths = dataset_paths(base, group)
        if not paths['radar'].is_file() or not paths['chatgpt'].is_file():
            continue
        board = _board(paths, group)
        if not any(p['paired'] for p in board['pairs']):
            continue
        if group == 'holdout' and original.intersection(p['source_url'] for p in board['pairs']):
            result['limits'].append('Новые контрольные задачи содержат запись исходного набора. Сводка контроля приостановлена.')
            continue
        board.update(id=group, title=title, description=description)
        groups.append(board)
    if groups:
        result['iteration'] = dict(title='Проверка следующей версии',
            description='Повтор знакомых случаев проверяет исправление. Новые задачи оцениваются отдельно.',
            groups=groups, limits=['Для каждого набора указан собственный знаменатель.'])
    return result
