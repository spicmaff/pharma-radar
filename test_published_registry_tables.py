"""Published CT.gov tables remain inspectable without attributing them to a product."""
from copy import deepcopy
import unittest

import clinical_arm_scope
import decision_clinic as dc
from dossier_evidence import build, gates
from test_decision_clinic import fixture

NCT = 'NCT00000777'
DAY = '2026-03-10'
TARGET = 'Study product Q'


def packet():
    x = fixture()
    p = x['protocolSection']
    p['identificationModule']['nctId'] = NCT
    p['statusModule'].update(lastUpdatePostDateStruct={'date':DAY}, resultsFirstPostDateStruct={'date':'2024-06-08'})
    p['designModule']['enrollmentInfo'] = dict(count=72,type='ESTIMATED')
    p['armsInterventionsModule'] = {
        'armGroups':[dict(label='Protocol X',type='EXPERIMENTAL',interventionNames=['Drug: '+TARGET]),
                     dict(label='Protocol Y',type='ACTIVE_COMPARATOR',interventionNames=['Drug: Standard Z'])],
        'interventions':[dict(name=TARGET,armGroupLabels=['Protocol X']),dict(name='Standard Z',armGroupLabels=['Protocol Y'])]}
    o = dict(type='PRIMARY',title='Study endpoint',reportingStatus='POSTED',timeFrame='24 weeks',
             groups=[dict(id='OGx',title='Q induction followed by support'),dict(id='OGy',title='Reported comparison regimen')],
             analyses=[dict(groupIds=['OGy','OGx'],paramType='Mean Difference',paramValue='-3.5',ciLowerLimit='-5',
                            ciUpperLimit='-2',ciPctValue='95',ciNumSides='TWO_SIDED')])
    x['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'] = [dict(type='SECONDARY'),o]
    x['resultsSection']['adverseEventsModule'] = dict(timeFrame='30 days',eventGroups=[
        dict(id='EGz',title='Q safety population',seriousNumAffected=0,seriousNumAtRisk=13),
        dict(id='EGw',title='Reference safety population',seriousNumAffected=2,seriousNumAtRisk=11)])
    return x


def extract(x,day=DAY):
    study = dc._parse(x,NCT,day)
    c = dc.summarize(study,TARGET)
    return study,dict(c,nct=NCT,role='EXPERIMENTAL')


