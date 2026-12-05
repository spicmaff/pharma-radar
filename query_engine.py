"""Free-form portfolio research. No model output is executed or treated as evidence."""
import os,json,re,uuid,datetime as dt,subprocess,threading,concurrent.futures as cf
from pathlib import Path
import store,query_live,query_scan,query_asset,query_fda,query_events
import query_indications as indications
import query_registry_id
from zoneinfo import ZoneInfo
import ask_runtime, query_replay
import semantic_query, semantic_enforcement, research_jobs
POOL=cf.ThreadPoolExecutor(max_workers=2)
LIMIT=threading.BoundedSemaphore(6)
GPU=threading.Lock()
RUNTIME=Path(os.getenv('RADAR_LOCAL_DIR',store.BASE.parent/'runtime/radar-local'))
def model(system,prompt,tokens=460,*,stage='query'):
    return ask_runtime.infer(system,prompt,tokens,stage=stage,directory=RUNTIME,script=store.BASE/'ask_model.mjs',lock=GPU)
def path(i):
    if not isinstance(i,str) or not re.fullmatch('[0-9a-f]{32}',i):raise ValueError('Неверный номер запроса')
    return store.DATA/'questions'/(i+'.json')
def save(x):
    write_record(path(x['id']),x)
    from query_history import remember
    try:remember(store.DATA,x,write_record)
    except (OSError,ValueError,TypeError) as error:
        import logging
        logging.getLogger(__name__).warning('History index unavailable for query %s: %s',x['id'],type(error).__name__)
def write_record(f,x):
    import tempfile
    f=Path(f);f.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if f.parent.is_symlink() or f.is_symlink():raise ValueError('Snapshot path must not be a symlink')
    fd,name=tempfile.mkstemp(prefix='.'+f.name+'.',suffix='.tmp',dir=f.parent)
    t=Path(name)
    try:
        with os.fdopen(fd,'w',encoding='utf8') as h:
            json.dump(x,h,ensure_ascii=False);h.flush();os.fsync(h.fileno())
        t.replace(f)
    finally:
        if t.exists():t.unlink()
def read(i):
    try:return json.loads(path(i).read_text())
    except FileNotFoundError:raise ValueError('Вопрос не найден')
def params(q,today=None):
    today=today or dt.datetime.now(ZoneInfo('Europe/Moscow')).date()
    q=q.lower().replace('ё','е')
    from query_scope_fix import scope
    start,end,cc=scope(q,today)
    term=indications.question_indication(q) or indications.literal_target(q)
    # Exact condition in the captured NCT03318523 protocol; no parkinsonism expansion.
    if re.fullmatch(r'болезн(?:ь|и|ью) паркинсона',term):
        term="Parkinson's Disease"
    return dict(start=start.isoformat(),end=end.isoformat(),countries=cc,kinds=indications.product_kinds(q),text=term)

# Keep large discovery runs out of the shared interactive dossier pool.
MAX_INTERACTIVE_NCTS=2000
MAX_INTERACTIVE_EVENTS=10000

def workload_limit(items):
    if len(items)>MAX_INTERACTIVE_EVENTS:
        return 'Найдено слишком много событий для одного интерактивного выпуска.'
    if len({r.get('nct') for r in items if r.get('nct')})>MAX_INTERACTIVE_NCTS:
        return 'Найдено слишком много протоколов для одного интерактивного выпуска.'
    return None

def block_oversized(x):
    items=x.get('items') or []
    reason=workload_limit(items)
    if not reason:return False
    f=store.DATA/'blocked-questions'/(x['id']+'.json')
    path(x['id'])  # validate ID
    write_record(f,x)
    x['blocked_scope']=dict(events=len(items),ncts=len({r.get('nct') for r in items if r.get('nct')}),reason=reason)
    for key in ('items','event_ledger','national14','analysis','routes'):
        x.pop(key,None)
    x.update(items=[],state='error',summary=reason+' Исходная выборка сохранена без формирования досье. Уточните показание, страны или сократите период и повторите запрос.')
    return True

