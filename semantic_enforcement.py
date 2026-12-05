"""Executable boundary between semantic constraints, discovery, and dossier inputs."""
from copy import deepcopy
from functools import lru_cache
import re
import semantic_lexicon as lex
from semantic_query import _pattern, legacy_params
def _text(record):
    keys=('name','title','source_conditions','source_keywords','source_title','source_abstract','source_text','conditions','interventions','source_interventions','product_names','mechanisms','classes','targets','modality')
    values=[]
    for key in keys:
        v=record.get(key)
        if isinstance(v,str):values.append(v)
        elif isinstance(v,list):values.extend(x for x in v if isinstance(x,str))
    return ' '.join(values).replace('ё','е')
def product_property_text(record):
    """Own intervention descriptions; indication/prior therapy is a separate domain."""
    rows=record.get('source_intervention_records') or []
    texts=[record.get('name') or '',*(record.get('product_names') or [])]
    for row in rows:
        if not isinstance(row,dict):continue
        texts.extend([row.get('name') or '',*(row.get('otherNames') or []),row.get('description') or ''])
    if not rows:texts.append(record.get('source_title') or record.get('title') or '')
    return ' '.join(v for v in texts if isinstance(v,str))

@lru_cache(maxsize=512)
def aliases(kind,label):
    row=next((r for r in lex.catalog() if r['kind']==kind and r['label']==label),None)
    if row:return tuple(row['aliases'])
    match=next((r for r in lex.mesh()['records'] if r['label']==label),None)
    return tuple([label,*match['aliases']]) if match else (label,)
def _matches(kind,label,text):
    if kind=='modality' and label=='car_t':
        # Regulatory licensed presentations may insert "viable" between CAR+
        # and T cells. Match the literal T-cell wording, never CAR+ NK cells or
        # infer a receptor merely from a genetically modified T-cell product.
        patterns=[_pattern(alias) for alias in aliases(kind,label)]
        patterns.append(r'\bCAR[-‐‑–—\s]+positive\s+(?:viable\s+)?T[-‐‑–—\s]+cells?\b')
        # Explicit receptor expression/transduction in T cells is the same
        # modality even when the regulator does not use a CAR-T abbreviation.
        t_cells=r'\bT[-‐‑–—\s]+cells?(?:\s+(?:product|immunotherapy))?\s+'
        receptor=r'(?:an?\s+)?chimeric\s+antigen\s+receptor\b'
        patterns.extend([
            t_cells+r'(?:that\s+|which\s+)?(?:expressing|express|expresses)\s+'+receptor,
            t_cells+r'transduced\s+with\s+(?:an?\s+)?(?:(?:retroviral|lentiviral|viral)\s+)?vector\s+(?:containing|encoding|expressing)\s+'+receptor,
        ])
        for pattern in patterns:
            for match in re.finditer(pattern,text,re.I):
                prefix=text[max(0,match.start()-45):match.start()]
                if not re.search(r'\b(?:not|no|without|neither|absence of)\s+(?:(?:a|an|any|viable)\s+){0,2}$',prefix,re.I):
                    return True
        return False
    return any(re.search(_pattern(alias),text,re.I) for alias in aliases(kind,label))
