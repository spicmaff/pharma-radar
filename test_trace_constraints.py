import unittest
import test_route_scenarios as fx
import decision_workspace as w
from unittest.mock import patch
class TraceConstraints(unittest.TestCase):
    def setUp(self):
        self.ctx=fx.RouteScenarios()
        self.ctx.setUp()
        self.addCleanup(self.ctx.doCleanups)
    def bridge(self,**kwargs):
        inputs=dict(asset_id='case',inputs=dict(self.ctx.x,**kwargs))
        result=w.dispatch('routes',inputs)
        rec=w.dispatch('save',dict(kind='routes',title='Тест',inputs=inputs,key='review-run',expected=result['hash']))
        return w.dispatch('bridge',dict(ids=[rec['id']],budget=100,capacity=500,scenario='base',confirmed=True))
    def test_external_alternative(self):
        with self.assertRaisesRegex(ValueError,'порог'):self.bridge(outside_option_rub=100000000)
    def test_missing_hurdle(self):
        with self.assertRaisesRegex(ValueError,'порог'):self.bridge(hurdle_rub=None)
    def test_binding_hurdle(self):
        with self.assertRaisesRegex(ValueError,'порог'):self.bridge(hurdle_rub=100000000)
    def test_derived_metrics_in_signature(self):
        result=w.dispatch('routes',dict(asset_id='case'))
        result['output']['joint']['evpi_rub']=11112222
        self.assertNotEqual(w.digest('routes',result['output']),result['hash'])
    def test_nested_and_tampered_link(self):
        port=self.bridge()
        req=port['output']['lineage']
        rec=w.dispatch('save',dict(kind='portfolio',title='Тест',inputs=req,key='review-portfolio',expected=port['hash']))
        self.assertTrue(w.dispatch('replay',dict(id=rec['id']))['match'])
        req['pins'][0]['hash']='000'
        with self.assertRaises(w.store.Conflict):w.calculate('portfolio',req)
        req['linked']['ids']=[rec['id']]
        with self.assertRaisesRegex(ValueError,'версии маршрутов'):w.calculate('portfolio',req)
    def test_history_requires_previous_date(self):
        with patch('run_evidence.local_context',side_effect=ValueError('Нет проверенного архивного снимка')) as ctx:
            groups=w.dispatch('history',{})['groups']
        self.assertEqual(ctx.call_count,4)
        import datetime as dt
        for group in groups.values():
            for r in group['rows']:
                if r['status']=='eligible':
                    self.assertEqual(dt.date.fromisoformat(r['label']['date'])-dt.date.fromisoformat(r['replay']['at']),dt.timedelta(days=1))
                    self.assertIn(r['replay']['state'],['missing_snapshot','unmapped'])