def _named_drug(question):
    """Keep the supplied whole name; None means ambiguous, '' means no name.

    Lexical extraction is not an alias or identity claim. Discovery still requires
    an exact public registry/EMA identity before sending an intervention filter.
    In particular an INN stem never licenses dropping an ADC's second word.
    """
    boundaries=set(('a an the of for from in on at by to as over since through during under '
                    'including only all and or plus with versus vs clinical trial trials study studies '
                    'research data evidence results result update updates safety efficacy effectiveness '
                    'adverse events patients treatment treatments therapy therapies product products '
                    'phase phases drug medicine compound '
                    'в во за по при от на до для и или с со только после фаза фазы '
                    'исследования исследование данные данных результаты безопасность эффективность').split())
    join=re.compile(r'\s*(?:[+/&;]|\b(?:and|or|plus|with|versus|vs|и|или|с|со)\b)',re.I)
    names=[];spans=[]
    def capture(start, end=None):
        quoted=end is not None
        if not quoted:
            found=re.match(r'[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9-]*(?:[ \t]+[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9-]*)*',question[start:])
            if not found:
                return False
            end=start+found.end()
            phase=re.search(r'\s+(?:I{1,3}|[123])(?:\s*[/–—-]\s*(?:I{1,3}|[123]))?\s+фаз',question[start:],re.I)
            if phase:
                end=min(end,start+phase.start())
            for word in re.finditer(r'\S+',question[start:end]):
                if word.group().casefold() in boundaries or re.fullmatch(r'NCT[0-9]{8}',word.group(),re.I):
                    end=start+word.start()
                    break
        value=' '.join(question[start:end].split()).casefold()
        if not value:
            return False
        if (len(value)>90 or len(value.split())>6 or
                not re.fullmatch(r'[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9-]*(?: [A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9-]*)*',value)
                or re.search(r'\b(?:and|or|plus|with|versus|vs|и|или|с|со)\b',value)):
            return None
        tail=question[end+1:] if quoted else question[end:]
        if (connector:=join.match(tail)):
            suffix=tail[connector.end():].lstrip()
            word=re.match(r'[\w-]+',suffix)
            detail=word.group().casefold() if word else ''
            temporal=(connector.group().strip().casefold() in ('с','со') and
                      re.match(r'(?:\d|январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр|начала\b|конца\b)',suffix,re.I))
            description=detail in {'safety','efficacy','effectiveness','results','data','evidence','adverse',
                                   'его','ее','её','данными','результатами','безопасность','эффективность'}
            if not (temporal or description):
                return None
        names.append(value);spans.append((start,end))
        return True
    marker=r'\b(?:препарат(?:а|е|ом|у)?|мнн|drug|medicine|compound)\s+'
    quotes={'«':'»','"':'"','“':'”',"'":"'"}
    for match in re.finditer(marker,question,re.I):
        if any(lo<=match.start()<hi for lo,hi in spans):
            continue
        start=match.end()
        opening=question[start:start+1]
        if opening in quotes:
            end=question.find(quotes[opening],start+1)
            if end<0 or capture(start+1,end) is None:
                return None
        elif question[start:start+1].isascii() and capture(start) is None:
            return None
    cyrillic=re.compile(r'\b[а-яё]{3,}(?:маб|ниб|париб|сертиб|циклиб|цитабин|платин)\b',re.I)
    for match in sorted([*query_live.INN.finditer(question),*cyrillic.finditer(question)],key=lambda m:m.start()):
        if any(lo<=match.start()<hi for lo,hi in spans):
            continue
        start=match.start()
        while start and (question[start-1].isalnum() or question[start-1]=='-'):
            start-=1
        if capture(start) is None:
            return None
    unique=list(dict.fromkeys(names))
    return None if len(unique)>1 else unique[0] if unique else ''

def resolve(q,assets):
    q=q.casefold()
    alias={'капивасертиб':'capivasertib','леканемаб':'lecanemab','донанемаб':'donanemab','ретатрутид':'nct04881760','орфорглипрон':'nct05051579','цинпанемаб':'nct03318523'}
    ids=[a['id'] for a in assets if any(len(w)>3 and re.search(r'(?<!\w)'+re.escape(w.lower())+r'(?!\w)',q) for w in (a['id'],a.get('nct') or '',a.get('brand') or '',a['name'])) or any(k in q and v==a['id'] for k,v in alias.items())]
    return ids
def early_phases(q):
    return [phase for phase in query_events.phases_in(q) if phase in ('PHASE1','PHASE2')]


def _queue_rows(records,spec,byn):
    from quality_check import digest
    by_event={}
    for raw in records:
        row=raw.copy()
        postings=row.pop('registry_events',None) or [{}]
        for posting in postings:
            it=dict(row,**posting)
            if it['event']=='regulatory':
                if it.get('regulatory_class','marketing_authorization') not in spec['regulatory_classes']:
                    continue
            elif 'clinical' not in spec['event_classes'] or not query_events.phase_matches(it['phase'].split(' / '),spec['phases']):
                continue
            record=it.get('source_record_id') or it.get('nct') or it.get('observation_id') or it['url']
            version=it.get('source_version')
            it.setdefault('event_type',it['event'])
            eid=digest([it['source'],record,it['event_type'],it['date'],version])
            key=eid,it['kind']
            if key in by_event:
                previous=by_event[key]
                if it.get('source_snapshot_sha256'):
                    previous['source_snapshot_sha256']=it['source_snapshot_sha256']
                continue
            it.update(event_id=eid,source_record_id=record,source_version=version)
            if it.get('nct') in byn and it.get('nct'):
                it['asset_id']=byn[it['nct']]
            if it['event'].startswith('trial_'):
                it['priority'],it['reason']=query_events.describe_posting(it['event'],it['phase'].split(' / '),it.get('status'))
            else:
                it.setdefault('priority',1)
                it.setdefault('reason','Проверить дату и вид публичного регистрационного события по первоисточнику.')
            if it.get('status') in ('TERMINATED','WITHDRAWN','SUSPENDED'):
                it['route']='Снизить приоритет до проверки причины остановки'
            elif it['event']=='regulatory':
                it['route']='Проверить показание, юрисдикцию и доступность прав в РФ'
            elif it['event']=='trial_results':
                it['route']='Проверить сравнительный эффект и безопасность'
            else:
                it['route']='Наблюдать до появления проверяемых результатов'
            by_event[key]=it
    return sorted(query_events.merge_reviewed_notices(by_event.values()),key=lambda it:(it['priority'],-int(it['date'].replace('-','')),it['event_id'],it['kind']))


def _named_records(records,name,indication,end):
    """Filter candidate rows, preserving each source's native interventions.

    The registry payload and subsequent arm/result retrieval stay unchanged.
    Unknown names are matched locally and retain an explicit coverage limitation.
    """
    import decision_geo as geo
    resolved,note=geo.resolve_filter(name,end)
    if isinstance(resolved,geo.InterventionFilter):
        target=resolved
        identity='ema_exact'
    else:
        identity='public_inn' if resolved in geo.PUBLIC_INN else 'unverified_name'
        target=geo.InterventionFilter(name,(name,),None,None)
    meta=dict(name=name,identity_status=identity,ingredient=target.ingredient if identity!='unverified_name' else None,
              aliases=list(target.terms) if identity!='unverified_name' else [],snapshot=target.snapshot,url=target.url,
              examined_rows=len(records),product_excluded_rows=0,indication_excluded_rows=0,accepted_rows=0)
    accepted=[]
    for row in records:
        native=row.get('interventions') or row.get('product_names') or [row.get('name') or '']
        confirmed=(row.get('intervention_identity') or {}).get('ingredient')==target.ingredient and identity!='unverified_name'
        matched_fda = (row.get('source') == 'FDA Drugs@FDA' and row.get('source_product_match') == name
                       and bool(row.get('fda_application')) and row.get('countries') == ['US'])
        selected=list(native) if confirmed or matched_fda else [n for n in native if geo._matches_intervention({'name':n},target)]
        if not selected:
            meta['product_excluded_rows']+=1
            continue
        if indication and not indications.record_basis(indication,row.get('source_conditions') or row.get('conditions') or [],row.get('title') or ''):
            meta['indication_excluded_rows']+=1
            continue
        accepted.append(dict(row,name=' / '.join(selected),interventions=selected,product_names=selected,product_count=len(selected),
                             source_interventions=list(row.get('source_interventions') or native)))
    meta['accepted_rows']=len(accepted)
    return accepted,meta,note


