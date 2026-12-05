"""Query and public evidence carried between deterministic dossier stages."""
import re
from copy import deepcopy
from datetime import date

from quality_check import digest
import query_indications


SCHEMA = 'research-scope/1'
EVENT_FIELDS = ('event_id','event','event_type','regulatory_class','date','date_basis','nct','source',
                'source_record_id','source_version','source_snapshot_sha256','url','countries','geo_role','source_conditions',
                'primary_purpose','source_interventions','interventions','product_names')


def unique(values):
    return list(dict.fromkeys(value for value in values if isinstance(value,str) and value))


def query(x,end):
    spec = {**(x.get('params') or {}), **(x.get('query_spec') or {})}
    text = spec.get('text') or ''
    canonical = query_indications.canonical(text) if text else ''
    literal = bool(text and query_indications.literal_target(x.get('question') or ''))
    compiled=(x.get('semantic_query') or {}).get('retrieval') or {}
    controlled_condition=(compiled.get('conditions') or [''])[0]
    if controlled_condition:
        canonical=query_indications.canonical(controlled_condition)
        text=controlled_condition
        literal=not bool(canonical)
    indication = canonical or controlled_condition or (text if literal else '')
    coverage=[{k:row[k] for k in ('country','countries','source','channel','status','scope') if k in row}
              for row in x.get('source_coverage') or [] if row.get('status') not in ('ok','complete')]
    return dict(schema=SCHEMA, question=x.get('question') or '', filter_text=text, indication=indication,
                terms=list(query_indications.terms(canonical)) if canonical else [],
                indication_method='controlled' if canonical else 'literal' if literal else '', source_limits=coverage,
                treatment_only=bool(spec.get('treatment_only')),
                semantic_query=deepcopy(x.get('semantic_query')), semantic_query_hash=(x.get('semantic_query') or {}).get('interpretation_hash'),
                start=spec.get('start'), end=end, mode=x.get('speed') or 'full',
                countries=unique(spec.get('countries') or []), kinds=unique(spec.get('kinds') or []),
                phases=unique(spec.get('phases') or []), event_classes=unique(spec.get('event_classes') or []),
                regulatory_classes=unique(spec.get('regulatory_classes') or []), product_scope=spec.get('product_scope') or '')


def reason_outside(event,q):
    if event.get('event') == 'publication':
        from semantic_predicates import verify_record_scope
        compiled=q.get('semantic_query')
        if not compiled:return 'publication_compiled_scope_required'
        verdict=verify_record_scope(event,compiled)
        return '' if verdict.get('passed') is True and verdict.get('status')=='verified' else 'publication_scope_unverified'
    try:
        posted=date.fromisoformat(event.get('date') or '').isoformat()
    except (TypeError, ValueError):
        return 'event_date_unknown'
    if (q['start'] and posted<q['start']) or posted>q['end']:
        return 'event_date'
    if q['countries'] and not set(q['countries']).intersection(event.get('countries') or []):
        return 'territory'
    if q['kinds'] and event.get('kind') not in q['kinds'] and not (
            event.get('kind')=='unknown' and len(q['kinds'])>1):
        return 'product_type'
    regulatory=event.get('event')=='regulatory'
    if q['event_classes'] and ('regulatory' if regulatory else 'clinical') not in q['event_classes']:
        return 'event_class'
    if regulatory and q['regulatory_classes'] and event.get('regulatory_class','marketing_authorization') not in q['regulatory_classes']:
        return 'regulatory_class'
    if not regulatory and q['phases']:
        from query_events import phase_matches
        if not phase_matches((event.get('phase') or '').split(' / '),q['phases']):
            return 'phase'
    return ''


_NON_PRODUCT=re.compile(
    r"^(?:(?:rescue|supportive|concomitant) (?:medications?|treatments?)(?:[. ]*$| (?:for|with)\b)"
    r"|supportive care(?: measures)?[. ]*$|(?:investigator|physician)(?:['’]s|s['’])? choice (?:of|chemotherapy)\b"
    r"|continu(?:e|ation of) .{1,100} (?:treatment|therapy)$|prophylactic antibiotics(?: postoperatively)?[. ]*$"
    r"|oral treatment with .{1,100} administered in combination with\b)",re.I)
