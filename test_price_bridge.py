import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import price_bridge as bridge
import ru_market
import store


class PriceAcceptance(unittest.TestCase):
    def setUp(self):
        self.x = bridge.example()

    def test_orders_delivery_consignment_cash_and_debt(self):
        r = bridge.reconcile(self.x)
        self.assertEqual(r['price']['net_per_pack'],['90','90'])
        self.assertEqual(r['price']['ex_vat'],['100','100'])
        self.assertEqual(r['net_revenue'],['270','270'])
        self.assertEqual((r['net_cash'],r['net_cash_rub'],r['outstanding']),('180','180',['90','90']))
        self.assertEqual(r['events'][-1]['date'],'2025-02-10')
        self.assertEqual(r['flow_totals'],dict(order=10,delivery=8,sale=3,consigned_loss=1,consumption=2,buyer_loss=0))
        self.assertEqual(r['remaining_orders'],{'O':2})
        self.assertEqual((r['lots']['L']['consigned'],r['lots']['L']['buyer']),(6,2))
        self.assertEqual(bridge.reconcile({'example':True})['receipt_sha256'],r['receipt_sha256'])

    def test_unknown_zero_and_justified_interval(self):
        self.x['rebate'] = None
        r = bridge.reconcile(self.x)
        self.assertIsNone(r['net_revenue'])
        self.assertIsNone(r['price']['net_per_pack'])
        self.assertIsNone(r['outstanding'])
        self.assertEqual(r['net_cash'],'180')
        self.x['rebate'] = dict(low=5,high=15,ref='fixture:contract-bound')
        r = bridge.reconcile(self.x)
        self.assertEqual(r['price']['net_per_pack'],['85','95'])
        self.assertEqual((r['net_revenue'],r['outstanding']),(['255','285'],['75','105']))
        self.x['rebate']['ref'] = 'unknown'
        with self.assertRaises(ValueError):
            bridge.reconcile(self.x)
        del self.x['rebate']['ref']
        with self.assertRaises(ValueError):
            bridge.reconcile(self.x)
        self.x['rebate'] = None
        self.x['events'] = [e for e in self.x['events'] if e['kind'] not in ('sale','cash')]
        self.x['events'][-1]['packs'] = 1
        self.x['lots'][0].update(closing_consigned=9,closing_buyer=0)
        r = bridge.reconcile(self.x)
        self.assertEqual((r['net_revenue'],r['net_cash'],r['outstanding']),(['0','0'],'0',['0','0']))
        self.assertIsNone(r['price']['net_per_pack'])
        self.x['register_basis'] = 'partial'
        with self.assertRaises(ValueError):
            bridge.reconcile(self.x)

    def test_timing_and_fx_are_event_specific(self):
        self.x['price']['currency'] = 'JPY'
        self.x['events'][-1]['currency'] = 'JPY'
        r = bridge.reconcile(self.x)
        self.assertIsNone(r['net_revenue_rub'])
        self.assertIsNone(r['net_cash_rub'])
        def quote(k, d, n):
            return dict(id=k,currency='JPY',effective_date=d,valuation_date=d,nominal=100,rub=n,ref='fixture:daily-quote')
        self.x['fx_quotes'] = [quote('JAN','2025-01-10',60),quote('FEB','2025-02-10',75)]
        self.x['events'][2]['fx_id'] = 'JAN'
        self.x['events'][-1]['fx_id'] = 'FEB'
        r = bridge.reconcile(self.x)
        self.assertEqual((r['net_revenue_rub'],r['net_cash_rub']),(['162','162'],'135'))
        self.assertEqual(r['outstanding'],['90','90'])
        self.x['events'][-1]['fx_id'] = 'JAN'
        with self.assertRaises(ValueError):
            bridge.reconcile(self.x)
        self.x['events'][-1]['fx_id'] = 'FEB'
        self.x['fx_quotes'][1]['effective_date'] = '2025-02-11'
        with self.assertRaises(ValueError):
            bridge.reconcile(self.x)

    def test_tax_discount_and_rebate_separate_and_exact(self):
        self.x['discount'] = dict(value='.1',ref='fixture:trade-discount')
        self.x['other_tax'] = dict(value=3,ref='fixture:fixed-indirect-tax')
        self.assertEqual(bridge.reconcile(self.x)['price']['net_per_pack'],['77','77'])
        self.x['price']['vat_rate'] = None
        self.assertIsNone(bridge.reconcile(self.x)['price']['net_per_pack'])
        self.x['price']['vat_basis'] = 'exclusive'
        self.assertEqual(bridge.reconcile(self.x)['price']['net_per_pack'],['95','95'])
        self.x['price'].update(vat_rate='.5',vat_basis='inclusive',per_pack='200')
        self.x.update(discount=dict(value=0,ref='fixture:discount'),other_tax=dict(value=0,ref='fixture:tax'))
        self.assertEqual(bridge.reconcile(self.x)['price']['net_per_pack'],['370/3','370/3'])

    def test_invalid_claims_and_lots(self):
        trials = [
            ('procurement price',lambda p:p['price'].update(basis='procurement')),
            ('price in another year',lambda p:p['price'].update(price_year=2024)),
            ('postdated manufacturer price',lambda p:p['price'].update(effective_date='2025-01-11')),
            ('future cash',lambda p:p.update(cash_as_of='2025-01-31')),
            ('unreconciled physical count',lambda p:p['lots'][0].update(closing_consigned=7)),
            ('additional release beyond owned stock',lambda p:p['events'][2].update(packs=11)),
            ('order exceeded',lambda p:p['events'][1].update(packs=11)),
            ('cash above supported range',lambda p:p['events'][-1].update(amount=271)),
            ('mixed currency',lambda p:p['events'][-1].update(currency='USD')),
            ('gross cash',lambda p:p['events'][-1].update(basis='bank_receipt_gross')),
            ('cash with missing sale',lambda p:p['events'][-1].update(sale_id='no-such-sale')),
            ('double event',lambda p:p['events'][3].update(id='S')),
            ('wrong lot',lambda p:p['events'][1].update(lot='other')),
            ('unbounded numbers',lambda p:p['price'].update(per_pack='NaN')),
        ]
        for description, change in trials:
            with self.subTest(description=description):
                x = copy.deepcopy(self.x)
                change(x)
                with self.assertRaises(ValueError):
                    bridge.reconcile(x)

    def test_more_than_one_lot_and_distinct_losses(self):
        self.x['lots'].append(dict(id='B',opening_buyer=2,closing_buyer=1,
                                   opening_consigned=1,closing_consigned=1,ref='fixture:inventory-B'))
        self.x['events'].insert(4,dict(id='X2',lot='B',kind='buyer_loss',packs=1,date='2025-01-12',ref='fixture:damage-B'))
        r = bridge.reconcile(self.x)
        self.assertEqual(r['flow_totals']['buyer_loss'],1)
        self.assertEqual(r['net_revenue'],['270','270'])
        self.x['events'][-1]['lot'] = 'B'
        with self.assertRaises(ValueError):
            bridge.reconcile(self.x)

    def test_immutable_market_observation_sku_stage_and_revision(self):
        with tempfile.TemporaryDirectory() as t, patch.object(store,'DATA',Path(t)):
            store.init()
            with store.db(True) as c:
                c.execute("INSERT INTO asset(id,name,payload) VALUES('fixture','fixture','{}')")
            def insert(stage,version,price):
                row=dict(chain_id='fixture',line_id='1',document_id=stage,stage=stage,
                    sku=self.x['sku'],unit='tablet',units_per_pack=12,price_low=price,price_high=price,currency='RUB',
                    effective_date='2025-01-01',source_ref='fixture:doc',source_hash=store.sha(str([stage,version]).encode()),
                    locator='fixture:line',payer='fixture',vat_basis='inclusive',vat_rate='.2',version=version)
                with store.db(True) as c:
                    v=ru_market.import_lines(c,dict(asset_id='fixture',key=store.uid(),rows=[row]))
                return v['records'][0]['id']
            bad = insert('contract',1,10)
            def select(oid):
                self.x['price'] = dict(basis='market_observation',asset_id='fixture',observation_id=oid)
            select(bad)
            with self.assertRaises(ValueError):
                bridge.reconcile(self.x)
            first = insert('manufacturer_gross',1,10)
            select(first)
            r = bridge.reconcile(self.x)
            self.assertEqual(r['price']['net_per_pack'],['90','90'])
            self.assertEqual(r['price']['pin']['id'],first)
            self.assertEqual(r['net_revenue'],['270','270'])
            second = insert('manufacturer_gross',2,11)
            with self.assertRaises(ValueError):
                bridge.reconcile(self.x)
            select(second)
            self.assertEqual(bridge.reconcile(self.x)['price']['net_per_pack'],['100','100'])
            self.x['sku']='other'
            with self.assertRaises(ValueError):
                bridge.reconcile(self.x)


if __name__ == '__main__':
    unittest.main()
