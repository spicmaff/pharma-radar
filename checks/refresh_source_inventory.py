"""Refresh release metadata outside the web server. Only public metadata and counters enter the snapshot."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import io
import json
from pathlib import Path
import re
import sys
import zipfile

import httpx
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import query_fda

CT='https://clinicaltrials.gov/api/v2/'
PMC='https://www.ebi.ac.uk/europepmc/webservices/rest/search'
PUB='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/einfo.fcgi'
UMIN='https://center6.umin.ac.jp/cgi-open-bin/ctr_e/index.cgi'
EUDRA='https://www.clinicaltrialsregister.eu/ctr-search/search'
EMA='https://www.ema.europa.eu/en/documents/report/medicines-output-medicines_json-report_en.json'
OB='https://www.fda.gov/media/76860/download?attachment='

def get(url,params=None,bound=10_000_000):
    with httpx.stream('GET',url,params=params,timeout=httpx.Timeout(12,connect=4),follow_redirects=False) as r:
        r.raise_for_status()
        data=bytearray()
        for b in r.iter_bytes(65536):
            if len(data)+len(b)>bound:raise ValueError('Response too large')
            data.extend(b)
        return bytes(data),r.headers


def integer(value):
    if str(value).isdigit():
        return int(value)
    raise ValueError('Invalid count')


def count_ct():
    source=json.loads(get(CT+'version')[0])
    records=json.loads(get(CT+'studies',dict(countTotal='true',pageSize=1,fields='NCTId'))[0])
    return integer(records['totalCount']),source['dataTimestamp'],dict(version=source['apiVersion'],method='totalCount; без фильтров и без отбора по типу исследования')


def count_pubmed():
    obj=json.loads(get(PUB,dict(db='pubmed',retmode='json'))[0])['einforesult']['dbinfo'][0]
    if obj['dbname']!='pubmed':raise ValueError('Invalid database')
    return integer(obj['count']),obj['lastupdate'].replace('/','-'),dict(method='NCBI EInfo db=pubmed, dbinfo.count')


def count_pmc():
    obj=json.loads(get(PMC,dict(query='*:*',resultType='idlist',pageSize=1,format='json'))[0])
    return integer(obj['hitCount']),None,dict(method='Europe PMC search, query=*:*; hitCount')


def count_fda():
    data,stamp=query_fda._fetch()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        ids={a.strip().zfill(6) for a, in query_fda._table(z,'Applications',['ApplNo']) if re.fullmatch(rb'\d{1,6}',a.strip())}
    if not ids:raise ValueError('Invalid FDA index')
    return len(ids),parsedate_to_datetime(stamp).isoformat(),dict(method='Уникальные ApplNo в Applications.txt из выгрузки Drugs@FDA')


def count_ctis():
    url='https://euclinicaltrials.eu/ctis-public-api/search'
    payload=dict(pagination=dict(page=1,size=10),sort=dict(property='decisionDate',direction='DESC'),searchCriteria={})
    r=httpx.post(url,json=payload,timeout=httpx.Timeout(10,connect=4),follow_redirects=False)
    r.raise_for_status()
    if len(r.content)>2_000_000:raise ValueError('CTIS response size')
    obj=r.json();meta=obj['pagination'];count=integer(meta['totalRecords'])
    if len(obj['data'])!=min(count,10):raise ValueError('Invalid CTIS page')
    return count,None,dict(method='Публичный поиск CTIS без фильтров: pagination.totalRecords',api_url=url)


def count_ema():
    obj=json.loads(get(EMA)[0]);rows=obj['data']
    all_rows=integer(obj['meta']['total_records'])
    if len(rows)!=all_rows:raise ValueError('EMA catalog size')
    human=sum(v.get('category')=='Human' for v in rows)
    return human,obj['meta']['timestamp'],dict(all_categories=all_rows,method='Число записей category=Human в официальном JSON EMA')


def count_umin():
    pattern=r'<td>\s*((?:UMIN\d{9}_?|C\d{9}))\s*<hr'
    def page(number):
        s=get(UMIN,dict(page=number))[0].decode('utf-8','replace')
        position=re.search(r'>(\d+)/(\d+)</font>',s,re.I)
        ids=re.findall(pattern,s,re.I)
        if not position or int(position[1])!=number or len(set(ids))!=len(ids) or not ids:raise ValueError('Invalid page')
        return int(position[2]),len(ids)
    pages,size=page(1)
    if not 1<=pages<5000 or size>100:raise ValueError('Invalid pagination')
    last,n=page(pages)
    if last!=pages or n>size:raise ValueError('Unstable pagination')
    return (pages-1)*size+n,None,dict(pages=pages,first_page_size=size,last_page_size=n,
              method='Последняя страница официального списка: (страницы − 1) × размер полной страницы + число ID на последней')


def count_eudra():
    raw=get(EUDRA)[0].decode();text=' '.join(re.sub('<[^>]+>',' ',html.unescape(raw)).split())
    m=re.search(r'currently displays ([\d,]+) clinical trials with a EudraCT protocol',text,re.I)
    if not m:raise ValueError('Missing published count')
    old=re.search(r'information on ([\d,]+) older paediatric trials',text,re.I)
    return integer(m[1].replace(',','')),None,dict(older_paediatric=int(old[1].replace(',','')) if old else None,method='Счётчик протоколов на официальной странице EU Clinical Trials Register')


def count_orange():
    body,head=get(OB,bound=18_000_000)
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        entry=next(k for k in z.namelist() if k.casefold().endswith('products.txt'))
        with z.open(entry) as f:
            fields=f.readline().decode('cp1252').strip().split('~')
            keys=[fields.index(n) for n in ('Appl_Type','Appl_No','Product_No')]
            ids={tuple(line[i] for i in keys) for raw in f if (line:=raw.rstrip(b'\r\n').split(b'~')) and len(line)>max(keys)}
    if not ids:raise ValueError('Invalid Orange Book')
    stamp=head.get('last-modified')
    return len(ids),parsedate_to_datetime(stamp).isoformat() if stamp else None,dict(method='Уникальные сочетания типа заявки, номера заявки и номера продукта в products.txt')


# The reference URL is suitable for the user to open and verify the figure.
SOURCES=(
 ('ctgov','ClinicalTrials.gov','протоколов NCT','Публичная база всех интервенционных и наблюдательных исследований','Поиск Atlas применяет ограничения вопроса и читает первичные публикации, результаты и обновления.',CT+'studies?countTotal=true&pageSize=1&fields=NCTId','Поиск протоколов',count_ct),
 ('pubmed','PubMed','библиографических записей','Вся база PubMed','PMID обозначает публикацию. Несколько PMID могут описывать одно исследование.',PUB+'?db=pubmed&retmode=json','Поиск литературы',count_pubmed),
 ('europe_pmc','Europe PMC','библиографических записей','Весь поисковый индекс Europe PMC','Включает записи PubMed и другие источники, в том числе препринты.',PMC+'?query=*%3A*&resultType=idlist&pageSize=1&format=json','Поиск литературы',count_pmc),
 ('drugs_fda','Drugs@FDA','заявок','Все уникальные заявки в публикации FDA','В подборке новых событий поиск ограничен датированными первичными одобрениями NDA/BLA. Зарегистрированная заявка и клиническое исследование — разные единицы.',query_fda.INFO,'Регуляторный поиск · США',count_fda),
 ('ema_epar','EMA · Medicines / EPAR','записей о лекарствах для людей','Категория Human официальной выгрузки EMA','Опубликованный регуляторный контекст полного досье. В списке есть разные статусы заявок.',EMA,'Дополнение FULL · ЕС',count_ema),
 ('orange_book','FDA Orange Book','записей о продукте','Продукты в таблице Orange Book, уникальные по типу и номеру заявки и номеру продукта','Данные входят в разбор американских патентов и эксклюзивности.', 'https://www.fda.gov/drugs/drug-approvals-and-databases/orange-book-data-files','Дополнение досье · США',count_orange),
 ('umin','UMIN-CTR','публичных регистрационных записей','Все страницы официального английского списка UMIN','Текущий поиск событий читает последние 100 строк. Полнота старых дат и имя продукта ограничены.',UMIN,'Ограниченный поиск · Япония',count_umin),
 ('euctr','EU Clinical Trials Register / EudraCT','протоколов EudraCT','Опубликованные протоколы прежнего реестра ЕС','Страница также приводит отдельный счётчик старых педиатрических испытаний. Регистр CTIS ведётся отдельно.',EUDRA,'Справочная статистика · ЕС',count_eudra),
 ('ctis','CTIS','исследований','Действующий публичный реестр ЕС/ЕЭЗ','Сводный счётчик CTIS измерен отдельно. В поиске событий по площадкам ЕС используется CT.gov.','https://euclinicaltrials.eu/search-for-clinical-trials/','Справочная статистика · ЕС',count_ctis),
 ('who_ictrp','WHO ICTRP','регистрационных записей','Платформа сводит сведения первичных реестров','Числа отдельных реестров пересекаются; счётчик всех записей для этой даты не подтверждён.','https://trialsearch.who.int/','Справочник',None),
 ('jrct','jRCT','регистрационных записей','Японский реестр клинических исследований','Отдельный источник от UMIN; в потоке событий нет автоматического полного обхода.','https://jrct.mhlw.go.jp/','Справочник',None),
 ('chictr','ChiCTR','регистрационных записей','Китайский регистр клинических испытаний','Поиск международных исследований по площадкам в Китае использует CT.gov.','https://www.chictr.org.cn/','Справочник',None),
 ('cde_ctr','CDE / CTR','регистрационных записей','Регистрация лекарственных исследований в Китае','Полный обход национального лекарственного регистра не подключён.','http://www.chinadrugtrials.org.cn/','Справочник',None),
 ('nmpa','NMPA · Drugs (EN)','сообщений','Англоязычные сообщения NMPA','В поиске доступна ограниченная датированная лента. Её последние сообщения не определяют число регистраций Китая.','https://english.nmpa.gov.cn/drugs.html','Ограниченный регуляторный поиск · Китай',None),
 ('pmda','PMDA / MHLW','регуляторных записей','Японские обзоры и решения по лекарствам','Доступны имеющиеся архивные документы. Для полного реестра регистрационных событий нет коннектора.','https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0002.html','Архив и ссылки · Япония',None),
 ('grls','ГРЛС','регистрационных записей','Государственный реестр лекарственных средств','Полный актуальный регуляторный реестр РФ не подключён к поиску событий.','https://grls.minzdrav.gov.ru/','Архив и ссылки · Россия',None),
)


def refresh(previous=None):
    prior={r['id']:r for r in (previous or {}).get('sources',[])}
    now=datetime.now(timezone.utc).isoformat(timespec='seconds')
    def one(spec):
        key,label,unit,scope,limit,url,coverage,fn=spec
        row=dict(id=key,label=label,count=None,unit=unit,scope=scope,limit=limit,url=url,access=coverage,
                 as_of=now,checked_at=now,status='not_measured',date_basis='retrieved')
        if fn:
            try:
                try:
                    value,stamp,extra=fn()
                except (httpx.TimeoutException,httpx.TransportError):
                    value,stamp,extra=fn()
                row.update(count=integer(value),as_of=stamp or now,status='ok',date_basis='source' if stamp else 'retrieved',**extra)
            except (httpx.HTTPError,OSError,ValueError,TypeError,KeyError,StopIteration,zipfile.BadZipFile):
                old=prior.get(key) or {}
                if old.get('count') is not None and old.get('status') in ('ok','partial'):
                    row=dict(old,status='partial',checked_at=now,last_refresh='unavailable')
                else:
                    row.update(status='unavailable')
        return row
    with ThreadPoolExecutor(max_workers=5) as pool:
        return dict(as_of=now,sources=list(pool.map(one,SOURCES)))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    target=parser.parse_args().output
    previous=json.loads(target.read_text(encoding='utf-8')) if target.is_file() else None
    value=refresh(previous)
    temp=target.with_suffix('.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    temp.replace(target)
