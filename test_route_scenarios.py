"""Distributed scenario bridge QA. All data and all runs are temporary."""
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import store
import run_core
import run_evidence
from route_scenarios import compare, example, joint_threshold, threshold_example, validate


def oracle(case,terms,discount,lag):
    """Independent per-start cash flow enumeration, including fixed-cost tail."""
    n=min(case['eligible']*case['access']*case['share']/12,terms['capacity_monthly'])
    v=-terms['upfront_rub']
    for m in range(1,25):
        v-=terms['monthly_fixed_rub']/(1+discount)**(m/12)
    for start in range(case['launch']+terms['delay_months'],13):
        for month in range(start,start+case['duration']):
            v+=n*case['price']/(1+discount)**((month+lag)/12)
            v-=n*terms['unit_cost_rub']/(1+discount)**(month/12)
    return v


class RouteScenarios(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        inst=patch.object(store,'DATA',Path(tmp.name))
        inst.start()
        self.addCleanup(inst.stop)
        store.init()
        with store.db(True) as c:
            c.execute("INSERT INTO asset(id,name,payload) VALUES('case','Test',?)",(store.dump({'indication':'I'}),))
            self.sid=store.snapshot(c,'case','expert archive','internal:agreement',b'fixture',
                                    'text/plain',{'locator':'p.3','access':'private'})[0]
        self.x=example()

    def calc(self,**kw):
        return compare(dict(asset_id='case',inputs=self.x,**kw))

    def test_calendar_oracle_all_scenarios_and_routes(self):
        r=self.calc()
        self.assertEqual([w['leaders'] for w in r['scenarios']],
                         [['license_import'],['contract_manufacture'],['license_local_manufacture']])
        self.assertFalse(r['commercial_release'])
        self.assertEqual(r['decisive_field'],'share')
        for w in r['scenarios']:
            for row in w['rows']:
                expected=oracle(self.x['cases'][w['name']],self.x['routes'][row['route']],.12,2)
                self.assertAlmostEqual(row['npv_rub'],expected,delta=.00501)
                self.assertEqual(row['monthly_npv_rub'][-1],row['npv_rub'])
                self.assertEqual(len(row['monthly_npv_rub']),25)
                self.assertAlmostEqual(row['course_packs'],row['packs_y1']+row['carry_packs'])
                self.assertIn('rights',row['unresolved'])
        base=r['scenarios'][1]['rows'][0]
        self.assertEqual((base['packs_y1'],base['course_packs'],base['carry_packs']),(570,720,150))
        self.assertEqual(r['scenarios'][1]['rows'][2]['max_upfront_vs_best_rub'],1870049.60)

    def test_threshold_packet_replays_in_real_research_kernel(self):
        r=self.calc()
        for w in r['scenarios'][:2]:
            for y in w['rows']:
                req=dict(asset_id='case',route=y['route'],mode='DEEP',budget=24,
                         threshold_assumptions=y['threshold_assumptions'],horizon='24m')
                ctx=run_evidence.local_context('case',private=True,route=y['route'],horizon='24m')
                run=run_core.create(req,ctx)
                done=run_core.advance(run['id'],100)
                self.assertEqual(done['status'],'completed')
                result=done['result']
                self.assertEqual(result['disposition'],y['engine_disposition'])
                self.assertEqual(result['domain_results']['economics']['reason'],y['threshold_status'])
                self.assertEqual(result['domain_results']['rights']['state'],'unknown')

    def test_scenario_engine_disposition_checks_same_references_as_controller(self):
        from test_run_core import fact
        original_context = run_evidence.local_context
        original_evaluate = run_evidence.evaluate

        def scoped_context(aid, **options):
            packet = original_context(aid, **options)
            scope = dict(asset_id=aid,route=options["route"],company="unspecified",site="unspecified",
                         horizon="24m",territory="RU",indication="I",population="unspecified",company_version="unspecified")
            packet["records"] = [fact(d,scope=scope,source_id=self.sid) for d in run_evidence.GATES]
            return packet

        def broken_reader(domain, data):
            result = original_evaluate(domain,data)
            if domain == "clinical":
                result["observation_ids"] = ["MISSING"]
            return result

        with patch.object(run_evidence,"local_context",side_effect=scoped_context):
            original = self.calc()["scenarios"][1]["rows"]
            candidates = {r["route"] for r in original if r["engine_disposition"] == "shortlist_for_review"}
            self.assertTrue(candidates)
            with patch.object(run_evidence,"evaluate",side_effect=broken_reader):
                revised = self.calc()["scenarios"][1]["rows"]
            for row in revised:
                if row["route"] in candidates:
                    self.assertEqual(row["engine_disposition"], "request_expert")

    def test_scenario_scope_cannot_issue_factual_approval(self):
        self.x['own_site']='unavailable'
        self.x['routes']['license_import']['mandate']='allowed'
        w=self.calc()['scenarios'][2]
        self.assertEqual(set(w['excluded']),{'license_local_manufacture','own_development'})
        self.assertEqual(w['leaders'],['contract_manufacture'])
        self.assertEqual(w['rows'][0]['disposition'],'request_expert')
        self.assertEqual(w['rows'][3]['disposition'],'excluded_under_scenario')
        self.assertIn('rights',w['rows'][0]['unresolved'])
        self.x['routes']['contract_manufacture']['mandate']='excluded'
        self.assertEqual(self.calc()['scenarios'][1]['leaders'],['license_import'])

    def test_unknown_alternative_or_fee_is_not_zero(self):
        self.x['outside_option_rub']=None
        r=self.calc()
        self.assertTrue(all(not w['leaders'] for w in r['scenarios']))
        self.assertTrue(all(row['max_upfront_vs_best_rub'] is None for w in r['scenarios'] for row in w['rows']))
        self.assertEqual(r['joint']['status'],'missing_comparator')
        self.assertFalse(r['share_frontier']['segments'])
        self.x['outside_option_rub']=0
        self.x['routes']['own_development']['upfront_rub']=None
        r=self.calc()
        self.assertTrue(all(not w['leaders'] for w in r['scenarios']))
        self.assertIsNone(r['scenarios'][1]['rows'][3]['npv_rub'])
        self.assertIsNone(r['scenarios'][1]['rows'][0]['max_upfront_vs_best_rub'])

    def test_missing_price_and_no_hurdle(self):
        self.x['cases']['BASE']['price']=None
        r=self.calc()
        self.assertFalse(r['scenarios'][1]['leaders'])
        self.assertIsNone(r['scenarios'][1]['rows'][0]['monthly_npv_rub'])
        self.assertIsNone(r['joint']['evpi_rub'])
        self.x=example()
        self.x['hurdle_rub']=None
        self.assertEqual(self.calc()['scenarios'][1]['missing'],['hurdle'])

    def test_hurdle_zero_volume_and_ties(self):
        self.x['hurdle_rub']=100_000_000
        r=self.calc()
        self.assertTrue(all(w['leaders']==['outside'] for w in r['scenarios']))
        self.assertEqual(r['scenarios'][1]['rows'][0]['disposition'],'defer_route_under_scenario')
        self.x=example()
        for key,t in self.x['routes'].items():
            t.update(upfront_rub=0,monthly_fixed_rub=0,capacity_monthly=0)
        w=self.calc()['scenarios'][1]
        self.assertEqual(len(w['leaders']),5)
        self.assertIsNone(w['rows'][0]['break_even_net_price_rub'])
        self.assertEqual(w['rows'][0]['npv_rub'],0)

    def test_evpi_weights_and_regret(self):
        self.assertIsNone(self.calc()['joint']['evpi_rub'])
        self.x['probabilities']=dict(LOW=.25,BASE=.5,HIGH=.25)
        r=self.calc()
        js=r['joint'];ws=r['scenarios']
        m=[w['values_rub'] for w in ws]
        oracle=sum(p*max(y.values()) for p,y in zip((.25,.5,.25),m))
        first=max((m[0][k]+2*m[1][k]+m[2][k])/4 for k in m[0])
        self.assertAlmostEqual(js['evpi_rub'],oracle-first,delta=.0051)
        self.assertEqual(js['minimax_regret'],['license_local_manufacture'])
        self.assertFalse(js['robust_leaders'])
        self.assertTrue(all(t['min_rub']==min(t['delta_rub']) and t['max_rub']==max(t['delta_rub']) for t in js['pairs']))
        self.x['probabilities']=dict(LOW=0,BASE=1,HIGH=0)
        self.assertEqual(self.calc()['joint']['evpi_rub'],0)

    def test_share_frontier_matches_direct_grid(self):
        for floor in (0,9_000_000):
            self.x['hurdle_rub']=floor
            seg=self.calc()['share_frontier']['segments']
            self.assertEqual(seg[0]['from_share'],0)
            self.assertEqual(seg[-1]['to_share'],1)
            for i in range(100):
                t=(i+.57)/100
                vals={k:oracle(dict(self.x['cases']['BASE'],share=t),spec,.12,2)
                      for k,spec in self.x['routes'].items()}
                expected=max(vals,key=vals.get) if max(vals.values())>=floor else 'outside'
                self.assertEqual([s['leaders'] for s in seg if s['from_share']<t<s['to_share']],[[expected]])

    def test_threshold_fixture_and_dependent_pairs(self):
        r=threshold_example()
        self.assertEqual([v['result']['interval'] for v in r['rectangles']],[[-15,60],[0,39],[28.8,39]])
        self.assertEqual(r['rectangles'][2]['result']['max_guaranteed_upfront_mrub'],63.8)
        self.assertEqual(r['paired']['interval'],[32,35.6])
        self.assertEqual(r['paired']['delta_interval'],[3.6,4.0])
        self.assertEqual(r['paired']['max_upfront_vs_best_mrub'],63.6)
        unpaired=joint_threshold([[16,7,None],[17,6.8,32]],60,20,25)
        self.assertEqual(unpaired['comparison_status'],'unknown_alternative')
        self.assertIsNone(unpaired['max_upfront_vs_best_mrub'])
        self.assertIsNone(unpaired['delta_interval'])
        self.assertEqual(unpaired['max_upfront_vs_threshold_mrub'],67)

    def test_nonfinite_unknown_scope_and_invalid_input(self):
        for vals in (dict(annual_discount=True),dict(hurdle_rub=float('nan')),
                     dict(collection_lag_months=3.0),dict(outside_option_rub=-1),
                     dict(probabilities=dict(LOW=.2,BASE=.3,HIGH=.9)),dict(before_approval=True),
                     dict(own_site='cleared'),dict(annual_discount=10**3000)):
            with self.assertRaises(ValueError):
                validate(dict(example(),**vals))
        for bad in ({'asset_id':'case','evidence':{}},{'asset_id':'case','inputs':{}},
                    {'asset_id':'case','inputs':None},{'asset_id':'case','cutoff':'2020-03-01'},
                    {'asset_id':[]},{'asset_id':'case','company':'\n'}):
            with self.assertRaises(ValueError):
                compare(bad)
        with self.assertRaises(KeyError):
            compare({'asset_id':'absent'})
        self.x['cases']['LOW']['price']=float('inf')
        with self.assertRaises(ValueError):
            self.calc()

    def test_receipt_repeatable_scope_and_read_only(self):
        with store.db() as c:
            before='\n'.join(c.iterdump())
        first=compare({'asset_id':'case'})
        second=self.calc()
        self.assertEqual(first,second)
        self.assertEqual(first['basis'],'illustrative')
        self.assertEqual(first['receipt_sha256'],run_evidence.fingerprint({k:v for k,v in first.items() if k!='receipt_sha256'}))
        self.assertEqual(json.loads(store.dump(first)),first)
        self.assertNotIn('internal:agreement',store.dump(first))
        self.x['routes']['contract_manufacture']['upfront_rub']+=1000000
        update=self.calc()
        self.assertEqual(update['basis'],'operator_scenario')
        self.assertEqual(update['scenarios'][1]['leaders'],['license_local_manufacture'])
        self.assertNotEqual(update['receipt_sha256'],first['receipt_sha256'])
        with store.db() as c:
            self.assertEqual(before,'\n'.join(c.iterdump()))

    def test_adverse_review_is_scoped_to_company_and_route(self):
        import discovery_ext
        with store.db() as c:
            src=dict(c.execute("SELECT id,hash,url FROM observation WHERE id=?",(self.sid,)).fetchone())
        e=dict(asset='case',company='Company',territory='RU',indication='I',route_id='license',requirement='rights',
               assessment='adverse',source_id=self.sid,locator='p.3',expert='fixture',role='legal review',
               effective_from='2024-01-01',expires='2099-01-01',note='Explicit negative test record.')
        store.edit('case',2,'route_evidence',discovery_ext.validate_route_evidence({'id':'case','sources':[src]},e),'test')
        reviewed=self.calc(company='Company')['scenarios'][0]
        self.assertEqual(reviewed['leaders'],['outside'])
        self.assertEqual(reviewed['rows'][0]['disposition'],'defer_pending_expert')
        self.assertEqual(reviewed['excluded'],{'license_import':['rights']})
        self.assertEqual(self.calc(company='Other')['scenarios'][0]['leaders'],['license_import'])

    def test_withdrawal_does_not_restore_identity(self):
        import evidence_chain
        with store.db(True) as c:
            evidence_chain.init(c)
            c.execute('INSERT INTO knowledge_source_state VALUES(?,?,?,?)',(self.sid,store.now(),'withdrawn','fixture'))
        r=self.calc()
        self.assertEqual(r['observed']['source_count'],0)
        self.assertEqual(r['observed']['states']['license_import']['identity'],'unknown')
        self.assertIn('identity',r['scenarios'][1]['rows'][0]['unresolved'])
        self.assertFalse(r['commercial_release'])


if __name__=='__main__':
    unittest.main()

