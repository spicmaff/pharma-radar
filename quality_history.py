"""Company events only. Recompute the descriptive screen from compact.history, offline."""
from datetime import date
from hashlib import sha256
import json
from math import comb, sqrt
from statistics import median
from urllib.parse import unquote, urlsplit


def _rate(k, n):
    return k / n if n else None


def _wilson(k, n):
    if not n:
        return [None, None]
    z = 1.959963984540054
    p = k / n
    denom = 1 + z*z/n
    center = (p + z*z/(2*n))/denom
    radius = z*sqrt((p*(1-p) + z*z/(4*n))/n)/denom
    return [0.0 if not k else center-radius, 1.0 if k == n else center+radius]


def _doc(url):
    if not isinstance(url, str):
        return None
    try:
        u = urlsplit(url.strip())
        if u.scheme != 'https' or not u.hostname or u.username is not None or not u.path.strip('/'):
            return None
        return u.hostname.removeprefix('www.') + unquote(u.path).lower().rstrip('/')
    except ValueError:
        return None


def _strict(values):
    if not isinstance(values, list) or not values or any(type(v) is not int or v not in (0, 1) for v in values):
        raise ValueError('Некорректные значения исходов')
    return 1 if all(values) else -1 if not any(values) else None


def _days(r):
    a, b = date.fromisoformat(r['cutoff']), date.fromisoformat(r['date'])
    if a.isoformat() != r['cutoff'] or b.isoformat() != r['date'] or b <= a:
        raise ValueError('Нет строго последующего события')
    return (b-a).days


def build(history):
    """Return a JSON-safe reconstruction. Invalid or duplicate cases are accounted for explicitly."""
    raw = history['company']
    if not isinstance(raw, list) or any(not isinstance(row, dict) for row in raw):
        raise ValueError('Некорректный реестр событий')
    prior = dict(history.get('excluded', {}).get('company', {}))
    if any(type(n) is not int or n < 0 for n in prior.values()):
        raise ValueError('Некорректное число исключений')
    docs = {_doc(r.get('source')) for r in raw} - {None}
    rows, excluded_rows, seen = [], [], set()
    for r in raw:
        try:
            if any(not isinstance(r.get(k), str) or not r[k].strip() for k in ('asset', 'actor')):
                raise ValueError('Нет актива или компании')
            prediction = _strict(r.get('endpoints'))
            outcome = r.get('outcome')
            if type(outcome) is not int or outcome not in (-1, 1):
                raise ValueError('Неизвестное направление события')
            days = _days(r)
            src, dst = _doc(r.get('source')), _doc(r.get('url'))
            if not src or not dst or src == dst or dst in docs:
                raise ValueError('Источник отсутствует или совпадает с входными данными')
            key = (r['asset'].strip().casefold(), r['actor'].strip().casefold(), r['date'])
            if key in seen:
                raise ValueError('Повтор события')
            seen.add(key)
        except (ValueError, TypeError, KeyError) as exc:
            excluded_rows.append(dict(asset=r.get('asset'), reason=str(exc)))
            continue
        row = {k:r.get(k) for k in ('asset','actor','cutoff','date','note','source','url','endpoint','endpoints')}
        rows.append(dict(row, lag_days=days, prediction=prediction, outcome=outcome,
                         matched=None if prediction is None else prediction == outcome))
    scored = [r for r in rows if r['matched'] is not None]
    hits = [r for r in scored if r['matched']]
    n, s, k = len(rows), len(scored), len(hits)
    pos = sum(r['outcome'] == 1 for r in rows)
    b = sum(r['outcome'] == 1 for r in scored)
    wins = sum(r['outcome'] == -1 and r['matched'] for r in scored)
    losses = sum(r['outcome'] == 1 and not r['matched'] for r in scored)
    d = wins + losses
    # Exact two-sided sign test on discordant pairs. Descriptive, no sampling claim.
    p = min(1.0, 2 * sum(comb(d,j) for j in range(min(wins,losses)+1)) / (2**d)) if d else None
    intervals = [r['lag_days'] for r in rows]
    lag = dict(n=n, min_days=min(intervals, default=None), max_days=max(intervals, default=None),
               median_days=median(intervals) if n else None, scored_n=s, matched_n=k,
               scored_median_days=median(r['lag_days'] for r in scored) if s else None,
               matched_median_days=median(r['lag_days'] for r in hits) if k else None,
               meaning='Дни от даты публичного сигнала до указанного события или сообщения о нём.')
    baseline = dict(name='Всегда продолжать', matched=b, n=s, agreement=_rate(b,s),
                    all_matched=pos, all_n=n, all_agreement=_rate(pos,n),
                    wins=wins, losses=losses, ties=s-d, paired_delta=_rate(k-b,s),
                    exact_p_two_sided=p)
    examples = dict(matches=[r['asset'] for r in hits],
                    errors=[r['asset'] for r in scored if not r['matched']],
                    abstentions=[r['asset'] for r in rows if r['matched'] is None])
    return dict(kind='descriptive_reconstruction', scope='Ретроспективное сравнение с событиями компаний',
                rule='Все основные точки достигнуты — продолжение, ни одна — сворачивание, смешанный результат — без ответа.',
                total=len(raw)+sum(prior.values()), excluded=sum(prior.values())+len(excluded_rows),
                source_exclusions=prior, excluded_rows=excluded_rows, eligible=n, scored=s,
                matched=k, mismatched=s-k, abstained=n-s, agreement=_rate(k,s),
                ci95=_wilson(k,s), ci_method='Wilson 95%', coverage=_rate(s,n),
                matched_of_eligible=_rate(k,n), baseline=baseline, lag=lag, rows=rows, examples=examples,
                missing_snapshots=history.get('missingSnapshots'),
                input_sha256=sha256(json.dumps(history, sort_keys=True).encode()).hexdigest(),
                limitations=[
                    'Сопоставлены направления событий и простое правило III фазы. Прогнозов оркестратора на историческую дату нет.',
                    'Интервал до публикации не показывает выигрыш во времени перед внутренним решением компании. Даты сообщения и действия могут различаться.',
                    'Выборка мала и отобрана ретроспективно. Интервал Уилсона описывает долю совпадений среди ответов при биномиальном допущении и не устраняет смещение отбора.',
                    'Правило и ориентир сопоставляются на одних и тех же случаях с ответом. Отдельно приведён ориентир на всех допустимых событиях.'])
