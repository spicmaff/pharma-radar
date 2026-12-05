"""CL-01/CL-02. All group IDs and data below are synthetic."""
from copy import deepcopy
import unittest

import decision_clinic as dc
from review14 import review
from test_decision_clinic import DATE, N, fixture


def trial():
    study = fixture()
    arms = [('Candidate', 'EXPERIMENTAL'), ('Other', 'EXPERIMENTAL'), ('Placebo', 'PLACEBO_COMPARATOR')]
    study['protocolSection']['armsInterventionsModule'] = {
        'armGroups': [dict(label=name, type=role, interventionNames=['Drug: ' + name]) for name, role in arms],
        'interventions': [dict(name=name, armGroupLabels=[name]) for name, _ in arms]}
    outcome = study['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]
    outcome.update(groups=[dict(id=str(i), title=name) for i, (name, _) in enumerate(arms)],
                   classes=[dict(categories=[dict(measurements=[dict(groupId='1', value='4')])])],
                   analyses=[dict(groupIds=['1', '2'], pValue='0.001', paramType='Hazard Ratio',
                                  paramValue='1.4', ciLowerLimit='1.1', ciUpperLimit='1.8',
                                  ciNumSides='TWO_SIDED', ciPctValue='95')])
    study['resultsSection']['adverseEventsModule'] = {
        'timeFrame': '30 days', 'eventGroups': [dict(id='EG0', title='Other', seriousNumAffected=4, seriousNumAtRisk=10)]}
    return study, outcome


def summary(raw, target='Candidate'):
    return dc.summarize(dc._parse(raw, N, DATE), target)


def audit(c, target='Candidate'):
    return review(dict(name=target, triage=dict(study=N), clinical=[dict(c, nct=N)]))


class TestCandidateArmScope(unittest.TestCase):
    def test_foreign_contrast_and_safety_are_not_candidate_observations(self):
        raw, _ = trial()
        c = summary(raw)
        self.assertEqual(c['metrics']['comparative_analyses'], 0)
        self.assertEqual(c['metrics']['nominal_p_lt_005'], 0)
        self.assertEqual(c['metrics']['primary_numeric'], 0)
        self.assertFalse(c['metrics']['safety_reported'])
        self.assertNotIn('1.4', c['text'])
        self.assertNotIn('4/10', c['text'])
        self.assertEqual((audit(c)['metrics']['paired'], audit(c)['metrics']['supported']), (0, 0))

    def test_candidate_second_group_p_and_harm_direction_never_prove_benefit(self):
        raw, o = trial()
        o['analyses'][0]['groupIds'] = ['2', '0']
        # The same literal value is used by a different group in the AE table.
        raw['resultsSection']['adverseEventsModule']['eventGroups'].append(
            dict(id='2', title='Candidate', seriousNumAffected=0, seriousNumAtRisk=11))
        c = summary(raw)
        self.assertEqual(c['metrics']['candidate_contrasts_with_ci'], 1)
        self.assertIsNone(c['metrics']['benefit_established'])
        self.assertEqual(c['metrics']['safety_groups'], 1)
        self.assertEqual(c['safety']['groups'][0]['protocol_arm'], 'Candidate')
        binding = c['primary'][0]['analyses'][0]['binding']
        self.assertEqual((binding['candidate_group_id'], binding['other_group_id']), ('0','2'))
        self.assertIn('outcomeMeasures[0].analyses[0]', binding['source_path'])
        self.assertEqual(audit(c)['metrics']['supported'], 1)
        self.assertEqual(summary(raw, 'Placebo')['metrics']['candidate_contrasts_with_ci'], 0)

    def test_shared_regimen_and_ambiguous_results(self):
        raw, o = trial()
        o['analyses'][0]['groupIds'] = ['0', '2']
        ai = raw['protocolSection']['armsInterventionsModule']
        ai['interventions'].append(dict(name='Backbone', armGroupLabels=['Candidate']))
        ai['armGroups'][0]['interventionNames'].append('Drug: Backbone')
        raw['resultsSection']['adverseEventsModule']['eventGroups'][0]['title'] = 'Candidate'
        c = summary(raw)
        self.assertEqual(c['metrics']['comparative_analyses'], 0)
        self.assertEqual(len(c['primary'][0]['regimen_analyses']), 1)
        self.assertEqual(c['metrics']['safety_groups'], 0)
        self.assertEqual(len(c['safety']['regimen_groups']), 1)
        self.assertEqual(audit(c)['metrics']['supported'], 0)
        o['groups'][0]['title'] = 'Pooled candidates'
        self.assertFalse(summary(raw)['primary'][0]['regimen_analyses'])

    def test_two_indistinguishable_arms_or_duplicate_group_ids_abstain(self):
        for kind in ['duplicate_arm', 'duplicate_id', 'duplicate_group_title', 'dose_arm_alias']:
            raw, o = trial()
            o['analyses'][0]['groupIds'] = ['0', '2']
            if kind == 'duplicate_arm':
                raw['protocolSection']['armsInterventionsModule']['armGroups'].append(dict(label='candidate',type='EXPERIMENTAL'))
            elif kind == 'duplicate_id':
                o['groups'].append(dict(id='0', title='Candidate'))
            elif kind == 'duplicate_group_title':
                o['groups'].append(dict(id='3', title='Candidate'))
            else:
                o['groups'][0]['title'] = 'Candidate 40 mg'
            with self.subTest(kind=kind):
                self.assertEqual(summary(raw)['metrics']['comparative_analyses'], 0)

    def test_crossover_noninferiority_missing_interval_and_multiplicity(self):
        for mode in ['crossover', 'noninferiority', 'missing_ci', 'multiple', 'one_arm']:
            raw, o = trial()
            o['analyses'][0]['groupIds'] = ['0', '2']
            a = o['analyses'][0]
            if mode == 'crossover':
                raw['protocolSection']['designModule']['designInfo']['interventionModel'] = 'CROSSOVER'
            elif mode == 'noninferiority':
                a['nonInferiorityType'] = 'NON_INFERIORITY'
            elif mode == 'missing_ci':
                del a['ciUpperLimit']
            elif mode == 'multiple':
                o['analyses'].append(deepcopy(a))
            else:
                a['groupIds'] = ['0']
            with self.subTest(mode=mode):
                m = summary(raw)['metrics']
                self.assertIsNone(m['benefit_established'])
                if mode in ('crossover','missing_ci','one_arm'):
                    self.assertEqual(m['candidate_contrasts_with_ci'], 0)

    def test_review_rejects_legacy_unbound_and_tampered_bindings(self):
        raw, o = trial()
        o['analyses'][0]['groupIds'] = ['0','2']
        c = summary(raw)
        legacy = deepcopy(c)
        legacy.pop('arm_scope', None)
        self.assertEqual(audit(legacy)['metrics']['supported'], 0)
        self.assertEqual(audit(c, 'Another candidate')['metrics']['supported'], 0)
        c['primary'][0]['analyses'][0]['groupIds'] = ['1','2']
        self.assertEqual(audit(c)['metrics']['supported'], 0)

    def test_archive_review_panels_do_not_reuse_unbound_primary_or_safety(self):
        from clinical_review12 import assess
        from test_clinical_review12 import sample
        archived = dict(sample(), version='v5.3', name='Candidate')
        report = assess(archived)
        self.assertEqual(report['descriptive_count'], 0)
        self.assertFalse(report['safety'])

    def test_stop_reason_eligibility_and_cutoff(self):
        raw, _ = trial()
        p = raw['protocolSection']
        p['statusModule'].update(overallStatus='TERMINATED', whyStopped='Stopped for futility')
        p['eligibilityModule'] = dict(minimumAge='18 Years', eligibilityCriteria='Quoted criteria')
        a = summary(raw)
        self.assertEqual(a['why_stopped'], 'Stopped for futility')
        self.assertIn('Stopped for futility', a['text'])
        self.assertEqual(a['cohort']['source_path'], 'protocolSection.eligibilityModule')
        self.assertEqual(a['cohort']['criteria'], 'Quoted criteria')
        earlier = dc.summarize(dc._parse(raw, N, '2026-12-03'), 'Candidate')
        self.assertFalse(earlier['why_stopped'] or earlier['cohort'])

    def test_registry_fixture_separates_t_dxd_monotherapy_and_regimen(self):
        import json
        from pathlib import Path
        row = json.loads((Path(__file__).parent/'fixtures'/'acceptance_case_trace.json').read_text())['NCT05113251']
        raw = row['projection']
        s = dc._parse(raw, 'NCT05113251', DATE)
        c = dc.summarize(s, 'Trastuzumab Deruxtecan')
        p = c['primary'][0]
        self.assertEqual([float(a['paramValue']) for a in p['analyses']], [-13.18])
        self.assertEqual([float(a['paramValue']) for a in p['regimen_analyses']], [11.17])
        self.assertEqual((c['metrics']['safety_reported'], c['metrics']['benefit_established']), (False, None))

    def test_incomplete_arm_inventory_cannot_establish_monotherapy(self):
        raw, o = trial()
        o['analyses'][0]['groupIds'] = ['0', '2']
        ai = raw['protocolSection']['armsInterventionsModule']
        del ai['armGroups'][0]['interventionNames']
        ai['interventions'].append(dict(name='Unassigned background treatment', armGroupLabels=[]))
        self.assertEqual(summary(raw)['metrics']['candidate_contrasts_with_ci'], 0)

    def test_generic_effect_type_and_participant_counts_by_comparator(self):
        raw, o = trial()
        o['analyses'][0]['groupIds'] = ['0', '2']
        o['analyses'][0]['paramType'] = 'Other'
        events = raw['resultsSection']['adverseEventsModule']['eventGroups']
        events.extend([dict(id='EG1', title='Candidate', seriousNumAffected=0, seriousNumAtRisk=12),
                       dict(id='EG2', title='Placebo', seriousNumAffected=1, seriousNumAtRisk=10)])
        c = summary(raw)
        self.assertEqual(c['metrics']['candidate_contrasts_with_ci'], 0)
        self.assertEqual(c['metrics']['safety_groups'], 1)
        self.assertEqual([g['protocol_arm'] for g in c['safety']['reference_groups']], ['Placebo'])
        from clinical_review12 import assess
        self.assertEqual(assess(dict(name='Candidate', clinical=[dict(c, nct=N)]))['descriptive_count'], 0)

    def test_exact_arm_descriptions_include_field_locator_and_visible_truncation(self):
        raw, o = trial()
        arms = raw['protocolSection']['armsInterventionsModule']['armGroups']
        arms[0]['description'] = 'Sequence as reported. ' + 'x'*1600
        o['groups'][0]['description'] = 'Explicit schedule in the primary results table.'
        study = dc._parse(raw,N,DATE)
        described = study['arms'][0]['description']
        self.assertEqual(described['status'], 'observed')
        self.assertTrue(described['truncated'])
        self.assertEqual(described['source_length'], len(arms[0]['description']))
        self.assertEqual(described['text'], arms[0]['description'][:len(described['text'])])
        self.assertEqual(described['source_path'], 'protocolSection.armsInterventionsModule.armGroups[0].description')
        c = dc.summarize(study, 'Candidate')
        arm = next(z for z in c['arm_scope']['arms'] if z['name']=='Candidate')
        self.assertEqual(arm['description'], described)
        self.assertIn('начало описания', c['text'])
        self.assertEqual(arm['result_description']['group_id'], '0')
        self.assertEqual(arm['result_description']['text'], o['groups'][0]['description'])
        self.assertEqual(arm['result_description']['source_path'], 'resultsSection.outcomeMeasuresModule.outcomeMeasures[0].groups[0].description')
        self.assertEqual(c['primary'][0]['group_descriptions']['0']['text'], o['groups'][0]['description'])
        self.assertFalse(arm['result_description']['truncated'])

    def test_legacy_or_unbound_arm_descriptions_stay_unknown(self):
        raw, o = trial()
        o['groups'][0].update(title='Pooled arms', description='This text mentions Candidate')
        study = dc._parse(raw,N,DATE)
        for arm in study['arms']:
            arm.pop('description',None)
        c = dc.summarize(study, 'Candidate')
        chosen = next(z for z in c['arm_scope']['arms'] if z['name']=='Candidate')
        self.assertEqual(chosen['description']['status'], 'unknown')
        self.assertIsNone(chosen['description']['text'])
        self.assertEqual(chosen['result_description']['status'], 'unknown')
        self.assertEqual(c['metrics']['comparative_analyses'], 0)

    def test_registered_regimen_description_stays_verbatim(self):
        import json
        from pathlib import Path
        raw = json.loads((Path(__file__).parent/'fixtures'/'acceptance_case_trace.json').read_text())['NCT05113251']['projection']
        s = dc._parse(raw, 'NCT05113251', DATE)
        c = dc.summarize(s, 'Trastuzumab Deruxtecan')
        arm = next(z for z in c['arm_scope']['arms'] if z['name']=='Arm B')
        self.assertEqual(arm['description']['status'],'unknown')
        group = raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]['groups'][1]
        self.assertEqual(arm['result_description']['text'], group['description'])
        self.assertEqual(arm['result_description']['group_id'], group['id'])
