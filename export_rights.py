"""Private per-snapshot denial overlay for redistribution through product exports.

The journal is independent of radar.sqlite3. Web reads never initialize it.
The administrative CLI can create a fresh journal and append denials. It has no
grant/reset/delete command. An entitlement is checked at each artifact delivery.
"""
import argparse
from collections import defaultdict, deque
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import uuid


PRIVATE_KEY = "export_source_hashes_v1"
HASH = re.compile(r"[0-9a-f]{64}")
GENESIS = "0"*64
WITHHELD_ID = "export:rights-withheld"
DENIED_LABEL = "Часть досье исключена из экспорта."
DDL = {
    "export_policy_meta": "CREATE TABLE export_policy_meta(id INTEGER PRIMARY KEY CHECK(id=1), instance TEXT NOT NULL, schema_version INTEGER NOT NULL CHECK(schema_version=1))",
    "export_denial": "CREATE TABLE export_denial(seq INTEGER PRIMARY KEY, snapshot_sha256 TEXT NOT NULL UNIQUE, at TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL, prior_hash TEXT NOT NULL, row_hash TEXT NOT NULL)",
    "export_denial_no_delete": "CREATE TRIGGER export_denial_no_delete BEFORE DELETE ON export_denial BEGIN SELECT RAISE(ABORT,'append-only export denial'); END",
    "export_denial_no_update": "CREATE TRIGGER export_denial_no_update BEFORE UPDATE ON export_denial BEGIN SELECT RAISE(ABORT,'append-only export denial'); END",
    "export_meta_no_delete": "CREATE TRIGGER export_meta_no_delete BEFORE DELETE ON export_policy_meta BEGIN SELECT RAISE(ABORT,'immutable export policy identity'); END",
    "export_meta_no_update": "CREATE TRIGGER export_meta_no_update BEFORE UPDATE ON export_policy_meta BEGIN SELECT RAISE(ABORT,'immutable export policy identity'); END",
}
SOURCE_TYPES = {"SourceSnapshot","Source"}


class PolicyUnavailable(RuntimeError):
    status=503


class DeliveryWithdrawn(RuntimeError):
    status=410


def _path(path):
    if path is not None:
        return Path(path)
    from store import DATA
    return Path(DATA)/"export_policy.sqlite3"


