"""Private operator/reviewer workflow. No external messages or approval of rights.

The web operator and request-scoped reviewer have different authentication paths.
The web application cannot mint credentials. A local administrator may explicitly
create one through expertctl after the operator has assigned a named reviewer.
"""
from contextlib import contextmanager
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import uuid


ROLES = ("market", "clinical", "legal", "regulatory", "cmc", "economics", "portfolio")
POSITIONS = ("support", "challenge", "insufficient", "request_changes")
STATES = ("open", "responded", "returned", "accepted", "withdrawn")
TERMINAL = ("accepted", "withdrawn")
CLAIM_LIMIT = "Ответ — аттестация держателя назначенного локального ключа. Принятие фиксирует разбор ответа оператором. Юридический допуск, FTO, корпоративное разрешение и внешняя сертификация не устанавливаются."
CREDENTIAL_PREFIX = "prv1_"
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS expert_request(
        id TEXT PRIMARY KEY, rev INTEGER NOT NULL, status TEXT NOT NULL, asset_id TEXT NOT NULL,
        assignee TEXT NOT NULL, role TEXT NOT NULL, data TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS expert_event(
        request_id TEXT NOT NULL REFERENCES expert_request(id), rev INTEGER NOT NULL, at TEXT NOT NULL,
        actor_type TEXT NOT NULL, actor_id TEXT NOT NULL, action TEXT NOT NULL, data TEXT NOT NULL,
        PRIMARY KEY(request_id,rev))""",
    """CREATE TABLE IF NOT EXISTS expert_receipt(
        actor TEXT NOT NULL, command_key TEXT NOT NULL, payload_hash TEXT NOT NULL, request_id TEXT NOT NULL,
        response TEXT NOT NULL, PRIMARY KEY(actor,command_key))""",
    """CREATE TABLE IF NOT EXISTS expert_credential(
        id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, request_id TEXT NOT NULL REFERENCES expert_request(id),
        reviewer TEXT NOT NULL, role TEXT NOT NULL, issued TEXT NOT NULL, expires TEXT NOT NULL, revoked TEXT)""",
    """CREATE INDEX IF NOT EXISTS expert_queue ON expert_request(asset_id,status)""",
    """CREATE TRIGGER IF NOT EXISTS expert_event_no_update BEFORE UPDATE ON expert_event
        BEGIN SELECT RAISE(ABORT,'immutable expert history'); END""",
    """CREATE TRIGGER IF NOT EXISTS expert_event_no_delete BEFORE DELETE ON expert_event
        BEGIN SELECT RAISE(ABORT,'immutable expert history'); END""",
)


class DeskError(Exception):
    def __init__(self,status,reason):
        super().__init__(reason)
        self.status=status


def fail(status,reason):
    raise DeskError(status,reason)


def init(conn):
    for statement in SCHEMA:
        conn.execute(statement)


def utcnow():
    return datetime.now(timezone.utc)


def serial(t):
    return t.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def clock(s):
    if not isinstance(s,str) or len(s)>44 or "T" not in s:
        fail(400,"Требуется ISO время с часовым поясом.")
    try:t=datetime.fromisoformat(s.replace("Z","+00:00"))
    except ValueError:fail(400,"Некорректное время.")
    if t.utcoffset() is None:fail(400,"Не задан часовой пояс.")
    return t.astimezone(timezone.utc)


def day(s):
    if not isinstance(s,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",s):
        fail(400,"Требуется дата YYYY-MM-DD.")
    try:return date.fromisoformat(s).isoformat()
    except ValueError:fail(400,"Некорректная дата.")


def label(s,limit=180):
    if not isinstance(s,str) or not 1<=len(s.strip())<=limit:
        fail(400,"Отсутствует обязательный текст или превышена его длина.")
    return s.strip()


def identifier(s):
    s=label(s,128)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._@:-]{0,127}",s):
        fail(400,"Некорректный идентификатор.")
    return s


def reviewer_id(s):
    s=identifier(s)
    if s.casefold() in ("operator","admin","system","reviewer","anonymous"):
        fail(400,"Нужен персональный идентификатор назначенного эксперта.")
    return s


def fields(obj,required,optional=()):
    if not isinstance(obj,dict) or not set(required)<=set(obj) or not set(obj)<=set(required)|set(optional):
        fail(400,"Пропущены обязательные поля либо переданы неподдерживаемые поля.")


def enum(value,allowed):
    if value not in allowed:fail(400,"Недопустимое значение категории.")
    return value


def rev(n):
    if type(n) is not int or n<1 or n>2**53-1:fail(400,"Нужна положительная целая ревизия.")
    return n


def references(items):
    if not isinstance(items,list) or len(items)>32:fail(400,"Ожидается до 32 ссылок на основания.")
    return [label(x,600) for x in items]


def packed(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)


@contextmanager
def _transaction(path, write):
    path=Path(path).resolve()
    if not path.is_file():fail(503,"Рабочая база не открыта.")
    # No accidentally created empty database. DDL is done once during application setup.
    conn=sqlite3.connect(path.as_uri()+("?mode=rw" if write else "?mode=ro"),uri=True,timeout=10)
    conn.row_factory=sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    finally:conn.close()


def _get(conn,rid):
    row=conn.execute("SELECT data FROM expert_request WHERE id=?",(identifier(rid),)).fetchone()
    if row is None:fail(404,"Запрос не найден в доступной области.")
    return json.loads(row["data"])


def _asset_revision(conn,asset):
    r=conn.execute("SELECT revision FROM asset WHERE id=?",(asset,)).fetchone()
    if r is None:fail(404,"Досье не найдено.")
    return int(r[0])


def _screening_bound(conn,rid):
    """A credential assigned to a blind audit cannot enter the ordinary response form."""
    exists=conn.execute("SELECT 1 FROM sqlite_schema WHERE name='screening_assignment' AND type='table'").fetchone()
    return bool(exists and conn.execute("SELECT 1 FROM screening_assignment WHERE request_id=?",(rid,)).fetchone())


def _match_dossier(conn,r):
    if _asset_revision(conn,r["scope"]["asset_id"])!=r["scope"]["dossier_revision"]:
        fail(412,"Досье изменилось. Нужен свежий срез и разбор различий.")


def _history(conn,rid):
    return [dict(revision=row["rev"],at=row["at"],actor_type=row["actor_type"],actor_id=row["actor_id"],
                 action=row["action"],details=json.loads(row["data"]))
            for row in conn.execute("SELECT * FROM expert_event WHERE request_id=? ORDER BY rev",(rid,))]


def _view(conn,r,history=True):
    out=dict(r)
    out["deadline_state"]=("closed" if r["status"] in TERMINAL else "overdue" if clock(r["due_at"])<=utcnow() else "pending")
    out["pending_with"]=("reviewer" if r["status"] in ("open","returned") else "operator" if r["status"]=="responded" else None)
    out["current_dossier_revision"]=_asset_revision(conn,r["scope"]["asset_id"])
    out["scope_stale"]=r["scope"]["dossier_revision"]!=out["current_dossier_revision"]
    out["attestation_limit"]=CLAIM_LIMIT
    if history:out["history"]=_history(conn,r["id"])
    return out


def _save(conn,r,action,typ,actor,details):
    result=packed(r)
    if r["revision"]==1:
        conn.execute("INSERT INTO expert_request VALUES(?,?,?,?,?,?,?)",
             (r["id"],1,r["status"],r["scope"]["asset_id"],r["assignee"],r["role"],result))
    else:
        cur=conn.execute("UPDATE expert_request SET rev=?,status=?,data=? WHERE id=? AND rev=?",
             (r["revision"],r["status"],result,r["id"],r["revision"]-1))
        if cur.rowcount!=1:fail(412,"Устаревшая ревизия запроса.")
    conn.execute("INSERT INTO expert_event VALUES(?,?,?,?,?,?,?)",(r["id"],r["revision"],r["updated_at"],typ,actor,action,packed(details)))
    return _view(conn,r)


def _retry(conn,actor,key,action,body):
    digest=hashlib.sha256(packed([action,body]).encode()).hexdigest()
    prior=conn.execute("SELECT payload_hash,response FROM expert_receipt WHERE actor=? AND command_key=?",(actor,key)).fetchone()
    if prior and prior[0]!=digest:fail(409,"Этот ключ команды использован с другими полями.")
    return digest,json.loads(prior[1]) if prior else None


def _receipt(conn,actor,key,digest,out):
    conn.execute("INSERT INTO expert_receipt VALUES(?,?,?,?,?)",(actor,key,digest,out["id"],packed(out)))
    return out


def _scope(body):
    return dict(asset_id=identifier(body["asset_id"]),territory=label(body["territory"]),
                indication=label(body["indication"],600),as_of=day(body["as_of"]),
                source_ref=label(body["source_ref"],600),decision_ref=label(body["decision_ref"],600),
                dossier_revision=rev(body["dossier_revision"]))


def _create(conn,body):
    scope=_scope(body)
    t=serial(utcnow())
    r=dict(id="er-"+uuid.uuid4().hex,scope=scope,revision=1,status="open",role=enum(body["role"],ROLES),
           assignee=reviewer_id(body["assignee"]),question=label(body["question"],3000),
           missing_evidence=label(body["missing_evidence"],3000),decision=label(body["decision"],3000),
           challenge=label(body["challenge"],3000),due_at=serial(clock(body["due_at"])),revisit_on=day(body["revisit_on"]),
           latest_response=None,created_at=t,updated_at=t)
    _match_dossier(conn,r)
    return _save(conn,r,"create","operator","operator",dict(snapshot=r))


CREATE_FIELDS=("asset_id","territory","indication","as_of","source_ref","decision_ref","dossier_revision","role","assignee",
               "question","missing_evidence","decision","challenge","due_at","revisit_on","idempotency_key")
ACTION_FIELDS=("id","expected_revision","idempotency_key")
REVISE_FIELDS=("dossier_revision","decision_ref","decision","source_ref","retained_evidence")


def operator_action(action,body,db_path):
    """Call only from an operator-authenticated route. Caller-supplied actor fields are rejected."""
    if action not in ("list","get","create","accept","return","withdraw","revise"):fail(404,"Нет такой команды.")
    readonly=action in ("list","get")
    with _transaction(db_path,not readonly) as conn:
        if action=="list":
            fields(body,(),("asset_id","status"))
            filters=[];params=[]
            if "asset_id" in body:filters.append("asset_id=?");params.append(identifier(body["asset_id"]))
            if "status" in body:filters.append("status=?");params.append(enum(body["status"],STATES))
            where=" WHERE "+" AND ".join(filters) if filters else ""
            records=conn.execute("SELECT data FROM expert_request"+where+" ORDER BY rowid DESC",params)
            return dict(items=[_view(conn,json.loads(row[0]),False) for row in records],scope="operator")
        if action=="get":
            fields(body,("id",))
            return _view(conn,_get(conn,body["id"]))
        needed=CREATE_FIELDS if action=="create" else ACTION_FIELDS+("reason",)+(REVISE_FIELDS if action=="revise" else ())
        fields(body,needed,("as_of",) if action=="revise" else ())
        key=identifier(body["idempotency_key"])
        digest,prior=_retry(conn,"operator",key,action,body)
        if prior:return prior
        if action=="create":return _receipt(conn,"operator",key,digest,_create(conn,body))
        r=_get(conn,body["id"])
        if action=="revise" and _screening_bound(conn,r["id"]):
            fail(409,"Замороженное назначение аудита не может быть переопределено.")
        if rev(body["expected_revision"])!=r["revision"]:fail(412,"Устаревшая ревизия запроса.")
        if r["status"] in TERMINAL:fail(409,"Запрос закрыт.")
        if action in ("accept","return") and r["status"]!="responded":fail(409,"Нет ответа эксперта для разбора.")
        details={"reason":label(body["reason"],3000),"preceding_status":r["status"]}
        if action=="revise":
            before=dict(decision=r["decision"],scope=dict(r["scope"]))
            r["decision"]=label(body["decision"],3000)
            r["scope"]=dict(r["scope"],as_of=day(body.get("as_of",r["scope"]["as_of"])),
                            dossier_revision=rev(body["dossier_revision"]),
                            decision_ref=label(body["decision_ref"],600),source_ref=label(body["source_ref"],600))
            _match_dossier(conn,r)
            details.update(previous=before,updated=dict(decision=r["decision"],scope=dict(r["scope"])),
                           retained_evidence=references(body["retained_evidence"]))
            r["latest_response"]=None
        if action=="accept":_match_dossier(conn,r)
        r.update(status={"accept":"accepted","return":"returned","withdraw":"withdrawn","revise":"open"}[action],
                 revision=r["revision"]+1,updated_at=serial(utcnow()))
        out=_save(conn,r,action,"operator","operator",details)
        return _receipt(conn,"operator",key,digest,out)


def _identity(conn,bearer):
    if not isinstance(bearer,str) or not re.fullmatch(r"prv1_[A-Za-z0-9_-]{43}",bearer):
        fail(401,"Требуется действующий отдельный ключ эксперта.")
    digest=hashlib.sha256(bearer.encode()).hexdigest()
    row=conn.execute("SELECT id,request_id,reviewer,role,expires,revoked FROM expert_credential WHERE digest=?",(digest,)).fetchone()
    if not row or row["revoked"] is not None or clock(row["expires"])<=utcnow():
        fail(401,"Требуется действующий отдельный ключ эксперта.")
    return row


def reviewer_action(action,body,bearer,db_path):
    """Request-scoped authentication and authorization on every read, action and idempotent retry."""
    if action not in ("list","get","respond"):fail(404,"Нет такой команды эксперта.")
    with _transaction(db_path,action=="respond") as conn:
        identity=_identity(conn,bearer)
        fields(body,() if action=="list" else ("id",) if action=="get" else ACTION_FIELDS+("position","statement","evidence_refs"))
        if action!="list" and identifier(body["id"])!=identity["request_id"]:
            fail(404,"Запрос не найден в доступной области.")
        r=_get(conn,identity["request_id"])
        if (r["assignee"],r["role"])!=(identity["reviewer"],identity["role"]):
            fail(404,"Запрос не найден в доступной области.")
        if _screening_bound(conn,r['id']):
            if action=="list":
                return dict(items=[],scope="assigned_screening",screening_assigned=r["status"] in ("open","responded"))
            fail(403,"Ключ аудита ограничен слепой разметкой.")
        if action=="list":return dict(items=[_view(conn,r,False)],scope="assigned_request")
        if action=="get":return _view(conn,r)
        actor="reviewer:"+identity["reviewer"]+":"+identity["request_id"]
        key=identifier(body["idempotency_key"])
        digest,prior=_retry(conn,actor,key,action,body)
        if prior:return prior
        if rev(body["expected_revision"])!=r["revision"]:fail(412,"Устаревшая ревизия запроса.")
        _match_dossier(conn,r)
        if r["status"] not in ("open","returned"):fail(409,"Запрос не ожидает ответа эксперта.")
        stamp=serial(utcnow())
        response=dict(position=enum(body["position"],POSITIONS),statement=label(body["statement"],5000),
                      evidence_refs=references(body["evidence_refs"]),reviewer=r["assignee"],role=r["role"],
                      credential_id=identity["id"],at=stamp,reviewed_request_revision=r["revision"],
                      reviewed_dossier_revision=r["scope"]["dossier_revision"])
        r.update(latest_response=response,status="responded",revision=r["revision"]+1,updated_at=stamp)
        out=_save(conn,r,"respond","reviewer",identity["reviewer"],response)
        return _receipt(conn,actor,key,digest,out)


def issue_credential(db_path,request_id,reviewer,role,expires_at,output_file):
    """CLI-only. Secret is written once into a new private file, never returned or logged."""
    rid=identifier(request_id)
    owner=reviewer_id(reviewer)
    role=enum(role,ROLES)
    expires=clock(expires_at)
    if expires<=utcnow():fail(400,"Срок ключа уже истёк.")
    output=Path(output_file)
    credential_id="ec-"+uuid.uuid4().hex
    created_stat=None
    try:
        with _transaction(db_path,True) as c:
            r=_get(c,rid)
            if r["status"] in TERMINAL:fail(409,"Нельзя выпустить ключ для закрытого запроса.")
            if (r["assignee"],r["role"])!=(owner,role):fail(403,"Ключ должен соответствовать назначенному эксперту и роли.")
            token=CREDENTIAL_PREFIX+secrets.token_urlsafe(32)
            digest=hashlib.sha256(token.encode()).hexdigest()
            c.execute("INSERT INTO expert_credential VALUES(?,?,?,?,?,?,?,NULL)",
                      (credential_id,digest,rid,owner,role,serial(utcnow()),serial(expires)))
            try:
                fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
            except FileExistsError:fail(409,"Выходной файл уже существует.")
            with os.fdopen(fd,"w",encoding="ascii") as stream:
                created_stat=os.fstat(stream.fileno())
                os.fchmod(stream.fileno(),0o600)
                stream.write(token+"\n");stream.flush();os.fsync(stream.fileno())
            del token
    except BaseException:
        if created_stat is not None:
            try:
                current=output.lstat()
                if (current.st_dev,current.st_ino)==(created_stat.st_dev,created_stat.st_ino):
                    output.unlink()
            except FileNotFoundError:pass
        raise
    return dict(credential_id=credential_id,request_id=rid,reviewer=owner,role=role,expires_at=serial(expires))


def revoke_credential(db_path,credential_id):
    cid=identifier(credential_id)
    with _transaction(db_path,True) as c:
        row=c.execute("SELECT id,revoked FROM expert_credential WHERE id=?",(cid,)).fetchone()
        if row is None:fail(404,"Ключ не найден.")
        at=row["revoked"] or serial(utcnow())
        c.execute("UPDATE expert_credential SET revoked=COALESCE(revoked,?) WHERE id=?",(at,cid))
    return dict(credential_id=cid,revoked_at=at)
