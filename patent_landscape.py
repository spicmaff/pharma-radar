"""Small, jurisdiction-specific FDA Orange Book listings. No FTO or Russian legal inference.

The only acquisition target is FDA's fixed monthly ZIP. A refresh stores only
selected public rows and their hashes; it never extracts files to the filesystem.
"""
import csv
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
import re
import sqlite3
import time
import urllib.error
import urllib.request
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED, BadZipFile


URL="https://www.fda.gov/media/76860/download?attachment="
DOC="https://www.fda.gov/drugs/drug-approvals-and-databases/orange-book-data-files"
APPROVAL="https://www.accessdata.fda.gov/drugsatfda_docs/nda/2023/218197Orig1s000Approv.pdf"
TERMS="https://www.fda.gov/about-fda/about-website/website-policies"
PURPLE="https://purplebooksearch.fda.gov/"
RU_REGISTRATION="https://roszdravnadzor.gov.ru/i/upload/images/2025/3/6/1741246366.63884-1-450421.pdf"
CURATED={"capivasertib":("218197","CAPIVASERTIB","TRUQAP")}
BIOLOGICS={"lecanemab","donanemab"}
CAP_COMPRESSED=3_000_000
MEMBER_LIMITS={"products.txt":14_000_000,"patent.txt":4_000_000,"exclusivity.txt":2_000_000}
HEADERS={
 "products.txt":("Ingredient","DF;Route","Trade_Name","Applicant","Strength","Appl_Type","Appl_No","Product_No",
                 "TE_Code","Approval_Date","RLD","RS","Type","Applicant_Full_Name"),
 "patent.txt":("Appl_Type","Appl_No","Product_No","Patent_No","Patent_Expire_Date_Text","Drug_Substance_Flag",
               "Drug_Product_Flag","Patent_Use_Code","Delist_Flag","Submission_Date"),
 "exclusivity.txt":("Appl_Type","Appl_No","Product_No","Exclusivity_Code","Exclusivity_Date")}
VERSION="fda-orange-book-v1"
TABLE_KEYS={"products":("product_no",),"patents":("product_no","patent_number","use_code"),"exclusivities":("product_no","code")}
SCHEMA="""CREATE TABLE IF NOT EXISTS ob_capture(id INTEGER PRIMARY KEY,asset TEXT NOT NULL,observed TEXT NOT NULL,
            edition TEXT,transport_sha256 TEXT NOT NULL,projection_sha256 TEXT NOT NULL,payload TEXT NOT NULL,
            UNIQUE(asset,observed))"""