def lookup(x,p):
    import cross14,national14,decision_geo
    research_jobs.checkpoint(x.get('id'))
    phases=x.get('phases',[])
    spec=query_events.scope(x.get('question',''),phases,p,x.get('query_spec'))
    compiled=x.get('semantic_query')
    if compiled:
        wanted=compiled['retrieval']
        spec.update(phases=wanted['phases'],event_classes=wanted['event_classes'],semantic_query_hash=compiled['interpretation_hash'])
    previous=x.get('query_spec') or {}
    question=x.get('question','')
    spec['product_scope']=(indications.product_scope(question) if indications.mentions_products(question)
                           else previous.get('product_scope',''))
    spec['treatment_only']=bool(indications.treatment_only(question) or previous.get('treatment_only'))
    spec['indication']=indications.canonical(p['text'])
    named=x.get('requested_product') or ''
    registry_params=dict(p,text=named) if named else p
    clinical='clinical' in spec['event_classes']
    include='US' in p['countries'] and 'marketing_authorization' in spec['regulatory_classes']
    with store.db() as c:
        home=list(p['countries'])
        local=query_scan.scan(c,**dict(p,countries=home,text=named or query_live.CONDITIONS.get(p['text'],p['text']))) if home else dict(items=[])
        byn={a.get('nct'):a['id'] for a in store.asset_list(c)}
    countries=[cc for cc in p['countries'] if (cc=='CN' and 'marketing_authorization' in spec['regulatory_classes']) or (cc=='JP' and clinical)]
    reg=dict(items=[],unknown=[],coverage=[],notes=[],matched=0,unknown_count=0)
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        f=pool.submit(R.wrap(R.call),'us','Drugs@FDA',query_fda.fda,p['start'],p['end'], *([named] if named else [])) if include else None
        feed=pool.submit(R.wrap(cross14.sources),dict(p,countries=countries)) if countries else None
        if clinical and phases and 'PHASE3' not in spec['phases'] and not named:
            from quality_early import early
            early_params=dict(p,countries=[c for c in p['countries'] if c not in ('RU','EU')])
            reg=early(**early_params,phases=phases,full=True) if x.get('pages_full') else early(**early_params,phases=phases)
            extra=[r for r in p['countries'] if r in ('RU','EU')]
            if extra:
                ext=decision_geo.discover(**dict(p,countries=extra),full=bool(x.get('pages_full')))
                for key in ('items','unknown'):
                    reg[key].extend(i for i in ext[key] if query_events.phase_matches(i['phase'].split(' / '),phases))
                reg['coverage']+=ext['coverage'];reg['notes']+=ext['notes']
                reg['notes'].append('По России и ЕС фазы отфильтрованы после загрузки. Знаменатели охватывают все фазы.')
        elif clinical:
            reg=decision_geo.combined(**registry_params,full=True) if x.get('pages_full') else decision_geo.combined(**registry_params)
            if named and spec['phases']:
                reg['notes'].append('Фазы отобраны из исследований названного препарата. Знаменатели источника включают все фазы.')
        research_jobs.checkpoint(x.get('id'))
        us=f.result() if f else {}
        national=feed.result() if feed else []
    notes=reg['notes']+us.get('notes',[])
    term=query_live.CONDITIONS.get(p['text'],p['text']).casefold()
    fda_items=[r for r in us.get('items',[]) if r.get('product_named',True)
               and (r['kind'] in p['kinds'] or r['kind']=='unknown' and len(p['kinds'])==2)
               and (named or not term or term in (r['name']+' '+r['title']).casefold())]
    if term and include:
        notes.append('В таблицах Drugs@FDA текст проверен по названию продукта и заявки. Поиск по показанию неполон.')
    national_items=national14.queue(national,spec)
    if 'JP' in p['countries']:
        notes.append('Япония · UMIN отражает раскрытие исследования. Без указанного продукта запись доступна для сверки. Полный поиск jRCT и решений PMDA не подключён.')
    if 'CN' in p['countries']:
        notes.append('Китай · датированное сообщение NMPA о названном продукте включается по дню публикации. Англоязычная подборка неполна. Полный поиск CDE не подключён.')
    if 'regulatory' in spec['event_classes']:
        notes.append(('Покрытие регистраций ограничено поименными решениями FDA по NDA/BLA,' if named else 'Покрытие регистраций ограничено первичными одобрениями FDA,')+' сообщениями англоязычной подборки NMPA и датированными архивными записями. Для заявок, новых показаний, отказов и отзывов полного канала нет.')
    records=fda_items+national_items+reg['items']+reg.get('unknown',[])+local['items']+local.get('unknown',[])
    if named:
        records,product_filter,product_note=_named_records(records,named,p['text'],p['end'])
        spec['requested_product']=product_filter
        notes.extend([product_note,'Препарат и показание проверены отдельно. Отобраны только подходящие продукты; исходные схемы и группы сравнения сохранены в клинических источниках.',
                      'Национальные и регистрационные сообщения включены только при подтверждённых полях продукта и показания. Полнота этих каналов для совместного фильтра не установлена.'])
        if product_filter['identity_status']=='unverified_name':
            notes.append('Название не связано с проверенным МНН или синонимом. Проверены только точные локальные совпадения; полнота поиска по препарату не установлена.')
            for row in reg['coverage']:
                if row.get('status')=='ok':
                    row['status']='partial'
    scoped=indications.filter_purpose(records,spec['treatment_only'])
    if spec['treatment_only']:
        notes.append(f'Цель лечения проверена по DesignPrimaryPurpose или явному названию протокола. Исключено строк с другой или неподтверждённой целью: {len(records)-len(scoped)}.')
    eligible=indications.filter_products(scoped,spec['product_scope'])
    if spec['product_scope'] and spec['product_scope']!='cell':
        notes.append('Модальность проверена для каждого названного компонента схемы. Препараты с неподтверждённой модальностью не вошли в подборку.')
    rows=_queue_rows(eligible,spec,byn)
    items=narrow(x.get('question',''),rows)
    fields=('event_id','event','event_type','regulatory_class','date','date_basis','effective_date','source','source_record_id','source_version','url','geo_role','countries')
    ledger={r['event_id']:{k:r.get(k) for k in fields} for r in items}
    for r in items:
        if r.get('mirror_sources'):
            ledger[r['event_id']].update({k:r[k] for k in ('mirror_sources','mirror_review','product_identity')})
    source_coverage=query_events.source_coverage(spec,reg['coverage'],us,national,local)
    if named:
        for row in source_coverage:
            row.update(requested_product=named,requested_indication=p['text'])
            if row.get('source')!='ClinicalTrials.gov':
                row['filter_limit']='Only exact product and supported indication fields; channel completeness is unknown.'
                if row.get('status') in ('ok','complete'):
                    row['status']='partial'
    x.update(params=p,query_spec=spec,coverage=reg['coverage'],national14=national,event_ledger=list(ledger.values()),
             source_coverage=source_coverage,
             known=len({(r.get('source_record_id'),r['kind']) for r in items if r['kind']!='unknown'}),unknown_count=len({r.get('source_record_id') for r in items if r['kind']=='unknown'}),items=items,notes=notes,
             fda={k:us.get(k) for k in ('available','last_modified','total','archive_sha256')},archive=len(local['items']))
    x['summary']=('Проверить первичные источники для зарегистрированных событий.' if items else 'В доступной выборке совпадений нет. Охват каждого источника указан отдельно.')
    live_channels=[c for c in x['source_coverage'] if c.get('channel') in spec['event_classes']]
    if not items and live_channels and all(c['status'] in ('no_live_adapter','unavailable') for c in live_channels):
        x['summary']='Для запрошенных территорий и вида события оперативный источник недоступен. Число событий неизвестно.'
    elif not items and p['text'] and not spec['indication']:
        x['summary']='Точного текстового совпадения в загруженных записях нет. Полнота поиска по этому термину не установлена.'
    if not clinical and 'marketing_authorization' not in spec['regulatory_classes']:
        x['summary']='Для запрошенного вида регистрационного события источник ещё не подключён. Число событий неизвестно.'

