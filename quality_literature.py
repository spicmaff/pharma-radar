"""Public bibliography only. No free text, clinical claims or dossier data leave the app."""
import html
import json
import re
from threading import Lock
from time import sleep
from xml.etree import ElementTree as ET
from datetime import date, datetime, timezone
from functools import lru_cache
from http.client import HTTPException
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

_ENDPOINT = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
_PAGE = 20
_LIMIT = 5
_MAX_BYTES = 1_500_000


class _FixedOrigin(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _open_public(opener, request, timeout):
    try:
        return opener.open(request, timeout=timeout)
    except HTTPError as exc:
        # urllib transfers ownership of the error response to its caller.
        exc.close()
        raise


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('date')
    return date.fromisoformat(value).isoformat()


def _text(value, size):
    if not isinstance(value, str):
        return ''
    return ' '.join(re.sub(r'<[^>]*>', '', html.unescape(value)).split())[:size]


@lru_cache(maxsize=64)
def _fetch(nct, bucket):
    params = dict(query=f'TITLE_ABS:"{nct}" AND SRC:MED sort_date:y', format='json',
                  resultType='core', pageSize=_PAGE)
    req = Request(_ENDPOINT + '?' + urlencode(params), headers={'Accept': 'application/json'})
    with _open_public(build_opener(_FixedOrigin()), req, timeout=3) as response:
        data = response.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError('size')
    payload = json.loads(data)
    rows = payload['resultList']['result']
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError('schema')
    exact = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(nct) + r'(?![A-Za-z0-9_])', re.I | re.ASCII)
    papers = []
    for row in rows[:_PAGE]:
        pmid = row.get('pmid') or row.get('id')
        if row.get('source') != 'MED' or not isinstance(pmid, str) or not re.fullmatch('[1-9][0-9]{0,9}', pmid):
            continue
        title = _text(row.get('title'), 600)
        if not title or not exact.search(title + ' ' + _text(row.get('abstractText'), 50000)):
            continue
        try:
            published = _day(row.get('firstPublicationDate'))
            indexed = _day(row.get('firstIndexDate'))
        except ValueError:
            continue
        journal = (row.get('journalInfo') or {}).get('journal') or {}
        papers.append(dict(pmid=pmid, date=published, indexed=indexed, title=title,
                           journal=_text(journal.get('title') or row.get('journalTitle'), 180),
                           url=f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/'))
    return papers, int(payload['hitCount'])


_ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError, ET.ParseError)
_NCBI_LOCK = Lock()
_next_call = 0.0


def _ncbi(service, params, *, timeout=3.5, max_bytes=_MAX_BYTES, deadline=None):
    global _next_call
    base = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/' + service + '.fcgi'
    encoded = urlencode(params, safe=',')
    # NCBI accepts equivalent POST parameters for long group searches.
    req = Request(base+'?'+encoded) if len(encoded)<6500 else Request(base,data=encoded.encode('ascii'))
    wait_lock = -1 if deadline is None else max(0, deadline-monotonic())
    if not _NCBI_LOCK.acquire(timeout=wait_lock):
        raise TimeoutError('request budget')
    try:
        wait = _next_call - monotonic()
        if (deadline is None and wait > 6) or (deadline is not None and monotonic()+max(0,wait)>=deadline):
            raise TimeoutError('request budget')
        if wait > 0:
            sleep(wait)
        _next_call = monotonic() + (.58 if deadline is not None else .36)
    finally:
        _NCBI_LOCK.release()
    if deadline is not None:
        timeout = min(timeout, deadline-monotonic())
        if timeout <= 0:
            raise TimeoutError('request budget')
    try:
        with _open_public(build_opener(_FixedOrigin()), req, timeout=timeout) as response:
            data = response.read(max_bytes + 1)
    except HTTPError as exc:
        if deadline is not None and exc.code==429:
            retry_after=(exc.headers or {}).get('Retry-After','2')
            delay=min(30,max(2,int(retry_after))) if retry_after.isdecimal() else 2
            with _NCBI_LOCK:
                _next_call=max(_next_call,monotonic()+delay)
        raise
    if len(data) > max_bytes:
        raise ValueError('size')
    return data


def _xml_day(node):
    if node is None:
        return None
    try:
        m = node.findtext('Month', '')
        month = int(m) if m.isdecimal() else 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split().index(m) + 1
        return date(int(node.findtext('Year','')), month, int(node.findtext('Day',''))).isoformat()
    except ValueError:
        return None


@lru_cache(maxsize=64)
def _pubmed(nct, bucket):
    data = json.loads(_ncbi('esearch', dict(db='pubmed', retmode='json', term=nct+'[tw]', retmax=_PAGE, sort='pub_date')))['esearchresult']
    ids = data['idlist']
    if not isinstance(ids, list) or not all(re.fullmatch('[1-9][0-9]{0,9}', i) for i in ids):
        raise ValueError('pmid')
    if not ids:
        if int(data['count']) != 0:
            raise ValueError('missing records')
        return [], 0
    raw = _ncbi('efetch', dict(db='pubmed', retmode='xml', id=','.join(ids[:_PAGE])))
    if b'<!ENTITY' in raw:
        raise ValueError('schema')
    root = ET.fromstring(raw)
    if root.tag != 'PubmedArticleSet' or not root.findall('PubmedArticle'):
        raise ValueError('schema')
    papers = []
    for article in root.findall('PubmedArticle')[:_PAGE]:
        pmid = article.findtext('MedlineCitation/PMID')
        title = _text(''.join(t for node in article.findall('.//ArticleTitle') for t in node.itertext()), 600)
        abstract = ' '.join(''.join(node.itertext()) for node in article.findall('.//AbstractText'))
        if not title or pmid not in ids or not re.search(r'(?<![A-Za-z0-9_])'+re.escape(nct)+r'(?![A-Za-z0-9_])', title+' '+abstract, re.I | re.ASCII):
            continue
        dates = [_xml_day(node) for node in article.findall('.//ArticleDate') + article.findall('.//JournalIssue/PubDate')]
        published = min((d for d in dates if d), default=None)
        indexed = _xml_day(article.find('.//PubMedPubDate[@PubStatus="pubmed"]'))
        if published and indexed:
            papers.append(dict(pmid=pmid, date=published, indexed=indexed, title=title,
                               journal=_text(article.findtext('.//Journal/Title'), 180),
                               url=f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/'))
    return papers, int(data['count'])


@lru_cache(maxsize=64)
def _catalog(nct, bucket):
    try:
        return 'Europe PMC', _fetch(nct, bucket)
    except _ERRORS:
        return 'PubMed', _pubmed(nct, bucket)


def lookup(nct, cutoff=None):
    """Return a dated, bounded bibliography. Cutoff is inclusive, YYYY-MM-DD or date."""
    result = dict(status='invalid', provider='Europe PMC', nct=None, cutoff=None, papers=[], notes=[])
    try:
        if not isinstance(nct, str) or not re.fullmatch(r'NCT[0-9]{8}', nct.strip(), re.I | re.ASCII):
            raise ValueError('nct')
        nct = nct.strip().upper()
        today = datetime.now(timezone.utc).date().isoformat()
        if isinstance(cutoff, datetime):
            cutoff = cutoff.date()
        if isinstance(cutoff, date):
            cutoff = cutoff.isoformat()
        end = today if cutoff is None or cutoff == '' else min(_day(cutoff), today)
    except ValueError:
        result['notes'].append('Нужны номер NCT из восьми цифр и дата в формате ГГГГ-ММ-ДД.')
        return result
    result.update(nct=nct, cutoff=end)
    try:
        result['provider'], (rows, count) = _catalog(nct, int(monotonic() // 900))
    except _ERRORS:
        result.update(status='unavailable', provider='Europe PMC / PubMed', notes=['Ответы Europe PMC и PubMed недоступны или не прошли проверку. Наличие публикаций неизвестно.'])
        return result
    eligible = {p['pmid']: dict(p) for p in rows if max(p['date'], p['indexed']) <= end}
    papers = sorted(eligible.values(), key=lambda p: (p['date'], p['pmid']), reverse=True)[:_LIMIT]
    result.update(status='ok' if papers else 'empty', papers=papers)
    result['notes'].append('Поиск по точному NCT в заголовке или аннотации. Упоминание исследования само по себе не подтверждает эффект.')
    result['notes'].append('Учитываются даты публикации и индексации включительно. Это выборка из текущего каталога, историческая версия текста не проверялась.')
    if count > _PAGE or len(eligible) > _LIMIT:
        result['notes'].append(f'Проверено до {_PAGE} последних записей, показано до {_LIMIT}. Список неполный.')
    if not papers:
        result['notes'].append('В проверенной выборке подходящих записей с обеими датами нет.')
    return result