# Frozen sparse rows from a verified read of the official ZIP; the source archive
# is not distributed with the application. An earlier as-of cutoff cannot see them.
BUILTIN=json.loads(r'''{
"application_type": "NDA",
"application_no": "218197",
"products": [
  {"product_no":"001","trade_name":"TRUQAP","ingredient":"CAPIVASERTIB","strength":"160MG","dosage_form_route":"TABLET;ORAL","applicant":"ASTRAZENECA PHARMACEUTICALS LP","approval_date":"2023-11-16","marketing_type":"RX","rld":"Yes","reference_standard":"No"},
  {"product_no":"002","trade_name":"TRUQAP","ingredient":"CAPIVASERTIB","strength":"200MG","dosage_form_route":"TABLET;ORAL","applicant":"ASTRAZENECA PHARMACEUTICALS LP","approval_date":"2023-11-16","marketing_type":"RX","rld":"Yes","reference_standard":"Yes"}
],
"patents": [
  {"product_no":"001","patent_number":"10039766","reported_expiry":"2033-04-16","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"001","patent_number":"10039766","reported_expiry":"2033-04-16","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-4559","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"001","patent_number":"10059714","reported_expiry":"2028-10-10","drug_substance_flag":"Y","drug_product_flag":"Y","use_code":null,"delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"001","patent_number":"10654855","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"001","patent_number":"11236095","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-4559","delist_request_flag":null,"submitted_to_fda":"2026-07-07"},
  {"product_no":"001","patent_number":"11760760","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"001","patent_number":"12252495","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2025-03-28"},
  {"product_no":"001","patent_number":"8101623","reported_expiry":"2030-03-10","drug_substance_flag":"Y","drug_product_flag":"Y","use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"001","patent_number":"9487525","reported_expiry":"2033-04-16","drug_substance_flag":"Y","drug_product_flag":"Y","use_code":null,"delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"001","patent_number":"9492453","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-4559","delist_request_flag":null,"submitted_to_fda":"2026-07-07"},
  {"product_no":"002","patent_number":"10039766","reported_expiry":"2033-04-16","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"002","patent_number":"10039766","reported_expiry":"2033-04-16","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-4559","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"002","patent_number":"10059714","reported_expiry":"2028-10-10","drug_substance_flag":"Y","drug_product_flag":"Y","use_code":null,"delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"002","patent_number":"10654855","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"002","patent_number":"11236095","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-4559","delist_request_flag":null,"submitted_to_fda":"2026-07-07"},
  {"product_no":"002","patent_number":"11760760","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"002","patent_number":"12252495","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2025-03-28"},
  {"product_no":"002","patent_number":"8101623","reported_expiry":"2030-03-10","drug_substance_flag":"Y","drug_product_flag":"Y","use_code":"U-3762","delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"002","patent_number":"9487525","reported_expiry":"2033-04-16","drug_substance_flag":"Y","drug_product_flag":"Y","use_code":null,"delist_request_flag":null,"submitted_to_fda":"2023-12-13"},
  {"product_no":"002","patent_number":"9492453","reported_expiry":"2028-10-10","drug_substance_flag":null,"drug_product_flag":null,"use_code":"U-4559","delist_request_flag":null,"submitted_to_fda":"2026-07-07"}
],
"exclusivities": [
  {"product_no":"001","code":"I-991","reported_expiry":"2029-06-12"},
  {"product_no":"001","code":"NCE","reported_expiry":"2028-11-16"},
  {"product_no":"002","code":"I-991","reported_expiry":"2029-06-12"},
  {"product_no":"002","code":"NCE","reported_expiry":"2028-11-16"}
],
"snapshot": {"as_observed_at":"2026-12-03T23:46:26.817155Z","edition":"2026-10","source_last_modified":"2026-11-13T16:03:15.000000Z","publication_time":null,"publication_basis":"HTTP Last-Modified относится к ZIP; индивидуальные даты публикации строк в таблицах не указаны.","url":"https://www.fda.gov/media/76860/download?attachment=","transport_sha256":"d4dbc9d85df4fbd78c5e448f130a55b05054f529d2054a46df10735437792241","compressed_bytes":1104034,"projection_sha256":"6427a2be420e95a7ae28c47697902848db09f5f21735c6458dcdd1a42fe601fc","parser_version":"fda-orange-book-v1"}
}''')


def _sha(data):return hashlib.sha256(data).hexdigest()


def _json(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)


def _time(v):
    if not isinstance(v,str):raise ValueError("Нужна дата с часовым поясом.")
    if len(v)==10:v+="T23:59:59.999999Z"
    t=datetime.fromisoformat(v.replace("Z","+00:00"))
    if t.utcoffset() is None:raise ValueError("Не задан часовой пояс.")
    return t.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def _date(raw):
    if raw=="":return None
    months={"Jan":1,"Feb":2,"Mar":3,"Apr":4,"May":5,"Jun":6,"Jul":7,"Aug":8,"Sep":9,"Oct":10,"Nov":11,"Dec":12}
    m=re.fullmatch(r"([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{4})",raw.strip())
    if not m or m[1] not in months:raise ValueError("Неизвестный формат даты FDA.")
    return datetime(int(m[3]),months[m[1]],int(m[2])).date().isoformat()


def _flag(raw):
    if raw not in ("Y",""):raise ValueError("Неизвестный флаг FDA.")
    return raw or None


