"""Ordinary async question ledger with deterministic, public-format source responses."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import decision_hub as hub
import query_engine
import store
from test_research_context import END,NCT,TARGET,event,example,industry,literature,registry


def first_pass(name,ncts,conditions,end,**options):
    return dict(literature(name,ncts,conditions,end),search=dict(cutoff=end,stages=[dict(status='ok')],complete=True,truncated=False))


def add_report(papers,scope,clinical,*,gap):
    nct=gap['nct']
    row=dict(id='pubmed-123',pmid='123',date='2026-07-01',url='https://pubmed.ncbi.nlm.nih.gov/123/',
             title='Controlled test report',matched_ncts=[nct],relationship='primary_candidate',population_scope='matched',
             individual_effect_verified=False,outcome_signal='unclassified')
    return dict(deepcopy(papers),status='ok',papers=[row],sources=[row],metrics=dict(linked=1),
                deepening=dict(status='found',requests=1,new_refs=1,source_ids=[row['id']],reason='targeted_protocol_query'))


class CandidateDepth(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ema=patch('decision_eu_registry.assess',return_value=dict(status='no_exact_match',records=[],text='Проверена выдача EMA.',sources=[],metrics=dict(matches=0,scanned=1)))
        ema.start();self.addCleanup(ema.stop)
        for obj,key,value in [(store,'DATA',Path(temp.name)),(hub,'ROOT',Path(temp.name)/'decisions-v5')]:
            p=patch.object(obj,key,value);p.start();self.addCleanup(p.stop)

    def test_paired_fast_full_adapt_and_recompute(self):
        for mode,run_id in [('fast','a'*32),('full','b'*32)]:
            x=dict(example(),id=run_id,speed=mode,items=[event(0,TARGET)])
            query_engine.save(x)
            with self.subTest(mode=mode),patch('decision_papers.analyze',side_effect=first_pass), \
                 patch('decision_hub.getstudy',side_effect=registry),patch('decision_industry.analyze',side_effect=industry) as market, \
                 patch('decision_lit_search.deepen',side_effect=add_report) as follow:
                hub.dispatch('status',dict(id=run_id));hub.JOBS[run_id].result(timeout=30)
                state=hub.dispatch('status',dict(id=run_id));self.assertEqual((state['state'],state['done']),('done',1))
                card=hub.dispatch('card',dict(id=run_id,key=state['rows'][0]['key']))
                plan=card['research_plan'];self.assertEqual(len(plan['model']['calls']),0)
                self.assertEqual(state['source_health']['research_depth'][mode],1)
                if mode=='fast':
                    follow.assert_not_called();self.assertEqual(plan['stop']['code'],'fast_mode')
                    self.assertNotIn('quantitative_analysis',card)
                else:
                    self.assertGreaterEqual(follow.call_count,1);self.assertLessEqual(follow.call_count,2);market.assert_called_once()
                    self.assertIn('eu_regulatory',card['industry'])
                    invoked=next(s for s in plan['steps'] if s['tool']=='focused_literature')
                    self.assertEqual((invoked['gap'],invoked['status'],invoked['result']['source_ids']),('primary_publication','found',['pubmed-123']))
                    self.assertIn('pubmed-123',[p['id'] for p in card['papers']['papers']])
                    check=next(c for c in card['checks'] if c['stage']=='Статья и выбранный протокол')
                    self.assertTrue(check['passed'])
                    self.assertNotIn('primary_publication',[g['code'] for g in plan['remaining']])
                    self.assertIn('clinical',card['quantitative_analysis'])
                    self.assertEqual(hub.dispatch('report',dict(id=run_id))['cards'][0]['trace'],card['trace'])

    def test_unavailable_registry_uses_local_version_and_revises_dossier(self):
        import json
        from test_protocol_authenticity import source
        store.init()
        raw=source(NCT[0],'This study tests a hypothesis.')
        body=json.dumps(raw).encode();sha=store.sha(body)
        with store.db(True) as db:
            db.execute("INSERT INTO asset(id,name,payload) VALUES('sample','Candidate','{}')")
            db.execute("INSERT INTO snapshot VALUES(?,?,?)",(sha,body,'application/json'))
            db.execute("INSERT INTO observation VALUES(?,?,?,?,?,?,?)",('src','sample','ClinicalTrials.gov','https://clinicaltrials.gov/study/'+NCT[0],sha,END+'T12:00:00Z','{}'))
        x=dict(example(),id='d'*32,items=[event(0,TARGET)])
        query_engine.save(x)
        with patch('decision_hub.getstudy',return_value=dict(nct=NCT[0],error='No response')), \
             patch('decision_papers.analyze',side_effect=literature),patch('decision_industry.analyze',side_effect=industry):
            hub.dispatch('status',dict(id=x['id']));hub.JOBS[x['id']].result(timeout=30)
        status=hub.dispatch('status',dict(id=x['id']))
        self.assertEqual(status['done'],1)
        card=hub.dispatch('card',dict(id=x['id'],key=status['rows'][0]['key']))
        self.assertEqual(card['research_scope']['cohort_status'][NCT[0]],'in_scope')
        step=next(s for s in card['research_plan']['steps'] if s['tool']=='registry_archive')
        self.assertEqual((step['status'],step['result']['sha256']),('found',sha))
        self.assertTrue(card['evidence']['claims'])
        from decision_depth import archive
        self.assertIsNone(archive(NCT[0],'2026-01-01'))

    def test_skipped_action_has_no_read_and_no_recalculation(self):
        x=dict(example(),id='1'*32,items=[event(0,TARGET)])
        query_engine.save(x)
        def skipped(papers,scope,clinical,*,gap):
            return dict(papers,deepening=dict(status='skipped',reason='no_distinct_query',requests=0,cache_hits=0,new_refs=0))
        with patch('decision_papers.analyze',side_effect=first_pass),patch('decision_hub.getstudy',side_effect=registry), \
             patch('decision_industry.analyze',side_effect=industry),patch('decision_lit_search.deepen',side_effect=skipped):
            hub.dispatch('status',dict(id=x['id']));hub.JOBS[x['id']].result(timeout=30)
        status=hub.dispatch('status',dict(id=x['id']));card=hub.dispatch('report',dict(id=x['id']))['cards'][0]
        steps=card['research_plan']['steps']
        self.assertEqual(sum(s['tool']=='quantitative_analysis' for s in steps),1)
        self.assertFalse(next(s for s in steps if s['tool']=='focused_literature')['executed'])
        # Only the actual shared EMA reader counts. Its no-match result has no Russian or US effect.
        self.assertEqual(status['rows'][0]['research_depth']['source_actions'],1)
        self.assertEqual(card['industry']['eu_regulatory']['status'],'no_exact_match')
        self.assertFalse(card['policy']['implementation']['allowed'])

    def test_model_only_selects_a_permitted_tool_and_reports_measured_tokens(self):
        import json
        import decision_depth
        from types import SimpleNamespace
        card=dict(research_scope=dict(query=dict(indication=TARGET,countries=['US']),ncts=NCT[:1]),
                  context=dict(phase='PHASE3'),triage=dict(bucket='watch'),papers=dict(status='partial'),
                  quantitative_analysis=dict(gap_codes=['primary_results_missing']),
                  industry=dict(regulatory=dict(metrics=dict(fda_matches=1))))
        choices=[('focused_literature','primary_publication',NCT[0]),('regulatory_label','regulatory_scope',None)]
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work);(folder/'model.gguf').touch()
            native=folder/'node_modules/node-llama-cpp/dist/index.js';native.parent.mkdir(parents=True);native.touch()
            for reply,expected,outcome in [('regulatory_label','regulatory_label','selected'),('unsupported_tool','focused_literature','fallback')]:
                usage='RADAR_USAGE:'+json.dumps(dict(input_tokens=42,output_tokens=4,loaded_model='QA model'))
                run=SimpleNamespace(stdout=usage+'\nRADAR:'+json.dumps(reply)+'\n')
                plan=dict(model=dict(state='not_needed'),steps=[])
                with patch.object(query_engine,'RUNTIME',folder),patch('ask_runtime.subprocess.run',return_value=run):
                    selected=decision_depth._model(plan,choices,decision_depth.ModelBudget(1),card)
                self.assertEqual(selected[0],expected);self.assertEqual(plan['steps'][0]['status'],outcome)
                self.assertEqual(plan['model']['calls'][0]['input_tokens'],42)
                self.assertEqual(plan['model']['name'],'QA model')

    def test_unmeasured_model_failure_stays_unknown(self):
        import decision_depth
        plan=dict(mode='full',status='limited',stop={'text':'research gap'},steps=[],remaining=[],model={'calls':[{'status':'failed'}]})
        row=decision_depth.summary(plan)
        self.assertEqual((row['model_calls'],row['metered_calls']),(1,0))
        self.assertIsNone(row['input_tokens'])
        self.assertIsNone(decision_depth.aggregate([{'research_depth':row}])['output_tokens'])

    def test_external_failure_leaves_original_sources_and_termination(self):
        x=dict(example(),id='e'*32,items=[event(0,TARGET)])
        query_engine.save(x)
        with patch('decision_papers.analyze',side_effect=first_pass),patch('decision_hub.getstudy',side_effect=registry), \
             patch('decision_industry.analyze',side_effect=industry),patch('decision_lit_search.deepen',side_effect=OSError('offline')):
            hub.dispatch('status',dict(id=x['id']));hub.JOBS[x['id']].result(timeout=30)
        card=hub.dispatch('report',dict(id=x['id']))['cards'][0]
        self.assertIn('search',card['papers'])
        plan=card['research_plan']
        self.assertEqual(plan['stop']['code'],'source_limit')
        self.assertIn('primary_publication',[g['code'] for g in plan['remaining']])
        self.assertEqual(plan['model']['calls'],[])


if __name__=='__main__':unittest.main()
