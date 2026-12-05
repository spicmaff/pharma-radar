"""Shared PubMed / Europe PMC retrieval for groups of dossier candidates."""
from datetime import date, datetime, timezone
from functools import lru_cache
import json
import gzip
import io
import quality_literature as ql
from time import sleep
import re
from time import monotonic
from urllib.parse import urlencode
from urllib.request import build_opener, Request

import decision_papers as dp
from quality_literature import _xml_day
from xml.etree import ElementTree as ET
from quality_literature import _day, _text, _FixedOrigin, _ENDPOINT, _ERRORS

_PAGE=60
_BYTES=3500000
_MAX_ENTRIES=12


@lru_cache(maxsize=12)
def _search(names,ncts,end,bucket):
    terms=['TITLE:"'+name+'"' for name in names]+['TITLE_ABS:"'+nct+'"' for nct in ncts]
    query='('+' OR '.join(terms)+') AND SRC:MED AND FIRST_PDATE:[1900-01-01 TO '+end+']'
    url=_ENDPOINT+'?'+urlencode(dict(query=query,resultType='core',format='json',pageSize=_PAGE))
    req=Request(url,headers={'Accept':'application/json'})
    with ql._open_public(build_opener(_FixedOrigin()), req, timeout=6) as r:
        data=r.read(_BYTES+1)
    if len(data)>_BYTES:
        raise ValueError('size')
    doc=json.loads(data)
    rows=doc['resultList']['result']
    if not isinstance(rows,list) or len(rows)>_PAGE or not all(isinstance(x,dict) for x in rows):
        raise ValueError('response')
    if not rows and int(doc['hitCount']):
        raise ValueError('missing')
    return _validate(rows,end)


def _validate(rows,end):
    result=[]
    for row in rows:
        pmid=row.get('pmid') or row.get('id')
        if row.get('source')!='MED' or not isinstance(pmid,str) or not re.fullmatch('[1-9][0-9]{0,9}',pmid):
            continue
        try:
            pub=_day(row.get('firstPublicationDate'))
            idx=_day(row.get('firstIndexDate'))
        except ValueError:
            continue
        if max(pub,idx)>end:
            continue
        title=_text(row.get('title'),700)
        abstract=_text(row.get('abstractText'),40000)
        types=(row.get('pubTypeList') or {}).get('pubType',[])
        tags={x.lower() for x in dp._values(types) if isinstance(x,str)}
        if not title or tags&dp._EXCLUDE or str(row.get('isRetracted','')).upper() in ('Y','TRUE') or re.search(r'\b(?:retracted|retraction|in vitro|in mice|mouse model|in rats|preclinical|study protocol|trial protocol)\b',title,re.I):
            continue
        txt=title+' '+abstract
        mentions=sorted({n.upper() for n in dp._NCT.findall(txt)})
        journal=((row.get('journalInfo') or {}).get('journal') or {}).get('title') or row.get('journalTitle')
        trial=bool(tags&dp._TRIAL or any(t.startswith('clinical trial, phase') for t in tags))
        review=bool(tags&dp._REVIEW)
        design='обзор' if review else 'рандомизированное исследование' if 'randomized controlled trial' in tags else 'клиническое исследование' if trial else 'публикация'
        result.append((dp._norm(txt),dp._norm(title),review,trial,dict(id='pubmed-'+pmid,pmid=pmid,title=title,
            journal=_text(journal,170),date=pub,indexed=idx,url=f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/',
            ncts=mentions,design=design,topics=[label for regex,label in dp._TERMS if re.search(regex,abstract,re.I)])))
    return result


def _fetch_xml(ids):
    # Share the NCBI request budget with individual dossier searches.
    uri='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?'+urlencode(dict(db='pubmed',retmode='xml',id=','.join(ids)),safe=',')
    with ql._NCBI_LOCK:
        wait=ql._next_call-monotonic()
        if wait>1:
            raise ValueError('busy')
        if wait>0:
            sleep(wait)
        ql._next_call=monotonic()+.36
    req=Request(uri,headers={'Accept-Encoding':'gzip'})
    with ql._open_public(build_opener(_FixedOrigin()), req, timeout=6) as resp:
        raw=resp.read(_BYTES+1)
        if len(raw)>_BYTES:
            raise ValueError('size')
        if resp.headers.get('Content-Encoding')=='gzip':
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                raw=f.read(6000001)
            if len(raw)>6000000:
                raise ValueError('size')
    return raw


