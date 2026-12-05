"""Bounded public bibliography for a scoped dossier or a shared portfolio batch.

A publication is a report, not a trial. Search by registry identifier first, then by
registry product names and indication. Keep citation-level inferences separate from
the registry's arms, clinical effect estimates and commercial decisions.
"""
from collections import Counter
from datetime import date, datetime, timezone
from itertools import zip_longest
import json
import re
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from xml.etree import ElementTree as ET

import decision_papers as dp
import decision_protocol_papers as protocol
import quality_literature as ql
import query_indications as indications


# Two stages per dossier or shared group. No per-product network fan-out in a group.
_LIMITS = {
    'fast': dict(max_requests=4, deadline_s=8, io_s=2.8, per_stage=12, ncts=3, group_ncts=14, aliases=2, conditions=3, show=7),
    'full': dict(max_requests=10, deadline_s=48, io_s=6, per_stage=32, ncts=64, group_ncts=64, aliases=6, conditions=10, show=24),
}
# DEEP uses the existing FULL literature allowance; the original requested
# mode stays in receipts and the caller's scope is never rewritten.
_SEARCH_BUDGET_MODE = {'fast': 'fast', 'full': 'full', 'deep': 'full'}
_LIMIT_BYTES = 5_000_000
_NUMERIC = re.compile(r'[1-9][0-9]{0,9}\Z')
_PUBLIC_TERM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ,'()/.-]{1,93}\Z")
_UNSAFE = re.compile(r'\b(?:AND|OR|NOT)\b|://|@|[<>{}\[\]"\\]')
_EXCLUDED = re.compile(r'\b(?:retract(?:ed|ion)|in vitro|in mice|mouse model|in rats|preclinical|study protocol|trial protocol)\b',re.I)
_SECONDARY = re.compile(r'\b(?:subgroups?|post[ -]hoc|secondary analysis|exploratory analysis|pooled analysis|quality of life|patient.reported outcomes?|biomarker analysis|cost.effectiveness|budget impact|approval summary|long.term follow.up|updated (?:results|analysis)|follow.up analysis)\b',re.I)
_RESULT = re.compile(r'\b(?:hazard ratio|odds ratio|risk ratio|confidence interval|median (?:progression.free |overall )?survival|patients (?:were |had )?(?:randomi[sz]ed|randomly assigned|assigned|enrolled)|participants (?:were )?(?:randomi[sz]ed|assigned|enrolled)|\d[\d,]* (?:patients|participants) (?:were |received)|objective response (?:rate )?was)\b',re.I)
_PRIMARY = re.compile(r'\b(?:primary (?:end ?points?|outcomes?|objectives?|efficacy)|dual primary|co.primary|phase [123iv]+.{0,45}(?:randomi[sz]ed|trial)|random(?:ly assigned|ized trial|ised trial))\b',re.I)
_NEGATIVE = re.compile(r'\b(?:did not (?:significantly )?(?:improve|prolong|meet (?:its |the )?(?:co.primary |primary )?(?:end ?points?|objectives?)|demonstrate (?:superiority|non.inferiority))|(?:primary (?:end ?points?|objectives?) (?:was|were) not (?:met|reached))|(?:stopped|terminated) (?:early )?(?:for|due to) futility)\b',re.I)
_POPULATION = re.compile(r'\b(?:patients|participants|adults|individuals|children|people) (?:enrolled )?(?:with|who had|diagnosed with) ([^.;:]{3,110})',re.I)
_UPPER = re.compile(r'\b(?:upper (?:urinary )?tract|renal pelvis|ureteral|ureteric|UTUC)\b',re.I)
_BROADER = ('urothelial carcinoma','urothelial cancer','transitional cell carcinoma','transitional cell cancer')
# A tumour site can act as a negative control even when it is absent from the query menu.
# Require an explicit diagnosis, or an organ in a coordinated list ending in a diagnosis.
# A site mentioned as a metastasis alone is not the primary site.
_SITE_ALIASES = {'breast':r'breast|mammary','bladder':r'(?:urinary )?bladder','lung':r'lung|bronchogenic',
                 'ovary':r'ovarian|ovary','endometrium':r'endometrial|endometrium|uterine|uterus',
                 'cervix':r'cervical|cervix','fallopian tube':r'fallopian tube','peritoneum':r'primary peritoneal',
                 'liver':r'hepatocellular|hepatic|liver','kidney':r'renal|kidney','prostate':r'prostate|prostatic',
                 'bowel':r'colorectal|colon|colonic|rectal','pancreas':r'pancreatic|pancreas','gastric':r'gastric|stomach',
                 'esophagus':r'oesopha(?:geal|gus)|esopha(?:geal|gus)','thyroid':r'thyroid','gallbladder':r'gall ?bladder',
                 'head and neck':r'head and neck','testis':r'testicular|testis','biliary':r'biliary tract|bile duct'}
