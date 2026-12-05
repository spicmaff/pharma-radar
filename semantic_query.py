"""Lossless semantic query compiler with a conservative, executable scope contract.

Qwen/E5 propose interpretations; only typed source spans and controlled concepts
enter search. Unimplemented hard constraints stop admission. Embeddings never
establish identity, an outcome, country coverage or clinical benefit.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo
import calendar, hashlib, json, os, re, threading
import semantic_lexicon as lex
import semantic_composition as composition
import semantic_dates as dates

SCHEMA='semantic-query/1'
VERSION='semantic-compiler/1.2'
LOCK=threading.RLock()
COUNTRIES={
'US':r'США|Соединенн\w*\s+Штат\w*|United States(?: of America)?|USA|U\.S\.A?\.?|FDA',
'JP':r'Япони\w*|Japan(?:ese)?|PMDA',
'CN':r'Кита[йяею]\w*|КНР|China|Chinese|NMPA',
'RU':r'Росси\w*|РФ|Russia(?:n Federation)?',
'EU':r'Евросоюз\w*|Европ\w*|ЕС|EU|Europe(?:an Union)?|EMA',
'GB':r'Великобритани\w*|United Kingdom|UK|Britain',
'DE':r'Германи\w*|Germany|German',
'FR':r'Франци\w*|France|French',
'CA':r'Канад\w*|Canada|Canadian',
'AU':r'Австрали\w*|Australia',
'IN':r'Инди[яию]\w*|India',
'KR':r'Южн\w*\s+Коре\w*|South Korea|Republic of Korea',
'CH':r'Швейцари\w*|Switzerland',
'IL':r'Израил\w*|Israel',
'BR':r'Бразили\w*|Brazil',
'IT':r'Итали\w*|Italy|Italian',
'ES':r'Испани\w*|Spain|Spanish',
}
NEG=r'(?:без|кроме|исключая|исключи\w*|вне|за\s+пределами|outside(?:\s+of)?|excluding|except|without|no|not|не)'
DATE=dates.DATE
PUBLIC_KIND={'disease':'conditions','product':'products','mechanism':'mechanisms',
             'pharmacological_class':'classes','target':'targets','modality':'modalities','trial':'identifiers'}
def _hash(v):
    return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def _source(q,start,end):
    return dict(start=start,end=end,text=q[start:end])
def _polarity(q,start,kind=None):
    before=q[max(0,start-70):start]
    clause=re.split(r'[.;!?]',before)[-1]
    # Negation can govern a comma/and list, but stops at a fresh inclusion.
    # Calendar comparisons are not entity exclusions.  Their full literal
    # span is validated by the cutoff/window parser, including invalid dates.
    neg=[m for m in re.finditer(r'\b'+NEG+r'\b',clause,re.I)
         if not (m.group().casefold()=='не' and re.match(r'\s+позднее\b',clause[m.end():],re.I))]
    if not neg:return 'include'
    suffix=clause[neg[-1].end():]
    # A new scope preposition closes the previous exclusion. For example,
    # 'excluding statins in USA' excludes the class, not the country. Generic
    # 'exclude trials in USA' still excludes the location of those trials.
    def structural(text):
        value=re.sub(r'\b(?:исследован\w*|испытан\w*|клинич\w*|стран\w*|trial\w*|stud(?:y|ies)|clinical|countr(?:y|ies)|site\w*|проводим\w*|performed|conducted|и|and|or|или|the)\b','',text,flags=re.I)
        return value.strip(' ,:;–—-')
    fresh=list(re.finditer(r'\b(?:в|во|при|для|среди|in|for|from|among)\b',suffix,re.I))
    if fresh and structural(suffix[:fresh[-1].start()]):return 'include'
    if kind=='phase' and structural(suffix):return 'include'
    if re.search(r'\b(?:но|однако|but|including|включая|только)\b',suffix,re.I):return 'include'
    return 'exclude' if len(suffix.split())<=6 else 'include'
def _word_pattern(word):
    value=word.casefold().replace('ё','е')
    if value in ('рак','рака','раке','раку'):return r'рак(?:а|у|ом|е)?'
    if not re.fullmatch(r'[а-яё]{4,}',word,re.I):return re.escape(word)
    if value.startswith('болезн'):return r'болезн(?:ь|и|ью|ям|ях|ей)'
    if value.endswith(('ный','ная','ное','ные','ной','ного','ному','ную','ных','ными','ном','ным')):
        root=re.sub(r'(?:ными|ного|ному|ный|ная|ное|ные|ной|ную|ных|ном|ным)$','',value)
        return re.escape(root)+r'(?:ный|ная|ное|ные|ной|ного|ному|ную|ных|ном|ным|ними|ными)'
    if value.endswith(('кий','кая','кое','кие','кой','кого','кому','кую','ких','ком','кими')):
        root=re.sub(r'(?:кими|кого|кому|кий|кая|кое|кие|кой|кую|ких|ком)$','',value)
        return re.escape(root)+r'(?:кий|кая|кое|кие|кой|кого|кому|кую|ких|ком|ким|кими)'
    if value.endswith('ия'):return re.escape(value[:-2])+r'и(?:я|и|ю|ей|ям|ях|ями)'
    if value.endswith('а'):return re.escape(value[:-1])+r'(?:а|ы|е|у|ой|ою|ам|ах)'
    if value.endswith('я'):return re.escape(value[:-1])+r'(?:я|и|е|ю|ей|ям|ях)'
    if value[-1] in 'бвгджзклмнпрстфхцчшщ':
        return re.escape(value)+r'(?:а|у|ом|е|ы|ов|ам|ах)?'
    return re.escape(value)
def _pattern(alias):
    words=re.split(r'[\s‐‑–—-]+',alias.strip())
    return r'(?<!\w)'+r'[\s‐‑–—-]+'.join(_word_pattern(w) for w in words)+r'(?!\w)'
@lru_cache(maxsize=1)
def _patterns():
    out=[]
    for row in lex.catalog():
        for alias in row['aliases']:
            # Abbreviations are case-sensitive; "all candidates" is not ALL.
            flags=0 if alias.isupper() and len(alias)<=4 else re.I
            out.append((re.compile(_pattern(alias),flags),row))
    return out
def _entities(q):
    hits=[]
    for pattern,row in _patterns():
        for m in pattern.finditer(q.replace('ё','е').replace('Ё','Е')):
            hits.append(dict(kind=row['kind'],canonical=row['label'],term=m.group(),
                ids=row['ontology_ids'],source=_source(q,*m.span()),polarity=_polarity(q,m.start(),row['kind']),
                concept_id=row['id'],mapping_basis=lex.alias_mapping_basis(row,m.group())))
    for item in lex.ontology_mentions(q):
        a=item.pop('start');b=item.pop('end')
        if any(v['kind']==item['kind'] and v['source']['start']<=a and v['source']['end']>=b for v in hits):continue
        hits.append(dict(item,source=_source(q,a,b),polarity=_polarity(q,a,item['kind'])))
    # More-specific phrase wins within the same semantic domain.
    chosen=[]
    for hit in sorted(hits,key=lambda v:(-(v['source']['end']-v['source']['start']),lex.normalize(v['canonical'])!=lex.normalize(v['term']))):
        a,b=hit['source']['start'],hit['source']['end']
        if any(v['kind']==hit['kind'] and max(a,v['source']['start'])<min(b,v['source']['end']) for v in chosen):continue
        chosen.append(hit)
    chosen=[v for v in chosen if not (v['kind']=='modality' and any(d['kind']=='disease' and d['source']['start']<=v['source']['start'] and d['source']['end']>=v['source']['end'] for d in chosen))]
    for alias,spec in lex.CONTEXTUAL_PRODUCT_ALIASES.items():
        for m in re.finditer(_pattern(alias),q,re.I):
            anchors=[e for e in chosen if e['kind']=='product' and e['canonical']==spec['canonical']]
            for anchor in anchors:
                a,b=anchor['source']['start'],anchor['source']['end']
                gap=q[m.end():a] if m.end()<=a else q[b:m.start()] if b<=m.start() else None
                if gap is not None and re.fullmatch(r'\s*(?:/|\()\s*',gap):
                    chosen.append(dict(kind='product',canonical=spec['canonical'],term=m.group(),ids=list(anchor['ids']),
                        source=_source(q,*m.span()),polarity=_polarity(q,m.start(),'product'),concept_id=anchor['concept_id'],
                        mapping_basis='explicit_query_alias_relation_not_identity'))
                    break
    for m in re.finditer(r'\bNCT\d{8}\b',q,re.I):
        chosen.append(dict(kind='trial',canonical=m.group().upper(),term=m.group(),ids=[m.group().upper()],
                           source=_source(q,*m.span()),polarity=_polarity(q,m.start()),mapping_basis='identifier_syntax'))
    for m in re.finditer(r'(?<!\w)(?:CD19(?:[/+]\s*CD22)?|CD22|CD20|CD38|BCMA|DLL3|CETP|HER2|EGFR|TROP2|TROP-2|KRAS\s+G12C)(?!\w)',q,re.I):
        if any(v['kind'] in ('mechanism','product') and v['source']['start']<=m.start() and m.end()<=v['source']['end'] for v in chosen):continue
        chosen.append(dict(kind='target',canonical=m.group().upper().replace(' ',''),
                           term=m.group(),ids=[],source=_source(q,*m.span()),polarity=_polarity(q,m.start()),
                           mapping_basis='explicit_target_not_product_identity'))
    return sorted(chosen,key=lambda v:(v['source']['start'],v['kind']))
def _span_patterns(q,patterns):
    found=[]
    for pattern in patterns:
        found.extend(m.span() for m in re.finditer(pattern,q,re.I))
    return found
def _window(q,today):
    """Bounded event windows, separate from a removed knowledge cutoff.

    An upper-only inclusive bound means available history, not an invented
    rolling 30-day window. English before/after retain their strict meaning.
    Unqualified ages and decision horizons are not relative search windows.
    """
    lower=q.casefold().replace('ё','е')
    matches=dates.day_mentions(q)
    temporal=[]
    for m in matches:temporal.append(m.span())
    if len(matches)>2:raise ValueError('Укажите не более двух границ одного периода.')
    if len(matches)==2:
        between=q[matches[0].end():matches[1].start()]
        if not re.fullmatch(r'\s*(?:по|до|to|through|until|and|и|[–—-])\s*',between,re.I):
            raise ValueError('Несколько дат не задают одного явного окна событий.')
        start,end=[dates.parse_day(v.group()) for v in matches]
    elif len(matches)==1:
        d=dates.parse_day(matches[0].group());prefix=lower[:matches[0].start()]
        if re.search(r'\b(?:не\s+позднее|до|по|until|through|before)\s*$',prefix):
            end=d-timedelta(days=1) if re.search(r'\bbefore\s*$',prefix) else d
            start=date(1900,1,1)
        elif re.search(r'\b(?:с|from|since|после|after)\s*$',prefix):
            start=d+timedelta(days=1) if re.search(r'\b(?:после|after)\s*$',prefix) else d
            end=today
        elif re.search(r'\b(?:в|на|on)\s*$',prefix):start=end=d
        else:raise ValueError('Для единственной даты укажите отношение к окну: с, до или на дату.')
    else:
        start=today-timedelta(days=29);end=today
        years=re.search(r'\b(?:за|в|с|in|during|from)\s+((?:19|20)\d{2})\s*(?:[–—-]|по|до|to|through)\s*((?:19|20)\d{2})\b',lower)
        year=re.search(r'\b(?:за|в|in|during|for)\s+((?:19|20)\d{2})(?:\s+год\w*|\b)',lower)
        mo=re.search(r'\b('+dates.MONTH+r')\s+('+dates.YEAR+r')\b',lower)
        quarter=re.search(r'\b([1-4]|iv|iii|ii|i)\s*(?:квартал\w*|quarter)\s+((?:19|20)\d{2})\b|\bq([1-4])\s+((?:19|20)\d{2})\b',lower)
        if years:start=date(int(years[1]),1,1);end=date(int(years[2]),12,31);temporal.append(years.span())
        elif quarter:
            num=quarter[1] or quarter[3];qn=int(num) if num.isdigit() else {'i':1,'ii':2,'iii':3,'iv':4}[num]
            y=int(quarter[2] or quarter[4]);start=date(y,3*qn-2,1);end=date(y,3*qn,calendar.monthrange(y,3*qn)[1]);temporal.append(quarter.span())
        elif mo:
            n=dates.MONTH_NUMBER[mo[1]]
            y=int(mo[2]);start=date(y,n,1);end=date(y,n,calendar.monthrange(y,n)[1]);temporal.append(mo.span())
        elif year:start=date(int(year[1]),1,1);end=date(int(year[1]),12,31);temporal.append(year.span())
        elif re.search(r'прошл\w*\s+месяц|previous calendar month',lower):
            end=today.replace(day=1)-timedelta(days=1);start=end.replace(day=1)
        elif re.search(r'прошл\w*\s+год|previous calendar year',lower):
            start=date(today.year-1,1,1);end=date(today.year-1,12,31)
        else:
            n=re.search(r'\b(?:за\s+|(?:последн\w*|прошл\w*|last|past|previous)\s+)(\d{1,4})\s*(дн\w*|день|сут\w*|недел\w*|месяц\w*|год\w*|лет|days?|weeks?|months?|years?)\b',lower)
            if n:
                unit=n[2];mult=1 if re.match(r'дн|день|сут|day',unit) else 7 if re.match(r'недел|week',unit) else 30 if re.match(r'месяц|month',unit) else 365
                count=int(n[1]);start=today-timedelta(days=count*mult-1);temporal.append(n.span())
            elif re.search(r'последн\w*\s+недел|last week|past week',lower):start=today-timedelta(days=6)
            elif re.search(r'последн\w*\s+год|last year|past year',lower):start=today-timedelta(days=364)
            elif re.search(r'последн\w*\s+квартал|last quarter',lower):start=today-timedelta(days=89)
    if start>end:raise ValueError('Начало периода позже окончания.')
    if start>today or end>today:raise ValueError('Будущий период нельзя подменять уже наблюдавшимися событиями.')
    temporal+=_span_patterns(q,[r'(?:за\s+)?(?:последн\w*|прошл\w*)\s+(?:\d+\s+)?(?:дн\w*|недел\w*|месяц\w*|год\w*|лет|квартал\w*)',r'(?:last|past|previous)\s+(?:\d+\s+)?(?:days?|weeks?|months?|years?|quarter)'])
    return start.isoformat(),end.isoformat(),temporal
def _phases(q):
    results=[];spans=[]
    token=r'(?:iv|iii|ii|i|[0-4]|перв\w*|втор\w*|трет\w*|четверт\w*)'
    seq=token+r'(?:\s*(?:[/,—–-]|и(?:ли)?|and|or)\s*'+token+r')*'
    for m in re.finditer(r'\b(?:(?:early|ранн\w*)\s+)?(?:фаз\w*|phases?)\s+(?:early\s+)?('+seq+r')\b|\b('+seq+r')\s+(?:фаз\w*|phases?)\b',q,re.I):
        expr=m[1] or m[2];parts=re.findall(token,expr,re.I);values=[]
        for part in parts:
            p=part.casefold()
            n={'i':1,'ii':2,'iii':3,'iv':4}.get(p)
            if n is None:n=int(p) if p.isdigit() else 1 if p.startswith('перв') else 2 if p.startswith('втор') else 3 if p.startswith('трет') else 4
            values.append('EARLY_PHASE1' if n==0 else 'PHASE'+str(n))
        if re.search(r'[–—-]',expr) and len(values)==2 and all(v.startswith('PHASE') for v in values):
            values=['PHASE'+str(i) for i in range(int(values[0][-1]),int(values[1][-1])+1)]
        if re.search(r'early\s+phase|phase\s+early|ранняя\s+фаза|ранней\s+фазы',q[max(0,m.start()-8):m.end()],re.I) and values==['PHASE1']:values=['EARLY_PHASE1']
        only = len(values)==1 and (re.search(r'\b(?:only|только)\s*$',q[:m.start()],re.I) or
                                    re.match(r'\s+(?:only|исключительно)\b',q[m.end():],re.I))
        results.append((values,_source(q,*m.span()),_polarity(q,m.start(),'phase'),'combined' if '/' in expr or only else 'any'))
        spans.append(m.span())
    for m in re.finditer(r'\b(?:ранн\w*\s+фаз\w*|early phases?)\b',q,re.I):
        if not any(max(a,m.start())<min(b,m.end()) for a,b in spans):results.append((['PHASE1','PHASE2'],_source(q,*m.span()),_polarity(q,m.start(),'phase'),'any'))
    return results
def _country_constraints(q):
    out=[]
    for code,pattern in COUNTRIES.items():
        for m in re.finditer(r'(?<!\w)(?:'+pattern+r')(?!\w)',q,re.I):
            prefix=re.split(r'[.;!?]',q[:m.start()])[-1]
            market=list(re.finditer(r'коммерч\w*|экономич\w*|потенциал\w*|производств\w*|патент\w*|лицензир\w*|локализац\w*|рын(?:ок|к\w*)|commercial|manufactur\w*|market|launch|для\s*$',prefix,re.I))
            search=list(re.finditer(r'найд\w*|поиск\w*|исследован\w*|реестр\w*|trial\w*|registr\w*|данн\w*|площад\w*|study|clinical',prefix,re.I))
            suffix=q[m.end():m.end()+45]
            follows_market=bool(re.match(r'\s+(?:рын(?:ок|к\w*)|market|commercial|локализац\w*|производств\w*)',suffix,re.I))
            role='market_country' if follows_market or (market and (not search or market[-1].start()>search[-1].start())) else 'country'
            outside=re.search(r'\b(?:вне|за\s+пределами|outside(?:\s+of)?)\s*$',q[:m.start()],re.I)
            start=outside.start() if outside else m.start()
            out.append((role,code,_source(q,start,m.end()),_polarity(q,m.start(),role)))
    return out
def validate(contract):
    errors=[]
    from jsonschema import Draft202012Validator
    legacy=(contract.get('provenance') or {}).get('compiler')=='semantic-compiler/1.0' if isinstance(contract,dict) else False
    schema=json.loads((Path(__file__).parent/('schemas/semantic-query-v1-legacy.json' if legacy else 'schemas/semantic-query-v1.json')).read_text())
    errors.extend('schema:'+('/'.join(map(str,e.absolute_path)) or '$')+':'+e.message for e in Draft202012Validator(schema).iter_errors(contract))
    if not isinstance(contract,dict) or contract.get('schema')!=SCHEMA:return dict(valid=False,errors=['schema'])
    if errors:return dict(valid=False,errors=sorted(set(errors)))
    if contract.get('status') not in ('admitted','needs_clarification','unsupported'):errors.append('status')
    q=contract.get('question')
    if not isinstance(q,str):return dict(valid=False,errors=['question'])
    seen=set()
    for c in contract.get('constraints',[]):
        if c.get('id') in seen:errors.append('duplicate_constraint')
        seen.add(c.get('id'))
        s=c.get('source') or {}
        if type(s.get('start')) is not int or type(s.get('end')) is not int or not 0<=s.get('start',-1)<=s.get('end',-1)<=len(q) or q[s['start']:s['end']]!=s.get('text'):errors.append('source_span')
        if c.get('polarity') not in ('include','exclude'):errors.append('polarity')
        if c.get('enforcement') not in ('native','post_filter','requires_review'):errors.append('enforcement')
    for collection in (contract.get('retrieval',{}).get('clinical_qualifiers',[]),contract.get('retrieval',{}).get('compound_exclusions',[]),contract.get('analysis',{}).get('obligations',[]),contract.get('analysis',{}).get('asset_roles',[])):
        for value in collection:
            s=value['source'];original=value['source_question']
            if not 0<=s['start']<=s['end']<=len(original) or original[s['start']:s['end']]!=s['text']:errors.append('typed_source_span')
    origins={v['value'] for v in contract.get('retrieval',{}).get('clinical_qualifiers',[]) if v['kind']=='cell_origin' and v['polarity']=='include'}
    if origins and origins!={contract['retrieval'].get('cell_origin')}:errors.append('cell_origin_projection')
    if contract.get('status')=='admitted' and (contract.get('unresolved') or any(c['enforcement']=='requires_review' for c in contract.get('constraints',[]))):errors.append('unresolved_admission')
    if contract.get('interpretation_hash')!=_hash({k:v for k,v in contract.items() if k not in ('interpretation_hash','model_usage','delivery')}):errors.append('hash')
    return dict(valid=not errors,errors=sorted(set(errors)))

def _retain_analytical_subject(q,entities,composed):
    """Bind one explicit analytical product object to the same trial/dossier.

    This is a query-scope relation, never a product alias or ownership claim.
    Comparators, prior therapy and explicit background stay analytical context.
    Unrepresented multiple or unbound subjects stop rather than broaden search.
    """
    roles=composed['analysis']['asset_roles']
    if any(r['role'] in ('primary','identity_subject') for r in roles):return False
    represented={(r['source']['start'],r['source']['end']) for r in roles
                 if r['role'] in ('prior_therapy','comparator','regimen_component')}
    context=re.compile(r'\b(?:сравн\w*|сопостав\w*|compare|comparison|versus|предшеств\w*|prior|previous|preceding|после|after|историческ\w*|historical|background)\b|\b(?:для|в\s+качестве)\s+контекст\w*\b|\b(?:as|for)\s+(?:(?:a|the)\s+)?(?:context|comparator)\b',re.I)
    object_cue=re.compile(r'\b(?:исследован\w*|испытан\w*|программ\w*|досье|разработк\w*|безопасност\w*|эффективност\w*|результат\w*|trials?|stud(?:y|ies)|program(?:me)?|dossier|safety|efficacy|results?)\s+(?:(?:препарат\w*|молекул\w*|of|for|with)\s+)?$',re.I)
    candidates=[]
    for entity in entities:
        if entity['kind']!='product':continue
        s=entity['source'];a,b=s['start'],s['end']
        if not any(lo<=a and b<=hi for lo,hi in composed['analysis_only_spans']):continue
        if (a,b) in represented:continue
        sentence_start=max(q.rfind(mark,0,a) for mark in '.;!?')+1
        tail=re.search(r'[.;!?]',q[b:]);sentence_end=b+tail.start() if tail else len(q)
        clause=q[sentence_start:sentence_end]
        if context.search(clause):continue
        if entity['polarity']=='exclude':
            composed['unresolved'].append(dict(text=s['text'],reason='analytical_product_exclusion_requires_binding',source=deepcopy(s)))
            continue
        candidates.append((entity,bool(object_cue.search(q[sentence_start:a]))))
    if not any(cue for _,cue in candidates):return False
    unique={entity['canonical'] for entity,_ in candidates}
    trials={e['canonical'] for e in entities if e['kind']=='trial' and e['polarity']=='include'}
    first=q[:next((m.start() for m in re.finditer(r'[.!?](?=\s|$)',q)),len(q))]
    anchor=len(trials)==1 or (not trials and bool(re.search(r'\b(?:досье|dossier)\b',first,re.I)))
    if len(unique)!=1 or not anchor:
        reason='multiple_analytical_product_subjects_require_binding' if len(unique)!=1 else 'analytical_product_subject_requires_trial_or_dossier_binding'
        for entity,_ in candidates:
            s=entity['source'];composed['unresolved'].append(dict(text=s['text'],reason=reason,source=deepcopy(s)))
        return False
    selector=list(composed['selector_text'])
    for entity,_ in candidates:
        s=entity['source'];a,b=s['start'],s['end']
        roles.append(dict(canonical=entity['canonical'],role='primary',source=deepcopy(s),source_question=q))
        selector[a:b]=q[a:b]
        spans=[]
        for lo,hi in composed['analysis_only_spans']:
            if hi<=a or b<=lo:spans.append((lo,hi));continue
            if lo<a:spans.append((lo,a))
            if b<hi:spans.append((b,hi))
        composed['analysis_only_spans']=spans
    composed['selector_text']=''.join(selector)
    return True

def compile_query(question,today=None,previous=None,use_model=False,as_of_explicit=False):
    if not isinstance(question,str) or not 1<=len(question.strip())<=3000:raise ValueError('Введите от 1 до 3000 символов.')
    q=question;day=date.fromisoformat(today) if isinstance(today,str) else today or datetime.now(ZoneInfo('Europe/Moscow')).date()
    if isinstance(day,datetime):day=day.date()
    previous=(previous or {}).get('semantic_query',previous or {})
    if today is None and previous.get('as_of'):day=date.fromisoformat(previous['as_of'])
    all_entities=_entities(q)
    all_entities+=composition.literal_products(q,all_entities)
    all_entities,abbreviation_issues,abbreviation_spans=composition.disambiguate_abbreviations(q,all_entities)
    for e in all_entities:e['polarity']=_polarity(q,e['source']['start'],e['kind'])
    country_constraints=_country_constraints(q)
    protected_spans=[(s['start'],s['end']) for _,_,s,_ in country_constraints]
    protected_spans += [(s['start'],s['end']) for _,s,_,_ in _phases(q)]
    composed=composition.compose(q,all_entities,day,explicit_as_of=as_of_explicit,
                                 protected_spans=protected_spans)
    analytical_subject_retained=_retain_analytical_subject(q,all_entities,composed)
    # A source-aligned positive/negative cohort biomarker is not a mechanism
    # requirement for every candidate in that cohort. Retain the full typed
    # biomarker predicate, and remove only the nested bare target mention.
    # Independent target/mechanism mentions keep their own source spans.
    biomarkers=[v for v in composed['clinical_qualifiers'] if v['kind']=='biomarker'
                and v['value'].endswith(('_positive','_negative'))]
    def nested_biomarker_target(entity):
        s=entity['source']
        return entity['kind']=='target' and any(
            v['source']['start']<=s['start'] and s['end']<=v['source']['end'] for v in biomarkers)
    biomarker_targets=[e for e in all_entities if nested_biomarker_target(e)]
    all_entities=[e for e in all_entities if not nested_biomarker_target(e)]
    for v in biomarkers:
        s=v['source']
        if any(e['kind']=='mechanism' and max(e['source']['start'],s['start'])<min(e['source']['end'],s['end'])
               for e in all_entities):
            composed['unresolved'].append(dict(text=s['text'],reason='overlapping_biomarker_and_targeting_requires_clarification',source=deepcopy(s)))
    composed['unresolved'].extend(abbreviation_issues)
    composed['covered_spans'].extend(abbreviation_spans)
    if composed['cutoff'] is not None:day=composed['cutoff']
    selector=composed['selector_text']
    primary_products,product_logic=composition.role_products(composed,all_entities)
    entities=[e for e in all_entities if (not composition._overlap((e['source']['start'],e['source']['end']),composed['analysis_only_spans']) or (e['kind']=='modality' and any(re.match(r'Собер\w*\s+досье',q[a:b],re.I) and a<=e['source']['start']<b for a,b in composed['analysis_only_spans']))) and (e['kind']!='product' or e['polarity']=='exclude' or e['canonical'] in primary_products)]
    entities=[e for e in entities if not (e['kind']=='modality' and any(v['source']['start']<=e['source']['start']<v['source']['end'] for v in composed['compound_exclusions']))]
    constraints=[];unresolved=list(composed['unresolved']);warnings=[];clarify=[];inherited=[]
    if biomarker_targets:warnings.append('cohort_biomarker_retained_without_imputed_drug_target')
    if analytical_subject_retained:warnings.append('explicit_analytical_product_bound_to_trial_or_dossier_scope')
    def add(kind,value,source,polarity='include',enforcement='post_filter',**extra):
        c=dict(id='c'+str(len(constraints)+1),kind=kind,value=value,source=source,polarity=polarity,enforcement=enforcement,**extra)
        constraints.append(c);return c
    for e in entities:add(e['kind'],e['canonical'],e['source'],e['polarity'],ontology_ids=e['ids'])
    named_trials=composition.named_trials(q)
    for literal in named_trials:
        add('research_focus','trial_acronym:'+literal['text'],literal,enforcement='post_filter')
    # A dose adjacent to a named study's product is a selection requirement,
    # not a regimen inferred from a request for a calculation.
    if len(named_trials)==1 and len(primary_products)==1:
        for m in re.finditer(r'(?<!\w)(\d+(?:[.,]\d+)?)\s*(mg|мг|mcg|мкг|g|г)\s*(?=[:;])',q,re.I):
            if not any(e['kind']=='product' and e['canonical']==primary_products[0] and
                       not q[e['source']['end']:m.start()].strip() and e['source']['end']<=m.start()
                       for e in entities):continue
            unit={'мг':'mg','мкг':'mcg','г':'g'}.get(m[2].lower(),m[2].lower())
            dose=m[1].replace(',','.')+' '+unit
            add('research_focus','own_trial_dose:'+dose,_source(q,*m.span()),enforcement='post_filter')
    if len({v['text'] for v in named_trials})>4 or (len({v['text'] for v in named_trials})>1 and composed['analysis']['intent']!='comparison'):
        unresolved.append(dict(text=', '.join(v['text'] for v in named_trials),reason='multiple_named_trials_need_separate_registry_bindings',source=_source(q,0,len(q))))

    try:start,end,temporal=_window(selector,day)
    except ValueError as exc:
        start=end=day.isoformat();temporal=[];unresolved.append(dict(text=q,reason=str(exc),source=_source(q,0,len(q))))
    if temporal:
        for a,b in temporal:add('period',dict(start=start,end=end),_source(q,a,b),enforcement='native')
    elif composed['cutoff'] is not None:
        start='1900-01-01';end=day.isoformat();warnings.append('knowledge_cutoff_is_not_an_event_window')
    elif previous.get('retrieval'):
        start=previous['retrieval']['start'];end=previous['retrieval']['end'];warnings.append('period_inherited_from_parent')
    else:
        if (named_trials or any(e['kind'] in ('product','trial') and e['polarity']=='include' for e in entities)) and not re.search(r'\b(?:нов\w*|последн\w*|recent|latest|last|past)\b',q,re.I):
            start='1900-01-01';warnings.append('named_product_or_protocol_available_history_by_default')
        else:warnings.append('default_rolling_30_days_explicit_in_interpretation')
    for a,b in composed['cutoff_spans']:add('knowledge_cutoff',day.isoformat(),_source(q,a,b),enforcement='native')
    for qualifier in composed['clinical_qualifiers']:
        add('population_or_design',qualifier['kind']+':'+qualifier['value'],qualifier['source'],qualifier['polarity'],'post_filter')
    if composed['regulatory_action']=='initial_approval':
        m=re.search(r'(?:первоначальн\w*|перв\w*|initial|first)\s+(?:(?:FDA|EMA|PMDA|NMPA)\s+)?(?:одобрен\w*|approvals?)',selector,re.I)
        add('regulatory_action','initial_approval',_source(q,*m.span()),enforcement='post_filter')
    for compound in composed['compound_exclusions']:
        add('compound_exclusion',compound['value']+'_except:'+','.join(compound['except_values']),compound['source'],'exclude','post_filter')
    for role,code,s,pol in country_constraints:
        if role=='market_country' or not composition._overlap((s['start'],s['end']),composed['analysis_only_spans']):add(role,code,s,pol,'native' if role=='country' else 'post_filter')
    # Clinical study sites joined explicitly with AND must occur together.
    sites=sorted((c for c in constraints if c['kind']=='country' and c['polarity']=='include'),
                 key=lambda c:c['source']['start'])
    for left,right in zip(sites,sites[1:]):
        between=q[left['source']['end']:right['source']['start']]
        if re.fullmatch(r'\s+(?:and|и)\s+',between,re.I):
            left['match']=right['match']='combined'
    for vals,s,pol,mode in _phases(selector):add('phase',vals,s,pol,'post_filter',match=mode)
    for m in re.finditer(r'\b(?:рандомиз\w*|randomi[sz]ed|плацебо[- ]контрол\w*|placebo[- ]controlled|двойн\w*\s+слеп\w*|double[- ]blind|взросл\w*|adults?|дет(?:и|ей|ям)|педиатр\w*|p[ae]ediatric|беремен\w*|pregnan\w*)\b',q,re.I):
        if not composition._overlap(m.span(),composed['analysis_only_spans']) and not any(v['source']['start']<=m.start() and v['source']['end']>=m.end() for v in composed['clinical_qualifiers']):
            add('population_or_design',m.group(),_source(q,*m.span()),_polarity(q,m.start()),'requires_review')
    for m in re.finditer(r'\b(?:старше|младше|возраст\w*|aged?|age)\s*[<>≤≥]?\s*\d+(?:\s*[–—-]\s*\d+)?(?:\s*(?:лет|год\w*|years?))?|(?<!\w)(?:HER2|ER|PR|HR|PD-L1|EGFR|ALK|BRCA[12]?)(?:\s*[- ]?\s*(?:positive|negative|положительн\w*|отрицательн\w*)\b|\s*[+-](?!\w))|\b(?:цена|стоимость|price|cost|ICER|NPV)\s*[<>≤≥]\s*\d[\d .,]*',q,re.I):
        if not any(v['source']['start']<=m.start() and m.end()<=v['source']['end'] for v in composed['clinical_qualifiers']):
            add('hard_filter',m.group(),_source(q,*m.span()),_polarity(q,m.start()),'requires_review')
    for m in re.finditer(r'причин\w*\s+(?:прекращен\w*|останов\w*)|reasons? for (?:stopping|termination)',q,re.I):
        add('research_focus','termination_reasons',_source(q,*m.span()),enforcement='native')
    events=[]
    reg=bool(re.search(r'регистрац\w*|одобрен\w*|\bapproval\w*|\bFDA\b|\bPMDA\b|\bNMPA\b|\bEMA\b',selector,re.I))
    clinical=bool(re.search(r'клинич\w*|исследован\w*|испытан\w*|фаз\w*|\btrials?\b|\bstud(?:y|ies)\b|\bclinical\b|\bphases?\b',selector,re.I))
    onlyreg=bool(re.search(r'(?:только|only|all initial)\s+(?:первоначальн\w*\s+)?(?:одобрен\w*|регистрац\w*|FDA|approval\w*)',selector,re.I))
    if reg:events.append('regulatory')
    if clinical and not onlyreg:events.insert(0,'clinical')
    if not events:events=(previous.get('retrieval') or {}).get('event_classes') or ['clinical','regulatory']
    for m in re.finditer(r'регистрац\w*|одобрен\w*|approval\w*|клинич\w*|исследован\w*|испытан\w*|trials?|clinical',selector,re.I):
        add('event_class','regulatory' if re.match(r'рег|одобр|approv',m.group(),re.I) else 'clinical',_source(q,*m.span()),enforcement='native')
    date_field='last_update';date_source=None
    result_date=re.search(r'результат\w*\s+(?:впервые\s+)?опубликован\w*|results? posted|results? publication|публикаци\w*\s+результат',selector,re.I)
    first_date=re.search(r'(?:протокол\w*\s+)?впервые\s+зарегистрир\w*|first posted|newly registered',selector,re.I)
    updated_date=re.search(r'(?:запис\w*|протокол\w*|исследован\w*)\s+обновлен\w*|records? updated|last updated',selector,re.I)
    result_required=re.search(r'(?:только|only)\s+(?:исследован\w*|trials?|studies)\s+(?:с|with)\s+(?:опубликован\w*\s+)?результат\w*|(?:только|only)\s+(?:с\s+)?опубликован\w*\s+результат\w*|with\s+(?:posted|published)\s+results',selector,re.I)
    # Positive availability and time of first publication are different filters.
    plain_results=re.search(r'\b(?:with\s+(?:published\s+|posted\s+)?results|с\s+(?:опубликованн\w*\s+)?результатами)\b',selector,re.I)
    if plain_results and not result_required and not re.search(r'\b(?:not|не|только\s+без)\s*$',selector[:plain_results.start()],re.I):
        result_required=plain_results
    if result_date:date_field='result_posted';date_source=result_date
    elif first_date:date_field='first_posted';date_source=first_date
    elif updated_date:date_field='last_update';date_source=updated_date
    elif reg and not clinical:
        date_field='approval_date';date_source=re.search(r'(?:препарат\w*\s+)?одобрен\w*(?:\s+регулятор\w*)?|регистрац\w*|approval\w*|FDA|PMDA|NMPA|EMA',selector,re.I)
    if date_source:add('date_field',date_field,_source(q,*date_source.span()),enforcement='post_filter')
    if result_required:add('availability','published_results',_source(q,*result_required.span()),enforcement='post_filter')
    retrieval=dict(text='',conditions=[],products=[],mechanisms=[],classes=[],targets=[],modalities=[],identifiers=[],
                   countries=[],market_countries=[],phases=[],require_results=bool(result_required),start=start,end=end,event_classes=events,date_field=date_field,exclusions=[],phase_combinations=[],clinical_qualifiers=deepcopy(composed['clinical_qualifiers']),
                   date_field_explicit=bool(date_source),regulatory_action=composed['regulatory_action'],cell_origin=composed['cell_origin'],compound_exclusions=deepcopy(composed['compound_exclusions']),product_logic=product_logic)
    if named_trials:
        retrieval['trial_names']=list(dict.fromkeys(v['text'] for v in named_trials))
    for c in constraints:
        if c['kind'] in ('compound_exclusion','knowledge_cutoff','regulatory_action') or (c['kind']=='population_or_design' and c['enforcement']=='post_filter'):continue
        if c['polarity']=='exclude':
            retrieval['exclusions'].append(dict(kind=c['kind'],value=c['value'],source=c['source']))
            continue
        key=PUBLIC_KIND.get(c['kind']) or {'country':'countries','market_country':'market_countries','phase':'phases'}.get(c['kind'])
        if key:
            values=c['value'] if isinstance(c['value'],list) else [c['value']]
            retrieval[key]=list(dict.fromkeys(retrieval[key]+values))
            if c['kind']=='phase' and c.get('match')=='combined':retrieval['phase_combinations'].append(values)
    if previous.get('retrieval'):
        parent_r=previous['retrieval']
        if not named_trials and parent_r.get('trial_names') and not retrieval['identifiers']:
            retrieval['trial_names']=deepcopy(parent_r['trial_names'])
        # "Compare with ..." adds a side; a fresh dossier has its own subject.
        # Carry the input and the old witness explicitly, without substituting a
        # prior protocol for an unrelated named product.
        add_comparison=bool(re.match(r'\s*(?:сравн\w*|сопостав\w*|compare)\s+(?:с|со|with|to)\s+',q,re.I))
        new_subject=bool(re.match(r'\s*(?:(?:собери\w*|состав\w*|подготов\w*|сделай\w*)\s+(?:нов\w*\s+)?досье\s+(?:на|по)|(?:prepare|create|build)\s+(?:a\s+|the\s+)?(?:new\s+)?dossier\s+(?:on|for))\s+',q,re.I))
        if new_subject and (retrieval['products'] or retrieval['identifiers']):
            if (set(retrieval['products'])!=set(parent_r.get('products',[])) or
                    set(retrieval['identifiers'])!=set(parent_r.get('identifiers',[]))):
                fresh=compile_query(q,today=today,as_of_explicit=as_of_explicit,use_model=use_model)
                fresh['warnings'].append('fresh_dossier_subject_replaces_parent_scope')
                fresh['interpretation_hash']=_hash({k:v for k,v in fresh.items() if k not in ('interpretation_hash','model_usage','delivery')})
                return fresh
        elif add_comparison and retrieval['identifiers'] and parent_r.get('identifiers'):
            retrieval['identifiers']=list(dict.fromkeys(parent_r['identifiers']+retrieval['identifiers']))
            composed['analysis']['intent']='comparison'
            composed['analysis']['obligations'].append(dict(id='o'+str(len(composed['analysis']['obligations'])+1),
                kind='comparative_effect',text=q,source=_source(q,0,len(q)),source_question=q))
    if previous.get('retrieval'):
        # Follow-up edits inherit, never silently widen, omitted semantic fields.
        for key in ('conditions','products','mechanisms','classes','targets','modalities','countries','market_countries','phases','identifiers'):
            if not retrieval[key] and not any(c['kind']==({'countries':'country','market_countries':'market_country','phases':'phase'}.get(key) or next((k for k,v in PUBLIC_KIND.items() if v==key),'')) for c in constraints):
                retrieval[key]=deepcopy(previous['retrieval'].get(key,[]))
        if not any(c['kind']=='phase' for c in constraints):retrieval['phase_combinations']=deepcopy(previous['retrieval'].get('phase_combinations',[]))
        if not date_source:
            retrieval['date_field']=previous['retrieval'].get('date_field','last_update')
            retrieval['date_field_explicit']=previous['retrieval'].get('date_field_explicit',False)
        changed_qualifiers={v['kind'] for v in retrieval['clinical_qualifiers'] if v['polarity']=='include'}
        retrieval['clinical_qualifiers']=[deepcopy(v) for v in previous['retrieval'].get('clinical_qualifiers',[]) if v['kind'] not in changed_qualifiers or v['polarity']=='exclude']+retrieval['clinical_qualifiers']
        retrieval['compound_exclusions']=deepcopy(previous['retrieval'].get('compound_exclusions',[]))+retrieval['compound_exclusions']
        if composed['regulatory_action']=='any':retrieval['regulatory_action']=previous['retrieval'].get('regulatory_action','any')
        if not composed['cell_origin']:retrieval['cell_origin']=previous['retrieval'].get('cell_origin','')
        if not any(e['kind']=='product' for e in entities):retrieval['product_logic']=previous['retrieval'].get('product_logic','all')
        previous_analysis=previous.get('analysis') or {}
        composed['analysis']['obligations']=deepcopy(previous_analysis.get('obligations',[]))+composed['analysis']['obligations']
        for n,v in enumerate(composed['analysis']['obligations'],1):v['id']='o'+str(n)
        if not composed['analysis']['asset_roles']:
            composed['analysis']['asset_roles']=deepcopy(previous_analysis.get('asset_roles',[]))
            if composed['analysis']['intent']!='comparison':
                composed['analysis']['intent']=previous_analysis.get('intent',composed['analysis']['intent'])
        if (previous_analysis.get('source_scope') or {}).get('kind')=='provided_corpus':
            composed['analysis']['source_scope']=deepcopy(previous_analysis['source_scope'])
            unresolved.append(dict(text=q,reason='inherited_explicit_source_corpus_required',source=_source(q,0,len(q))))
        if not result_required:retrieval['require_results']=previous['retrieval'].get('require_results',False)
        changed={c['kind'] for c in constraints if c['polarity']=='include'}
        inherited=deepcopy(previous.get('inherited_constraints',[]))
        for c in previous.get('constraints',[]):
            state='superseded_by_followup' if c['kind'] in changed and c['polarity']=='include' else 'inherited'
            if c['kind']=='population_or_design' and isinstance(c['value'],str) and ':' in c['value']:
                state='superseded_by_followup' if c['value'].split(':',1)[0] in changed_qualifiers and c['polarity']=='include' else 'inherited'
            inherited.append(dict(parent_hash=previous.get('interpretation_hash'),parent_question=previous.get('question',''),constraint=deepcopy(c),status=state))
            if state=='inherited' and c['enforcement']=='requires_review':
                unresolved.append(dict(text=c['source']['text'],reason='inherited_constraint_requires_review',source=_source(q,0,len(q))))
        retrieval['exclusions']=deepcopy(previous['retrieval'].get('exclusions',[]))+retrieval['exclusions']
        prior_operator_issues=[v for v in previous.get('unresolved',[]) if 'boolean' in v['reason'] or 'negation' in v['reason']]
        if previous.get('question'):
            previous_composed=composition.compose(previous['question'],previous.get('entities',[]),date.fromisoformat(previous.get('as_of') or day.isoformat()))
            old_issues,old_choices=composition.operator_scope_issues(previous['question'],previous.get('constraints',[]),previous_composed,previous['retrieval'])
            prior_operator_issues.extend(old_issues)
            _,old_abbreviation_issues,_=composition.disambiguate_abbreviations(previous['question'],previous.get('entities',[]))
            unresolved_abbreviation=old_abbreviation_issues or any('ambiguous_abbreviation' in v['reason'] for v in previous.get('unresolved',[]))
            explicit_disease=any(e['kind']=='disease' and e['canonical'] in ('Prostate Cancer','Pancreatic Cancer') and e['term'].casefold()!='рпж' for e in entities)
            if unresolved_abbreviation and not explicit_disease:
                unresolved.append(dict(text=q,reason='inherited_ambiguous_abbreviation_requires_full_disease_name',source=_source(q,0,len(q))))
            old_modalities={c['value'] for c in previous.get('constraints',[]) if c['kind']=='modality' and c.get('match')=='any'}
            if 'modality' in old_choices and not set(previous['retrieval'].get('modalities',[]))<=old_modalities:
                prior_operator_issues.append(dict(reason='legacy_boolean_union_requires_explicit_subject_replacement'))
        if prior_operator_issues:
            previous_kinds={c['kind'] for c in previous.get('constraints',[]) if c['kind'] in PUBLIC_KIND and c['polarity']=='include'}
            replacement_kinds={c['kind'] for c in constraints if c['kind'] in PUBLIC_KIND and c['polarity']=='include'}
            if not previous_kinds or not previous_kinds<=replacement_kinds:
                unresolved.append(dict(text=q,reason='inherited_boolean_scope_requires_explicit_subject_replacement',source=_source(q,0,len(q))))
        warnings.append('unmentioned_constraints_inherited_from_parent')
    if not retrieval['countries']:
        retrieval['countries']=['US','JP','CN'];warnings.append('default_source_countries_US_JP_CN')
    for excluded in [v for v in constraints if v['polarity']=='exclude']:
        exvalues=excluded['value'] if isinstance(excluded['value'],list) else [excluded['value']]
        for included in [v for v in constraints if v['polarity']=='include' and v['kind']==excluded['kind']]:
            invalues=included['value'] if isinstance(included['value'],list) else [included['value']]
            if any(value in invalues for value in exvalues):
                unresolved.append(dict(text=excluded['source']['text'],reason='contradictory_include_exclude',source=excluded['source']))
    excluded_countries={v['value'] for v in retrieval['exclusions'] if v['kind']=='country'}
    retrieval['countries']=[v for v in retrieval['countries'] if v not in excluded_countries]
    if not retrieval['market_countries']:retrieval['market_countries']=['RU']
    operator_issues,choice_kinds=composition.operator_scope_issues(q,constraints,composed,retrieval)
    unresolved.extend(operator_issues)
    if not any(c['kind']=='modality' for c in constraints):
        inherited_any={v['constraint']['value'] for v in inherited if v['status']=='inherited' and v['constraint']['kind']=='modality' and v['constraint'].get('match')=='any'}
        if retrieval['modalities'] and set(retrieval['modalities'])<=inherited_any:choice_kinds.add('modality')
    if 'modality' in choice_kinds:
        for c in constraints:
            if c['kind']=='modality' and c['polarity']=='include':c['match']='any'
    terms=list(dict.fromkeys(retrieval['conditions']+retrieval['products']+retrieval['mechanisms']+retrieval['classes']+retrieval['targets']))
    controlled_modalities={'cell':'cell therapy','car_t':'CAR-T','car_nk':'CAR-NK','til':'tumor-infiltrating lymphocytes','adc':'antibody-drug conjugate','antibody':'monoclonal antibody','bispecific_antibody':'bispecific antibody','molecule':'small molecule','gene':'gene therapy'}
    search_terms=terms or [controlled_modalities[v] for v in retrieval['modalities']]
    trial_names=retrieval.get('trial_names',[])
    if not terms and 'modality' in choice_kinds:
        search_terms=['('+' OR '.join('('+v+')' for v in search_terms)+')']
    if retrieval['product_logic']=='any' and len(retrieval['products'])>1:
        other=list(dict.fromkeys(retrieval['conditions']+retrieval['mechanisms']+retrieval['classes']+retrieval['targets']))
        search_terms=['('+' OR '.join('('+v+')' for v in retrieval['products'])+')',*other]
    if trial_names:
        # A multi-study comparison starts from separate literal discovery
        # subjects. Each candidate must still pass the independent source gate.
        study_terms=['"'+v+'"' for v in trial_names]
        search_terms.append('('+' OR '.join(study_terms)+')' if len(study_terms)>1 else study_terms[0])
    retrieval['text']=' AND '.join('('+v+')' for v in search_terms) if len(search_terms)>1 else search_terms[0] if search_terms else ''
    # Unknown substantive fragments remain visible and block a broadened query.
    occupied=[False]*len(q)
    def cover(a,b):
        for i in range(max(a,0),min(b,len(q))):occupied[i]=True
    for c in constraints:cover(c['source']['start'],c['source']['end'])
    for a,b in composed['covered_spans']:cover(a,b)
    for role in composed['analysis']['asset_roles']:cover(role['source']['start'],role['source']['end'])
    for m in re.finditer(r'\b(?:подготов\w*|разбер\w*|исследуй\w*|оценит\w*|идентифицир\w*|собер\w*|включ\w*|ранн\w*|перв\w*|плюс|поддерживающ\w*)\b',q,re.I):cover(*m.span())
    boiler=r'\b(?:его|ее|их|проверь|проверить|протокол\w*|запис\w*|регулятор\w*|class|classes|mechanism|страны|страну|странам|впервые|опубликован\w*|теме|механизмом|механизму|механизма|действия|фармакологическ\w*|класса|классу|класс|страна|стране|страны|проведения|рынка|разбери|продуктах|найд\w*|ищи|покаж\w*|подбер\w*|отбер\w*|рассмотр\w*|сравн\w*|оцени\w*|определи\w*|проанализир\w*|данн\w*|досье|препарат\w*|лекарств\w*|молекул\w*|продукт\w*|терапевтическ\w*|терапи\w*|лечени\w*|нов\w*|последн\w*|появил\w*|перспектив\w*|клиническ\w*|регистрационн\w*|результат\w*|обновлен\w*|событи\w*|реестр\w*|публик\w*|период\w*|недел\w*|месяц\w*|год\w*|лет|дней|день|дня|квартал\w*|отчет\w*|обзор\w*|информаци\w*|источник\w*|доступн\w*|зарегистрир\w*|применени\w*|производств\w*|разработк\w*|лицензир\w*|локализац\w*|российск\w*|потенциал\w*|рынок|коммерческ\w*|стратегическ\w*|рекомендац\w*|сигнал\w*|первоначальн\w*|получивш\w*|безопасност\w*|эффективност\w*|find|search|show|compare|evaluate|assess|data|evidence|new|latest|recent|last|past|previous|clinical|results?|updates?|studies|study|trial|trials|drug|drugs|medicines?|molecules?|therapies|therapy|treatment|products?|information|research|registry|registries|events?|period|days?|weeks?|months?|years?|quarter|report|prospects?|develop\w*|licens\w*|manufactur\w*|market|commercial|potential|initial|only|all|including|and|or|for|from|in|of|the|to|on|at|as|with|by|during|over|since|through|until|no|not|without|excluding|except|в|во|на|за|с|со|s|по|от|до|для|при|из|и|или|а|но|только|все|всех|всем|всей|всему|любые|какие|каких|которые|чем|о|об|про|их|них|изварино|фарма|пожалуйста|включая|числе|том|также|не|без|кроме|исключая|исключи\w*|против|среди|нужны|нужно|интересуют|есть|должны|стоит|можно|чтобы|как)\b'
    for m in re.finditer(boiler,q,re.I):cover(*m.span())
    for m in re.finditer(r'\b(?:19|20)\d{2}\b|\b\d+\b',q): # Only temporal numbers already covered are ignored; others remain.
        if any(occupied[m.start():m.end()]):cover(*m.span())
    unknown=[]
    for m in re.finditer(r'[\w]+(?:[-/][\w]+)*',q):
        if not all(occupied[i] or q[i] in '-/' for i in range(m.start(),m.end())):unknown.append(m)
    for quoted in re.finditer(r'["«“]([^"»”]+)["»”]',selector):
        if not any(c['kind'] in PUBLIC_KIND and c['source']['start']<=quoted.start(1) and quoted.end(1)<=c['source']['end'] for c in constraints):
            if (re.fullmatch(r'[А-ЯA-Z][\w -]{1,100}',quoted[1]) and
                    re.search(r'\bчто\s*$',q[:quoted.start()],re.I) and
                    re.match(r'\s+имеет\s+(?:свобод\w*\s+действи\w*|прав\w*\s+на)\b',q[quoted.end():],re.I) and
                    composed['analysis']['obligations']):
                continue
            unresolved.append(dict(text=quoted.group(),reason='quoted_selector_requires_explicit_binding',source=_source(q,*quoted.span())))
    for operator in re.finditer(r'[≠$€₽<>≤≥]',selector):
        if not any(c['source']['start']<=operator.start()<c['source']['end'] for c in constraints):
            unresolved.append(dict(text=operator.group(),reason='unbound_symbol_requires_operand_or_unit',source=_source(q,*operator.span())))
    for m in unknown:
        unresolved.append(dict(text=m.group(),reason='unmapped_constraint_or_term',source=_source(q,*m.span())))
    for ex in retrieval['exclusions']:
        field=PUBLIC_KIND.get(ex['kind']) or {'country':'countries','phase':'phases'}.get(ex['kind'])
        vals=ex['value'] if isinstance(ex['value'],list) else [ex['value']]
        if field and set(vals)&set(retrieval.get(field,[])):
            unresolved.append(dict(text=ex['source']['text'],reason='contradictory_include_exclude',source=ex['source']))
    if not terms and not retrieval['identifiers'] and not retrieval['modalities'] and not retrieval.get('trial_names'):
        if not re.search(r'нов\w*\s+(?:лекарств|клиническ|препарат|данн)|new\s+(?:drugs|clinical)',q,re.I):
            unresolved.append(dict(text=q,reason='missing_specific_medical_subject',source=_source(q,0,len(q))))
        elif (date.fromisoformat(end)-date.fromisoformat(start)).days>366:
            unresolved.append(dict(text=q,reason='global_window_over_one_year',source=_source(q,0,len(q))))
    if retrieval['classes'] and not retrieval['conditions'] and not retrieval['products'] and (date.fromisoformat(end)-date.fromisoformat(start)).days>366:
        unresolved.append(dict(text=q,reason='class_window_requires_narrowing',source=_source(q,0,len(q))))
    if len(retrieval['products'])>1 and retrieval['product_logic']!='any':
        unresolved.append(dict(text=q,reason='multiple_products_need_separate_or_explicit_regimen_scope',source=_source(q,0,len(q))))
    if len(retrieval['conditions'])>1:
        unresolved.append(dict(text=q,reason='multiple_indications_require_separate_cohorts',source=_source(q,0,len(q))))
    for c in constraints:
        if c['enforcement']=='requires_review':unresolved.append(dict(text=c['source']['text'],reason='hard_filter_has_no_verified_source_adapter',source=c['source']))
    if not retrieval['countries']:
        unresolved.append(dict(text=q,reason='no_included_search_country',source=_source(q,0,len(q))))
    status='needs_clarification' if unresolved else 'admitted'
    if not entities and re.search(r'погод|столиц|футбол|гороскоп|рецепт\s+супа|weather|football|horoscope',q,re.I):status='unsupported'
    usage=dict(qwen=dict(status='not_needed',calls=0),e5=dict(status='not_needed',calls=0))
    if use_model and unresolved:
        from semantic_models import propose
        proposals,usage=propose(q,entities,unresolved)
        # Review suggestions are retained; they cannot remove a literal constraint.
        if proposals:warnings.append('model_suggestions_require_review')
    else:proposals=[]
    if unresolved:clarify=['Уточните нераспознанные или неподдерживаемые ограничения: '+', '.join(dict.fromkeys(v['text'] for v in unresolved))[:800]]
    if any(v['reason']=='multiple_named_trials_need_separate_registry_bindings' for v in unresolved):
        names=', '.join(retrieval['trial_names'])
        clarify=['Для раздельной проверки исследований '+names+' укажите идентификатор реестра для каждого. Сравнительный вопрос и его условия сохранены.']
    if any('ambiguous_abbreviation' in v['reason'] for v in unresolved):
        clarify.append('Для «РПЖ» укажите полное заболевание: рак предстательной железы или рак поджелудочной железы.')
    result=dict(schema=SCHEMA,status=status,question=q,as_of=day.isoformat(),constraints=constraints,entities=all_entities,analysis=composed['analysis'],
                retrieval=retrieval,inherited_constraints=inherited,unresolved=unresolved,warnings=warnings,clarification=clarify,proposals=proposals,
                provenance=dict(compiler=VERSION,compiler_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                                ontology_manifest=lex.manifest(),defaults_declared=True,identity_decision=False),
                model_usage=usage)
    result['interpretation_hash']=_hash({k:v for k,v in result.items() if k not in ('model_usage','delivery')})
    verdict=validate(result)
    if not verdict['valid']:raise ValueError('Compiler contract invalid: '+','.join(verdict['errors']))
    return result
def legacy_params(compiled):
    r=compiled['retrieval']
    # Preserve condition and complete product separately at the legacy adapter boundary.
    text=r['text'] if len(r['products'])>1 else r['conditions'][0] if r['conditions'] else '' if r['products'] else r['text']
    cell=any(v in r['modalities'] for v in ('cell','car_t','car_nk','til'))
    molecule=any(v in r['modalities'] for v in ('antibody','bispecific_antibody','adc','molecule'))
    kinds=(['molecule'] if molecule else [])+(['cell'] if cell else []) or ['molecule','cell']
    return dict(start=r['start'],end=r['end'],countries=r['countries'],text=text,kinds=kinds)
