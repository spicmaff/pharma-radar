"""Resolve explicit public NCT identifiers without enumerating the catalogue or a global time slice."""
import hashlib
import os
import re
import httpx
import decision_geo
import query_events
import query_indications
import query_live
from query_scope_fix import has_period, regions


# Country names in CT.gov records are English. Regional shortcuts from the
# normal planner still apply. An explicitly named member state is more precise.
_COUNTRIES={
    **{c.casefold():c for c in decision_geo.EU27},
    'канад\\w*|canada':'Canada','германи\\w*':'Germany','франци\\w*':'France',
    'италии|италия|италию':'Italy','испани\\w*':'Spain','нидерланд\\w*':'Netherlands',
    'великобритани\\w*|united kingdom|great britain|uk':'United Kingdom','швейцари\\w*|switzerland':'Switzerland',
    'норвеги\\w*|norway':'Norway','бразили\\w*|brazil':'Brazil','индии|индия|india':'India',
    'австрали\\w*|australia':'Australia','израил\\w*|israel':'Israel','south korea|южн\\w* коре\\w*':'South Korea',
}

def named_sites(question):
    text=question.casefold().replace('ё','е')
    return list(dict.fromkeys(country for pattern,country in _COUNTRIES.items() if re.search(
        r'\b(?:в|и|на площадках|in|and)\s+(?:the\s+)?(?:'+pattern+r')\b',text)))

def ids(text):
    return list(dict.fromkeys(m.upper() for m in re.findall(r'(?<!\w)NCT[0-9]{8}(?!\w)',text,re.I)))


def _fetch(requested):
    if not requested or len(requested)>40 or any(not re.fullmatch(r'NCT[0-9]{8}',v) for v in requested):
        raise ValueError('Некорректные идентификаторы реестра.')
    p={'filter.ids':','.join(requested),'pageSize':100,'countTotal':'true'}
    r=httpx.get(query_live.URL,params=p,timeout=httpx.Timeout(8,connect=4),follow_redirects=False)
    r.raise_for_status()
    if len(r.content)>8_000_000:raise ValueError('Ответ реестра слишком велик.')
    data=r.json()
    rows=data['studies']
    if not isinstance(rows,list) or type(data.get('totalCount')) is not int or len(rows)!=data['totalCount']:
        raise ValueError('Неполный ответ реестра.')
    read=[row['protocolSection']['identificationModule']['nctId'] for row in rows]
    if set(read)-set(requested) or len(set(read))!=len(read):
        raise ValueError('Идентификаторы реестра не совпадают.')
    return rows


def _single_study(nct):
    """Fetch the same complete source from its canonical single-study endpoint."""
    if not isinstance(nct, str) or not re.fullmatch(r"NCT[0-9]{8}", nct):
        raise ValueError("Invalid trial registration")
    response = httpx.get(query_live.URL + "/" + nct, timeout=httpx.Timeout(5, connect=3), follow_redirects=False)
    response.raise_for_status()
    if len(response.content) > 8_000_000:
        raise ValueError("Registry source exceeds the allowed size")
    study = response.json()
    if study["protocolSection"]["identificationModule"]["nctId"] != nct:
        raise ValueError("Registry identity differs from the requested registration")
    return study, hashlib.sha256(response.content).hexdigest()