_SITE_GROUP = '(?:'+'|'.join(_SITE_ALIASES.values())+')'
_DIAGNOSIS = r'(?:cancers?|carcinomas?|adenocarcinomas?|neoplasms?|tumou?rs?|malignan(?:cy|cies))'
_MODIFIER = r'(?:(?:epithelial|endometrioid|squamous|cell|ductal|urothelial|papillary|invasive|triple negative|triple-negative|solid|recurrent|advanced|metastatic|serous|high.grade|clear.cell)\s+){0,4}'
_DIAG_SITE = re.compile(r'\b('+_SITE_GROUP+r')\s+'+_MODIFIER+_DIAGNOSIS+r'\b|\b'+_DIAGNOSIS+r'\s+of\s+(?:the\s+)?('+_SITE_GROUP+r')\b',re.I)
_PAIRED_SITES = re.compile(r'\b('+_SITE_GROUP+r')\s*(?:,|\band\b|\bor\b|/)\s*'+_MODIFIER+'('+_SITE_GROUP+r')\s+'+_MODIFIER+_DIAGNOSIS+r'\b',re.I)
_GENE_DISEASE = re.compile(r'\bbreast cancer\s+(?:type\s+[12]\s+)?(?:(?:susceptibility|resistance|predisposition|associated)[ -]+(?:genes?|proteins?|loci|variants?|mutations?)|genes?(?=\s*[(]BRCA)|[12]\s*[(]BRCA[12]\b)',re.I)

def _primary_sites(text):
    forms={site.lower() for pattern in (_DIAG_SITE,_PAIRED_SITES) for m in pattern.finditer(text) for site in m.groups() if site}
    return {key for key,pattern in _SITE_ALIASES.items() if any(re.fullmatch(pattern,site) for site in forms)}
_RELATION = dict(primary_candidate='Кандидат в первичные отчёты',secondary='Вторичный анализ',review='Обзор',
                 protocol_associated='Публикация по протоколу',candidate_context='Статья по препарату и показанию')
_RANK = {k:i for i,k in enumerate(('primary_candidate','secondary','protocol_associated','candidate_context','review'))}

def _uniq(values):
    return list(dict.fromkeys(x for x in values if x))

def _strings(values):
    return [s.strip() for s in dp._values(values) if isinstance(s,str) and s.strip()]

def _safe_term(s):
    return isinstance(s,str) and _PUBLIC_TERM.fullmatch(s) and not _UNSAFE.search(s)

def _safe_name(s):
    return (isinstance(s,str) and 3<=len(s)<=80 and dp._PRODUCT.fullmatch(s)
            and not _UNSAFE.search(s) and s.casefold() not in dp._GENERIC
            and not dp._NCT.search(s) and re.search('[a-z]',s,re.I))

def _round_robin(groups, limit):
    return _uniq(x for row in zip_longest(*groups) for x in row)[:limit]

def _prepare(entry, lim):
    scope=entry.get('scope') or {}
    query=scope.get('query') or {}
    name=entry.get('name')
    aliases=_strings((scope.get('candidate') or {}).get('aliases',[]))
    names=_uniq(s.casefold() for s in [name,*aliases] if _safe_name(s))
    ns=_strings(entry.get('ncts'))
    if any(not dp._NCT.fullmatch(n) for n in ns):
        raise ValueError('NCT')
    ncts=_uniq(n.upper() for n in ns)
    if not names and not ncts:
        raise ValueError('identity')
    requested=query.get('indication') or ''
    label=indications.canonical(requested) if isinstance(requested,str) and requested else ''
    # Only controlled indication vocabulary or structured public registry fields leave the process.
    # Never use question text, arbitrary query terms, private comments, locations or personal identifiers.
    study_conditions=_uniq(s for vals in (scope.get('study_conditions') or {}).values() for s in _strings(vals) if _safe_term(s))
    data_conditions=[s for s in _strings(entry.get('conditions')) if _safe_term(s)]
    safe_conditions=[s for s in data_conditions if s.casefold() in {c.casefold() for c in study_conditions}]
    if label:
        safe_conditions=[label,*indications.terms(label)]
    elif requested:
        safe_conditions=[s for s in safe_conditions if s.casefold()==str(requested).casefold()]
    else:
        safe_conditions=safe_conditions or study_conditions
    terms=_uniq(s.casefold() for s in safe_conditions if _safe_term(s))
    if label in ('Bladder Cancer','Non-Muscle Invasive Bladder Cancer','Muscle Invasive Bladder Cancer'):
        terms=_uniq([label.casefold(),*_BROADER[:2],*terms,*_BROADER[2:]])
    return dict(name=name or '',names=names[:lim['aliases']],ncts=ncts[:lim['ncts']],all_ncts=ncts,
                requested_mode=query.get('mode','full'),
                terms=terms,search_terms=terms[:lim['conditions']],label=label or requested,
                target_requested=bool(requested or data_conditions),alias_count=len(names),
                cohort_status=scope.get('cohort_status') or {},kind=(scope.get('candidate') or {}).get('kind'),
                candidate_id=(scope.get('candidate') or {}).get('key') or (scope.get('candidate') or {}).get('name') or name or '')

