"""PubMed clinical bibliography for a public product name and registry identifiers.

Only call with canonical product metadata, never with an operator's prompt.
No model, API key, database writes or source text sent to a third party.
"""
import json
import re
import time
from datetime import date, datetime, timezone
from functools import lru_cache
from http.client import IncompleteRead, RemoteDisconnected
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree as ET

from quality_literature import _ERRORS, _day, _ncbi, _text, _xml_day

_MAX = 18
_SHOW = 7
_NCT = re.compile(r'(?<!\w)NCT[0-9]{8}(?!\w)', re.I)
_PRODUCT = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9-]{1,43}(?: [a-zA-Z0-9-]{1,32}){0,3}')
_GENERIC = {'placebo','control','saline','standard of care','usual care','car-t','car t','car-t cells','cell therapy','t cells','chemotherapy','unknown','drug','vaccine'}
_EXCLUDE = {'retracted publication','retraction of publication','expression of concern','published erratum','editorial','comment','preprint','letter','clinical trial protocol'}
_REVIEW = {'review','systematic review','meta-analysis'}
_TRIAL = {'clinical trial','controlled clinical trial','randomized controlled trial','pragmatic clinical trial'}
_TERMS = [
    (r'\bprogression[- ]free survival\b','выживаемость без прогрессирования'),
    (r'\boverall survival\b','общая выживаемость'),
    (r'\b(?:objective|overall) response rate\b','частота ответа'),
    (r'\bquality of life\b','качество жизни'),
    (r'\bCDR[- ]SB\b','шкала CDR-SB'),
    (r'\b(?:adverse events?|adverse reactions?|toxicity)\b','нежелательные явления'),
    (r'\bplacebo\b','плацебо'),
]


def _values(x):
    if isinstance(x,str):
        return [x]
    return list(x) if isinstance(x,(list,tuple,set)) else []


def _norm(s):
    s=re.sub(r"['’]s\b", '', s.casefold())
    return ' '.join(re.findall('[a-z0-9]+',s))


def _matches(s, phrase):
    return bool(phrase and ' '+phrase+' ' in ' '+s+' ')


def _failure_reason(exc):
    if isinstance(exc, HTTPError):
        return 'rate_limited' if exc.code == 429 else 'http_error'
    if isinstance(exc, URLError):
        exc = exc.reason
    if isinstance(exc, TimeoutError):
        return 'timeout'
    if isinstance(exc, (OSError, IncompleteRead, RemoteDisconnected)):
        return 'connection_error'
    return 'invalid_response'


def _pubmed_request(service, params):
    # Retry only the failed read. Both attempts use the shared NCBI limiter.
    for attempt in (1, 2):
        try:
            return _ncbi(service, params)
        except HTTPError as exc:
            exc.close()
            if attempt == 2 or exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            retry_after = (exc.headers or {}).get('Retry-After')
            if retry_after is not None and retry_after.strip() not in ('0', '1', '2'):
                raise
            delay = max(1, int(retry_after or 1))
        except (URLError, TimeoutError, ConnectionError, IncompleteRead):
            if attempt == 2:
                raise
            delay = 1
        time.sleep(delay)


