"""Source-linked local rendering. No network, admission, background jobs or database writes."""
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import curated_evidence as ce
import patent_landscape as patent
import ru_market
import store

@lru_cache(maxsize=1)
def _case():
    try:
        doc=json.loads(Path(__file__).with_name('atlas_data.json').read_text(encoding='utf-8'))
        return next(x for x in doc['human']['cases'] if x['id']=='capivasertib' and x['blind_eligible'] is False)
    except (OSError,ValueError,KeyError,TypeError,StopIteration):
        return None

_STATUS={'COMPLETED':'завершено','TERMINATED':'прекращено','RECRUITING':'идёт набор','ACTIVE_NOT_RECRUITING':'продолжается без набора','NOT_YET_RECRUITING':'набор не начат','SUSPENDED':'приостановлено','WITHDRAWN':'отозвано','ENROLLING_BY_INVITATION':'набор по приглашению','UNKNOWN':'статус не указан'}

def profile(c,aid):
    at=store.now()
    d=store.dossier(c,aid,private=False)
    acc,_=ce.projected_claims(c,aid,d.get('claims',[]),at)
    sources={};sections=[]
    def source(sid,label,url=None,date=None):
        if url and (not url.startswith('https://') or not urlsplit(url).hostname):
            return None
        sources[sid]=dict(id=sid,label=label,url=url,date=date)
        return sid
    def section(key,title,body,*ids):
        sections.append(dict(key=key,title=title,body=body,source_ids=list(dict.fromkeys(i for i in ids if i))))
    clinical=[];reg=[];refs=[];rrefs=[]
    for item in acc:
        if item.get('verified') is not True:continue
        sid=source('doc-'+item['source_hash'][:16],item['locator'],item['url'])
        if not sid:continue
        if 'конечн' in item['label'].lower():
            clinical.append(item['text']);refs.append(sid)
        else:
            reg.append(item['label']+' — '+item['text']);rrefs.append(sid)
    trials=[]
    for row in d.get('studies',[]):
        active=ce.current_trial(c,row,at)
        if not active:continue
        trial,src=active
        nct=trial['nct']; phase=trial['phase'].replace('PHASE','фаза ').replace('N/A','фаза не указана')
        status=_STATUS.get(trial['status'],trial['status'])
        trials.append(f"{nct}, {phase}, {status}. Обновление записи {trial['update_date']}.")
        refs.append(source(trial['snapshot_id'],'ClinicalTrials.gov · '+nct,src['url'],trial['update_date']))
    if not clinical:
        clinical.append('Проверенный сравнительный эффект в досье отсутствует. Статус протокола не показывает результат лечения.')
    section('clinical','Клинические доказательства',' '.join(clinical+trials[:3]),*refs)
    cap=_case() if aid=='capivasertib' else None
    cid=source('case-cap-5',cap['source']) if cap else None
    if cap:
        section('competition','Конкуренты','В разборе предложено сравнить алпелисиб и инаволисиб. Сначала нужно сопоставить биомаркеры и линию терапии. Прямое доказательство превосходства над этими двумя препаратами в досье отсутствует.',cid)
    elif aid in ('lecanemab','donanemab'):
        alt='donanemab' if aid=='lecanemab' else 'lecanemab'
        other=c.execute("SELECT name,payload FROM asset WHERE id=?",(alt,)).fetchone()
        extra=[];txt='Сопоставимого досье с подтверждённым результатом не найдено.'
        if other and acc:
            checks,_=ce.projected_claims(c,alt,json.loads(other['payload']).get('claims',[]),at)
            chk=next((x for x in checks if 'конечн' in x['label'].lower()),None)
            if chk:
                extra.append(source('doc-'+chk['source_hash'][:16],other['name']+' · '+chk['locator'],chk['url']))
                txt=other['name']+' — кандидат для сравнения при ранней болезни Альцгеймера. До ранжирования нужно сопоставить исходную тяжесть, шкалы и время наблюдения. Сравнение разных исследований не доказывает превосходство.'
        section('competition','Конкуренты',txt,*extra)
    else:
        section('competition','Конкуренты','Список прямых альтернатив для этой популяции не подтверждён. Нужна сверка показания, линии лечения, дизайна исследования и конечных точек.')
    ip='Для РФ и ЕАПВ не подтверждены применимость патентных требований, статус семейства и договорные права. Дата свободного выхода неизвестна.'
    ipids=[]
    if aid=='capivasertib':
        dbfile=c.execute('PRAGMA database_list').fetchone()[2]
        if dbfile:
            ob=patent.status(aid,as_of=at,db_path=dbfile)
            if ob['status']=='listed':
                snap=ob['snapshot'];count=ob['summary']['distinct_patents']
                ipids.append(source('ob-'+snap['projection_sha256'][:12],'FDA Orange Book · NDA '+ob['application_no']+' · '+str(snap.get('edition') or 'США'),patent.DOC,snap['as_observed_at'][:10]))
                ip=f'В американской выгрузке Orange Book для Truqap найдено патентов по уникальным номерам — {count}. '+ip
        if cap:
            ip+=' В авторском разборе патентный риск назван причиной отложить быстрый запуск дженерика.'
            ipids.append(cid)
    section('rights','Патенты и права',ip,*ipids)
    market='Объём российского рынка и чистая выручка производителя не установлены. Нужны размер доступной когорты, цены закупок и условия финансирования.'
    mids=[]
    if cap:
        market+=' Для этого показания особенно важен охват молекулярной диагностикой.'
        mids.append(cid)
    if aid=='capivasertib':
        view=ru_market.market_view(c,dict(asset_id=aid,as_of=at))
        offer=next((row for row in view['observations'] if row['state']=='active' and row['stage']=='retail_listing' and row['source_basis']=='verified_retail_listing' and row['source_ref']==ru_market.RETAIL_URL and row['currency']=='RUB' and row['pack_price_low']==row['pack_price_high'] and row['pack_price_low'] is not None),None)
        if offer:
            price=('{:,.2f}'.format(float(offer['pack_price_low']))).replace(',',' ').replace('.',',').removesuffix(',00')
            market=f"В архиве на {offer['effective_date']} «{offer['sku']}» предлагалась за {price} ₽. Это розничное предложение, цена состоявшейся сделки неизвестна. "+market
            mids.append(source('retail-'+offer['source_hash'][:16],'Розничное предложение · '+offer['sku'],offer['source_ref'],offer['effective_date']))
    section('market','Коммерческий потенциал в России',market,*mids)
    section('cmc','Производство',('В авторском разборе таблетированная форма названа аргументом в пользу изучения локализации. Требования к площадке и свободная мощность «Изварино Фарма» не подтверждены.' if cap else 'Нет подтверждения пригодности конкретной площадки, доступной мощности и стоимости переноса производства.'),cid)
    section('regulatory','Регистрация',' '.join(reg+['Актуальные условия допуска и возмещения в РФ требуют отдельной проверки.']) if reg else 'В досье нет подтверждённого регуляторного вывода. Страна проведения исследования не подтверждает регистрацию.',*rrefs)
    if cap:
        decision=cap['decision']+'. '+cap['detail']+' Это вывод приложенного разбора. Независимое экспертное согласование и коммерческий допуск не подтверждены.'
        summary='Для «Изварино Фарма» в приложенном разборе предложено наблюдать за активом и оценить лицензию. ' + ('Основания для проверки — результат CAPItello-291 в биомаркерной группе и возможность изучить локализацию таблетированной формы.' if any('CAPItello' in x for x in clinical) else 'Для вывода нужно повторно подтвердить клинические данные.')
    else:
        decision='Следующий шаг — проверить применимость результатов к целевой группе и собрать отдельные основания для разработки, лицензирования и производства. Выбрать маршрут по этим данным пока нельзя.'
        summary='Сравнительный клинический результат в досье есть. Коммерческая применимость в России пока не установлена.' if any('конечн' in x['label'].lower() for x in acc) else 'Досье содержит сигнал для проверки. Подтверждённых оснований для выбора маршрута пока недостаточно.'
    section('decision','Стратегия для компании',decision,cid)
    return dict(id=aid,name=d['name'],summary=summary,sections=sections,sources=list(sources.values()))
