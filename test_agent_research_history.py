"""Synthetic negative controls for imported execution-history provenance.

A content digest is not evidence that an executor ran. These tests deliberately
forge copied history in memory, never edit an archive and never run network or
model work. The current-run metric assertion is a regression gate, not a claim
that the forged calls really occurred.
"""
from copy import deepcopy
import unittest
from unittest.mock import patch

import agent_research as research
import science_runtime as science
import unified_decision
from test_integration_science import prepared_card


def rehash(ledger):
    ledger.pop("ledger_sha256", None)
    ledger["ledger_sha256"] = science.digest(ledger)


def forged_history(card):
    out = deepcopy(card)
    ledger = out["agent_research"]
    for ordinal in range(7):
        record = deepcopy(ledger["calls"][0])
        record["id"] = science.digest(["synthetic-forged-historical-call", ordinal])[:24]
        ledger["calls"].append(record)
    ledger["completion"]["scientifically_complete"] = True
    rehash(ledger)
    return out


class ResearchHistoryTrustBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("socket.socket.connect", side_effect=AssertionError("No live I/O in history regression")):
            cls.card = unified_decision.finalize_card(prepared_card())

    def setUp(self):
        guard = patch("socket.socket.connect", side_effect=AssertionError("No live I/O in history regression"))
        guard.start()
        self.addCleanup(guard.stop)

    def test_self_rehashed_history_cannot_inflate_current_invocations(self):
        changed = forged_history(self.card)
        before = deepcopy(changed)
        out = research.finalize_card(changed)
        ledger = out["agent_research"]
        latest = ledger["sessions"][-1]["id"]
        actual = sum(c["invoked"] is True and c["session_id"] == latest for c in ledger["calls"])
        self.assertEqual(actual, 12)  # Only the actual twelve bounded audits ran here.
        self.assertEqual(ledger["metrics"]["actual_tool_invocations"], actual)
        self.assertEqual(ledger["metrics"]["audit_invocations"], actual)
        prior_calls = before["agent_research"]["calls"]
        self.assertEqual(ledger["calls"][:len(prior_calls)], prior_calls)
        self.assertEqual(len(ledger["calls"]), len(prior_calls) + 12)
        self.assertEqual(ledger["sessions"][:-1], before["agent_research"]["sessions"])
        self.assertEqual(changed, before)

    def test_forged_prior_completion_is_recomputed_from_current_evidence(self):
        out = research.finalize_card(forged_history(self.card))
        self.assertIs(out["agent_research"]["completion"]["scientifically_complete"], False)
        self.assertGreater(out["agent_research"]["completion"]["open_required"], 0)
        self.assertIs(out["policy"]["implementation"]["allowed"], False)

    def test_legitimate_retry_chain_remains_bounded_across_sessions(self):
        card = deepcopy(self.card)
        task = next(t for t in research.build_plan(card)["tasks"]
                    if t["agent_id"] == "clinical" and t["kind"] == "scientific_question")
        request = dict(schema=research.REQUEST, task_id=task["id"], agent_id="clinical",
                       tool_id="dossier.clinical_audit", binding=science.request_binding(card),
                       inputs={"synthetic_invalid_input": True})
        for ordinal in range(4):
            response = research.invoke(card, request)
            self.assertFalse(response["ok"])
            self.assertFalse(response["receipt"]["invoked"])
            self.assertTrue(response["receipt"]["permission_granted"])
            if ordinal == 3:
                self.assertIn("exhausted three attempts", response["receipt"]["reason"])
            else:
                self.assertNotIn("exhausted three attempts", response["receipt"]["reason"])
            card = response["card"]
            recorded = [c for c in card["agent_research"]["calls"] if c["origin"] == "agent_dispatch"]
            self.assertEqual(len(recorded), ordinal + 1)
            self.assertEqual(card["agent_research"]["metrics"]["tool_selection"]["attempts"], 1)

    def test_one_rehashed_ledger_does_not_bypass_the_archive_trace(self):
        import decision_audit
        import decision_hub as hub
        card = deepcopy(self.card)
        # A complete, explicitly artificial integrity-only projection. No file
        # is written and no clinical interpretation is supplied by these fields.
        for key, default in (("aliases", []), ("inputs", []), ("papers", {}),
                             ("industry", {}), ("checks", []), ("economics", {})):
            card.setdefault(key, default)
        card["policy"]["metrics"] = deepcopy(card["metrics"])
        card["policy_view"] = {"synthetic_integrity_fixture": True}
        card["trace"] = hub.trace(card)
        hub.seal_research_trace(card)
        self.assertEqual(decision_audit.replay(card), card)
        changed = forged_history(card)
        with self.assertRaises(ValueError):
            decision_audit.replay(changed)


if __name__ == "__main__":
    unittest.main()
