"""Private, reproducible evidence packages. Only source pointers and licensed local analysis are exported."""
import csv
from datetime import datetime, timedelta, timezone
from html import escape
from io import BytesIO, StringIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import export_rights
import evidence_chain
from store import BASE, PLAN, Conflict, db, dump, now, sha, uid

MIME={'zip':'application/zip','csv':'text/csv; charset=utf-8','html':'text/html; charset=utf-8'}
MEMBERS={'csv':'knowledge.csv','html':'dossier.html'}
RULES={'public_source':'pointer, SHA-256, retrieval time and locator only','workspace':'private operator workspace; aggregate assessments and authored calculations','historical_clock':'sources observed locally, conclusions admitted by requested cutoff','expiry_hours':24}


def init(c):
    c.execute('''CREATE TABLE IF NOT EXISTS dossier_export(
        id TEXT PRIMARY KEY,request_key TEXT UNIQUE NOT NULL,request_hash TEXT NOT NULL,asset TEXT NOT NULL,
        created_at TEXT NOT NULL,expires_at TEXT NOT NULL,manifest TEXT NOT NULL,sha256 TEXT NOT NULL,archive BLOB NOT NULL)''')


def csv_cell(value):
    if value is None:return ''
    if type(value) in (float,int):return value
    text=str(value)
    if text.lstrip().startswith(('=','+','-','@')) or text[:1] in ('\r','\t','\n'):
        return "'"+text
    return text


def number_or_fields(data):
    if isinstance(data.get('fact'),dict):return data['fact'].get('value'),data['fact'].get('unit')
    return data.get('value'),data.get('unit')


def serial(value):
    if isinstance(value,(list,dict)):return dump(value)
    return value


def scoped_decision_card(asset,graph,decision_card):
    """Caller-supplied exact identity and cutoff only; never join by name."""
    if not isinstance(decision_card,dict):
        raise ValueError("Explicit decision card must be an object")
    evidence=decision_card.get('evidence') or {}
    cutoff=evidence.get('as_of')
    if (asset!=graph.get('asset_id') or decision_card.get('key')!=asset
            or evidence.get('asset')!=asset or not isinstance(cutoff,str)
            or cutoff!=str(graph.get('as_of',''))[:10]):
        raise ValueError("Decision card identity/cutoff differs from export graph")
    from scientific_source_export import clinical_status
    clinical=clinical_status(decision_card)
    if clinical["present"] and not clinical["valid"]:
        raise ValueError("clinical_dossier_export_requires_rebuild: " + clinical["reason"])
    # Reuse the existing export-rights graph boundary: no scientific source
    # can bypass a missing/redacted SourceSnapshot node in the supplied graph.
    scientific_hashes=set()
    for row in (decision_card.get('publication_evidence') or {}).get('accepted',[]):
        scientific_hashes.add(row.get('snapshot_sha256'))
    for row in (decision_card.get('regulatory_evidence') or {}).get('records',[]):
        scientific_hashes.update(d.get('sha256') for d in row.get('source_documents') or [])
    represented={n.get('hash') or (n.get('data') or {}).get('source_hash')
                 for n in graph.get('nodes',[]) if n.get('type')=='SourceSnapshot'}
    if None in scientific_hashes or not scientific_hashes.issubset(represented):
        raise ValueError("Decision card sources are absent or redacted in export graph")
    # Optional scientific exports require the already sealed ordinary card.
    from decision_hub import trace,research_trace
    if (decision_card.get('trace')!=trace(decision_card)
            or decision_card.get('research_trace')!=research_trace(decision_card)):
        raise ValueError("Decision card research trace is not sealed")
    return decision_card


