import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import store
import factory
import module_versions
import evidence_chain as chain
import economics_ext


def scope(territory='RU'):
    return dict(asset_id='test',site='unknown',indication='research',population='adults',horizon='2027',company='study',company_version='1',route='license_import',territory=territory)


class EvidenceRevisions(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pa=patch.object(store,'DATA',Path(tmp.name));pa.start();self.addCleanup(pa.stop)
        store.init()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES('test','test','{}')")
            chain.init(c)

    def bind(self,value,**kwargs):
        return chain.bind(dict(asset_id='test',request_id=store.uid(),target='price',unit='RUB/pack',kind='assumption',reason='fictional input',value=value,**kwargs))['id']

    def calc(self,bid,**kwargs):
        return chain.save_calculation(dict(asset_id='test',request_id=store.uid(),binding_ids=[bid],**kwargs),economics_ext.economic_case)['id']

    def test_scoped_updates_and_explicit_recalculation(self):
        price=self.bind(40000,assessment_scope=scope())
        other=self.bind(15000,assessment_scope=scope('JP'))
        jp_calc=self.calc(other,assessment_scope=scope('JP'))
        with self.assertRaises(store.Conflict):self.bind(20000,previous_id=other,assessment_scope=scope())
        jan=self.calc(price,assessment_scope=scope())
        self.bind(30000,previous_id=price,assessment_scope=scope())
        args=dict(asset_id='test',calculation_id=jan)
        p=chain.recalculate(args,economics_ext.economic_case)
        self.assertEqual(p['status'],'preview')
        self.assertEqual(p['old_summary']['revenue_y1_rub'],22800000)
        self.assertEqual(p['new_summary']['revenue_y1_rub'],17100000)
        save=dict(args,accept_changes=True,request_id=store.uid())
        r=chain.recalculate(save,economics_ext.economic_case)
        self.assertEqual(r,chain.recalculate(save,economics_ext.economic_case))
        self.assertEqual(r['calculation_id'],chain.recalculate(dict(save,request_id=store.uid()),economics_ext.economic_case)['calculation_id'])
        with store.db() as c:
            self.assertEqual(chain.state_of(c,jan),'stale')
            self.assertEqual(chain.state_of(c,jp_calc),'conditional')
            self.assertEqual(chain.state_of(c,r['calculation_id']),'conditional')

    def test_bounds_and_unknown_probabilities_remain_after_refresh(self):
        data=dict(asset_id='test',total=1000,tested=500,positive=150,perfect_test=True,year=2027,reason='hypothetical',request_id=store.uid())
        first=chain.save_cohort(data)
        calc=self.calc(first['binding_id'],inputs={'ledger_preset':'illustrative'})
        first_bounds=chain.recalculate(dict(asset_id='test',calculation_id=calc),economics_ext.economic_case)['old_bounds']
        with store.db() as c:
            record=json.loads(chain.scoped(c,'test',calc)['body'])
            self.assertEqual(len(record['endpoint_ledgers']),2)
        later=chain.save_cohort(dict(data,positive=200,previous_id=first['id'],request_id=store.uid()))
        got=chain.recalculate(dict(asset_id='test',calculation_id=calc,accept_changes=True,request_id=store.uid()),economics_ext.economic_case)
        self.assertEqual(got['changed_inputs'][0]['after'],later['bounds'])
        self.assertNotEqual(first_bounds,got['new_bounds'])
        self.assertIsNone(got['new_summary']['revenue_y1_rub'])

    def test_alternate_admitted_support_then_invalidation_and_scope_review(self):
        with store.db(True) as c:
            nodes=[store.snapshot(c,'test','test','https://example.invalid/'+u,u.encode(),'text/plain',{})[0] for u in ['a','b']]
            p=chain.node(c,'test','ClaimVersion','lab','observed',{'scope':{'population':'A'}},'accepted',[('s:'+i,'support') for i in nodes])
            calc=chain.node(c,'test','Calculation','calculation','calculation',{},'conditional',[(p,'derived_from')])
            store.snapshot(c,'test','test','https://example.invalid/a',b'new-a','text/plain',{})
            self.assertEqual(chain.state_of(c,p),'accepted')
            instant=store.now()
            store.snapshot(c,'test','test','https://example.invalid/b',b'new-b','text/plain',{})
            self.assertEqual(chain.state_of(c,p),'stale')
            self.assertEqual(chain.state_of(c,calc),'stale')
            self.assertEqual(chain.state_of(c,calc,instant),'conditional')
            # Identical A→B→A bytes reactivate the source; old decisions remain stale.
            same,created=store.snapshot(c,'test','test','https://example.invalid/a',b'a','text/plain',{})
            self.assertEqual(same,nodes[0]);self.assertFalse(created)
            self.assertEqual(chain.source_status(c,same,store.now()),'archived')
            self.assertEqual(chain.state_of(c,calc),'stale')
            fresh=chain.node(c,'test','ClaimVersion','observed','observed',{'scope':{'population':'A'}},'accepted',[('s:'+same,'support')])
        rr=chain.scope_review({'asset_id':'test','claim_id':fresh,'corrected_scope':{'population':'B'},'reason':'wrong population','request_id':store.uid()})
        self.assertEqual(rr['status'],'proposed')
        with store.db() as c:self.assertEqual(chain.state_of(c,fresh),'contested')

    def test_link_does_not_verify_changed_statement_or_replaced_bytes(self):
        entry={'url':'https://example.invalid','text':'Scoped result'}
        obs=dict(url=entry['url'],hash='original',captured='1')
        manifest={'test':[{'statement_hash':store.sha(store.dump(entry).encode()),'source_hash':'original'}]}
        with patch.object(store,'curated_source_manifest',return_value=manifest):
            self.assertTrue(store.evidence_projection('test',[entry],[obs])[0]['verified'])
            self.assertFalse(store.evidence_projection('test',[dict(entry,text='altered')],[obs])[0]['verified'])
            self.assertFalse(store.evidence_projection('test',[entry],[obs,dict(obs,captured='2',hash='other')])[0]['verified'])
            self.assertTrue(store.evidence_projection('test',[entry],[dict(obs,last_seen='3'),dict(obs,captured='2',hash='other')])[0]['verified'])


class FactoryPromotion(unittest.TestCase):
    def test_dimensional_contract_review_and_rollback(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(factory,'ROOT',Path(temp)):
            spec=json.loads(Path(__file__).with_name('example_spec.json').read_text())
            spec.update(family='package_margin',module='package_margin_one',unit='RUB/pack',contract={'input_units':{'price':'RUB/pack','cost':'RUB/pack'},'output_unit':'RUB/pack'})
            bad=copy.deepcopy(spec);bad['contract']['input_units']['price']='person'
            with self.assertRaises(ValueError):factory.submit_custom(bad)
            digests=[]
            for module in ('package_margin_one','package_margin_two'):
                spec['module']=module
                factory.submit_custom(spec);self.assertTrue(factory.work())
                report=module_versions.releases()
                version=next(v for v in report['versions'] if v['module']==module)
                self.assertEqual(version['review']['unit_status'],'verified');self.assertGreater(version['review']['tested'],5)
                digests.append(version['hash'])
            def assign(digest,previous):
                return module_versions.activate(dict(family='package_margin',hash=digest,previous_hash=previous,reason='reference release',request_id=store.uid()))
            a,b=digests
            assign(a,None);assign(b,a)
            with self.assertRaises(store.Conflict):assign(a,a)
            assign(a,b)
            result=module_versions.by_version(dict(family='package_margin',values={'price':4,'cost':5}))
            self.assertEqual((result['hash'],result['value'],result['unit']),(a,-1,'RUB/pack'))
            self.assertEqual(len(module_versions.releases()['history']),3)
            self.assertEqual(module_versions.by_version(dict(hash=b,values={'price':4,'cost':5}))['hash'],b)

if __name__=='__main__':unittest.main()