@lru_cache(maxsize=128)
def _records(name, ncts, end, bucket):
    filt='(clinical trial[pt] OR randomized controlled trial[pt] OR review[pt] OR meta-analysis[pt] OR systematic review[pt])'
    broad=f'("{name}"[ti] AND {filt})'
    if ncts:
        ids=' OR '.join(x+'[tw]' for x in ncts)
        broad=f'({broad} OR ("{name}"[tiab] AND ({ids})))'
    term=f'{broad} NOT (retracted publication[pt] OR retraction of publication[pt] OR (animals[mh] NOT humans[mh]))'
    data=json.loads(_pubmed_request('esearch',dict(db='pubmed',term=term,retmax=_MAX,retmode='json',sort='relevance',
                                       datetype='pdat',mindate='1900/01/01',maxdate=end.replace('-','/'))))['esearchresult']
    if data.get('ERROR') or data.get('errorlist',{}).get('fieldsnotfound'):
        raise ValueError('response')
    ids=data['idlist']
    if not isinstance(ids,list) or not all(re.fullmatch(r'[1-9][0-9]{0,9}',x) for x in ids):
        raise ValueError('PMIDs')
    if not ids:
        if int(data['count']):
            raise ValueError('response')
        return []
    ids=ids[:_MAX]
    raw=_pubmed_request('efetch',dict(db='pubmed',retmode='xml',id=','.join(ids)))
    if b'<!ENTITY' in raw:
        raise ValueError('XML')
    root=ET.fromstring(raw)
    if root.tag!='PubmedArticleSet' or not root.findall('PubmedArticle'):
        raise ValueError('XML')
    rows=[]
    for art in root.findall('PubmedArticle')[:_MAX]:
        pmid=art.findtext('MedlineCitation/PMID')
        if pmid not in ids:
            continue
        dates=[_xml_day(n) for n in art.findall('.//ArticleDate')+art.findall('.//JournalIssue/PubDate')]
        pub=min((d for d in dates if d),default=None)
        indexed=_xml_day(art.find('.//PubMedPubDate[@PubStatus="pubmed"]'))
        if not pub or not indexed or max(pub,indexed)>end:
            continue
        types={x.text.casefold() for x in art.findall('.//PublicationType') if x.text}
        if types & _EXCLUDE or any(n.get('RefType') in ('RetractionIn','ExpressionOfConcernIn') for n in art.findall('.//CommentsCorrections')):
            continue
        title=_text(''.join(t for node in art.findall('.//ArticleTitle') for t in node.itertext()),700)
        abstract=_text(' '.join(''.join(node.itertext()) for node in art.findall('.//AbstractText')),45000)
        full=title+' '+abstract
        if not title or not _matches(_norm(full),_norm(name)):
            continue
        if re.search(r'\b(?:study protocol|trial protocol|in mice|mouse model|in rats|preclinical|in vitro)\b',title,re.I):
            continue
        mentions=sorted(set(x.upper() for x in _NCT.findall(full)))
        linked=sorted(set(ncts)&set(mentions))
        trial=bool(types&_TRIAL or any(x.startswith('clinical trial, phase') for x in types))
        review=bool(types&_REVIEW)
        if not linked and (not (trial or review) or not _matches(_norm(title),_norm(name))):
            continue
        kind='linked' if linked else 'review' if review else 'other_trial' if trial and mentions and ncts else 'other'
        design=('метаанализ' if 'meta-analysis' in types else 'систематический обзор' if 'systematic review' in types else
                'обзор' if review else 'рандомизированное исследование' if 'randomized controlled trial' in types else
                'клиническое исследование' if trial else 'публикация с упоминанием исследования')
        rows.append(dict(id='pubmed-'+pmid,pmid=pmid,title=title,date=pub,indexed=indexed,kind=kind,
                         journal=_text(art.findtext('.//Journal/Title'),160),url=f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/',
                         ncts=mentions[:12],matched_ncts=linked,design=design,topics=[label for pattern,label in _TERMS if re.search(pattern,abstract,re.I)],
                         _norm=_norm(full)))
    return rows