def _held_publication_summary(x):
    """Describe existing parsed holds without changing scientific admission."""
    publication=x.get('publication_evidence') or {}
    if not isinstance(publication,dict):return None
    receipt=publication.get('receipt') or {}
    if not isinstance(receipt,dict) or not isinstance(publication.get('held'),list):return None
    if (x.get('items') or publication.get('accepted')
            or receipt.get('source_parser_invoked') is not True
            or not publication.get('snapshots') or not receipt.get('snapshot_count')):
        return None
    reasons={
        'article_missing':'В записи отсутствует текст статьи.',
        'abstract_missing_or_oversize':'Текст аннотации отсутствует или превышает ограничение обработки.',
        'primary_uncorrected_trial_not_established':'Пригодность публикации как первичного клинического источника не подтверждена.',
        'publication_date_unknown':'Дата публикации не установлена.',
        'publication_date_outside_or_ambiguous':'Дата публикации вне выбранного периода или неоднозначна.',
        'molecular_publication_adapter_not_cell_identity':'Адаптер публикаций не подтверждает идентичность клеточного продукта.',
        'one_exact_named_molecule_and_indication_required':'Не установлены однозначные препарат и показание для допуска публикации.',
        'complete_named_molecule_not_explicit_in_primary_title':'Полное имя запрошенного препарата не подтверждено в заголовке первичной публикации.',
        'identity_subject_disjunction_not_source_bound':'Связь перечисленных названий с предметом первичной публикации не подтверждена.',
        'primary_title_identity_subject_ambiguous_or_absent':'Предмет исследования в заголовке первичной публикации неоднозначен или отсутствует.',
        'indication_not_explicit':'Запрошенное показание не подтверждено явно.',
        'explicit_scope_not_verified':'Соответствие всем явным ограничениям запроса не подтверждено.',
        'duplicate_source_identity':'Самостоятельная идентичность источника не установлена: запись дублирует уже рассмотренный источник.',
    }
    details=[]
    for row in publication.get('held') or []:
        if not isinstance(row,dict) or not re.fullmatch(r'[1-9][0-9]{0,8}',str(row.get('pmid') or '')):
            continue
        reason=row.get('reason') or ''
        if not isinstance(reason,str):continue
        # A requested identifier or failed transport alone is not a found article.
        if reason in ('requested_article_not_returned','unrequested_or_invalid_pmid') or not re.fullmatch(r'[a-z][a-z0-9_]{0,95}',reason):
            continue
        related=row.get('blocking_related_notices')
        notices=[n for n in related if isinstance(n,dict)] if isinstance(related,list) else []
        if reason=='primary_uncorrected_trial_not_established' and notices:
            correction=all(n.get('reference_type') in ('ErratumIn','ErratumFor') for n in notices)
            ids=list(dict.fromkeys(str(n.get('pmid')) for n in notices if re.fullmatch(r'[1-9][0-9]{0,8}',str(n.get('pmid') or ''))))
            label='уведомление об исправлении' if correction else 'связанное уведомление'
            detail=f"Для публикации PMID:{row['pmid']} имеется {label}"
            if ids:detail+=' ('+', '.join('PMID:'+i for i in ids[:3])+')'
            detail+='; пригодная версия первичной публикации для выбранного среза не установлена.'
            detail+=(' Содержание исправления и его влияние на результаты не установлены.' if correction
                     else ' Содержание уведомления и его влияние на пригодность источника требуют проверки.')
        else:
            detail=reasons.get(reason,'Причина недопуска в журнале источников: '+reason+'.')
        if detail not in details:details.append(detail)
    if not details:return None
    text='Источники найдены, но не допущены к досье. '+' '.join(details[:3])
    if len(details)>3:text+=' Остальные причины недопуска сохранены в журнале источников.'
    return text


