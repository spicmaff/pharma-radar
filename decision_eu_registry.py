"""Read the EMA human medicines catalogue once and match a whole product to its EPAR."""
from datetime import date, datetime, timezone
from functools import lru_cache
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import unicodedata
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import store


FEED = 'https://www.ema.europa.eu/en/documents/report/medicines-output-medicines_json-report_en.json'
GUIDE = 'https://www.ema.europa.eu/en/about-us/about-website/download-website-data-json-data-format'
REVIEW = 'Централизованные процедуры ЕС. Сведения относятся к целому продукту. Показание, линию терапии и форму следует сверить с EPAR.'
_LOCK = threading.Lock()
_RETRY_AFTER = {}


def _key(value):
    norm = unicodedata.normalize('NFKC', str(value or '')).casefold()
    return ' '.join(norm.replace('‑', '-').replace('–', '-').split())


def _identity_keys(value):
    term = _key(value)
    if not term or term in {'placebo', 'na', 'unknown', 'none'}:
        return ()
    parts = [v.strip() for v in re.split(r'\s*(?:;|\+)\s*|\s+and\s+', term)]
    if len(parts) > 1 and all(parts):
        return (term, 'combination:' + '|'.join(sorted(parts)))
    return (term,)


def _date(value):
    try:
        return datetime.strptime(value, '%d/%m/%Y').date().isoformat()
    except (ValueError, TypeError):
        return None


def _parse(payload):
    rows, meta = payload['data'], payload['meta']
    stamp = datetime.fromisoformat(meta['timestamp'].replace('Z', '+00:00')).astimezone(timezone.utc)
    if not isinstance(rows, list) or not rows or len(rows) != meta['total_records']:
        raise ValueError('Неполная выгрузка EMA')
    human = []
    for row in rows:
        if row.get('category') != 'Human':
            continue
        url = row.get('medicine_url') or ''
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc != 'www.ema.europa.eu' or '/medicines/human/' not in parsed.path:
            continue
        human.append(dict(number=row.get('ema_product_number'), name=row.get('name_of_medicine'),
                          inn=row.get('international_non_proprietary_name_common_name'),
                          active_substances=row.get('active_substance'), status=row.get('medicine_status'),
                          atc=row.get('atc_code_human'), therapeutic_areas=(row.get('therapeutic_area_mesh') or '').split(';') if row.get('therapeutic_area_mesh') else [],
                          authorisation_date=_date(row.get('marketing_authorisation_date')),
                          refusal_date=_date(row.get('refusal_of_marketing_authorisation_date')),
                          withdrawal_date=_date(row.get('withdrawal_expiry_revocation_lapse_of_marketing_authorisation_date') or row.get('withdrawal_of_application_date')),
                          last_updated=_date(row.get('last_updated_date')), url=url))
    if not human:
        raise ValueError('Нет записей медицинских препаратов')
    return {'as_of': stamp.date().isoformat(), 'captured': stamp.isoformat(timespec='seconds'), 'total': len(rows), 'rows': human}


def _fetch():
    req = Request(FEED, headers={'User-Agent': 'PharmaRadar/1.0 EMA public catalogue'})
    with urlopen(req, timeout=7) as response:
        if urlsplit(response.geturl()).hostname != 'www.ema.europa.eu':
            raise ValueError('Неизвестный адрес EMA')
        data = response.read(16_000_001)
    if len(data) > 16_000_000:
        raise ValueError('Слишком большая выгрузка EMA')
    result = _parse(json.loads(data))
    result['sha256'] = hashlib.sha256(data).hexdigest()
    return result


@lru_cache(maxsize=3)
def _load_index(filename, mtime_ns):
    with gzip.open(filename, 'rt', encoding='utf-8') as stream:
        snapshot = json.load(stream)
    index = {}
    for row in snapshot['rows']:
        keys = set()
        for field in ('name', 'inn', 'active_substances'):
            keys.update(_identity_keys(row[field]))
        for term in keys:
            index.setdefault(term, []).append(row)
    return snapshot, index


def _save(folder, record):
    target = folder / (record['as_of'] + '.json.gz')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, prefix='.ema-', delete=False) as tmp:
        name = tmp.name
    try:
        with gzip.open(name, 'wt', encoding='utf-8', compresslevel=3) as out:
            json.dump(record, out, ensure_ascii=False, separators=(',', ':'))
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return target