def _plan(prepared,lim):
    specs=list(prepared.values())
    return dict(ncts=_round_robin([s['ncts'] for s in specs],lim['group_ncts']),
                names=_round_robin([s['names'] for s in specs],len(specs)*lim['aliases']),
                terms=_round_robin([s['search_terms'] for s in specs],max(lim['conditions'],min(16,len(specs)*lim['conditions']))))

def _query(provider,stage,plan,end):
    ncts,names,terms=(plan[k] for k in ('ncts','names','terms'))
    if provider=='PubMed':
        if stage=='registry':
            return '('+' OR '.join(f'{n}[si] OR {n}[tiab]' for n in ncts)+')'
        field='ti' if plan.get('title_only') or not terms else 'tiab'
        products=' OR '.join(f'"{n}"[{field}]' for n in names)
        condition=' OR '.join(f'"{t}"[tiab]' for t in terms)
        text='('+products+')'+(' AND ('+condition+')' if condition else '')
        if plan.get('paired') and ncts:
            text+=' AND ('+' OR '.join(f'{n}[si] OR {n}[tiab]' for n in ncts)+')'
        if plan.get('safety'):
            text+=' AND (safety[tiab] OR "adverse events"[tiab] OR tolerability[tiab])'
        return text
    if stage=='registry':
        # The inexpensive text-index query recovers explicit registration mentions when
        # NCBI is unavailable. Structured-only NCT links remain a PubMed-specific search.
        where=' OR '.join(f'TITLE_ABS:"{n}"' for n in ncts)
    else:
        field='TITLE' if plan.get('title_only') or not terms else 'TITLE_ABS'
        where=' OR '.join(f'{field}:"{n}"' for n in names)
        if terms:
            where='('+where+') AND ('+' OR '.join(f'TITLE_ABS:"{t}"' for t in terms)+')'
    if plan.get('paired') and ncts:
        where='('+where+') AND ('+' OR '.join(f'TITLE_ABS:"{n}"' for n in ncts)+')'
    if plan.get('safety'):
        where='('+where+') AND (TITLE_ABS:"safety" OR TITLE_ABS:"adverse events" OR TITLE_ABS:"tolerability")'
    return '('+where+') AND SRC:MED AND FIRST_PDATE:[1900-01-01 TO '+end+']'

class _BudgetExhausted(TimeoutError):
    pass

class _Budget:
    def __init__(self,mode):
        self.limits=_LIMITS[mode]
        self.started=monotonic()
        self.until=self.started+self.limits['deadline_s']
        self.requests=0
    def take(self,io_s=None):
        if self.requests>=self.limits['max_requests'] or monotonic()>=self.until:
            raise _BudgetExhausted('budget')
        self.requests+=1
        return min(io_s or self.limits['io_s'],self.until-monotonic())

def _xml_row(a):
    title=ql._text(''.join(t for n in a.findall('.//ArticleTitle') for t in n.itertext()),700)
    abstract_nodes=a.findall('.//Abstract/AbstractText')
    def para(n):
        return ''.join(n.itertext())
    outcome=' '.join(para(n) for n in abstract_nodes if (n.get('NlmCategory') or n.get('Label') or '').upper() in ('RESULTS','FINDINGS','CONCLUSIONS','CONCLUSION','INTERPRETATION'))
    dates=[ql._xml_day(n) for n in a.findall('.//ArticleDate')+a.findall('.//JournalIssue/PubDate')]
    ncts=_uniq(s.upper() for db in a.findall('.//DataBank') if (db.findtext('DataBankName') or '').casefold()=='clinicaltrials.gov'
               for s in (n.text or '' for n in db.findall('AccessionNumberList/AccessionNumber')) if dp._NCT.fullmatch(s))
    notice=any(n.get('RefType') in ('RetractionIn','RetractionOf','ExpressionOfConcernIn','ExpressionOfConcernFor','RetractedandRepublishedIn')
               for n in a.findall('.//CommentsCorrections'))
    return dict(pmid=a.findtext('MedlineCitation/PMID'),title=title,abstract=ql._text(' '.join(para(n) for n in abstract_nodes),45000),
                result_text=ql._text(outcome,18000),types=[n.text for n in a.findall('.//PublicationType') if n.text],
                date=min((d for d in dates if d),default=None),indexed=ql._xml_day(a.find('.//PubMedPubDate[@PubStatus="pubmed"]')),
                journal=ql._text(a.findtext('.//Journal/Title'),170),registry=ncts,notice=notice)