def render(asset,graph,*,decision_card=None):
    # Reject an invalid supplied clinical card before serializing any graph data.
    if decision_card is not None:
        decision_card=scoped_decision_card(asset,graph,decision_card)
    records=[]
    pointers=[]
    for n in graph['nodes']:
        data=n.get('data',{});val,unit=number_or_fields(data)
        if n['type']=='SourceSnapshot':
            pointers.append({k:n.get(k) for k in ('id','hash','url','version','status')}|{'source':data.get('source'),'locator':data.get('locator')})
        records.append([n['type'],n['id'],n['version'],n['status'],n['label'],serial(val),unit,n.get('url'),n.get('hash') or data.get('source_hash')])
    fields=['type','id','version','status','label','value','unit','url','sha256']
    stream=StringIO(newline='');w=csv.writer(stream);w.writerow(fields)
    for row in records:w.writerow(list(map(csv_cell,row)))
    lines=['<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Pharma Radar · досье</title><style>body{font:15px/1.5 system-ui;color:#182f39;margin:3rem auto;max-width:65rem;padding:0 1.5rem}h1,h2{font-family:Georgia,serif}section{border-top:1px solid #8da3ac;padding:.5rem 0}dl{display:grid;grid-template-columns:12rem 1fr}dd{margin:0;overflow-wrap:anywhere}code,td{overflow-wrap:anywhere}small{color:#36515d}table{width:100%;border-collapse:collapse;table-layout:fixed}td,th{padding:.35rem;text-align:left;border-bottom:1px solid #ddd}header{break-after:avoid}tr{break-inside:avoid}@media print{body{margin:0;font-size:10pt}thead{display:table-header-group}@page{margin:17mm}}</style><main><header><small>PHARMA RADAR · закрытое досье</small>']
    lines+=['<h1>'+escape(asset)+'</h1><p>Состояние локального рабочего пространства на '+escape(graph['as_of'])+'. Численные сценарии зависят от явно принятых предпосылок.</p></header>']
    display={'ClaimVersion':'Утверждения','ParameterBinding':'Привязки параметров','ClinicalCohort':'Когорты','Calculation':'Расчёты','Decision':'Решения','ExpertReview':'Замечания эксперта'}
    for kind,title in display.items():
        subset=[n for n in graph['nodes'] if n['type']==kind]
        if not subset:continue
        lines.append('<section><h2>'+title+'</h2>')
        for n in subset:
            d=n['data'];lines.append('<h3>'+escape(n['label'])+'</h3><p>'+escape(str(n['status']))+' · v'+str(n['version'])+' · <code>'+escape(n['id'])+'</code></p>')
            small={'Причина':d.get('reason') or d.get('rationale'),'Риск':d.get('risk'),'Следующий шаг':d.get('next_step'),'Условие пересмотра':d.get('revisit'),'Параметр':d.get('target'),'Первые 12 месяцев, выручка (RUB)':(d.get('summary') or {}).get('revenue_y1_rub'),'Границы выручки (RUB)':(d.get('identification_bounds') or {}).get('revenue_y1_rub'),'Версия расчёта':d.get('method_version')}
            lines.append('<dl>'+''.join('<dt>'+label+'</dt><dd>'+escape(str(serial(v)))+'</dd>' for label,v in small.items() if v is not None)+'</dl>')
        lines.append('</section>')
    lines.append('<section><h2>Источники</h2><table><thead><tr><th>Источник и локатор</th><th>Адрес</th><th>SHA-256</th></tr></thead><tbody>')
    for p in pointers:
        lines.append('<tr><td>'+escape(str(p.get('source') or '')+' · '+str(p.get('locator') or ''))+'</td><td>'+escape(str(p['url']))+'</td><td>'+escape(str(p['hash']))+'</td></tr>')
    lines.append('</tbody></table></section>')
    extra={}
    if decision_card is not None:
        from scientific_source_export import render_html,render_markdown
        lines.append(render_html(decision_card))
        extra['dossier.md']=render_markdown(decision_card).encode()
    lines.append('</main></html>')
    return {'knowledge.csv':('\ufeff'+stream.getvalue()).encode(),'dossier.html':''.join(lines).encode(),
            'knowledge.json':dump(graph).encode(),'sources.json':dump(pointers).encode()} | extra


