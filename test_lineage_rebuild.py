"""Withdrawal and historical replay with the release SQLite store and calculation engine."""
from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import economics_ext
import evidence_chain as chain
import lineage_rebuild as lineage
import store


class LineageWithdrawal(unittest.TestCase):
    study = "NCT01234567"
    url = "https://clinicaltrials.gov/study/" + study

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        data = patch.object(store, "DATA", Path(temp.name))
        data.start()
        self.addCleanup(data.stop)
        store.init()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES('trial','Trial','{}')")
            chain.init(c)
        self.raw = self.registry_bytes("RECRUITING")
        self.primary = self.capture(self.url, self.raw, "ClinicalTrials.gov")
        with store.db() as c:
            self.atom, = chain.trusted_facts(chain.load_sources(c, "trial", store.now())[0])

    def registry_bytes(self, status):
        return store.dump({"protocolSection": {
            "identificationModule": {"nctId": self.study},
            "statusModule": {"overallStatus": status, "lastUpdatePostDateStruct": {"date": "2020-01-02"}},
        }}).encode()

    def capture(self, url, raw, source="fixture"):
        with store.db(True) as c:
            return store.snapshot(c, "trial", source, url, raw, "application/json", {})[0]

    def link(self, source, relation="support"):
        return dict(observation_id=source, relation=relation, quote=self.atom["quote"], locator=self.atom["locator"])

    def propose(self, key, *links):
        payload = dict(self.atom, status="accepted", scope=self.atom["fact"]["scope"], links=list(links))
        return chain.propose_claim("trial", key, payload, store.uid())

    def decision(self, **parents):
        calc = chain.save_calculation(dict(asset_id="trial", request_id=store.uid(), **parents),
                                      economics_ext.economic_case)["id"]
        decision = chain.save_decision(dict(asset_id="trial", request_id=store.uid(), calculation_id=calc,
                                            route="review", reason="fixture", risk="fixture", missing="fixture",
                                            next_step="review", revisit="next version"))["id"]
        return calc, decision

    def impact(self, *withdraw, **params):
        data = dict(asset_id="trial", **params)
        if withdraw:
            data.update(intervention="withdraw", withdraw_ids=list(withdraw))
        path = str(store.DATA / "radar.sqlite3")
        with closing(sqlite3.connect("file:" + path + "?mode=ro", uri=True)) as c:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA query_only=ON")
            before = list(c.iterdump())
            result = lineage.inspect(c, data)
            self.assertEqual(before, list(c.iterdump()))
            self.assertFalse(c.in_transaction)
            return result

    def withdraw(self, source):
        with store.db(True) as c:
            return chain.invalidate(c, "s:" + source, "source_withdrawn", root_state="withdrawn")

    def states(self, *ids, at=None):
        with store.db() as c:
            return [chain.state_of(c, nid, at) for nid in ids]

    def test_unverified_support_and_refute_are_inert_for_rebuild_and_supersession(self):
        citation = self.capture("https://example.invalid/context", b'{"note":"context"}')
        claim = self.propose("mixed", self.link(self.primary), self.link(citation),
                             self.link(citation, "refute"))
        self.assertEqual(claim["status"], "accepted")
        cid = claim["id"]
        calc, decision = self.decision(claim_ids=[cid])
        before = store.now()
        result = self.impact("s:" + citation, as_of=before)
        self.assertTrue(result["comparison"]["matching_states"])
        self.assertEqual(result["counterfactual"]["reachable"], ["s:" + citation])
        self.assertEqual(result["counterfactual"]["decisions"], [])
        self.assertEqual([r["id"] for r in result["counterfactual"]["affected"]], ["s:" + citation])
        self.capture("https://example.invalid/context", b'{"note":"revised"}')
        self.assertEqual(self.states(cid, calc, decision), ["accepted","conditional","conditional"])
        self.assertEqual(self.impact("s:" + citation, as_of=before), result)

    def test_withdrawn_snapshot_cannot_be_readmitted_by_capture_proposal_or_graph(self):
        before = store.now()
        self.withdraw(self.primary)
        self.assertEqual(self.propose("after", self.link(self.primary))["status"], "insufficient")
        self.assertFalse(any(n["type"] == "ClaimVersion" and n["status"] == "accepted"
                             for n in chain.graph("trial")["nodes"]))
        changed = self.capture(self.url, self.registry_bytes("COMPLETED"), "ClinicalTrials.gov")
        self.assertEqual(self.capture(self.url, self.raw, "ClinicalTrials.gov"), self.primary)
        self.assertEqual(self.propose("same-bytes", self.link(self.primary))["status"], "insufficient")
        with store.db() as c:
            self.assertEqual(chain.source_status(c, self.primary, before), "archived")
            self.assertEqual(chain.source_status(c, self.primary, store.now()), "withdrawn")
            self.assertEqual(chain.source_status(c, changed, store.now()), "superseded")
        self.assertEqual(self.withdraw(self.primary), [])
        self.assertFalse(any(n["type"] == "ClaimVersion" and n["status"] == "accepted"
                             for n in chain.graph("trial")["nodes"]))

    def test_independent_alternative_shared_leaf_and_unrelated_decision(self):
        # A second, independently pinned fixture attests the same cell; the first uses the registry validator.
        raw = b'{"verified_cell":"RECRUITING"}'
        url = "https://example.invalid/independent-record"
        other = self.capture(url, raw)
        original = chain.trusted_facts

        def fixture_adapter(row):
            if row["url"] == url and row["body"] == raw and row["hash"] == store.sha(raw):
                return [self.atom]
            return original(row)

        with patch.object(chain, "trusted_facts", side_effect=fixture_adapter):
            claim = self.propose("two-witnesses", self.link(self.primary), self.link(other))
            self.assertEqual(claim["status"], "accepted")
            cid = claim["id"]
            branches = []
            for value in (12, 24):
                bind = chain.bind(dict(asset_id="trial", request_id=store.uid(), key=str(value), claim_id=cid,
                                       target="price", unit="RUB/pack", value=value, kind="assumption",
                                       reason="illustrative context"))["id"]
                branches.extend([bind, *self.decision(binding_ids=[bind])])
            _, independent = self.decision()
            cutoff = store.now()
            primary_id, other_id = "s:" + self.primary, "s:" + other
            single = self.impact(primary_id, as_of=cutoff)
            self.assertTrue(single["comparison"]["matching_states"])
            self.assertEqual(single["counterfactual"]["retained_alternatives"], [dict(id=cid, remaining=[other_id])])
            self.assertEqual(single["counterfactual"]["decisions"], [])
            joint = self.impact(primary_id, other_id, as_of=cutoff)
            self.assertTrue(joint["comparison"]["matching_states"])
            self.assertLess(joint["comparison"]["targeted_evaluations"], joint["comparison"]["full_evaluations"])
            self.assertEqual({r["id"] for r in joint["counterfactual"]["decisions"]}, set(branches[2::3]))
            self.withdraw(self.primary)
            self.assertEqual(self.states(cid, *branches), ["accepted"] + ["conditional"] * 6)
            self.withdraw(other)
            self.assertEqual(self.states(cid, *branches, independent), ["stale"] * 7 + ["conditional"])
            self.assertEqual(self.impact(primary_id, other_id, as_of=cutoff), joint)

    def test_missing_legacy_manifest_requires_full_review(self):
        with store.db(True) as c:
            calc = chain.node(c, "trial", "Calculation", "legacy", "Legacy scenario", {}, "conditional")
            c.execute("UPDATE knowledge_node SET body='{}' WHERE id=?", (calc,))
        result = self.impact(calc)
        self.assertEqual(result["comparison"]["status"], "full_recheck_required")
        self.assertIsNone(result["comparison"]["matching_states"])
        self.assertIn(dict(node=calc, code="missing_trusted_dependency_declaration"),
                      result["comparison"]["full_recheck_reasons"])

    def test_duplicate_bytes_withdraw_together_and_cannot_reenter_through_a_new_url(self):
        duplicate = self.capture("https://example.invalid/mirror", self.raw)
        claim = self.propose("mirror-cited", self.link(self.primary), self.link(duplicate))["id"]
        _, decision = self.decision(claim_ids=[claim])
        via_copy = self.impact("s:" + duplicate)
        self.assertEqual(via_copy["counterfactual"]["co_withdrawn_duplicate_sources"], ["s:" + self.primary])
        self.assertEqual([r["id"] for r in via_copy["counterfactual"]["decisions"]], [decision])
        self.assertTrue(via_copy["comparison"]["matching_states"])
        self.withdraw(duplicate)
        self.assertEqual(self.states(claim, decision), ["stale","stale"])
        later = self.capture("https://example.invalid/later-mirror", self.raw)
        with store.db() as c:
            self.assertEqual([chain.source_status(c, oid, store.now()) for oid in (self.primary, duplicate, later)],
                             ["withdrawn"] * 3)

    def test_older_refute_and_support_labels_are_checked_against_the_archived_atom(self):
        citation = self.capture("https://example.invalid/unrelated", b'{"value":"unrelated"}')
        claim = self.propose("archive", self.link(self.primary), self.link(citation, "refute"))["id"]
        with store.db(True) as c:
            c.execute("UPDATE knowledge_edge SET relation='refute' WHERE parent=? AND child=?",
                      ("s:" + citation, claim))
        result = self.impact("s:" + citation)
        self.assertTrue(result["comparison"]["matching_states"])
        self.assertEqual(result["counterfactual"]["reachable"], ["s:" + citation])
        other = self.propose("old-support", self.link(self.primary), self.link(citation))["id"]
        with store.db(True) as c:
            c.execute("UPDATE knowledge_edge SET relation='support' WHERE parent=? AND child=?",
                      ("s:" + citation, other))
        self.withdraw(self.primary)
        self.assertEqual(self.states(claim, other), ["stale", "stale"])

    def test_newly_archived_competitor_requires_review_and_has_no_assigned_effect(self):
        _, decision = self.decision()
        baseline = store.now()
        before_capture = store.now()
        other_study = "NCT02222222"
        raw = json.loads(self.raw)
        raw["protocolSection"]["identificationModule"]["nctId"] = other_study
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES('other','Other','{}')")
            oid, _ = store.snapshot(c, "other", "ClinicalTrials.gov", "https://clinicaltrials.gov/study/" + other_study,
                                    store.dump(raw).encode(), "application/json", {})
        event = dict(type="new_competitor", asset_id="other", source_id="s:" + oid, baseline=baseline)
        result = self.impact(event=event)
        self.assertEqual(result["comparison"]["status"], "full_recheck_required")
        self.assertIsNone(result["comparison"]["matching_states"])
        self.assertEqual(result["comparison"]["decisions_requiring_full_recheck"], [decision])
        self.assertEqual(result["event"]["clinical_overlap"], "unverified")
        self.assertIsNone(result["event"]["economic_effect"])
        with self.assertRaises(KeyError):
            self.impact(event=event, as_of=before_capture)
        with self.assertRaises(ValueError):
            self.impact(event=dict(event, baseline=store.now()))


if __name__ == "__main__":
    unittest.main()
