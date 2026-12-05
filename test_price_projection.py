import unittest
from price_bridge import example
from price_projection import project


class PriceProjection(unittest.TestCase):
    def call(self, register=None, scen=None, **extra):
        return project(dict(register=register or example(),scenario=scen or {"start_year":2025},sku="PRICE-FIXTURE",**extra))

    def test_january_july_and_replay(self):
        jan=self.call()
        self.assertEqual(jan["calendar_revenue_interval_rub"],[51300,51300])
        self.assertIsNone(jan["endpoints"][0]["npv_rub"])
        self.assertEqual(self.call()["receipt_sha256"],jan["receipt_sha256"])
        july=self.call(scen={"start_year":2025,"launch":7})
        self.assertEqual(july["calendar_revenue_interval_rub"],[18900,18900])
        self.assertNotEqual(july["receipt_sha256"],jan["receipt_sha256"])

    def test_joint_price_and_eligibility_endpoints(self):
        r=example();r["rebate"]={"low":5,"high":15,"ref":"stress:rebate"}
        report=self.call(r,{"case_id":"C","start_year":2025})
        self.assertEqual(len(report["endpoints"]),4)
        self.assertEqual(report["calendar_revenue_interval_rub"],[85.5*85,370.5*95])
        self.assertEqual({e["eligible"] for e in report["endpoints"]},{150,650})

    def test_unknown_year_basis_and_currency(self):
        r=example();r["rebate"]=None
        self.assertEqual(self.call(r)["status"],"blocked")
        self.assertEqual(self.call(scen={"start_year":2027})["status"],"blocked")
        self.assertEqual(self.call(scen={"start_year":2027},use_constant_price=True)["status"],"calculated")
        self.assertEqual(self.call(scen={"start_year":2025,"ledger_preset":"illustrative"})["status"],"blocked")
        r=example();r["price"]["currency"]="USD";r["events"][-1]["currency"]="USD"
        self.assertEqual(self.call(r)["status"],"blocked")
        with self.assertRaises(ValueError):
            project({"sku":"other","register":example(),"scenario":{}})