@lru_cache(maxsize=16)
def _pubmed(names,ncts,end,bucket):
    products=' OR '.join('"'+n+'"[ti]' for n in names)
    where='(('+products+') AND (clinical trial[pt] OR review[pt] OR meta-analysis[pt] OR randomized controlled trial[pt]))'
    if ncts:
        where='('+where+' OR ('+' OR '.join(t+'[tw]' for t in ncts)+'))'
    where+=' NOT (retracted publication[pt] OR retraction of publication[pt] OR (animals[mh] NOT humans[mh]))'
    response=json.loads(dp._ncbi('esearch',dict(db='pubmed',retmode='json',retmax=_PAGE,term=where,sort='relevance',
                                              datetype='pdat',mindate='1900/01/01',maxdate=end.replace('-','/'))))['esearchresult']
    ids=response['idlist']
    if not isinstance(ids,list) or not all(re.fullmatch('[1-9][0-9]{0,9}',x) for x in ids):
        raise ValueError('PMIDs')
    if not ids:
        if int(response['count']):
            raise ValueError('missing')
        return []
    ids=ids[:_PAGE]
    raw=_fetch_xml(ids)
    if b'<!ENTITY' in raw:
        raise ValueError('XML')
    root=ET.fromstring(raw)
    if root.tag!='PubmedArticleSet' or not root.findall('PubmedArticle'):
        raise ValueError('records')
    rows=[]
    for a in root.findall('PubmedArticle')[:_PAGE]:
        pmid=a.findtext('MedlineCitation/PMID')
        if pmid not in ids or any(n.get('RefType') in ('RetractionIn','ExpressionOfConcernIn') for n in a.findall('.//CommentsCorrections')):
            continue
        dates=[_xml_day(n) for n in a.findall('.//ArticleDate')+a.findall('.//JournalIssue/PubDate')]
        rows.append(dict(source='MED',pmid=pmid,firstPublicationDate=min((d for d in dates if d),default=None),
                         firstIndexDate=_xml_day(a.find('.//PubMedPubDate[@PubStatus="pubmed"]')),
                         title=''.join(t for n in a.findall('.//ArticleTitle') for t in n.itertext()),
                         abstractText=' '.join(''.join(n.itertext()) for n in a.findall('.//AbstractText')),
                         pubTypeList=dict(pubType=[n.text for n in a.findall('.//PublicationType') if n.text]),
                         journalTitle=a.findtext('.//Journal/Title')))
    return _validate(rows,end)


@lru_cache(maxsize=16)
def _catalog(names,ncts,end,bucket):
    try:
        return 'PubMed',_pubmed(names,ncts,end,bucket)
    except _ERRORS+(EOFError,):
        return 'Europe PMC',_search(names,ncts,end,bucket)


def _base(status,end):
    return dict(status=status,provider='PubMed / Europe PMC',cutoff=end,sources=[],papers=[],
                metrics=dict(papers=0,linked=0,other_trials=0,reviews=0,other=0,condition_matches=0),
                text={'invalid':'Нужно точное название продукта из реестра и корректная дата.',
                      'unavailable':'Ответы PubMed и Europe PMC недоступны или неполны.',
                      'empty':'В общей выборке нет публикаций с проверенными датами и точным совпадением.'}[status],
                review='Пакетный поиск ограничен 60 записями на всю группу. Для проверки конкретного препарата нужен отдельный поиск.')


