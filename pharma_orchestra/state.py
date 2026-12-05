"""Durable state, content-addressed artifacts, CAS and a per-run process lock."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3

from .contracts import ContractError, canonical, digest, utcnow


class StateConflict(RuntimeError):
    pass


class StateStore:
    def __init__(self, directory):
        self.root = Path(directory).expanduser().resolve()
        # A separate namespace is mandatory; never open or migrate radar.sqlite3.
        if self.root.name in {"var", "data"} or (self.root / "radar.sqlite3").exists():
            raise ContractError("choose a dedicated orchestra data directory, not the production data directory")
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "orchestra.sqlite3"
        # Publish the schema marker only after all tables are durable. Most
        # opens only read it, so parallel dossiers do not compete on DDL.
        with self.connect() as db:
            exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
            if exists:
                version=db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
                if version:
                    if version[0]!="1":
                        raise ContractError("unsupported state schema; explicit migration required")
                    return
        with (self.root / ".schema.lock").open("a") as schema_lock, self.connect() as db:
            fcntl.flock(schema_lock, fcntl.LOCK_EX)
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, version INTEGER NOT NULL, state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(run_id TEXT NOT NULL, seq INTEGER NOT NULL, at TEXT NOT NULL,
                    kind TEXT NOT NULL, actor TEXT NOT NULL, payload TEXT NOT NULL, previous_hash TEXT NOT NULL,
                    hash TEXT NOT NULL, PRIMARY KEY(run_id,seq));
                CREATE TABLE IF NOT EXISTS artifacts(hash TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY, scope TEXT NOT NULL,
                    run_id TEXT NOT NULL, at TEXT NOT NULL, body TEXT NOT NULL);
            """)
            row = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if row and row[0] != "1":
                raise ContractError("unsupported state schema; explicit migration required")
            db.execute("INSERT OR IGNORE INTO meta VALUES('schema_version','1')")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def check_id(run_id):
        if not isinstance(run_id, str) or not re.fullmatch(r"[a-f0-9]{32}", run_id):
            raise ContractError("invalid run identifier")

    @contextmanager
    def lock(self, run_id):
        self.check_id(run_id)
        with (self.root / (run_id + ".lock")).open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise StateConflict("run has an active executor") from None
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def create(self, state):
        self.check_id(state["run_id"])
        at = utcnow()
        updated = dict(state, version=1, updated_at=at)
        payload = {"request_hash": digest(state["request"])}
        event = {"run_id": state["run_id"], "seq": 1, "at": at, "kind": "run_created", "actor": "controller",
                 "payload": payload, "previous_hash": ""}
        with self.connect() as db:
            db.execute("INSERT INTO runs VALUES(?,?,?)", (state["run_id"], 1, canonical(updated)))
            db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?)",
                       (state["run_id"], 1, at, "run_created", "controller", canonical(payload), "", digest(event)))
        state.update(version=1, updated_at=at)

    def load(self, run_id):
        self.check_id(run_id)
        with self.connect() as db:
            row = db.execute("SELECT version,state FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise KeyError(run_id)
        state = json.loads(row[1])
        state["version"] = row[0]
        return state

    def save(self, state, kind, actor, payload):
        """The state update and its event commit together, or neither does."""
        run_id = state["run_id"]
        expected = state.get("version", 0)
        at = utcnow()
        updated = dict(state, version=expected + 1, updated_at=at)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE runs SET version=?,state=? WHERE id=? AND version=?",
                                 (expected + 1, canonical(updated), run_id, expected)).rowcount
            if changed != 1:
                raise StateConflict("state changed by another writer")
            last = db.execute("SELECT seq,hash FROM events WHERE run_id=? ORDER BY seq DESC LIMIT 1", (run_id,)).fetchone()
            seq, previous = (last[0] + 1, last[1]) if last else (1, "")
            event = {"run_id": run_id, "seq": seq, "at": at, "kind": kind, "actor": actor,
                     "payload": payload, "previous_hash": previous}
            db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?)",
                       (run_id, seq, at, kind, actor, canonical(payload), previous, digest(event)))
        state.update(version=expected + 1, updated_at=at)

    def artifact(self, value, kind="json"):
        key = digest(value)
        with self.connect() as db:
            # The body is content addressed. Reading a previously persisted
            # artifact does not need to take SQLite's writer lock.
            if db.execute("SELECT 1 FROM artifacts WHERE hash=?", (key,)).fetchone() is None:
                db.execute("INSERT OR IGNORE INTO artifacts VALUES(?,?,?)", (key, kind, canonical(value)))
        return key

    def read_artifact(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ContractError("invalid artifact hash")
        with self.connect() as db:
            row = db.execute("SELECT body FROM artifacts WHERE hash=?", (key,)).fetchone()
        if not row:
            raise KeyError(key)
        value = json.loads(row[0])
        if digest(value) != key:
            raise ContractError("artifact integrity failure")
        return value

    def events(self, run_id, after=0):
        self.check_id(run_id)
        if type(after) is not int or after < 0:
            raise ContractError("after must be a nonnegative integer")
        with self.connect() as db:
            rows = db.execute("SELECT seq,at,kind,actor,payload,previous_hash,hash FROM events WHERE run_id=? AND seq>? ORDER BY seq",
                              (run_id, after)).fetchall()
        return [{"run_id": run_id, "seq": r[0], "at": r[1], "kind": r[2], "actor": r[3],
                 "payload": json.loads(r[4]), "previous_hash": r[5], "hash": r[6]} for r in rows]

    def audit_events(self, run_id):
        previous = ""
        events = self.events(run_id)
        if not events or len(events) != self.load(run_id)["version"]:
            return False
        for seq, event in enumerate(events, 1):
            supplied = event.pop("hash")
            if event["seq"] != seq or event["previous_hash"] != previous or digest(event) != supplied:
                return False
            previous = supplied
        return True

    def remember(self, scope, run_id, body):
        note = {"scope": scope, "run_id": run_id, "body": body}
        key = digest(note)
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO memories VALUES(?,?,?,?,?)", (key, scope, run_id, utcnow(), canonical(body)))
        return key

    def recall(self, scope, exclude_run="", limit=4):
        with self.connect() as db:
            rows = db.execute("SELECT id,run_id,at,body FROM memories WHERE scope=? AND run_id!=? ORDER BY at DESC LIMIT ?",
                              (scope, exclude_run, min(max(int(limit), 1), 10))).fetchall()
        return [{"id": r[0], "run_id": r[1], "at": r[2], "body": json.loads(r[3]),
                 "status": "prior_episode_not_new_evidence"} for r in rows]

    def export(self, run_id, destination):
        with self.lock(run_id):
            return self._export_locked(run_id, destination)

    def _export_locked(self, run_id, destination):
        target = Path(destination).resolve()
        target.mkdir(parents=True, exist_ok=True)
        state = self.load(run_id)
        (target / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        (target / "events.jsonl").write_text("".join(canonical(e) + "\n" for e in self.events(run_id)))
        # Export every referenced immutable artifact so a run can be independently inspected offline.
        refs = set(state.get("artifact_ids", []))
        for source in state.get("sources", {}).values():
            refs.update(source[k] for k in ("raw_hash",) if source.get(k))
        artifacts = target / "artifacts"
        artifacts.mkdir(exist_ok=True)
        for key in refs:
            (artifacts / (key + ".json")).write_text(canonical(self.read_artifact(key)) + "\n")
        return str(target)
