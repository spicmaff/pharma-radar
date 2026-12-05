"""Synthetic, offline behavioral tests for deterministic lab scheduling."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
import decision_lab
import lab_capabilities as lab
import lab_method_guides as guides
import lab_obligations as obligation
import commercial_bridge as cb
import commercial_intelligence as ci
from test_lab_capabilities import fixture, BASIS


class MethodObligations(TestCase):
    def packet(self, card, key, inputs=None):
        return lab.make_request(card,key,
            decision_lab.METHODS[key]["example"] if inputs is None else inputs,BASIS)

    def test_exact_guide_coverage_and_routing(self):
        rows=lab.catalog()["methods"]
        self.assertEqual(len(rows),55)
        self.assertEqual({r["method_id"] for r in rows},set(decision_lab.METHODS))
        for row in rows:
            g=row["guide"]
            self.assertTrue(g["question"] and g["acquisition_sources"] and g["prohibited_inference"])
            self.assertEqual(g["required_inputs"],row["required_inputs"])
            self.assertEqual(g["allowed_domains"],row["allowed_domains"])
        safety={r["method_id"] for r in guides.for_domain("safety")}
        self.assertIn("CD-05",safety);self.assertNotIn("CD-04",safety)
        self.assertNotIn("M19",safety)

    def test_no_model_selection_and_all_ready_packets_execute(self):
        card,case=fixture()
        report=ci.evaluate_case(case)
        card["lab_requests"]=[self.packet(card,"M16"),self.packet(card,"M19")]
        card["lab_required_methods"]=["M16","M19","M20"]
        plan=obligation.build_plan(card,case,report)
        with patch("decision_lab.execute",wraps=decision_lab.execute) as operator:
            rows=obligation.run_plan(card,plan)
            self.assertEqual(operator.call_count,4)
        audit=obligation.audit_plan(card,plan,rows)
        self.assertEqual(audit["required_count"],5)
        self.assertEqual(audit["ready_count"],4)
        self.assertEqual(audit["fulfilled_count"],4)
        self.assertEqual(audit["replay_verified_count"],4)
        self.assertTrue(audit["ready_calculations_completed"])
        self.assertFalse(audit["calculation_obligations_completed"])
        self.assertEqual([r["method_id"] for r in audit["research_tasks"]],["M20"])
        self.assertFalse(audit["scientific_obligations_closed"])

    def test_all_55_ready_methods_in_bounded_batches(self):
        card,case=fixture()
        # Missing commercial data must not fabricate inputs for the two auto methods.
        case=cb.template_for_card(card);report=ci.evaluate_case(case)
        keys=list(decision_lab.METHODS)
        observed=set()
        for start in range(0,len(keys),lab.MAX_REQUESTS):
            packets=[self.packet(card,k) for k in keys[start:start+lab.MAX_REQUESTS]]
            plan=obligation.build_plan(card,case,report,requests=packets)
            rows=obligation.run_plan(card,plan)
            audit=obligation.audit_plan(card,plan,rows)
            self.assertTrue(audit["ready_calculations_completed"])
            observed.update(r["method_id"] for r in rows if r["invoked"])
        self.assertEqual(observed,set(keys))

    def test_skip_and_false_receipt_are_not_completion(self):
        card,case=fixture()
        report=ci.evaluate_case(case)
        plan=obligation.build_plan(card,case,report,requests=[self.packet(card,"M19")])
        rows=obligation.run_plan(card,plan)
        audit=obligation.audit_plan(card,plan,rows[:-1])
        self.assertEqual(audit["counts"]["not_executed"],1)
        self.assertFalse(audit["ready_calculations_completed"])
        fake=deepcopy(rows)
        fake[-1]["result"]["result"]["minimax_actions"]=["FORGED"]
        fake[-1]["result_sha256"]=lab.digest(fake[-1]["result"])
        audit=obligation.audit_plan(card,plan,fake)
        self.assertEqual(audit["counts"]["invalid_receipt"],1)
        self.assertFalse(audit["calculation_obligations_completed"])
        self.assertEqual(audit["research_tasks"][0]["task_kind"],"retry_calculation")

    def test_duplicate_and_distinct_scenarios_are_separate(self):
        card,case=fixture();report=ci.evaluate_case(case)
        first=self.packet(card,"M19")
        second=deepcopy(first);second["inputs"]["aspiration"]=100
        plan=obligation.build_plan(card,case,report,requests=[first,first,second])
        self.assertEqual(plan["duplicate_packets"],1)
        rows=obligation.run_plan(card,plan)
        audit=obligation.audit_plan(card,plan,rows)
        self.assertEqual(audit["fulfilled_count"],4)
        self.assertEqual(sum(r["method_id"]=="M19" for r in rows),2)
        duplicate=obligation.audit_plan(card,plan,rows+[rows[-1]])
        self.assertFalse(duplicate["calculation_obligations_completed"])
        self.assertTrue(duplicate["integrity_errors"])

    def test_missing_and_abstained_inputs_are_research_tasks(self):
        card,_=fixture();case=cb.template_for_card(card);report=ci.evaluate_case(case)
        bad=self.packet(card,"CD-01",dict(successes=[8],mature_totals=[10],complete=False))
        foreign=self.packet(card,"M19");foreign["binding"]["asset"]="wrong"
        result=lab.attach(dict(card,lab_required_methods=["M06"]),case,report,requests=[bad,foreign])
        a=result["obligations"]
        self.assertEqual(a["counts"],{"needs_inputs":3,"abstained":1,"blocked":1})
        self.assertEqual(a["fulfilled_count"],0)
        self.assertEqual(a["replay_verified_count"],1)
        self.assertEqual(a["ready_count"],1)
        self.assertEqual(len(a["research_tasks"]),5)
        self.assertTrue(all(t["target_sources"] and t["required_inputs"] for t in a["research_tasks"]))
        self.assertFalse(a["ready_calculations_completed"])
        self.assertFalse(a["calculation_obligations_completed"])

    def test_scope_and_plan_payload_tampering(self):
        card,case=fixture();report=ci.evaluate_case(case)
        plan=obligation.build_plan(card,case,report)
        with self.assertRaises(ValueError):
            obligation.run_plan(dict(card,key="OTHER"),plan)
        plan["tasks"][0]["payload"]["inputs"]={"sales":[999]}
        with self.assertRaises(ValueError):
            obligation.run_plan(card,plan)

    def test_inventory_preserves_distinct_open_tasks(self):
        card,case=fixture();report=ci.evaluate_case(case)
        first=self.packet(card,"CD-01")
        second=self.packet(card,"CD-01",dict(successes=[8],mature_totals=[10],complete=False))
        result=lab.attach(card,case,report,requests=[first,second])
        by_id={row["method_id"]:row for row in result["inventory"]}
        self.assertEqual(by_id["CD-01"]["status"],"partial")
        self.assertEqual(by_id["CD-01"]["open_count"],1)
        self.assertEqual(by_id["M16"]["status"],"not_selected")
        self.assertFalse(result["obligations"]["calculation_obligations_completed"])

    def test_invalid_receipt_cannot_be_reported_as_executed(self):
        card,case=fixture();report=ci.evaluate_case(case)
        original=obligation.run_plan
        def tampered(*args,**kwargs):
            rows=original(*args,**kwargs)
            rows[-1]["result"]["result"]["minimax_actions"]=["FORGED"]
            rows[-1]["result_sha256"]=lab.digest(rows[-1]["result"])
            return rows
        with patch("lab_obligations.run_plan",side_effect=tampered):
            result=lab.attach(card,case,report,requests=[self.packet(card,"M19")])
        by_id={row["method_id"]:row for row in result["inventory"]}
        self.assertEqual(by_id["M19"]["status"],"invalid_receipt")
        self.assertEqual(by_id["M19"]["fulfilled_count"],0)
        self.assertFalse(result["obligations"]["calculation_obligations_completed"])

    def test_commercial_input_replay_rejects_replaced_revenue(self):
        card,case=fixture();report=ci.evaluate_case(case)
        report["annual"][0]["revenue_rub"]+=1
        with self.assertRaisesRegex(ValueError,"Annual commercial inputs"):
            lab.automatic_inputs(card,case,report)

    def test_dispatcher_cannot_drop_obligation_by_rehashing_plan(self):
        card,case=fixture();report=ci.evaluate_case(case)
        original=obligation.run_plan
        def dropping(card,plan):
            plan["tasks"].pop()
            plan["plan_sha256"]=lab.digest({k:v for k,v in plan.items() if k!="plan_sha256"})
            return original(card,plan)
        with patch("lab_obligations.run_plan",side_effect=dropping):
            result=lab.attach(card,case,report,requests=[self.packet(card,"M19")])
        self.assertEqual(result["obligations"]["counts"]["not_executed"],1)
        self.assertFalse(result["obligations"]["ready_calculations_completed"])
