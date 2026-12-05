"""One explicitly authorized public registry record per research run.

The controller owns the target, field list, quota, timeout and admission policy.
A lease held across the GET never holds a database transaction. Dispatch consumes
one request allowance even if its final receipt is lost. No private inputs leave
the process. A failure still permits a clearly marked frozen-local assessment.
"""
from __future__ import annotations

import base64
import datetime as dt
from email.utils import parsedate_to_datetime
import json
import re
import time

from store import Conflict, db, dump, now, sha, uid
from run_evidence import fingerprint, stamp

HOST = "https://clinicaltrials.gov"
FIELDS = "NCTId,BriefTitle,OverallStatus,Phase,LocationCountry,LastUpdatePostDate,Condition,InterventionName,StartDate,PrimaryOutcomeMeasure,CompletionDate"
LEGACY = "registry_summary_v1"
PROTOCOL = "protocol_metadata_v1"
MAX_BYTES = 1_000_000
TIMEOUT = 8.0
TTL = 35
DDL = (
    """CREATE TABLE IF NOT EXISTS rk_acquire(
           run_id TEXT PRIMARY KEY REFERENCES rk_run(id),lineage TEXT NOT NULL,record_id TEXT NOT NULL,
           cap INTEGER NOT NULL,root_cap INTEGER NOT NULL,state TEXT NOT NULL,initial_manifest TEXT NOT NULL,
           next_at TEXT,observation_id TEXT,normalized_hash TEXT,body_hash TEXT,reason TEXT)""",
    """CREATE TABLE IF NOT EXISTS rk_http(
           id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES rk_acquire(run_id),number INTEGER NOT NULL,
           started TEXT NOT NULL,expires TEXT NOT NULL,ended TEXT,state TEXT NOT NULL,http_status INTEGER,
           elapsed_ms INTEGER,body_bytes INTEGER,body_hash TEXT,reason TEXT,UNIQUE(run_id,number))""",
    """CREATE TABLE IF NOT EXISTS rk_http_body(hash TEXT PRIMARY KEY,body BLOB NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS rk_acquire_spec(run_id TEXT PRIMARY KEY REFERENCES rk_acquire(run_id),
       profile TEXT NOT NULL,fields TEXT NOT NULL,hash TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS rk_acquire_lineage ON rk_acquire(lineage)",
)
OPEN = ("pending","dispatching","retry_wait")


def select_profile(profile):
    """Recognize the two immutable wire contracts. Adding fields requires a new version."""
    if profile==LEGACY:
        fields=FIELDS
        expected="1af3860a025095e795fd93fc2e970d386e722977d4bcda5e9a30a9ea923daa31"
    elif profile==PROTOCOL:
        from protocol_space import REGISTRY_METADATA_FIELDS
        fields=REGISTRY_METADATA_FIELDS
        expected="d8561752ba398a3ffd86449b7aa06899c9e029245347604dc02c2808e031fc1f"
    else:
        raise ValueError("Неизвестная версия списка полей реестра")
    if sha(fields.encode("ascii"))!=expected:
        raise ValueError("Проверка зафиксированной спецификации запроса не пройдена")
    return dict(profile=profile,fields=fields,hash=expected)


def _saved_spec(c,rid):
    old=c.execute("SELECT profile,fields,hash FROM rk_acquire_spec WHERE run_id=?",(rid,)).fetchone()
    if old is None:
        # All rows predating this table were created using the single legacy constant.
        req=c.execute("SELECT json_extract(request,'$.field_profile') FROM rk_run WHERE id=?",(rid,)).fetchone()
        if req and req[0] not in (None,LEGACY):
            raise ValueError("Отсутствует зафиксированная версия полей запроса")
        return select_profile(LEGACY)
    if dict(old)!=select_profile(old["profile"]):
        raise ValueError("Повреждена спецификация сохранённого запроса")
    return dict(old)


def config(request,context,mode,cutoff):
    method = request.get("acquisition","frozen")
    if method not in ("frozen","public_registry","public_registry_protocol"):
        raise ValueError("Неизвестный режим сбора источников")
    if method == "frozen":
        if request.get("public_record_id") or request.get("max_requests") not in (0,None):
            raise ValueError("Сетевой бюджет применим только к public_registry")
        return {"acquisition":method,"max_requests":0,"public_record_id":None}
    if cutoff or mode in ("AS-OF","BENCHMARK","COMPARE") or context.get("source_mode") != "stored_dossier":
        raise ValueError("Сетевой сбор допускается только в текущем рабочем исследовании")
    # Public NCT identifiers may come only from the ground-truth local dossier
    # association, archived JSON pointers, or the compiled seed catalogue.
    from catalog import CATALOG
    aid = context["asset_id"]
    ids = {x["value"] for x in context.get("records",[]) if x.get("domain")=="identity"
           and x.get("predicate")=="trial_id" and x.get("status")=="source_verified"
           and isinstance(x.get("value"),str) and re.fullmatch(r"NCT[0-9]{8}",x["value"])}
    seeded = CATALOG.get(aid,{}).get("nct")
    if seeded:
        ids.add(seeded)
    if re.fullmatch(r"nct[0-9]{8}",aid):
        ids.add(aid.upper())
    requested = request.get("public_record_id")
    if not requested and len(ids) == 1:
        requested = next(iter(ids))
    if not isinstance(requested,str) or not re.fullmatch(r"NCT[0-9]{8}",requested) or requested not in ids:
        raise ValueError("Нужен подтверждённый публичный NCT ID этого досье")
    cap = request.get("max_requests",1)
    if type(cap) is not int or not 1<=cap<=3:
        raise ValueError("Допустимы 1–3 HTTP-попытки, включая повторы")
    out={"acquisition":"public_registry","max_requests":cap,"public_record_id":requested}
    if method=="public_registry_protocol":
        out["field_profile"]=PROTOCOL
    return out


def _get(c,rid):
    return c.execute("SELECT * FROM rk_acquire WHERE run_id=?",(rid,)).fetchone()


def _counts(c,lineage):
    return c.execute("SELECT COUNT(*) FROM rk_http h JOIN rk_acquire a ON a.run_id=h.run_id WHERE a.lineage=?",
                     (lineage,)).fetchone()[0]


def enroll(c,r,req):
    account = c.execute("SELECT root_cap FROM rk_acquire WHERE lineage=? LIMIT 1",(r["lineage"],)).fetchone()
    root_cap = account[0] if account else req["max_requests"]
    cap = min(req["max_requests"],root_cap-_counts(c,r["lineage"]))
    if cap < 1:
        raise ValueError("Исчерпан суммарный HTTP-бюджет линии исследований")
    spec=select_profile(req.get("field_profile",LEGACY))
    if spec["profile"]==PROTOCOL:
        from protocol_space import protocol_profile
        prior=protocol_profile(c,req["scope"]["asset_id"],{"study_id":req["public_record_id"]})
        if prior["status"]!="protocol_documented":
            raise ValueError("Для адресного расширения нужна действующая сохранённая запись этого исследования")
    c.execute("INSERT INTO rk_acquire(run_id,lineage,record_id,cap,root_cap,state,initial_manifest) VALUES(?,?,?,?,?,?,?)",
              (r["id"],r["lineage"],req["public_record_id"],cap,root_cap,"pending",r["manifest"]))
    c.execute("INSERT INTO rk_acquire_spec VALUES(?,?,?,?)",(r["id"],spec["profile"],spec["fields"],spec["hash"]))


def view(c,rid):
    a = _get(c,rid)
    if not a:
        return dict(mode="frozen",status="disabled",requests=0,reserved=0,spent=0,cap=0,receipts=[])
    rows = [dict(x) for x in c.execute("""SELECT id,number,started,expires,ended,state,http_status,elapsed_ms,body_bytes,
                body_hash,reason FROM rk_http WHERE run_id=? ORDER BY number""",(rid,))]
    reserved = sum(x["state"]=="dispatching" for x in rows)
    spec=_saved_spec(c,rid)
    return dict(mode="public_registry",status=a["state"], cap=a["cap"],requests=len(rows),reserved=reserved,
                spent=len(rows)-reserved,available=max(0,a["cap"]-len(rows)),lineage_cap=a["root_cap"],
                lineage_requests=_counts(c,a["lineage"]),pages=sum(x["state"]=="admitted" for x in rows),
                url=HOST+"/api/v2/studies/"+a["record_id"],record_url=HOST+"/study/"+a["record_id"],
                public_params={"fields":spec["fields"]},field_profile=spec["profile"],field_spec_sha256=spec["hash"],
                provider="ClinicalTrials.gov",record_id=a["record_id"],
                receipts=rows,artifact_hash=a["body_hash"],observation_id=a["observation_id"],
                normalized_snapshot_hash=a["normalized_hash"],initial_manifest=a["initial_manifest"],
                reason=a["reason"],retry_after=a["next_at"],
                artifact_operation="run/acquisition_artifact" if a["body_hash"] else None,
                coverage="one_registry_record" if a["state"]=="admitted" else "partial_or_pending")


def acquisition_artifact(rid, digest):
    if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
        raise ValueError("Некорректный SHA-256")
    with db() as c:
        row=c.execute("""SELECT b.body,a.record_id FROM rk_http_body b JOIN rk_acquire a ON a.body_hash=b.hash
                         WHERE a.run_id=? AND b.hash=? AND a.state='admitted'""",(rid,digest)).fetchone()
        if not row:
            raise KeyError("Артефакт этого запуска отсутствует")
        data = bytes(row["body"])
        if sha(data)!=digest:
            raise ValueError("Хеш архива не совпадает")
        return dict(hash=digest,bytes=len(data),mime="application/json",encoding="base64",
                    data=base64.b64encode(data).decode("ascii"),url=HOST+"/api/v2/studies/"+row["record_id"])


def interrupt(c,rid,reason):
    a = _get(c,rid)
    if a and a["state"] in OPEN:
        c.execute("""UPDATE rk_http SET state='uncertain',reason=?,ended=? WHERE run_id=? AND state='dispatching'""",
                  (reason,now(),rid))
        c.execute("UPDATE rk_acquire SET state=?,reason=?,next_at=NULL WHERE run_id=?",(reason,reason,rid))


def _retry_delay(value):
    if re.fullmatch(r"[0-9]{1,9}",value):
        return min(86400,int(value))
    try:
        retry_at=parsedate_to_datetime(value)
        if retry_at.tzinfo is not None:
            return min(86400,max(0,int((retry_at-dt.datetime.now(dt.timezone.utc)).total_seconds())+1))
    except (ValueError,TypeError,OverflowError):
        pass
    return 0


def fetch_public_record(record_id,profile=LEGACY):
    """The only network boundary; exactly one GET, redirect and transport retries disabled."""
    import httpx
    if not re.fullmatch(r"NCT[0-9]{8}",record_id):
        raise ValueError("Некорректный публичный ID")
    url=HOST+"/api/v2/studies/"+record_id
    spec=select_profile(profile)
    clock=time.monotonic()
    with httpx.Client(timeout=TIMEOUT,follow_redirects=False,headers={"User-Agent":"PharmaRadar/2 public-registry-record"}) as client:
        with client.stream("GET",url,params={"fields":spec["fields"]}) as response:
            if response.status_code!=200:
                retry = response.headers.get("retry-after","")
                return dict(http_status=response.status_code,data=b"",error="http_status",
                            retry_after=_retry_delay(retry))
            if "json" not in response.headers.get("content-type","").lower():
                return dict(http_status=200,data=b"",error="unexpected_content_type")
            data=bytearray()
            for chunk in response.iter_bytes(chunk_size=32768):
                if len(data)+len(chunk)>MAX_BYTES:
                    return dict(http_status=200,data=b"",error="body_too_large")
                if time.monotonic()-clock>2*TIMEOUT:
                    return dict(http_status=200,data=b"",error="response_deadline")
                data.extend(chunk)
            return dict(http_status=200,data=bytes(data),error=None)


def _network(record_id,profile):
    clock=time.monotonic()
    try:
        out=fetch_public_record(record_id,profile)
    except Exception as exc:
        # Never echo exception text, URLs, response content, proxy or credentials.
        import httpx
        if not isinstance(exc,(OSError,ValueError,httpx.HTTPError)):
            raise
        out=dict(http_status=None,data=b"",error="transport_error")
    return out,round((time.monotonic()-clock)*1000)


def phase_pending(c,rid):
    a=_get(c,rid)
    return bool(a and a["state"] in OPEN)


def _freeze(c,r,status,reason):
    """Pin post-acquisition knowledge and publish local tasks atomically."""
    import run_core as k
    req=json.loads(r["request"])
    frozen=json.loads(r["packet"])
    scope=req["scope"]
    if status=="admitted":
        ctx=k.local_context(scope["asset_id"],private=frozen["access"]=="private",route=scope["route"],
                            territory=scope["territory"],_connection=c,**{key:scope[key] for key in
                            ("company","company_version","indication","population","horizon","site") if scope[key]!="unspecified"})
        if (frozen.get("assumptions") or {}).get("origin")=="operator_run_assumption":
            ctx["assumptions"]=frozen["assumptions"]
        k.validate_packet(ctx,scope,None)
    else:
        ctx=frozen
    manifest=fingerprint(ctx)
    c.execute("UPDATE rk_run SET packet=?,manifest=? WHERE id=?",(dump(ctx),manifest,r["id"]))
    c.execute("UPDATE rk_acquire SET state=?,reason=?,next_at=NULL WHERE run_id=?",(status,reason,r["id"]))
    k._build_tasks(c,r["id"],req,ctx,manifest)
    k._event(c,r["id"],"acquisition_settled",status=status,reason=reason,initial_manifest=r["manifest"],
             new_manifest=manifest,record_id=req["public_record_id"],snapshot_mode="post_acquisition_freeze")


def _reserve(c,r,a,steps,request_id,expected_version):
    import run_core as k
    signature=fingerprint(["advance",steps,expected_version])
    if request_id:
        receipt=c.execute("SELECT signature FROM rk_command WHERE run_id=? AND key=?",(r["id"],request_id)).fetchone()
        if receipt:
            if receipt[0]!=signature:
                raise Conflict("Ключ повтора привязан к другой команде")
            return None
    if expected_version is not None and r["version"]!=expected_version:
        raise Conflict("Запуск изменился; обновите версию")
    if k._expired(c,r) or r["status"]=="paused":
        return None
    if a["state"]=="dispatching":
        old=c.execute("SELECT id,expires FROM rk_http WHERE run_id=? AND state='dispatching'",(r["id"],)).fetchone()
        if old and stamp(old["expires"])<=stamp(now()):
            c.execute("UPDATE rk_http SET state='uncertain',reason='lost_or_expired_receipt',ended=? WHERE id=?",(now(),old["id"]))
            k._event(c,r["id"],"http_outcome_uncertain",attempt=old["id"],cost=1)
            _freeze(c,r,"uncertain","lost_or_expired_receipt")
        return None
    if a["next_at"] and stamp(a["next_at"])>stamp(now()):
        return None
    used=c.execute("SELECT COUNT(*) FROM rk_http WHERE run_id=?",(r["id"],)).fetchone()[0]
    if used>=a["cap"] or _counts(c,r["lineage"])>=a["root_cap"]:
        _freeze(c,r,"unavailable","http_budget_exhausted")
        return None
    token=uid()
    started=now()
    expires=min(stamp(started)+dt.timedelta(seconds=TTL),stamp(r["deadline"])).isoformat()
    c.execute("INSERT INTO rk_http(id,run_id,number,started,expires,state) VALUES(?,?,?,?,?,'dispatching')",
              (token,r["id"],used+1,started,expires))
    c.execute("UPDATE rk_acquire SET state='dispatching',next_at=NULL WHERE run_id=?",(r["id"],))
    c.execute("UPDATE rk_run SET status='running' WHERE id=?",(r["id"],))
    spec=_saved_spec(c,r["id"])
    k._event(c,r["id"],"http_reserved",attempt=token,number=used+1,provider="ClinicalTrials.gov",cost=1,
             url=HOST+"/api/v2/studies/"+a["record_id"],params={"fields":spec["fields"]},field_profile=spec["profile"],
             field_spec_sha256=spec["hash"],expires=expires)
    if request_id:
        c.execute("INSERT INTO rk_command VALUES(?,?,?,?)",(r["id"],request_id,signature,dump({"http_attempt":token})))
    return token


def _admit(c,r,a,data):
    if not isinstance(data,bytes) or not data or len(data)>MAX_BYTES:
        raise ValueError("invalid_body_size")
    spec=_saved_spec(c,r["id"])
    if spec["profile"]==PROTOCOL:
        def unique_object(pairs):
            result=dict(pairs)
            if len(result)!=len(pairs):
                raise ValueError("duplicate_source_field")
            return result
        study=json.loads(data,object_pairs_hook=unique_object)
        from protocol_space import validate_requested_metadata
        validate_requested_metadata(study)
    else:
        study=json.loads(data)
    p=study["protocolSection"]
    ident=p["identificationModule"]
    if ident["nctId"]!=a["record_id"] or not isinstance(ident.get("briefTitle"),str) or not ident["briefTitle"].strip():
        raise ValueError("wrong_record_identity")
    req=json.loads(r["request"])
    asset=req["scope"]["asset_id"]
    existing=c.execute("SELECT asset FROM study WHERE nct=?",(a["record_id"],)).fetchone()
    if existing and existing[0]!=asset:
        raise ValueError("conflicting_dossier_identity")
    from research import ingest
    _,target,oid,_,_=ingest(c,study,asset)
    if target!=asset:
        raise ValueError("conflicting_dossier_identity")
    # The canonical projection is a different byte representation. Keep both
    # digests, so exact HTTP bytes and normalized local knowledge are traceable.
    digest=sha(data)
    c.execute("INSERT OR IGNORE INTO rk_http_body VALUES(?,?)",(digest,data))
    normalized=c.execute("SELECT hash FROM observation WHERE id=?",(oid,)).fetchone()[0]
    c.execute("UPDATE rk_acquire SET body_hash=?,normalized_hash=?,observation_id=? WHERE run_id=?",
              (digest,normalized,oid,r["id"]))
    from evidence_chain import admit,init
    init(c)
    admit(c,asset)
    return digest


def _settle(c,r,a,token,out,elapsed):
    import run_core as k
    attempt=c.execute("SELECT * FROM rk_http WHERE id=? AND run_id=?",(token,r["id"])).fetchone()
    if not attempt:
        return
    if attempt["state"]=="uncertain":
        # A late response reconciles the original charge. It cannot alter the
        # dossier, retry count, run decision, or previous terminal event.
        c.execute("""UPDATE rk_http SET state='discarded_late',http_status=?,elapsed_ms=?,body_bytes=?,ended=?
                     WHERE id=? AND state='uncertain'""",
                  (out.get("http_status"),elapsed,len(out.get("data") or b""),now(),token))
        k._event(c,r["id"],"http_late_receipt_discarded",attempt=token,http_status=out.get("http_status"),
                 bytes=len(out.get("data") or b""),elapsed_ms=elapsed,additional_charge=0)
        return
    if attempt["state"]!="dispatching":
        return
    if k._expired(c,r):
        return
    if stamp(attempt["expires"])<=stamp(now()):
        c.execute("UPDATE rk_http SET state='uncertain',reason='late_result',ended=? WHERE id=?",(now(),token))
        _freeze(c,r,"uncertain","late_result")
        return
    data=out["data"]
    code=out["http_status"]
    error=out.get("error")
    digest=None
    if code==200 and error is None:
        c.execute("SAVEPOINT admit_registry_snapshot")
        try:
            digest=_admit(c,r,a,data)
            _freeze(c,r,"admitted",None)
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            c.execute("ROLLBACK TO admit_registry_snapshot")
            error="record_failed_schema_or_scope"
        finally:
            c.execute("RELEASE admit_registry_snapshot")
    state="admitted" if digest and error is None else "failed"
    c.execute("UPDATE rk_http SET state=?,ended=?,http_status=?,elapsed_ms=?,body_bytes=?,body_hash=?,reason=? WHERE id=?",
              (state,now(),code,elapsed,len(data),digest if state=="admitted" else None,error,token))
    k._event(c,r["id"],"http_receipt",attempt=token,state=state,http_status=code,elapsed_ms=elapsed,
             bytes=len(data),sha256=digest if state=="admitted" else None,charged_requests=1,error=error)
    if state=="admitted":
        return
    retryable=code in (429,500,502,503,504) or error=="transport_error"
    used=attempt["number"]
    delay=max(1,int(out.get("retry_after") or 0))
    next_at=stamp(now())+dt.timedelta(seconds=delay)
    if retryable and used<a["cap"] and _counts(c,r["lineage"])<a["root_cap"] and next_at<stamp(r["deadline"]):
        c.execute("UPDATE rk_acquire SET state='retry_wait',reason=?,next_at=? WHERE run_id=?",(error,next_at.isoformat(),r["id"]))
    else:
        _freeze(c,r,"unavailable",error or "http_status")


def handle(rid,steps,request_id,expected_version):
    """Return None if local execution is ready; otherwise one live receipt per command."""
    import run_core as k
    with db(True) as c:
        r=k._get(c,rid)
        a=_get(c,rid)
        if not a or a["state"] not in OPEN:
            return None
        token=_reserve(c,r,a,steps,request_id,expected_version)
        if not token:
            return k._status(c,rid)
        record_id=a["record_id"]
        profile=_saved_spec(c,rid)["profile"]
    out,elapsed=_network(record_id,profile)
    with db(True) as c:
        r=k._get(c,rid)
        _settle(c,r,_get(c,rid),token,out,elapsed)
        return k._status(c,rid)
