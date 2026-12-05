"""Read-only event scan. The interval concerns published registry dates and agency events, not local capture."""
from datetime import date, datetime, timezone
import hashlib,json,re
import query_events
from query_indications import record_basis
import query_live
COUNTRY={**{name:code for code,name in query_live.C.items()},**{code:code for code in query_live.C}}
COUNTRY.update({alias:COUNTRY[name] for alias,name in query_live.COUNTRY_ALIASES.items()})
# Only the project’s two attributed dated marketing decisions and one dated NMPA notice.
# The latter reports approval and does NOT establish the effective approval date.
PINS={
'9eb85d7aaae66b91ec5b6934e2d469b16a18dfdb2917a3a20deb3cf1b50dac96':('FDA','US','capivasertib','2023-11-16','https://www.accessdata.fda.gov/drugsatfda_docs/nda/2023/218197Orig1s000Approv.pdf','action_date'),
'7d4835048a672578f22b55c9df46891a68fba15bc7f46681f32d199b260aaae0':('MHLW','JP','lecanemab','2023-09-25','https://www.mhlw.go.jp/content/12404000/001153595.pdf','action_date'),
'94e0b14488684a7dbcbbca2751938812911619f288bf4bc08cb93c3ae8129aaf':('NMPA','CN','lecanemab','2024-01-09','https://english.nmpa.gov.cn/2024-01/09/c_986529.htm','publication_date')}
ALIASES={'leqembi':'lecanemab','truqap':'capivasertib','kisunla':'donanemab','леканемаб':'lecanemab','капивасертиб':'capivasertib','донанемаб':'donanemab'}
from query_live import _kind
def day(s):
    if not isinstance(s,str) or not re.fullmatch(r'\d{4}-\d\d-\d\d',s):return None
    try:return date.fromisoformat(s).isoformat()
    except ValueError:return None
def classify(interventions,title=''):
    found={'molecule':[],'cell':[],'unknown':[]}
    for intervention in interventions:
        if not isinstance(intervention,dict):continue
        kind=_kind(intervention,title)
        if not kind:continue
        name=intervention['name'].strip()[:180]
        if name.casefold() not in {n.casefold() for n in found[kind]}:
            found[kind].append(name)
    return found