_DOSE_LEVEL=re.compile(r'^([A-Za-z][A-Za-z0-9 -]{1,60}),\s*dose level\s+([0-9]+[a-z]?)$',re.I)


def dose_level(name):
    match=_DOSE_LEVEL.fullmatch(name)
    return (match[1].strip(),match[2]) if match else None


_REGIMEN=re.compile(r'\s(?:\+|and|with|plus|combined with|in combination with)\s',re.I)

def non_product(name):
    return bool(_NON_PRODUCT.match(str(name or '').strip()))

_NMIBC='Non-Muscle Invasive Bladder Cancer'
_NONINVASIVE_BLADDER=re.compile(r'non[ -]?invasive (?:urinary )?bladder (?:urothelial |transitional cell )?(?:carcinoma|cancer|neoplasm)s?',re.I)


def distinct_condition(name,target):
    # A generic staging label such as "Neoplasm Metastasis" is not a second primary indication.
    if query_indications.indication_basis(target,[name]):
        return False
    lower=name.casefold()
    if 'bladder' in target.casefold() and re.fullmatch(r'(?:(?:locally |advanced |metastatic |invasive )*)(?:urothelial|transitional cell) (?:carcinomas?|cancers?|neoplasms?)',lower):
        return False
    if target==_NMIBC and _NONINVASIVE_BLADDER.fullmatch(lower):
        return False
    if query_indications.canonical(name) not in ('','Cancer'):
        return True
    if not re.search(r'\b(?:cancer|carcinoma|neoplasms?|tumou?rs?|melanoma|sarcoma|lymphoma|leukemia|myeloma)\b',lower):
        return False
    return bool(re.sub(r'\b(?:advanced|adult|solid|malignant|malignancies|neoplasms?|neoplastic|metastatic|metastases|metastasis|recurrent|refractory|unresectable|progressive|relapsed|local|locally|stage|iv|iii|ii|i|cancer|tumou?rs?|unspecified|disease|patients?|with|and|or|of|the)\b|[\W\d]+','',lower))


def public_source(row):
    return {k:row[k] for k in EVENT_FIELDS if row.get(k) is not None}


def _semantic_cohort_check(q,event,index):
    """Fresh source-event proof, independent of any persisted passed flag."""
    from semantic_predicates import verify_record_scope
    compiled=q.get('semantic_query') or {}
    try:
        verdict=verify_record_scope(deepcopy(event),deepcopy(compiled))
    except (ValueError,TypeError,KeyError,AttributeError) as error:
        verdict=dict(passed=False,status='unknown',interpretation_hash=compiled.get('interpretation_hash'),
                     checks=[],reason='source_scope_verification_failed:'+type(error).__name__)
    admitted=bool(verdict.get('passed') is True and verdict.get('status')=='verified'
                  and verdict.get('interpretation_hash')==compiled.get('interpretation_hash'))
    return dict(index=index,event_id=event.get('event_id'),nct=event.get('nct') or '',
                source_record_id=event.get('source_record_id'),source_url=event.get('url'),
                source_version=event.get('source_version') or event.get('date'),
                source_snapshot_sha256=event.get('source_snapshot_sha256'),
                source_event_sha256=digest({k:v for k,v in event.items() if k!='semantic_scope'}),
                admitted=admitted,verification=verdict,
                basis='fresh_source_event_and_full_compiled_query; no retained_flag_trust')


