"""Prepare a public-source research brief from an existing issue, without a network call."""
from datetime import date
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import decision_hub
import query_engine
import query_indications


_NCT = re.compile(r'NCT[0-9]{8}')
_KEY = re.compile(r'[a-f0-9]{18}')
_PUBLIC_HOSTS = {
    'clinicaltrials.gov', 'pubmed.ncbi.nlm.nih.gov', 'pmc.ncbi.nlm.nih.gov',
    'www.cancer.gov', 'www.fda.gov', 'www.accessdata.fda.gov', 'accessdata.fda.gov',
    'www.ema.europa.eu', 'www.pmda.go.jp', 'www.nmpa.gov.cn', 'english.nmpa.gov.cn',
    'jrct.mhlw.go.jp', 'euclinicaltrials.eu', 'ctis.eu', 'europepmc.org',
    'doi.org', 'jitc.bmj.com', 'gco.iarc.who.int',
}
_INLINE_LINKS = 36


def public_url(value):
    """Keep record URLs and the public Drugs@FDA application identifier only."""
    if not isinstance(value, str) or len(value) > 1800 or re.search(r'[\s\\\x00-\x1f]', value):
        return ''
    try:
        part = urlsplit(value)
        if part.scheme != 'https' or part.hostname not in _PUBLIC_HOSTS or part.username or part.password or part.port:
            return ''
        query = ''
        if part.hostname in {'www.accessdata.fda.gov', 'accessdata.fda.gov'} and part.path.endswith('/index.cfm'):
            args = parse_qs(part.query)
            number = args.get('ApplNo', args.get('applno', ['']))[0]
            if re.fullmatch(r'\d{1,6}', number):
                query = urlencode({'event': 'overview.process', 'ApplNo': number})
            elif part.query:
                return ''
        elif part.query and part.path in ('', '/'):
            return ''
        return urlunsplit(('https', part.hostname, part.path, query, ''))
    except ValueError:
        return ''


def _text(value, limit=180):
    return ' '.join(value.split())[:limit] if isinstance(value, str) else ''


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return ''


