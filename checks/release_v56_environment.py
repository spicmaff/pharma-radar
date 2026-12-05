"""Create an isolated v5.6 acceptance server; never promote code or stop services.

The source is read only. SQLite uses its online backup API. File archives are
copied and verified before the server starts. No credentials are copied.
"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, Request
import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("questions", "question-replays", "relay15", "decisions-v5", "source-index", "candidate-deepening-v1")


def digest(path):
    with path.open("rb") as stream:
        import hashlib
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_manifest(data):
    return {str(p.relative_to(data)): digest(p)
            for name in FOLDERS if (data / name).is_dir()
            for p in sorted((data / name).rglob("*")) if p.is_file()
            and p.suffix not in (".tmp", ".lock")}


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def launch(args):
    os.umask(0o077)
    source = args.source_data.resolve()
    target = args.out.resolve()
    factory_source = args.source_factory.resolve()
    if target == ROOT or target.is_relative_to(ROOT) or target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError("Acceptance output must be outside source code and source data.")
    if source == factory_source or target.is_relative_to(factory_source):
        raise ValueError("Factory source and destination must be separate.")
    if not (source / "radar.sqlite3").is_file() or not (factory_source / "releases.sqlite3").is_file():
        raise ValueError("Explicit source database files are required.")
    target.mkdir(parents=True, exist_ok=False)
    data, factory = target / "data", target / "factory"
    data.mkdir(); factory.mkdir(); (target / "tmp").mkdir()
    before = source_manifest(source)
    for name in FOLDERS:
        if (source / name).is_dir():
            shutil.copytree(source / name, data / name,
                            ignore=shutil.ignore_patterns("*.tmp", "*.lock"))
    if source_manifest(data) != before or source_manifest(source) != before:
        raise RuntimeError("Archive changed during copying; use a quiescent snapshot.")
    for src, dst in ((source / "radar.sqlite3", data / "radar.sqlite3"),
                     (source / "export_policy.sqlite3", data / "export_policy.sqlite3"),
                     (factory_source / "releases.sqlite3", factory / "releases.sqlite3")):
        with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as old, closing(sqlite3.connect(dst)) as new:
            old.backup(new)
            if new.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("Invalid private SQLite backup: " + dst.name)
    with closing(sqlite3.connect(data / "radar.sqlite3")) as db:
        db.execute("UPDATE watch SET enabled=0")
        db.commit()
        catalog = {t: db.execute("SELECT COUNT(*) FROM " + t).fetchone()[0]
                   for t in ("asset", "study", "observation")}
    for path in (data / "questions").glob("*.json"):
        row = json.loads(path.read_bytes())
        if row.get("state") not in {"done", "partial", "error", "failed", "cancelled"}:
            raise RuntimeError("Source has an unfinished question: " + path.stem)
    (target / "archive-manifest.json").write_text(json.dumps(before, indent=2))
    env = {k: v for k, v in os.environ.items()
           if k in ("PATH", "HOME", "LANG", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES")}
    env.update(RADAR_DATA=str(data), RADAR_FACTORY=str(factory), RADAR_AUTO_RUN="0",
               PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(target / "tmp"),
               RADAR_PLAN=str(args.plan.resolve()),
               RADAR_LOCAL_DIR=str(args.local_model.resolve() if args.local_model else target / "no-model"))
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0)); listener.listen(128)
    port = listener.getsockname()[1]
    env["RADAR_PORT"] = str(port)
    with (target / "server.log").open("xb") as log:
        proc = subprocess.Popen([str(args.python), "-B", "-m", "uvicorn", "server:app",
                                 "--fd", str(listener.fileno()), "--log-level", "warning",
                                 "--no-access-log"], cwd=ROOT, env=env,
                                pass_fds=(listener.fileno(),), start_new_session=True,
                                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    listener.close()
    info = dict(schema=1, at=datetime.now(timezone.utc).isoformat(),
                url="http://127.0.0.1:" + str(port), port=port, pid=proc.pid,
                data=str(data), factory=str(factory), source_data=str(source),
                code=str(ROOT), sha=git("rev-parse", "HEAD"),
                stage_dirty=bool(git("status", "--porcelain")),
                catalog=catalog, archive_files=len(before),
                model_enabled=args.local_model is not None, deploy_authorized=False)
    (target / "server.json").write_text(json.dumps(info, indent=2))
    client = build_opener(ProxyHandler({}))
    try:
        for _ in range(160):
            if proc.poll() is not None:
                raise RuntimeError("Private server exited; see " + str(target / "server.log"))
            try:
                token = (data / "operator.token").read_text().strip()
                req = Request(info["url"] + "/", headers={"Authorization": "Bearer " + token})
                with client.open(req, timeout=1) as response:
                    if response.status == 200:
                        print(json.dumps({k: info[k] for k in ("url", "pid", "sha", "stage_dirty", "catalog", "archive_files")}), flush=True)
                        return
            except (OSError, ValueError):
                pass
            time.sleep(.25)
        raise RuntimeError("Private server failed to become ready.")
    except BaseException:
        proc.terminate()
        proc.wait(timeout=10)
        raise


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source-data", type=Path, required=True)
    cli.add_argument("--source-factory", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--python", type=Path, required=True)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--local-model", type=Path)
    launch(cli.parse_args())


if __name__ == "__main__":
    main()