def _europe_row(x):
    corrections=(x.get('commentCorrectionList') or {}).get('commentCorrection') or []
    notice=str(x.get('isRetracted','')).upper() in ('Y','TRUE') or any(
        re.search('retract|expression of concern',str(n.get('type') or n.get('refType')),re.I) for n in corrections if isinstance(n,dict))
    return dict(pmid=x.get('pmid') or x.get('id'),title=ql._text(x.get('title'),700),abstract=ql._text(x.get('abstractText'),45000),
                types=(x.get('pubTypeList') or {}).get('pubType') or [],date=x.get('firstPublicationDate'),indexed=x.get('firstIndexDate'),
                journal=ql._text(((x.get('journalInfo') or {}).get('journal') or {}).get('title') or x.get('journalTitle'),170),
                registry=[],notice=notice)

def _read(budget, provider, stage, plan, end, limit):
    term=_query(provider,stage,plan,end)
    if provider=='PubMed':
        def use(service,params):
            return ql._ncbi(service,params,timeout=budget.take(),deadline=budget.until,max_bytes=_LIMIT_BYTES)
        offset=plan.get('_offset',0)
        pending=plan.get('_pending_ids') or []
        if pending:
            ids=pending
            count=plan['_total']
        else:
            window=min(10000-offset,limit*(3 if plan.get('_paging') else 1))
            if window<1:
                raise ValueError('PubMed result window')
            query=json.loads(use('esearch',dict(db='pubmed',term=term,retmax=window,retstart=offset,retmode='json',sort='relevance',
                                                datetype='pdat',mindate='1900/01/01',maxdate=end.replace('-','/'))))['esearchresult']
            ids=query['idlist']
            count=int(query['count'])
            if (not isinstance(ids,list) or len(ids)>window or any(not isinstance(i,str) or not _NUMERIC.fullmatch(i) for i in ids)
                    or count<len(ids) or (not ids and count>offset) or query.get('ERROR') or query.get('errorlist',{}).get('fieldsnotfound')):
                raise ValueError('search')
        if plan.get('_paging'):
            plan['_next_ids']=ids[limit:]
        ids=ids[:limit]
        if not ids:
            return [],count,0
        data=use('efetch',dict(db='pubmed',retmode='xml',id=','.join(ids)))
        if b'<!ENTITY' in data.upper():
            raise ValueError('XML')
        root=ET.fromstring(data)
        if root.tag!='PubmedArticleSet':
            raise ValueError('XML')
        rows=[_xml_row(a) for a in root.findall('PubmedArticle') if a.findtext('MedlineCitation/PMID') in ids]
        # ESearch can return book chapters alongside articles. Account for the returned
        # records explicitly rather than reporting a missing EFetch response.
        rows.extend(dict(pmid=pmid,excluded_record_type='book') for a in root.findall('PubmedBookArticle')
                    if (pmid:=a.findtext('BookDocument/PMID')) in ids)
        if not rows:
            raise ValueError('records')
        return rows,count,len(ids)
    params=dict(query=term,resultType='core',format='json',pageSize=limit)
    if plan.get('_paging'):
        params['cursorMark']=plan.get('_cursor') or '*'
    url=ql._ENDPOINT+'?'+urlencode(params)
    req=Request(url,headers={'Accept':'application/json'})
    fallback_s=10 if budget.limits['deadline_s']>8 else budget.limits['io_s']
    with ql._open_public(build_opener(ql._FixedOrigin()),req,timeout=budget.take(fallback_s)) as resp:
        data=resp.read(_LIMIT_BYTES+1)
    if len(data)>_LIMIT_BYTES:
        raise ValueError('size')
    payload=json.loads(data)
    rows=payload['resultList']['result']
    count=int(payload['hitCount'])
    if (not isinstance(rows,list) or len(rows)>limit or len(rows)>count or not rows and count>plan.get('_offset',0)
            or not all(isinstance(r,dict) and r.get('source')=='MED' for r in rows)):
        raise ValueError('records')
    if plan.get('_paging'):
        cursor=payload.get('nextCursorMark')
        plan['_next_cursor']=cursor if isinstance(cursor,str) and 0<len(cursor)<=1500 else None
    return [_europe_row(r) for r in rows],count,len(rows)