def _rows(z,info,nda):
    with z.open(info) as raw, TextIOWrapper(raw,encoding="latin-1",newline="") as stream:
        r=csv.reader(stream,delimiter="~",strict=True)
        if tuple(next(r,()))!=HEADERS[info.filename]:raise ValueError("Изменилась схема FDA.")
        fields=HEADERS[info.filename]
        ix=fields.index("Appl_No")
        for record in r:
            if len(record)!=len(fields):raise ValueError("Неполная строка FDA.")
            if record[ix]==nda:
                row=dict(zip(fields,record))
                if row["Appl_Type"]!="N":continue
                if any(len(v)>1600 for v in row.values()) or not re.fullmatch(r"\d{3}",row["Product_No"]):
                    raise ValueError("Некорректная запись продукта FDA.")
                yield row


def decode_zip(asset,raw,observed_at,edition=None,last_modified=None):
    if asset not in CURATED:raise ValueError("Неподдерживаемая заявка.")
    if not isinstance(raw,bytes) or not 1<=len(raw)<=CAP_COMPRESSED:raise ValueError("Превышен лимит архива.")
    asof=_time(observed_at)
    if edition is not None and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])",edition):raise ValueError("Некорректная редакция FDA.")
    nda,ingredient,trade=CURATED[asset]
    products=[];patents=[];exclusivities=[]
    with ZipFile(BytesIO(raw)) as z:
        members=z.infolist()
        if len(members)!=3 or {i.filename for i in members}!=set(MEMBER_LIMITS):raise ValueError("Неожиданный состав ZIP.")
        for i in members:
            if i.flag_bits & 1 or i.compress_type not in (ZIP_STORED,ZIP_DEFLATED) or i.file_size>MEMBER_LIMITS[i.filename] or i.file_size>160*max(1,i.compress_size):
                raise ValueError("Недопустимый член ZIP FDA.")
            target={"products.txt":products,"patent.txt":patents,"exclusivity.txt":exclusivities}[i.filename]
            for row in _rows(z,i,nda):
                if len(target)>=1024:raise ValueError("Превышен лимит выбранных записей.")
                n=row["Product_No"]
                if i.filename=="products.txt":
                    if (row["Ingredient"].upper(),row["Trade_Name"].upper())!=(ingredient,trade):
                        raise ValueError("Несовпадение идентичности FDA; требуется ручная проверка.")
                    target.append(dict(product_no=n,trade_name=row["Trade_Name"],ingredient=row["Ingredient"],strength=row["Strength"],
                        dosage_form_route=row["DF;Route"],applicant=row["Applicant_Full_Name"],approval_date=_date(row["Approval_Date"]),
                        marketing_type=row["Type"],rld=row["RLD"] or None,reference_standard=row["RS"] or None))
                elif i.filename=="patent.txt":
                    if not re.fullmatch(r"[A-Za-z0-9* -]{1,28}",row["Patent_No"]):raise ValueError("Некорректный номер патента.")
                    target.append(dict(product_no=n,patent_number=row["Patent_No"],reported_expiry=_date(row["Patent_Expire_Date_Text"]),
                        drug_substance_flag=_flag(row["Drug_Substance_Flag"]),drug_product_flag=_flag(row["Drug_Product_Flag"]),
                        use_code=row["Patent_Use_Code"] or None,delist_request_flag=_flag(row["Delist_Flag"]),submitted_to_fda=_date(row["Submission_Date"])))
                else:
                    target.append(dict(product_no=n,code=row["Exclusivity_Code"],reported_expiry=_date(row["Exclusivity_Date"])))
    ids={p["product_no"] for p in products}
    if len(ids)!=len(products) or any(row["product_no"] not in ids for row in patents+exclusivities):raise ValueError("Нарушена связь между таблицами FDA.")
    payload=dict(application_type="NDA",application_no=nda,products=products,patents=patents,exclusivities=exclusivities)
    for table,fields in TABLE_KEYS.items():
        rows=payload[table]
        if len({_key(r,fields) for r in rows})!=len(rows):raise ValueError("Неоднозначный ключ строки FDA.")
        rows.sort(key=lambda r:_key(r,fields))
    snapshot=dict(as_observed_at=asof,edition=edition,source_last_modified=_time(last_modified) if last_modified else None,
                  publication_time=None,publication_basis="HTTP Last-Modified относится к ZIP; индивидуальные даты публикации строк в таблицах не указаны.",
                  url=URL,transport_sha256=_sha(raw),compressed_bytes=len(raw),projection_sha256=_sha(_json(payload).encode()),parser_version=VERSION)
    return dict(**payload,snapshot=snapshot)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError("Перенаправление за пределы фиксированного источника не принимается.")


