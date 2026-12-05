import asyncio
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx
import regulators
import research


class NationalSourcePolicy(unittest.TestCase):
    def test_pmda_refresh_is_a_reference_only_operation(self):
        reports = [row for row in regulators.DOCS if row[1] == "PMDA"]
        self.assertEqual(len(reports), 2)
        with patch.object(regulators, "get") as network, patch.object(regulators, "db") as db:
            for row in reports:
                result = regulators.capture(row)
                self.assertFalse(result["captured"])
                self.assertFalse(result["changed"])
                self.assertEqual(result["url"], row[2])
                self.assertEqual(result["source_policy"]["status"], "automated_download_prohibited")
            network.assert_not_called()
            db.assert_not_called()

    def test_redirects_and_direct_requests_recheck_the_actual_target(self):
        fda = "https://www.accessdata.fda.gov/example.pdf"
        pmda = next(iter(regulators.ARCHIVED_PMDA_REVIEWS.values()))
        requests = []

        def responses(request):
            url = str(request.url)
            requests.append(url)
            if url == fda + "?redirect=1":
                return httpx.Response(302, headers={"location": pmda})
            return httpx.Response(200, content=b"%PDF-source")

        client = httpx.Client
        def mock_client(**kwargs):
            return client(transport=httpx.MockTransport(responses), **kwargs)

        with patch.object(research.httpx, "Client", mock_client):
            self.assertEqual(research.get(fda).content, b"%PDF-source")
            with self.assertRaises(PermissionError):
                research.get(fda, {"redirect": 1})
            for url in (pmda, "https://jrct.mhlw.go.jp/record", "https://www.chinadrugtrials.org.cn/index.html"):
                with self.subTest(url=url), self.assertRaises(PermissionError):
                    research.get(url)
        self.assertEqual(requests, [fda, fda + "?redirect=1"])
        self.assertIsNone(regulators.acquisition_policy("MHLW", "https://www.mhlw.go.jp/content/example.pdf"))
        self.assertIsNone(regulators.acquisition_policy("NMPA", "https://english.nmpa.gov.cn/"))
        self.assertEqual(regulators.acquisition_policy(None, "https://www.cde.org.cn/")["status"], "permission_unverified")

    def test_restricted_report_edition_and_new_observation_versions_preserve_metadata(self):
        curated = json.loads(Path(regulators.__file__).with_name("curated_sources.json").read_text())
        expected = {item["source_hash"]: item["url"] for rows in curated.values() for item in rows
                    if item["url"].startswith("https://www.pmda.go.jp/")}
        self.assertEqual(regulators.ARCHIVED_PMDA_REVIEWS, expected)
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute("CREATE TABLE observation(hash TEXT, url TEXT)")
        original = next(iter(expected.values()))
        rows = [("a"*64, original + "?lang=en"), ("b"*64, "https://www.accessdata.fda.gov/example.pdf")]
        connection.executemany("INSERT INTO observation VALUES(?,?)", rows)
        for sha,url in expected.items():
            self.assertEqual(regulators.raw_snapshot_restriction(connection, sha), url)
        self.assertEqual(regulators.raw_snapshot_restriction(connection, rows[0][0]), original)
        self.assertIsNone(regulators.raw_snapshot_restriction(connection, rows[1][0]))
        self.assertEqual(connection.execute("SELECT hash,url FROM observation").fetchall(), rows)

    def test_snapshot_download_gate_keeps_fda_and_returns_the_pmda_reference(self):
        import export_rights
        import server
        import store
        original = next(iter(regulators.ARCHIVED_PMDA_REVIEWS.values()))
        with tempfile.TemporaryDirectory() as temp, patch.object(store, "DATA", Path(temp)):
            store.init()
            export_rights.initialize()
            with store.db(True) as c:
                c.execute("INSERT INTO asset(id,name,payload) VALUES('qa','qa','{}')")
                for source,url in [("PMDA",original),("FDA","https://www.accessdata.fda.gov/qa.pdf")]:
                    body = b"%PDF-test-" + source.encode()
                    digest = store.sha(body)
                    c.execute("INSERT INTO snapshot VALUES(?,?,?)", (digest, body, "application/pdf"))
                    c.execute("INSERT INTO observation VALUES(?,?,?,?,?,?,?)",
                              (source, "qa", source, url, digest, store.now(), "{}"))
            def download(source):
                digest = store.sha(b"%PDF-test-" + source.encode())
                request = SimpleNamespace(method="GET", path_params={"path":"snapshot/" + digest})
                return asyncio.run(server.api(request))
            blocked = download("PMDA")
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(json.loads(blocked.body)["source_url"], original)
            self.assertNotIn(b"%PDF-", blocked.body)
            allowed = download("FDA")
            self.assertEqual((allowed.status_code, allowed.body), (200, b"%PDF-test-FDA"))
