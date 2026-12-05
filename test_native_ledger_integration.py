"""No inference: verify cross-layer scope, accounting and completion boundaries."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import agent_research
import execution_summary
import science_runtime as science


def fixture():
    card = dict(key="test-asset", evidence={"as_of":"2026-12-04"},
                conditions=["Ovarian cancer"], clinical=[], research_scope={"query":{"end":"2026-12-04"}})
    binding = science.request_binding(card)
    completion = {"scientifically_complete":False,"open_required":1,"status":"scientific_questions_open"}
    ledger = dict(schema=agent_research.VERSION,binding=binding,
        tasks=[{"id":"clinical-gap","status":"blocked","mandatory":True}],
        completion=completion, replanning={"queue":[{"id":"clinical-gap"}]},
        metrics={"actual_tool_invocations":12,"audit_invocations":12},sessions=[],calls=[],history=[])
    ledger["ledger_sha256"] = science.digest(ledger)
    card.update(agent_research=ledger,unified_decision={"agent_completion":deepcopy(completion),
        "recommendation":{"implementation_allowed":False},"agent_research_sha256":ledger["ledger_sha256"]},
        policy={"agent_obligations":dict(completion,ledger_sha256=ledger["ledger_sha256"])})
    observation = dict(schema="verified-native-execution/1",verified=True,run_id="test-native",
        card_binding=binding,full_contract_hash="a"*64,events_hash="b"*64,
        changes_decision=False,clinical_obligations_closed=False,
        execution_receipts=[dict(measurement_id="native-tool:1",run_id="test-native",event_seq=4,
            event_hash="c"*64,tool_id="source.acquire",agent_id="clinical",domain="protocol",
            authorization={"allowed":True},input_sha256="d"*64,result_sha256="e"*64,
            status="completed",outcome="source_read",invoked=True,invocation="current",
            source_ids=["test-snapshot"],scientific_receipt=None,changes_decision=False,
            admission="context_only",clinical_obligations_closed=False)],
        model_call_receipts=[dict(measurement_id="test-native:model:1",role="researcher",
            reply_received=True,invocation="current",response_artifact="f"*64)])
    return card, observation


class NativeLedgerIntegrationTests(unittest.TestCase):
    def test_hash_without_structural_contract_is_not_a_valid_planning_context(self):
        card, observed=fixture()
        del card["agent_research"]["completion"]
        card["agent_research"].pop("ledger_sha256")
        card["agent_research"]["ledger_sha256"]=science.digest(card["agent_research"])
        context=agent_research.planning_context(card)
        self.assertEqual(context["status"],"unverified")
        self.assertFalse(context["completion"]["scientifically_complete"])
        with self.assertRaises(ValueError):agent_research.append_native_session(card,observed)

    def test_receipt_append_does_not_invalidate_scientific_request_cache(self):
        from pharma_orchestra.adapters import request_from_card
        card, observed = fixture()
        request = request_from_card(card)
        attached = agent_research.append_native_session(card, observed)
        self.assertNotEqual(card["agent_research"]["ledger_sha256"],attached["agent_research"]["ledger_sha256"])
        self.assertEqual(request_from_card(attached),request)
        changed = deepcopy(attached)
        changed["agent_research"]["tasks"][0]["evidence_sha256"]="1"*64
        changed["agent_research"].pop("ledger_sha256")
        changed["agent_research"]["ledger_sha256"]=science.digest(changed["agent_research"])
        self.assertNotEqual(request_from_card(changed)["scope"],request["scope"])

    def test_append_preserves_science_obligations_and_does_not_rerun_tools(self):
        card, observed = fixture(); before = deepcopy(card)
        with patch.object(agent_research,"finalize_card",side_effect=AssertionError("no second finalization")), \
             patch.object(agent_research,"audit_domain",side_effect=AssertionError("no repeated audit")):
            result = agent_research.append_native_session(card,observed)
        self.assertEqual(card,before)
        for field in ("tasks","completion","replanning","metrics","history"):
            self.assertEqual(result["agent_research"][field],before["agent_research"][field])
        self.assertEqual(result["unified_decision"]["recommendation"],before["unified_decision"]["recommendation"])
        native=result["agent_research"]["native_execution"]
        self.assertEqual((native["current_tool_invocations"],native["current_model_replies"]),(1,1))
        self.assertFalse(native["clinical_obligations_closed"])
        self.assertEqual(result["unified_decision"]["agent_research_sha256"],result["agent_research"]["ledger_sha256"])

    def test_cached_receipts_and_repeat_do_not_create_new_invocations(self):
        card, observed = fixture()
        first = agent_research.append_native_session(card,observed)
        for row in observed["execution_receipts"]+observed["model_call_receipts"]:
            row["invocation"]="cached_prior"
        second = agent_research.append_native_session(first,observed)
        third = agent_research.append_native_session(second,observed)
        self.assertEqual(len(third["agent_research"]["sessions"]),1)
        self.assertEqual(len(third["agent_research"]["calls"]),1)
        n=third["agent_research"]["native_execution"]
        self.assertEqual((n["current_tool_invocations"],n["current_model_attempts"],n["current_model_replies"]),(0,0,0))
        self.assertEqual((n["cached_tool_receipts"],n["cached_model_receipts"]),(1,1))
        self.assertFalse(third["agent_research"]["calls"][0]["invoked"])

    def test_foreign_scope_invalid_hash_and_duplicate_calls_rejected(self):
        for mutation in ("scope","ledger","duplicate","event","decision"):
            with self.subTest(mutation=mutation):
                card, observed=fixture()
                if mutation=="scope":card["conditions"]=["Unrelated disease"]
                elif mutation=="ledger":card["agent_research"]["completion"]["scientifically_complete"]=True
                elif mutation=="duplicate":observed["execution_receipts"]*=2
                elif mutation=="event":observed["execution_receipts"][0]["event_hash"]="not-a-hash"
                else:observed["clinical_obligations_closed"]=True
                with self.assertRaises(ValueError):agent_research.append_native_session(card,observed)

    def test_view_reports_verified_operations_without_counting_a_required_calculation(self):
        card, observed=fixture(); result=agent_research.append_native_session(card,observed)
        result["integration_research"]={"native":{"run_id":"test-native","events_hash":"b"*64},
            "native_ledger":{"status":"verified_current","events_hash":"b"*64},
            "model_review":{"status":"replaced_by_native"}}
        summary=execution_summary.build_execution_summary(result)
        native=[r for r in summary["items"] if r["id"].startswith("native:")]
        self.assertEqual([r["status"] for r in native],["completed","reply_received"])
        self.assertTrue(all(r["kind"]!="calculation" for r in native))
        self.assertFalse(summary["scientific_validation"])
        result["integration_research"]["cache_hit"]=True
        self.assertTrue(all(r["status"]=="reused" for r in execution_summary._native_items(result)))
        result["conditions"]=["Unrelated disease"]
        self.assertEqual(execution_summary._native_items(result)[0]["status"],"invalid_receipt")

    def test_adapter_verifies_artifacts_before_appending_and_blocks_tampering(self):
        import integration_research
        card, observed=fixture()
        card["integration_research"]={"native":{"run_id":"test-native","events_hash":"b"*64}}
        with patch("native_research.verify_native_execution",return_value=observed) as verify:
            result=integration_research._append_native_ledger(card,"test-native-dir",current_invocation=True)
            verify.assert_called_once_with("test-native-dir",card["integration_research"]["native"],current_invocation=True)
        self.assertEqual(result["integration_research"]["native_ledger"]["status"],"verified_current")
        card, _=fixture(); original=deepcopy(card["agent_research"])
        card["integration_research"]={"native":{"run_id":"test-native"}}
        with patch("native_research.verify_native_execution",side_effect=ValueError("changed source artifact")):
            result=integration_research._append_native_ledger(card,"test-native-dir",current_invocation=False)
        self.assertEqual(result["integration_research"]["native_ledger"]["status"],"blocked_verification")
        self.assertEqual(result["agent_research"],original)

    def test_cached_failure_is_not_presented_as_a_reused_result(self):
        card, observed=fixture()
        observed["execution_receipts"][0].update(status="blocked",invocation="cached_prior")
        observed["model_call_receipts"][0].update(reply_received=False,invocation="cached_prior")
        result=agent_research.append_native_session(card,observed)
        result["integration_research"]={"cache_hit":True,
            "native":{"run_id":"test-native","events_hash":"b"*64},
            "native_ledger":{"status":"verified_prior","events_hash":"b"*64}}
        rows=execution_summary._native_items(result)
        self.assertEqual([r["status"] for r in rows],["not_executed","unavailable"])
        self.assertNotIn("Модельный ответ сохраняется",rows[1]["reason"])
        observed["execution_receipts"][0]["status"]="abstained"
        result=agent_research.append_native_session(result,observed)
        self.assertEqual(execution_summary._native_items(result)[0]["status"],"no_result")


if __name__ == "__main__":
    unittest.main()