def _fetch(asset):
    req=urllib.request.Request(URL,headers={"User-Agent":"PharmaRadar/1.0; public-data Orange Book projection","Accept-Encoding":"identity"})
    opener=urllib.request.build_opener(_NoRedirect())
    start=time.monotonic()
    with opener.open(req,timeout=12) as res:
        if res.geturl()!=URL or res.status!=200 or res.headers.get("Content-Encoding","identity")!="identity":
            raise ValueError("Неожиданный ответ источника.")
        length=res.headers.get("Content-Length")
        if length and int(length)>CAP_COMPRESSED:raise ValueError("Архив слишком велик.")
        chunks=[];size=0
        while True:
            if time.monotonic()-start>25:raise TimeoutError("Истекло время получения FDA.")
            part=res.read(min(65536,CAP_COMPRESSED+1-size))
            if not part:break
            chunks.append(part);size+=len(part)
            if size>CAP_COMPRESSED:raise ValueError("Превышен лимит ZIP.")
        if length and int(length)!=size:raise ValueError("Неполный ответ FDA.")
        header=res.headers.get("Content-Disposition","")
        match=re.search(r"EOBZIP_(\d{4})_(\d\d)\.zip",header,re.I)
        edition="-".join(match.groups()) if match else None
        modified=res.headers.get("Last-Modified")
        modified=parsedate_to_datetime(modified).isoformat() if modified else None
    return decode_zip(asset,b"".join(chunks),datetime.now(timezone.utc).isoformat(),edition,modified)


def _db(db_path):
    if db_path is not None:return Path(db_path)
    from store import DATA
    return Path(DATA)/"radar.sqlite3"


def _records(asset,as_of,db_path):
    data=[]
    if BUILTIN["application_no"]==CURATED[asset][0] and BUILTIN["snapshot"]["as_observed_at"]<=as_of:data.append(deepcopy(BUILTIN))
    db=_db(db_path)
    if db.is_file():
        with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True)) as c:
            if c.execute("SELECT 1 FROM sqlite_schema WHERE name='ob_capture' AND type='table'").fetchone():
                data.extend(json.loads(row[0]) for row in c.execute(
                    "SELECT payload,max(observed) FROM ob_capture WHERE asset=? AND observed<=? GROUP BY projection_sha256 ORDER BY max(observed) DESC LIMIT 2",(asset,as_of)))
    for row in data:
        if row.get("application_no")!=CURATED[asset][0] or row.get("snapshot",{}).get("projection_sha256")!=_sha(_json({k:v for k,v in row.items() if k!="snapshot"}).encode()):
            raise ValueError("Нарушена целостность локальной проекции Orange Book.")
    return sorted(data,key=lambda d:d["snapshot"]["as_observed_at"],reverse=True)