def refine(q,p,old):
    prev=old.get('params')
    if not prev:return p
    q=q.lower()
    from query_scope_fix import regions, has_period
    if not regions(q) and not re.search(r'все стран|всем стран',q):p['countries']=prev['countries']
    if not indications.mentions_products(q) and not re.search(r'все тип|all types',q):p['kinds']=prev['kinds']
    if not has_period(q):p.update(start=prev['start'],end=prev['end'])
    if not p['text'] and not re.search(r'все показани|всем показани|любые заболевани',q):p['text']=prev['text']
    return p
def narrow(q,items):
    q=q.lower()
    selection=query_events.scope(q,[],{})
    mixed=set(selection['event_classes'])=={'clinical','regulatory'}
    if re.search('только (?:с )?(?:результат|опубликован)|без обновлен',q):
        items=[i for i in items if i['event']=='trial_results' or mixed and i['event']=='regulatory']
    if re.search('только (?:одобрен|регистрац|fda)',q):items=[i for i in items if i['event']=='regulatory']
    if 'PHASE3' in selection['phases']:
        items=[i for i in items if i['event']=='regulatory' and mixed or query_events.phase_matches(str(i.get('phase','')).split(' / '),selection['phases'])]
    return items
import relay15 as R
@ask_runtime.tracked
def research(x):
    R.begin(x['id'],x.get('speed','full'))
    try:
        with R.step('orchestrator','Параметры запроса'):
            q=x['question'];old=read(x['parent']) if x.get('parent') else {}
            research_jobs.checkpoint(x['id'])
            compiled=semantic_query.compile_query(q,today=x.get('as_of') or old.get('as_of'),previous=old.get('semantic_query'),as_of_explicit=bool(x.get('as_of_explicit') or old.get('as_of_explicit')),use_model=bool((RUNTIME/'model.gguf').is_file() and os.getenv('RADAR_SEMANTIC_MODELS','1')=='1'))
            if 'fresh_dossier_subject_replaces_parent_scope' in compiled.get('warnings',[]):
                old={}
            x['semantic_query']=compiled
            x['as_of']=compiled['as_of']
            p=semantic_query.legacy_params(compiled)
            x.update(params=p,phases=compiled['retrieval']['phases'])
            x['runtime']['semantic']=compiled['model_usage']
            import company_research_profile
            enriched=company_research_profile.enrich_query(x,directory=store.DATA)
            x.clear();x.update(enriched)
            usage=compiled['model_usage'].get('qwen') or {}
            if usage.get('calls'):
                x['runtime']['model']['calls'].append(dict(usage,stage='semantic_query',loaded_model=usage.get('model')))
                x['runtime']['model']['state']=usage['status']
            # A query-level corporate assessment survives clarification and
            # absent clinical cards. Unresolved medical scope still vetoes every
            # action; the same bridge runs again after source acquisition.
            from historical_forecast_runtime import enrich_query as attach_forecast
            enriched=attach_forecast(x)
            x.clear();x.update(enriched)
            if compiled['status']!='admitted':
                if not x['params']['text']:x['params']['text']=' '.join(v['text'] for v in compiled['unresolved'] if v['reason']=='unmapped_constraint_or_term')
                x.update(state='done',clarify=True,clarify_kind='semantic',items=[],summary=' '.join(compiled['clarification']) or 'Уточните медицинский предмет исследования.')
                return
            if len(compiled['retrieval']['products'])==1:x['requested_product']=compiled['retrieval']['products'][0]
            research_jobs.progress(x['id'],'compiler',status=compiled['status'],interpretation_hash=compiled['interpretation_hash'])
            from label_course import standalone_procurement
            procurement = standalone_procurement(x)
            if procurement is not None:
                research_jobs.checkpoint(x['id'])
                x.clear()
                x.update(procurement)
                save(x)
                import decision_hub
                decision_hub.ensure(x)
                return
            with store.db() as c:assets=store.asset_list(c)
            ids=resolve(q,assets)
        if not ids and re.search(r'\b(?:молекул[ауы]|препарат[а]?)\s+[аaхx]\b',q,re.I):
            x.update(state='done',summary='Какую молекулу вы имеете в виду? Введите МНН, торговое название или NCT. Можно выбрать одно из досье ниже.',clarify=True,clarify_kind='asset')
            return
        selected=next((i for i in old.get('items',[]) if i['name'].casefold() in q.casefold() or (i.get('nct') and i['nct'].lower() in q.lower())),None)
        broad=re.search('найди|подбери|отбери|поиск|обзор|новы[ех]|последн|регистрацион|появил|за месяц',q,re.I)
        if not ids and not broad and not selected and not re.search('япон|кита|сша|последн|месяц|клеточ',q,re.I):ids=[a['id'] for a in old.get('profiles',[])]
        requested=list(compiled['retrieval']['identifiers'])
        known_ncts={str(a.get('nct') or '').upper() for a in assets}
        from query_scope_fix import has_period, regions
        constrained=bool(has_period(q) or regions(q) or query_events.phases_in(q) or indications.question_indication(q) or indications.mentions_products(q))
        if requested and (not set(requested)<=known_ncts or broad or constrained or x.get('pages_full')):
            with R.step('orchestrator','Проверка идентификаторов ClinicalTrials.gov'):
                query_registry_id.lookup(x,dict(p),requested,old)
                product=x.get('requested_product') or ''
                if product:
                    selected,product_filter,product_note=_named_records(x['items'],product,x['params']['text'],x['params']['end'])
                    product_filter['filter_applied']=product_filter['identity_status']!='unverified_name'
                    if not product_filter['filter_applied']:
                        # The explicit NCT is independently verified. An unknown
                        # synonym cannot invalidate that protocol or rename its arms.
                        selected=x['items']
                        product_filter['preserved_protocol_rows']=len(selected)
                        x['notes'].append('Перечисленные NCT сохранены по идентификатору и остальным фильтрам. Связь запрошенного названия с вмешательствами протокола не подтверждена; фильтр по препарату не применён. Для именного вывода требуется проверенный синоним.')
                    x['requested_product']=product
                    x['query_spec']['requested_product']=product_filter
                    x['items']=selected
                    kept={row['event_id'] for row in selected}
                    x['event_ledger']=[row for row in x['event_ledger'] if row['event_id'] in kept]
                    x['known']=len({(row['nct'],row['kind']) for row in selected if row['kind']!='unknown'})
                    x['unknown_count']=len({row['nct'] for row in selected if row['kind']=='unknown'})
                    x['notes'].append(product_note)
                    if product_filter['filter_applied']:
                        x['notes'].append('В перечисленных NCT отдельно проверены полное имя препарата и показание. Исходные группы сравнения сохранены. Коды без подтверждённых синонимов могут быть пропущены; полнота связывания имени не установлена.')
                    for row in x['source_coverage']:
                        row.update(requested_product=product,requested_indication=x['params']['text'],
                                   filter_applied=product_filter['filter_applied'])
                        if row['status']=='ok':
                            row['status']='partial'
        elif compiled['retrieval'].get('trial_names'):
            with R.step('registry','Отдельная проверка именованных исследований'):
                query_registry_id.lookup_trial_names(x,dict(p),compiled['retrieval']['trial_names'],old)
        elif ids and not broad and (x.get('speed') in ('full','deep') or not x.get('pages_full')):
            with store.db() as c:profiles=[R.call('release',i,query_asset.profile,c,i) for i in ids]
            # Saved portfolio dossiers are historical context. Every ordinary
            # compiled query, including FAST, must re-enter the scoped pipeline.
            x['stored_profiles_context']=dict(context_only=True,not_query_evidence=True,profiles=profiles)
            x.pop('profiles',None)
            x['summary']='Архивное досье найдено. Проверяется соответствие исходных протоколов текущим ограничениям.'
            with R.step('registry','Публичные протоколы именного досье'):
                query_registry_id.extend_profiles(x,profiles,assets,dict(p),old)
        elif selected and not (broad or x.get('pages_full')):
            x.update({k:old[k] for k in ('params','query_spec','phases','source_coverage') if k in old})
            x.update(items=[selected],summary=selected['reason']+' Полного досье нет. Данных о российских правах, конкурентах и рынке недостаточно.',notes=old.get('notes',[]))
        elif old.get('items') and not x.get('pages_full') and not broad and not indications.question_indication(q) and not indications.specific_target(q) and not indications.mentions_products(q) and not re.search(r'только|япон|кита|сша|росси|рф|европ|20[0-9]{2}|месяц|недел|клеточ|молекул|фаз|диабет|онколог|результат|обновлен',q,re.I):
            x.update({k:old[k] for k in ['items','coverage','params','notes','summary','fda','archive','national14','query_spec','event_ledger','source_coverage','phases'] if k in old})
        else:
            with R.step('orchestrator','Период и фильтры'):
                p=dict(p)
                x['phases']=compiled['retrieval']['phases']

                named_drug=x.get('requested_product') or ''
                if named_drug is None:
                    x.update(state='done',clarify=True,params=p,summary='Укажите одно полное международное наименование или NCT. Несколько препаратов или состав схемы нельзя подменять одним компонентом.')
                    return
                inherited_product=old.get('requested_product') if not broad else ''
                chosen_product=named_drug or inherited_product or ''
                if chosen_product and p['text'] and (indications.canonical(p['text']) or indications.literal_target(q)):
                    x['requested_product']=chosen_product
                elif not compiled and chosen_product and chosen_product.isascii() and not indications.canonical(chosen_product):
                    p['text']=chosen_product
                if not compiled and not p['text'] and not x.get('preset') and not (old.get('params') and not broad):
                    term=model('Extract only an explicit drug name, disease or therapeutic area from the question as an English search string. Return - if no specific disease or drug is named. Return UNSUPPORTED for a question unrelated to pharmaceutical research. Exclude companies, general words, dates, countries and product types. Output ONLY the term or -.',q,35,stage='query_term')
                    if term:x['model']='Qwen3-4B'
                    if named_drug and (not term or term=='-' or indications.canonical(term) or term.upper().startswith('UNSUPPORTED')):
                        p['text']=named_drug
                        term=''
                    if term.upper().startswith('UNSUPPORTED'):
                        x.update(state='done',summary='Этот вопрос выходит за рамки фармацевтических реестров и досье. Уточните препарат, заболевание или исследование.')
                        return
                    if re.fullmatch(r'[A-Za-z][A-Za-z0-9 +/-]{2,58}',term) and term.lower() not in ('none','unknown','drug','drugs','molecule','cell products','clinical trials','all','cancer therapy'):
                        p['text']=indications.canonical(term) or term
                    elif not re.search(r'фарма|препарат|исследован|лекарств|молекул|клеточ|терап|реестр|публикаци|регистраци|клиническ|pharma|drug|trial|therap|clinical',q,re.I) and not old.get('params'):
                        x.update(state='done',clarify=True,summary='Укажите заболевание, препарат или номер NCT для поиска в реестрах.')
                        return
            if named_drug and re.search('[а-яё]',p['text'],re.I):
                x.update(state='done',clarify=True,params=p,summary='Укажите международное наименование латиницей или NCT. Препарат не удалось связать с проверенным реестровым именем.')
                return
            if not indications.canonical(p['text']) and indications.specific_target(q) and (not p['text'] or re.search('[а-яё]',p['text'],re.I)):
                x.update(state='done',clarify=True,params=p,summary='Уточните английское название показания или номер NCT. Связать указанное заболевание со словарём реестра пока не удалось.')
                return
            if (not p['text'] and not x['phases'] and not compiled['retrieval']['products'] and not compiled['retrieval']['identifiers'] and p['kinds']==['molecule','cell'] and
                    (dt.date.fromisoformat(p['end'])-dt.date.fromisoformat(p['start'])).days>366):
                x.update(state='done',clarify=True,params=p,summary='Поиск всех препаратов за период более года слишком широк для интерактивного выпуска. Укажите показание, класс препарата, фазу или более короткий период.')
                return
            x.update(state='search',params=p);save(x)
            if old.get('query_spec') and not broad:
                x['query_spec']=old['query_spec']
            lookup(x,p)
            if block_oversized(x):return
            if (x.get('query_spec') or {}).get('phases') and 'PHASE3' not in x['query_spec']['phases']:
                from quality_check import digest
                from quality_peers import enrich
                x['peer_counts']=enrich(x['items'])
                x['summary']='Ранние фазы. Отдельно проверьте первые публикации результатов и причины остановки. Стадия исследования не доказывает пользу.'
                x['watch_hash']=digest([x['created'],p,x['items']])
        research_jobs.checkpoint(x['id'])
        import integration_research
        def event_progress(event):
            research_jobs.checkpoint(x['id'])
            value=dict(event);stage=value.pop('stage','research')
            value.pop('at',None)
            research_jobs.progress(x['id'],stage,**value)
        enriched=integration_research.enrich_query(x,directory=store.DATA,cancelled=lambda:research_jobs.cancelled(x['id']),progress=event_progress,resume=bool(x.pop('resume_research',False)))
        x.clear();x.update(enriched)
        research_jobs.checkpoint(x['id'])
        import publication_evidence_runtime
        enriched=publication_evidence_runtime.enrich_query_record(x,cancelled=lambda:research_jobs.cancelled(x['id']))
        from historical_forecast_runtime import enrich_query as attach_forecast
        enriched=attach_forecast(enriched)
        x.clear();x.update(enriched)
        research_jobs.checkpoint(x['id'])
        enriched=semantic_enforcement.admit_retrieval_protocols(x,cancelled=lambda:research_jobs.cancelled(x['id']))
        from regulatory_admission import admit_regulatory_events
        enriched=admit_regulatory_events(enriched,directory=store.DATA,cancelled=lambda:research_jobs.cancelled(x['id']))
        from label_course import attach_query as attach_label_course
        attach_label_course(enriched)
        from commercial_context import missing_financial_inputs
        financial_gap = missing_financial_inputs(enriched.get("question"))
        if financial_gap:
            enriched["financial_input_gap"] = financial_gap
            enriched["summary"] = financial_gap["summary"]
        enriched=semantic_enforcement.enforce_items(enriched)
        x.clear();x.update(enriched)
        if block_oversized(x):return
        x['state']='analysis';save(x)
        if x.get('profiles'):
            sections=x['profiles'][0]['sections']
            keys=[s['key'] for s in sections]
            focus=','.join(k for k,pattern in [('clinical','клинич|эффект|безопас'),('competition','конкур'),('rights','прав|патент|лиценз'),('market','рынок|коммер|цен'),('cmc','производ'),('regulatory','регистр|одобрен'),('decision','стратег|решен')] if re.search(pattern,q,re.I))
            order=[key for key in dict.fromkeys(re.findall(r'\b(?:clinical|competition|rights|market|cmc|regulatory|decision)\b',focus)) if key in keys]
            if order:
                for a in x['profiles']:a['sections'].sort(key=lambda s:order.index(s['key']) if s['key'] in order else 9)
                x['focus']=order
                x['analysis']='\n\n'.join(a['name']+' · '+a['sections'][0]['title']+'\n'+a['sections'][0]['body'] for a in x['profiles'])
        comparison=semantic_enforcement.trial_comparison(x)
        if comparison:
            x['trial_comparison']=comparison
            x.setdefault('notes',[]).append(comparison['summary'])
            x['summary']=comparison['summary']
        fda_rows=[row for row in x.get('items',[]) if row.get('source')=='FDA Drugs@FDA'
                  and row.get('fda_application') and row.get('source_record_id')]
        fda_summary=''
        if fda_rows and compiled['retrieval'].get('event_classes')==['regulatory']:
            labels={'ORIG':'первичное одобрение','SUPPL':'одобрение дополнения'}
            actions=sorted({(row['date'],labels[row['fda_application']['submission_type']],row['source_record_id'])
                            for row in fda_rows if row['fda_application']['submission_type'] in labels})
            fda_summary='Решения FDA. '+'; '.join(f"{day} — {label} ({ref})" for day,label,ref in actions[:8])+'.'
            if len(actions)>8:fda_summary+=' Полная хронология приведена в списке событий.'
        if x.get('items'):
            import decision_hub
            if not x.get('profiles'):
                x['summary']=' '.join(v for v in ((comparison or {}).get('summary'), x.get('physical_course_note'), (x.get('financial_input_gap') or {}).get('summary'), fda_summary, publication_evidence_runtime.reported_primary_summary(x)) if v) or 'Портфельный разбор по каждому найденному вмешательству.'
                x.pop('analysis',None)
            x.pop('routes',None)
            x['state']='done'
            if x.get('regulatory_retrieval_admission'):
                from regulatory_admission import append_regulatory_summary
                append_regulatory_summary(x)
            save(x)
            decision_hub.ensure(x)
            return

        held_summary=_held_publication_summary(x)
        if held_summary or financial_gap:
            x['summary']=' '.join(v for v in ((financial_gap or {}).get('summary'),held_summary) if v)
        x['state']='done'
    except (research_jobs.Cancelled,research_jobs.Paused) as exc:
        x.update(state='cancelled' if isinstance(exc,research_jobs.Cancelled) else 'paused',summary='Задание отменено; сохранённые результаты доступны.' if isinstance(exc,research_jobs.Cancelled) else 'Работа приостановлена; прогресс сохранён.')
        raise
    except ValueError as e:x.update(state='error',summary=str(e)[:180])
    except Exception:
        import traceback
        traceback.print_exc()
        x.update(state='error',summary='Не удалось завершить анализ. Попробуйте уточнить запрос или повторить поиск.')
    finally:
        try:
            if x.get('regulatory_retrieval_admission'):
                from regulatory_admission import append_regulatory_summary
                append_regulatory_summary(x)
            save(x)
            query_replay.link(store.DATA,x)
        finally:
            if x.pop('_legacy_semaphore',False):LIMIT.release()
            if x.get('state') in ('error','cancelled','paused') or not x.get('items'):R.finish(x['id'],x.get('state','error'))
