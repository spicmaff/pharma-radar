"""The curated clinical API only exposes results grounded in the dated local PDF."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import clinical_space
import evidence_chain as chain
import science_api
import store


class CuratedClinicalWithdrawal(unittest.TestCase):
    aid = "capivasertib"
    url = clinical_space.CAP
    raw = b"%PDF-1.7\nSynthetic API qualification fixture\n%%EOF"
    opts = {"cohort": {"total": 6, "tested": 3, "positive": 2, "perfect_test": True},
            "comparison": {"method": "direct"}}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_path = patch.object(store, "DATA", Path(temp.name))
        db_path.start()
        self.addCleanup(db_path.stop)
        # Exercise the same URL/SHA contract without distributing a regulator's PDF.
        self.pins = {self.aid: [{"url": self.url, "source_hash": store.sha(self.raw)}]}
        fixture_pins = patch.object(science_api, "curated_source_manifest", return_value=self.pins)
        fixture_pins.start()
        self.addCleanup(fixture_pins.stop)
        store.init()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES(?,?,?)", (self.aid, "Capivasertib", "{}"))

    def capture(self, raw, url=None):
        with store.db(True) as c:
            return store.snapshot(c, self.aid, "FDA", url or self.url, raw, "application/pdf", {})[0]

    def view(self, **params):
        return science_api.dispatch("clinical", dict(asset_id=self.aid, **self.opts, **params))

    def assert_withheld(self, row):
        self.assertEqual(row["status"], "source_unavailable")
        for key in ("study_id", "regulatory_action_date"):
            self.assertIsNone(row[key])
        for key in ("observations", "bindings", "provenance", "archived_sources"):
            self.assertEqual(row[key], [])
        self.assertEqual(row["scope"], {})
        self.assertEqual(row["graph"], {"nodes": [], "edges": []})
        self.assertNotIn("user_cohort", row)
        self.assertNotIn("comparison", row)

    def test_no_state_schema_and_withdrawal_then_immutable_as_of(self):
        source = self.capture(self.raw)
        self.assert_withheld(self.view())
        with store.db(True) as c:
            self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='knowledge_source_state'").fetchone())
            chain.init(c)
        cutoff = store.now()
        original = self.view(as_of=cutoff)
        self.assertEqual(original["status"], "documented")
        self.assertEqual([r["id"] for r in original["archived_sources"]], [source])
        self.assertTrue(original["observations"] and original["provenance"] and original["regulatory_action_date"])
        self.assertTrue(original["user_cohort"] and original["comparison"])
        with store.db(True) as c:
            chain.invalidate(c, "s:" + source, "fixture withdrawal", root_state="withdrawn")
        self.assert_withheld(self.view())
        self.assertEqual(self.view(as_of=cutoff), original)

    def test_latest_version_and_reobservation_control_dated_availability(self):
        with store.db(True) as c:
            chain.init(c)
        good = self.capture(self.raw)
        before = store.now()
        self.capture(self.raw + b"\nnew revision")
        unpinned = store.now()
        self.assert_withheld(self.view())
        self.assertEqual(self.capture(self.raw), good)
        self.assertEqual(self.view()["status"], "documented")
        self.assert_withheld(self.view(as_of=unpinned))
        self.assertEqual(self.view(as_of=before)["archived_sources"][0]["id"], good)

    def test_corrupted_bytes_or_another_pinned_url_do_not_unlock_the_profile(self):
        with store.db(True) as c:
            chain.init(c)
        other_url = "https://www.accessdata.fda.gov/drugsatfda_docs/label/other.pdf"
        self.pins[self.aid].append({"url": other_url, "source_hash": store.sha(self.raw)})
        self.capture(self.raw, other_url)
        self.assert_withheld(self.view())
        self.capture(self.raw)
        with store.db(True) as c:
            c.execute("UPDATE snapshot SET body=? WHERE hash=?", (b"damaged", store.sha(self.raw)))
        self.assert_withheld(self.view())


if __name__ == "__main__":
    unittest.main()
