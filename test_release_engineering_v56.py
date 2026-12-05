"""Regression checks for the read-only v5.6 acceptance and preservation gate."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import sqlite3
import unittest

from checks.release_v56_environment import source_manifest
from checks.release_v56_gate import database_history, pending_files


class ReleasePreservation(unittest.TestCase):
    def test_completed_history_and_unknown_or_running_work_are_distinct(self):
        with TemporaryDirectory() as work:
            data = Path(work)
            payloads = {
                "questions/finished.json": {"state": "done"},
                "questions/running.json": {"state": "analysis"},
                "decisions-v5/old/status.json": {"state": "partial"},
                "decisions-v5/new/status.json": {"state": "unexpected"},
                "candidate-deepening-v1/run/key/hash/session.json": {"state": "running"},
            }
            for name, value in payloads.items():
                target = data / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(value))
            before = {name: (data / name).read_bytes() for name in payloads}
            active = pending_files(data)
            self.assertEqual({row["state"] for row in active}, {"analysis", "unexpected", "running"})
            self.assertEqual(before, {name: (data / name).read_bytes() for name in payloads})
            (data / "questions/running.json").write_text("truncated")
            self.assertIn("unreadable", {row["state"] for row in pending_files(data)})

    def test_deleted_or_rewritten_database_history_is_detected_read_only(self):
        with TemporaryDirectory() as work:
            baseline, current = [Path(work) / name for name in ("before.sqlite3", "current.sqlite3")]
            for path in (baseline, current):
                with closing(sqlite3.connect(path)) as db:
                    db.execute("CREATE TABLE history(id INTEGER PRIMARY KEY, payload TEXT)")
                    db.executemany("INSERT INTO history VALUES(?, ?)", [(1, "original"), (2, "kept")])
                    db.commit()
            original_hash = hashlib.sha256(baseline.read_bytes()).hexdigest()
            with closing(sqlite3.connect(current)) as db:
                db.execute("UPDATE history SET payload='modified' WHERE id=1")
                db.execute("INSERT INTO history VALUES(3, 'new')")
                db.commit()
            current_hash = hashlib.sha256(current.read_bytes()).hexdigest()
            result = database_history(current, baseline)
            self.assertEqual(result["history"], {"before": 2, "current": 3, "missing_or_changed": 1})
            self.assertEqual(hashlib.sha256(baseline.read_bytes()).hexdigest(), original_hash)
            self.assertEqual(hashlib.sha256(current.read_bytes()).hexdigest(), current_hash)

    def test_new_history_is_retained_and_is_not_reported_as_loss(self):
        with TemporaryDirectory() as work:
            baseline, current = [Path(work) / name for name in ("before.sqlite3", "current.sqlite3")]
            for path, rows in ((baseline, [(1,)]), (current, [(1,), (2,)])):
                with closing(sqlite3.connect(path)) as db:
                    db.execute("CREATE TABLE history(id INTEGER PRIMARY KEY)")
                    db.executemany("INSERT INTO history VALUES(?)", rows)
                    db.commit()
            result = database_history(current, baseline)
            self.assertEqual(result["history"]["missing_or_changed"], 0)
            self.assertEqual(result["history"]["current"], 2)

    def test_archive_manifest_omits_credentials_and_transient_locks(self):
        with TemporaryDirectory() as work:
            data = Path(work)
            (data / "questions").mkdir()
            (data / "questions/finished.json").write_text('{"state":"done"}')
            (data / "questions/unfinished.tmp").write_text("transient")
            (data / "operator.token").write_text("synthetic-secret")
            manifest = source_manifest(data)
            self.assertEqual(set(manifest), {"questions/finished.json"})
            self.assertEqual(manifest["questions/finished.json"], hashlib.sha256(b'{"state":"done"}').hexdigest())


if __name__ == "__main__":
    unittest.main()
