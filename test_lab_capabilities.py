"""Offline diagnostic fixtures, not real clinical evidence or forecasts."""
import unittest
from copy import deepcopy
from unittest.mock import patch
import tempfile
from pathlib import Path

import decision_lab
import lab_capabilities as lab
import commercial_bridge as cb
import commercial_intelligence as ci
from commercial_examples import synthetic_case

def fixture():
    card = dict(key="synthetic_card", name="SYNTHETIC", modality="molecule",
                evidence={"as_of":"2026-12-04","focus":None}, conditions=["SYNTHETIC"],
                context={}, triage={"bucket":"watch"}, policy={}, ncts=[])
    case = synthetic_case()
    case["scope"] = cb.scope_for_card(card)
    return card,case

BASIS = {"status":"assumption","owner":"synthetic_test","reason":"Explicit synthetic test, not a medical or market observation."}

class CapabilityTests(unittest.TestCase):
    def test_all_55_methods(self):
        card,_=fixture()
        cat=lab.catalog()["methods"]
        self.assertEqual(len(cat),55)
        self.assertEqual({m["method_id"] for m in cat},set(decision_lab.METHODS))
        for m in cat:
            self.assertTrue(m["allowed_domains"])
            key=m["method_id"]
            with self.subTest(key=key):
                req=lab.make_request(card,key,decision_lab.METHODS[key]["example"],BASIS)
                r=lab.execute_request(card,req)
                self.assertTrue(r["invoked"])
                self.assertIn(r["status"],("calculated","documentary"))
                self.assertEqual(r["result"],decision_lab.execute(key,req["inputs"]))
                self.assertEqual(r["input_sha256"],lab.digest(req["inputs"]))
                self.assertFalse(r["implementation_allowed"])
    def test_unknown_and_foreign(self):
        card,_=fixture()
        req=lab.make_request(card,"M16",None,BASIS)
        self.assertFalse(lab.execute_request(card,req)["invoked"])
        req=lab.make_request(card,"M16",{"utilities":{"A":[3],"B":[5]},"probabilities":[1]},BASIS)
        self.assertFalse(lab.execute_request(dict(card,key="OTHER"),req)["invoked"])
        req["basis"]["status"]="observed"
        self.assertFalse(lab.execute_request(card,req)["invoked"])
        req["basis"]["status"]="assumption";req["extra"]=1
        self.assertFalse(lab.execute_request(card,req)["invoked"])
    def test_abstention(self):
        card,_=fixture()
        r=lab.execute_request(card,lab.make_request(card,"CD-01",dict(successes=[8],mature_totals=[10],complete=False),BASIS))
        self.assertTrue(r["invoked"])
        self.assertEqual(r["status"],"abstained")
    def test_bridge_real_invocation(self):
        card,case=fixture()
        with patch("commercial_context.for_card",return_value={}):
            out=cb.attach(card,case)
        a=out["lab_runtime"]
        self.assertEqual(a["actual_invocations"],2)
        self.assertEqual(a["counts"],{"not_selected":53,"executed":2})
        receipts={r["method_id"]:r for r in a["executions"]}
        self.assertEqual(receipts["COM-04"]["result"]["result"]["payback_period"],out["commercial"]["finance"]["payback"]["first_month"])
        self.assertEqual(receipts["COM-01"]["result"]["result"]["peak"],max(x["revenue_rub"] for x in out["commercial"]["annual"]))
        self.assertNotIn("lab_runtime",card)
        self.assertEqual(out["triage"]["bucket"],card["triage"]["bucket"])
    def test_missing_and_partial_inputs(self):
        card,_=fixture()
        case=cb.template_for_card(card)
        report=ci.evaluate_case(case)
        a=lab.attach(card,case,report)
        self.assertEqual(a["actual_invocations"],0)
        self.assertEqual(a["counts"],{"not_selected":53,"needs_inputs":2})
        _,case=fixture()
        case["model"]["horizon_months"]=13
        report=ci.evaluate_case(case)
        self.assertNotIn("COM-01",lab.automatic(card,case,report))
    def test_route_grid(self):
        card,case=fixture()
        grid={}
        for route in ["license_import","own_development"]:
            grid[route]={}
            for world in ["price_down","base"]:
                c=deepcopy(case)
                c["model"]["route"]=route
                if route=="own_development":
                    c=ci.set_parameter(c,"inputs.upfront_rub",50000000)
                if world=="price_down":
                    c=ci.set_parameter(c,"inputs.net_price_rub",30000)
                grid[route][world]=c
        result=lab.compare_route_cases(card,grid,probabilities=None,aspiration=0)
        self.assertEqual(result["world_order"],["base","price_down"])
        self.assertEqual(len(result["calculations"]),2)
        for route in grid:
            for j,world in enumerate(result["world_order"]):
                self.assertEqual(result["payoffs"][route][j],ci.evaluate_case(grid[route][world])["finance"]["npv_rub"])
        self.assertFalse(result["implementation_allowed"])
        weighted=lab.compare_route_cases(card,grid,probabilities={"price_down":.25,"base":.75},aspiration=0)
        self.assertEqual(weighted["calculations"][0]["inputs"]["probabilities"],[.75,.25])
        with self.assertRaises(ValueError):
            lab.compare_route_cases(card,grid,probabilities=[.75,.25],aspiration=0)
        self.assertEqual(lab.compare_route_cases(dict(card,context={"stopped":True}),grid,probabilities=None,aspiration=0)["calculations"],[])
        grid["own_development"]["base"]["model"]["currency"]="USD"
        with self.assertRaises(ValueError):
            lab.compare_route_cases(card,grid,probabilities=None,aspiration=0)
    def test_agent_registry(self):
        from pharma_orchestra.tools import default_registry,ToolContext
        from pharma_orchestra.engine import Orchestra
        from pharma_orchestra.contracts import ContractError
        card,_=fixture()
        req=lab.make_request(card,"M19",decision_lab.METHODS["M19"]["example"],BASIS)
        registry=lab.register_lab_tools(default_registry(),card,{"p1":req})
        self.assertEqual(len(registry.catalog()),9)
        with tempfile.TemporaryDirectory() as tmp:
            e=Orchestra(tmp,registry=registry)
            i=e.create(dict(question="Synthetic tool fixture",candidate=card["name"],scope={"as_of":"2026-12-04","lab_binding":lab.binding(card)},required_domains=["economics"],classification="private",mode="DEEP"))["run_id"]
            state=e.store.load(i)
            state["pending"]={"domain":"economics"}
            ctx=ToolContext(e.store,state,e.network)
            result=registry.invoke("lab.m19",{"request_id":"p1"},ctx)
            self.assertEqual(result["status"],"ok")
            self.assertEqual(result["network_requests"],0)
            self.assertNotIn("derived",result)
            state["pending"]={"domain":"clinical"}
            with self.assertRaises(ContractError):
                registry.invoke("lab.m19",{"request_id":"p1"},ctx)
            state["pending"]={"domain":"economics"}
            state["request"]["scope"]["lab_binding"]["asset"]="other"
            with self.assertRaises(ContractError):
                registry.invoke("lab.m19",{"request_id":"p1"},ctx)
