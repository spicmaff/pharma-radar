import datetime
import json
import unittest
from decimal import Decimal
from procurement12 import cases, _case, _ROWS


class ProcurementNotices(unittest.TestCase):
    def test_dates_units_and_amounts(self):
        c=cases()
        self.assertEqual(len(c),3)
        self.assertEqual({r['name']:(r['quantity'],r['unit'],r['amount']) for r in c},
            {'Капивасертиб':(1856,'шт',3990956.80),'Семаглутид':(2322,'мл',3748613.58),
             'Олапариб':(560,'шт',1564192.00)})
        for r in c:
            self.assertEqual(Decimal(str(r['price']))*r['quantity'],Decimal(str(r['amount'])))
            self.assertEqual(r['kind'],'НМЦК')
            self.assertEqual(datetime.date.fromisoformat(r['date']).year,2026)
            self.assertEqual(len(r['number']),19)
            for k in ('url','eis_url','summary'):self.assertIn(r['number'],r[k])
            self.assertIn('НМЦК',r['summary'])
        self.assertEqual(c,json.loads(json.dumps(c,allow_nan=False)))

    def test_error_detection(self):
        with self.assertRaises(ValueError):_case(*_ROWS[0][:-1],'3990956.81')

    def test_immutable_records(self):
        c=cases()
        c[0]['quantity']=1
        self.assertEqual(cases()[0]['quantity'],1856)
