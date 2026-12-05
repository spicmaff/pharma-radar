"""Protocol-level provenance checks. Synthetic descriptions contain only public metadata markers."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import decision_clinic as dc
import decision_context
import decision_hub as hub
import query_engine
import review12
import store
from test_candidate_arm_scope import trial
from test_research_context import END,NCT,TARGET,event,example,industry,literature


def source(nct,text,which='detailedDescription',description_2=''):
    raw,outcome=trial()
    p=raw['protocolSection']
    p['identificationModule'].update(nctId=nct,briefTitle='Research study')
    p['conditionsModule']=dict(conditions=[TARGET])
    p['statusModule']['overallStatus']='RECRUITING'
    p['designModule']['phases']=['PHASE3']
    p['descriptionModule']={which:text}
    if description_2:p['descriptionModule']['briefSummary']=description_2
    outcome['analyses'][0]['groupIds']=['0','2']
    return raw


class ProtocolAuthenticity(unittest.TestCase):
    def test_strict_whole_protocol_statement_and_provenance(self):
        for text,field in [
            ('For this example protocol, the selected approach is described. The investigational product in this example is listed.','detailedDescription'),
            ('This hypothetical first-in-human study is designed to evaluate feasibility.','briefSummary'),
            ('This trial is a fictional clinical trial.','briefSummary'),
            ('The present protocol is purely hypothetical.','detailedDescription')]:
            with self.subTest(text=text):
                s=dc._parse(source(NCT[0],text,field),NCT[0],END)
                issue=s.get('protocol_integrity') or {}
                self.assertEqual(issue.get('code'),'illustrative_protocol')
                self.assertEqual(issue['registry_status'],'RECRUITING')
                self.assertEqual(issue['status_locator'],'protocolSection.statusModule.overallStatus')
                self.assertEqual(issue['record_version'],END)
                self.assertEqual(issue['source_url'],'https://clinicaltrials.gov/study/'+NCT[0])
                self.assertTrue(all(m['text'] in text and m['locator']=='protocolSection.descriptionModule.'+field for m in issue['markers']))
                self.assertTrue(all(len(m['text'])<90 for m in issue['markers']))
                self.assertEqual(dc.summarize(s,'Candidate')['metrics'],{})
                self.assertFalse(dc._parse(source(NCT[0],text,field),NCT[0],'2026-09-01').get('protocol_integrity'))

    def test_real_hypotheses_and_examples_are_not_protocol_labels(self):
        descriptions=['This study tests the hypothesis that the endpoints differ.',
                      'This study uses a hypothetical treatment-effect estimate for a sample size calculation.',
                      'For example, the protocol permits an assessment on day 4.',
                      'In this example protocol deviation, a date was entered incorrectly.',
                      'This study is an example of a pragmatic trial.',
                      'This study is not hypothetical.',
                      'The investigational product in this example is called A. An example dose is shown.',
                      'Whether this trial is hypothetical was a question on the survey.',
                      'Unlike this hypothetical study, our study enrolled participants.',
                      'This study is hypothetical in its treatment effect assumptions.',
                      'The present study tests hypothetical clinical scenarios.',
                      'The current study uses an illustrative protocol template.']
        for text in descriptions:
            with self.subTest(text=text):
                self.assertFalse(dc._parse(source(NCT[0],text),NCT[0],END).get('protocol_integrity'))

    def test_coexisting_scope_notes_and_cell_regimen(self):
        raw=source(NCT[0],'This example protocol is illustrative.')
        raw['protocolSection']['conditionsModule']['conditions']=[TARGET,'Upper Tract Urothelial Carcinoma']
        s=dc._parse(raw,NCT[0],END)
        for label,kind in [('Study product','product'),('Agent cell + Agent B','regimen'),('CD4+/CD8+ cells','product')]:
            row=dict(event(0,TARGET),interventions=[label],kind='cell')
            q=hub.run_scope(dict(example(),params=dict(example()['params'],kinds=['cell'])))
            z=hub.identify([row],END,query=q)[0][0]
            scope=decision_context.project(q,z,[row],{NCT[0]:s})
            self.assertEqual(scope['candidate']['identity_class'],kind)
            self.assertEqual(scope['cohort_status'][NCT[0]],'protocol_verification')
            self.assertTrue({'mixed_indications','protocol_verification'} <= {u['code'] for u in scope['unknowns']})

    def test_urothelial_histology_is_not_a_second_organ(self):
        target='Non-Muscle Invasive Bladder Cancer'
        conditions=['Urothelial Carcinoma','Non-Invasive Bladder Urothelial Carcinoma']
        def projected(label,registered,title):
            record=event(0,label)
            q=hub.run_scope(dict(example(),params=dict(example()['params'],text=label)))
            z=hub.identify([record],END,query=q)[0][0]
            raw=source(NCT[0],'This study tests a hypothesis.')
            raw['protocolSection']['identificationModule']['briefTitle']=title
            raw['protocolSection']['conditionsModule']['conditions']=registered
            study=dc._parse(raw,NCT[0],END)
            return decision_context.project(q,z,[record],{NCT[0]:study})['cohort_status'].get(NCT[0])
        for label in (TARGET,target):
            self.assertEqual(projected(label,conditions,'Study in NMIBC'),'in_scope')
            self.assertEqual(projected(label,conditions+['Upper Tract Urothelial Carcinoma'],'Study in NMIBC'),'mixed_indications')
        self.assertNotEqual(projected(target,['Urothelial Carcinoma'],'Study in NMIBC'),'in_scope')
        self.assertNotEqual(projected(target,conditions,'Trial of urothelial carcinoma'),'in_scope')

    def test_full_fast_and_unrelated_credible_protocol(self):
        ema=patch('decision_eu_registry.assess',return_value=dict(status='no_exact_match',records=[],sources=[],metrics={},text='QA'))
        with TemporaryDirectory() as work, ema, patch.object(store,'DATA',Path(work)), patch.object(hub,'ROOT',Path(work)/'decisions-v5'):
            for idx,(mode,independent) in enumerate([('full',False),('fast',False),('full',True),('fast',True)]):
                def registered(nct,end,hint=None):
                    text='This example protocol is hypothetical.' if nct==NCT[0] else 'This study tests a hypothesis.'
                    return dc._parse(source(nct,text),nct,end)
                x=dict(example(),id=str(idx+1)*32,speed=mode,items=[event(0,TARGET)])
                if independent:x['items'].append(event(1,TARGET))
                query_engine.save(x)
                with self.subTest(mode=mode,independent=independent), patch.object(hub,'getstudy',side_effect=registered), \
                        patch('decision_papers.analyze',side_effect=literature), patch('decision_industry.analyze',side_effect=industry):
                    hub.dispatch('status',dict(id=x['id']))
                    hub.JOBS[x['id']].result(timeout=30)
                    result=hub.dispatch('report',dict(id=x['id']))
                    self.assertEqual(result['status']['state'],'done')
                    a=result['cards'][0];t=a['triage'];r=hub.dispatch('status',dict(id=x['id']))
                    health=r['source_health']['protocol_verification']
                    self.assertEqual((health['protocols'],health['candidates'],health['reported']),(1,1,1))
                    self.assertEqual(health['actions'],int(not independent))
                    self.assertEqual(a['research_scope']['protocol_checks'][NCT[0]]['registry_status'],'RECRUITING')
                    f=next(c for c in a['clinical'] if c['nct']==NCT[0])
                    self.assertEqual((f['status_trial'],f['metrics']),('RECRUITING',{}))
                    self.assertTrue(all(c.get('study')!=NCT[0] for c in a['evidence']['claims']))
                    if independent:
                        self.assertEqual(t['study'],NCT[1])
                        self.assertNotEqual(t.get('action_code'),'verify_protocol_status')
                        self.assertTrue(a['evidence']['claims'])
                    else:
                        self.assertEqual((t['action_code'],t['bucket'],t['study']),('verify_protocol_status','resolve',''))
                        self.assertEqual(t['title'],'Проверить подлинность и статус протокола')
                        self.assertIn('RECRUITING',t['why'])
                        self.assertEqual(t['change_if'],f['protocol_integrity']['condition'])
                        self.assertEqual(review12.attach(a,x['id'])['action'],f['protocol_integrity']['next_step'])
                        self.assertIsNone(t['depth'])
                        self.assertFalse(a['evidence']['claims'] or a['policy'].get('eligible_routes'))
                        self.assertFalse(a['policy']['implementation']['allowed'])
                        self.assertEqual(r['rows'][0]['action_code'],'verify_protocol_status')


if __name__=='__main__':
    unittest.main()
