"""Protocol citations and manually verified descriptive counts. Raw source text stays local."""
from functools import lru_cache
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

import quality_literature as ql

_NCT=re.compile(r'(?<!\w)NCT[0-9]{8}(?!\w)',re.I)
_ID=re.compile(r'[1-9][0-9]{0,9}\Z')
_PREPRINT=re.compile(r'\b(?:bioRxiv|medRxiv|Research Square|arXiv|preprint)\b',re.I)
_BLOCKED=re.compile(r'\b(?:retract(?:ed|ion)|expression of concern|withdrawn)\b',re.I)
_LABELS={'preprint':'Препринт','conference_abstract':'Тезисы конференции','journal_article':'Статья'}
_BYTES=4_000_000

@lru_cache(maxsize=1)
def _curated():
    return json.loads((Path(__file__).parent/'fixtures'/'protocol_publications.json').read_text(encoding='utf-8'))

def _observations(item):
    result=[]
    for row in item.get('reported_observations',[]):
        numerator,denominator=row.get('numerator'),row.get('denominator')
        if (type(numerator) is not int or type(denominator) is not int or not 0<=numerator<=denominator or denominator<1
                or not all(isinstance(row.get(k),str) and row[k].strip() for k in ('code','label','population','timepoint','source_locator'))):
            continue
        result.append(dict(row,id=item['doi'].lower()+'#'+row['code'],unit='participants',statistic='observed_proportion',
                           applicability='protocol_reported',source_type=item['source_type'],nct=item['nct'],doi=item['doi'],
                           date=item['date'],url=item['url'],individual_effect_verified=False))
    return result

def reported_observations(protocol_papers):
    by_id={o['id']:o for p in protocol_papers for o in p.get('reported_observations',[])
           if o.get('applicability')=='protocol_reported' and o.get('nct') in (p.get('matched_ncts') or []) and o.get('id')}
    return list(by_id.values())

def curated(ncts,end):
    rows=[]
    for item in _curated():
        if item['nct'] not in ncts or max(ql._day(item['date']),ql._day(item['doi_registered']))>end:
            continue
        row=dict(item,id='doi-'+item['doi'].lower(),matched_ncts=[item['nct']],source_label=_LABELS[item['source_type']],
                 provider=item['publisher'],relationship='protocol_associated',individual_effect_verified=False,
                 date_basis='crossref_published_online',lookup='curated_doi',population_scope='protocol_only',
                 reported_observations=_observations(item),
                 evidence='Номер протокола указан в разделе регистрации исследования. Материал представлен как тезисы.')
        rows.append(row)
    return rows

def _label(node):
    return ql._text(''.join(node.itertext()),220) if node is not None else ''

def _jats(article,wanted,end):
    meta=article.find('./front/article-meta')
    if meta is None:
        return None
    ids={n.get('pub-id-type'):n.text or '' for n in meta.findall('article-id')}
    pmcid=ids.get('pmcid','')
    if not re.fullmatch(r'PMC[1-9][0-9]{0,10}',pmcid):
        return None
    types=article.get('article-type','')
    title=_label(meta.find('title-group/article-title'))
    journal=_label(article.find('./front/journal-meta/journal-title-group/journal-title'))
    journal=journal or _label(article.find('./front/journal-meta/journal-id'))
    notice=' '.join((types,title,*[n.get('related-article-type','') for n in meta.findall('related-article')]))
    if not title or _BLOCKED.search(notice):
        return None
    dates=[d for n in meta.findall('pub-date') if n.get('pub-type') in ('epub','ppub',None)
           and (d:=ql._xml_day(_date_node(n)))]
    published=min(dates,default=None)
    if not published or published>end:
        return None
    body=article.find('body')
    if body is None:
        return None
    locations={}
    # Inspect paragraphs inside the article body only. Citations, references, tables and
    # supplementary documents are outside this evidence locator.
    sections=[body,*body.findall('.//sec')]
    for sec in sections:
        heading=_label(sec.find('title'))
        methods=bool(re.search(r'\b(?:methods?|study design|validation|patients and materials|clinical and experimental data)\b',
                               (sec.get('sec-type') or '')+' '+heading,re.I))
        for p in sec.findall('p'):
            text=''.join(p.itertext())
            for nct in wanted.intersection(s.upper() for s in _NCT.findall(text)):
                if nct not in locations or methods and locations[nct][0]!='methods_mention':
                    locations[nct]=('methods_mention' if methods else 'body_mention',heading or 'Body')
    if not locations:
        return None
    publisher=journal or 'PubMed Central'
    category=' '.join(_label(n) for n in meta.findall('article-categories/subj-group/subject'))
    kind='preprint' if _PREPRINT.search(' '.join((types,journal,category))) else 'journal_article'
    pmid=ids.get('pmid')
    if not pmid or not _ID.fullmatch(pmid):
        pmid=None
    return dict(id='pubmed-'+pmid if pmid else 'pmc-'+pmcid,pmid=pmid,pmcid=pmcid,pmcid_version=ids.get('pmcid-ver'),
                doi=ids.get('doi'),title=title,date=published,provider=publisher,source_type=kind,source_label=_LABELS[kind],
                date_basis='pmc_publication_date_and_entry_cutoff',index_cutoff=end,lookup='pmc_fulltext',locations=locations,
                matched_ncts=sorted(locations),relationship='protocol_associated',individual_effect_verified=False,
                population_scope='protocol_only',url='https://pmc.ncbi.nlm.nih.gov/articles/'+pmcid+'/')

