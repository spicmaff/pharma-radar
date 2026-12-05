"""Per-intervention decision ledger for the public research pilot."""
import concurrent.futures as cf
from collections import Counter
import hashlib,json,os,re,time,uuid,threading,traceback,unicodedata
from pathlib import Path
from functools import lru_cache
import store,query_engine,decision_context,decision_metric_coverage,decision_depth,research_jobs
from copy import deepcopy
from quality_check import digest
ROOT=store.DATA/'decisions-v5'
QUEUE=cf.ThreadPoolExecutor(max_workers=2)
IO=cf.ThreadPoolExecutor(max_workers=5)
CLINICS=cf.ThreadPoolExecutor(max_workers=4)
JOBS={};LOCK=threading.RLock()
VERSION='v6.1-rc.1'
CACHE_MODULES = {
    'trial': ('decision_clinic.py', 'clinical_arm_scope.py', 'clinical_review12.py', 'clinical_registry_results.py'),
    'papers': ('decision_hub.py', 'decision_papers.py', 'decision_bulk.py', 'decision_lit_search.py', 'decision_lit_depth.py', 'decision_protocol_papers.py',
               'fixtures/protocol_publications.json', 'quality_literature.py', 'decision_context.py', 'query_indications.py'),
}

@lru_cache(maxsize=None)
def cache_method(section):
    base = Path(__file__).parent
    return digest([section, {name: hashlib.sha256((base/name).read_bytes()).hexdigest()
                             for name in CACHE_MODULES[section]}])

@lru_cache(maxsize=1)
def method_manifest():
    from dossier_evidence import SCHEMA
    files = ('decision_hub.py','decision_geo.py','query_events.py','query_engine.py','query_registry_id.py','query_scan.py',
             'query_fda.py','query_live.py','national14.py','cn14.py','fast_gate.py','decision_policy_v2.py',
             'dossier_evidence.py','decision_integrity.py','decision_industry.py','review12.py','review14.py','decision_econ.py',
             'indication_economics.py','economics_ext.py','procurement12.py','fixtures/ru_indication_cases.json',
             'fixtures/active_moiety_aliases.json','fixtures/regulatory_notice_mirrors.json',
             'decision_export.py','decision_audit.py','decision_metric_coverage.py','fixtures/fda_indication_labels.json',
             'clinical_intelligence.py','clinical_registry_results.py','clinical_statistics.py',
             'clinical_criterion_requirements.py','clinical_intelligence_report.py',
             'decision_context.py','decision_depth.py','decision_quantitative.py','decision_eu_registry.py','ask_runtime.py','ask_model.mjs',
             'relay15.py','query_indications.py','static/decisions.js',
             'commercial_intelligence.py','commercial_bridge.py','commercial_methods.py','commercial_evidence.py',
             'fixtures/commercial_sources.json','commercial_context.py','fixtures/commercial_candidate_context.json',
             'commercial_portfolio.py','fixtures/commercial_history.json','economics_ledger.py','price_bridge.py','decision_audit.py','lab_capabilities.py','lab_method_guides.py','lab_obligations.py','decision_lab.py','bounded_outcomes.py')
    base = Path(__file__).parent
    files=tuple(dict.fromkeys(files+('unified_decision.py','science_runtime.py','semantic_query.py','semantic_lexicon.py','semantic_enforcement.py','semantic_source_verification.py','semantic_candidate_scope.py','publication_evidence_runtime.py','semantic_predicates.py','semantic_composition.py','schemas/semantic-query-v1-legacy.json','integration_research.py','research_jobs.py','normalization_runtime.py','semantic_models.py','semantic_embedding_worker.py','semantic_query_model.mjs','schemas/semantic-query-v1.json','fixtures/semantic_query/mesh2026.json.gz','fixtures/biomedical_runtime/rxnorm_olaparib_1597582.json')))
    files=tuple(dict.fromkeys(files+('source_snapshot_store.py', 'native_research.py', 'regulatory_admission.py', 'retrieval_coverage/fda_events.py', 'retrieval_coverage/registries.py', 'retrieval_coverage/transport.py', 'pharma_orchestra/backends.py', 'pharma_orchestra/engine.py', 'static/research_tools.js', 'publication_evidence_runtime.py', 'semantic_composition.py', 'semantic_predicates.py', 'schemas/semantic-query-v1-legacy.json', 'fixtures/semantic_query/legacy-compiler-v1.0.json', 'requirements-regulatory.txt', 'query_history.py', 'static/ask.js', 'scientific_source_export.py', 'dossier_export.py', 'static/app.js', 'execution_summary.py', 'execution_availability.py', 'static/execution.js', 'static/execution.css')))
    files=tuple(dict.fromkeys(files+('clinical_effect_context.py','agent_research.py',
        'agent_capability_registry.py','agent_observer.py','planning/agent_capability_registry.json',
        'schemas/agent-capability-registry.schema.json','schemas/agent-research.schema.json')+
        tuple('pharma_orchestra/'+p.name for p in sorted((base/'pharma_orchestra').glob('*.py')))))
    files=tuple(dict.fromkeys(files+('publication_context.py','publication_observations.py','semantic_dates.py',
                                    'historical_forecast.py','historical_forecast_runtime.py','historical_forecast_extraction.py')))
    files=tuple(dict.fromkeys(files+('publication_reported_observations.py', 'company_research_profile.py', 'source_company_kb.py', 'schemas/company-research-profile-v1.json', 'fixtures/research_profiles/izvarino.json', 'fixtures/semantic_query/bounded-direction-lexicon-v1.json', 'fixtures/semantic_query/ncbi-gene-2346-20261204.json')))
    files += ('result_dossier_service.py','result_dossier_admission.py','result_dossier_contract.py',
              'result_dossier_render.py','dossier_information.py','dossier_information_render.py',
              'dossier_search_coverage.py','dossier_next_steps.py','static/dossier_information.js',
              'static/decisions.css','static/index.html','label_course.py',
              'fixtures/course_labels/catalog.json','fixtures/course_labels/761115s058lbl.pdf','ema_regulatory_context.py')
    inputs = {f: hashlib.sha256((base/f).read_bytes()).hexdigest() for f in files}
    sections = {s: cache_method(s) for s in CACHE_MODULES}
    return dict(schema=SCHEMA,release=VERSION,files=inputs,sections=sections,hash=digest([VERSION,SCHEMA,inputs,sections]))

def cache_file(section, key):
    return ROOT/'cache'/section/(digest([cache_method(section), key])+'.json')