def build_archive(graph,*,decision_card=None):
    files=render(graph['asset_id'],graph,decision_card=decision_card)
    registries={f:sha((PLAN/f).read_bytes()) for f in ('method_registry.json','requirements.json') if (PLAN/f).is_file()}
    methods={name:sha((BASE/name).read_bytes()) for name in ('clinical_space.py','economics_ext.py','economics_ledger.py','decision_lab.py','evidence_chain.py') if (BASE/name).is_file()}
    if decision_card is not None:
        for name in ('dossier_export.py','scientific_source_export.py','publication_evidence_runtime.py'):
            path=Path(__file__).parent/name
            if path.is_file():methods[name]=sha(path.read_bytes())
    manifest=dict(schema='pharma-radar-export/1' ,asset_id=graph['asset_id'],as_of=graph['as_of'],revision=graph['revision'],policies=RULES,
                  registries=registries,rendering_software=methods,calculation_versions=[{'id':n['id'],'version':n['data'].get('method_version'),'method_pin':n['data'].get('method_pin'),'valuation_basis':n['data'].get('valuation_basis'),'input_hash':n['data'].get('input_hash'),'result_hash':n['data'].get('result_hash')} for n in graph['nodes'] if n['type']=='Calculation'],
                  members={name:{'size':len(data),'sha256':sha(data)} for name,data in sorted(files.items())})
    files['manifest.json']=dump(manifest).encode()
    out=BytesIO()
    with ZipFile(out,'w') as archive:
        for name,data in sorted(files.items()):
            info=ZipInfo(name,(1980,1,1,0,0,0));info.compress_type=ZIP_DEFLATED
            archive.writestr(info,data)
    contents=out.getvalue()
    if len(contents)>8_000_000:raise ValueError('Размер комплекта превышает лимит 8 МБ')
    return manifest,contents


def create(body):
    if set(body)-{'asset_id','as_of','request_id'}:raise ValueError('Неизвестный параметр экспорта')
    aid=evidence_chain.text_field(body,'asset_id',180);key=evidence_chain.text_field(body,'request_id',128);stamp=now()
    historical=evidence_chain.iso(body['as_of']) if body.get('as_of') else None
    if historical and historical[:10]>stamp[:10]:raise ValueError('Будущий исторический срез недоступен')
    fingerprint=sha(dump(body).encode())
    with db(True) as c:
        init(c)
        prior=c.execute('SELECT * FROM dossier_export WHERE request_key=?',(key,)).fetchone()
        if prior and prior['request_hash']!=fingerprint:raise Conflict('Конфликт повторного экспорта')
        if prior:
            if prior['expires_at']<=stamp:raise ValueError('Срок ссылки истёк. Создайте новый комплект.')
            export_rights.check_delivery(json.loads(prior['manifest']))
            return receipt(prior)
        graph=evidence_chain.graph(aid,min(stamp,historical) if historical else None,connection=c)
        graph=export_rights.redact_graph(graph,export_rights.denied_hashes())
        manifest,data=build_archive(graph)
        manifest.update(export_rights.internal_manifest(graph))
        expires=(datetime.fromisoformat(stamp)+timedelta(hours=24)).isoformat(timespec='microseconds')
        identifier=uid()
        c.execute('DELETE FROM dossier_export WHERE expires_at<=?',(stamp,))
        c.execute('INSERT INTO dossier_export VALUES(?,?,?,?,?,?,?,?,?)',(identifier,key,fingerprint,aid,stamp,expires,dump(manifest),sha(data),data))
        return receipt(c.execute('SELECT * FROM dossier_export WHERE id=?',(identifier,)).fetchone())


def receipt(r):
    manifest=export_rights.public_manifest(json.loads(r['manifest']))
    return {'id':r['id'],'status':'available','as_of':manifest['as_of'],'revision':manifest['revision'],'created_at':r['created_at'],'expires_at':r['expires_at'],'sha256':r['sha256'],'manifest':manifest}


def read(identifier,kind):
    if kind not in MIME or len(identifier)!=32:raise KeyError('Комплект не найден')
    with db() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='dossier_export'").fetchone():raise KeyError('Комплект не найден')
        row=c.execute('SELECT * FROM dossier_export WHERE id=?',(identifier,)).fetchone()
    if not row:raise KeyError('Комплект не найден')
    if row['expires_at']<=now():raise TimeoutError('Срок комплекта истёк')
    export_rights.check_delivery(json.loads(row['manifest']))
    raw=row['archive']
    if sha(raw)!=row['sha256']:raise ValueError('Ошибка проверки целостности архива')
    if kind!='zip':
        with ZipFile(BytesIO(raw)) as z:raw=z.read(MEMBERS[kind])
        if sha(raw)!=json.loads(row['manifest'])['members'][MEMBERS[kind]]['sha256']:raise ValueError('Ошибка целостности представления')
    return raw,MIME[kind]