def _assign(name,ncts,conditions,end,rows):
    out=_base('empty',end)
    papers={}
    for full,title,review,trial,record in rows:
        if not dp._matches(full,dp._norm(name)):
            continue
        linked=sorted(set(ncts)&set(record['ncts']))
        matches=[c for c in conditions if dp._matches(full,dp._norm(c))]
        if not linked and (not dp._matches(title,dp._norm(name)) or (conditions and not matches) or not (review or trial)):
            continue
        kind='linked' if linked else 'review' if review else 'other_trial' if ncts and record['ncts'] else 'other'
        evidence=record['design'].capitalize()+'.'
        if linked:
            evidence+=' Упомянут '+', '.join(linked)+'.'
        if record['topics']:
            evidence+=' Ключевые слова аннотации — '+', '.join(record['topics'][:4])+'.'
        limits='Совпадение названия и NCT не доказывает, что опубликован первичный результат.' if linked else 'Связь с указанным протоколом не установлена.'
        if review:
            limits+=' Обзор может повторять уже учтённые данные.'
        if conditions and not matches:
            limits+=' Нет точного текстового совпадения показания.'
        papers[record['pmid']]=dict(record,ncts=list(record['ncts']),topics=list(record['topics']),kind=kind,
                                   matched_ncts=linked,condition_matches=matches,evidence=evidence,limits=limits)
    selected=sorted(papers.values(),key=lambda x:(bool(x['matched_ncts']),bool(x['condition_matches']),x['date']),reverse=True)[:7]
    if not selected:
        return out
    m=out['metrics']
    for p in selected:
        m['papers']+=1
        m[{'linked':'linked','review':'reviews','other_trial':'other_trials','other':'other'}[p['kind']]]+=1
        m['condition_matches']+=int(bool(p['condition_matches']))
        out['sources'].append(dict(id=p['id'],label=p['title'],url=p['url'],date=p['date']))
    lead=selected[0]
    out.update(status='ok',papers=selected,
               text=f"Europe PMC · {name}. Публикаций в выборке — {len(selected)}, с совпадением NCT — {m['linked']}. PMID {lead['pmid']}. "+lead['evidence'],
               review=lead['limits']+' Темы аннотации не показывают величину или направление эффекта. Общая выборка ограничена 60 записями. Архивная версия текста не проверялась.')
    return out


def batch(entries,cutoff=None):
    """Apply the group budget once. Unscoped callers retain their original two-call search."""
    entries=list(entries)
    if any('scope' in e for e in entries):
        from decision_lit_search import batch as scoped_batch
        return scoped_batch(entries,cutoff)
    today=datetime.now(timezone.utc).date().isoformat()
    if isinstance(cutoff,datetime):
        cutoff=cutoff.date()
    if isinstance(cutoff,date):
        cutoff=cutoff.isoformat()
    try:
        end=min(_day(cutoff),today) if cutoff not in (None,'') else today
    except ValueError:
        end=None
    out={e['key']:_base('invalid',end) for e in entries}
    clean=[]
    if not end or len(entries)>_MAX_ENTRIES:
        return out
    for e in entries:
        name=e.get('name')
        if not isinstance(name,str):
            continue
        name=name.strip()
        if not dp._PRODUCT.fullmatch(name) or not 3<=len(name)<=80 or name.lower() in dp._GENERIC or dp._NCT.search(name) or not re.search('[A-Za-z]',name):
            continue
        ids=dp._values(e.get('ncts'))
        if any(not isinstance(n,str) or not dp._NCT.fullmatch(n.strip()) for n in ids):
            continue
        ids=tuple(sorted({i.strip().upper() for i in ids}))[:6]
        conds=[s.strip() for s in dp._values(e.get('conditions')) if isinstance(s,str) and 3<=len(s)<=150 and dp._norm(s)][:16]
        clean.append((e['key'],name,ids,conds))
    if not clean:
        return out
    names=tuple(sorted({x[1].lower() for x in clean}))
    ncts=tuple(sorted({n for x in clean for n in x[2][:2]}))
    try:
        provider,rows=_catalog(names,ncts,end,int(monotonic()//900))
    except _ERRORS:
        for key,*_ in clean:
            out[key]=_base('unavailable',end)
        return out
    for key,name,ids,conds in clean:
        out[key]=_assign(name,ids,conds,end,rows)
        out[key]['provider']=provider
        out[key]['text']=out[key]['text'].replace('Europe PMC ·',provider+' ·',1)
    return out