PHASE_ORDER={'PHASE3':3,'PHASE2':2,'PHASE1':1}
def save(path,val):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    t=path.with_name('.'+path.name+uuid.uuid4().hex)
    with open(t,'w',encoding='utf-8',opener=lambda p,f:os.open(p,f,0o600)) as h:json.dump(val,h,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    os.replace(t,path)
def papers_cacheable(value):
    search=value.get('search') or {}
    return value.get('status') in ('ok','empty','bounded_empty','registry_only') and search.get('complete') is not False

def cached(section,key,fn,*,mark_source=False):
    f=cache_file(section,key)
    if f.exists() and time.time()-f.stat().st_mtime<86400:
        prev=json.loads(f.read_text())
        if (papers_cacheable(prev) if section=='papers' else not prev.get('error')):
            return dict(prev,delivery='disk_cache') if mark_source else prev
    val=fn()
    if val and not val.get('error') and (section!='papers' or papers_cacheable(val)):
        save(f,val)
    return dict(val,delivery='individual_search') if mark_source else val
def norm(s):
    s=unicodedata.normalize('NFKC',str(s)).strip()
    s=re.sub(r'^(drug|biological|intervention)\s*:\s*','',s,flags=re.I)
    s=re.sub(r'\s+',' ',s)
    return re.sub(r'\s+\((?:EV|NR)\)$','',s,flags=re.I).strip()
def components(s,kind):
    if kind=='cell':return [norm(s)]
    s=norm(s)
    if re.fullmatch(r'[a-zA-Z]{5,}/[a-zA-Z]{5,}',s):return s.split('/')
    if re.match(r'^[A-Z]{2,6}\d{3,}',s) and ' and ' in s:return s.split(' and ')
    return [s]
@lru_cache(maxsize=1)
def _alias_records():
    path = Path(__file__).parent/'fixtures'/'active_moiety_aliases.json'
    return json.loads(path.read_text(encoding='utf-8'))

def identify(items, as_of=None, *, query=None, normalizer=None):
    if normalizer is not None:
        from biomedical_normalization.search_bridge import identify_items
        result = identify_items(items, normalizer, as_of=as_of, query=query, outside=decision_context.reason_outside)
        return result["groups"], result["skipped"], result["links"]
    aliases = {(row['kind'], alias.casefold()): row for row in _alias_records()
               if as_of and row['available_by'] <= as_of for alias in row['aliases']}
    groups={};skip=[];links=[]
    for i,a in enumerate(items):
        if query:
            reason=decision_context.reason_outside(a,query)
            if reason:
                skip.append(dict(index=i,label=a.get('name'),reason=reason));continue
        vals=a.get('interventions') or a.get('product_names') or [a['name']]
        for raw in vals:
            if decision_context.non_product(raw):
                skip.append(dict(index=i,label=raw,nct=a.get('nct'),event_id=a.get('event_id'),reason='intervention_description'))
                continue
            for v in components(raw,a.get('kind')):
                v=norm(v)
                dose=decision_context.dose_level(v) if query else None
                if dose:v=dose[0]
                if not v or re.fullmatch(r'placebos?|saline|no intervention|standard of care|vehicle|sham',v,re.I):
                    skip.append(dict(index=i,label=raw,reason='control'));continue
                record = aliases.get((a.get('kind'), v.casefold())) if v == norm(raw) else None
                if record:
                    v = record['name']
                key=(v.casefold(),a.get('kind'))
                z=groups.setdefault(key,dict(key=digest(key)[:18],name=v,kind=a['kind'],aliases=[],indices=[]))
                if record:
                    z['identity_evidence'] = record
                if dose:
                    level=dict(name=raw,level=dose[1],nct=a.get('nct'),index=i)
                    if level not in z.setdefault('dose_levels',[]):z['dose_levels'].append(level)
                if raw not in z['aliases']:z['aliases'].append(raw)
                if i not in z['indices']:z['indices'].append(i)
                links.append([i,raw,z['key']])
    return list(groups.values()),skip,links
def study_hint(items,nct):
    versions = sorted({(x.get('source_version') or '', x.get('source_snapshot_sha256') or '')
                       for x in items if x.get('nct')==nct and (x.get('source_version') or x.get('source_snapshot_sha256'))})
    return digest(versions) if versions else None

def getstudy(nct,end,version_hint=None):
    import decision_clinic
    try:
        args=(nct,end,version_hint) if version_hint else (nct,end)
        return cached('trial',list(args),lambda:decision_clinic.fetch(*args))
    except (research_jobs.Cancelled,research_jobs.Paused):raise
    except Exception:return dict(error='Сбой чтения реестра',nct=nct)
def failed(reason):
    return dict(text=reason,review='Вывод не допущен. Требуется повторная проверка источников.',metrics={},sources=[],status='unavailable')
def checked(fn,*args):
    try:
        research_jobs.checkpoint()
        return fn(*args)
    except (research_jobs.Cancelled,research_jobs.Paused):raise
    except Exception:
        traceback.print_exc()
        return failed('Источник или расчёт временно недоступен.')
def uniq(items):return list(dict.fromkeys(i for i in items if i))
def role_for(study,aliases,name):
    wanted={norm(x).casefold() for x in [name]+aliases if x == name or len(components(x, 'molecule')) == 1}
    rr=[v for v in study.get('interventions',[]) if norm(v.get('name','')).casefold() in wanted]
    roles=uniq(str(v.get('role','')) for v in rr)
    return ' / '.join(roles) or 'unknown'
def isolated(s,name):
    return not any(x in name.lower() for x in [' and ',' + ',' / ']) and len(s.get('interventions',[]))==1
def reviewers(z,events,studies,clin,papers,industry,econ):
    checks=[]
    def test(k,ok,yes,no):checks.append(dict(stage=k,passed=bool(ok),text=yes if ok else no))
    identity_names = {norm(n).casefold() for n in (z.get('identity_evidence') or {}).get('aliases', [z['name']])}
    test('Идентификация',all(any(norm(v).casefold() in identity_names for v in components(a,z['kind'])) for a in z['aliases']),'Имена сверены с исходными записями.','Название требует ручной сверки.')
    test('Регистры',all(s.get('nct')==n and not s.get('error') for n,s in studies.items()) and studies,'Номера сопоставлены с протоколами.','Есть неполные протоколы или только регуляторное событие.')
    test('Клиника',any(v.get('primary') for v in clin),'Найдена первичная точка. Уровень вывода ограничен протоколом.','Численная оценка эффекта не допущена без первичных данных.')
    test('Литература',any(a.get('url') and a.get('date') for a in papers.get('papers',[])),'Есть датированные публикации. Повторы NCT не считаются репликациями.','Нет доступной привязанной публикации в выборке.')
    test('Конкуренты',industry.get('competition',{}).get('metrics',{}).get('peer_count'),'Возможные сопоставления проверены отдельно от компонентов схемы.','Сопоставимый конкурент не подтверждён.')
    test('Права',industry.get('rights',{}).get('metrics',{}).get('rf_fto') is True,'Доступность прав подтверждена.','Зарубежный патент не устанавливает свободу действий в РФ.')
    test('Производство',industry.get('production',{}).get('metrics',{}).get('site_confirmed') is True,'Площадка подтверждена.','Без подтверждения площадки нельзя разрешать запуск.')
    test('Рынок РФ',econ.get('quality',{}).get('verified_market') is True,'Проверен рынок.','Популяция заболевания не равна целевой когорте.')
    test('Финансирование',econ.get('quality',{}).get('verified_funding') is True,'Подтверждено финансирование.','Государственные поступления не включены как гарантия.')
    test('Экономика',bool(econ.get('scenarios')) and all(r.get('revenue') is not None and r['revenue']>=0 for r in econ['scenarios']),'Сценарная выручка неотрицательна. Она не подтверждает прибыльность.','Не удалось сверить весь набор сценариев.')
    return checks
def litname(name):
    m=re.fullmatch(r'[A-Z]{2,6}\d{3,} \(([a-z]{5,})\)',name)
    if m:return m[1]
    name=re.sub(r'\b(?:injectable product|s\.c\. injection)\s*$','',name,flags=re.I)
    return re.sub(r'\s+',' ',re.sub('[^a-zA-Z0-9 -]+',' ',name)).strip()
def searchpapers(name,ncts,conditions,end,scope=None):
    import decision_papers as pub
    term=litname(name)
    p=pub.analyze(term,ncts,conditions,end,scope=scope) if scope else pub.analyze(term,ncts,conditions,end)
    p['term']=term
    if not scope and p['status'] in ('invalid','unavailable') and ncts:
        from quality_literature import lookup
        trials=uniq(ncts)[:3]
        found={};checks=[]
        for trial in trials:
            v=lookup(trial,end)
            checks.append(dict(nct=trial,status=v['status'],provider=v['provider']))
            for paper in v.get('papers',[]):
                row=found.setdefault(paper['pmid'],dict(paper,matched_ncts=[]))
                row['matched_ncts'].append(trial)
        p['protocol_search']=checks
        if found:
            pubs=sorted(found.values(),key=lambda row:row['date'],reverse=True)[:10]
            p.update(status='registry_only',provider=' / '.join(uniq(c['provider'] for c in checks)),text='Поиск по номерам исследований · '+str(len(checks))+' из '+str(len(uniq(ncts)))+'. Прямая связь с продуктом не подтверждена.',review='Нужна сверка роли препарата и состава схемы. Статьи по протоколу не повышают балл отдельного компонента.',papers=pubs,sources=pubs)
        else:
            p['review']+=' Сверено протоколов · '+str(len(checks))+'. Без ответа · '+str(sum(c['status']=='unavailable' for c in checks))+'.'
    return p
from agent_observer import dossier_scope
@dossier_scope
def make(z,items,db,end,gate=None,*,scope=None,batch_papers=None,adaptive=True,model_budget=None,source_sections=None,normalization=None,publication_evidence=None,regulatory_coverage=None):
    import decision_clinic as dc,decision_papers as pub,decision_industry as ind,decision_econ as eco,decision_policy_v2 as pol
    events=[items[i] for i in (scope['indices'] if scope else z['indices'])];name=z['name']
    ncts=scope['ncts'] if scope else uniq(r.get('nct') for r in events)
    studies={k:db[k] for k in ncts}
    with R.step('cohort',name):
        conditions=scope['conditions'] if scope else uniq(c for v in [*studies.values(),*events] for c in (v.get('conditions') or []))
        roles={k:'unknown' if scope and scope['cohort_status'][k]=='registry_unavailable' else
               role_for(s,[*(z.get('identity_evidence') or {}).get('aliases',[]),*z['aliases'],
                           *((scope or {}).get('protocol_names',{}).get(k) or [])],name) for k,s in studies.items()}
    kind='antibody' if z['kind']=='molecule' and re.search(r'mab\b',name,re.I) else z['kind']
    with R.step('clinical',name) as observed:
        clinical=[]
        for k,s in studies.items():
            identity_names = {norm(x).casefold() for x in (z.get('identity_evidence') or {}).get('aliases', [name])}
            matches = [v['name'] for v in s.get('interventions',[]) if norm(v.get('name','')).casefold() in identity_names]
            local=(scope or {}).get('protocol_names',{}).get(k) or matches
            target=local[0] if len(local)==1 else name
            c=failed('Сведения протокола недоступны на дату среза.') if s.get('error') or (scope and scope['cohort_status'][k]=='registry_unavailable') else checked(dc.summarize,s,target)
            if scope:
                c['cohort_status']=scope['cohort_status'][k]
                if c['cohort_status'] in ('mixed_indications','cohort_unverified'):
                    note='Таблицы описывают протокол в целом. Исходы для отдельной когорты запрошенного показания не выделены.'
                    c['text']=note+' '+c['text']
                    c['review']=note+' '+c['review']
                    obs=c.get('registry_observations')
                    if obs:obs['scope_note']=note+' '+(obs.get('scope_note') or '')
            if c.get('status')=='unavailable':observed['miss']=True
            c.update(nct=k,target_name=target,role=roles[k],conditions=s.get('conditions',[]),phase=s.get('phase'),
                     enrollment=s.get('enrollment'),enrollment_type=s.get('enrollment_type') or None,
                     status_trial=s.get('status'),sponsor=s.get('sponsor'))
            clinical.append(c)
    is_regimen=bool(scope and scope['candidate']['identity_class']=='regimen')
    protocol_checks={n:s['protocol_integrity'] for n,s in studies.items() if s.get('protocol_integrity')}
    admitted=[c for c in clinical if c['nct'] not in protocol_checks and not is_regimen and (not scope or scope['cohort_status'][c['nct']]=='in_scope')]
    admitted_ncts={c['nct'] for c in admitted}
    competitors=uniq(v for c in admitted for v in c.get('comparators',[]) if isinstance(v,str) and norm(v).casefold()!=name.casefold())
    short=gate and not gate['deep']
    skipped=dict(failed('FAST · '+gate['reason']+'. Внешний поиск отложен. Для проверки запустите полный режим.'),status='skipped',papers=[]) if short else None
    if short:R.skip('papers','rights','cmc','competitors','regulatory')
    if short:
        papers=skipped
    elif batch_papers is not None:
        papers=R.call('papers',name,dict,batch_papers)
    elif scope:
        papers=R.call('papers',name,checked,lambda:cached('papers',decision_context.papers_key(scope),
                     lambda:searchpapers(name,ncts,conditions,end,scope=scope),mark_source=True))
    else:
        papers=R.call('papers',name,checked,cached,'papers',[name,ncts,conditions,end],lambda:searchpapers(name,ncts,conditions,end))
    from decision_integrity import cross_name
    if source_sections is not None and 'industry' in source_sections:
        industry,economics=deepcopy(source_sections['industry']),deepcopy(source_sections['economics'])
    else:
        industry={d:dict(skipped) for d in ['regulatory','rights','production','competition']} if short else R.call('regulatory',name,checked,ind.analyze,cross_name(name),kind,conditions,competitors,end)
        if 'regulatory' not in industry:industry={d:failed('Нет доступа к отраслевым сведениям.') for d in ['regulatory','rights','production','competition']}
        requested_market=(((scope or {}).get('query') or {}).get('semantic_query') or {}).get('retrieval',{}).get('market_countries',['RU'])
        if requested_market==['RU']:
            economics=R.call('economics',name,checked,eco.analyze,name,conditions,kind,None,[n for n in ncts if n in admitted_ncts],end)
        else:
            economics=dict(failed('Нет подтверждённых экономических входов для запрошенного рынка; российские предпосылки не перенесены.'),requested_markets=requested_market,status='unavailable')
        if source_sections is not None:
            source_sections.update(industry=deepcopy(industry),economics=deepcopy(economics))
    if adaptive and scope and scope['query']['mode'] in ('full','deep'):
        original_sections=dict(industry=deepcopy(industry),economics=deepcopy(economics))
    checks=reviewers(z,events,studies,admitted,papers,industry,economics)
    for n,issue in protocol_checks.items():
        checks.append(dict(stage='Подтверждение проведения',passed=False,nct=n,text=issue['message'],source=issue['source_url']))
    with R.step('decision',name):
        def eligible_event(event,ix):
            if scope and not event.get('nct') and event.get('event')=='regulatory' and scope['query']['indication']:
                return scope['sources'][ix]['indication_basis']=='condition'
            return not event.get('nct') or event['nct'] in admitted_ncts
        relevant_events=[v for ix,v in enumerate(events) if eligible_event(v,ix)]
        context,metrics,triage=judge(z,relevant_events,admitted,papers,industry,economics,kind,
                                     {k:v for k,v in roles.items() if k in admitted_ncts},studies)
        cohort_gap=bool(scope and scope['query']['indication'] and not admitted and ncts and not relevant_events)
        dose_gap=bool(scope and not admitted and 'dose_levels_unresolved' in scope['cohort_status'].values())
        regulatory_gap=bool(scope and not relevant_events and any(v.get('event')=='regulatory' for v in events))
        other_trial=any(c.get('role')=='EXPERIMENTAL' and not studies[c['nct']].get('error')
                        and studies[c['nct']].get('nct')==c['nct'] and studies[c['nct']].get('updated')
                        for c in admitted)
        other_authorization=any(v.get('event')=='regulatory' and v.get('regulatory_class') in
                                ('marketing_authorization','new_indication') for v in relevant_events)
        integrity_gate=bool(protocol_checks and not other_trial and not other_authorization)
        if integrity_gate:
            context.update(phase='',has_control=None,stopped=None,comparator=None)
            issue=next(iter(protocol_checks.values()))
            triage.update(bucket='resolve',title=issue['action'],action_code='verify_protocol_status',study='',depth=None,
                          why=issue['message'],next_step=issue['next_step'],confidence='Фактическое проведение исследования пока не подтверждено независимым источником.')
        elif is_regimen:
            triage.update(bucket='combo',title=BUCKETS['combo'],combined=True,
                          why='В реестре названа схема с несколькими компонентами. Сверить состав групп и источник эффекта для каждого компонента.')
        elif dose_gap:
            triage.update(bucket='resolve',title=BUCKETS['resolve'],why='В реестре названы уровни дозы. Для оценки нужны группы и таблицы каждого уровня по отдельности.')
        elif regulatory_gap:
            triage.update(bucket='watch',title=BUCKETS['watch'],why='Связь сообщения регулятора с показанием найдена по заголовку. Нужен текст решения для этой территории и формы.')
        elif cohort_gap:
            triage.update(bucket='watch',title=BUCKETS['watch'],why='Для запрошенного показания не выделены результаты отдельной когорты. Проверить протокол и таблицы по этому показанию.')
        from dossier_evidence import build
        evidence=build(z,admitted,studies,economics,triage['study'],end)
        evidence['method_hash']=method_manifest()['hash']
        policy=pol.evaluate(metrics,context,evidence=evidence)
    from decision_audit import strategy
    checks.append(strategy(policy))
    profile=dict(**z,evidence=evidence,modality=kind,ncts=ncts,conditions=conditions,roles=roles,clinical=clinical,industry=industry,papers=papers,economics=economics,checks=checks,context=context,metrics=metrics,policy=policy,triage=triage,inputs=[{k:v.get(k) for k in ('nct','title','date','phase','countries','event','event_type','regulatory_class','status','source','url','name','date_basis','geo_role','source_record_id','source_version','source_snapshot_sha256','effective_date','observation_id','event_id','mirror_sources','product_identity','mirror_review')} for v in events])
    if normalization is not None:profile['normalization']=deepcopy(normalization)
    if any(v.get('source_regulatory_proof') for v in events):
        from regulatory_admission import project_regulatory_events
        profile['regulatory_evidence']=project_regulatory_events(events,coverage=regulatory_coverage)
    if scope:
        profile['research_scope']=scope
        checks.append(decision_context.check_review(profile))
    if gate:profile['gate']=gate
    profile['trace']=trace(profile)
    from decision_integrity import reconcile
    import review14
    a=reconcile(profile)
    a["cross14"]=R.call('verify',name,review14.review,a)
    if a['cross14']['status']=='conflict' and a['triage']['bucket'] in ('review','license','early','combo'):
        a['triage'].update(bucket='resolve',title=BUCKETS['resolve'],why='Обнаружено противоречие. '+a['cross14']['findings'][0]['action'])
    from dossier_evidence import OBLIGATIONS
    scope_checks = a['policy']['evidence_gates']
    if integrity_gate:
        trigger=issue['condition']
    elif is_regimen:
        trigger='Уточнить состав групп и найти сравнение, позволяющее отделить вклад нужного компонента.'
    elif dose_gap:
        trigger='Уточнить дозу, состав группы и источник результата для каждого уровня отдельно.'
    elif regulatory_gap:
        trigger='Проверить показание, форму и территорию в тексте датированного решения регулятора.'
    elif cohort_gap:
        trigger='Найти результаты именно для запрошенного показания и проверить состав когорты и экспериментальной группы.'
    elif a['triage']['bucket'] == 'hold' and a['context']['stopped']:
        trigger = 'Пересмотреть остановленное показание после нового датированного решения о возобновлении или независимого подтверждающего исследования этой когорты.'
    elif a['triage']['bucket']=='license':
        trigger = 'Сверить показание и форму с решением регулятора, затем получить документ о доступности прав именно для территории РФ.'
    elif a['triage']['bucket']=='hold' and not a['context']['comparator']:
        trigger = 'Сверить основание регуляторного ограничения и проверить новое решение по той же территории и показанию.'
    elif a['context']['comparator'] or a['triage']['bucket'] == 'resolve':
        trigger = 'Найти протокол для этой когорты с подтверждённой экспериментальной ролью продукта и составом группы.'
    elif triage['study'] and not any(c.get('primary') for c in clinical if c['nct']==triage['study']):
        trigger = 'Дождаться публикации первичного исхода и данных безопасности с числом участников соответствующей группы и показания.'
    elif triage['combined'] and scope_checks['contrast']['status']=='unknown':
        trigger = 'Сверить состав схем и обозначения групп в таблице первичного исхода. Для оценки вклада компонента нужен отдельный контраст.'
    else:
        trigger = next((OBLIGATIONS[k] for k,v in scope_checks.items() if v['status']=='unknown'), 'Провести независимую проверку заключений.')
    a['triage']['change_if'] = trigger
    a['triage']['risk'] = ('Российские права и доступность лицензии не подтверждены.' if a['triage']['bucket']=='license'
                         else a['triage']['why'] if a['context']['stopped'] else a['triage']['confidence'])
    a['trace']=trace(a)
    a['metric_coverage']=decision_metric_coverage.describe(a)
    import clinical_intelligence
    with R.step('verify',name):
        clinical_intelligence.attach(a,studies)
        if publication_evidence is not None:
            from publication_evidence_runtime import attach_publications
            compiled=((scope or {}).get('query') or {}).get('semantic_query')
            if not compiled:raise ValueError('Publication attachment requires the compiled query scope')
            a=attach_publications(a,publication_evidence,compiled)
    a['trace']=trace(a)
    if adaptive and scope:
        current_scope=scope
        def rebuild(study_inputs,publications,registry_changed):
            nonlocal current_scope
            if registry_changed:
                revised=decision_context.project(scope['query'],z,items,study_inputs)
                if revised['ncts']!=current_scope['ncts'] or revised['conditions']!=current_scope['conditions']:
                    publications=dict(failed('Состав допустимых протоколов изменился после проверки архива.'),papers=[])
                original_sections.clear()
                current_scope=revised
            return make(z,items,study_inputs,end,gate,scope=current_scope,batch_papers=publications,
                        adaptive=False,source_sections=original_sections,normalization=normalization,publication_evidence=publication_evidence,regulatory_coverage=regulatory_coverage)
        a=R.call('adaptive',name,decision_depth.execute,a,studies,rebuild,model_budget)
        a['trace']=trace(a)
    from label_course import attach_card as attach_label_course
    attach_label_course(a, events)
    from unified_decision import finalize_card
    a=finalize_card(a)
    a['trace']=trace(a)
    return seal_research_trace(a)

RESEARCH_TRACE_SCHEMA='decision-research-trace/2'
LEGACY_RESEARCH_TRACE_SCHEMA='decision-research-trace/1'
RESEARCH_TRACE_BINDING='research_trace_binding'
RESEARCH_TRACE_FIELDS=('quantitative_analysis', 'research_plan', 'clinical_intelligence', 'commercial', 'unified_decision', 'science_runtime', 'scientific_tool_results', 'observation_inventory', 'orchestra', 'normalization', 'semantic_scope', 'integration_research', 'semantic_candidate_scope', 'publication_evidence', 'regulatory_evidence', 'lab_runtime', 'agent_research', 'publication_reading_context', 'decision_forecast', 'decision_forecast_inputs')

def legacy_research_trace(a):
    """Recognize released inline formats without admitting new unbound fields."""
    if 'research_trace' in a or RESEARCH_TRACE_BINDING in (a.get('evidence') or {}):
        return False
    nodes=(a.get('trace') or {}).get('nodes') or []
    if a.get('version')=='v5.5-context.2':
        # pro/commercial-intelligence efd3f54 used the original v5.5 version and
        # hashed only this extension. Later research fields need their binding.
        present={key for key in RESEARCH_TRACE_FIELDS if key in a}
        return present=={'commercial'} and any(isinstance(node,dict) and node.get('id')=='commercial' for node in nodes)
    if a.get('version') not in ('v5.6-depth.1','v5.6'):
        return False
    return any(isinstance(node,dict) and node.get('id') in RESEARCH_TRACE_FIELDS for node in nodes)

def research_trace_nodes(a):
    # Presence is hashed, including empty/None values, so stripping is detectable.
    return [dict(id=key,hash=digest(a[key])) for key in RESEARCH_TRACE_FIELDS if key in a]

def research_trace(a, schema=RESEARCH_TRACE_SCHEMA):
    """Supplemental graph, anchored to the unchanged baseline core algorithm."""
    nodes=research_trace_nodes(a);present={row['id'] for row in nodes};edges=[]
    if 'quantitative_analysis' in present:edges.append(['evidence','quantitative_analysis'])
    if 'research_plan' in present:
        edges.append(['research_scope','research_plan'])
        if 'quantitative_analysis' in present:edges.append(['quantitative_analysis','research_plan'])
    if 'lab_runtime' in present:
        edges.extend([['commercial','lab_runtime'],['research_scope','lab_runtime']])
    core_hash=a['trace']['hash']
    return dict(schema=schema,core_hash=core_hash,nodes=nodes,edges=edges,
                hash=digest([schema,core_hash,nodes,edges]))

def seal_research_trace(a):
    """Seal newly computed cards/views; never call this to repair an unverified archive."""
    nodes=research_trace_nodes(a)
    if not nodes:return a
    binding=dict(schema=RESEARCH_TRACE_SCHEMA,nodes=nodes)
    # Technical metadata binds extension presence without adding an evidence claim.
    a['evidence']=dict(a['evidence'],**{RESEARCH_TRACE_BINDING:binding})
    a['policy']=dict(a['policy'],evidence_hash=digest(a['evidence']))
    a['trace']=trace(a)
    a['research_trace']=research_trace(a)
    return a

def trace(a):
    nodes=[];edges=[]
    def put(k,v):nodes.append(dict(id=k,hash=digest(v)))
    if a.get('gate'):put('fast',a['gate']);edges.append(['fast','review'])
    for k,v in [('identity',a['aliases']),('registry',a['inputs']),('clinical',a['clinical']),('papers',a['papers']),*a['industry'].items(),('economics',a['economics']),('review',a['checks']),('strategy',a['policy']),('decision',a['triage'])]:
        put(k,v)
        if k not in ('review','strategy','decision'):edges.append([k,'review'])
    if a['policy'].get('method')=='MCDA-v2.1':
        put('scoring_inputs',[a['metrics'],a['context']])
        if a.get('policy_view'):
            put('replay',a['policy_view']);edges.append(['replay','strategy'])
        edges=[v for v in edges if v[1]!='review']
        edges.extend([[x,'scoring_inputs'] for x in ['clinical','registry','papers','regulatory']])
        edges.extend([['scoring_inputs','strategy'],['strategy','review'],['decision','review']])
        edges.extend([[x['id'],'review'] for x in nodes if x['id'] not in ('review','strategy','decision','scoring_inputs','replay')])
        edges.extend([[k,'decision'] for k in ('identity','registry','clinical','papers','regulatory')])
    else:edges.extend([['review','strategy'],['strategy','decision']])
    if 'evidence' in a:
        put('evidence',a['evidence'])
        edges.extend([[k,'evidence'] for k in ('identity','registry','clinical','economics')])
        edges.extend([['evidence','strategy'],['evidence','decision']])
    if 'research_scope' in a:
        put('research_scope',a['research_scope'])
        edges.extend([['research_scope',key] for key in ('identity','clinical','papers','economics','decision','review')])
    # Historical inline graphs are verified exactly as originally written.
    # Fresh cards use the baseline graph plus the separately bound research_trace.
    if legacy_research_trace(a):
        if a.get('quantitative_analysis'):
            put('quantitative_analysis',a['quantitative_analysis']);edges.append(['evidence','quantitative_analysis'])
        if a.get('research_plan'):
            put('research_plan',a['research_plan']);edges.append(['research_scope','research_plan'])
            if a.get('quantitative_analysis'):edges.append(['quantitative_analysis','research_plan'])
    # Read older branch archives using their original inline nodes, without migration.
    inline={n.get('id') for n in (a.get('trace') or {}).get('nodes',[])} if 'research_trace' not in a and RESEARCH_TRACE_BINDING not in (a.get('evidence') or {}) else set()
    if 'clinical_intelligence' in inline:
        put('clinical_intelligence',a['clinical_intelligence'])
        edges.extend([[k,'clinical_intelligence'] for k in ('identity','registry','clinical','evidence')])
        edges.extend([['clinical_intelligence','strategy'],['clinical_intelligence','review']])
    if 'commercial' in inline:
        put('commercial',a['commercial'])
        edges.extend([['economics','commercial'],['evidence','commercial'],['commercial','strategy'],['commercial','review']])
    return dict(nodes=nodes,edges=edges,hash=digest([nodes,edges]))
STOP={'TERMINATED','SUSPENDED','WITHDRAWN'}
BUCKETS={'review':'На разбор разработки','license':'Проверить лицензию','combo':'Разобрать схему','early':'Ранний сигнал','watch':'Наблюдать','hold':'Отложить','resolve':'Уточнить роль'}
def judge(z,events,clinical,papers,industry,econ,kind,roles,studies):
    control_roles = {'PLACEBO_COMPARATOR','ACTIVE_COMPARATOR','SHAM_COMPARATOR','NO_INTERVENTION'}
    comparator=bool(roles) and all(set(v.split(' / ')) <= control_roles for v in roles.values())
    trial_states = {a.get('nct'): (studies.get(a.get('nct'),{}).get('status') or a.get('status'))
                    for a in events if a.get('nct')}
    regulatory = [a for a in events if a.get('event')=='regulatory']
    regulatory_event = bool(regulatory)
    reg_classes = {a.get('regulatory_class') for a in regulatory}
    stopped=bool(trial_states) and all(v in STOP for v in trial_states.values()) and not regulatory_event
    active=[v for v in clinical if v.get('role')=='EXPERIMENTAL' and v.get('status_trial') not in STOP]
    def strength(v):
        m=v['metrics']
        reference=bool(m.get('comparator') or (v.get('arm_scope') or {}).get('schema')=='ctgov-arm-v1' and (
            m.get('candidate_contrasts_with_ci') or any(o.get('regimen_analyses') for o in v.get('primary',[]))))
        return 15*bool(m.get('primary_planned'))+15*bool(m.get('randomized'))+10*reference+20*bool(m.get('primary_numeric'))+25*bool(m.get('comparative_analyses'))+15*bool(m.get('safety_reported'))
    best=max(active or clinical,key=strength,default={'metrics':{}})
    m=best['metrics'];k=best.get('nct','');study=studies.get(k,{})
    phase=best.get('phase') or (events[0].get('phase') if events else '') or ''
    stage=next((i for v,i in PHASE_ORDER.items() if v in phase),0)
    reg=industry['regulatory']['metrics'].get('fda_matches')
    context=dict(kind=kind,phase=phase,stopped=stopped,comparator=comparator,has_control=m.get("comparator"))
    controlled=bool(m.get('comparative_analyses') and m.get('randomized'))
    bound = (best.get('arm_scope') or {}).get('schema') == 'ctgov-arm-v1'
    candidate_ci = bool(bound and m.get('candidate_contrasts_with_ci'))
    regimen_comparison = bound and any(o.get('regimen_analyses') for o in best.get('primary',[]))
    multi = bool(regimen_comparison or (bound and any(a.get('attribution')=='regimen' for a in best['arm_scope'].get('arms',[]))))
    if not bound:
        multi = any(len(a.get('interventions',[]))>1 for a in study.get('arms',[]) if a.get('role')=='EXPERIMENTAL')
    multi |= any(len(components(v,kind))>1 for v in z['aliases'])
    evid=strength(best) if m and not study.get('error') else None
    # Utility scores require a justified value scale. Keep disclosure and source counts in their native units.
    from decision_policy_v2 import KEYS
    metrics=dict.fromkeys(KEYS)
    primary_paper=any(k in p.get('matched_ncts',[]) and p.get('relationship')=='primary_candidate'
                      and p.get('population_scope')=='matched' and p.get('outcome_signal')!='explicit_negative'
                      for p in papers.get('papers',[]))
    early=bound and stage in (1,2) and bool(active) and m.get('primary_numeric') and bool(m.get('safety_reported')) and reg==0 and primary_paper and not multi
    if stopped:
        bucket='hold'
        reasons = [n+' — '+str(studies[n]['why_stopped']) for n in trial_states if studies.get(n,{}).get('why_stopped')]
        why = ('В реестре указана причина остановки: '+'; '.join(reasons)+'.' if reasons else
               'Все связанные протоколы остановлены или отозваны. Уточнить причину для данного показания.')
    elif comparator:
        bucket='hold';why='Во всех найденных протоколах это контроль. Оставить как ориентир для сравнения, не включать в разработку по этим данным.'
    elif reg_classes & {'withdrawal','refusal'}:
        bucket='resolve' if active or len(reg_classes)>1 else 'hold'
        why='Есть отказ или отзыв в указанной юрисдикции. Сверить территорию, форму, основание и показание в решении регулятора.'
    elif kind=='unknown':
        bucket='resolve';why='Тип вмешательства не подтверждён. Уточнить состав и сопоставление с реестром.'
    elif not active and not any(a['event']=='regulatory' for a in events):
        bucket='resolve';why='Не подтверждена самостоятельная экспериментальная роль. Сверить название, состав схемы и группу вмешательства.'
    elif early:
        bucket='early';why='Есть ранняя публикация результатов, сведения о безопасности и статья с номером исследования. Проверить воспроизводимость и наличие аналогов. Недооценённость рынком не установлена.'
    elif reg_classes & {'marketing_authorization','new_indication'}:
        bucket='license';why='Опубликовано регуляторное решение. Сверить одобренное показание и форму, затем проверить территорию прав и доступность лицензии.'
    elif regulatory_event:
        bucket='watch';why='Зафиксировано регуляторное сообщение. Уточнить этап заявки и дождаться решения для конкретных показания и юрисдикции.'
    elif regimen_comparison and not candidate_ci:
        bucket='combo';why='Опубликован контраст схем с участием кандидата. Разобрать последовательность лечения и отдельный вклад компонента.'
    elif controlled and candidate_ci and stage>=2 and m.get('safety_reported'):
        bucket='review';why='Есть сравнение с интервалом и знаменатель безопасности для экспериментальной группы. Направить на оценку клинической значимости и рисков.'
    elif controlled:
        bucket='watch';why='Для клинической экспертизы требуются привязка групп, интервал оценки и знаменатель безопасности в применимой когорте.'
    elif multi:
        bucket='watch';why='Проверить схему целиком. Нельзя приписывать её результат отдельному компоненту.'
    elif not m.get('primary_numeric'):
        bucket='watch'
        why = ('Таблица первичного исхода опубликована. Сопоставить строки с группами протокола.' if best.get('primary') else
               'В доступной записи реестра на дату среза нет таблицы первичного исхода для этой когорты. Сверить публикации исследования.')
    else:
        bucket='watch';why='Численные данные есть. Для повышения приоритета нужна проверка контроля, безопасности и применимости результата.'
    if multi and bucket not in ('hold','resolve','combo'):
        why+=(' Есть отдельное сравнение с кандидатом. Эффект комбинации относится к схеме в целом.' if candidate_ci else
              ' Отдельный вклад компонента не выделен.')
    caveat='Уверенность в эффекте конкретного продукта не установлена.'
    if not active:caveat='Нет оснований оценивать эффект как самостоятельное вмешательство.'
    elif multi and not candidate_ci:caveat='Эффект относится к схеме или нескольким экспериментальным группам. Нужен отдельный контраст.'
    elif controlled and m.get('primary_numeric'):caveat='Доступно сравнительное исследование. Нужна оценка риска смещения, величины эффекта, точности и применимости.'
    elif m.get('primary_numeric'):caveat='Ограниченная опора для причинного вывода. Полноценное рандомизированное сравнение не извлечено.'
    return context,metrics,dict(bucket=bucket,title=BUCKETS[bucket],why=why,confidence=caveat,study=k,depth=evid,combined=bool(multi),authorized=False,stopped=[n for n, status in trial_states.items() if status in STOP])
def brief(a):
    t=a['triage'];p=a['policy'];m=a['metrics']
    from decision_export import action_guide
    from commercial_bridge import summary as commercial_summary
    coverage=decision_metric_coverage.summary(a.get('metric_coverage') or decision_metric_coverage.describe(a))
    return dict(commercial=commercial_summary(a.get('commercial')),research_depth=decision_depth.summary(a['research_plan']) if a.get('research_plan') else None,action_code=t.get('action_code'),protocol_verification_ncts=list((a.get('research_scope') or {}).get('protocol_checks',{})),
                literature_limited=literature_limited(a['papers']),action_guide=action_guide(a),metric_coverage=coverage,gate=a.get('gate'),key=a['key'],name=a['name'],kind=a['modality'],conditions=a['conditions'][:3],ncts=a['ncts'],phase=a['context']['phase'],bucket=t['bucket'],title=t['title'],why=t['why'],depth=t['depth'],papers=len(a['papers'].get('papers',[])),coverage=max((s['coverage'] for s in p['scenarios']),default=0),known=sum(v is not None for v in m.values()),checked=len(a['checks']),fda=a['industry']['regulatory']['metrics'].get('fda_matches'),epi=len(a['economics'].get('context',[])),literature_status=a['papers'].get('status'))
def literature_limited(papers):
    search=papers.get('search') or {}
    if not search:
        return True if papers.get('status') in ('partial','bounded_empty','registry_only') else None
    return bool(search.get('truncated') or search.get('complete') is False or
                any(s.get('status') in ('partial','budget') for s in search.get('stages',[])))

def source_health(state):
    rows=state.get('rows') or []
    counts=Counter(r.get('literature_status') for r in rows if r.get('literature_status'))
    checked=[r for r in rows if isinstance(r.get('protocol_verification_ncts'),list)]
    verification=dict(protocols=len({n for r in checked for n in r['protocol_verification_ncts']}),
                      candidates=sum(bool(r['protocol_verification_ncts']) for r in checked),
                      actions=sum(r.get('action_code')=='verify_protocol_status' for r in checked),reported=len(checked))
    return dict(research_depth=decision_depth.aggregate(rows),protocol_verification=verification,registry=dict(fetched=state.get('fetched'),failed=state.get('errors')),
                literature=dict(counts=dict(counts),reported=sum(counts.values()),
                                limited=sum(r.get('literature_limited') is True for r in rows),
                                coverage_reported=sum(r.get('literature_limited') is not None for r in rows)))

def review_queue(rows):
    """Short issue of cases with an actionable question, in the order of the full matrix."""
    eligible = [r for r in rows if r['bucket'] in ('review','license','combo','early')]
    return dict(eligible=len(eligible), limit=5,
                selected=[{k:r[k] for k in ('key','name','title','why')} for r in eligible[:5]])

def ledger(i):
    query_engine.path(i)
    return ROOT/i
def readpath(f):
    a=json.loads(f.read_text())
    if re.fullmatch('[a-f0-9]{18}',f.stem):
        from decision_audit import replay
        from decision_export import action_guide
        a=replay(a)
        a['metric_coverage']=decision_metric_coverage.describe(a)
        a['action_guide']=action_guide(a)
        return a
    return a
import relay15 as R
def run_job(payload):
    return run(query_engine.read(payload['id']))

def run(x):
    try:return _run15(x)
    except (research_jobs.Cancelled,research_jobs.Paused) as exc:
        R.finish(x['id'],'cancelled' if isinstance(exc,research_jobs.Cancelled) else 'paused')
        raise
    except Exception:
        R.finish(x['id'],'error')
        raise
def _run15(x):
    i=x['id'];d=ledger(i);items=x['items'];q=run_scope(x);end=q['end']
    research_jobs.checkpoint(i)
    clinical_pool=research_jobs.get_pool(x.get('lane','interactive'),'clinical')
    io_pool=research_jobs.get_pool(x.get('lane','interactive'),'io')
    R.begin(i,q['mode'])
    from normalization_runtime import normalize_query_items
    normalized=R.call('identity','Нормализация названий и источников',normalize_query_items,items,end,query=q)
    groups,sk,links=normalized['groups'],normalized['skipped'],normalized['links']
    save(d/'normalization.json',normalized['bundle'])
    normalization_manifest=normalized['normalization_manifest']
    if 'publication_evidence' in x:save(d/'publication-evidence.json',x['publication_evidence'])
    from semantic_candidate_scope import scope_groups
    scoped=R.call('identity','Проверка ограничений по каждому кандидату',scope_groups,groups,items,x.get('semantic_query'))
    groups=scoped['groups']
    accepted_keys={group['key'] for group in groups}
    links=[row for row in links if row[2] in accepted_keys]
    for excluded in scoped['excluded']:
        sk.extend(dict(index=index,name=excluded.get('name'),candidate=excluded.get('key'),reason=excluded['reason'],semantic_checks=excluded['checks']) for index in excluded['group'].get('indices',[]))
    save(d/'candidate-scope.json',scoped)
    revisions={}
    for index in dict.fromkeys(link[0] for link in links):
        event=items[index];nct=event.get('nct')
        if nct:
            versions=revisions.setdefault(nct,set())
            pair=(event.get('source_version') or '',event.get('source_snapshot_sha256') or '')
            if any(pair):versions.add(pair)
    ns=list(revisions)
    R.total(len(groups))
    state=dict(id=i,speed=q['mode'],version=VERSION,method_manifest=method_manifest(),hash=digest(items),
               run_hash=digest([q,items,normalization_manifest,scoped['receipt'],x.get('publication_evidence')]),candidate_scope=scoped['receipt'],query_hash=dossier_query_hash(x,q),
               normalization_manifest=normalization_manifest,normalization_catalog_hash=normalization_catalog_hash(),query_scope=q,runtime=dict(scope='dossiers',executor='python',model_calls=0),
               state='clinical',total=len(groups),started=store.now(),records=len(items),ncts=len(ns),excluded=sk,
               covered=len(set(r[0] for r in links)),done=0,rows=[],failures=[],buckets=BUCKETS)
    def publish():
        state['counts']=dict(Counter(r['bucket'] for r in state['rows']));state['updated']=store.now()
        state['source_health']=source_health(state)
        depth=state['source_health']['research_depth']
        state['runtime'].update({k:depth[k] for k in ('model_calls','model_successes','metered_calls','input_tokens','output_tokens')})
        save(d/'status.json',state)
        research_jobs.progress(i,'dossiers',status=state['state'],done=state['done'],total=state['total'])
    publish()
    try:
        db={};futures={clinical_pool.submit(R.wrap(R.call),'registry',n,getstudy,n,end,digest(sorted(revisions[n])) if revisions[n] else None):n for n in ns}
        for f in cf.as_completed(futures):
            research_jobs.checkpoint(i)
            db[futures[f]]=f.result()
            if len(db)%20==0:state.update(fetched=len(db));publish()
        scopes={}
        accepted=[]
        for z in groups:
            research_jobs.checkpoint(i)
            scope=decision_context.project(q,z,items,db)
            if scope['indices']:
                accepted.append(dict(z,indices=scope['indices']))
                scopes[z['key']]=scope
            state['excluded'].extend(dict(v,candidate=z['key']) for v in scope['excluded'])
        groups=accepted
        accepted_links={(ix,z['key']) for z in groups for ix in z['indices']}
        links=[row for row in links if (row[0],row[2]) in accepted_links]
        save(d/'identity.json',dict(groups=groups,skipped=state['excluded'],links=links,query_scope=q))
        R.total(len(groups))
        state.update(fetched=len(db),state='profiles',errors=sum(bool(s.get('error')) for s in db.values()),
                     covered=len({r[0] for r in links}),total=len(groups));publish()
        todo=[]
        for z in groups:
            f=d/(z['key']+'.json')
            if f.exists():
                a=readpath(f)
                if (a.get('version')==VERSION and (a.get('evidence') or {}).get('method_hash')==state['method_manifest']['hash']
                        and a.get('run_hash')==state['run_hash']):
                    import review12
                    review12.attach(a,i)
                    state['rows'].append(brief(a));state['done']+=1;continue
            todo.append(z)
        import fast_gate
        gates={}
        if state['speed']=='fast':
            for z in groups:
                scope=scopes[z['key']]
                refs={n:db[n] for n in scope['ncts']}
                aliases=scope['candidate']['aliases']
                roles={n:role_for(s,aliases+scope['protocol_names'].get(n,[]),z['name']) for n,s in refs.items()}
                stages=[dict(nct=n,status_trial=s.get('status'),primary=s.get('primary'),error=s.get('error')) for n,s in refs.items()]
                gate=fast_gate.screen(z['key'],[items[ix] for ix in scope['indices']],roles,stages)
                if scope['protocol_checks']:
                    gate=dict(gate,deep=True,audit=False,code='verify_protocol_status',
                              reason='Статус исследования требует независимой проверки по другим источникам')
                gates[z['key']]=gate
        if gates:
            state['screened']=len(gates);state['deep']=sum(g['deep'] for g in gates.values());state['audit']=sum(g['audit'] for g in gates.values());publish()
        model_budget=decision_depth.ModelBudget(directory=d/'research-budget')
        import integration_research
        integrated_budget=integration_research.ResearchBudget(d/'research-budget',state['speed'])
        integration_research.select_native_candidate(integrated_budget,groups,scopes,db)
        def native_progress(event):
            research_jobs.checkpoint(i)
            value=dict(event);stage=value.pop('stage','orchestra');value.pop('at',None)
            if 'run_id' in value:value['native_run_id']=value.pop('run_id')
            research_jobs.progress(i,stage,**value)
        def one(z,batch_papers):
            research_jobs.checkpoint(i)
            normalization=dict(manifest=normalization_manifest,canonical_id=z.get('canonical_id'),identity_status=z.get('identity_status'),identity_context=z.get('identity_context'),effect_transfer_allowed=z.get('effect_transfer_allowed',False),mention_ids=z.get('normalization_mention_ids',[]),resolution_ids=z.get('normalization_resolution_ids',[]),bundle_sha256=hashlib.sha256((d/'normalization.json').read_bytes()).hexdigest(),bundle_ref=dict(run_id=i,filename='normalization.json'))
            a=make(z,items,db,end,gates.get(z['key']),scope=scopes[z['key']],batch_papers=batch_papers,model_budget=model_budget,normalization=normalization,publication_evidence=x.get('publication_evidence'),regulatory_coverage=query_regulatory_coverage(x))
            a=integration_research.research_card(a,query_record=x,directory=store.DATA,cancelled=lambda:research_jobs.cancelled(i),
                progress=native_progress,budget=integrated_budget,allow_model=x.get('speed') in ('full','deep'),
                studies={n:db[n] for n in scopes[z['key']]['ncts'] if n in db})
            a['semantic_scope']=dict(interpretation_hash=(x.get('semantic_query') or {}).get('interpretation_hash'),constraints=(x.get('semantic_query') or {}).get('constraints',[]))
            a=seal_research_trace(a)
            research_jobs.checkpoint(i)
            a.update(version=VERSION,input_hash=state['hash'],run_hash=state['run_hash'])
            R.call('memory',z['name'],save,d/(z['key']+'.json'),a)
            import review12
            R.call('release',z['name'],review12.attach,a,i)
            return brief(a)
        deep_count=sum(not gates or gates[z['key']]['deep'] for z in todo)
        grouped_search=deep_count>=12
        def process(chunk):
            research_jobs.checkpoint(i)
            batch_values={}
            if grouped_search:
                import decision_bulk
                entries=[]
                for z in chunk:
                    if gates and not gates[z['key']]['deep']:continue
                    scope=scopes[z['key']]
                    path=cache_file('papers',decision_context.papers_key(scope))
                    if path.exists() and time.time()-path.stat().st_mtime<86400:
                        prior=readpath(path)
                        if papers_cacheable(prior):
                            batch_values[z['key']]=dict(prior,delivery='disk_cache')
                            continue
                    entries.append(dict(key=z['key'],name=litname(z['name']),ncts=scope['ncts'],conditions=scope['conditions'],scope=scope))
                if entries:
                    try:
                        result=R.call('batch','Поиск по группе · '+str(len(entries)),decision_bulk.batch,entries,end)
                    except Exception:
                        traceback.print_exc()
                        result={}
                    for e in entries:
                        value=result.get(e['key'])
                        if not value:
                            value=dict(failed('Групповой поиск не вернул ответ для кандидата.'),papers=[])
                        batch_values[e['key']]=dict(value,term=e['name'],delivery='batch_search')
                        if papers_cacheable(value):
                            save(cache_file('papers',decision_context.papers_key(e['scope'])),dict(value,term=e['name']))
            return [(z,batch_values.get(z['key'])) for z in chunk]
        def submit(z,batch_papers):
            try:return one(z,batch_papers)
            except (research_jobs.Cancelled,research_jobs.Paused):raise
            except Exception as ex:traceback.print_exc();return dict(problem=type(ex).__name__,name=z['name'],key=z['key'])
        size=5 if grouped_search and deep_count<=100 else 10
        batches=[todo[j:j+size] for j in range(0,len(todo),size)]
        with cf.ThreadPoolExecutor(max_workers=2) as batchio:
            work=[];pending={batchio.submit(R.wrap(process),chunk):chunk for chunk in batches}
            for future in cf.as_completed(pending):
                research_jobs.checkpoint(i)
                work.extend(io_pool.submit(R.wrap(submit),z,publication) for z,publication in future.result())
                ready=[t for t in work if t.done()]
                for t in ready:
                    work.remove(t);r=t.result()
                    if 'problem' in r:state['failures'].append(r)
                    else:state['rows'].append(r);state['done']+=1
                if ready:publish()
            for t in cf.as_completed(work):
                research_jobs.checkpoint(i)
                r=t.result()
                if 'problem' in r:state['failures'].append(r)
                else:state['rows'].append(r);state['done']+=1
                if state['done']%5==0 or len(groups)<80:publish()
        if state['failures']:R.say('release','Часть досье требует повтора.')
        else:
            licenses=[v['name'] for v in state['rows'] if v['bucket']=='license']
            if licenses and len(licenses)==1 and len(licenses[0])<28:R.say('decision',licenses[0]+' · проверить лицензию.')
        state.update(state='done' if state['done']==state['total'] else 'partial')
        state['rows'].sort(key=lambda r:(list(BUCKETS).index(r['bucket']),-(r['depth'] or 0),-r['papers'],r['name'],r['key']))
        state['review_queue']=review_queue(state['rows'])
        publish()
    except (research_jobs.Cancelled,research_jobs.Paused) as exc:
        state.update(state='cancelled' if isinstance(exc,research_jobs.Cancelled) else 'paused');publish()
        raise
    except Exception:
        traceback.print_exc();state.update(state='error');publish()
        raise
    finally:R.finish(i,state['state'])
def run_scope(x):
    end=(x.get('query_spec') or {}).get('end') or (x.get('params') or {}).get('end') or (x.get('created') or store.now())[:10]
    return decision_context.query(x,end)

def query_regulatory_coverage(x):
    report=x.get('integration_research') or {}
    return dict(status=report.get('status','not_supplied'),coverage=deepcopy(report.get('coverage') or []),
                sources=deepcopy(report.get('sources') or []),world_recall=None,
                report_sha256=report.get('report_sha256'),admission=deepcopy(x.get('regulatory_retrieval_admission')))

def dossier_query_hash(x,scope=None):
    values=[scope if scope is not None else run_scope(x),x.get('items') or []]
    if 'publication_evidence' in x:values.append(x['publication_evidence'])
    if 'forecast_request' in x:values.append(x['forecast_request'])
    if 'decision_forecast' in x:values.append(x['decision_forecast'])
    if 'regulatory_retrieval_admission' in x:values.append(query_regulatory_coverage(x))
    return digest(values)

def normalization_catalog_hash():
    paths=[Path(__file__).parent/'fixtures/active_moiety_aliases.json',store.DATA/'normalization/catalog.json']
    return digest([hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None for p in paths])

def ensure(x,retry=False):
    i=x['id'];d=ledger(i);f=d/'status.json'
    with LOCK:
        if research_jobs.cancelled(i):return dict(state='cancelled',rows=(readpath(f).get('rows',[]) if f.exists() else []),total=0,done=0)
        status=readpath(f) if f.exists() else {}
        items=x.get('items') or []
        if status.get('version') and (status['version']!=VERSION or (status.get('method_manifest') or {}).get('hash')!=method_manifest()['hash']
                                      or status.get('query_hash',status.get('run_hash'))!=dossier_query_hash(x)
                                      or status.get('normalization_catalog_hash')!=normalization_catalog_hash()):
            return dict(status,archived=True,review_version=VERSION)
        if status.get('state')=='done' or (status.get('state')=='partial' and not retry):return status
        if not items:return status if status.get('state')=='error' else {}
        reason=query_engine.workload_limit(items)
        if reason:return dict(state='error',rows=[],total=0,done=0,summary=reason+' Уточните запрос.')
        if status.get('state')=='error' and not retry and status.get('query_hash',status.get('run_hash'))==dossier_query_hash(x):return status
        if not JOBS.get(i) or JOBS[i].done():
            for k in list(JOBS):
                if JOBS[k].done():del JOBS[k]
            JOBS[i]=research_jobs.submit(i,'dossiers',{'id':i,'run_hash':dossier_query_hash(x)},run_job,lane=x.get('lane','interactive'),retry=retry)
        return status or dict(state='queue',rows=[],total=0,done=0)
def dispatch(op,b):
    i=b.get('id');d=ledger(i)
    if op in ('cross','critic','sources'):
        import cross14
        return cross14.dispatch(op,b)
    if op=='audit':
        from decision_audit import audit
        return audit(d)
    if op=='export':
        import decision_export
        return decision_export.report(i)
    if op=='status':
        question=query_engine.read(i)
        state=ensure(question,b.get('retry') is True)
        if (d/'expanded.txt').exists():state['expanded']=(d/'expanded.txt').read_text().strip()
        if state and 'rows' in state:
            from decision_export import ACTION_GROUPS,action_guide,issuance_counts
            state=dict(state,issuance_counts=issuance_counts(question,state),action_groups=ACTION_GROUPS,source_health=source_health(state),rows=[
                row if row.get('action_guide') else dict(row,action_guide=action_guide(row)) for row in state['rows']])
        return state
    if op=='row_metrics':
        keys=b.get('keys')
        if not isinstance(keys,list) or not 1<=len(keys)<=28 or any(
                not isinstance(k,str) or not re.fullmatch('[a-f0-9]{18}',k) for k in keys):
            raise ValueError('Укажите от 1 до 28 ключей карточек.')
        state=readpath(d/'status.json')
        if state.get('state') not in ('done','partial'):raise ValueError('Идёт расчёт.')
        present={r['key']:r for r in state['rows']}
        rows={}
        for k in dict.fromkeys(keys):
            if k not in present:raise ValueError('Карточка не входит в выпуск.')
            rows[k]=present[k].get('metric_coverage') or decision_metric_coverage.summary(readpath(d/(k+'.json'))['metric_coverage'])
        return dict(rows=rows)
    if op=='report':
        state=readpath(d/'status.json')
        if state['state'] not in ('done','partial'):raise ValueError('Идёт расчёт')
        return dict(status=dict(state,source_health=source_health(state)),cards=[readpath(d/(r['key']+'.json')) for r in state['rows']])
    k=b.get('key')
    if not isinstance(k,str) or not re.fullmatch('[a-f0-9]{18}',k):raise ValueError('Некорректная карточка')
    a=readpath(d/(k+'.json'))
    if op=='whatif12':
        import review12
        return review12.whatif(i,a,b)
    if op=='agent_registry':
        from agent_capability_registry import registry
        return registry()
    if op=='agent_plan':
        from decision_audit import replay
        replay(a)
        from unified_decision import finalize_card
        return dict(agent_research=finalize_card(a)['agent_research'], persisted=False)
    if op=='agent_execute':
        from decision_audit import replay
        # Never repair or reseal an unverified source archive. The result is a
        # separate computed preview; original files remain untouched.
        replay(a)
        from agent_research import invoke
        result=invoke(a,b.get('request'))
        result['card']=seal_research_trace(result['card'])
        return dict(result, persisted=False)
    if op=='lab_catalog':
        from lab_capabilities import catalog
        return catalog()
    if op=='lab_method':
        from lab_capabilities import execute_request
        return execute_request(a,b.get('request'))
    if op=='lab_routes':
        from lab_capabilities import compare_route_cases
        return compare_route_cases(a,b.get('grid'),probabilities=b.get('probabilities'),aspiration=b.get('aspiration'))
    if op=='card':return a
    if op=='science_tools':
        from science_runtime import tool_catalog,request_binding
        return dict(tools=tool_catalog(),binding=request_binding(a))
    if op=='science_compute':
        from science_runtime import dispatch_request
        return dispatch_request(a,b.get('request'))
    if op=='commercial_template':
        from commercial_bridge import template_for_card
        return template_for_card(a,as_of=(query_engine.read(i).get('params') or {}).get('end'))
    if op=='commercial':
        from commercial_bridge import load_case,recalculate
        cutoff=(query_engine.read(i).get('params') or {}).get('end')
        case=b.get('case')
        if case is None:case,_=load_case(a,as_of=cutoff)
        return recalculate(a,case,b.get('changes'),as_of=cutoff)
    if op=='economics':
        from decision_econ import analyze_card
        return analyze_card(a,b.get('inputs'),i)
    if op=='scenario':
        from decision_policy_v2 import evaluate,KEYS
        values=b.get('values')
        if type(values)!=dict or set(values)-set(KEYS):raise ValueError('Некорректный сценарий')
        result=evaluate(dict(a['metrics'],**values),a['context'],evidence=a.get('evidence'))
        from commercial_bridge import apply_snapshot_policy
        return apply_snapshot_policy(result,a)
    raise ValueError('Неизвестная операция')