from agent_observer import observed_tool
@observed_tool('literature', 'decision_papers.analyze')
def analyze(name,ncts,conditions,cutoff=None,*,scope=None):
    if scope is not None:
        from decision_lit_search import batch
        entry=dict(key='candidate',name=name,ncts=ncts,conditions=conditions,scope=scope)
        return batch([entry],cutoff,grouped=False)['candidate']
    metrics=dict(papers=0,linked=0,other_trials=0,reviews=0,other=0,condition_matches=0)
    out=dict(status='invalid',text='Нужно точное название одного препарата из реестра и корректная дата.',review='Проверка не выполнена.',
             metrics=metrics,sources=[],papers=[],provider='PubMed')
    if not isinstance(name,str):
        return out
    name=name.strip()
    if len(name.split()) > 4:
        out.update(reason='product_name_too_long',
                   text='В названии больше четырёх слов. Поиск по одному препарату не выполнен.',
                   review='Проверьте состав схемы и название каждого препарата по реестру.')
        return out
    if not _PRODUCT.fullmatch(name) or len(name)<3 or len(name)>80 or name.lower() in _GENERIC or _NCT.search(name) or not re.search('[A-Za-z]',name):
        return out
    ns=_values(ncts)
    if (ncts and not ns) or any(not isinstance(n,str) or not _NCT.fullmatch(n.strip()) for n in ns):
        return out
    ns=tuple(sorted(set(n.strip().upper() for n in ns))[:6])
    today=datetime.now(timezone.utc).date().isoformat()
    if isinstance(cutoff,datetime):
        cutoff=cutoff.date()
    if isinstance(cutoff,date):
        cutoff=cutoff.isoformat()
    try:
        end=min(_day(cutoff),today) if cutoff not in (None,'') else today
    except ValueError:
        return out
    out['cutoff']=end
    conds=[s.strip() for s in _values(conditions) if isinstance(s,str) and 3<=len(s)<=150 and _norm(s)][:16]
    try:
        candidates=_records(name.lower(),ns,end,int(time.monotonic()//900))
    except _ERRORS as exc:
        out.update(status='unavailable',reason=_failure_reason(exc),text='PubMed не ответил или вернул неполные данные.',review='Поиск следует повторить. Наличие публикаций неизвестно.')
        return out
    group={}
    for r in candidates:
        p=r.copy()
        full=p.pop('_norm')
        matches=[c for c in conds if _matches(full,_norm(c))]
        if conds and not matches and p['kind']!='linked':
            continue
        p['condition_matches']=matches
        lead=p['design'].capitalize()+'.'
        if p['matched_ncts']:
            lead+=' Упомянут '+', '.join(p['matched_ncts'])+'.'
        if p['topics']:
            lead+=' В аннотации упоминаются '+', '.join(p['topics'][:4])+'.'
        p['evidence']=lead
        p['limits']={'linked':'Совпадение NCT не подтверждает, что это первичный отчёт о результатах.',
                     'review':'Обзор может включать те же исследования. Не считать независимым подтверждением.',
                     'other_trial':'В тексте другой NCT. До сопоставления нужны критерии включения и контрольная группа.',
                     'other':'Прямая связь с заданным протоколом не установлена.'}[p['kind']]
        if conds and not matches:
            p['limits']+=' Совпадение показания по тексту не найдено.'
        group[p['pmid']]=p
    if not group:
        out.update(status='empty',text='В отобранных записях PubMed нет подходящих публикаций с проверенными датами.',
                   review='Поиск ограничен первыми 18 записями. Проверьте синонимы, показание и дату публикации.')
        return out
    ordered=sorted(group.values(),key=lambda p:(bool(p['condition_matches']),p['date']),reverse=True)
    selected=[]
    for k in ('linked','other_trial','review','other'):
        first=next((p for p in ordered if p['kind']==k),None)
        if first:
            selected.append(first)
    selected.extend(p for p in ordered if p not in selected)
    papers=selected[:_SHOW]
    for p in papers:
        metrics['papers']+=1
        metrics[{'linked':'linked','review':'reviews','other_trial':'other_trials','other':'other'}[p['kind']]]+=1
        metrics['condition_matches']+=int(bool(p['condition_matches']))
        out['sources'].append(dict(id=p['id'],label=p['title'],url=p['url'],date=p['date']))
    lead=papers[0]
    text=(f"PubMed · {name}. Показано публикаций — {len(papers)}. С указанным NCT — {metrics['linked']}, "
          f"с другим номером исследования — {metrics['other_trials']}, обзоров без прямой связи — {metrics['reviews']}. "
          f"PMID {lead['pmid']}. {lead['evidence']}")
    review='Проверить первичный отчёт, популяцию и величину эффекта с интервалом неопределённости. '+lead['limits']
    if not metrics['linked']:
        review='В выборке нет прямой связи с заданным протоколом. '+review
    review+=' Рассмотрено до 18 записей с датами публикации и индексации по '+end+'. Архивная версия текста не проверялась.'
    out.update(status='ok',text=text,review=review,papers=papers)
    return out
