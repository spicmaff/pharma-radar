"""Read-only business screening. Download only fixed public archives, never a user prompt."""
import datetime as dt
from email.utils import parsedate_to_datetime
import io, json, re, threading, time, zipfile
from functools import lru_cache
from pathlib import Path
import httpx
import query_fda as q

OB='https://www.fda.gov/drugs/drug-approvals-and-databases/orange-book-data-files'
ZIP='https://www.fda.gov/media/76860/download?attachment='
APP='https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo='
_cache={}
_locks={k:threading.Lock() for k in ('da','ob')}

def _key(s):
    return ' '.join(str(s or '').casefold().split())

@lru_cache(maxsize=1)
def _product_labels():
    file = Path(__file__).with_name('fixtures') / 'fda_indication_labels.json'
    return json.loads(file.read_text())


def _labels(name, end):
    return [record for record in _product_labels() if record['available_by'] <= end
            and _key(name) in {_key(record[k]) for k in ('active_moiety','registry_ingredient','brand')}]


def documented_actions(name, cutoff):
    """Point-in-time US label decisions. Matching a name does not match the dossier's population."""
    try:
        end = dt.date.fromisoformat(cutoff).isoformat()
    except (TypeError, ValueError):
        return []
    return [dict(action, regimen=list(action['regimen']), jurisdiction=record['jurisdiction'],
                 application=record['application'], form=record['form'],
                 applicability='requires_cohort_and_regimen_review',
                 identity_source=dict(record['identity_source']), source=dict(action['source']))
            for record in _labels(name, end) for action in record['actions'] if action['date'] <= end]


def _stamp(s):
    try:return parsedate_to_datetime(s).date().isoformat()
    except (ValueError,TypeError,OverflowError):return None

def _index():
    data,stamp=q._fetch()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        first={}
        for a,t,s,d in q._table(z,'Submissions',['ApplNo','SubmissionType','SubmissionStatus','SubmissionStatusDate']):
            if t==b'ORIG' and s==b'AP' and re.fullmatch(rb'\d{6}',a) and re.fullmatch(rb'\d{4}-\d\d-\d\d',d[:10]):
                first[a]=min(first.get(a,d[:10]),d[:10])
        apps={a:(a.decode(),t.decode(),first[a].decode(),q._decode(n)) for a,t,n in q._table(z,'Applications',['ApplNo','ApplType','SponsorName']) if a in first and t in (b'NDA',b'BLA',b'ANDA')}
        idx={}
        for a,num,brand,ing,form in q._table(z,'Products',['ApplNo','ProductNo','DrugName','ActiveIngredient','Form']):
            if a not in apps:continue
            row=apps[a]+(q._decode(num),q._decode(form),q._decode(ing))
            for term in {_key(q._decode(brand)),_key(row[6])}:
                if term and term not in ('unknown','n/a','none','-'):idx.setdefault(term,[]).append(row)
    return idx,_stamp(stamp)

def _orange():
    buf=bytearray()
    start=time.monotonic()
    with httpx.stream('GET',ZIP,timeout=5,follow_redirects=False) as r:
        r.raise_for_status()
        stamp=_stamp(r.headers.get('last-modified'))
        for b in r.iter_bytes(65536):
            if len(buf)+len(b)>6_000_000 or time.monotonic()-start>9:raise ValueError('archive bound')
            buf.extend(b)
    return _patents(buf),stamp

def _patents(buf):
    idx={}
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        if not 0<z.getinfo('patent.txt').file_size<20_000_000:raise ValueError('table bound')
        with z.open('patent.txt') as f:
            head=f.readline().decode('ascii').strip().split('~')
            cols=[head.index(s) for s in ('Appl_Type','Appl_No','Product_No','Patent_No','Delist_Flag','Submission_Date','Patent_Expire_Date_Text')]
            for line in f:
                parts=line.rstrip(b'\r\n').decode('cp1252',errors='replace').split('~')
                t,a,p,no,deleted,submitted,expiry=(parts[i].strip() for i in cols)
                if t!='N' or not no or deleted=='Y' or not submitted:continue
                try:
                    dates=tuple(dt.datetime.strptime(x,'%b %d, %Y').date().isoformat() for x in (submitted,expiry))
                except ValueError:continue
                idx.setdefault((a,p),[]).append((no,*dates))
    return idx

def _get(k,fn):
    with _locks[k]:
        if k in _cache and _cache[k][0]>time.monotonic():return _cache[k][1]
        try:
            value=fn()
        except (OSError,RuntimeError,KeyError,ValueError,IndexError,EOFError,httpx.HTTPError,zipfile.BadZipFile):
            value=(None,None)
        _cache[k]=(time.monotonic()+(3600 if value[0] is not None else 60),value)
        return value

def _names(xs):
    keys=('name','asset','drug','competitor','intervention')
    if isinstance(xs,str) or isinstance(xs,dict) and any(k in xs for k in keys):xs=[xs]
    seen=set()
    for x in xs or []:
        if isinstance(x,dict):x=next((x.get(k) for k in keys if x.get(k)),None)
        if isinstance(x,str) and _key(x) and _key(x) not in seen:
            seen.add(_key(x))
            yield x.strip()[:240]

def _section(text,review,metrics,sources):
    return dict(text=text,review=review,metrics=metrics,sources=sources)

def _links(rows):
    links=[dict(title='Drugs@FDA · таблицы',url=q.INFO)]
    for a,t in dict.fromkeys(r[:2] for r in rows):
        links.append(dict(title=t+' '+a,url=APP+a))
        if len(links)>=5:break
    return links

