"""Rehearse baseline -> candidate -> baseline on disposable Git and database copies.

No systemd command is issued. A controlled exception follows candidate health,
and finally restores the actual baseline source and starts it on the same data.
The existing release update failure-path test is run separately alongside this harness.
"""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError
import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import time

from release_v56_environment import FOLDERS, source_manifest

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "3fbea5708ae8479d9380c1bef1e36cc3"
IMMUTABLE = ("revision event run members study asset snapshot observation portfolio_version "
             "rk_run rk_branch rk_task rk_event rk_command science_receipt expert_request "
             "expert_event expert_receipt linked_portfolio_version screening_audit screening_judgment "
             "screening_assignment screening_verified ob_capture radar_work_notes ru_market_receipt dossier_export").split()


class InjectedAcceptanceFailure(RuntimeError):
    """The deliberate health-gate failure used to exercise restoration."""


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def command(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True, stderr=subprocess.STDOUT).strip()


def backup(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old, closing(sqlite3.connect(target)) as new:
        old.backup(new)
        require(new.execute("PRAGMA quick_check").fetchall() == [("ok",)], "Database backup failed.")


def source_version(commit):
    text = command("git", "-C", str(ROOT), "show", commit + ":decision_hub.py")
    match = re.search(r"^VERSION\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    require(match is not None, "Source revision has no decision_hub.VERSION.")
    return match.group(1)


def databases(data, factory):
    return dict(radar=data / "radar.sqlite3", export_policy=data / "export_policy.sqlite3",
                releases=factory / "releases.sqlite3")


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def sqlite_history(originals, current):
    """Compare every original row, allowing newly added rows/tables/columns."""
    report = {}
    for kind, path in current.items():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("ATTACH DATABASE ? AS old", (originals[kind].resolve().as_uri() + "?mode=ro&immutable=1",))
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            integrity = (db.execute("PRAGMA main.quick_check").fetchall() == [("ok",)] and
                         db.execute("PRAGMA old.quick_check").fetchall() == [("ok",)])
            old_tables = {r[0] for r in db.execute("SELECT name FROM old.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            new_tables = {r[0] for r in db.execute("SELECT name FROM main.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            wanted = set(IMMUTABLE) if kind == "radar" else old_tables
            rows = {}
            for name in sorted(wanted & old_tables):
                table = quote(name)
                prior = db.execute("SELECT COUNT(*) FROM old." + table).fetchone()[0]
                if name not in new_tables:
                    rows[name] = dict(before=prior, current=None, missing_or_changed=prior, missing_table=True)
                    continue
                old_columns = [r[1] for r in db.execute("PRAGMA old.table_info(" + table + ")")]
                new_columns = {r[1] for r in db.execute("PRAGMA main.table_info(" + table + ")")}
                absent = [x for x in old_columns if x not in new_columns]
                now = db.execute("SELECT COUNT(*) FROM main." + table).fetchone()[0]
                if absent:
                    rows[name] = dict(before=prior, current=now, missing_or_changed=prior, missing_columns=absent)
                    continue
                columns = ",".join(quote(x) for x in old_columns)
                lost = db.execute("SELECT COUNT(*) FROM (SELECT " + columns + " FROM old." + table +
                                  " EXCEPT SELECT " + columns + " FROM main." + table + ")").fetchone()[0]
                rows[name] = dict(before=prior, current=now, missing_or_changed=lost)
            report[kind] = dict(integrity=integrity, tables=rows,
                                absent_baseline_tables=sorted(wanted - old_tables),
                                preserved=integrity and all(not row.get("missing_table") and not row.get("missing_columns")
                                    and row["missing_or_changed"] == 0 and row["current"] >= row["before"] for row in rows.values()))
    return dict(databases=report, preserved=all(row["preserved"] for row in report.values()))


def probe(repo, data, factory, args, label, expected):
    env = {k: v for k, v in os.environ.items()
           if k in ("PATH", "HOME", "LANG", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES")}
    env.update(RADAR_DATA=str(data), RADAR_FACTORY=str(factory), RADAR_PLAN=str(args.plan.resolve()),
               RADAR_AUTO_RUN="0", RADAR_LOCAL_DIR=str(args.out / "no-model"),
               PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(args.out / "tmp"))
    listener = socket.socket(); listener.bind(("127.0.0.1", 0)); listener.listen(128)
    port = listener.getsockname()[1]; env["RADAR_PORT"] = str(port)
    url = "http://127.0.0.1:" + str(port)
    with (args.out / (label + ".log")).open("xb") as log:
        proc = subprocess.Popen([str(args.python), "-B", "-m", "uvicorn", "server:app",
                                 "--fd", str(listener.fileno()), "--log-level", "warning", "--no-access-log"],
                                cwd=repo, env=env, pass_fds=(listener.fileno(),),
                                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    listener.close()
    try:
        http = build_opener(ProxyHandler({}))
        for _ in range(160):
            require(proc.poll() is None, "Private rollback server exited.")
            try:
                token = (data / "operator.token").read_text().strip()
                req = Request(url + "/", headers={"Authorization": "Bearer " + token})
                with http.open(req, timeout=1) as response:
                    if response.status == 200:
                        break
            except (OSError, ValueError):
                pass
            time.sleep(.25)
        else:
            raise RuntimeError("Private rollback server failed to start.")
        def api(path, body=None):
            raw = None if body is None else json.dumps(body).encode()
            req = Request(url + "/api/" + path, data=raw,
                          headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "X-Radar-UI": "1"})
            try:
                with http.open(req, timeout=30) as reply:
                    return json.load(reply)
            except HTTPError as exc:
                detail = exc.read(4096).decode(errors="replace")
                raise RuntimeError("Private rollback API " + path + " returned HTTP " + str(exc.code) + ": " + detail) from exc
        state = api("state")
        ledger = api("science/decisions/status", {"id": ARCHIVE})
        report = api("science/decisions/export", {"id": ARCHIVE})
        require(ledger["done"] == ledger["total"] == report["count"] == 50, "Archived dossier set changed.")
        require(ledger.get("review_version") == expected, "Unexpected running source version.")
        recent = []
        for path in sorted((data / "decisions-v5").glob("*/status.json")):
            saved = json.loads(path.read_bytes())
            if saved.get("version") != "v5.6" or not saved.get("total"):
                continue
            ident = path.parent.name
            current = api("science/decisions/status", {"id": ident})
            rendered = api("science/decisions/export", {"id": ident})
            require(current["done"] == current["total"] == saved["total"] == rendered["count"],
                    "A newly created v5.6 archive cannot be opened after source switching.")
            require(current.get("review_version", current.get("version")) == expected, "A recent archive was served by the wrong source revision.")
            recent.append(dict(id=ident, version=current.get("version"), archived=current.get("archived"),
                               count=rendered["count"], export_sha256=hashlib.sha256(rendered["html"].encode()).hexdigest()))
        require(recent, "Use post-acceptance data containing at least one completed v5.6 dossier set.")
        return dict(label=label, commit=command("git", "-C", str(repo), "rev-parse", "HEAD"),
                    review_version=ledger.get("review_version"), archived=ledger.get("archived"),
                    assets=state["counts"]["assets"], dossier_count=report["count"],
                    export_sha256=hashlib.sha256(report["html"].encode()).hexdigest(),
                    private_server_pid=proc.pid, health_passed=True, recent_archives=recent)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--candidate", required=True)
    cli.add_argument("--baseline", required=True)
    cli.add_argument("--source-data", type=Path, required=True)
    cli.add_argument("--source-factory", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--python", type=Path, required=True)
    cli.add_argument("--plan", type=Path, required=True)
    args = cli.parse_args()
    args.out = args.out.resolve()
    require(all(re.fullmatch(r"[a-f0-9]{40}", x) for x in (args.baseline, args.candidate)), "Pass full commit SHA values.")
    require(args.baseline != args.candidate, "Baseline and candidate must differ.")
    require(not args.out.is_relative_to(ROOT), "Use an isolated result directory.")
    require(not args.out.is_relative_to(args.source_data.resolve()), "Use a separate data destination.")
    require(not args.out.is_relative_to(args.source_factory.resolve()), "Use a separate factory destination.")
    require(command("git", "-C", str(ROOT), "rev-parse", "HEAD") == args.candidate, "Candidate HEAD mismatch.")
    require(not command("git", "-C", str(ROOT), "status", "--porcelain"), "Candidate is dirty.")
    command("git", "-C", str(ROOT), "merge-base", "--is-ancestor", args.baseline, args.candidate)
    versions = {commit: source_version(commit) for commit in (args.baseline, args.candidate)}
    os.umask(0o077)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "tmp").mkdir()
    repo = args.out / "repository"
    command("git", "clone", "--shared", "--no-checkout", str(ROOT), str(repo))
    data, factory = args.out / "data", args.out / "factory"
    data.mkdir(); factory.mkdir()
    original = source_manifest(args.source_data)
    for name in FOLDERS:
        src = args.source_data / name
        if src.is_dir():
            shutil.copytree(src, data / name, ignore=shutil.ignore_patterns("*.tmp", "*.lock"))
    require(source_manifest(data) == original, "File archive copy mismatch.")
    current = databases(data, factory)
    live = databases(args.source_data, args.source_factory)
    originals = {kind: args.out / "sqlite-before" / path.name for kind, path in current.items()}
    for kind, path in current.items():
        backup(live[kind], path)
    with closing(sqlite3.connect(data / "radar.sqlite3")) as db:
        db.execute("UPDATE watch SET enabled=0"); db.commit()
    for kind, path in current.items():
        backup(path, originals[kind])
    receipt = dict(schema=1, candidate=args.candidate, baseline=args.baseline, versions=versions,
                   started=datetime.now(timezone.utc).isoformat(), systemd_used=False,
                   isolated=True, valid=False, phases=[], sqlite_history={})
    def save():
        (args.out / "receipt.json").write_text(json.dumps(receipt, indent=2))
    save()
    command("git", "-C", str(repo), "checkout", "--detach", args.baseline)
    try:
        before = probe(repo, data, factory, args, "before", versions[args.baseline])
    except BaseException as exc:
        receipt["baseline_read_failure"] = dict(type=type(exc).__name__, message=str(exc))
        receipt["completed"] = datetime.now(timezone.utc).isoformat()
        save()
        raise
    receipt["phases"].append(before)
    receipt["sqlite_history"]["before"] = sqlite_history(originals, current)
    save()
    restored = None
    try:
        command("git", "-C", str(repo), "checkout", "--detach", args.candidate)
        candidate = probe(repo, data, factory, args, "candidate", versions[args.candidate])
        receipt["phases"].append(candidate)
        receipt["sqlite_history"]["candidate"] = sqlite_history(originals, current)
        save()
        raise InjectedAcceptanceFailure("Controlled owner health-gate failure after candidate start.")
    except InjectedAcceptanceFailure as exc:
        receipt["injected_failure"] = dict(type=type(exc).__name__, message=str(exc), executed=True)
    except BaseException as exc:
        receipt["unexpected_failure"] = dict(type=type(exc).__name__, message=str(exc))
    finally:
        try:
            command("git", "-C", str(repo), "checkout", "--detach", args.baseline)
            restored = probe(repo, data, factory, args, "rollback", versions[args.baseline])
            receipt["phases"].append(restored)
            receipt["sqlite_history"]["rollback"] = sqlite_history(originals, current)
        except BaseException as exc:
            receipt["restoration_failure"] = dict(type=type(exc).__name__, message=str(exc))
        save()
    receipt["archive_files_preserved"] = len(original) if source_manifest(data) == original else None
    receipt["baseline_export_restored"] = bool(restored and before["export_sha256"] == restored["export_sha256"])
    receipt["recent_archives_restored"] = bool(restored and before["recent_archives"] == restored["recent_archives"])
    receipt["valid"] = (receipt.get("injected_failure", {}).get("executed") is True
                        and not receipt.get("unexpected_failure") and not receipt.get("restoration_failure")
                        and len(receipt["phases"]) == 3 and all(x["preserved"] for x in receipt["sqlite_history"].values())
                        and receipt["archive_files_preserved"] == len(original) and receipt["baseline_export_restored"]
                        and receipt["recent_archives_restored"]
                        and command("git", "-C", str(repo), "rev-parse", "HEAD") == args.baseline
                        and command("git", "-C", str(ROOT), "rev-parse", "HEAD") == args.candidate
                        and not command("git", "-C", str(ROOT), "status", "--porcelain"))
    receipt["completed"] = datetime.now(timezone.utc).isoformat()
    save()
    print(json.dumps({k: receipt[k] for k in ("candidate", "baseline", "valid", "archive_files_preserved", "baseline_export_restored")}), flush=True)
    require(receipt["valid"], "Actual-code rollback rehearsal failed. Read receipt.json.")


if __name__ == "__main__":
    main()
