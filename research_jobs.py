"""Durable, isolated queues for ordinary PHARMA RADAR work.

Workers receive one JSON payload. Cancellation is cooperative; no process is
killed. A cancelled/completed job is never silently restarted. Query and dossier
queues, as well as their I/O pools, are isolated by interactive/bulk lane.
"""
from __future__ import annotations

import concurrent.futures as cf
from contextlib import contextmanager
import contextvars
import copy
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid

import store

_CURRENT = contextvars.ContextVar("pharma_research_job", default=None)
TERMINAL = frozenset({"done", "cancelled", "failed"})
ACTIVE = frozenset({"queued", "running", "cancelling", "pausing"})
LANES = {"interactive": {"workers": 2, "pending": 16}, "bulk": {"workers": 1, "pending": 8}}
STAGES = frozenset({"query", "dossiers"})
MAX_ATTEMPTS = 3


class Cancelled(cf.CancelledError):
    """The persisted run cancellation was observed between atomic operations."""


class Paused(RuntimeError):
    """The persisted pause was observed; checkpoints and payload are retained."""


class QueueFull(RuntimeError):
    pass


class PayloadConflict(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _run_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise ValueError("Invalid run identifier")
    return value


def _pid_start(pid):
    try:
        return Path("/proc/" + str(pid) + "/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def _owner_alive(row):
    pid = row.get("owner_pid")
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return row.get("owner_start") is None or row["owner_start"] == _pid_start(pid)


class ContextExecutor:
    """Bounded backpressure plus a fresh ContextVar snapshot for every task."""
    def __init__(self, workers, pending, name):
        self.executor = cf.ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
        self.slots = threading.BoundedSemaphore(pending)
        self.closed = False

    def submit(self, worker, *args, **kwargs):
        if self.closed:
            raise RuntimeError("Executor is shut down")
        while not self.slots.acquire(timeout=0.1):
            checkpoint()
        context = contextvars.copy_context()
        try:
            future = self.executor.submit(context.run, worker, *args, **kwargs)
        except BaseException:
            self.slots.release()
            raise
        future.add_done_callback(lambda unused: self.slots.release())
        return future

    def shutdown(self, wait=True, cancel_futures=False):
        self.closed = True
        self.executor.shutdown(wait=wait, cancel_futures=cancel_futures)


class Scheduler:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "jobs.sqlite"
        self.owner = uuid.uuid4().hex
        self.pid = os.getpid()
        self.pid_start = _pid_start(self.pid)
        self.futures = {}
        self.handlers = {}
        self.pools = {}
        self.guard = threading.RLock()
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS job_control(
                    run_id TEXT PRIMARY KEY, cancel_requested INTEGER NOT NULL DEFAULT 0,
                    pause_requested INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS job(
                    run_id TEXT NOT NULL, stage TEXT NOT NULL, lane TEXT NOT NULL,
                    payload_hash TEXT NOT NULL, payload TEXT NOT NULL,
                    status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,
                    owner TEXT, owner_pid INTEGER, owner_start TEXT,
                    created TEXT NOT NULL, updated TEXT NOT NULL, started TEXT, finished TEXT,
                    progress TEXT NOT NULL DEFAULT '{}', result TEXT, error TEXT, pause_reason TEXT,
                    PRIMARY KEY(run_id,stage));
                CREATE TABLE IF NOT EXISTS job_event(
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, stage TEXT,
                    at TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS job_queue ON job(lane,stage,status,created);
                CREATE INDEX IF NOT EXISTS job_event_run ON job_event(run_id,seq);
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(job)")}
            if "failures" not in columns:
                db.execute("ALTER TABLE job ADD COLUMN failures INTEGER NOT NULL DEFAULT 0")

    @contextmanager
    def _db(self, write=False):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _event(db, run_id, stage, kind, payload):
        db.execute("INSERT INTO job_event(run_id,stage,at,kind,payload) VALUES(?,?,?,?,?)",
                   (run_id, stage, _now(), kind, _json(payload)))

    @staticmethod
    def _control(db, run_id):
        row = db.execute("SELECT * FROM job_control WHERE run_id=?", (run_id,)).fetchone()
        return dict(row) if row else {"cancel_requested": 0, "pause_requested": 0}

    def _row(self, run_id, stage):
        with self._db() as db:
            row = db.execute("SELECT * FROM job WHERE run_id=? AND stage=?", (run_id, stage)).fetchone()
            return dict(row) if row else None

    def get_pool(self, lane, kind):
        if lane not in LANES or kind not in {"query", "dossiers", "clinical", "io"}:
            raise ValueError("Invalid queue lane or pool kind")
        key = (lane, kind)
        with self.guard:
            if key not in self.pools:
                workers = LANES[lane]["workers"]
                if kind in {"clinical", "io"}:
                    workers = 4 if lane == "interactive" else 1 if kind == "clinical" else 2
                self.pools[key] = ContextExecutor(workers, LANES[lane]["pending"],
                                                  "radar-" + lane + "-" + kind)
            return self.pools[key]

    def _finished_future(self, row):
        future = cf.Future()
        status = row["status"]
        if status == "done":
            future.set_result(json.loads(row["result"]) if row.get("result") is not None else None)
        elif status == "cancelled":
            future.set_exception(Cancelled("Run was cancelled"))
        elif status == "paused":
            future.set_exception(Paused("Run is paused"))
        else:
            future.set_exception(RuntimeError(row.get("error") or "Job failed"))
        return future

    def _watch(self, run_id, stage):
        key = (run_id, stage)
        with self.guard:
            old = self.futures.get(key)
            if old and not old.done():
                return old
            future = cf.Future()
            self.futures[key] = future
        def monitor():
            while not future.done():
                row = self._row(run_id, stage)
                if row and row["status"] in TERMINAL | {"paused"}:
                    completed = self._finished_future(row)
                    try:
                        future.set_result(completed.result())
                    except BaseException as error:
                        if not future.done():
                            future.set_exception(error)
                    return
                time.sleep(0.1)
        threading.Thread(target=monitor, name="radar-job-observer", daemon=True).start()
        return future

    def _schedule(self, run_id, stage, worker):
        key = (run_id, stage)
        with self.guard:
            old = self.futures.get(key)
            if old and not old.done():
                return old
            row = self._row(run_id, stage)
            if row["status"] != "queued":
                return self._finished_future(row) if row["status"] in TERMINAL | {"paused"} else self._watch(run_id, stage)
            future = self.get_pool(row["lane"], stage).submit(self._execute, run_id, stage, worker)
            self.futures[key] = future
            return future

    def submit(self, run_id, stage, payload, worker, lane="interactive", retry=False):
        _run_id(run_id)
        if stage not in STAGES or lane not in LANES or not callable(worker) or type(retry) is not bool:
            raise ValueError("Invalid research job contract")
        encoded = _json(payload)
        if len(encoded.encode()) > 8 * 1024 * 1024:
            raise ValueError("Research job payload exceeds the durable queue limit")
        fingerprint = _sha(payload)
        self.handlers[stage] = worker
        with self._db(write=True) as db:
            control = self._control(db, run_id)
            prior = db.execute("SELECT * FROM job WHERE run_id=? AND stage=?", (run_id, stage)).fetchone()
            if prior:
                prior = dict(prior)
                if prior["payload_hash"] != fingerprint or prior["lane"] != lane:
                    raise PayloadConflict("Run/stage already exists with another payload or lane")
                if prior["status"] in TERMINAL | {"paused"} and not (prior["status"] == "failed" and retry):
                    return self._finished_future(prior)
                if prior["status"] == "failed":
                    if control["cancel_requested"] or prior["failures"] >= MAX_ATTEMPTS:
                        return self._finished_future(prior)
                    db.execute("UPDATE job SET status='queued',error=NULL,finished=NULL,updated=?,owner=NULL,owner_pid=NULL,owner_start=NULL WHERE run_id=? AND stage=?",
                               (_now(), run_id, stage))
                    self._event(db, run_id, stage, "retry_requested", {"attempts": prior["attempts"]})
            else:
                if control["cancel_requested"]:
                    future = cf.Future()
                    future.set_exception(Cancelled("Cancelled runs cannot create another stage"))
                    return future
                pending = db.execute("SELECT COUNT(*) FROM job WHERE lane=? AND stage=? AND status IN ('queued','running','pausing','cancelling')",
                                     (lane, stage)).fetchone()[0]
                if pending >= LANES[lane]["pending"]:
                    raise QueueFull("This lane/stage queue is full; other lanes remain independent")
                db.execute("INSERT OR IGNORE INTO job_control(run_id,updated) VALUES(?,?)", (run_id, _now()))
                status = "paused" if control["pause_requested"] else "queued"
                db.execute("""INSERT INTO job(run_id,stage,lane,payload_hash,payload,status,created,updated,pause_reason)
                              VALUES(?,?,?,?,?,?,?,?,?)""",
                           (run_id, stage, lane, fingerprint, encoded, status, _now(), _now(),
                            "user" if status == "paused" else None))
                self._event(db, run_id, stage, "submitted", {"lane": lane, "payload_hash": fingerprint})
        return self._schedule(run_id, stage, worker)

    def _execute(self, run_id, stage, worker):
        lock_dir = self.directory / "job-locks"
        lock_dir.mkdir(exist_ok=True)
        lock_path = lock_dir / (_sha([run_id, stage]) + ".lock")
        with lock_path.open("a") as lease:
            while True:
                try:
                    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    # Wait for the owner's actual result or lease release, never
                    # this worker's own Future. A crashed owner releases flock.
                    observed = self._row(run_id, stage)
                    if observed["status"] in TERMINAL | {"paused"}:
                        return self._finished_future(observed).result()
                    time.sleep(0.1)
            context_token = None
            try:
                with self._db(write=True) as db:
                    row = dict(db.execute("SELECT * FROM job WHERE run_id=? AND stage=?", (run_id, stage)).fetchone())
                    control = self._control(db, run_id)
                    if row["status"] != "queued":
                        return self._finished_future(row).result() if row["status"] in TERMINAL | {"paused"} else None
                    if control["cancel_requested"]:
                        db.execute("UPDATE job SET status='cancelled',finished=?,updated=? WHERE run_id=? AND stage=?",
                                   (_now(), _now(), run_id, stage))
                        raise Cancelled("Cancelled before execution")
                    if control["pause_requested"]:
                        db.execute("UPDATE job SET status='paused',pause_reason='user',updated=? WHERE run_id=? AND stage=?",
                                   (_now(), run_id, stage))
                        raise Paused("Paused before execution")
                    if row["failures"] >= MAX_ATTEMPTS:
                        db.execute("UPDATE job SET status='failed',error='Recovery attempt ceiling reached',finished=?,updated=? WHERE run_id=? AND stage=?",
                                   (_now(), _now(), run_id, stage))
                        raise RuntimeError("Recovery attempt ceiling reached")
                    db.execute("""UPDATE job SET status='running',attempts=attempts+1,owner=?,owner_pid=?,owner_start=?,
                                  started=?,updated=?,error=NULL WHERE run_id=? AND stage=?""",
                               (self.owner, self.pid, self.pid_start, _now(), _now(), run_id, stage))
                    self._event(db, run_id, stage, "started", {"attempt": row["attempts"] + 1, "lane": row["lane"]})
                context_token = _CURRENT.set(dict(scheduler=self, run_id=run_id, stage=stage, lane=row["lane"]))
                self.checkpoint(run_id)
                result = worker(json.loads(row["payload"]))
                self.checkpoint(run_id)
                encoded = _json(result)
                if len(encoded.encode()) > 8 * 1024 * 1024:
                    raise ValueError("Job result exceeds durable result limit; return an artifact reference")
                with self._db(write=True) as db:
                    db.execute("UPDATE job SET status='done',result=?,finished=?,updated=? WHERE run_id=? AND stage=?",
                               (encoded, _now(), _now(), run_id, stage))
                    self._event(db, run_id, stage, "done", {})
                return result
            except Cancelled:
                self._stop(run_id, stage, "cancelled", "User cancellation observed")
                raise
            except Paused:
                self._stop(run_id, stage, "paused", None)
                raise
            except BaseException as error:
                self._stop(run_id, stage, "failed", type(error).__name__ + ": " + str(error)[:1000])
                raise
            finally:
                if context_token is not None:
                    _CURRENT.reset(context_token)
                fcntl.flock(lease, fcntl.LOCK_UN)

    def _stop(self, run_id, stage, status, error):
        with self._db(write=True) as db:
            db.execute("UPDATE job SET status=?,error=?,pause_reason=?,finished=?,updated=?,failures=failures+? WHERE run_id=? AND stage=?",
                       (status, error, "user" if status == "paused" else None,
                        None if status == "paused" else _now(), _now(), int(status == "failed"), run_id, stage))
            self._event(db, run_id, stage, status, {"error": error})

    def cancelled(self, run_id):
        if run_id is None:
            return False
        with self._db() as db:
            return bool(self._control(db, _run_id(run_id))["cancel_requested"])

    def checkpoint(self, run_id):
        if run_id is None:
            return
        with self._db() as db:
            control = self._control(db, _run_id(run_id))
        if control["cancel_requested"]:
            raise Cancelled("Cancelled at an atomic checkpoint")
        if control["pause_requested"]:
            raise Paused("Paused at an atomic checkpoint")

    def progress(self, run_id, stage, **fields):
        _run_id(run_id)
        if not isinstance(stage, str) or not 1 <= len(stage) <= 100:
            raise ValueError("Invalid progress stage")
        value = dict(stage=stage, at=_now(), **fields)
        if len(_json(value).encode()) > 65536:
            value = dict(stage=stage, at=_now(), full_progress_sha256=_sha(value),
                         status="oversized_progress_omitted")
        current = _CURRENT.get()
        job_stage = current["stage"] if current and current["run_id"] == run_id else stage if stage in STAGES else None
        with self._db(write=True) as db:
            if job_stage is None:
                row = db.execute("SELECT stage FROM job WHERE run_id=? ORDER BY updated DESC LIMIT 1", (run_id,)).fetchone()
                job_stage = row[0] if row else None
            if job_stage:
                db.execute("UPDATE job SET progress=?,updated=? WHERE run_id=? AND stage=?",
                           (_json(value), _now(), run_id, job_stage))
            self._event(db, run_id, job_stage, "progress", value)
        return value

    def request_cancel(self, run_id):
        _run_id(run_id)
        with self._db(write=True) as db:
            db.execute("""INSERT INTO job_control(run_id,cancel_requested,pause_requested,updated) VALUES(?,1,0,?)
                          ON CONFLICT(run_id) DO UPDATE SET cancel_requested=1,pause_requested=0,updated=excluded.updated""",
                       (run_id, _now()))
            db.execute("UPDATE job SET status='cancelled',finished=?,updated=? WHERE run_id=? AND status IN ('queued','paused')",
                       (_now(), _now(), run_id))
            db.execute("UPDATE job SET status='cancelling',updated=? WHERE run_id=? AND status IN ('running','pausing')",
                       (_now(), run_id))
            self._event(db, run_id, None, "cancel_requested", {})
        with self.guard:
            for (rid, stage), future in list(self.futures.items()):
                if rid == run_id and not future.running():
                    future.cancel()
        return self.status(run_id)

    def pause(self, run_id):
        _run_id(run_id)
        with self._db(write=True) as db:
            control = self._control(db, run_id)
            if control["cancel_requested"]:
                raise Cancelled("A cancelled run cannot be paused or resumed")
            db.execute("""INSERT INTO job_control(run_id,pause_requested,updated) VALUES(?,1,?)
                          ON CONFLICT(run_id) DO UPDATE SET pause_requested=1,updated=excluded.updated""",
                       (run_id, _now()))
            db.execute("UPDATE job SET status='paused',pause_reason='user',updated=? WHERE run_id=? AND status='queued'",
                       (_now(), run_id))
            db.execute("UPDATE job SET status='pausing',updated=? WHERE run_id=? AND status='running'", (_now(), run_id))
            self._event(db, run_id, None, "pause_requested", {})
        with self.guard:
            for (rid, stage), future in list(self.futures.items()):
                if rid == run_id and not future.running():
                    future.cancel()
        return self.status(run_id)

    def resume(self, run_id, handlers=None):
        _run_id(run_id)
        if handlers:
            self.handlers.update(handlers)
        with self.guard:
            if any(rid == run_id and not future.done() for (rid, stage), future in self.futures.items()):
                raise RuntimeError("Wait until the paused worker releases its execution lease")
        with self._db(write=True) as db:
            control = self._control(db, run_id)
            if control["cancel_requested"]:
                raise Cancelled("Cancelled runs are terminal; resume is prohibited")
            active = db.execute("SELECT COUNT(*) FROM job WHERE run_id=? AND status='pausing'", (run_id,)).fetchone()[0]
            if active:
                raise RuntimeError("Wait until the running atomic operation acknowledges pause")
            db.execute("UPDATE job_control SET pause_requested=0,updated=? WHERE run_id=?", (_now(), run_id))
            rows = [dict(row) for row in db.execute("SELECT * FROM job WHERE run_id=? AND status='paused'", (run_id,))]
            for row in rows:
                if row["stage"] not in self.handlers:
                    continue
                if row["failures"] >= MAX_ATTEMPTS:
                    continue
                db.execute("UPDATE job SET status='queued',pause_reason=NULL,owner=NULL,owner_pid=NULL,owner_start=NULL,updated=? WHERE run_id=? AND stage=?",
                           (_now(), run_id, row["stage"]))
            self._event(db, run_id, None, "resume_requested", {"stages": [row["stage"] for row in rows]})
        futures = {}
        for row in rows:
            if row["stage"] in self.handlers and row["failures"] < MAX_ATTEMPTS:
                futures[row["stage"]] = self._schedule(run_id, row["stage"], self.handlers[row["stage"]])
        return futures

    def recover(self, handlers):
        if not isinstance(handlers, dict) or set(handlers) - STAGES or any(not callable(v) for v in handlers.values()):
            raise ValueError("Recovery handlers must map query/dossiers to workers")
        self.handlers.update(handlers)
        with self._db() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM job WHERE status IN ('queued','running','cancelling','pausing','paused') ORDER BY created")]
        scheduled = []
        for row in rows:
            key = (row["run_id"], row["stage"])
            with self.guard:
                future = self.futures.get(key)
                if future and not future.done():
                    continue
            if row["stage"] not in handlers:
                continue
            if row["status"] in {"running", "cancelling", "pausing"} and _owner_alive(row):
                continue
            with self._db(write=True) as db:
                control = self._control(db, row["run_id"])
                if control["cancel_requested"]:
                    db.execute("UPDATE job SET status='cancelled',finished=?,updated=? WHERE run_id=? AND stage=?",
                               (_now(), _now(), *key))
                    continue
                if control["pause_requested"] or row["status"] == "paused" and row.get("pause_reason") == "user":
                    db.execute("UPDATE job SET status='paused',pause_reason='user',updated=? WHERE run_id=? AND stage=?",
                               (_now(), *key))
                    continue
                interrupted = row["status"] in {"running", "cancelling", "pausing"}
                failures = row["failures"] + int(interrupted)
                if failures >= MAX_ATTEMPTS:
                    db.execute("UPDATE job SET status='failed',failures=?,error='Recovery attempt ceiling reached',finished=?,updated=? WHERE run_id=? AND stage=?",
                               (failures, _now(), _now(), *key))
                    self._event(db, *key, "recovery_exhausted", {"attempts": row["attempts"]})
                    continue
                db.execute("UPDATE job SET status='queued',failures=?,owner=NULL,owner_pid=NULL,owner_start=NULL,updated=? WHERE run_id=? AND stage=?",
                           (failures, _now(), *key))
                self._event(db, *key, "recovered", {"previous_status": row["status"], "attempts": row["attempts"]})
            scheduled.append({"run_id": key[0], "stage": key[1],
                              "future": self._schedule(*key, handlers[row["stage"]])})
        return scheduled

    def status(self, run_id):
        _run_id(run_id)
        with self._db() as db:
            control = self._control(db, run_id)
            rows = [dict(row) for row in db.execute("SELECT * FROM job WHERE run_id=? ORDER BY created,stage", (run_id,))]
            events = [dict(row) for row in db.execute("SELECT seq,stage,at,kind,payload FROM job_event WHERE run_id=? ORDER BY seq DESC LIMIT 100", (run_id,))]
            queues = [dict(row) for row in db.execute("SELECT lane,stage,status,COUNT(*) AS count FROM job GROUP BY lane,stage,status")]
        states = {row["status"] for row in rows}
        state = "unknown"
        for candidate in ("cancelling", "pausing", "running", "queued", "paused", "failed", "cancelled", "done"):
            if candidate in states:
                state = candidate
                break
        public = []
        for row in rows:
            value = {key: row[key] for key in ("run_id", "stage", "lane", "payload_hash", "status", "attempts",
                                               "created", "updated", "started", "finished", "error", "pause_reason", "failures")}
            value["progress"] = json.loads(row["progress"])
            public.append(value)
        return dict(schema="research-jobs/1", run_id=run_id, state=state,
                    cancel_requested=bool(control["cancel_requested"]), pause_requested=bool(control["pause_requested"]),
                    jobs=public, events=[dict(event, payload=json.loads(event["payload"])) for event in reversed(events)],
                    queues=queues, limits=LANES, max_attempts=MAX_ATTEMPTS)

    def shutdown(self, wait=True):
        # A normal server shutdown preserves resumable queued work.
        with self._db(write=True) as db:
            for key, future in list(self.futures.items()):
                if not future.running() and not future.done():
                    db.execute("UPDATE job SET status='paused',pause_reason='restart',updated=? WHERE run_id=? AND stage=? AND status='queued'",
                               (_now(), *key))
                    future.cancel()
        for pool in list(self.pools.values()):
            pool.shutdown(wait=wait, cancel_futures=True)


_INSTANCES = {}
_INSTANCE_GUARD = threading.Lock()


def _scheduler(run_id=None):
    current = _CURRENT.get()
    if current and (run_id is None or current["run_id"] == run_id):
        return current["scheduler"]
    path = str(store.DATA.resolve())
    with _INSTANCE_GUARD:
        if path not in _INSTANCES:
            _INSTANCES[path] = Scheduler(path)
        return _INSTANCES[path]


def submit(run_id, stage, payload, worker, lane="interactive", retry=False):
    return _scheduler(run_id).submit(run_id, stage, payload, worker, lane, retry)


def current_run_id():
    current = _CURRENT.get()
    return current["run_id"] if current else None


def current_lane(default="interactive"):
    current = _CURRENT.get()
    return current["lane"] if current else default


def cancelled(run_id=None):
    run_id = run_id or current_run_id()
    return False if run_id is None else _scheduler(run_id).cancelled(run_id)


def checkpoint(run_id=None):
    run_id = run_id or current_run_id()
    if run_id is not None:
        _scheduler(run_id).checkpoint(run_id)


def progress(run_id, stage, **fields):
    run_id = run_id or current_run_id()
    if run_id is None:
        return None
    return _scheduler(run_id).progress(run_id, stage, **fields)


def request_cancel(run_id):
    return _scheduler(run_id).request_cancel(run_id)


def pause(run_id):
    return _scheduler(run_id).pause(run_id)


def resume(run_id, handlers=None):
    return _scheduler(run_id).resume(run_id, handlers)


def status(run_id):
    return _scheduler(run_id).status(run_id)


def recover(handlers):
    return _scheduler().recover(handlers)


def get_pool(lane=None, kind="io"):
    return _scheduler().get_pool(lane or current_lane(), kind)
