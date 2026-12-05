"""Regression of the query -> candidate -> reviewer/report path. Source adapters use public-format fixtures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import decision_clinic
import decision_hub as hub
import query_engine
import relay15
import store
from test_candidate_arm_scope import trial

END = '2026-12-04'
NCT = ['NCT1000000' + str(i) for i in range(1, 7)]
TARGET = 'Bladder Cancer'


def example():
    return dict(id='b'*32, question='Что по раку мочевого пузыря в США?', speed='full',
                params=dict(start='2026-01-01', end=END, countries=['US'], kinds=['molecule'], text=TARGET),
                items=[event(i, disease) for i,disease in enumerate(
                    [TARGET, 'Breast Cancer', TARGET, TARGET, TARGET, TARGET])])


def event(i, disease):
    return dict(event_id='e'+str(i), event='trial_results', name='Candidate', kind='molecule',
                nct=NCT[i], date='2026-07-01' if i!=4 else '2027-01-01',
                conditions=[disease], source_conditions=[disease], title=disease+' study', phase='PHASE3',
                countries=['JP'] if i==3 else ['US'], source='ClinicalTrials.gov', source_version='v1',
                geo_role='study_site', url='https://clinicaltrials.gov/study/'+NCT[i],
                status='COMPLETED', interventions=['Candidate'])


def registry(nct,end,hint=None):
    if nct==NCT[5]:
        return dict(nct=nct,error='source unavailable',conditions=[])
    conditions={NCT[0]:[TARGET], NCT[1]:['Breast Cancer'], NCT[2]:[TARGET,'Breast Cancer']}.get(nct,[TARGET])
    raw,outcome=trial()
    p=raw['protocolSection']
    p['identificationModule'].update(nctId=nct, briefTitle='Study of Candidate')
    p['conditionsModule']=dict(conditions=conditions)
    p['statusModule']['overallStatus']='COMPLETED'
    p['designModule']['phases']=['PHASE3']
    outcome['analyses'][0]['groupIds']=['0','2']
    return decision_clinic._parse(raw,nct,end)


def industry(name,kind,conditions,competitors,end):
    return {k:dict(status='ok',text='',review='',metrics={},sources=[]) for k in ('regulatory','rights','production','competition')}


def literature(name,ncts,conditions,end,**options):
    return dict(status='empty',text='',review='',metrics={},sources=[],papers=[])


class RunContext(unittest.TestCase):
    def setUp(self):
        work=TemporaryDirectory()
        self.addCleanup(work.cleanup)
        ema=patch('decision_eu_registry.assess',return_value=dict(status='no_exact_match',records=[],sources=[],metrics={},text='QA'))
        ema.start();self.addCleanup(ema.stop)
        base=Path(work.name)
        for obj,key,value in [(store,'DATA',base),(hub,'ROOT',base/'decisions-v5')]:
            p=patch.object(obj,key,value)
            p.start()
            self.addCleanup(p.stop)

    def test_scoped_report_and_real_failures_in_both_modes(self):
        import decision_econ
        for mode,run_id in [('full','b'*32),('fast','c'*32)]:
            x=dict(example(),id=run_id,speed=mode)
            query_engine.save(x)
            with self.subTest(mode=mode), patch.object(hub,'getstudy',side_effect=registry) as refs, \
                    patch('decision_papers.analyze',side_effect=literature) as papers, \
                    patch('decision_industry.analyze',side_effect=industry) as market, \
                    patch('decision_econ.analyze',wraps=decision_econ.analyze) as econ:
                hub.dispatch('status',dict(id=run_id))
                hub.JOBS[run_id].result(timeout=30)
                report=hub.dispatch('report',dict(id=run_id))
                self.assertEqual(report['status']['state'],'done')
                self.assertEqual(len(report['cards']),1)
                card=report['cards'][0]
                self.assertEqual(card['conditions'],[TARGET])
                self.assertEqual(set(card['ncts']),{NCT[0],NCT[2],NCT[5]})
                scope=card['research_scope']
                self.assertEqual(scope['query']['question'],x['question'])
                self.assertEqual(scope['query']['mode'],mode)
                self.assertEqual(scope['study_conditions'][NCT[2]],[TARGET,'Breast Cancer'])
                self.assertEqual({row['nct'] for row in scope['sources']},set(card['ncts']))
                self.assertEqual({v['study'] for v in card['evidence']['claims']},{NCT[0]})
                self.assertEqual(card['triage']['study'],NCT[0])
                self.assertIn('mixed_indications',[v['code'] for v in scope['unknowns']])
                self.assertIn('registry_unavailable',[v['code'] for v in scope['unknowns']])
                self.assertEqual(papers.call_args.args[2],[TARGET])
                self.assertEqual(papers.call_args.kwargs['scope']['candidate']['name'],'Candidate')
                self.assertEqual(econ.call_args.args[1],[TARGET])
                self.assertEqual(market.call_args.args[2],[TARGET])
                self.assertFalse(set(args.args[0] for args in refs.call_args_list)&{NCT[3],NCT[4]})
                telemetry=relay15.read(run_id)
                self.assertEqual(telemetry['nodes']['registry']['miss'],1)
                self.assertEqual(report['status']['runtime']['model_calls'],0)
                self.assertEqual(set(row['nct'] for row in card['inputs']),set(card['ncts']))
                self.assertIn('research_scope',[v['id'] for v in card['trace']['nodes']])

    def test_placeholders_and_dose_levels_preserve_registry_rows(self):
        import decision_context
        x=example();q=hub.run_scope(x)
        row=event(0,TARGET)
        row['interventions']=["Investigator’s choice of intravesical chemotherapy",
                              "Rescue medications for sacituzumab tirumotecan","Supportive care measures",
                              "Rescue medication","Continue PD-1/PD-L1 inhibitors treatment",
                              "Oral treatment with IAM1363 capsules, administered in combination with pembrolizumab",
                              "T-Bren, Dose level 1","T-bren, Dose level 2"]
        groups,skipped,links=hub.identify([row],END,query=q)
        self.assertEqual(len(groups),1)
        self.assertEqual([g['name'] for g in groups],['T-Bren'])
        self.assertEqual(len(links),2)
        self.assertEqual({e['label'] for e in skipped},set(row['interventions'][:6]))
        study=registry(NCT[0],END)
        study['interventions']=[dict(name=t,role='EXPERIMENTAL',aliases=[]) for t in row['interventions'][-2:]]
        scope=decision_context.project(q,groups[0],[row],{NCT[0]:study})
        self.assertEqual(scope['cohort_status'][NCT[0]],'dose_levels_unresolved')
        self.assertEqual(set(scope['protocol_names'][NCT[0]]),set(row['interventions'][-2:]))

    def test_dated_protocol_aliases_keep_native_identity_and_provenance(self):
        import decision_context
        x=example();q=hub.run_scope(x);row=event(0,TARGET)
        z=hub.identify([row],END,query=q)[0][0]
        s=registry(NCT[0],END)
        s['interventions']=[dict(name='Candidate',role='EXPERIMENTAL',aliases=['Example-401','Foreign','Candidate and Other']),
                            dict(name='Foreign',role='EXPERIMENTAL',aliases=[])]
        scope=decision_context.project(q,z,[row],{NCT[0]:s})
        self.assertEqual(scope['candidate']['aliases'],['Candidate','Example-401'])
        alias=scope['candidate']['alias_sources'][0]
        self.assertEqual((alias['nct'],alias['date']),(NCT[0],END))
        self.assertTrue(alias['locator'].endswith('interventions[0].otherNames'))
        cutoff=decision_context.project(q,z,[row],{NCT[0]:dict(s,updated='2027-01-01')})
        self.assertEqual(cutoff['candidate']['aliases'],['Candidate'])
        self.assertEqual(cutoff['cohort_status'][NCT[0]],'registry_unavailable')

    def test_batch_failure_does_not_fan_out_and_reaches_dossier_status(self):
        x=example()
        x['items']=[dict(event(0,TARGET),nct='',event='regulatory',name='Product '+str(i),
                         interventions=['Product '+str(i)],event_id='reg'+str(i),
                         regulatory_class='marketing_authorization') for i in range(12)]
        def grouped(entries,end):
            result={}
            for e in entries:
                self.assertEqual(e['conditions'],[TARGET])
                self.assertEqual(e['scope']['query']['end'],END)
                status='partial' if int(e['name'].split()[-1])%2 else 'ok'
                result[e['key']]=dict(status=status,metrics={},text='',review='',papers=[],sources=[],
                                      search=dict(complete=status=='ok',truncated=True,stages=[]))
            return result
        query_engine.save(x)
        with patch('decision_bulk.batch',side_effect=grouped) as batch, patch('decision_papers.analyze') as individual, \
                patch('decision_industry.analyze',side_effect=industry):
            # This checks twelve complete dossiers, not a 30-second latency SLA.
            # An isolated diagnostic completed the real path in 33.923 seconds.
            # ensure() uses research_jobs; the legacy hub.QUEUE is not its executor.
            scheduler=hub.research_jobs._scheduler(x['id'])
            try:
                hub.dispatch('status',dict(id=x['id']))
                try:
                    hub.JOBS[x['id']].result(timeout=120)
                except TimeoutError:
                    scheduler.request_cancel(x['id'])
                    raise
            finally:
                # Drain the private scheduler's real workers before these source
                # mocks exit and setUp's TemporaryDirectory cleanup can run.
                scheduler.shutdown(wait=True)
        status=hub.dispatch('status',dict(id=x['id']))
        self.assertEqual((status['state'],status['done'],status['total']),('done',12,12))
        self.assertEqual(batch.call_count,3)
        individual.assert_not_called()
        health=status['source_health']['literature']
        self.assertEqual(health['counts'],{'ok':6,'partial':6})
        self.assertEqual((health['reported'],health['limited'],health['coverage_reported']),(12,12,12))
        self.assertEqual(hub.dispatch('report',dict(id=x['id']))['status']['source_health'],status['source_health'])
        stored=list((hub.ROOT/'cache'/'papers').glob('*.json'))
        self.assertEqual(len(stored),6)

    def test_archive_never_rewritten_when_scope_changes(self):
        x=example()
        folder=hub.ledger(x['id'])
        old={'state':'done','version':hub.VERSION,'method_manifest':hub.method_manifest(),
             'hash':hub.digest(x['items']),'rows':[]}
        hub.save(folder/'status.json',old)
        original=(folder/'status.json').read_bytes()
        with patch.object(hub.QUEUE,'submit') as submit:
            for new in (dict(x,speed='fast'), dict(x,params=dict(x['params'],end='2026-07-01'))):
                self.assertTrue(hub.ensure(new).get('archived'))
            self.assertEqual((folder/'status.json').read_bytes(),original)
            submit.assert_not_called()


if __name__=='__main__':
    unittest.main()