def project(q,z,items,db):
    """Only accepted events/NCTs continue. Retain the source's native indications alongside the requested one."""
    indication=q['indication']
    def basis(values,title):
        if not indication:return ''
        if q['indication_method']=='controlled':
            match=query_indications.indication_basis(indication,values,title)
            if match=='title' and indication==_NMIBC and any(_NONINVASIVE_BLADDER.fullmatch(v) for v in values):
                return 'condition_and_title'
            return match
        if query_indications.record_basis(indication,values,''):return 'condition'
        return 'title' if query_indications.record_basis(indication,[],title) else ''
    indices=[]; conditions=[]; study_conditions={}; judgments={}; sources=[]; excluded=[]; unknowns=[]
    seen=set()
    compiled=q.get('semantic_query') or {}
    qualifier_gate=bool((compiled.get('retrieval') or {}).get('clinical_qualifiers'))
    semantic_cohort_checks=dict(schema='semantic-cohort-scope/1',interpretation_hash=compiled.get('interpretation_hash'),
                               required=qualifier_gate,checks=[])
    qualifier_failures=set()
    def unknown(code,text,nct=''):
        key=(code,nct)
        if key not in seen:
            seen.add(key)
            unknowns.append(dict(code=code,text=text,nct=nct))
    base_names=unique([z['name']]+(z.get('identity_evidence') or {}).get('aliases',[]))
    base_keys={name.casefold() for name in base_names}
    alias_sources=[];protocol_names={};protocol_checks={}
    for ix in z['indices']:
        event=items[ix]
        nct=event.get('nct') or ''
        if qualifier_gate:
            source_check=_semantic_cohort_check(q,event,ix)
            semantic_cohort_checks['checks'].append(source_check)
            if not source_check['admitted']:
                unknown('semantic_cohort_unverified','Ограничения клинической когорты не подтверждены повторной проверкой исходного события.',nct)
                if nct:qualifier_failures.add(nct)
                else:
                    excluded.append(dict(index=ix,nct=nct,event_id=event.get('event_id'),reason='semantic_cohort_unverified',
                                         semantic_cohort_check=source_check))
                    continue
        study=db.get(nct) or {}
        registered=unique(study.get('conditions') or [])
        observed=unique((event.get('source_conditions') or [])+(event.get('conditions') or []))
        event_basis=basis(observed,event.get('title') or '')
        study_basis=basis(registered,study.get('title') or '')
        wrong_id=study.get('nct') and study['nct']!=nct
        if wrong_id:
            unknown('protocol_mismatch','Номер в ответе реестра расходится с источником.',nct)
        wrong_study=indication and registered and not study_basis and any(distinct_condition(c,indication) for c in registered)
        if indication and ((not event_basis and not study_basis) or wrong_study):
            excluded.append(dict(index=ix,nct=nct,event_id=event.get('event_id'),reason='indication'))
            continue
        indices.append(ix)
        conditions.extend(registered+observed)
        record=public_source(event)
        record['indication_basis']=event_basis or ('protocol_'+study_basis if study_basis else '')
        sources.append(record)
        if not nct:
            if indication and event_basis!='condition':
                unknown('regulatory_indication','Связь сообщения с показанием установлена по заголовку. Требуется текст решения регулятора.')
            continue
        study_conditions[nct]=registered
        if study.get('error') or not study or wrong_id or (study.get('updated') or '')>q['end']:
            status='registry_unavailable'
            unknown(status,'Сведения протокола на дату запроса недоступны для проверки.',nct)
        elif indication and (study_basis not in ('condition','condition_and_title') or any(distinct_condition(c,indication) for c in registered)):
            status='mixed_indications' if study_basis in ('condition','condition_and_title') else 'cohort_unverified'
            unknown(status,'Нет привязки таблиц исходов к отдельной когорте запрошенного показания.',nct)
        else:
            status='in_scope'
        issue=study.get('protocol_integrity')
        if issue and status!='registry_unavailable':
            status='protocol_verification'
            protocol_checks[nct]=issue
            unknown(status,issue['message'],nct)
        judgments[nct]=status
        if status in ('registry_unavailable','protocol_verification') or not study.get('updated') or nct in protocol_names:continue
        interventions=study.get('interventions') or []
        matches=[(j,v) for j,v in enumerate(interventions)
                 if any(str(s).casefold() in base_keys for s in [v.get('name'),*(v.get('aliases') or [])])]
        dose_names=[level['name'] for level in z.get('dose_levels',[]) if level['nct']==nct]
        if dose_names and not matches:
            judgments[nct]='dose_levels_unresolved'
            protocol_names[nct]=unique(dose_names)
            unknown('dose_levels_unresolved','Протокольные дозовые группы различаются. Их исходы и знаменатели не объединены.',nct)
            continue
        if len(matches)!=1:continue
        j,entry=matches[0]
        protocol_names[nct]=[entry['name']]
        other_names={str(s).casefold() for k,v in enumerate(interventions) if k!=j
                     for s in [v.get('name'),*(v.get('aliases') or [])]}
        for alias in unique([entry['name'],*(entry.get('aliases') or [])]):
            if (alias.casefold() in base_keys or alias.casefold() in other_names or _REGIMEN.search(alias)
                    or '/' in alias or non_product(alias) or len(alias)>80):continue
            locator='name' if alias==entry['name'] else 'otherNames'
            alias_sources.append(dict(name=alias,nct=nct,date=study['updated'],url=study.get('url'),
                 locator=f'protocolSection.armsInterventionsModule.interventions[{j}].'+locator))
    # A later matching event cannot erase another unverified cohort binding for
    # the same protocol; native result tables still describe the whole study.
    for nct in qualifier_failures:
        if judgments.get(nct)=='in_scope':judgments[nct]='cohort_unverified'
    # Raw aliases can be multi-component regimen labels from a single trial row.
    names=unique([*base_names,*(v['name'] for v in alias_sources)])
    is_regimen=bool(_REGIMEN.search(z['name']) if z['kind']!='cell' else re.search(r'\s\+\s',z['name']))
    if is_regimen:
        unknown('regimen_identity','В записи названо сочетание вмешательств. Вклад отдельного компонента требует отдельного сравнения.')
    if q['filter_text'] and not indication:
        unknown('unclassified_filter','Текстовый фильтр не сопоставлен со справочником показаний. Проверена принадлежность каждого результата его протоколу.')
    if q['source_limits']:
        unknown('discovery_coverage','Охват исходного запроса ограничен. Источники и территории указаны в query.source_limits.')
    if not any(s.get('url') for s in sources):
        unknown('source_url','Нет проверяемой ссылки на исходное событие.')
    return dict(schema=SCHEMA,query=q,candidate=dict(key=z['key'],name=z['name'],kind=z['kind'],aliases=names,
                identity_class='regimen' if is_regimen else 'product',alias_sources=alias_sources),protocol_names=protocol_names,
                protocol_checks=protocol_checks,
                indices=indices,ncts=list(study_conditions),conditions=[indication] if indication else unique(conditions),
                study_conditions=study_conditions,cohort_status=judgments,sources=sources,excluded=excluded,unknowns=unknowns,
                semantic_cohort_checks=semantic_cohort_checks)


def papers_key(scope):
    # A change in eligible events, registered cohorts, mode, cutoff or identity can change article attribution.
    return ['scoped',digest(scope)]


def check_review(card):
    scope=card['research_scope']
    evidence=card['evidence']
    allowed=set(scope['ncts'])
    focused=card['triage'].get('study')
    claims={v.get('study') for v in evidence.get('claims',[]) if v.get('kind') in ('contrast','safety_counts')}
    admitted={n for n,code in scope['cohort_status'].items() if code=='in_scope'}
    linked={n for p in card['papers'].get('papers',[]) for n in p.get('matched_ncts',[])}
    ok=(set(card['ncts'])==allowed and claims<=admitted and (not focused or focused in admitted)
        and linked<=allowed and card['conditions']==scope['conditions'])
    if not ok:
        raise ValueError('Нарушена привязка показания, протокола или статьи к досье.')
    return dict(stage='Область вопроса',passed=True,text='Сверены показание, территория события, дата среза и принадлежность исходов и статей выбранным протоколам.')