class PublishedRegistryTables(unittest.TestCase):
    def test_source_rows_survive_different_labels_and_no_gates_change(self):
        study,c = extract(packet())
        observations = c['registry_observations']
        self.assertEqual(observations['scope'],'registry_group')
        self.assertFalse(observations['decision_eligible'])
        self.assertIsNone(observations['candidate_attribution'])
        z, = observations['contrasts']
        self.assertEqual(z['group_ids'], ['OGy','OGx'])
        self.assertEqual([g['title'] for g in z['groups']],['Reported comparison regimen','Q induction followed by support'])
        self.assertEqual([z['estimate'],z['ci_low'],z['ci_high']],[-3.5,-5,-2])
        self.assertEqual(z['source_path'],'resultsSection.outcomeMeasuresModule.outcomeMeasures[1].analyses[0]')
        self.assertEqual(z['groups'][0]['source_path'],'resultsSection.outcomeMeasuresModule.outcomeMeasures[1].groups[1]')
        self.assertEqual(z['source_kind'],'primary_outcome_analysis')
        sae = observations['safety_groups']
        self.assertEqual([(g['affected'],g['at_risk']) for g in sae],[(0,13),(2,11)])
        self.assertEqual(sae[1]['source_path'],'resultsSection.adverseEventsModule.eventGroups[1]')
        self.assertEqual(sae[0]['source_kind'],'adverse_event_group')
        self.assertFalse(c['metrics']['safety_reported'] or c['metrics']['comparative_analyses'])
        self.assertNotIn('-3.5', c['text'])
        self.assertEqual(observations['metadata']['results_first_posted']['value'],'2024-06-08')
        self.assertEqual(observations['metadata']['update_date']['value'],DAY)
        self.assertEqual(observations['metadata']['enrollment']['value'],[72,'ESTIMATED'])
        args = (dict(key='sample',name=TARGET), [c], {NCT:study}, {}, NCT, DAY)
        e = build(*args)
        self.assertEqual(e['claims'],[])
        self.assertEqual(gates(e)['contrast']['status'],'unknown')
        self.assertEqual(gates(e)['safety_counts']['status'],'unknown')

    def test_reordered_duplicate_and_incomplete_rows(self):
        x = packet(); o=x['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][1]
        o['groups'].reverse()
        o['groups'].append(dict(id='OGx',title='Another analysis population'))
        events=x['resultsSection']['adverseEventsModule']['eventGroups']
        events.reverse()
        events[1].pop('seriousNumAtRisk')
        events.append(dict(id='EGz',title='Duplicate SAE identifier',seriousNumAffected=8,seriousNumAtRisk=2))
        _,c=extract(x); obs=c['registry_observations']; z,=obs['contrasts']
        self.assertEqual(z['groups'][0]['source_path'],'resultsSection.outcomeMeasuresModule.outcomeMeasures[1].groups[0]')
        self.assertIsNone(z['groups'][1]['title'])
        self.assertEqual(z['groups'][1]['status'],'ambiguous')
        self.assertEqual([g['source_path'] for g in obs['safety_groups']],
                         [f'resultsSection.adverseEventsModule.eventGroups[{i}]' for i in range(3)])
        self.assertEqual([g['status'] for g in obs['safety_groups']],['complete','incomplete','invalid'])
        self.assertIsNone(obs['safety_groups'][1]['at_risk'])
        self.assertEqual(sum(r['id']=='OGx' for r in obs['outcome_groups']),2)
        self.assertEqual(c['metrics']['candidate_contrasts_with_ci'],0)

    def test_cutoff_publication_status_legacy_and_missing_analyses(self):
        raw=packet()
        _,future=extract(raw,'2026-03-09')
        self.assertFalse(future['registry_observations']['safety_groups'])
        raw['protocolSection']['statusModule']['resultsFirstPostDateStruct']['date']='2026-03-11'
        _,unpublished=extract(raw)
        self.assertFalse(unpublished['registry_observations']['contrasts'] or unpublished['registry_observations']['safety_groups'])
        self.assertIsNone(unpublished['registry_observations']['metadata']['results_first_posted']['value'])
        raw=packet()
        raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][1]['reportingStatus']='NOT_POSTED'
        _,not_posted=extract(raw)
        self.assertFalse(not_posted['registry_observations']['contrasts'])
        del raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][1]['analyses']
        raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][1]['reportingStatus']='POSTED'
        study,absent=extract(raw)
        self.assertFalse(absent['registry_observations']['contrasts'])
        legacy=deepcopy(study); legacy.pop('registry_tables',None)
        self.assertEqual(dc.summarize(legacy,TARGET)['registry_observations']['status'],'projection_required')

    def test_printed_report_marks_source_observations_and_escapes_titles(self):
        from decision_export import registry_observation_block
        raw=packet()
        raw['resultsSection']['adverseEventsModule']['eventGroups'][0]['title']='Q <comparison>'
        _,c=extract(raw)
        html=registry_observation_block(c)
        self.assertIn('0 из 13',html)
        self.assertIn('Q &lt;comparison&gt;',html)
        self.assertNotIn('<comparison>',html)
        self.assertIn('resultsSection.adverseEventsModule.eventGroups[0]',html)
        self.assertIn('2024-06-08',html)
        self.assertIn(DAY,html)
        self.assertIn('72',html)
        self.assertEqual(registry_observation_block({}), '')

    def test_zero_at_risk_is_observed_without_an_estimable_rate(self):
        raw=packet()
        a=raw['resultsSection']['adverseEventsModule']['eventGroups'][0]
        a.update(seriousNumAffected=0,seriousNumAtRisk=0)
        _,c=extract(raw)
        g=c['registry_observations']['safety_groups'][0]
        self.assertEqual((g['affected'],g['at_risk'],g['status']), (0,0,'zero_at_risk'))
        self.assertFalse(c['metrics']['safety_reported'])