def _population(spec,title,abstract):
    label=spec['label']
    title=_GENE_DISEASE.sub('gene',title)
    sample=' '.join(_GENE_DISEASE.sub('gene',m.group(1)) for m in _POPULATION.finditer(abstract))
    study=dp._norm(title+' '+sample)
    matches=[term for term in spec['terms'] if dp._matches(study,dp._norm(term))]
    known=indications.canonical(label) if label else ''
    title_match=bool(known and indications.indication_basis(known,[],title))
    direct=title_match or bool(known and indications.indication_basis(known,[],sample))
    target_sites=_primary_sites(known or label)
    title_sites=_primary_sites(title) if target_sites else set()
    if title_sites-target_sites:
        if title_sites&target_sites or title_match:
            return 'mixed_sites',matches or [label]
        return 'different',[]
    # A target-only report can come from a basket trial. Its explicitly reported cohort takes
    # precedence over the abstract's description of all populations eligible for the protocol.
    if target_sites and not title_sites and not title_match:
        sample_sites=_primary_sites(sample)
        if sample_sites-target_sites:
            if sample_sites&target_sites:
                return 'mixed_sites',matches or [label]
            return 'different',[]
    alternative=''
    if known:
        try:
            alternative=indications.question_indication(title)
        except ValueError:
            if title_match:
                return 'mixed_sites',matches or [label]
            if known!='Cancer':
                return 'different',[]
    # An explicit different population in the title outweighs background examples in the abstract.
    related={known,'Bladder Cancer','Urothelial Carcinoma'} if known.endswith('Bladder Cancer') else {known}
    if known!='Cancer' and alternative and alternative not in related and not title_match:
        return 'different',[]
    if known in ('Bladder Cancer','Non-Muscle Invasive Bladder Cancer','Muscle Invasive Bladder Cancer'):
        if (_UPPER.search(title) and not re.search(r'\bbladder\b',title,re.I)
                or re.search(r'\bgall\s?bladder\b|\b(?:secondary|metasta\w* (?:to|in)) (?:the )?bladder\b|\bbladder metastas',title,re.I)):
            return 'different',[]
        broader=any(dp._matches(study,term) for term in _BROADER)
        if _UPPER.search(title) or not direct and broader:
            return 'broader_population',matches or [label]
        if known!='Bladder Cancer' and not direct and indications.indication_basis('Bladder Cancer',[],title):
            other='Muscle Invasive Bladder Cancer' if known.startswith('Non-') else 'Non-Muscle Invasive Bladder Cancer'
            if indications.indication_basis(other,[],title):
                return 'different',[]
            return 'broader_population',matches or ['Bladder Cancer']
    if direct or not known and matches:
        return 'matched',matches or [known]
    if alternative and alternative!=known:
        return 'different',[]
    if not spec['target_requested']:
        return 'unspecified',[]
    return 'unconfirmed',[]

def _classify(spec,a,end):
    pmid=a.get('pmid')
    if not isinstance(pmid,str) or not _NUMERIC.fullmatch(pmid):
        return None,'identifier'
    if a.get('excluded_record_type'):
        return None,'excluded_design'
    try:
        if max(ql._day(a['date']),ql._day(a['indexed']))>end:
            return None,'after_cutoff'
    except (ValueError,KeyError):
        return None,'date_missing'
    title,abstract=a.get('title',''),a.get('abstract','')
    tags={t.casefold() for t in a.get('types',[]) if isinstance(t,str)}
    preprint='preprint' in tags
    if a.get('notice') or tags&(dp._EXCLUDE-{'preprint'}) or not title or _EXCLUDED.search(title):
        return None,'excluded_design'
    title_norm=dp._norm(title)
    full=dp._norm(title+' '+abstract)
    names=[s for s in spec['names'] if dp._matches(full,dp._norm(s))]
    title_name=any(dp._matches(title_norm,dp._norm(s)) for s in names)
    registry=set(a.get('registry') or [])
    mentioned={n.upper() for n in dp._NCT.findall(title+' '+abstract)}
    ncts=sorted(registry|mentioned)
    linked=sorted(set(spec['all_ncts'])&set(ncts))
    population,matches=_population(spec,title,abstract)
    mixed=population=='mixed_sites'
    if mixed:
        population='broader_population'
    if population=='different' and not linked:
        return None,'population'
    if not names or preprint or population=='different':
        if linked:
            note=('В статье другая популяция. Совпал номер протокола.' if population=='different' else
                  'Совпал номер исследования. Роль данного препарата в статье требует проверки.')
            return dict(id='pubmed-'+pmid,pmid=pmid,title=title,date=a['date'],indexed=a['indexed'],
                        source_type='preprint' if preprint else 'journal_article',source_label='Препринт' if preprint else 'Статья',
                        provider=a.get('journal') or 'PubMed',lookup='registry_metadata',
                        locator='ClinicalTrials.gov accession' if registry.intersection(linked) else 'Title / Abstract',
                        url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/',matched_ncts=linked,
                        relationship='protocol_associated',population_scope=population,individual_effect_verified=False,
                        evidence=note),'protocol_only'
        return None,'excluded_design' if preprint else 'product'
    if not linked and population=='unconfirmed':
        return None,'population'
    review=bool(tags&dp._REVIEW or re.search(r'\b(?:systematic review|meta.analysis|narrative review)\b',title,re.I))
    secondary=bool(_SECONDARY.search(title))
    trial=bool(tags&dp._TRIAL or any(t.startswith('clinical trial, phase') for t in tags) or _PRIMARY.search(title+' '+abstract))
    if not linked and (not title_name or not (trial or review or secondary)):
        return None,'trial_or_title'
    cohort_admitted=all(spec.get('cohort_status',{}).get(n) in (None,'in_scope') for n in linked)
    primary=(linked and len(ncts)==1 and title_name and population in ('matched','broader_population') and cohort_admitted and not mixed
             and trial and _PRIMARY.search(title+' '+abstract) and _RESULT.search(abstract))
    if review:
        relationship='review'
    elif secondary:
        relationship='secondary'
    elif primary:
        relationship='primary_candidate'
    elif linked:
        relationship='protocol_associated'
    else:
        relationship='candidate_context'
    signal='explicit_negative' if relationship=='primary_candidate' and _NEGATIVE.search(a.get('result_text') or abstract) else 'unclassified'
    design=('обзор' if review else 'рандомизированное исследование' if 'randomized controlled trial' in tags else
            'клиническое исследование' if trial else 'публикация')
    evidence=_RELATION[relationship]+'.'
    if linked:
        evidence+=' Совпали '+', '.join(linked)+'.'
    limits='Сверьте группы лечения, исходы и роль препарата в оригинале. Отдельный эффект компонента не оценивался.'
    if mixed:
        limits+=' В статье несколько первичных локализаций. Результаты отдельной когорты по заданному показанию требуют сверки.'
    elif population=='broader_population':
        limits+=' Популяция шире заданной локализации. Для подгруппы нужна отдельная оценка.'
    elif population=='unconfirmed':
        limits+=' Показание в названии и описании популяции не подтверждено.'
    if not cohort_admitted:
        limits+=' В реестре не установлена отдельная когорта заданного показания.'
    if review or secondary:
        limits+=' Может использовать данные тех же участников.'
    if signal=='explicit_negative':
        evidence+=' Авторы сообщают о недостижении цели или статистически незначимом улучшении. Сверьте конечную точку.'
    kind='linked' if linked else 'review' if review else 'other_trial' if ncts else 'other'
    return dict(id='pubmed-'+pmid,pmid=pmid,title=title,date=a['date'],indexed=a['indexed'],journal=a.get('journal',''),
                url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/',ncts=ncts,matched_ncts=linked,kind=kind,design=design,
                topics=[label for regex,label in dp._TERMS if re.search(regex,abstract,re.I)],condition_matches=matches,
                matched_names=names,relationship=relationship,population_scope=population,outcome_signal=signal,
                population_basis='multiple_primary_sites' if mixed else population,
                individual_effect_verified=False,nct_sources={n:('structured_and_text' if n in registry and n in mentioned else
                      'structured' if n in registry else 'text') for n in linked},evidence=evidence,limits=limits),None

