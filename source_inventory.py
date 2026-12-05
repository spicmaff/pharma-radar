"""Dated source denominators, local holdings and per-question coverage. Reading an inventory never makes a network request."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import re
import sqlite3

import store

BASE=Path(__file__).resolve().parent
SNAPSHOT=BASE/'fixtures'/'source_inventory.json'
SCHEMA='source-inventory/1'


def _row(key,label,count,unit,scope,as_of,url,limit='',status=None):
    return dict(id=key,label=label,count=count,unit=unit,scope=scope,as_of=as_of,url=url,limit=limit,
                status=status or ('ok' if count is not None else 'unavailable'))


def local_view(data,atlas):
    info=atlas['inventory']; at=atlas['meta']['at']
    local=[_row('atlas','Карта исследований',len({r['nct'] for r in info['records']}),'уникальных NCT',
                'Фиксированная выборка для проверки полноты',at,'#atlas/map',
                f"{info['complete']} записей заполнены по всем {len(info['fields'])} полям карты.")]
    db=(data/'radar.sqlite3').resolve()
    trials=assets=observations=None; captured=None; source_rows=[]
    if db.is_file():
        try:
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=2)) as c:
                trials=c.execute('SELECT COUNT(DISTINCT nct) FROM study').fetchone()[0]
                assets=c.execute('SELECT COUNT(*) FROM asset').fetchone()[0]
                observations,captured=c.execute('SELECT COUNT(*),MAX(captured) FROM observation').fetchone()
                source_rows=c.execute('SELECT source,COUNT(*),MAX(captured) FROM observation GROUP BY source ORDER BY source').fetchall()
        except sqlite3.Error:
            trials=assets=observations=captured=None;source_rows=[]
    local.extend([
        _row('local_trials','Локальное зеркало исследований',trials,'уникальных NCT','Таблица study в сохранённой базе',captured,'#radar'),
        _row('active_catalog','Локальный каталог',assets,'объектов досье','Таблица asset',captured,'#radar'),
        _row('local_observations','Архив первоисточников',observations,'сохранённых наблюдений','Все источники локальной базы',captured,'#radar',
             'У одного протокола может быть несколько версий.'),
    ])
    for key,count,stamp in source_rows:
        local.append(_row('archive_'+key,'Архив · '+key,count,'сохранённых наблюдений',key,stamp,'#radar'))
    return local


def _retrieval_coverage(question):
    """Project saved acquisition evidence; links/catalogues do not imply coverage."""
    inventory=question.get("source_inventory")
    saved=inventory.get("retrieval_coverage") if isinstance(inventory,dict) else None
    if not isinstance(saved,dict) or not saved:return None
    value=deepcopy(saved)
    value["world_recall"]=None
    value["counting_note"]=("Выдачи источников и поисковые потоки пересекаются; их знаменатели не суммируются. "
                            "unique_records — алгоритмические группы записей, не число подтверждённых исследований. "
                            "Неизвестный остаток и ограниченный доступ сохраняются явно.")
    return value


def _retrieval_execution(question):
    # Keep invocation/cache/budget accounting separate from cumulative source lanes.
    receipt=question.get("integration_research")
    if not isinstance(receipt,dict) or not receipt:return None
    keys=("schema","status","requested_mode","cache_hit","network_requests","model_calls",
          "report_sha256","limits")
    return deepcopy({key:receipt[key] for key in keys if key in receipt})


def query_view(question,decision):
    spec={**(question.get('params') or {}),**(question.get('query_spec') or {})}
    items=question.get('items'); ledger=question.get('event_ledger'); d=decision or {}
    nct={r['nct'] for r in items if isinstance(r,dict) and re.fullmatch(r'NCT[0-9]{8}',str(r.get('nct','')))} if isinstance(items,list) else None
    if isinstance(ledger,list):
        events=len({r['event_id'] for r in ledger if isinstance(r,dict) and r.get('event_id')})
    elif isinstance(items,list) and all(isinstance(r,dict) and r.get('event_id') for r in items):
        events=len({r['event_id'] for r in items})
    else:
        events=None
    coverage=[]
    for row in question.get('coverage') or []:
        keys=('country','total','loaded','results_total','results_loaded','updates_loaded','first_total','first_loaded','cells_total',
              'cells_loaded','status','pages','failed','reasons','truncated','version_excluded','indication_excluded','retries','mode')
        entry={k:row[k] for k in keys if k in row}
        if row.get('status')=='unavailable':entry['loaded']=None
        coverage.append(entry)
    action_counts=d.get('counts') if isinstance(d.get('counts'),dict) else None
    return dict(id=question.get('id'),created=question.get('created'),state=question.get('state'),start=spec.get('start'),end=spec.get('end'),
                countries=spec.get('countries'),site_countries=spec.get('site_countries'),period_mode=spec.get('period_mode'),
                kinds=spec.get('kinds'),phases=spec.get('phases'),indication=spec.get('text'),
                product_scope=spec.get('product_scope'),event_classes=spec.get('event_classes'),treatment_only=spec.get('treatment_only'),
                unique_trials=len(nct) if nct is not None else None,dated_events=events,product_dossiers=d.get('total'),
                completed_dossiers=d.get('done'),dossier_status=d.get('state'),action_counts=action_counts,
                coverage=coverage,source_coverage=question.get('source_coverage') or [],direct_registry=question.get('direct_registry'),
                retrieval_coverage=_retrieval_coverage(question),retrieval_execution=_retrieval_execution(question),
                limits='Региональные выдачи и группы дат пересекаются. Число total в регионе относится к обновлениям, results_total — к первым публикациям результатов.')


def inventory(question_id=None):
    if question_id is not None and (not isinstance(question_id,str) or not re.fullmatch('[a-f0-9]{32}',question_id)):
        raise ValueError('Неверный номер вопроса.')
    snapshot=json.loads(SNAPSHOT.read_text(encoding='utf-8'))
    atlas=json.loads((BASE/'atlas_data.json').read_text(encoding='utf-8'))['compact']
    query=None
    if question_id:
        path=store.DATA/'questions'/(question_id+'.json')
        if not path.is_file():raise ValueError('Вопрос не найден.')
        question=json.loads(path.read_text(encoding='utf-8'))
        status_file=store.DATA/'decisions-v5'/question_id/'status.json'
        try:
            decisions=json.loads(status_file.read_text(encoding='utf-8'))
        except FileNotFoundError:
            decisions=None
        query=query_view(question,decisions)
    return dict(schema=SCHEMA,as_of=snapshot['as_of'],sources=snapshot['sources'],local=local_view(store.DATA,atlas),
                query=query,limits='Публичные реестры пересекаются. Протоколы, заявки, регуляторные сообщения и публикации имеют разные единицы учёта.')
