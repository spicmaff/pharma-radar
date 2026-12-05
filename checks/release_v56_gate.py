"""Read-only publication readiness gate. This program never publishes anything."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import re
import sqlite3
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("pharma-radar-pilot.service", "pharma-radar-pilot-mcp.service",
            "pharma-radar-pilot-science-mcp.service", "pharma-radar-pilot-factory.service")
IMMUTABLE = ("revision event run members study asset snapshot observation portfolio_version "
             "rk_run rk_branch rk_task rk_event rk_command science_receipt expert_request "
             "expert_event expert_receipt linked_portfolio_version screening_audit screening_judgment "
             "screening_assignment screening_verified ob_capture radar_work_notes ru_market_receipt dossier_export").split()


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def database_history(current, previous, tables=None):
    result = {}
    with closing(sqlite3.connect(current.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("ATTACH DATABASE ? AS old", (previous.resolve().as_uri() + "?mode=ro&immutable=1",))
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        require(db.execute("PRAGMA main.quick_check").fetchall() == [("ok",)], "Current SQLite integrity failed.")
        require(db.execute("PRAGMA old.quick_check").fetchall() == [("ok",)], "Snapshot SQLite integrity failed.")
        names = {r[0] for r in db.execute("SELECT name FROM old.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        for name in sorted(names if tables is None else names.intersection(tables)):
            require(name.isidentifier(), "Unsafe table identifier.")
            before = db.execute('SELECT COUNT(*) FROM old."' + name + '"').fetchone()[0]
            now = db.execute('SELECT COUNT(*) FROM main."' + name + '"').fetchone()[0]
            missing = db.execute('SELECT COUNT(*) FROM (SELECT * FROM old."' + name +
                                 '" EXCEPT SELECT * FROM main."' + name + '")').fetchone()[0]
            result[name] = dict(before=before, current=now, missing_or_changed=missing)
    return result


def pending_files(data):
    terminal = {
        "questions/*.json": {"done", "partial", "error", "failed", "cancelled"},
        "decisions-v5/*/status.json": {"done", "partial", "error"},
        "candidate-deepening-v1/*/*/*/session.json": {"idle", "done", "exhausted", "partial", "error"},
    }
    pending = []
    for pattern, allowed in terminal.items():
        for path in data.glob(pattern):
            try:
                state = read(path).get("state")
            except (OSError, ValueError):
                state = "unreadable"
            if state not in allowed:
                pending.append({"path": str(path.relative_to(data)), "state": state})
    return pending


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--candidate", required=True)
    cli.add_argument("--baseline", required=True)
    cli.add_argument("--production", type=Path, required=True)
    cli.add_argument("--snapshot", type=Path, required=True)
    cli.add_argument("--suite", type=Path, required=True)
    cli.add_argument("--browser", type=Path, required=True)
    cli.add_argument("--live", type=Path, required=True)
    cli.add_argument("--rollback", type=Path, required=True)
    cli.add_argument("--preview", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    require(bool(re.fullmatch("[0-9a-f]{40}", args.candidate)), "Use a complete candidate SHA.")
    require(git(ROOT, "rev-parse", "HEAD") == args.candidate and not git(ROOT, "status", "--porcelain"),
            "Candidate is unsealed or has changed.")
    production = args.production.resolve()
    require(production != ROOT and not ROOT.is_relative_to(production), "Use distinct production and candidate trees.")
    require(git(production, "rev-parse", "HEAD") == args.baseline and not git(production, "status", "--porcelain"),
            "Production baseline changed; rebase and requalify separately.")
    git(ROOT, "merge-base", "--is-ancestor", args.baseline, args.candidate)
    receipts = {}
    for kind in ("suite", "browser", "live", "rollback"):
        path = getattr(args, kind)
        receipt = read(path)
        require(receipt.get("valid") is True and receipt.get("candidate") == args.candidate,
                kind + " has not qualified this exact candidate.")
        if kind == "rollback":
            require(receipt.get("baseline") == args.baseline, "Rollback used a different baseline.")
        receipts[kind] = dict(path=str(path.resolve()), sha256=digest(path))
    old = read(args.snapshot / "history-files.json")
    snapshot = read(args.snapshot / "manifest.json")
    require(snapshot.get("baseline") == args.baseline, "Wrong preservation snapshot.")
    corrupt = [name for name, expected in snapshot["sha256"].items()
               if digest(args.snapshot / name) != expected]
    current_data = production / "var"
    changed = [name for name, expected in old["files"].items()
               if not (current_data / name).is_file() or digest(current_data / name) != expected]
    databases = {
        "radar": database_history(current_data / "radar.sqlite3", args.snapshot / "radar.sqlite3", IMMUTABLE),
        "export_policy": database_history(current_data / "export_policy.sqlite3", args.snapshot / "export_policy.sqlite3"),
        "releases": database_history(production / "factory_state/releases.sqlite3", args.snapshot / "releases.sqlite3"),
    }
    missing = {kind + "." + name: row["missing_or_changed"]
               for kind, tables in databases.items() for name, row in tables.items() if row["missing_or_changed"]}
    services = {unit: subprocess.run(["systemctl", "--user", "show", unit, "-p", "ActiveState", "-p", "SubState", "-p", "MainPID"],
                                    text=True, capture_output=True, check=True).stdout.strip() for unit in SERVICES}
    running = all("ActiveState=active" in text and "SubState=running" in text for text in services.values())
    preview = read(args.preview)
    require(preview["sha"] == args.candidate and not preview["stage_dirty"], "Preview did not start from the exact clean commit.")
    preview_data = Path(preview["data"])
    require(preview_data.resolve() != current_data.resolve(), "Acceptance used production data.")
    private_databases = {
        "radar": database_history(preview_data / "radar.sqlite3", args.snapshot / "radar.sqlite3", IMMUTABLE),
        "export_policy": database_history(preview_data / "export_policy.sqlite3", args.snapshot / "export_policy.sqlite3"),
        "releases": database_history(Path(preview["factory"]) / "releases.sqlite3", args.snapshot / "releases.sqlite3"),
    }
    private_missing = {kind + "." + name: row["missing_or_changed"]
                       for kind, tables in private_databases.items() for name, row in tables.items() if row["missing_or_changed"]}
    copied = read(args.preview.parent / "archive-manifest.json")
    altered_private = [name for name, expected in copied.items()
                       if not (preview_data / name).is_file() or digest(preview_data / name) != expected]
    # Check ongoing file-backed tasks locally; do not ask a live service to advance work.
    sys_path = ROOT / "cycle_results/audit_tools"
    import sys
    sys.path.insert(0, str(sys_path))
    import update_release
    queues = {}
    for label, dbpaths in {
        "production": {"radar": current_data / "radar.sqlite3", "export_policy": current_data / "export_policy.sqlite3", "releases": production / "factory_state/releases.sqlite3"},
        "staging": {"radar": preview_data / "radar.sqlite3", "export_policy": preview_data / "export_policy.sqlite3", "releases": Path(preview["factory"]) / "releases.sqlite3"},
    }.items():
        from contextlib import ExitStack
        with ExitStack() as stack:
            connections = {key: stack.enter_context(closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))) for key, path in dbpaths.items()}
            for db in connections.values():
                db.execute("PRAGMA query_only=ON"); db.execute("BEGIN")
            queues[label] = update_release.blockers(connections)
    record = dict(schema=1, candidate=args.candidate, baseline=args.baseline,
                  at=datetime.now(timezone.utc).isoformat(), valid=not any((corrupt, changed, missing, altered_private, private_missing)) and running,
                  deployment="not_performed", owner_approval_required=True,
                  qualification_receipts=receipts, archived_files=len(old["files"]),
                  changed_production_archives=changed, corrupt_snapshot=corrupt,
                  copied_archives=len(copied), changed_private_archives=altered_private,
                  database_tables=databases, missing_database_rows=missing, private_database_tables=private_databases,
                  missing_private_database_rows=private_missing, services=services, queue_counts=queues)
    record["active_file_jobs"] = {label: pending_files(data) for label, data in
                                   (("production", current_data), ("staging", preview_data))}
    record["publication_ready_now"] = (record["valid"] and
                                       not any(v for q in queues.values() for v in q.values()) and
                                       not any(record["active_file_jobs"].values()))
    destination = args.out.resolve()
    require(not destination.is_relative_to(production) and not destination.is_relative_to(ROOT) and
            not destination.is_relative_to(preview_data), "Receipt must be outside code and runtime data.")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: record[k] for k in ("candidate", "valid", "publication_ready_now", "archived_files", "copied_archives", "missing_database_rows", "deployment")}))
    require(record["valid"], "Release readiness or preservation failed.")


if __name__ == "__main__":
    main()
