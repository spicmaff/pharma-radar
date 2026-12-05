"""Offline tests of evaluation validity and isolation; synthetic examples only."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "coverage_benchmark", Path(__file__).parent / "checks" / "retrieval_coverage" / "benchmark.py")
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


class BenchmarkValidity(unittest.TestCase):
    def test_denominator_is_publications_not_identifiers(self):
        case = {"publications": [{"pmid": "1", "doi": "10.1/ONE"}, {"pmid": "2"}]}
        records = [{"pmid": "1"}, {"identifiers": {"doi": "10.1/one"}}, {"pmid": "1"}]
        result = bench.known_item_metrics(case, records)
        self.assertEqual((result["found"], result["denominator"], result["recall"]), (1, 2, .5))
        self.assertIsNone(result["precision"])

    def test_common_trial_identifier_is_not_publication_identity(self):
        case = {"publications": [{"pmid": "1"}, {"pmid": "2"}]}
        rows = [{"pmid": "1", "identifiers": {"nct": "NCT00000001"}},
                {"pmid": "2", "identifiers": {"nct": "NCT00000001"}}]
        self.assertEqual(bench.known_item_metrics(case, rows)["found"], 2)

    def test_concept_queries_cannot_receive_expected_registry_ids(self):
        for case in bench.controls():
            entry, skip = bench.legacy_entry(case, "concept")
            self.assertIsNone(skip)
            self.assertEqual(entry["ncts"], [])
            text = json.dumps(entry)
            for identifier in case["registry_ids"]:
                self.assertNotIn(identifier, text)

    def test_legacy_national_identifier_is_unsupported_not_negative_result(self):
        case = next(c for c in bench.controls() if c["id"] == "jp_ipsc_parkinson")
        entry, result = bench.legacy_entry(case, "identifiers")
        self.assertIsNone(entry)
        self.assertEqual(result["status"], "unsupported_identifier_namespace")

    def test_unknown_control_not_silently_removed(self):
        with self.assertRaises(ValueError):
            bench.controls(selected=["not-a-real-control"])

    def test_freeze_excludes_runtime_databases_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, target = root / "source", root / "snapshot"
            source.mkdir()
            (source / "source.py").write_text("value = 1\n")
            (source / "radar.sqlite3").write_bytes(b"synthetic_db")
            (source / "var").mkdir()
            (source / "var" / "private.json").write_text("{}")
            (source / "outside_link.py").symlink_to(source / "source.py")
            bench.freeze_source(source, target)
            self.assertTrue((target / "source.py").exists())
            self.assertFalse((target / "radar.sqlite3").exists())
            self.assertFalse((target / "var").exists())
            self.assertFalse((target / "outside_link.py").exists())
            with self.assertRaises(ValueError):
                bench.freeze_source(source, source / "nested")

    def test_guard_blocks_nonisolated_writes_sqlite_processes_and_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "allowed"
            output.mkdir()
            script = (
                "import importlib.util,pathlib,sys\n"
                f"s=importlib.util.spec_from_file_location('b',{str(Path(bench.__file__).resolve())!r})\n"
                "b=importlib.util.module_from_spec(s);s.loader.exec_module(b)\n"
                f"b.install_guard({str(output)!r},False)\n"
                f"pathlib.Path({str(output / 'allowed.txt')!r}).write_text('ok')\n"
                "blocked=0\n"
                "for event,args in ["
                f"('open',({str(root / 'outside.txt')!r},'w',577)),"
                f"('sqlite3.connect',({str(root / 'live.sqlite3')!r},)),"
                "('subprocess.Popen',('echo',[],None,None)),"
                "('urllib.Request',('https://eutils.ncbi.nlm.nih.gov/',None,{},'GET')),"
                "('socket.connect',(None,('127.0.0.1',1)))]:\n"
                " try: sys.audit(event,*args)\n"
                " except PermissionError: blocked+=1\n"
                "print(blocked)\n"
            )
            p = subprocess.run([sys.executable, "-B", "-c", script], text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), "5")
            self.assertFalse((root / "outside.txt").exists())
            self.assertTrue((output / "allowed.txt").is_file())


if __name__ == "__main__":
    unittest.main()