def _date_node(node):
    # Reuse the PubMed calendar validator with the lowercase JATS date element names.
    pub=ET.Element('PubDate')
    for key in ('year','month','day'):
        ET.SubElement(pub,key.capitalize()).text=node.findtext(key) or ''
    return pub

def term(ncts):
    return '('+' OR '.join('"'+n+'"[All Fields]' for n in ncts)+')'

def fetch(budget,ncts,end,limit,*,offset=0):
    limit=min(limit,10000-offset)
    if limit<1:
        raise ValueError('PMC result window')
    def use(service,params):
        return ql._ncbi(service,params,timeout=budget.take(),deadline=budget.until,max_bytes=_BYTES)
    result=json.loads(use('esearch',dict(db='pmc',term=term(ncts),retmax=limit,retstart=offset,retmode='json',
                                        datetype='edat',mindate='1900/01/01',maxdate=end.replace('-','/'))))['esearchresult']
    ids=result['idlist']
    count=int(result['count'])
    if (not isinstance(ids,list) or len(ids)>limit or any(not isinstance(i,str) or not _ID.fullmatch(i) for i in ids)
            or count<len(ids) or not ids and count>offset or result.get('errorlist',{}).get('fieldsnotfound')):
        raise ValueError('PMC identifiers')
    if not ids:
        return [],count,[],0
    data=use('efetch',dict(db='pmc',retmode='xml',id=','.join(ids)))
    if b'<!ENTITY' in data.upper():
        raise ValueError('PMC XML')
    root=ET.fromstring(data)
    if root.tag!='pmc-articleset':
        raise ValueError('PMC XML')
    available=[];identifiers=[];rows=[]
    for a in root.findall('article'):
        pmcid=a.findtext('./front/article-meta/article-id[@pub-id-type="pmcid"]','')
        if pmcid[3:] not in ids or not pmcid.startswith('PMC') or pmcid in available:
            continue
        available.append(pmcid)
        identifiers.append(a.findtext('./front/article-meta/article-id[@pub-id-type="pmid"]') or pmcid)
        row=_jats(a,set(ncts),end)
        if row:
            rows.append(row)
    return rows,count,identifiers,len(ids)-len(available)

def for_candidate(records,ncts,show):
    """Deduplicate by PMID, DOI or PMCID. Keep source origin and locator for each link."""
    out=[];seen=set()
    for r in sorted(records,key=lambda item:item['date'],reverse=True):
        matched=sorted(set(r.get('matched_ncts',[]))&set(ncts))
        if not matched:
            continue
        aliases={str(r[k]).casefold() for k in ('id','pmid','doi','pmcid') if r.get(k)}
        if aliases & seen:
            continue
        seen.update(aliases)
        row=dict(r,matched_ncts=matched)
        locations=row.pop('locations',{})
        if locations:
            row['locators']={n:{'kind':locations[n][0],'section':locations[n][1]} for n in matched}
            row['locator']=' · '.join(dict.fromkeys(locations[n][1] for n in matched))
            row['relation_detail']=('methods_mention' if any(locations[n][0]=='methods_mention' for n in matched) else 'body_mention')
            row['evidence']='Точный NCT указан в полном тексте. Связь относится к протоколу.'
        out.append(row)
    return out[:show],len(out)