def _basic_record_verdict(record,compiled):
    r=compiled['retrieval'];text=_text(record);checks=[];pending=[]
    if record.get('event')=='publication':
        from semantic_predicates import publication_scope_text
        text=publication_scope_text(record)
    property_text=product_property_text(record) if record.get('event')=='regulatory' else text
    property_record=dict(record,title=property_text,source_title=property_text,source_text=property_text,source_conditions=[]) if record.get('event')=='regulatory' else record
    def check(kind,value,ok,basis):checks.append(dict(kind=kind,value=value,passed=bool(ok),basis=basis))
    date_value=record.get('date') or ''
    check('period',{'start':r['start'],'end':r['end']},bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}',date_value) and r['start']<=date_value<=r['end']),'dated_source_event')
    from semantic_predicates import explicit_country,most_specific_modalities
    if record.get('event')=='publication' and not explicit_country(compiled):
        pass # Routing defaults are not evidence of study sites.
    elif record.get('event')!='regulatory':
        locations=set(record.get('countries') or [])
        selected=list(compiled.get('constraints',[]))+[
            row['constraint'] for row in compiled.get('inherited_constraints',[]) if row.get('status')=='inherited']
        together={c['value'] for c in selected if c['kind']=='country' and
                  c.get('match')=='combined' and c['polarity']=='include'}
        check('country',r['countries'],bool(locations.intersection(r['countries'])) and together<=locations,
              'joint_registered_study_locations' if together else 'registered_study_location')
    else:
        check('country',r['countries'],bool(set(record.get('countries') or [])&set(r['countries'])),'regulatory_jurisdiction_not_site_location')
    if r.get('require_results'):
        posted=record.get('source_publication_date') if record.get('event')=='publication' else record.get('source_result_posted') or (record.get('date') if record.get('event')=='trial_results' else '')
        check('availability','published_results',bool(record.get('source_has_results') is not False and (record.get('source_has_results') is True or record.get('event')=='trial_results') and isinstance(posted,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',posted) and posted<=r['end']),'primary_article_results_by_cutoff' if record.get('event')=='publication' else 'source_posted_results_by_cutoff')
    if r['identifiers']:check('trial',r['identifiers'],bool(set([record.get('nct'),*(record.get('source_ncts') or [])])&set(r['identifiers'])),'explicit_registry_identifiers')
    trial_names=r.get('trial_names',[])
    if trial_names:
        acronym=str(record.get('source_acronym') or '').strip()
        titles=[str(record.get(k) or '') for k in ('source_title','source_official_title')]
        matched=[]
        for trial_name in trial_names:
            pattern=r'(?<![\w-])'+re.escape(trial_name)+r'(?![\w-])'
            bound=(acronym.casefold()==trial_name.casefold() if acronym else any(re.search(pattern,v) for v in titles))
            if bound:
                matched.append(trial_name)
        check('trial_name',trial_names,len(matched)==1,'one_distinct_literal_source_trial_acronym_or_title')
        checks[-1]['matched_trial_names']=matched
        if len(matched)==1:
            from semantic_composition import trial_product_mentions
            names=[v['text'] for name,v in trial_product_mentions(compiled['question']) if name==matched[0]]
            if names:
                intervention_names=[v for iv in record.get('source_intervention_records') or [] if isinstance(iv,dict)
                                    for v in [iv.get('name'),*(iv.get('otherNames') or [])] if isinstance(v,str)]
                check('trial_product',names,any(_matches('product',n,v) for n in names for v in intervention_names),
                      'requested_study_has_explicitly_named_intervention')
    constraints=list(compiled.get('constraints',[]))+[
        row['constraint'] for row in compiled.get('inherited_constraints',[]) if row.get('status')=='inherited']
    for constraint in constraints:
        selector=constraint.get('value')
        if constraint.get('kind')!='research_focus' or not isinstance(selector,str) or not selector.startswith('own_trial_dose:'):
            continue
        quantity,unit=selector.split(':',1)[1].split()
        dose=r'(?<![\d.,])'+re.escape(quantity).replace(r'\.',r'[.,]')+r'\s*'+re.escape(unit)+r'(?![\w/])'
        matches=[]
        for intervention in record.get('source_intervention_records') or []:
            if not isinstance(intervention,dict):continue
            names=[intervention.get('name') or '',*(intervention.get('otherNames') or [])]
            # Only the intervention's own name/alias carries dose proof. A
            # description can discuss comparator, prior or planned dosing.
            if len(r['products'])==1 and any(_matches('product',r['products'][0],v) and re.search(dose,v,re.I)
                                            for v in names if isinstance(v,str)):
                matches.append(intervention.get('name'))
        check('own_trial_dose',selector,bool(matches),'dose_in_named_intervention')
    event_class='regulatory' if record.get('event')=='regulatory' else 'clinical'
    check('event_class',r['event_classes'],event_class in r['event_classes'],'source_event_type')
    for condition in r['conditions']:
        check('disease',condition,_matches('disease',condition,text),'registered_condition_or_source_title')
    if r.get('product_logic')=='any' and r['products']:
        check('product_any',r['products'],any(_matches('product',product,text) for product in r['products']),'explicit_complete_alternative_name_not_identity')
    else:
        for product in r['products']:
            check('product',product,_matches('product',product,text),'explicit_complete_name_or_query_alias_not_identity')
    for kind,key in [('mechanism','mechanisms'),('pharmacological_class','classes'),('target','targets')]:
        for label in r[key]:
            if kind in ('mechanism','pharmacological_class'):
                from semantic_source_verification import verify_source_concept
                verdict=verify_source_concept(property_record,kind,label)
                check(kind,label,verdict['passed'],'source_verified_concept')
                checks[-1]['source_verification']=verdict
            else:check(kind,label,_matches(kind,label,property_text),'source_explicit_concept')
    if r['modalities']:
        choices=[]
        bispecific_proof=None
        for modality in most_specific_modalities(r['modalities']):
            if modality=='bispecific_antibody':
                from semantic_predicates import bispecific_intervention_evidence
                bispecific_proof=bispecific_intervention_evidence(record)
                yes=bool(bispecific_proof)
            else:
                yes=_matches('modality',modality,property_text)
            if (modality=='car_t' and record.get('event')=='regulatory'
                    and (record.get('source_regulatory_proof') or {}).get('schema')=='fda-original-approval-proof/1'):
                # FDA admission has reconstructed these properties from original
                # bytes. A generic alias in prior therapy or a mixed NK/T passage
                # cannot override an unresolved own-product modality proof.
                properties=(record.get('source_properties') or {}).get('modalities') or []
                yes=any(p.get('value')=='car_t' and p.get('status')=='verified' for p in properties if isinstance(p,dict))
            if modality=='cell':yes=yes or record.get('kind')=='cell'
            if modality=='molecule':yes=yes or (record.get('kind')=='molecule' and not re.search(r'\b[a-z]+mab\b',property_text,re.I))
            if modality=='antibody':yes=yes or bool(re.search(r'\b[a-z]{3,}(?:mab|bart|mig|tug)\b',property_text,re.I))
            # The payload-bearing INN is kept whole; naked trastuzumab is not ADC.
            if modality=='adc':yes=yes or bool(re.search(r'\b[a-z]{3,}mab\s+(?:deruxtecan|emtansine|vedotin|govitecan|ozogamicin|tesirine|mafodotin)\b',property_text,re.I))
            choices.append(yes)
        check('modality',r['modalities'],any(choices),'source_modality_or_complete_qualified_INN')
        if bispecific_proof:checks[-1]['source_evidence']=bispecific_proof
    actual_phase=(record.get('phase') or '').split(' / ')
    if r['phases'] and record.get('event')!='regulatory':
        check('phase',r['phases'],bool(set(actual_phase)&set(r['phases'])),'registered_phase')
    for combination in r.get('phase_combinations',[]):
        if record.get('event')!='regulatory':check('combined_phase',combination,set(actual_phase)==set(combination),'exact_combined_phase')
    if r['date_field']=='result_posted':
        check('date_semantic','results_posted',record.get('event')=='trial_results','event_type')
    elif r['date_field']=='approval_date':
        check('date_semantic','approved',record.get('event')=='regulatory','event_type')
    elif r['date_field']=='first_posted':
        check('date_semantic','first_posted',record.get('event')=='trial_first','event_type')
    for exclusion_index,excluded in enumerate(r['exclusions']):
        kind,value=excluded['kind'],excluded['value']
        if kind=='market_country' and record.get('event')=='publication':
            # A requested licensing/market territory is an outstanding business
            # obligation, not evidence about the locations of trial patients.
            # Preserve both the normalized predicate and its original ledger;
            # no publication establishes the requested rights/jurisdiction.
            original=[deepcopy(c) for c in compiled.get('constraints',[])
                      if c.get('kind')==kind and c.get('value')==value
                      and c.get('polarity','include')=='exclude']
            inherited=[deepcopy(c) for c in compiled.get('inherited_constraints',[])
                       if c.get('status')=='inherited'
                       and (c.get('constraint') or {}).get('kind')==kind
                       and (c.get('constraint') or {}).get('value')==value
                       and (c.get('constraint') or {}).get('polarity','include')=='exclude']
            obligation=dict(id='publication-market-exclusion:'+str(exclusion_index),kind=kind,value=deepcopy(value),
                polarity='exclude',status='deferred_to_commercial_review',assessment='not_assessed',
                jurisdiction_verified=False,rights_verified=False,
                constraint=deepcopy(excluded),original_constraints=original,inherited_constraints=inherited,
                interpretation_hash=compiled['interpretation_hash'],
                source_record=dict(event='publication',source_record_id=record.get('source_record_id'),
                                   url=record.get('url'),source_snapshot_sha256=record.get('source_snapshot_sha256')))
            pending.append(obligation)
            check('exclude_'+kind,value,True,'not_a_clinical_study_site_predicate')
            checks[-1].update(status='not_applicable',obligation_id=obligation['id'],
                              commercial_assessment='not_assessed',jurisdiction_verified=False)
            continue
        # Negation needs a known predicate. Missing reference data and an absent
        # name are not evidence that a source excludes a clinical property.
        found=None;verification=None;disjoint_proof=None
        if kind=='country':
            observed=record.get('countries') or []
            if observed and (record.get('event')!='publication' or record.get('source_countries_complete') is True):
                found=value in observed
            elif value in observed:found=True
        elif kind=='phase':
            known_phases={'EARLY_PHASE1','PHASE1','PHASE2','PHASE3','PHASE4','NA'}
            if actual_phase and set(actual_phase)<=known_phases:found=bool(set(value)&set(actual_phase))
        elif kind in ('mechanism','pharmacological_class'):
            from semantic_source_verification import verify_source_concept
            verification=verify_source_concept(property_record,kind,value)
            if verification['passed']:found=True
        elif kind in ('disease','product','target','modality'):
            if _matches(kind,value,property_text if kind in ('target','modality') else text):found=True
            elif kind=='modality' and record.get('event')=='regulatory' and len(record.get('source_intervention_records') or [])==1:
                from semantic_predicates import disjoint_modality
                from semantic_candidate_scope import _modalities
                native=record['source_intervention_records'][0]
                positive=set();evidence=[]
                if isinstance(native,dict):
                    names=[v for v in [native.get('name'),*(native.get('otherNames') or [])] if isinstance(v,str) and v]
                    positive,evidence=_modalities(dict(names=names,description=native.get('description') or '',source_path='source_intervention_records[0]'))
                if disjoint_modality(value,positive):
                    found=False
                    disjoint_proof=dict(basis='source_bound_disjoint_primary_modality',positive_modalities=sorted(positive),
                                        source_locator='source_intervention_records[0]',evidence=evidence)
        check('exclude_'+kind,value,found is False,'source_explicit_exclusion' if found is not None else 'source_exclusion_unknown')
        checks[-1]['status']='verified' if found is False else 'rejected' if found is True else 'unknown'
        if verification is not None:checks[-1]['source_verification']=verification
        if disjoint_proof is not None:checks[-1]['disjoint_modality_proof']=disjoint_proof
    result=dict(passed=all(c['passed'] for c in checks),checks=checks,
                interpretation_hash=compiled['interpretation_hash'])
    if pending:result['pending_obligations']=pending
    return result
def record_verdict(record,compiled):
    from semantic_predicates import verify_record_scope
    return verify_record_scope(record,compiled)

def trial_comparison(record):
    """Describe independently admitted cohorts without inventing a head-to-head contrast."""
    c=record.get('semantic_query') or {}
    if c.get('analysis',{}).get('intent')!='comparison':return None
    r=c.get('retrieval') or {}
    subjects=r.get('trial_names') or r.get('identifiers') or []
    if len(subjects)<2:return None
    lanes=[]
    for subject in subjects:
        ids=set()
        for item in record.get('items') or []:
            verdict=item.get('semantic_scope') or {}
            if not verdict.get('passed'):continue
            name_matches=any(subject in test.get('matched_trial_names',[]) for test in verdict.get('checks',[]))
            if (item.get('nct')==subject or name_matches) and item.get('nct'):ids.add(item['nct'])
        lanes.append(dict(subject=subject,source_verified_protocols=sorted(ids),
                          status='source_records_admitted' if ids else 'no_admitted_protocol'))
    from trial_publication_lanes import overall_survival,pairs,primary_report,registry_lanes
    bindings=pairs(c)
    pub=(record.get("publication_evidence") or {})
    admitted={row.get("event_id") for row in record.get("items") or [] if row.get("event")=="publication"}
    passages=[]
    known_lanes=registry_lanes(record)
    for lane in lanes:
        findings=[];papers=[];effects=[]
        for article in pub.get("accepted") or []:
            source=article["record"]
            if (lane["subject"] not in bindings or source.get("source_paired_trial")!=lane["subject"]
                    or source.get("event_id") not in admitted or len(source.get("source_ncts") or [])!=1
                    or pub.get("interpretation_hash")!=c.get("interpretation_hash")
                    or not article.get("scope_verification",{}).get("passed")):continue
            locator=known_lanes.get(lane["subject"],{})
            if not primary_report(article,locator.get("nct"),locator.get("enrollment")):
                lane.setdefault("other_linked_publications",[]).append(dict(pmid=article["pmid"],nct=source["source_ncts"][0]))
                continue
            papers.append(dict(pmid=article["pmid"],nct=source["source_ncts"][0]))
            findings.extend(overall_survival(article))
            for observation in article.get("observations") or []:
                value=observation.get("value") or {}
                if observation.get("kind")=="contrast" and (observation.get("extraction") or {}).get("endpoint_definition_source"):
                    effect = dict(pmid=article["pmid"], nct=source["source_ncts"][0], drug=source["name"],
                        endpoint=value["endpoint"], measure=value["measure"], estimate=value["estimate"], ci_low=value["ci_low"],
                        ci_high=value["ci_high"], ci_pct=value["ci_pct"], between_study_effect=False)
                    counts = value.get("source_reported_arm_counts") or {}
                    follow = counts.get("reported_follow_up") or {}
                    if follow.get("summary") == "median" and follow.get("unit") in {"months","years","weeks","days"}:
                        effect["follow_up"] = {"median": follow["value"], "unit": follow["unit"]}
                    effects.append(effect)
        if papers:lane["source_verified_publications"]=papers
        if effects and not findings:
            lane["within_study_effects"]=effects
            for effect in effects:
                def decimal(v):return str(v).replace(".",",").removesuffix(",0")
                passages.append(f"{lane['subject']} ({effect['nct']}, PMID {effect['pmid']}) — {effect['drug']}, "
                    f"{effect['measure']} {decimal(effect['estimate'])}, {decimal(effect['ci_pct'])}% ДИ "
                    f"{decimal(effect['ci_low'])}–{decimal(effect['ci_high'])} относительно контрольной группы собственного испытания.")
                passages.append("Первичный исход этого исследования — "+effect['endpoint']+".")
                if effect.get("follow_up"):
                    follow = effect["follow_up"]
                    unit = {"months":"мес.","years":"г.","weeks":"нед.","days":"дн."}[follow["unit"]]
                    passages.append(f"Медиана наблюдения {decimal(follow['median'])} {unit}")
        if findings:
            lane["publication_survival_medians"]=findings
            for finding in findings:
                def fmt(value):return str(value).replace(".",",")
                total=finding["reported_arm_sizes"]
                numbers=(" (n="+str(total[0])+" и "+str(total[1])+")") if len(total)==2 else ""
                cohort={"intention-to-treat population":"ITT","patients without brain metastases":"пациенты без метастазов в головном мозге",
                        "final analysis":"финальный анализ"}.get(finding["analysis_population"].lower(),"набор пациентов указан в источнике")
                population=finding.get('population_quote') or ''
                control=finding.get('control_definition') or finding['control']
                passages.append(f"{lane['subject']} ({finding['nct']}, PMID {finding['pmid']}, {cohort}) — медиана общей выживаемости "
                                f"{fmt(finding['active_median'])} мес. для {finding['product']} и {fmt(finding['control_median'])} мес. в группе сравнения — {control}{numbers}." + (f" Популяция по первоисточнику — «{population}»." if population else ''))
    covered=sum(bool(lane['source_verified_protocols']) for lane in lanes)
    covered_papers=sum(bool(lane.get('source_verified_publications')) for lane in lanes)
    return dict(lanes=lanes,covered_subjects=covered,subjects_with_primary_publications=covered_papers,total_subjects=len(subjects),
                comparison_basis='distinct_studies',between_study_nnt=None,
                head_to_head_superiority=None,investment_ranking=None,
                summary=('Исследования '+', '.join(subjects)+' проверены раздельно. '
                         'Протоколы с допустимой версией источника найдены для '+str(covered)+' из '+str(len(subjects))+'. '+
                         ('Первичные публикации проверены для '+str(covered_papers)+' из '+str(len(subjects))+'. ' if covered_papers else '')+
                         'Для оценки превосходства и NNT одного препарата относительно другого требуется допустимое сравнительное основание. '
                         'Сопоставление опубликованных результатов отдельных исследований его не устанавливает.' +
                         (' '+' '.join(passages) if passages else '') +
                         (' Для NNT нужен абсолютный риск в сопоставимых группах на одном заданном сроке. '
                          'Пара HR из раздельных испытаний этих рисков не определяет.'
                          if len(lanes) >= 2 and all(lane.get('within_study_effects') for lane in lanes)
                          and re.search(r'\bnnt\b', c.get('question', ''), re.I) else '') +
                         (' Приоритет локализации по этим медианам определить нельзя. Нужны данные о доступной популяции, цене, затратах и правах в России.' if any(lane.get('publication_survival_medians') for lane in lanes) and 'RU' in (r.get('market_countries') or []) and re.search('локализац|locali[sz]ation',c.get('question',''),re.I) else '')))


def enforce_items(record):
    x=deepcopy(record);compiled=x.get('semantic_query')
    if not compiled:return x
    if compiled['status']!='admitted':raise ValueError('Semantic scope is not admitted')
    accepted=[];excluded=[]
    for row in x.get('items') or []:
        verdict=record_verdict(row,compiled)
        if verdict['passed']:accepted.append(dict(row,semantic_scope=verdict))
        else:excluded.append(dict(event_id=row.get('event_id'),nct=row.get('nct'),name=row.get('name'),verdict=verdict,record=row))
    x['items']=accepted
    retained={v.get('event_id') for v in accepted}
    x['event_ledger']=[v for v in x.get('event_ledger',[]) if v.get('event_id') in retained]
    x['semantic_screening']=dict(schema='semantic-screening/1',interpretation_hash=compiled['interpretation_hash'],
        examined=len(accepted)+len(excluded),admitted=len(accepted),excluded=excluded,
        scope='source-record screening; product identity and outcome attribution require downstream verification')
    if excluded:x.setdefault('notes',[]).append('Исключено '+str(len(excluded))+' записей с неподтверждённым соответствием ограничениям; исходные записи и причины сохранены.')
    return x
def admit_retrieval_protocols(record,cancelled=None):
    """Fetch exact newly discovered NCTs, then use the existing registry validator.

    A publication or national hyperlink is never relabelled as a trial result.
    The validated CT.gov source must independently pass scope and dates.
    """
    import query_registry_id
    x=deepcopy(record);compiled=x.get('semantic_query')
    if not compiled or compiled['status']!='admitted':return x
    requested_ncts=set(compiled['retrieval'].get('identifiers') or [])
    seen={v.get('nct') for v in x.get('items',[]) if v.get('nct')};found=[]
    for candidate in (x.get('retrieval_evidence') or {}).get('candidates',[]):
        if candidate.get('identifier_conflicts'):continue
        for ns,values in (candidate.get('identifiers') or {}).items():
            if ns.lower() not in ('nct','clinicaltrials.gov','ctgov'):continue
            for value in values:
                if re.fullmatch(r'NCT\d{8}',value,re.I) and (not requested_ncts or value.upper() in requested_ncts) and value.upper() not in seen and value.upper() not in found:found.append(value.upper())
    maximum={'fast':5,'full':20,'deep':40}[x.get('speed','full')]
    if cancelled and cancelled():
        import research_jobs
        raise research_jobs.Cancelled('Cancelled before registry admission')
    selected=found[:maximum];deferred=found[maximum:]
    receipt=dict(schema='retrieval-registry-admission/1',requested=selected,deferred=deferred,
                 reason='Explicit per-run source verification budget; deferred protocols are retained',added_events=0)
    if selected:
        params=legacy_params(compiled)
        params['text']=compiled['retrieval']['conditions'][0] if compiled['retrieval']['conditions'] else ''
        extra=dict(id=x['id'],question=x['question'],speed=x.get('speed'),phases=compiled['retrieval']['phases'],semantic_query=deepcopy(compiled))
        # Supplying parent params preserves exactly the compiler's declared dates/geography.
        query_registry_id.lookup(extra,params,selected,dict(params=params,query_spec=x.get('query_spec',{})))
        existing={v.get('event_id') for v in x.get('items',[])}
        added=[v for v in extra.get('items',[]) if v.get('event_id') not in existing]
        x.setdefault('items',[]).extend(added);x.setdefault('event_ledger',[]).extend(v for v in extra.get('event_ledger',[]) if v.get('event_id') not in existing)
        receipt.update(added_events=len(added),registry_report=extra.get('direct_registry'),source_coverage=extra.get('source_coverage'))
        x.setdefault('notes',[]).extend(extra.get('notes',[]))
    x['retrieval_admission']=receipt
    return x