def _pack(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"),sort_keys=True,allow_nan=False).encode()


def _hash(value):
    if not isinstance(value,str) or not HASH.fullmatch(value):
        raise ValueError("Требуется SHA-256 в нижнем регистре.")
    return value


def _text(x,n):
    if not isinstance(x,str) or not 1<=len(x.strip())<=n:
        raise ValueError("Обязательны имя ответственного и основание в допустимых пределах.")
    return x.strip()


def _safe_parent(path):
    parent=path.parent
    if path.is_symlink() or parent.is_symlink():
        raise PolicyUnavailable("Политика экспорта недоступна: путь не является частным локальным файлом.")
    item=parent.stat()
    if not stat.S_ISDIR(item.st_mode) or item.st_uid!=os.geteuid() or item.st_mode & 0o022:
        raise PolicyUnavailable("Каталог политики не защищён от посторонней записи.")


def initialize(path=None):
    """Explicit local provisioning only; never overwrite/reinitialize an existing policy."""
    dest=_path(path)
    _safe_parent(dest)
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
    created=os.fstat(fd)
    os.close(fd)
    try:
        conn=sqlite3.connect(dest.absolute().as_uri()+"?mode=rw",uri=True)
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("BEGIN IMMEDIATE")
            for sql in DDL.values():conn.execute(sql)
            conn.execute("INSERT INTO export_policy_meta VALUES(1,?,1)",(uuid.uuid4().hex,))
            conn.execute("PRAGMA user_version=1")
            conn.commit()
        finally:conn.close()
    except Exception:
        if dest.exists() and (dest.stat().st_dev,dest.stat().st_ino)==(created.st_dev,created.st_ino):dest.unlink()
        raise
    return {"initialized":True,"schema_version":1}


@contextmanager
def _open(path,write=False):
    conn=None
    try:
        dest=_path(path)
        _safe_parent(dest)
        f=dest.lstat()
        if not stat.S_ISREG(f.st_mode) or f.st_uid!=os.geteuid() or stat.S_IMODE(f.st_mode)!=0o600 or f.st_nlink!=1:
            raise PolicyUnavailable("Неприемлемые тип, владелец или права файла политики экспорта.")
        mode="rw" if write else "ro"
        conn=sqlite3.connect(dest.absolute().as_uri()+"?mode="+mode,uri=True,timeout=8)
        conn.execute("PRAGMA trusted_schema=OFF")
        if not write:conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        if write:conn.commit()
    except (OSError,sqlite3.Error,TypeError,ValueError,UnicodeError) as exc:
        raise PolicyUnavailable("Политика экспорта недоступна или повреждена. Выдача приостановлена.") from exc
    finally:
        if conn is not None:conn.close()


def _chain(conn):
    sql=dict(conn.execute("SELECT name,sql FROM sqlite_schema WHERE substr(name,1,7)!='sqlite_'"))
    if sql!=DDL or conn.execute("PRAGMA user_version").fetchone()[0]!=1 or conn.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
        raise PolicyUnavailable("Нарушена схема или целостность политики экспорта.")
    meta=conn.execute("SELECT id,instance,schema_version FROM export_policy_meta").fetchall()
    if len(meta)!=1 or meta[0][0]!=1 or meta[0][2]!=1 or not re.fullmatch(r"[a-f0-9]{32}",str(meta[0][1])):
        raise PolicyUnavailable("Неизвестный журнал политики экспорта.")
    instance=meta[0][1];prior=GENESIS;denied=set();seq=0
    for seq_,snap,at,actor,reason,prior_,row_hash in conn.execute("SELECT * FROM export_denial ORDER BY seq"):
        message=[instance,seq_,snap,at,actor,reason,prior_]
        if seq_!=seq+1 or prior_!=prior or not isinstance(snap,str) or not HASH.fullmatch(snap) or snap in denied or hashlib.sha256(_pack(message)).hexdigest()!=row_hash:
            raise PolicyUnavailable("Нарушена последовательность версий политики экспорта.")
        seq=seq_;prior=row_hash;denied.add(snap)
    return instance,seq,prior,denied


def denied_hashes(policy_path=None):
    with _open(policy_path) as c:
        return frozenset(_chain(c)[3])


def deny_snapshot(snapshot_sha256,actor,reason,policy_path=None):
    """CLI-only monotonic denial. The source of a supplied legal conclusion is not verified here."""
    snap=_hash(snapshot_sha256);actor=_text(actor,128);reason=_text(reason,2000)
    with _open(policy_path,True) as c:
        ident,seq,prior,denied=_chain(c)
        if snap in denied:
            v=c.execute("SELECT seq FROM export_denial WHERE snapshot_sha256=?",(snap,)).fetchone()[0]
            return {"status":"already_denied","revision":v}
        now=datetime.now(timezone.utc).isoformat(timespec="microseconds")
        fields=[seq+1,snap,now,actor,reason,prior]
        digest=hashlib.sha256(_pack([ident,*fields])).hexdigest()
        c.execute("INSERT INTO export_denial VALUES(?,?,?,?,?,?,?)",(*fields,digest))
    return {"status":"denied","revision":seq+1}


def _source_hash(node):
    return node.get("hash") or (node.get("data") or {}).get("source_hash")


def _strings(value):
    if isinstance(value,str):
        yield value
    elif isinstance(value,list):
        for v in value:yield from _strings(v)
    elif isinstance(value,dict):
        for k,v in value.items():
            yield k
            yield from _strings(v)


def _redaction_seeds(graph,denied):
    nodes=graph.get("nodes")
    edges=graph.get("edges")
    if not isinstance(nodes,list) or not isinstance(edges,list):
        raise DeliveryWithdrawn("Экспорт требует граф с проверяемыми зависимостями.")
    by_id={}
    for n in nodes:
        if not isinstance(n,dict) or not isinstance(n.get("id"),str) or not isinstance(n.get("type"),str) or not isinstance(n.get("data",{}),dict):
            raise DeliveryWithdrawn("Невозможно проверить происхождение записи.")
        if n["id"] in by_id:
            raise DeliveryWithdrawn("Неоднозначное происхождение записи.")
        by_id[n["id"]]=n
    children=defaultdict(set)
    blocked=set()
    for e in edges:
        if not isinstance(e,dict) or not isinstance(e.get("from"),str) or not isinstance(e.get("to"),str):
            raise DeliveryWithdrawn("Невозможно проверить связь графа.")
        if e["to"] in by_id and e["from"] not in by_id:blocked.add(e["to"])
        if e["from"] in by_id and e["to"] in by_id:children[e["from"]].add(e["to"])
    # Data payloads can contain a pointer independently of a presentation edge.
    # This also invalidates a second evidence-link object whose claim was withheld.
    identifiers={k:k for k in by_id}
    for k,n in by_id.items():
        if n["type"] in SOURCE_TYPES and k.startswith("s:"):
            identifiers.setdefault(k[2:],k)
    for k,n in by_id.items():
        if n["type"] in SOURCE_TYPES:
            h=_source_hash(n)
            if not isinstance(h,str) or not HASH.fullmatch(h) or h in denied:blocked.add(k)
        for word in _strings({f:v for f,v in n.items() if f!="id"}):
            ref=identifiers.get(word)
            if ref is not None and ref!=k:children[ref].add(k)
            if word in denied or any(h in denied for h in re.findall(r"(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])",word)):
                blocked.add(k)
    queue=deque(blocked)
    while queue:
        for target in children[queue.popleft()]:
            if target not in blocked:
                blocked.add(target);queue.append(target)
    return by_id,blocked


def redact_graph(graph,denied):
    """Pure conservative redaction. One constant tombstone replaces all withheld nodes."""
    if not isinstance(graph,dict):raise DeliveryWithdrawn("Требуется граф досье.")
    denied=frozenset(_hash(h) for h in denied)
    by_id,blocked=_redaction_seeds(graph,denied)
    if not blocked:
        # Keep only typed export envelope fields. Unmodelled projections have no support ledger.
        return deepcopy({k:graph[k] for k in ("asset_id","as_of","revision","time_basis","semantic_states","nodes","edges") if k in graph})
    if WITHHELD_ID in by_id:raise DeliveryWithdrawn("Конфликт идентификаторов замещения.")
    permitted=set(by_id)-blocked
    result={k:deepcopy(graph[k]) for k in ("asset_id","as_of","time_basis","semantic_states") if k in graph}
    result["nodes"]=[deepcopy(n) for n in graph["nodes"] if n["id"] in permitted]
    result["nodes"].append(dict(id=WITHHELD_ID,type="ExportRestriction",label=DENIED_LABEL,
                                version=None,status="withheld",data={}))
    result["edges"]=[{k:deepcopy(e[k]) for k in ("from","to","relation") if k in e}
                     for e in graph["edges"] if e["from"] in permitted and e["to"] in permitted]
    result["revision"]=hashlib.sha256(_pack([result["nodes"],result["edges"]])).hexdigest()[:16]
    return result


def internal_manifest(sanitized_graph):
    """Persist only server-side. Do not copy this record into downloadable manifests/receipts."""
    snapshots=set()
    for n in sanitized_graph["nodes"]:
        if n["type"] in SOURCE_TYPES:
            snapshots.add(_hash(_source_hash(n)))
        # A modeled result may carry a pointer inside an embedded source record.
        # Overcapture of other SHA-256 fingerprints is conservative: only equality
        # with an actually withdrawn snapshot can stop a subsequent delivery.
        for value in _strings(n.get("data",{})):
            snapshots.update(re.findall(r"(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])",value))
    return {PRIVATE_KEY:sorted(snapshots)}


def public_manifest(manifest):
    return {k:v for k,v in manifest.items() if k!=PRIVATE_KEY}


def check_delivery(manifest,policy_path=None):
    """Read the current independent journal immediately before serving any stored representation."""
    denied=denied_hashes(policy_path)
    if not isinstance(manifest,dict):raise DeliveryWithdrawn("Непроверяемый комплект экспорта.")
    hashes=manifest.get(PRIVATE_KEY)
    if hashes is None and not denied:
        return  # A pre-overlay archive cannot contain a currently denied source in an empty policy.
    if not isinstance(hashes,list) or not all(isinstance(v,str) and HASH.fullmatch(v) for v in hashes):
        raise DeliveryWithdrawn("Состав источников ранее созданного комплекта не подтверждён. Требуется новый экспорт.")
    if denied.intersection(hashes):
        raise DeliveryWithdrawn("Условия экспорта изменились. Старый комплект больше не выдаётся.")


def legacy_export(full_payload,denied):
    """Preserve existing unfiltered shape only when no denies and every graph node is portable."""
    denied=frozenset(denied)
    knowledge=redact_graph(full_payload["knowledge"],denied)
    filtered=any(n["id"]==WITHHELD_ID for n in knowledge["nodes"])
    if not denied and not filtered:
        return {**deepcopy(full_payload),"knowledge":knowledge}
    # dossier/clinical/routes can contain cached pointers, free text and computed
    # summaries without typed lineage. They cannot be established as portable.
    return dict(format="pharma-radar-dossier/2",exported_at=full_payload.get("exported_at"),
                scope="private_workspace",knowledge=knowledge,
                export_note="Непрослеживаемые дополнительные представления исключены из экспорта.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy",type=Path,required=True)
    actions=parser.add_subparsers(dest="action",required=True)
    actions.add_parser("init")
    deny=actions.add_parser("deny")
    deny.add_argument("--sha256",required=True)
    deny.add_argument("--actor",required=True)
    deny.add_argument("--reason",required=True)
    args=parser.parse_args()
    try:
        result=initialize(args.policy) if args.action=="init" else deny_snapshot(args.sha256,args.actor,args.reason,args.policy)
    except (OSError,ValueError,PolicyUnavailable) as exc:
        print(str(exc),file=sys.stderr);return 2
    print(json.dumps(result));return 0


if __name__=="__main__":
    sys.exit(main())