def _scope(asset):
    return dict(asset_id=asset,scope=dict(territory="US",corpus="FDA Orange Book, monthly NDA/ANDA tables",application_no=CURATED.get(asset,(None,))[0]),
        russia=dict(territory="RU",status="unresolved",as_of=None,
                    evidence="Для российской территории не проверялись семейство, применимость формулы, правовой статус или договор. Дата выхода не установлена."),
        expert_request=dict(role="legal",territory="RU",question="Какие действующие права применимы к конкретному продукту, использованию, территории и дате?",
            missing_evidence="Локальные патентные документы, статусы, сопоставление притязаний и договорные разрешения",
            challenge="Наличие либо отсутствие американской записи не устанавливает права на производство или реализацию в РФ.",source_ref=DOC),
        source_docs=dict(data=DOC,download=URL,approval=APPROVAL if asset in CURATED else None,purple_book=PURPLE,terms=TERMS),
        limits=["Перечень отображает сведения, представленные держателями NDA. Применимость, действительность, нарушение и FTO не оценены.",
                "Пустой флаг — пустое поле FDA. Запрос о снятии не означает, что патент снят. Уведомления Paragraph IV и лицензионные сделки не входят в эти три файла.",
                "Коды эксклюзивности приведены отдельно от патентных записей. Даты в обоих наборах не являются датой разрешённого запуска.",
                "Фактические поля получены с сайта FDA; условия сайта указывают общедоступность материалов, если специально не обозначено иное. Внешние патентные тексты не копируются."])


def _empty(asset,state):
    return dict(**_scope(asset),status=state,snapshot=None,products=[],patents=[],exclusivities=[],change=None,
                summary=dict(product_count=None,patent_row_count=None,distinct_patents=None,use_codes=None,exclusivity_row_count=None))


def _key(row,fields):
    return tuple(row[field] or "" for field in fields)


def _table_diff(old,new,fields):
    before={_key(row,fields):row for row in old}
    after={_key(row,fields):row for row in new}
    modified=[]
    for key in sorted(before.keys() & after.keys()):
        previous,observed=before[key],after[key]
        changes={field:{"previous":previous[field],"observed":observed[field]} for field in sorted(previous)
                 if previous[field]!=observed[field]}
        if changes:
            modified.append({"key":{field:observed[field] for field in fields},"fields":changes})
    return {"added":[after[k] for k in sorted(after.keys()-before.keys())],
            "no_longer_listed":[before[k] for k in sorted(before.keys()-after.keys())],"modified":modified}


def _change(prior,current):
    if prior is None:return None
    change={table:_table_diff(prior[table],current[table],fields) for table,fields in TABLE_KEYS.items()}
    fields=TABLE_KEYS["patents"]
    change.update(previous_projection_sha256=prior["snapshot"]["projection_sha256"],
                  previous_as_observed_at=prior["snapshot"]["as_observed_at"],
                  previous_edition=prior["snapshot"]["edition"],
                  no_longer_listed=[_key(r,fields) for r in change["patents"]["no_longer_listed"]],
                  newly_listed=[_key(r,fields) for r in change["patents"]["added"]],
                  meaning="Изменения полей выбранных наблюдений FDA. Юридическое прекращение прав не установлено.")
    return change


def status(asset_id,as_of=None,db_path=None):
    if not isinstance(asset_id,str) or len(asset_id)>180:raise ValueError("Некорректный актив.")
    cutoff=_time(as_of or datetime.now(timezone.utc).isoformat())
    if asset_id in BIOLOGICS:
        result=_empty(asset_id,"out_of_scope_biologic")
        result["scope"]["applicability"]="Биопрепарат по BLA: для лицензированных биопрепаратов FDA ведёт Purple Book. Патентные записи Purple Book в этом расчёте не запрашивались."
        return result
    if asset_id not in CURATED:return _empty(asset_id,"unsupported_asset")
    rows=_records(asset_id,cutoff,db_path)
    if not rows:return _empty(asset_id,"not_captured")
    current=rows[0];prior=next((r for r in rows[1:] if r["snapshot"]["projection_sha256"]!=current["snapshot"]["projection_sha256"]),None)
    patents=current["patents"];products=current["products"];excl=current["exclusivities"]
    state="no_matching_product" if not products else "listed" if patents else "observed_no_patent_rows"
    change=_change(prior,current)
    scope=_scope(asset_id)
    if as_of is None and asset_id=="capivasertib":
        scope["russia"]["historical_registration_pointer"]=dict(source=RU_REGISTRATION,locator="с. 4, ссылки 1–2",reported_registration_date="2024-07-22",
          product="Акдайна, капивасертиб",document_type="Письмо по безопасности, опубликованное Росздравнадзором",
          scope="Историческая ссылка на регистрацию. Лицензионные права, локальный патентный статус и доступные мощности не подтверждены.")
    scope["expert_request"]["source_ref"]=current["snapshot"]["url"]+" [SHA256 "+current["snapshot"]["transport_sha256"]+", NDA "+current["application_no"]+"]"
    return dict(**scope,**deepcopy(current),status=state,change=change,summary=dict(product_count=len(products),
        patent_row_count=len(patents),distinct_patents=len({r["patent_number"] for r in patents}),
        use_codes=sorted({r["use_code"] for r in patents if r["use_code"]}),exclusivity_row_count=len(excl)))