from agent_observer import observed_tool
@observed_tool('regulatory', 'decision_industry.analyze')
def analyze(name,kind,conditions,competitors,cutoff):
    end=dt.date.fromisoformat(str(cutoff)[:10]).isoformat()
    idx,stamp=_get('da',_index)
    def lookup(n):
        index = idx or {}
        matches = {r for r in index.get(_key(n), []) if r[2] <= end}
        for product in _labels(n, end):
            for r in index.get(_key(product['registry_ingredient']), []):
                if (r[2] <= end and r[0] == product['application'] and r[4] == product['product_no']
                        and _key(r[5]) == _key(product['form']) and _key(r[6]) == _key(product['registry_ingredient'])):
                    matches.add(r)
        return sorted(matches, key=lambda r:(r[2],r[0],r[4]))
    rows=lookup(name)
    ids=sorted({r[0] for r in rows})
    nda={(r[0],r[4]) for r in rows if r[1]=='NDA'}
    names=sorted({r[6] for r in rows if r[6]})
    links=_links(rows)
    first=rows[0] if rows else None
    if first:
        msg=f'{name} · США. Заявок с первичным одобрением по {end} включительно — {len(ids)}. Самая ранняя — {first[1]} {first[0]} от {first[2]}.'
        if len(names)>1:msg+=' Несколько составов, требуется уточнить продукт.'
    elif idx is None:msg='Выгрузка Drugs@FDA недоступна. Статус в США неизвестен.'
    else:msg=f'{name} · точных совпадений среди одобренных заявок до {end} включительно нет. Возможны другие наименования и неполный охват.'
    review='Сверка по полному названию вещества или бренда. Дата относится к заявке, состав и форма взяты из текущего файла. Показание, актуальная продажа и регистрация в РФ не проверены.'
    if kind=='cell':review+=' Охват клеточных продуктов в Drugs@FDA ограничен.'
    if stamp:review+=f' Файл от {stamp}.'
    if stamp and stamp<end:review+=' Конец периода не покрыт.'
    reg=_section(msg,review,dict(fda_matches=len(ids) if idx is not None else None,first_approval=first[2] if first else None,applications=ids[:12],snapshot=stamp,rf_registered=None),links)
    actions = documented_actions(name, end)
    if actions:
        reg['documented_actions'] = actions
        reg['sources'].extend([actions[0]['identity_source'], *[a['source'] for a in actions]])
        dates = ' '.join(a['date']+' — '+(' + '.join(a['regimen']))+'. '+a['population'] for a in actions)
        reg['text'] += ' Решения FDA по зарегистрированным схемам в США. '+dates
        reg['review'] += ' Связь действующего вещества, соли и таблетки подтверждена инструкцией FDA. Для данного досье сверить состав схемы, линию и подгруппу.'
    with R.step('rights',name):
        counts=None
        patents=[]
        obdate=None
        if nda:
            ob,obdate=_get('ob',_orange)
            if ob is not None:
                patents=sorted({n for k in nda for n,start,stop in ob.get(k,[]) if start<=end<=stop})
                counts=len(patents)
        if counts is None:ip='Сведения о патентах США недоступны.' if nda else 'Нет сопоставленной заявки NDA для проверки в Orange Book.'
        else:ip=f'Orange Book США · по номерам заявок и продуктов найдено патентов с указанным сроком на {end} — {counts}.'
        if patents:ip+=' Номера США — '+', '.join(patents[:4])+'.'
        rights=_section(ip+' Патентная чистота в России не установлена.',
            ('Файл от '+obdate+'. ' if obdate else '')+'Учитываются только записи с датами подачи сведений и окончания срока без отметки о снятии. Это неполный срез, без оценки действительности прав. Проверить российские и евразийские патенты, территорию и лицензию.',
            dict(rf_fto=None,us_patent_count=counts,us_patents=patents[:12],snapshot=obdate),[dict(title='FDA · Orange Book',url=OB)]+(_links([r for r in rows if r[1]=='NDA'])[1:] if nda else []))
    with R.step('cmc',name):
        forms=sorted({r[5] for r in rows if r[5]})
        text='Формы по заявкам США — '+', '.join(forms[:3])+'.' if forms else 'Нет подтверждённых сведений о форме продукта в выборке FDA.'
        prod=_section(text+' Готовность российской площадки не установлена.',
            'Для решения нужны подтверждения прав на выпуск, соответствия площадки, свободных мощностей и бюджета. Заявитель FDA не подтверждает производителя.',
            dict(site_confirmed=None,forms=forms[:8],capacity_confirmed=None,cost_confirmed=None),links)
    with R.step('competitors',name):
        peers=[x for x in _names(competitors) if _key(x)!=_key(name)][:30]
        profiles=[]
        pr=[]
        for x in peers:
            rr=lookup(x)
            if rr and {r[0] for r in rr}.intersection(ids):continue
            profiles.append(dict(name=x,fda_matches=len({r[0] for r in rr}) if idx is not None else None,first_approval=rr[0][2] if rr else None))
            if rr:pr.append(rr[0])
        indications=', '.join(list(_names(conditions))[:3])
        text=('Кандидаты для сравнения по запросу «'+indications+'». ' if indications else '')+('Проверено названий — '+str(len(profiles))+'. ' if profiles else 'Список сопоставимых препаратов пуст. ')
        if profiles:
            text+=('Совпадений с заявками США по названиям — '+str(len(pr))+'. ' if idx is not None else 'Реестр США недоступен. ')+', '.join(p['name'] for p in profiles[:5])+'.'
        comp=_section(text,'До 30 названий из входного списка. Сверка FDA не подтверждает совпадение показания, линии терапии, доступность в РФ или превосходство.',
            dict(peer_count=len(profiles),peers_with_fda=len(pr) if idx is not None else None,profiles=profiles),_links(pr) if peers else [])
    return dict(regulatory=reg,rights=rights,production=prod,competition=comp)

import relay15 as R
