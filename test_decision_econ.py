import json
import unittest
from decision_econ import analyze


def base(**kwargs):
    return analyze('X', [], 'molecule', {'BASE':kwargs})['scenarios'][1]


class DecisionEconomicsTests(unittest.TestCase):
    def test_scenarios(self):
        d=analyze('Capivasertib', ['Breast Cancer'], 'molecule')
        self.assertEqual([(s['som'],s['packs'],s['revenue']) for s in d['scenarios']],[(18,54,2430000),(120,570,22800000),(240,1360,47600000)])
        self.assertEqual(d['context'][0]['value'],85000)
        self.assertFalse(d['quality']['verified_market'])
        self.assertFalse(d['quality']['verified_funding'])
        self.assertIsNone(d['metrics']['eligible'])
        self.assertFalse(d['approval'])
        self.assertEqual(d['funding']['status'],'unknown')
        json.dumps(d,allow_nan=False)

    def test_context_scope(self):
        for condition,val in [('Obesity',40000000),('Alzheimer disease',8831),('Type 2 Diabetes Mellitus',4430000),('NSCLC',59900),('Рак поджелудочной железы',20900),('Prostate Cancer',66600)]:
            d=analyze('X',condition,'molecule')
            self.assertEqual(d['context'][0]['value'],val)
            self.assertFalse(d['context'][0]['used_in_calculation'])
            self.assertEqual(d['metrics']['base_packs'],570)
        self.assertFalse(analyze('X','Гиперплазия предстательной железы','molecule')['context'])
        self.assertFalse(analyze('Capivasertib','Non-Hodgkin lymphoma','molecule')['context'])

    def test_budget(self):
        self.assertIsNone(base()['budget'])
        self.assertIsNone(base(payerPrice=50000)['budget'])
        x=base(payerPrice=50000,publicShare=.5)
        self.assertEqual(x['budget'],14250000)
        self.assertEqual(x['revenue'],22800000)
        self.assertEqual(base(payerPrice=50000,publicShare=0)['budget'],0)

    def test_cash(self):
        self.assertIsNone(base()['payback_months'])
        f=dict(upfront=600000,unitCost=20000,fixed=0)
        self.assertEqual(base(**f)['payback_months'],2)
        self.assertEqual(base(launch=7,**f)['payback_months'],8)
        self.assertEqual(base(launch=7,horizon=7,**f)['payback_status'],'outside_horizon')
        self.assertEqual(base(**f,price=18000)['payback_status'],'outside_horizon')
        self.assertEqual(base(upfront=0,unitCost=20000,fixed=0)['payback_months'],0)

    def test_no_pack_transfer_to_cells(self):
        d=analyze('X',[],'cell')
        self.assertTrue(all(s['revenue'] is None for s in d['scenarios']))
        self.assertEqual(d['metrics']['base_packs'],120)
        self.assertEqual(analyze('X',[],'cell',{'BASE':{'price':100}})['metrics']['base_revenue'],12000)

    def test_invalid_and_unknown(self):
        for x in ({'eligible':-2},{'launch':.5},{'horizon':0},{'publicShare':1.01},{'price':False},{'share':20},{'price':float('nan')},{'price':float('inf')},{'rec':2}):
            with self.assertRaises(ValueError):base(**x)
        self.assertIsNone(base(price=None)['revenue'])
        self.assertEqual(base(price=None)['packs'],570)
        self.assertIsNone(base(share=None)['packs'])
        self.assertEqual(base(price=0)['revenue'],0)
        self.assertEqual(base(launch=13)['revenue'],0)

    def test_sensitivity(self):
        x=base()
        stress={r['label']:r for r in x['sensitivity']}
        self.assertAlmostEqual(stress['Чистая цена +10%']['revenue'],25080000)
        self.assertAlmostEqual(stress['Доля −5 п. п.']['revenue'],17100000)
        self.assertEqual(base(launch=7)['revenue'],8400000)
        self.assertEqual(base(),x)


if __name__=='__main__':
    unittest.main()
