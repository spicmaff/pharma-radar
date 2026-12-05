import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import economics_ext
import evidence_chain as chain
import linked_portfolio as portfolio
import store


class LinkedPortfolio(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(store, 'DATA', Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        store.init()
        with store.db(True) as c:
            for a in ('a','b','c'):
                c.execute('INSERT INTO asset(id,name,payload) VALUES(?,?,?)',(a,a,'{}'))
            chain.init(c)

    def calc(self, asset='a', case='A', scope_overrides=None, binding=None, scoped=True, **inputs):
        scope = dict(asset_id=asset, territory='RU', company='operator', company_version='v1',
                     indication='test', population='adults', route='import', site='unknown', horizon='2027')
        scope.update(scope_overrides or {})
        defaults = dict(case_id=case, price=10, launch=1, duration=1, share=1, access=1,
                        packs=1, horizon_months=12, start_year=2027, finance=dict(unit_cost_rub=0,
                        monthly_fixed_rub=0, upfront_rub=0, annual_discount=0, collection_lag_months=0))
        if case == 'C':
            defaults.update(population=12, tested=6, positive=6)
        else:
            defaults['eligible'] = 12
        if binding:
            defaults.pop('price')
        defaults.update(inputs)
        return chain.save_calculation(dict(asset_id=asset, request_id=store.uid(), inputs=defaults,
                                      assessment_scope=scope if scoped else None,
                                      binding_ids=[binding] if binding else []), economics_ext.economic_case)['id']

    def spec(self, *ids):
        return dict(resources=[dict(id='cash',unit='RUB',limit=10),
                               dict(id='staff',unit='FTE-month',limit=3)],
                    options=[dict(calculation_id=i,demand={'cash':1,'staff':1}) for i in ids],
                    assume_additive=True)

    def test_pinned_A_B_C_projection(self):
        a,b,c = self.calc(),self.calc('b','B',scenario='HIGH'),self.calc('c','C')
        rows = {r['id']:r for r in portfolio.dispatch('candidates',{})['candidates']}
        self.assertEqual(rows[a]['npv_bounds'],['120','120'])
        self.assertEqual(rows[b]['npv_bounds'],['120','120'])
        self.assertEqual(rows[c]['npv_bounds'],['60','120'])
        self.assertEqual(rows[c]['npv_source'],'identification_bounds.npv_rub')
        r = portfolio.dispatch('evaluate',self.spec(a,b,c))
        self.assertEqual(r['status'],'conditional')
        self.assertEqual(r['best'],[dict(ids=sorted([a,b,c]),lower='300',upper='360')])
        self.assertEqual(next(x for x in r['combinations'] if not x['ids'])['used'],{'cash':'0','staff':'0'})

    def test_delivery_cashflows_override_calendar_and_no_nonlinear_bounds(self):
        def orders(n):
            return dict(orders_packs=[n]*12, opening_customer_stock_packs=0, delivery_lag_months=0,
                        opening_due_packs=[0]*12, capacity_packs=[100]*12,
                        order_basis='firm_orders', evidence_ref='controlled fixture')
        base = self.calc()
        zero = self.calc('b',procurement=orders(0))
        positive = self.calc('c','B',procurement=orders(2))
        nonlinear = self.calc('c','C',procurement=orders(2))
        rows = {r['id']:r for r in portfolio.dispatch('candidates',{})['candidates']}
        with store.db() as c:
            z = json.loads(chain.scoped(c,'b',zero)['body'])
            n = json.loads(chain.scoped(c,'c',nonlinear)['body'])
        self.assertEqual(z['summary']['npv_rub'],120)
        self.assertEqual(z['ledger_summary']['npv_rub'],0)
        self.assertEqual(rows[zero]['npv_bounds'],['0','0'])
        self.assertEqual(rows[positive]['npv_bounds'],['240','240'])
        self.assertEqual(rows[positive]['npv_source'],'ledger_summary.npv_rub')
        self.assertEqual(rows[positive]['valuation_scope'],'conditional_delivery_cashflows')
        mixed = portfolio.dispatch('evaluate',self.spec(base,positive))
        self.assertEqual((mixed['status'],mixed['best'],mixed['valuation_scope']),('incomparable',[],'mixed'))
        conditional = portfolio.dispatch('evaluate',self.spec(zero,positive))
        self.assertEqual(conditional['status'],'conditional')
        self.assertEqual({tuple(r['ids']) for r in conditional['best']},{(positive,),tuple(sorted([zero,positive]))})
        self.assertEqual(len(n['endpoint_ledgers']),2)
        self.assertEqual(n['identification_bounds']['npv_rub'],[60,120])
        self.assertFalse(rows[nonlinear]['eligible'])
        self.assertIsNone(rows[nonlinear]['npv_bounds'])
        self.assertIn('extended_ledger_bounds_unidentified',rows[nonlinear]['reasons'])
        self.assertIn('unknown_npv',rows[nonlinear]['reasons'])
        incom = portfolio.dispatch('evaluate',self.spec(nonlinear))
        self.assertEqual((incom['status'],incom['best']),('incomplete',[]))

    def test_incomparable_intervals_preserve_no_invest_and_ties(self):
        a,c = self.calc(price=7.5),self.calc('c','C')
        args = self.spec(a,c)
        for o in args['options']:
            o['exclusion_group'] = 'one_route'
        r = portfolio.dispatch('evaluate',args)
        self.assertEqual(r['status'],'indeterminate')
        self.assertEqual(r['best'],[])
        self.assertEqual({tuple(x['ids']) for x in r['possible_best']},{(a,),(c,)})
        b = self.calc('b','B',price=7.5)
        args['options'][1]['calculation_id'] = b
        r = portfolio.dispatch('evaluate',args)
        self.assertEqual({tuple(x['ids']) for x in r['best']},{(a,),(b,)})
        negative = self.calc('b',price=0,finance=dict(unit_cost_rub=0,monthly_fixed_rub=0,
                                                     upfront_rub=1,annual_discount=0,collection_lag_months=0))
        self.assertEqual(portfolio.dispatch('evaluate',self.spec(negative))['best'],
                         [dict(ids=[],lower='0',upper='0')])

    def test_partial_identification_shared_option_cancels(self):
        a,c = self.calc(price=.25),self.calc('c','C')
        result = portfolio.dispatch('evaluate',self.spec(a,c))
        self.assertEqual(result['best'],[dict(ids=sorted([a,c]),lower='63',upper='123')])

    def test_capacity_asset_overlap_unknown_and_units(self):
        a,b,alt = self.calc(),self.calc('b'),self.calc('a','B')
        args = self.spec(a,b,alt)
        args['resources'][1]['limit'] = '0.20'
        for o in args['options']:
            o['demand']['staff'] = '.100000000000000001'
        rows = portfolio.dispatch('evaluate',args)['combinations']
        self.assertIn('resource_limit:staff',next(r['reasons'] for r in rows if set(r['ids'])=={a,b}))
        self.assertIn('same_asset:a',next(r['reasons'] for r in rows if set(r['ids'])=={a,alt}))
        args['options'][0]['demand'].pop('staff')
        r = portfolio.dispatch('evaluate',args)
        self.assertEqual((r['status'],r['best']),('incomplete',[]))
        self.assertIsNone(next(x['feasible'] for x in r['combinations'] if x['ids']==[a]))
        args['options'][0]['demand']['staff'] = dict(value=1,unit='people')
        with self.assertRaises(ValueError):
            portfolio.dispatch('evaluate',args)
        for n in ('-1','1e9999','NaN','Infinity',True):
            args['options'][0]['demand']['staff'] = n
            with self.assertRaises(ValueError):
                portfolio.dispatch('evaluate',args)

    def test_read_only_snapshot_before_setup_and_under_writer(self):
        with store.db(True) as c:
            c.execute('DROP TABLE knowledge_node')
        self.assertEqual(portfolio.dispatch('history',{}),{'portfolios':[]})
        self.assertEqual(portfolio.dispatch('candidates',{}),{'candidates':[]})
        self.assertEqual(portfolio.dispatch('evaluate',self.spec('absent-id'))['status'],'incomplete')
        with store.db() as c:
            self.assertFalse(portfolio.has_table(c, 'linked_portfolio_version'))
            self.assertFalse(portfolio.has_table(c, 'knowledge_node'))
        with store.db(True) as c:
            portfolio.init(c)
        a = self.calc()
        with store.db(True) as writer:
            chain.invalidate(writer,a,'uncommitted')
            self.assertTrue(portfolio.dispatch('candidates',{})['candidates'][0]['eligible'])
            self.assertEqual(portfolio.dispatch('evaluate',self.spec(a))['status'],'conditional')
            self.assertEqual(portfolio.dispatch('history',{})['portfolios'],[])
        self.assertEqual(portfolio.dispatch('evaluate',self.spec(a))['status'],'incomplete')

    def test_two_resources_with_exponents_and_implicit_unknown(self):
        a,b = self.calc(),self.calc('b')
        args = self.spec(a,b)
        args['resources'][0]['limit'] = '2e-6'
        args['resources'][1]['limit'] = '2E+8'
        for option in args['options']:
            option['demand'] = {'cash':'1e-6','staff':'1E8'}
        exact = portfolio.dispatch('evaluate',args)
        self.assertEqual(exact['best'][0]['ids'],sorted([a,b]))
        self.assertEqual(exact['combinations'][-1]['used'],{'cash':'0.000002','staff':'200000000'})
        args['options'][0]['demand']['cash'] = '1.00000000000000001e-6'
        exceeded = portfolio.dispatch('evaluate',args)
        self.assertEqual(exceeded['combinations'][-1]['reasons'],['resource_limit:cash'])
        del args['options'][0]['demand']['staff']
        incomplete = portfolio.dispatch('evaluate',args)
        self.assertEqual((incomplete['status'],incomplete['best']),('incomplete',[]))
        unknown = next(x for x in incomplete['combinations'] if x['ids']==[a])
        self.assertEqual((unknown['used']['staff'],unknown['feasible']),(None,None))

    def test_substantive_scope_is_required(self):
        for key in ('indication','population','route'):
            for unknown in ('UNKNOWN','не указано'):
                a = self.calc(scope_overrides={key:unknown})
                r = portfolio.dispatch('evaluate',self.spec(a))
                self.assertEqual((r['status'],r['best']),('incomplete',[]))
                self.assertIn('missing_scope',r['option_reasons'][a])

    def test_no_vacuous_optimum_when_data_missing(self):
        unknown = self.calc('c','C',ledger_preset='illustrative',finance=None)
        with store.db() as c:
            payload = json.loads(chain.scoped(c,'c',unknown)['body'])
            self.assertEqual(len(payload['endpoint_ledgers']),2)
        args = self.spec(unknown)
        c = portfolio.dispatch('candidates',{})['candidates'][0]
        self.assertIn('unknown_npv',c['reasons'])
        self.assertIsNone(c['npv_bounds'])
        self.assertEqual(portfolio.dispatch('evaluate',args)['best'],[])
        for arg in [dict(self.spec(self.calc()),assume_additive=False),self.spec('absent'),
                    self.spec(self.calc(scoped=False)),self.spec(self.calc(scope_overrides={'company':'unknown'}))]:
            self.assertEqual(portfolio.dispatch('evaluate',arg)['status'],'incomplete')
            with self.assertRaises(store.Conflict):
                portfolio.dispatch('save',arg)

    def test_scope_and_finance_are_pinned(self):
        a = self.calc()
        for changed in [dict(scope_overrides={'company_version':'v2'}),dict(scope_overrides={'territory':'US'}),
                        dict(horizon_months=24),dict(start_year=2028),dict(finance='illustrative')]:
            b = self.calc('b',**changed)
            r = portfolio.dispatch('evaluate',self.spec(a,b))
            self.assertEqual((r['status'],r['best']),('incomparable',[]))
            self.assertEqual(r['combinations'][-1]['lower'],None)

    def test_receipt_concurrency_and_read_time_staleness(self):
        def bind(value, previous=None):
            return chain.bind(dict(asset_id='a',request_id=store.uid(),target='price',unit='RUB/pack',
                              kind='assumption',reason='fictional',value=value,previous_id=previous))['id']
        first = bind(10)
        a = self.calc(binding=first)
        args = self.spec(a)
        preview = portfolio.dispatch('evaluate',args)
        args.update(version_receipt=preview['version_receipt'],request_id='one')
        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = list(pool.map(lambda _:portfolio.dispatch('save',args),range(2)))
        self.assertEqual(writes[0],writes[1])
        fresh = portfolio.dispatch('history',{})['portfolios']
        self.assertEqual(len(fresh),1)
        self.assertEqual(fresh[0]['current_status'],'current')
        changed = copy.deepcopy(args)
        changed['resources'][0]['limit'] += 1
        with self.assertRaises(store.Conflict):
            portfolio.dispatch('save',changed)
        bind(20,first)
        self.assertEqual(portfolio.dispatch('save',args),writes[0])
        with self.assertRaises(store.Conflict):
            portfolio.dispatch('save',dict(args,request_id='two'))
        stale = portfolio.dispatch('history',{})['portfolios'][0]
        self.assertEqual((stale['current_status'],stale['changed_ids']),('stale',[a]))
        self.assertEqual((stale['saved_status'],stale['best']),('conditional',preview['best']))
        with store.db() as c:
            self.assertEqual(json.loads(c.execute('SELECT result FROM linked_portfolio_version').fetchone()[0]),writes[0])

    def test_method_change_and_no_invest_empty(self):
        a = self.calc()
        portfolio.dispatch('save',self.spec(a))
        self.assertEqual(portfolio.dispatch('evaluate',self.spec())['best'],[dict(ids=[],lower='0',upper='0')])
        with patch.object(chain,'method_pin',return_value={'sha256':'f'*64}):
            self.assertEqual(portfolio.dispatch('evaluate',self.spec(a))['status'],'incomplete')
            self.assertEqual(portfolio.dispatch('history',{})['portfolios'][0]['current_status'],'stale')


if __name__ == '__main__':
    unittest.main()