def _catalogue(cutoff):
    folder = store.DATA / 'source-index' / 'ema-human-v1'
    today = datetime.now(timezone.utc).date().isoformat()
    with _LOCK:
        latest = next((p for p in sorted(folder.glob('????-??-??.json.gz'), reverse=True)
                       if p.name[:10] <= cutoff), None)
        stale = not latest or time.time() - latest.stat().st_mtime > 6 * 3600
        if cutoff >= today and stale and _RETRY_AFTER.get(folder, 0) <= time.monotonic():
            try:
                record = _fetch()
                if record['as_of'] > cutoff:
                    raise ValueError('Дата сводки позже среза')
                latest = _save(folder, record)
                _RETRY_AFTER[folder] = time.monotonic() + 6 * 3600
            except (OSError, ValueError, KeyError, TypeError, EOFError):
                _RETRY_AFTER[folder] = time.monotonic() + 300
        if latest:
            try:
                return _load_index(latest, latest.stat().st_mtime_ns)
            except (OSError, ValueError, KeyError, TypeError, EOFError):
                _RETRY_AFTER.pop(folder, None)
    return None, {}


_SINGLE_NAME = re.compile(r'[a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*){0,5}', re.ASCII)
_COMPLEX_NAME = re.compile(r'\b(?:and|or|plus|with|combination|mixture|unknown|none|placebo|unspecified|various)\b')
_SALT = re.compile(r'(?:hydrochloride|dihydrochloride|hydrobromide|mesilate|mesylate|phosphate|sodium|potassium|succinate|citrate|maleate|besilate|besylate|tartrate|acetate|hydrate|monohydrate)')


def _simple_name(value):
    name = _key(value)
    return bool(2 <= len(name) <= 90 and _SINGLE_NAME.fullmatch(name) and not _COMPLEX_NAME.search(name))


def intervention_identity(name, as_of):
    """Select a single INN for registry discovery using only exact whole entries in a dated public snapshot."""
    term = _key(name)
    result = dict(status='unsupported', ingredient=None, aliases=[], snapshot=None, url=None)
    if not _simple_name(term) or re.fullmatch(r'nct\d{8}', term):
        return result
    cutoff = date.fromisoformat(str(as_of)[:10]).isoformat()
    snapshot, index = _catalogue(cutoff)
    if not snapshot:
        return dict(result, status='unavailable_as_of')
    result['snapshot'] = snapshot['as_of']
    rows = index.get(term, [])
    if not rows:
        return dict(result, status='no_exact_match')
    ingredients = set()
    aliases = {}
    for row in rows:
        inn, active = row.get('inn'), row.get('active_substances')
        if not _simple_name(inn) or not _simple_name(active):
            return dict(result, status='ambiguous_or_complex')
        base, form = _key(inn), _key(active)
        # A specific salt in this record is usable only when its base is the published INN.
        if form != base and not (form.startswith(base + ' ') and _SALT.fullmatch(form[len(base) + 1:])):
            return dict(result, status='ambiguous_or_complex')
        ingredients.add(base)
        aliases[base] = str(inn).strip()
        aliases[form] = str(active).strip()
        brand = row.get('name')
        if _key(brand) == term and _simple_name(brand):
            aliases[term] = str(brand).strip()
    if len(ingredients) != 1:
        return dict(result, status='ambiguous_or_complex')
    ingredient = ingredients.pop()
    return dict(result, status='matched', ingredient=ingredient,
                aliases=[ingredient] + [aliases[key] for key in sorted(aliases) if key != ingredient],
                url=rows[0]['url'])


def assess(name, as_of):
    cutoff = date.fromisoformat(str(as_of)[:10]).isoformat()
    keys = _identity_keys(name)
    snapshot, index = _catalogue(cutoff) if keys else (None, {})
    records = {row['url']: row for key in keys for row in index.get(key, [])}
    rows = sorted(records.values(), key=lambda row: (row['name'] or '', row['number'] or ''))
    status = ('matched' if rows else 'no_exact_match') if snapshot else 'unavailable_as_of'
    capture = snapshot['as_of'] if snapshot else None
    if not snapshot:
        text = 'Подходящего снимка EMA на дату разбора нет.'
    elif rows:
        text = f"ЕС · точных совпадений целого продукта в EMA на {capture} — {len(rows)}."
    else:
        text = f'ЕС · точное название не найдено в каталоге EMA от {capture}.'
    sources = [dict(title='EMA · каталог человеческих лекарственных препаратов', url=GUIDE)]
    sources += [dict(title='EMA · ' + (row['name'] or str(row['number'])), url=row['url']) for row in rows]
    metrics = dict(matches=len(rows) if snapshot else None, scope='EU_centralised', snapshot=capture,
                   scanned=len(snapshot['rows']) if snapshot else None, source_records=snapshot['total'] if snapshot else None,
                   snapshot_sha256=snapshot.get('sha256') if snapshot else None, as_of=cutoff, exact_product=True)
    return dict(status=status, text=text, review=REVIEW, records=rows, sources=sources, metrics=metrics)