def run_job(payload):
    value=read(payload['id'])
    if value.get('state')=='done' and value.get('items'):
        import decision_hub
        return decision_hub.ensure(value)
    result=research(value)
    if value.get('state')=='error':raise RuntimeError(value.get('summary','Query failed'))
    return result

def dispatch(op,b):
    if op=='history':
        from query_history import recent
        return recent(store.DATA,offset=b.get('offset',0),limit=b.get('limit',20))
    if op=='interpret':
        return semantic_query.compile_query(b.get('question'),previous=read(b['parent']).get('semantic_query') if b.get('parent') else None,use_model=bool((RUNTIME/'model.gguf').is_file() and b.get('use_model') is not False))
    if op in ('cancel','pause','resume','jobs'):
        identifier=b.get('id');path(identifier)
        if op=='cancel':return research_jobs.request_cancel(identifier)
        if op=='pause':return research_jobs.pause(identifier)
        if op=='resume':
            value=read(identifier)
            if value.get('state')=='paused':
                value['resume_research']=True;save(value)
            import decision_hub
            research_jobs.resume(identifier,{'query':run_job,'dossiers':decision_hub.run_job})
        return research_jobs.status(identifier)
    if op=='relay':return dict(R.read(b.get('id')),serverTime=R.clock())
    if op=='read':
        x=read(b.get('id'))
        x['runtime']=ask_runtime.public(x)
        x['jobs']=research_jobs.status(x['id'])
        if x['jobs']['cancel_requested'] and x.get('state') not in ('done','error','cancelled'):x['state']='cancelled'
        corrected=query_replay.corrected(store.DATA,x)
        if corrected:x['corrected_run_id']=corrected
        return x
    if op!='submit':raise ValueError('Неизвестное действие')
    q=b.get('question')
    if not isinstance(q,str) or not 1<=len(q.strip())<=3000:raise ValueError('Введите от 1 до 3000 символов.')
    requested_as_of=b.get('as_of')
    if requested_as_of is not None:
        if not isinstance(requested_as_of,str):raise ValueError('as_of должен быть датой YYYY-MM-DD')
        cutoff=dt.date.fromisoformat(requested_as_of)
        if cutoff>dt.datetime.now(ZoneInfo('Europe/Moscow')).date():raise ValueError('Будущий научный срез недоступен')
    parent,replay_of=query_replay.original(b,q.strip(),read)
    x=dict(id=uuid.uuid4().hex,pages_full=b.get('pages_full') is True,question=q.strip(),speed=b.get('speed') if b.get('speed') in ('fast','full','deep') else 'full',lane='bulk' if b.get('lane')=='bulk' else 'interactive',preset=b.get('preset')=='early',parent=parent,replay_of=replay_of,runtime=ask_runtime.record('pending'),state='start',created=store.now())
    if 'forecast_request' in b:
        # Optional scientific API input. It enters the ordinary query and the
        # same source/cutoff gates, never a separate benchmark-only shortcut.
        from copy import deepcopy
        import historical_forecast
        request=b['forecast_request']
        if not isinstance(request,dict) or len(json.dumps(request,ensure_ascii=False))>500000:
            raise ValueError('Forecast request exceeds the bounded structured input contract')
        verdict=historical_forecast.validate(request)
        if not verdict['valid']:raise ValueError('Invalid dated forecast input: '+', '.join(map(str,verdict['errors']))[:500])
        if requested_as_of is not None and requested_as_of!=request['cutoff']:
            raise ValueError('Forecast cutoff differs from the requested scientific cutoff')
        requested_as_of=request['cutoff']
        if dt.date.fromisoformat(requested_as_of)>dt.datetime.now(ZoneInfo('Europe/Moscow')).date():
            raise ValueError('Будущий научный срез недоступен')
        x['forecast_request']=deepcopy(request)
    if requested_as_of is not None:x['as_of']=requested_as_of;x['as_of_explicit']=True
    save(x)
    try:research_jobs.submit(x['id'],'query',{'id':x['id']},run_job,lane=x['lane'])
    except research_jobs.QueueFull as exc:
        x.update(state='error',summary='Очередь выбранного типа заполнена. Другие очереди работают независимо.');save(x)
        raise ValueError(x['summary']) from exc
    return dict(id=x['id'])

