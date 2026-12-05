"""CLI and access inventory checks use explicitly synthetic temporary exports."""
import contextlib
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from retrieval_coverage.__main__ import main
from retrieval_coverage.access import inventory


class RetrievalCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
    def tearDown(self):
        self.temp.cleanup()
    def call(self, args):
        with contextlib.redirect_stdout(io.StringIO()):
            return main(args)

    def test_inventory_lists_all_named_sources_without_io(self):
        value = inventory()
        names = {r["source"] for r in value["sources"]}
        self.assertTrue({"ctgov", "pubmed", "europe_pmc", "crossref", "openalex", "openfda",
                         "fda_cber", "ema", "ctis", "euctr", "who_ictrp", "jrct", "umin",
                         "pmda", "chictr", "cde", "nmpa", "grls"} <= names)
        self.assertIsNone(value["world_recall"])

    def test_restricted_source_is_unknown_not_empty(self):
        out = self.root / "restricted"
        with patch("retrieval_coverage.transport.HttpTransport.get", side_effect=AssertionError("network forbidden")):
            code = self.call(["search", "public concept", "--sources", "jrct", "--output", str(out),
                              "--cache", str(self.root / "cache")])
        self.assertEqual(code, 0)
        report = json.loads((out / "report.json").read_text())
        self.assertEqual(report["status"], "partial")
        lane = report["coverage"][0]
        self.assertIsNone(lane["found"])
        self.assertIsNone(lane["remaining"])
        self.assertEqual(lane["errors"][0]["category"], "restricted_terms")

    def test_official_export_cli_uses_explicit_field_map(self):
        source = self.root / "synthetic.csv"
        source.write_text("ID,Title,URL\n2024-510272-24-00,Synthetic test only,https://euclinicaltrials.eu/\n")
        mapping = self.root / "map.json"
        mapping.write_text(json.dumps({"source_id": "ID", "title": "Title", "url": "URL"}))
        out = self.root / "import"
        code = self.call(["import-export", "ctis", str(source), "Synthetic", "--origin-url",
                          "https://euclinicaltrials.eu/", "--captured-at", "2026-12-04T00:00:00Z",
                          "--mapping", str(mapping), "--output", str(out)])
        self.assertEqual(code, 0)
        report = json.loads((out / "report.json").read_text())
        self.assertEqual(report["counts"]["unique_records"], 1)
        self.assertEqual(report["records"][0]["metadata"]["coverage_scope"], "supplied_export_only")

    def test_inventory_observation_does_not_change_missing_world_total(self):
        report = {"coverage": [{"source": "ctgov", "id": "test", "pages": 2, "found": 300,
                                "processed": 200, "remaining": 100, "status": "page_budget"}]}
        value = inventory([report])
        source = next(r for r in value["sources"] if r["source"] == "ctgov")
        self.assertTrue(source["coverage_observed"])
        self.assertIsNone(value["world_recall"])
        self.assertEqual(source["query_observations"][0]["remaining"], 100)


if __name__ == "__main__":
    unittest.main()
