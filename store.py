"""Local, single-operator pilot. Public sources and local expert work are separated."""
import contextlib
import datetime as dt
import hashlib
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3
import uuid

BASE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("RADAR_DATA", BASE / "var"))
PLAN = Path(os.environ.get("RADAR_PLAN", BASE.parent / "Pharma_Radar_Planning" / "planning"))


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")


def uid():
    return uuid.uuid4().hex


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(body):
    return hashlib.sha256(body).hexdigest()


@contextlib.contextmanager
def db(write=False):
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(DATA / "radar.sqlite3", timeout=12, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        if write:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS asset(id TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS snapshot(hash TEXT PRIMARY KEY, body BLOB NOT NULL, mime TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS observation(id TEXT PRIMARY KEY,asset TEXT NOT NULL REFERENCES asset,source TEXT NOT NULL,url TEXT NOT NULL,hash TEXT NOT NULL REFERENCES snapshot,captured TEXT NOT NULL,summary TEXT NOT NULL, UNIQUE(asset,url,hash));
        CREATE TABLE IF NOT EXISTS study(nct TEXT PRIMARY KEY,asset TEXT NOT NULL REFERENCES asset, snapshot_id TEXT NOT NULL REFERENCES observation, name TEXT NOT NULL,phase TEXT NOT NULL,status TEXT NOT NULL,update_date TEXT NOT NULL,countries TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS revision(id TEXT PRIMARY KEY,asset TEXT NOT NULL REFERENCES asset,number INTEGER NOT NULL,kind TEXT NOT NULL,at TEXT NOT NULL,payload TEXT NOT NULL, UNIQUE(asset,number));
        CREATE TABLE IF NOT EXISTS run(id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, finished TEXT, config TEXT NOT NULL, result TEXT, requests INTEGER NOT NULL DEFAULT 0, cap INTEGER NOT NULL, cancel INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS event(seq INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT REFERENCES run,id TEXT NOT NULL,at TEXT NOT NULL,kind TEXT NOT NULL,detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS receipt(id TEXT PRIMARY KEY,request_hash TEXT NOT NULL,result TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS obs_asset ON observation(asset,captured);
        CREATE INDEX IF NOT EXISTS event_run ON event(run_id,seq);
        CREATE TABLE IF NOT EXISTS members(run_id TEXT NOT NULL REFERENCES run,nct TEXT NOT NULL,asset TEXT NOT NULL,snapshot_id TEXT NOT NULL REFERENCES observation,PRIMARY KEY(run_id,nct));
        """)
        if c.execute("PRAGMA user_version").fetchone()[0] not in (0,1):
            raise RuntimeError("Неподдерживаемая версия БД")
        c.execute("PRAGMA user_version=1")


def event(c, run, kind, message):
    c.execute("INSERT INTO event(run_id,id,at,kind,detail) VALUES(?,?,?,?,?)",(run,uid(),now(),kind,message))


def snapshot(c, asset, source, url, body, mime, summary):
    digest=sha(body)
    c.execute("INSERT OR IGNORE INTO snapshot VALUES(?,?,?)",(digest,body,mime))
    prev=c.execute("SELECT id FROM observation WHERE asset=? AND url=? AND hash=?",(asset,url,digest)).fetchone()
    if prev:
        from discovery_ext import _latest_observation, record_reobservation
        if _latest_observation(c,asset,source,url)!=prev[0]:
            record_reobservation(c,prev[0])
            from evidence_chain import observation_changed
            observation_changed(c,asset,url,prev[0])
            c.execute("UPDATE asset SET revision=revision+1 WHERE id=?",(asset,))
        return prev[0],False
    key=uid()
    c.execute("INSERT INTO observation VALUES(?,?,?,?,?,?,?)",(key,asset,source,url,digest,now(),dump(summary)))
    c.execute("UPDATE asset SET revision=revision+1 WHERE id=?",(asset,))
    from evidence_chain import observation_changed
    observation_changed(c,asset,url,key)
    return key,True


def asset_list(c):
    return [dict(id=r['id'], name=r['name'], revision=r['revision'], **json.loads(r['payload'])) for r in c.execute("SELECT * FROM asset ORDER BY CASE id WHEN 'capivasertib' THEN 0 WHEN 'lecanemab' THEN 1 WHEN 'donanemab' THEN 2 ELSE 3 END,name")]


@lru_cache(maxsize=1)
def curated_source_manifest():
    return json.loads((BASE/'curated_sources.json').read_text())

def evidence_projection(aid,claims,observations):
    latest={}
    for o in observations:
        if o['url'] not in latest or o.get('last_seen',o['captured'])>latest[o['url']].get('last_seen',latest[o['url']]['captured']):latest[o['url']]=o
    admitted={(x['statement_hash'],x['source_hash']) for x in curated_source_manifest().get(aid,[])}
    results=[]
    for cl in claims:
        source=latest.get(cl['url'])
        match=bool(source and (sha(dump(cl).encode()),source['hash']) in admitted)
        results.append(dict(cl,verified=match,snapshot_available=bool(source),source_hash=source['hash'] if source else None,verification_basis='pinned_curated_statement' if match else 'requires_review'))
    return results

def dossier(c, aid, private=True):
    r=c.execute("SELECT * FROM asset WHERE id=?",(aid,)).fetchone()
    if not r:
        raise KeyError("Досье не найдено")
    obs=[dict(id=o['id'],source=o['source'],url=o['url'],hash=o['hash'],captured=o['captured'],**json.loads(o['summary'])) for o in c.execute("SELECT * FROM observation WHERE asset=? ORDER BY captured DESC",(aid,))]
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_visit'").fetchone():
        visits=dict(c.execute("SELECT v.observation_id,MAX(v.at) FROM discovery_visit v JOIN observation o ON v.observation_id=o.id WHERE o.asset=? GROUP BY v.observation_id",(aid,)))
        for observation in obs:observation['last_seen']=max(observation['captured'],visits.get(observation['id'],''))
    trials=[dict(s) for s in c.execute("SELECT * FROM study WHERE asset=? ORDER BY nct",(aid,))]
    for s in trials:
        s['countries']=json.loads(s['countries'])
    result=dict(id=r['id'],name=r['name'],**json.loads(r['payload']),sources=obs,studies=trials)
    result['evidence']=evidence_projection(aid,result.get('claims',[]),obs)
    if private:
        result['related_studies']=[]
        if result.get('brand'):
            aliases={r['name'].casefold(),result['brand'].casefold()}
            for other in c.execute("SELECT t.*,s.body FROM study t JOIN observation o ON o.id=t.snapshot_id JOIN snapshot s ON s.hash=o.hash WHERE t.asset<>? ORDER BY t.update_date DESC",(aid,)):
                raw=json.loads(other['body'])
                interventions=raw['protocolSection'].get('armsInterventionsModule',{}).get('interventions',[])
                matched=[x['name'] for x in interventions if x.get('name','').casefold() in aliases]
                if matched:
                    result['related_studies'].append(dict(nct=other['nct'],asset=other['asset'],name=other['name'],phase=other['phase'],status=other['status'],update_date=other['update_date'],countries=json.loads(other['countries']),match=matched))
        result['revision']=r['revision']
        result['history']=[dict(id=h['id'],version=h['number'],kind=h['kind'],at=h['at'],data=json.loads(h['payload'])) for h in c.execute("SELECT * FROM revision WHERE asset=? ORDER BY number DESC",(aid,))]
    return result


class Conflict(ValueError):
    pass


def edit(aid, version, kind, payload, request_id):
    req=sha(dump([aid,version,kind,payload]).encode())
    if not request_id or len(request_id)>150:
        raise ValueError("Требуется ключ повтора")
    with db(True) as c:
        prev=c.execute("SELECT * FROM receipt WHERE id=?",(request_id,)).fetchone()
        if prev:
            if prev['request_hash']!=req: raise Conflict("Ключ повтора привязан к другой операции")
            return json.loads(prev['result'])
        current=c.execute("SELECT revision FROM asset WHERE id=?",(aid,)).fetchone()
        if not current: raise KeyError("Досье не найдено")
        if current[0]!=version: raise Conflict("Досье изменилось. Обновите версию.")
        rev=version+1
        key=uid()
        c.execute("INSERT INTO revision VALUES(?,?,?,?,?,?)",(key,aid,rev,kind,now(),dump(payload)))
        c.execute("UPDATE asset SET revision=? WHERE id=?",(rev,aid))
        result=dict(id=key,version=rev,kind=kind)
        c.execute("INSERT INTO receipt VALUES(?,?,?)",(request_id,req,dump(result)))
        return result