def _brief(question, state, card=None):
    spec = question.get('query_spec') or question.get('params') or {}
    cutoff = _day(spec.get('end')) or _day(question.get('created'))
    start = _day(spec.get('start'))
    countries = [x for x in spec.get('countries', []) if isinstance(x, str) and re.fullmatch('[A-Z]{2}', x)]
    scope = (card or {}).get('research_scope') or {}
    topic = query_indications.canonical(str(spec.get('indication') or spec.get('text') or '')) or ''
    refs = {}

    def add(url, label, relation):
        url = public_url(url)
        if url:
            refs.setdefault(url, {'url': url, 'title': _text(label) or urlsplit(url).hostname, 'relation': relation})

    def add_nct(candidate):
        if isinstance(candidate, str) and _NCT.fullmatch(candidate):
            add('https://clinicaltrials.gov/study/' + candidate, candidate, 'Протокол исследования')

    def add_paper(paper, relation):
        url = public_url(paper.get('url'))
        pmid, doi = str(paper.get('pmid') or ''), str(paper.get('doi') or '')
        if not url and re.fullmatch(r'[1-9]\d{0,8}', pmid):
            url = 'https://pubmed.ncbi.nlm.nih.gov/' + pmid + '/'
        if not url and re.fullmatch(r'10\.\d{4,9}/[-._;()/:A-Z0-9]+', doi, re.I):
            url = 'https://doi.org/' + doi
        add(url, paper.get('title'), relation)

    profiles = question.get('profiles') or []
    if card is not None:
        for nct in card.get('ncts', []):
            add_nct(nct)
        literature = card.get('papers') or {}
        for paper in literature.get('protocol_papers', []):
            add_paper(paper, 'Публикация с номером протокола')
        for paper in literature.get('papers', []):
            add_paper(paper, 'Публикация с номером протокола' if paper.get('matched_ncts') else 'Литература для проверки соответствия')
        for source in scope.get('sources', []):
            add(source.get('url'), source.get('source_record_id') or source.get('source'), 'Запись источника')
        for section in (card.get('industry') or {}).values():
            if isinstance(section, dict):
                for source in section.get('sources') or []:
                    if isinstance(source, dict):
                        add(source.get('url'), source.get('title'), 'Отраслевой источник')
    else:
        for item in question.get('items', []):
            add_nct(item.get('nct'))
            add(item.get('url'), item.get('source_record_id') or item.get('source'), 'Запись источника')
        for profile in profiles:
            for source in profile.get('sources', []):
                add(source.get('url'), source.get('label'), 'Публичный источник досье')

    name = _text(card.get('name')) if card is not None else ''
    if not name and len(profiles) == 1 and card is None:
        name = _text(profiles[0].get('name'))
    lines = ['Подготовь проверяемое исследовательское досье по открытым источникам.']
    if name:
        lines.append('Кандидат или схема — ' + name + '.')
    if topic:
        lines.append('Показание — ' + topic + '.')
    if start and cutoff:
        lines.append(f'Окно отбора событий — {start} … {cutoff}. Более ранние публикации используй для контекста.')
    if cutoff:
        lines.append('Дата среза для выводов — ' + cutoff + '.')
    if countries:
        lines.append('Территории отбора — ' + ', '.join(countries) + '. Российский рынок разбери отдельно.')
    if card is not None and (scope.get('protocol_checks') or {}):
        lines.append('В досье есть противоречие в протоколе. Найди независимое датированное подтверждение проведения исследования.')
    if card is not None:
        for item in (card.get('papers') or {}).get('reported_observations') or []:
            n, total = item.get('numerator'), item.get('denominator')
            source = public_url(item.get('url'))
            if (item.get('applicability') != 'protocol_reported' or item.get('nct') not in card.get('ncts', [])
                    or type(n) is not int or type(total) is not int or total <= 0 or not 0 <= n <= total
                    or not source or not _day(item.get('date')) or (cutoff and _day(item['date']) > cutoff)):
                continue
            add(source, item.get('source_locator'), 'Сообщение исследователей')
            lines.append(f"Проверь описательное наблюдение авторов по {item['nct']}: {_text(item.get('label'))} — "
                         f"{n}/{total}. {_text(item.get('population'))}. {_text(item.get('source_locator'))}. {source}")
    if card is None and state.get('total') is not None:
        lines.append(f"В выпуске {state.get('done', 0)} готовых досье из {state['total']}.")
    lines += [
        'Для каждого кандидата сопоставь названия, исследования, показание, когорту и роль в схеме. Найди первичные статьи, приложения, отрицательные и прекращённые исследования. Укажи базы, запросы и границы поиска.',
        'Для каждого вывода приведи источник и дату, группы сравнения, знаменатели, эффект, интервал и данные о безопасности, если они опубликованы. Раздели результаты отдельного препарата, комбинации и всего исследования.',
        'Проверь альтернативы, статус регистрации и права по территории. Для России оцени популяцию и экономику только при наличии исходных данных. Пометь проверяемые допущения сценариев, покажи чувствительность и факт, который изменил бы решение.',
    ]
    sources = list(refs.values())
    if sources:
        lines.append('Источники для начала поиска')
        for ref in sources[:_INLINE_LINKS]:
            lines.append(f"{ref['relation']} — {ref['url']}")
    else:
        lines.append('В этом выпуске пока нет публичных ссылок для сверки. Начни с поиска протоколов и первичных работ.')
    if len(sources) > _INLINE_LINKS:
        lines.append(f'В коротком задании {_INLINE_LINKS} из {len(sources)} ссылок. Полный список доступен в файле задания Pharma Radar.')
    prompt = '\n'.join(lines)
    markdown = prompt
    if len(sources) > _INLINE_LINKS:
        markdown += '\n\nОставшиеся публичные источники\n' + '\n'.join(
            f"{ref['relation']} — {ref['url']}" for ref in sources[_INLINE_LINKS:])
    return {'prompt': prompt, 'markdown': markdown, 'sources': sources, 'as_of': cutoff,
            'mode': 'manual', 'scope': 'candidate' if card is not None else 'question',
            'source_count': len(sources), 'inline_sources': min(_INLINE_LINKS, len(sources))}


def prepare(body):
    question = query_engine.read(body.get('id'))
    folder = decision_hub.ledger(question['id'])
    status_path = folder / 'status.json'
    state = json.loads(status_path.read_text()) if status_path.exists() else {}
    key = body.get('key')
    card = None
    if key is not None:
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ValueError('Некорректный ключ досье.')
        if not any(row.get('key') == key for row in state.get('rows', [])):
            raise ValueError('Досье отсутствует в этом выпуске.')
        card = json.loads((folder / (key + '.json')).read_text())
    return _brief(question, state, card)