def _source_order(c,asset,snapshot):
    seen=c.execute("SELECT edition,transport_sha256 FROM ob_capture WHERE asset=? AND edition IS NOT NULL ORDER BY edition DESC,observed DESC LIMIT 1",(asset,)).fetchone()
    known=[seen] if seen else []
    if BUILTIN["application_no"]==CURATED[asset][0]:
        known.append((BUILTIN["snapshot"]["edition"],BUILTIN["snapshot"]["transport_sha256"]))
    if not known:return None
    latest=max(v[0] for v in known)
    if snapshot["edition"] is None:
        if not any((edition,digest)==(latest,snapshot["transport_sha256"]) for edition,digest in known):
            return "source_edition_unverified"
    elif snapshot["edition"]<latest:
        return "source_edition_regression"
    return None


def refresh(asset_id,db_path=None):
    if not isinstance(asset_id,str) or asset_id not in CURATED:return status(asset_id,db_path=db_path)
    try:record=_fetch(asset_id)
    except (OSError,ValueError,RuntimeError,BadZipFile,csv.Error) as exc:
        previous=status(asset_id,db_path=db_path)
        return dict(previous,status="source_unavailable",last_known_status=previous["status"],refresh_error=type(exc).__name__)
    snap=record["snapshot"];db=_db(db_path)
    if not db.is_file():raise ValueError("Рабочая база не открыта.")
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=rw",uri=True,timeout=10)) as c:
        c.execute("BEGIN IMMEDIATE");c.execute(SCHEMA)
        reason=_source_order(c,asset_id,snap)
        if reason:
            c.execute("""CREATE TABLE IF NOT EXISTS ob_source_notice(asset TEXT NOT NULL,observed TEXT NOT NULL,reason TEXT NOT NULL,
                         edition TEXT,transport_sha256 TEXT NOT NULL,projection_sha256 TEXT NOT NULL,
                         PRIMARY KEY(asset,observed,transport_sha256,reason))""")
            c.execute("INSERT OR IGNORE INTO ob_source_notice VALUES(?,?,?,?,?,?)",
                      (asset_id,snap["as_observed_at"],reason,snap["edition"],snap["transport_sha256"],snap["projection_sha256"]))
        else:
            existing=c.execute("SELECT payload FROM ob_capture WHERE asset=? AND observed=?",(asset_id,snap["as_observed_at"])).fetchone()
            payload=_json(record)
            if existing and existing[0]!=payload:raise ValueError("Конфликт меток времени наблюдений FDA.")
            if not existing:
                c.execute("INSERT INTO ob_capture(asset,observed,edition,transport_sha256,projection_sha256,payload) VALUES(?,?,?,?,?,?)",
                          (asset_id,snap["as_observed_at"],snap["edition"],snap["transport_sha256"],snap["projection_sha256"],payload))
        c.commit()
    current=status(asset_id,db_path=db_path)
    if reason:
        return dict(current,status=reason,last_known_status=current["status"],received_edition=snap["edition"],
                    received_transport_sha256=snap["transport_sha256"],received_at=snap["as_observed_at"])
    return current

