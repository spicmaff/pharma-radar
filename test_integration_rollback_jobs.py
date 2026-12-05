"""Terminal rollback gate against the actual durable Scheduler; no fake job table."""
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

import research_jobs as jobs

spec=importlib.util.spec_from_file_location('rollback_queue_gate',Path(__file__).parent/'checks/qualify_integration_rollback.py')
gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)


class RollbackTerminalQueues(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='rollback-jobs-')
        self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name)
        self.scheduler=jobs.Scheduler(self.data)
        self.addCleanup(self.scheduler.shutdown)
    def inventory(self):
        return gate.completed_inventory(self.data,require_cards=False)
    def worker(self):
        entered=threading.Event();release=threading.Event()
        self.addCleanup(release.set)
        def run(payload):
            entered.set()
            if not release.wait(15):raise RuntimeError('Test worker was not released')
            jobs.checkpoint()
            return dict(saved=True)
        return run,entered,release
    def test_actual_running_paused_done_cancelled_failed_contracts(self):
        worker,entered,release=self.worker()
        first=self.scheduler.submit('paused-case','query',{},worker)
        self.assertTrue(entered.wait(10))
        self.assertEqual(self.scheduler.status('paused-case')['state'],'running')
        with self.assertRaisesRegex(RuntimeError,'not terminal'):self.inventory()
        self.scheduler.pause('paused-case');release.set()
        with self.assertRaises(jobs.Paused):first.result(10)
        self.assertEqual(self.scheduler.status('paused-case')['state'],'paused')
        with self.assertRaisesRegex(RuntimeError,'not terminal'):self.inventory()
        self.scheduler.resume('paused-case')['query'].result(10)
        self.assertEqual(self.scheduler.status('paused-case')['state'],'done')
        self.inventory()
        worker,entered,release=self.worker()
        cancelled=self.scheduler.submit('cancelled-case','query',{},worker)
        self.assertTrue(entered.wait(10));self.scheduler.request_cancel('cancelled-case');release.set()
        with self.assertRaises(jobs.Cancelled):cancelled.result(10)
        self.assertEqual(self.scheduler.status('cancelled-case')['state'],'cancelled')
        self.inventory()
        def fail(payload):raise ValueError('Expected test failure')
        failed=self.scheduler.submit('failed-case','query',{},fail)
        with self.assertRaises(ValueError):failed.result(10)
        self.assertEqual(self.scheduler.status('failed-case')['state'],'failed')
        self.inventory()
    def test_legacy_and_current_tables_are_both_checked_including_pending_and_null(self):
        self.scheduler.submit('done-current','query',{},lambda payload:{}).result(10)
        with sqlite3.connect(self.scheduler.path) as db:
            db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY,status TEXT)')
            db.execute("INSERT INTO jobs VALUES('legacy','done')")
        for status in ('pending','paused','running','queued',None):
            with self.subTest(nonterminal=status):
                with sqlite3.connect(self.scheduler.path) as db:db.execute('UPDATE jobs SET status=?',(status,))
                with self.assertRaisesRegex(RuntimeError,'not terminal.*jobs'):self.inventory()
        for status in ('done','cancelled','failed'):
            with self.subTest(terminal=status):
                with sqlite3.connect(self.scheduler.path) as db:db.execute('UPDATE jobs SET status=?',(status,))
                self.inventory()
        worker,entered,release=self.worker()
        current=self.scheduler.submit('active-current','dossiers',{},worker)
        self.assertTrue(entered.wait(10))
        with self.assertRaisesRegex(RuntimeError,'not terminal.*job'):self.inventory()
        release.set();current.result(10);self.inventory()
    def test_unknown_database_schema_is_not_silently_called_terminal(self):
        self.scheduler.shutdown()
        with sqlite3.connect(self.scheduler.path) as db:
            db.execute('DROP TABLE job')
        with self.assertRaisesRegex(RuntimeError,'Unknown private job database schema'):self.inventory()


if __name__=='__main__':unittest.main()
