"""Bounded US initial-approval search against the authoritative Drugs@FDA data tables."""
import datetime as dt
import hashlib, io, re, threading, time, zipfile
from email.utils import parsedate_to_datetime
import httpx

SOURCE='https://www.fda.gov/media/89850/download?attachment='
INFO='https://www.fda.gov/drugs/drug-approvals-and-databases/drugsfda-data-files'
cache={}; lock=threading.Lock()

def _fetch():
    with lock:
        if cache.get('expires',0)>time.monotonic():return cache['body'],cache['stamp']
        buf=bytearray()
        start=time.monotonic()
        with httpx.stream('GET',SOURCE,timeout=httpx.Timeout(7,connect=4),follow_redirects=False) as r:
            r.raise_for_status()
            stamp=r.headers.get('last-modified')
            for chunk in r.iter_bytes(65536):
                if len(buf)+len(chunk)>16_000_000 or time.monotonic()-start>14:raise ValueError('download bounds')
                buf.extend(chunk)
        data=bytes(buf)
        if not zipfile.is_zipfile(io.BytesIO(data)):raise ValueError('missing zip')
        cache.update(body=data,stamp=stamp,expires=time.monotonic()+3600)
        return data,stamp

def _table(z,name,fields):
    info=z.getinfo(name+'.txt')
    if not 0<info.file_size<=80_000_000:raise ValueError('table bounds')
    with z.open(info) as f:
        cols=f.readline().decode('ascii').strip().split('\t')
        indexes=[cols.index(k) for k in fields]
        required=max(indexes)
        for raw in f:
            parts=raw.rstrip(b'\r\n').split(b'\t')
            if len(parts)>required:
                yield tuple(parts[i] for i in indexes)

def _decode(x):return x.decode('cp1252',errors='replace').strip()[:400]

def _parse(data,stamp,start,end):
    notes=['FDA США · первичное одобрение заявки NDA или BLA, без дженериков ANDA и дополнений SUPPL. Только FDA TYPE 1 по NDA помечается новой молекулой. Охват клеточных продуктов неполный.']
    if stamp:
        try:
            stamp=parsedate_to_datetime(stamp).date().isoformat()
            notes.append('Дата изменения файла FDA — '+stamp+'.'+(' Часть периода после этой даты не проверена.' if stamp<end else ''))
        except (ValueError,TypeError,OverflowError):stamp=None
    if not stamp:notes.append('Дата изменения выгрузки FDA неизвестна.')
    lo,hi=start.encode(),end.encode()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        classes={i:_decode(code) for i,code in _table(z,'SubmissionClass_Lookup',['SubmissionClassCodeID','SubmissionClassCode'])}
        first={}
        for aid,cls,typ,num,st,when in _table(z,'Submissions',['ApplNo','SubmissionClassCodeID','SubmissionType','SubmissionNo','SubmissionStatus','SubmissionStatusDate']):
            date=when[:10]
            if typ!=b'ORIG' or st!=b'AP' or not re.fullmatch(rb'[0-9]{6}',aid) or len(date)!=10:continue
            val=(date,num,cls)
            if aid not in first or val<first[aid]:first[aid]=val
        selected={i:v for i,v in first.items() if lo<=v[0]<=hi}
        apps={i:(typ.decode(),_decode(s)) for i,typ,s in _table(z,'Applications',['ApplNo','ApplType','SponsorName']) if i in selected and typ in (b'NDA',b'BLA')}
        products={}
        for i,trade,act in _table(z,'Products',['ApplNo','DrugName','ActiveIngredient']):
            if i in apps:products.setdefault(i,set()).add((_decode(trade),_decode(act)))
    items=[]
    archive_sha256=hashlib.sha256(data).hexdigest()
    for aid,(typ,sponsor) in apps.items():
        d,n,cls=selected[aid];key=aid.decode();day=dt.date.fromisoformat(d.decode()).isoformat()
        cls=classes.get(cls,'')
        mol=typ=='NDA' and bool(re.match(r'^TYPE 1(?:/|$)',cls))
        products_i=products.get(aid,set())
        active=' / '.join(sorted({x[1] for x in products_i if x[1]}))[:260]
        trade=' / '.join(sorted({x[0] for x in products_i if x[0]}))[:200]
        name=active or trade or typ+key
        label=typ+' '+key
        items.append(dict(name=name,product_named=bool(active or trade),nct='',kind='molecule' if mol else 'unknown',countries=['US'],event='regulatory',
            date=day,date_basis='action_date',effective_date=day,regulatory_class='marketing_authorization',
            event_type='original_marketing_approval',new_molecule=True if mol else None,
            source_record_id=label+' ORIG '+n.decode('ascii'),source_version=archive_sha256,geo_role='regulator',
            title=' · '.join(x for x in [trade,label,sponsor,cls] if x),source='FDA Drugs@FDA',
            url='https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo='+key,
            phase='',status='AP',observation_id='fda-orig-'+key+'-'+n.decode('ascii'),asset_id='',
            reason=('FDA классифицирует заявку как новую молекулярную сущность. ' if mol else 'Тип продукта требует проверки. ')+'Первичное одобрение в США не подтверждает применимость в России.'))
    items.sort(key=lambda a:(a['kind']=='molecule',a['date'],a['name']),reverse=True)
    return dict(items=items,notes=notes,total=len(items),last_modified=stamp,source=INFO,archive_sha256=archive_sha256,available=True)