def _empty(status,end):
    return dict(status=status,provider='PubMed / Europe PMC',cutoff=end,papers=[],sources=[],
                metrics=dict(papers=0,linked=0,other_trials=0,reviews=0,other=0,condition_matches=0,primary_candidates=0,negative_reports=0),
                text='Для поиска нужны проверяемые названия, номера протоколов и дата.',
                review='Проверьте название препарата и дату среза.')

def _attach(spec,records,search,show,protocol_records=()):
    out=_empty('empty',search['cutoff'])
    selected=[]
    protocol_only=[]
    excluded=Counter()
    for data in records.values():
        article,reason=_classify(spec,data,search['cutoff'])
        if reason:
            excluded[reason]+=1
            if reason=='protocol_only':
                protocol_only.append(article)
        else:
            selected.append(article)
    selected.sort(key=lambda p:(_RANK[p['relationship']],p['population_scope']!='matched',-int(p['date'].replace('-','')),p['pmid']))
    # Keep one explicitly negative primary report visible, including when many newer records match.
    return_all=search.get('mode')=='full'
    display=selected if return_all else selected[:show]
    negative=next((p for p in selected if p['outcome_signal']=='explicit_negative'),None)
    if negative and negative not in display:
        display[-1]=negative
    m=out['metrics']
    for p in display:
        m['papers']+=1
        m[{'linked':'linked','review':'reviews','other_trial':'other_trials','other':'other'}[p['kind']]]+=1
        m['condition_matches']+=int(bool(p['condition_matches']))
        m['primary_candidates']+=int(p['relationship']=='primary_candidate')
        m['negative_reports']+=int(p['outcome_signal']=='explicit_negative')
        out['sources'].append(dict(id=p['id'],label=p['title'],url=p['url'],date=p['date']))
    candidate_ids={p['pmid'] for p in selected}
    linked_sources=(p for p in [*protocol_records,*protocol_only] if not p.get('pmid') or p['pmid'] not in candidate_ids)
    protocol_only,protocol_count=protocol.for_candidate(linked_sources,spec['all_ncts'],None if return_all else show)
    search=dict(search,matched=len(selected),rejected=sum(excluded.values()),excluded=dict(excluded),
                candidate_ncts=len(spec['all_ncts']),candidate_ncts_queried=sum(n in search['registry_terms'] for n in spec['all_ncts']),
                candidate_names=len(spec['names']),candidate_aliases_available=spec['alias_count'],displayed=len(display),
                protocol_only=protocol_count)
    search['truncated']|=(search['candidate_ncts']>search['candidate_ncts_queried'] or
                          search['candidate_names']<spec['alias_count'] or (not return_all and len(selected)>show))
    states={s['status'] for s in search['stages']}
    useful=_uniq(s['provider'] for s in search['stages'] if s['status'] in ('ok','empty','partial'))
    if protocol_only:
        useful=_uniq([*useful,*[p['provider'] for p in protocol_only if p.get('lookup')=='curated_doi']])
    provider=' / '.join(useful) or 'PubMed / Europe PMC'
    if not spec['names']:
        coverage='unresolved_identity'
    elif 'budget' in states:
        coverage='budget'
    elif 'unavailable' in states:
        coverage='partial_source'
    elif 'partial' in states:
        coverage='partial_response'
    elif search['truncated'] or excluded['date_missing']:
        coverage='bounded'
    else:
        coverage='complete'
    search['coverage']=coverage
    if display:
        status='ok'
    elif protocol_only:
        status='registry_only'
    elif not spec['names']:
        status='unresolved_identity'
    elif not useful:
        status='unavailable'
    elif not search['complete']:
        status='partial'
    else:
        status='empty' if coverage=='complete' else 'bounded_empty'
    if display:
        text=f"{provider} · показано {len(display)} публикаций из {len(selected)} сопоставленных. Кандидатов в первичный отчёт — {m['primary_candidates']}. "
        text+=display[0]['evidence']
    else:
        text={'empty':'По выполненным запросам проверены все полученные записи. Совпадений нет.',
              'bounded_empty':'Среди просмотренных записей совпадений нет. Часть выдачи или метаданных осталась за пределами проверки.',
              'partial':'Часть поиска выполнена. Для оценки пробела нужны все ответы источников.',
              'unavailable':'Сервисы не вернули проверяемую выдачу. Наличие публикаций неизвестно.',
              'registry_only':'Найдены публикации по номеру протокола. Роль данного препарата в них требует подтверждения.',
              'unresolved_identity':'В реестре требуется установить однозначное название препарата или схемы.'}[status]
    out.update(status=status,provider=provider,papers=display,search=search,text=text,
               protocol_papers=protocol_only,reported_observations=protocol.reported_observations(protocol_only),
               review='Дата среза '+search['cutoff']+'. Учтены даты публикации и индексации. Просмотрены библиографические записи и аннотации. '
                      +'Ссылки на протокол могут дополнительно указывать раздел открытого полного текста или тезисов. '
                      +'Историческая версия полного текста требует отдельной проверки.')
    return out