def scan(c,start,end,countries,kinds,text=''):
    if not day(start) or not day(end) or start>end:raise ValueError('Проверьте интервал дат.')
    countries=query_live.country_codes(countries or ['US','JP','CN'])
    kinds=list(dict.fromkeys(kinds or ['molecule','cell']))
    if set(kinds)-{'molecule','cell'}:raise ValueError('Неизвестный код страны или типа продукта.')
    if not isinstance(text,str) or len(text)>500:raise ValueError('Уточните поисковую фразу.')
    query=ALIASES.get(text.strip().casefold(),text.strip().casefold())
    now=datetime.now(timezone.utc).isoformat()
    groups={k:dict(country=k,studies=0,regulatory=0,matched=0,unknown=0,undated=0) for k in countries}
    counts=dict(matched=0,unknown=0,undated=0,studies=0,regulatory=0,excluded=0,no_geography=0)
    items=[];unknown=[]
    def emit(obs,geo,found,event,stamp,title,basis,nct='',phase='',status='',conditions=(),version=None,purpose=''):
        if not start<=stamp<=end:return
        match=record_basis(query,conditions,title,[obs['name'],nct]+found['molecule']+found['cell']+found.get('unknown',[]))
        if not match:return
        selected=[k for k in kinds if found[k]]
        if not selected and not found.get('unknown') and any(found.values()):return
        types=list(selected)
        if found.get('unknown') and (not selected or set(kinds)=={'molecule','cell'}):
            types.append('unknown')
        for kind in types or ['unknown']:
            products=found.get(kind,[])
            related=sorted({x for x in ('capivasertib','donanemab','lecanemab') if any(re.search(r'\b'+x+r'\b',v,re.I) or ALIASES.get(v.casefold())==x for v in products)})
            row=dict(asset_id=obs['asset'],name=obs['name'],nct=nct,kind=kind,kinds=selected,
                     kind_basis='unknown' if kind=='unknown' else 'intervention_hint' if nct else 'curated_identity',
                     product_names=products,product_count=len(products),related_assets=related,countries=geo,
                     event=event,date=stamp,title=title[:400],source=obs['source'],url=obs['url'],observation_id=obs['id'],
                     phase=phase,status=status,geo_role='study_site' if nct else 'regulator',date_basis=basis,
                     source_record_id=nct or obs['url'],source_version=version or obs['hash'],
                     source_conditions=list(conditions),indication_basis=match,primary_purpose=purpose,
                     source_snapshot_sha256=obs['hash'],effective_date=stamp if basis=='action_date' else None)
            if not nct:
                row['regulatory_class']='marketing_authorization'
                row['event_type']='marketing_approval_notice' if basis=='publication_date' else 'marketing_approval_action'
            key='unknown' if kind=='unknown' else 'matched'
            (unknown if kind=='unknown' else items).append(row);counts[key]+=1
            for g in geo:groups[g][key]+=1
    has_state=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_source_state'").fetchone()
    def valid(r):
        if not r['body'] or not isinstance(r['body'],bytes) or hashlib.sha256(r['body']).hexdigest()!=r['hash']:return False
        if not day(r['captured'][:10]) or r['captured']>now:return False
        if has_state:
            state=c.execute('SELECT status FROM knowledge_source_state WHERE observation=? AND at<=? ORDER BY at DESC LIMIT 1',(r['id'],now)).fetchone()
            if state and state[0]!='archived':return False
        return True
    for o in c.execute("""SELECT o.*,s.body,a.name,t.nct FROM study t JOIN observation o ON t.snapshot_id=o.id AND t.asset=o.asset
                        JOIN asset a ON a.id=o.asset LEFT JOIN snapshot s ON s.hash=o.hash WHERE o.source='ClinicalTrials.gov'"""):
        try:
            if not valid(o):raise ValueError
            p=json.loads(o['body'])['protocolSection'];identifier=p['identificationModule'];nct=identifier['nctId']
            if not re.fullmatch('NCT[0-9]{8}',nct) or o['nct']!=nct or o['url']!='https://clinicaltrials.gov/study/'+nct:raise ValueError
            sites=query_live.site_countries(x.get('country') for x in p.get('contactsLocationsModule',{}).get('locations',[]))
            geo=query_live.project_countries(sites,countries)
            if not geo:
                if not sites:counts['no_geography']+=1
                continue
            st=p['statusModule']
            postings=query_events.posting_events(st,'0001-01-01',o['captured'][:10])
            version=query_events.posted(st.get('lastUpdatePostDateStruct')) or o['captured'][:10]
            title=identifier.get('briefTitle') or o['name']
            phase=' / '.join(p.get('designModule',{}).get('phases',[]))
            conditions=p.get('conditionsModule',{}).get('conditions',[])
            found=classify(p.get('armsInterventionsModule',{}).get('interventions',[]),title)
            for g in geo:groups[g]['studies']+=1
            counts['studies']+=1
            if not postings:
                counts['undated']+=1
                for g in geo:groups[g]['undated']+=1
            if version>end:
                counts['version_excluded']=counts.get('version_excluded',0)+int(bool(postings))
                continue
            source_version=query_events.study_version(p,version)
            for posting in postings:
                emit(o,geo,found,posting['event'],posting['date'],title,posting['date_basis'],nct,phase,
                     st.get('overallStatus',''),conditions,source_version,p.get('designModule',{}).get('designInfo',{}).get('primaryPurpose',''))
        except (ValueError,TypeError,AttributeError,KeyError,IndexError):counts['excluded']+=1
    provider={'FDA':'US','PMDA':'JP','MHLW':'JP','NMPA':'CN','CDE':'CN'}
    for o in c.execute("""SELECT o.*,a.name,CASE WHEN o.hash IN (?,?,?) THEN s.body END body FROM observation o
                        JOIN asset a ON a.id=o.asset LEFT JOIN snapshot s ON s.hash=o.hash
                        WHERE o.source IN ('FDA','PMDA','MHLW','NMPA','CDE')
                        AND NOT EXISTS (SELECT 1 FROM observation oo WHERE oo.asset=o.asset AND oo.url=o.url AND (oo.captured,oo.id)>(o.captured,o.id))""",tuple(PINS)):
        g=provider[o['source']]
        if g not in groups:continue
        pin=PINS.get(o['hash'])
        if not pin:
            counts['undated']+=1;groups[g]['undated']+=1;continue
        src,geo,aid,stamp,url,basis=pin
        if (src,geo,aid,url)!=(o['source'],g,o['asset'],o['url']) or not valid(o) or stamp>o['captured'][:10]:
            counts['excluded']+=1;continue
        counts['regulatory']+=1;groups[g]['regulatory']+=1
        title=o['name']+(' · опубликовано сообщение об одобрении' if basis=='publication_date' else ' · регистрационное решение')
        emit(o,[g],{'molecule':[o['name']],'cell':[]},'regulatory',stamp,title,basis)
    for rows in (items,unknown):rows.sort(key=lambda v:(v['date'],v['event']=='trial_results',v['nct']),reverse=True)
    notes=['Охват ограничен локальными снимками. Дата обновления карточки не доказывает появления новых результатов. Дата загрузки не используется как дата события.',
           'В ClinicalTrials.gov страна означает расположение площадки, у регулятора — юрисдикцию. Одно исследование может встречаться в нескольких странах.',
           'Тип продукта предварительно определён по названию или типу вмешательства. Антитела включены в молекулы. Вмешательство может быть сравнительным. Неизвестный тип показан отдельно.',
           'В охвате указаны все доступные исследования и датированные события регуляторов. Отсутствие записей в архиве не исключает новых событий в стране.']
    return dict(start=start,end=end,countries=countries,kinds=kinds,items=items,unknown=unknown,coverage=list(groups.values()),notes=notes,counts=counts)