def _named_product_match(query, active, brand, application_type):
    term = query.strip().casefold()
    if term in {active.casefold(), brand.casefold()}:
        return bool(term)
    # A base-name search returns separately identified US biological products;
    # the suffix and exact application stay attached. Do not equate their effects.
    return (application_type == 'BLA' and bool(re.fullmatch(r'[a-z]{4,}', term))
            and bool(re.fullmatch(re.escape(term) + '-[a-z]{4}', active.casefold())))


def _named_actions(data, stamp, start, end, product):
    try:
        stamp = parsedate_to_datetime(stamp).date().isoformat() if stamp else None
    except (TypeError, ValueError, OverflowError):
        stamp = None
    sha = hashlib.sha256(data).hexdigest()
    items = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        apps = {a: (_decode(t), _decode(s)) for a, t, s in
                _table(archive, 'Applications', ['ApplNo', 'ApplType', 'SponsorName'])
                if t in (b'NDA', b'BLA') and re.fullmatch(rb'[0-9]{6}', a)}
        matched = {}
        for app, trade, active, form in _table(archive, 'Products', ['ApplNo', 'DrugName', 'ActiveIngredient', 'Form']):
            if app not in apps:
                continue
            name, brand, presentation = map(_decode, (active, trade, form))
            if _named_product_match(product, name, brand, apps[app][0]):
                matched.setdefault(app, set()).add((name, brand, presentation))
        classes = {i: _decode(code) for i, code in _table(archive, 'SubmissionClass_Lookup',
                                                           ['SubmissionClassCodeID', 'SubmissionClassCode'])}
        documents = {}
        if matched and 'ApplicationDocs.txt' in archive.namelist():
            fields = ['ApplNo','SubmissionType','SubmissionNo','ApplicationDocsTypeID','ApplicationDocsURL','ApplicationDocsDate']
            for aid, stage, number, kind, url, published in _table(archive,'ApplicationDocs',fields):
                if aid not in matched or kind not in {b'1',b'2'}:
                    continue
                key = (aid,stage.strip(),number)
                documents.setdefault(key,[]).append(dict(role='letter' if kind==b'1' else 'label',
                    url=_decode(url),index_date=_decode(published)[:10]))
        fields = ['ApplNo', 'SubmissionClassCodeID', 'SubmissionType', 'SubmissionNo', 'SubmissionStatus', 'SubmissionStatusDate']
        for app, cls, stage, number, status, stamp_date in _table(archive, 'Submissions', fields):
            if app not in matched or stage not in {b'ORIG', b'SUPPL'} or status != b'AP':
                continue
            day = dt.date.fromisoformat(_decode(stamp_date[:10])).isoformat()
            if not start <= day <= end:
                continue
            app_type, sponsor = apps[app]
            app_no, stage_name, sequence = map(_decode, (app, stage, number))
            orig = stage == b'ORIG'
            products = [dict(active_ingredient=a, brand=b, form=f) for a, b, f in sorted(matched[app])]
            names = sorted({r['active_ingredient'] for r in products if r['active_ingredient']})
            brands = sorted({r['brand'] for r in products if r['brand']})
            record = f'{app_type} {app_no} {stage_name} {sequence}'
            code = classes.get(cls, '')
            mol = orig and app_type == 'NDA' and bool(re.match(r'^TYPE 1(?:/|$)', code))
            items.append(dict(name=' / '.join(names or brands), product_named=True, product_names=names,
                source_interventions=names + brands, nct='', kind='molecule' if mol else 'unknown',
                countries=['US'], geo_role='regulator', event='regulatory', regulatory_class='marketing_authorization',
                date=day, effective_date=day, date_basis='action_date', phase='', status='AP',
                new_molecule=True if mol else None, event_type='original_marketing_approval' if orig else 'supplement_approval',
                source_regulatory_action='initial_approval' if orig else 'supplement_approval',
                fda_application=dict(number=app_no, type=app_type, submission_type=stage_name,
                                     submission_number=sequence, submission_class=code, products=products,
                                     documents=documents.get((app,stage,number),[])),
                source_record_id=record, source_version=sha, source_snapshot_sha256=sha,
                title=' · '.join([*brands, record, sponsor, code]), source='FDA Drugs@FDA',
                source_product_match=product, url='https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo='+app_no,
                observation_id=f'fda-{stage_name.lower()}-{app_no}-{sequence}', asset_id='',
                reason='Датированное решение FDA по заявке. Состав изменения и историческая форма требуют документа соответствующего решения.'))
    return dict(items=sorted(items, key=lambda r: (r['date'], r['source_record_id'])),
                notes=['Поименный поиск датированных решений FDA (ORIG/AP и SUPPL/AP). Формы перечислены по текущей таблице Products.'],
                total=len(items), scope="named_NDA_BLA_original_and_supplement_approvals",
                last_modified=stamp, source=INFO, archive_sha256=sha, available=True)


def fda(start,end, product=None):
    if dt.date.fromisoformat(start)>dt.date.fromisoformat(end):raise ValueError('Обратный интервал FDA.')
    try:
        if product:
            return _named_actions(*_fetch(), start, end, product)
        return _parse(*_fetch(),start,end)
    except (httpx.HTTPError,ValueError,KeyError,zipfile.BadZipFile,OSError,RuntimeError,EOFError):
        return dict(items=[],notes=['Выгрузка FDA недоступна или изменила формат. Число решений за период неизвестно.'],total=None,available=False,source=INFO,last_modified=None)