def batch(entries,cutoff=None,*,grouped=True):
    """Search one candidate or a shared portfolio group, using the query mode and cutoff."""
    entries=list(entries)
    today=datetime.now(timezone.utc).date().isoformat()
    if isinstance(cutoff,datetime):
        cutoff=cutoff.date()
    if isinstance(cutoff,date):
        cutoff=cutoff.isoformat()
    try:
        end=min(ql._day(cutoff),today) if cutoff not in (None,'') else today
    except ValueError:
        end=None
    out={e['key']:_empty('invalid',end) for e in entries}
    if not end or not entries or len(entries)>12:
        return out
    modes={((e.get('scope') or {}).get('query') or {}).get('mode','full') for e in entries}
    if len(modes)!=1 or not modes<=set(_SEARCH_BUDGET_MODE):
        return out
    requested_mode=modes.pop()
    mode=_SEARCH_BUDGET_MODE[requested_mode]
    lim=_LIMITS[mode]
    specs={}
    for e in entries:
        try:
            specs[e['key']]=_prepare(e,lim)
        except (ValueError,TypeError):
            continue
    if not specs:
        return out
    if mode=='full':
        import decision_lit_depth
        out.update(decision_lit_depth.run(specs,end,grouped))
        return out
    plan=_plan(specs,lim)
    budget=_Budget(mode)
    search=dict(schema='dossier-literature/1',mode=mode,requested_mode=requested_mode,effective_mode=mode,
                scope='batch' if grouped else 'candidate',cutoff=end,stages=[],errors=[],
                registry_terms=plan['ncts'],product_terms=plan['names'],condition_terms=plan['terms'],
                limits=dict(max_requests=lim['max_requests'],max_records=2*lim['per_stage'],deadline_s=lim['deadline_s'],
                            ncts_per_candidate=lim['ncts'],ncts_per_group=lim['group_ncts'],display=lim['show']),
                complete=True,truncated=False,shared_candidates=len(specs))
    records={}
    providers=['PubMed','Europe PMC']
    stages=[('registry','identifiers',plan),('product_condition','names_and_population',plan)]
    for stage,strategy,stage_plan in stages:
        fields=stage_plan['ncts'] if stage=='registry' else stage_plan['names']
        log=dict(stage=stage,strategy=strategy,provider=None,status='not_applicable',screened=0,
                 total_hits=None,limit=lim['per_stage'],attempts=[])
        search['stages'].append(log)
        if not fields:
            continue
        max_read=min(lim['per_stage'],search['limits']['max_records']-sum(s['screened'] for s in search['stages']))
        order=providers.copy()
        for provider in order:
            remaining=lim['max_requests']-budget.requests
            if remaining<=0 or monotonic()>=budget.until:
                log.update(status='budget')
                search['errors'].append(dict(stage=stage,provider=provider,reason='budget'))
                break
            # One request remains: Europe PMC returns the complete metadata in that call.
            if remaining==1 and provider=='PubMed':
                if 'Europe PMC' in log['attempts']:
                    log.update(status='budget')
                    search['errors'].append(dict(stage=stage,provider=provider,reason='budget'))
                continue
            actual_plan=stage_plan
            limit=max_read
            if provider=='Europe PMC':
                limit=min(limit,14)
                actual_plan=dict(stage_plan,terms=stage_plan['terms'][:3],title_only=True)
            log.update(limit=limit,provider=provider,query=_query(provider,stage,actual_plan,end))
            log['attempts'].append(provider)
            try:
                rows,hits,requested=_read(budget,provider,stage,actual_plan,end,limit)
            except ql._ERRORS as exc:
                reason='budget' if isinstance(exc,_BudgetExhausted) or monotonic()>=budget.until else dp._failure_reason(exc)
                log.update(status='budget' if reason=='budget' else 'unavailable')
                search['errors'].append(dict(stage=stage,provider=provider,reason=reason))
                continue
            for row in rows:
                pmid=row['pmid']
                if pmid not in records or row.get('registry') and not records[pmid].get('registry'):
                    records[pmid]=row
            missing=max(0,requested-len(rows))
            if missing:
                search['errors'].append(dict(stage=stage,provider=provider,reason='missing_records',count=missing))
            log.update(status='partial' if missing else 'ok' if rows else 'empty',screened=len(rows),
                       total_hits=hits,missing=missing,truncated=hits>len(rows))
            search['truncated']|=hits>len(rows)
            providers=[provider,*[p for p in providers if p!=provider]]
            break
        if log['status'] not in ('ok','empty'):
            search['complete']=False
    # For long registry descriptions and cell products, exact NCT links may occur only
    # inside an open article or a conference abstract. Share the remaining group allowance.
    existing={n for r in records.values() for n in list(r.get('registry') or [])+dp._NCT.findall(r.get('abstract','')+' '+r.get('title',''))}
    missing_groups=[s['ncts'] for s in specs.values() if not s['names'] or s['kind']=='cell']
    wanted=[n for n in _round_robin(missing_groups,lim['group_ncts']) if n not in existing]
    supplements=protocol.curated({n for s in specs.values() for n in s['all_ncts']},end)
    search['curated_protocol_sources']=len(supplements)
    supplemental_ids=[]
    if wanted:
        left=search['limits']['max_records']-sum(s['screened'] for s in search['stages'])
        limit=min(left,2)
        log=dict(stage='protocol_fulltext',strategy='exact_nct_in_body',provider='PMC',status='budget',screened=0,
                 total_hits=None,limit=limit,attempts=[],query=protocol.term(wanted))
        search['stages'].append(log)
        if limit>0 and budget.requests+2<=lim['max_requests'] and monotonic()<budget.until:
            log['attempts'].append('PMC')
            try:
                extras,hits,supplemental_ids,missing=protocol.fetch(budget,wanted,end,limit)
                supplements.extend(extras)
                count=len(supplemental_ids)
                log.update(status='partial' if missing else 'ok' if count else 'empty',screened=count,total_hits=hits,
                           missing=missing,truncated=hits>count,protocol_links=len(extras))
                search['truncated']|=hits>count
                if missing:
                    search['errors'].append(dict(stage='protocol_fulltext',provider='PMC',reason='missing_records',count=missing))
            except ql._ERRORS as exc:
                log['status']='budget' if isinstance(exc,_BudgetExhausted) or monotonic()>=budget.until else 'unavailable'
                search['errors'].append(dict(stage='protocol_fulltext',provider='PMC',reason=dp._failure_reason(exc) if log['status']=='unavailable' else 'budget'))
        else:
            search['errors'].append(dict(stage='protocol_fulltext',provider='PMC',reason='budget'))
        if log['status'] not in ('ok','empty'):
            search['complete']=False
    search.update(requests=budget.requests,screened=len(set(records)|set(supplemental_ids)),candidate_screened=len(records),
                  protocol_fulltexts_screened=len(supplemental_ids),elapsed_ms=round((monotonic()-budget.started)*1000))
    for key,spec in specs.items():
        out[key]=_attach(spec,records,search,lim['show'],supplements)
    return out

def deepen(papers,scope,clinical,*,gap):
    """Continue a candidate's public evidence search for an identified gap."""
    import decision_lit_depth
    return decision_lit_depth.deepen(papers,scope,clinical,gap)

def continue_candidate(scope,previous_search,cursor=None,*,max_pages=3):
    """Continue serializable PubMed, Europe PMC or PMC checkpoints for one dossier."""
    import decision_lit_depth
    return decision_lit_depth.continue_candidate(scope,previous_search,cursor,max_pages=max_pages)
