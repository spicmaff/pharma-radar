import tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
import store, export_rights
import decision_workspace as w
import test_public_research_tools as fx

class Workspace(unittest.TestCase):
    def setUp(self):
        self.fixture=fx.PublicResearchTools()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.add=self.fixture.add
    def test_compare_same_study_latest_only(self):
        self.add(1,"one");self.add(3,"two","PHASE3")
        d=w.inventory(dict(at="2025-01-05",before="2025-01-01"))
        self.assertEqual(d["delta"]["changed"],[self.fixture.nct])
        self.assertEqual(d["records"][0]['phases'],["PHASE3"])
        self.assertNotIn(self.fixture.secret,json.dumps(d))
        self.assertEqual((d["total"],d["filled"],d["possible"]),(1,7,9))
    def test_missing_history(self):
        self.add(2,"one")
        r=w.inventory(dict(at="2025-01-01"))
        self.assertEqual(r['total'],0)
        self.assertEqual(r['possible'],0)
    def test_invalid_order_and_horizon(self):
        for x in [dict(at='2025-01-01',before='2025-01-01'),dict(at='2999-01-01'),dict(unknown=True)]:
            with self.assertRaises(ValueError):w.inventory(x)
    def test_revocation_no_fallback(self):
        self.add(1,'one');h=self.add(3,'two')
        export_rights.deny_snapshot(h,'review','test')
        self.assertEqual(w.inventory({})['total'],0)
        self.assertEqual(w.inventory({})['excluded']['withdrawn'],1)
    def test_bad_hash_excluded(self):
        h=self.add(2,'one')
        with store.db(True) as c:c.execute("UPDATE snapshot SET body=? WHERE hash=?",(b'corrupt',h))
        self.assertEqual(w.inventory({})['excluded']['source_hash_mismatch'],1)
    def test_partial_optional_fields(self):
        self.assertFalse(w._fields({'designModule':{'phases':['NA']}})['fields']['phase'])
        self.assertFalse(w._fields({'statusModule':{'startDateStruct':{'date':'2027-99'}}})['fields']['start'])
    def record(self):
        data={'demo':True}
        result=w.dispatch('portfolio',data)
        return dict(title='Срез 1',kind='portfolio',key='sample-v1',inputs=data,expected=result['hash'])
    def test_save_once_replay(self):
        self.assertEqual(w.dispatch('list',{}),[])
        a=self.record()
        r=w.dispatch('save',a)
        self.assertFalse(r['repeated'])
        self.assertTrue(w.dispatch('save',a)['repeated'])
        self.assertEqual(len(w.dispatch('list',{})),1)
        self.assertTrue(w.dispatch('replay',dict(id=r['id']))['match'])
        with self.assertRaises(store.Conflict):w.dispatch('save',dict(a,title='Иной срез'))
    def test_stale_or_changed(self):
        a=self.record()
        with self.assertRaises(store.Conflict):w.dispatch('save',dict(a,expected='0'*64))
        w.dispatch('save',a)
        with store.db(True) as c:c.execute("UPDATE decision_trace SET title='changed'")
        with self.assertRaises(store.Conflict):w.dispatch('replay',dict(id=1))
    def test_engine_drift_is_visible(self):
        w.dispatch('save',self.record())
        with patch.object(w,'engine',return_value='upgrade'):
            self.assertFalse(w.dispatch('replay',dict(id=1))['same_engine'])
    def test_invalid_kind(self):
        with self.assertRaises(ValueError):w.calculate('other',{})
        with self.assertRaises(KeyError):w.dispatch('unknown',{})



    def test_capacity_saturation_does_not_reorder_joint_scenarios(self):
        from portfolio_frontier import analyze
        a={'id':'A','eligible':True,'low':4,'base':12,'high':5,'budget':1,'capacity':1}
        b=dict(a,id='B',low=6,base=8,high=9)
        inputs=dict(basis='demand_scenarios',assume_additive=True,projects=[a,b],baseline=[],budget=1,capacity=1)
        result=analyze(inputs)
        self.assertEqual([x['optimal']['selected'] for x in result['scenarios']],[['B'],['A'],['B']])
        self.assertEqual(result['robustness']['box_max_regret'],5)
        self.assertEqual(result['robustness']['max_regret'],4)
        with self.assertRaises(ValueError):analyze(dict(inputs,basis='submitted'))
