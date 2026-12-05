"""Recent public registration disclosures from Japan's UMIN-CTR (stdlib only).

Japan MHLW identifies UMIN-CTR and jRCT separately at
https://rctportal.mhlw.go.jp/siteinfo. This uses only UMIN's English index.
"""
from datetime import date, datetime, timezone
from functools import lru_cache
from html import unescape
from collections import Counter
from hashlib import sha256
import json
from http.client import HTTPException
import re
import time
from urllib.request import urlopen
from urllib.error import HTTPError

SOURCE = 'UMIN-CTR'
URL = 'https://center6.umin.ac.jp/cgi-open-bin/ctr_e/index.cgi'


def _plain(raw):
    return ' '.join(unescape(re.sub(r'<[^>]*>', ' ', raw)).split())


def _parse(page):
    if 'Date of disclosure of the study information' not in page:
        raise ValueError('Missing UMIN disclosure date heading')
    records = {}
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>', page, re.I | re.S):
        cells = re.findall(r'<td\b[^>]*>(.*?)</td>', tr, re.I | re.S)
        if len(cells) != 6:
            continue
        match = re.fullmatch(r'(UMIN\d{9})\s+(\d{4}/\d{2}/\d{2})', _plain(cells[1]))
        detail = re.search(r"""href=["'](?:\./)?ctr_view\.cgi\?recptno=(R\d+)["']""", cells[5], re.I)
        title = _plain(cells[2])
        if not (match and detail and title):
            continue
        uid, raw_date = match.groups()
        try:
            disclosed = date.fromisoformat(raw_date.replace('/', '-')).isoformat()
        except ValueError:
            continue
        status = re.split(r'<hr\b[^>]*>', cells[4], flags=re.I)
        records[uid] = dict(id=uid, title=title, date=disclosed, country='JP',
                            source=SOURCE, event='registration_disclosure',
                            condition=_plain(cells[3]), intervention_type=None,
                            recruitment_status=_plain(status[-1]) if len(status) > 1 else '',
                            url=URL.rsplit('/', 1)[0] + '/ctr_view.cgi?recptno=' + detail[1])
    if not records:
        raise ValueError('No valid UMIN rows')
    return sorted(records.values(), key=lambda r: (r['date'], r['id']), reverse=True)


@lru_cache(maxsize=1)
def _latest(bucket):
    with urlopen(URL, timeout=5) as response:
        page = response.read(1_000_000).decode('utf-8')
    return _parse(page), datetime.now(timezone.utc).isoformat(timespec='seconds')


def fetch(start, end):
    """Return JSON-ready, inclusive ISO date window. Partial even when fully in range."""
    lo, hi = date.fromisoformat(start), date.fromisoformat(end)
    if hi < lo:
        raise ValueError('end precedes start')
    notes = ['Japan UMIN-CTR latest page only. Excludes jRCT and Chinese registries.',
             'Dates refer to public disclosure. Includes observational and non-drug studies. '
             'Intervention type and study location are unverified. JP identifies the registry.']
    out = dict(status='unavailable', source=SOURCE, source_url=URL, records=[], notes=notes)
    try:
        rows, timestamp = _latest(int(time.monotonic() // 600))
    except (OSError, ValueError, EOFError, HTTPException) as exc:
        reason = 'HTTP ' + str(exc.code) if isinstance(exc, HTTPError) else type(exc).__name__
        notes.append('UMIN index unavailable or unreadable (' + reason + ').')
        return out
    first, last = rows[-1]['date'], rows[0]['date']
    out.update(status='partial', fetched_at=timestamp, oldest_date=first, newest_date=last,
               scanned=len(rows), records=[r.copy() for r in rows if lo.isoformat() <= r['date'] <= hi.isoformat()])
    if lo.isoformat() <= first:
        notes.append('Earlier records and part of the oldest visible day may be missing.')
    if hi.isoformat() < first or lo.isoformat() > last:
        notes.append('Requested period is outside the visible dates. No coverage for that period.')
        out['status'] = 'unavailable'
    return out


def queue(feeds, spec):
    """Promote only a named product from the supported NMPA approval-notice adapter."""
    import cn14
    import query_live
    admitted = []
    term = query_live.CONDITIONS.get(spec['text'], spec['text']).casefold()
    for feed in feeds:
        counts = Counter()
        for row in feed.get('records', []):
            rid, url = row.get('id', ''), row.get('url', '')
            name = row.get('product_name')
            day = row.get('date', '')
            if feed.get('status') not in ('partial','ok') or row.get('country') not in spec['countries'] or not spec['start'] <= day <= spec['end']:
                reason = 'out_of_scope'
            elif not name:
                reason = 'no_product_identity'
            elif (row.get('source') != cn14.SOURCE or row.get('country') != 'CN' or row.get('event') != 'registration'
                  or not re.fullmatch(r'NMPA-\d+',rid)
                  or not re.fullmatch(r'https://english\.nmpa\.gov\.cn/\d{4}-\d\d/\d\d/c_'+rid[5:]+r'\.htm',url)):
                reason = 'unverified_source'
            elif ('marketing_authorization' not in spec['regulatory_classes']
                  or (term and term not in (name+' '+row['title']).casefold())):
                reason = 'out_of_scope'
            else:
                kind = query_live._kind(dict(name=name,type='BIOLOGICAL'))
                if kind not in spec['kinds']:
                    reason = 'unclassified_product_type' if kind in (None,'unknown') else 'out_of_scope'
                else:
                    fields = [rid,url,day,row['title'],name]
                    version = sha256(json.dumps(fields,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
                    admitted.append(dict(name=name,product_names=[name],kind=kind,countries=['CN'],nct='',
                        observation_id=rid,asset_id=None,event='regulatory',regulatory_class='marketing_authorization',
                        event_type='marketing_approval_notice',
                        date=day,date_basis='publication_date',effective_date=None,geo_role='regulator',
                        source_record_id=rid,source_version=version,source=row['source'],url=url,
                        title=row['title'],status='REPORTED_APPROVAL',phase='',priority=2,
                        reason='NMPA опубликовало сообщение о разрешении обращения в Китае. Дата решения и применимость в РФ требуют проверки.'))
                    reason = 'admitted'
            row['queue_status'] = reason
            counts[reason] += 1
        feed['queue_counts'] = dict(counts)
    return admitted