def named_trial_lanes(names, *, products_by_name=None, get=None):
    """Resolve each trial name independently; this modern lookup is discovery only."""
    names=list(dict.fromkeys(names))
    if not 1<=len(names)<=4 or any(not isinstance(name,str) or len(name)>160 or
            not re.fullmatch(r'[A-Z]{3,}(?:[-‐‑–][A-Za-z0-9]+)*',name) for name in names):
        raise ValueError('Нужны от одного до четырёх полных обозначений исследований.')
    enabled=get is not None or os.environ.get('RADAR_RESEARCH_NETWORK','1')=='1'
    get=get or httpx.get
    lanes=[]
    for name in names:
        lane=dict(trial_name=name,source='ClinicalTrials.gov',identifiers=[],http_attempts=0,
                  scientific_admission=False)
        lanes.append(lane)
        if not enabled:
            lane['status']='network_disabled'
            continue
        try:
            lane['http_attempts']=1
            products = (products_by_name or {}).get(name, [])
            products = [v for v in products if isinstance(v,str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{1,120}",v)]
            params = {'query.term':'AREA[Acronym]"'+name+'"','fields':'NCTId,Acronym',
                      'format':'json','pageSize':10,'countTotal':'true'}
            if products:
                params.update({'query.term':'('+' OR '.join('AREA['+field+']"'+name+'"' for field in
                               ('Acronym','BriefTitle','OfficialTitle'))+')',
                               'query.intr':' OR '.join('"'+v+'"' for v in products),
                               'fields':'NCTId,Acronym,BriefTitle,OfficialTitle,InterventionName,InterventionOtherName',
                               'pageSize':30})
            resp=get(query_live.URL,params=params,timeout=httpx.Timeout(5,connect=3),follow_redirects=False)
            resp.raise_for_status()
            if len(resp.content)>200000:raise ValueError('response size')
            lane['response_sha256']=hashlib.sha256(resp.content).hexdigest()
            data=resp.json();studies=data['studies']
            if not isinstance(studies,list) or type(data.get('totalCount')) is not int or len(studies)!=data['totalCount'] or data.get('nextPageToken'):
                lane['status']='incomplete_registry_page'
                continue
            matches=[]
            for trial in studies:
                info=trial['protocolSection']['identificationModule']
                own_name = str(info.get('acronym','')).strip().casefold()==name.casefold()
                if products:
                    own_name |= not info.get('acronym') and any(
                        re.search(r'\('+re.escape(name)+r'\)\s*[.]?\s*$',info.get(field,'') or '',re.I)
                        for field in ('briefTitle','officialTitle'))
                    interventions=trial['protocolSection'].get('armsInterventionsModule',{}).get('interventions',[])
                    if not any(v.casefold()==str(alias).strip().casefold() for v in products for i in interventions
                               for alias in [i.get('name'),*(i.get('otherNames') or [])]):continue
                if own_name and re.fullmatch(r'NCT\d{8}',str(info.get('nctId',''))):
                    matches.append(info['nctId'])
            unique=sorted(set(matches))
            if len(unique)==1:
                lane.update(status='single_exact_trial_name_and_intervention' if products else 'single_exact_registry_acronym',identifiers=unique)
            else:
                lane.update(status='ambiguous_acronym' if unique else 'no_exact_acronym',candidate_identifiers=unique)
        except (httpx.HTTPError,TimeoutError,ValueError,TypeError,KeyError):
            lane['status']='registry_unavailable'
    return lanes


def lookup_trial_names(x,params,names,parent):
    from semantic_composition import trial_product_mentions
    products=(x.get('semantic_query') or {}).get('retrieval',{}).get('products') or []
    linked=list(trial_product_mentions(x['question']))
    by_name={name:([v['text'] for trial,v in linked if trial==name] or (products if 1<=len(products)<=4 else []))
             for name in names}
    lanes=named_trial_lanes(names,products_by_name=by_name) if any(by_name.values()) else named_trial_lanes(names)
    requested=list(dict.fromkeys(n for lane in lanes for n in lane['identifiers']))
    # The regular exact-ID path rechecks protocol version, dates and populations.
    # A modern acronym-to-ID clue never establishes a historical clinical result.
    lookup(x,params,requested,parent)
    x['trial_name_lookup']=dict(lanes=lanes,status='discovery_only',
        http_attempts=sum(row['http_attempts'] for row in lanes),verified_historical_effects=0)
    x['notes'].append('Именованные исследования запрошены по отдельности. Идентификаторы из текущего реестра используются для поиска источников на дату вопроса.')


def _profile_sites(q):
    # A portfolio question about Russian licensing is not a request for Russian trial sites.
    return bool(re.search(r'\b(?:только|исключительно|площадк\w*|центры|центрах|набор|исследован\w*|испытани\w*|clinical trials?|study sites?|only in)\b',q,re.I))


def _named_rows(rows,interventions,requested):
    if not requested:
        return rows
    wanted={query_indications.norm(s) for s in requested}
    native={v.get('name') for v in interventions if any(query_indications.norm(alias) in wanted
            for alias in [v.get('name'),*(v.get('otherNames') or [])] if alias)}
    out=[]
    for row in rows:
        names=[n for n in row['interventions'] if n in native]
        if names:
            out.append(dict(row,name=' / '.join(names),interventions=names,product_names=names,
                            source_interventions=row['interventions']))
    return out


def extend_profiles(x,profiles,assets,params,parent):
    by_id={a['id']:a for a in assets}
    targets={};no_protocol=[]
    for profile in profiles:
        asset=by_id.get(profile['id'],{})
        ncts=[]
        for source in profile.get('sources',[]):
            match=re.fullmatch(r'https://(?:www\.)?clinicaltrials\.gov/(?:study|ct2/show)/(NCT[0-9]{8})/?',str(source.get('url') or ''))
            if match and match[1] not in ncts:ncts.append(match[1])
        if not ncts:
            no_protocol.append(profile['name'])
        for nct in ncts:
            names=targets.setdefault(nct,[])
            if not re.fullmatch(r'nct[0-9]{8}',profile['id'],re.I):
                names.extend(n for n in [profile['name'],asset.get('brand')] if n and n not in names)
    summary=x['summary']
    if targets:
        lookup(x,params,list(targets),parent,targets)
        message=x['summary']
    else:
        message='В именном досье нет проверенной ссылки на публичный протокол ClinicalTrials.gov.'
    x['profile_registry']=dict(requested=list(targets),missing_protocol=no_protocol,summary=message,
                               status='ready' if x.get('items') else 'unavailable' if not targets or
                               (x.get('direct_registry') or {}).get('unavailable') else 'no_eligible_intervention')
    x['summary']=summary

def _single_trial_reference_hints(protocol, nct, version, cutoff):
    """Bibliographic locators only. Read the original dated XML for admission."""
    from trial_publication_lanes import linked_reports
    from retrieval_coverage.models import digest
    if protocol.get("identificationModule", {}).get("nctId") != nct or not version or version > cutoff:
        return []
    arms = protocol.get("armsInterventionsModule") or {}
    experimental = {a.get("label") for a in arms.get("armGroups", []) if a.get("type") == "EXPERIMENTAL"}
    names = [item["name"] for item in arms.get("interventions", []) if item.get("type") in {"DRUG", "BIOLOGICAL"}
             and item.get("name") and item.get("armGroupLabels") and set(item["armGroupLabels"]) <= experimental]
    if len(set(names)) != 1:
        return []
    refs = linked_reports(protocol, names, cutoff)
    return [dict(ref, nct=nct, protocol_version=version, reference_module_sha256=digest(protocol["referencesModule"]),
                 source="ClinicalTrials.gov", scientific_admission=False) for ref in refs]


def lookup(x,params,requested,parent=None,targets=None):
    import query_engine
    q=x['question']; inherited=bool((parent or {}).get('params')); params=dict(params)
    compiled=x.get('semantic_query')
    if compiled:
        if compiled.get('status')!='admitted':raise ValueError('Неуточнённая интерпретация не допускает поиск NCT.')
        wanted=compiled['retrieval']
        params.update(start=wanted['start'],end=wanted['end'],countries=query_live.country_codes(wanted['countries']),
                      text=' / '.join(wanted.get('conditions') or []))
    else:
        # Legacy exact-ID calls can intentionally use no implicit site filter.
        if not (has_period(q) or inherited):params['start']='1900-01-01'
        if not (regions(q) or inherited):params['countries']=[]
        if params.get('text') and not query_indications.canonical(params['text']) and ids(params['text']):params['text']=''
        if targets is not None and not inherited and not _profile_sites(q):params['countries']=[]
    spec=query_events.scope(q,x.get('phases',[]),params,(parent or {}).get('query_spec'))
    if compiled:
        spec.update(phases=list(wanted['phases']),event_classes=list(wanted['event_classes']),
                    semantic_query_hash=compiled.get('interpretation_hash'))
    elif targets is not None and 'clinical' not in spec['event_classes'] and not re.search(r'только\s+(?:одобрен|регистрац|fda)|regulatory only',q,re.I):
        spec['event_classes']=[*spec['event_classes'],'clinical']
    site_filter=[] if compiled else named_sites(q) if targets is None or _profile_sites(q) else []
    spec['site_countries']=site_filter
    spec['period_mode']=('window' if any(c.get('kind')=='period' for c in compiled.get('constraints',[])+compiled.get('inherited_constraints',[])) else 'all_postings') if compiled else 'window' if has_period(q) or inherited else 'all_postings'
    spec['indication']=params['text'] if compiled else query_indications.canonical(params['text'])
    spec['product_scope']=query_indications.product_scope(q) or ((parent or {}).get('query_spec') or {}).get('product_scope','')
    spec['treatment_only']=bool(query_indications.treatment_only(q) or ((parent or {}).get('query_spec') or {}).get('treatment_only'))
    report=dict(requested=requested,records=[],missing=[],unavailable=[],newer_than_cutoff=[],excluded={})
    retrieved=[]; study_rows=[]
    for start in range(0,len(requested),40):
        chunk=requested[start:start+40]
        try:
            rows=_fetch(chunk)
        except (httpx.HTTPError,TimeoutError,KeyError,ValueError,TypeError) as error:
            retryable = isinstance(error, (httpx.TimeoutException, httpx.NetworkError, TimeoutError)) or (
                isinstance(error, httpx.HTTPStatusError) and error.response.status_code in {500, 502, 503, 504})
            if not retryable or not 2 <= len(requested) <= 4:
                report['unavailable'].extend(chunk)
                continue
            rows = []
            for nct in chunk:
                attempt = {"nct": nct, "url": query_live.URL + "/" + nct,
                           "initial_error": type(error).__name__, "status": "unavailable"}
                report.setdefault("individual_requests", []).append(attempt)
                try:
                    study, sha = _single_study(nct)
                    attempt.update(status="retrieved", source_sha256=sha)
                    rows.append(study)
                except (httpx.HTTPError,TimeoutError,KeyError,ValueError,TypeError) as failure:
                    attempt["error"] = type(failure).__name__
                    report["unavailable"].append(nct)
        found={r['protocolSection']['identificationModule']['nctId'] for r in rows}
        report['missing'].extend(n for n in chunk if n not in found and n not in report['unavailable'])
        retrieved.extend(rows)
    for row in retrieved:
        p=row['protocolSection']; ident=p['identificationModule']; nct=ident['nctId']; st=p.get('statusModule') or {}
        enrollment=(p.get('designModule') or {}).get('enrollmentInfo') or {}
        if enrollment.get('type')=='ACTUAL' and type(enrollment.get('count')) is int and 1<=enrollment['count']<=100000000:
            locator=dict(nct=nct,enrollment=enrollment['count'],
                         randomized=((p.get('designModule') or {}).get('designInfo') or {}).get('allocation')=='RANDOMIZED',
                         scientific_admission=False,basis='current_registry_exact_identifier_and_enrollment_for_discovery_only')
            from trial_publication_lanes import linked_reports,pairs
            if compiled and pairs(compiled):
                locator['references']=linked_reports(p,wanted.get('products') or [],params['end'])
            report.setdefault('publication_locators',[]).append(locator)
        version=query_events.posted(st.get('lastUpdatePostDateStruct'))
        if not version or version>params['end']:
            report['newer_than_cutoff'].append(nct)
            continue
        title=ident.get('briefTitle') or nct
        sites=query_live.site_countries(site.get('country') for site in
                      (p.get('contactsLocationsModule') or {}).get('locations',[]))
        countries=query_live.project_countries(sites)
        phase=(p.get('designModule') or {}).get('phases',[])
        conditions=(p.get('conditionsModule') or {}).get('conditions',[])
        eligible=query_events.posting_events(st,params['start'],params['end'])
        reason=''
        if (params['countries'] or site_filter) and not (set(countries).intersection(params['countries']) or set(sites).intersection(site_filter)):reason='country'
        elif not query_events.phase_matches(phase,spec['phases']):reason='phase'
        elif not eligible:reason='period'
        elif not query_indications.record_basis(params['text'],conditions,title,[nct]):reason='indication'
        elif 'clinical' not in spec['event_classes']:reason='event_class'
        if reason:
            report['excluded'][nct]=reason
            continue
        report['records'].append(dict(nct=nct,title=title,url='https://clinicaltrials.gov/study/'+nct,
                                      study_type=(p.get('designModule') or {}).get('studyType'),phases=phase,
                                      countries=countries,site_countries=sites,updated=version,status=st.get('overallStatus')))
        if compiled and len(requested) == 1:
            refs = _single_trial_reference_hints(p, nct, version, params["end"])
            if refs:
                report["reference_hints"] = refs
        candidate_rows=list(decision_geo.study_rows(p,nct,params['start'],params['end'],countries,sites,params['kinds'],params['text'],record=row))
        if targets is not None:
            candidate_rows=_named_rows(candidate_rows,(p.get('armsInterventionsModule') or {}).get('interventions',[]),targets[nct])
            if not candidate_rows:report['excluded'][nct]='named_product_not_verified'
        study_rows.extend(candidate_rows)
    rows=query_indications.filter_products(query_indications.filter_purpose(study_rows,spec['treatment_only']),spec['product_scope'])
    rows=query_engine.narrow(q,query_engine._queue_rows(rows,spec,{}))
    fields=('event_id','event','event_type','date','date_basis','source','source_record_id','source_version','url','geo_role','countries')
    ledger={r['event_id']:{k:r.get(k) for k in fields} for r in rows}
    notes=['ClinicalTrials.gov · поиск по перечисленным NCT. Слова вопроса в реестр не передаются. Страны обозначают площадки исследования.']
    if spec['period_mode']=='all_postings':
        notes.append('Период не указан. Проверены датированные публикации перечисленных протоколов по дату запроса.')
    if report['newer_than_cutoff']:
        notes.append('Текущая карточка реестра новее заданной даты или не имеет даты версии. Требуется архивная версия.')
    if report['excluded']:
        notes.append('География, фаза, период, показание и тип события проверены отдельно от наличия NCT в реестре.')
    failure=report['unavailable']
    status='unavailable' if len(failure)==len(requested) else 'partial' if failure or report['newer_than_cutoff'] else 'ok'
    summary='В реестре найдено протоколов, прошедших фильтры: '+str(len(report['records']))+'.'
    if report['unavailable']:summary+=' По части идентификаторов ответ реестра недоступен.'
    if report['missing']:summary+=' Реестр не вернул запрошенные NCT: '+', '.join(report['missing'])+'.'
    if report['newer_than_cutoff']:summary+=' Версия на заданный срез недоступна.'
    if report['records'] and not rows:summary+=' Подходящих карточек продуктов по этим протоколам нет.'
    x.update(params=params,query_spec=spec,phases=spec['phases'],direct_registry=report,items=rows,event_ledger=list(ledger.values()),
             source_coverage=[dict(source='ClinicalTrials.gov',channel='clinical',scope='exact_nct',status=status,
                                   loaded=None if status=='unavailable' else len(retrieved),requested=len(requested))],
             coverage=[],known=len({(r['nct'],r['kind']) for r in rows if r['kind']!='unknown'}),
             unknown_count=len({r['nct'] for r in rows if r['kind']=='unknown'}),notes=notes,summary=summary)
