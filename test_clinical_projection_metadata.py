"""Synthetic end-to-end checks for merging descriptions of the same source cell.

The fixture is synthetic. Held conflicting projections are not admitted claims
and cannot enter calculations. No source, arm, numerical value or eligibility
flag may be replaced by metadata enrichment.
"""
from copy import deepcopy
from html import escape
import unittest
from unittest.mock import patch

import clinical_intelligence as ci
import clinical_registry_results as registry
from clinical_effect_context import build_effect_context
from clinical_intelligence_report import render
from science_runtime import verify_clinical
from quality_check import digest
from test_clinical_intelligence import secondary_raw,from_raw
from test_decision_clinic import N

PRIMARY='resultsSection.outcomeMeasuresModule.outcomeMeasures[0].analyses[0]'
SAFETY='resultsSection.adverseEventsModule.eventGroups[0]'
ITT='SYNTHETIC PRIMARY ITT POPULATION'
SAFETY_SET='SYNTHETIC SAFETY DOSED POPULATION'


def prepared():
    raw=secondary_raw()
    endpoint=raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]
    endpoint['populationDescription']=ITT
    endpoint['analyses'][0].update(
        statisticalMethod='SYNTHETIC stratified Cox source method',
        estimateComment='SYNTHETIC original estimate comment',
        groupDescription='SYNTHETIC comparison group description',
        nonInferiorityType='SUPERIORITY')
    for group in endpoint['groups']:
        group['description']='SYNTHETIC result group description '+group['id']
    adverse=raw['resultsSection']['adverseEventsModule']
    adverse['description']=SAFETY_SET
    adverse['eventGroups'][0]['title']='Candidate'
    card,study=from_raw(raw)
    return card,study,raw


def select(rows,kind,locator):
    return [c for c in rows if c['kind']==kind and c['scope']=='candidate'
            and c['source']['locator']==locator and (kind!='safety_counts'
            or c['value'].get('endpoint','serious_adverse_event')=='serious_adverse_event')]


def claim_html(html,claim_id):
    # A different endpoint can carry the same population text. A global
    # substring check would not prove this contrast reached its own view.
    start='<details data-claim-id="'+escape(claim_id,quote=True)+'">'
    if html.count(start)!=1:
        raise AssertionError('Expected exactly one claim-specific context block')
    return html.split(start,1)[1].split('</details>',1)[0]


class ProjectionMetadata(unittest.TestCase):
    def assert_runtime_valid(self,card,contract):
        self.assertTrue(ci.validate_contract(contract,recompute=True)['valid'])
        self.assertTrue(verify_clinical(dict(card,clinical_intelligence=contract))[0]['valid'])
        self.assertFalse(contract['decision_projection']['candidate_benefit_established'])
        self.assertFalse(contract['decision_projection']['changes_strategy_scores'])

    def test_primary_and_safety_metadata_reaches_bound_context_and_own_html(self):
        card,study,_=prepared();before=deepcopy([card,study])
        contract=ci.analyze(card,{N:study})
        rich=registry.project(study,'Candidate')['claims']
        context=build_effect_context(contract);html=render(contract)
        for kind,locator,expected,fields in (
            ('contrast',PRIMARY,ITT,('analysis_set','endpoint_type','statistical_method',
                'estimate_comment','group_description','noninferiority_type')),
            ('safety_counts',SAFETY,SAFETY_SET,('analysis_set',)),
        ):
            with self.subTest(kind=kind):
                legacy,=select(card['evidence']['claims'],kind,locator)
                original=ci._claim(card['key'],legacy,origin_claim_id=legacy['id'])
                projected,=select(rich,kind,locator)
                kept,=select(contract['claims'],kind,locator)
                self.assertEqual(kept['origin_claim_id'],legacy['id'])
                self.assertEqual(kept['source'],legacy['source'])
                for key,value in original['value'].items():
                    self.assertEqual(kept['value'][key],value,key)
                self.assertEqual(kept['value'].get('groups'),original['value'].get('groups'))
                self.assertNotEqual(kept['id'],original['id'])
                self.assertEqual({k:kept['value'].get(k) for k in fields},
                                 {k:projected['value'][k] for k in fields})
                for key in ('comparison','table_path','eligibility','decision_eligible'):
                    self.assertEqual(key in kept['value'],key in original['value'])
                entry=next(e for e in context['entries'] if e['claim_id']==kept['id'])
                self.assertEqual(entry['dimensions']['analysis_set']['value'],expected)
                self.assertEqual(entry['dimensions']['analysis_set']['status'],'reported_input')
                self.assertIn(escape(expected,quote=True),claim_html(html,kept['id']))
                if kind=='contrast':
                    self.assertEqual(kept['value']['orientation'],'not_verified')
                    self.assertIsNone(kept['value']['benefit'])
        self.assertEqual([card,study],before)
        self.assertNotIn('projection_conflicts',contract)
        self.assert_runtime_valid(card,contract)

    def test_source_numeric_arm_endpoint_and_denominator_conflicts_are_held(self):
        cases=(('source','contrast',PRIMARY),('estimate','contrast',PRIMARY),
               ('arm','contrast',PRIMARY),('endpoint','contrast',PRIMARY),
               ('unit','contrast',PRIMARY),('denominator','safety_counts',SAFETY))
        for change,kind,locator in cases:
            with self.subTest(change=change):
                card,study,_=prepared();extra=registry.project(study,'Candidate')
                bad,=select(extra['claims'],kind,locator)
                if change=='source':bad['source']['source_sha256']='b'*64
                elif change=='estimate':bad['value']['estimate']='9.0'
                elif change=='arm':bad['value']['candidate_group_id']='unrelated-group'
                elif change=='endpoint':bad['value']['endpoint']='SYNTHETIC different outcome'
                elif change=='unit':bad['value']['unit']='SYNTHETIC known unit'
                else:bad['value'].update(total=11,at_risk=11)
                with patch.object(ci.registry,'project',return_value=extra):
                    contract=ci.analyze(card,{N:study})
                self.assertEqual(select(contract['claims'],kind,locator),[])
                self.assertIn('clinical_projection_conflict',contract['gap_codes'])
                record,=contract['projection_conflicts']
                legacy,=select(card['evidence']['claims'],kind,locator)
                self.assertEqual(record['original']['source'],legacy['source'])
                self.assertEqual(record['original']['origin_claim_id'],legacy['id'])
                self.assertFalse(record['admitted'] or record['calculations_allowed'])
                self.assertTrue(record['conflicting_fields'])
                held_ids={record['original']['id'],record['richer']['id']}
                self.assertFalse(any(held_ids.intersection(c['input_claim_ids']) for c in contract['calculations']))
                self.assert_runtime_valid(card,contract)
                tampered=deepcopy(contract)
                tampered['projection_conflicts'][0]['original']['value']['tampered']='not sealed'
                self.assertFalse(ci.validate_contract(tampered)['valid'])


    def test_conflicting_scope_of_the_same_source_cell_holds_both_projections(self):
        for kind,locator in (('contrast',PRIMARY),('safety_counts',SAFETY)):
            with self.subTest(kind=kind):
                card,study,_=prepared();extra=registry.project(study,'Candidate')
                bad,=select(extra['claims'],kind,locator)
                bad['scope']='regimen'
                with patch.object(ci.registry,'project',return_value=extra):
                    contract=ci.analyze(card,{N:study})
                admitted=[c for c in contract['claims'] if c['kind']==kind
                          and c['source']['locator']==locator
                          and (kind!='safety_counts'
                               or c['value'].get('endpoint')=='serious_adverse_event')]
                self.assertEqual(len(admitted),0)
                self.assertIn('clinical_projection_conflict',contract['gap_codes'])
                record,=contract['projection_conflicts']
                self.assertIn('scope',record['conflicting_fields'])
                self.assertEqual(record['original']['scope'],'candidate')
                self.assertEqual(record['richer']['scope'],'regimen')
                self.assertFalse(record['admitted'] or record['calculations_allowed'])
                held_ids={record['original']['id'],record['richer']['id']}
                self.assertFalse(any(held_ids.intersection(c['input_claim_ids'])
                                     for c in contract['calculations']))
                self.assert_runtime_valid(card,contract)

    def test_distinct_source_locator_is_not_a_metadata_match(self):
        card,study,_=prepared()
        legacy,=select(card['evidence']['claims'],'contrast',PRIMARY)
        original=ci._claim(card['key'],legacy,origin_claim_id=legacy['id'])
        richer,=select(registry.project(study,'Candidate')['claims'],'contrast',PRIMARY)
        richer=ci._claim(card['key'],richer)
        richer['source']['locator']='resultsSection.outcomeMeasuresModule.outcomeMeasures[1].analyses[0]'
        before=deepcopy(original)
        merged,conflicts,unknowns=ci._enrich_projection_metadata(card['key'],original,richer)
        self.assertIn('source.locator',conflicts)
        self.assertEqual(merged,before)
        self.assertEqual(original,before)
        self.assertEqual(unknowns,[])

    def test_bound_null_or_empty_metadata_is_not_overwritten(self):
        for unknown in (None,''):
            with self.subTest(unknown=unknown):
                card,study,_=prepared()
                legacy,=select(card['evidence']['claims'],'contrast',PRIMARY)
                legacy['value']['analysis_set']=unknown
                legacy['id']=digest([card['key'],{k:v for k,v in legacy.items() if k!='id'}])
                # Simulate a historical origin that explicitly binds a null key.
                # The verified origin and runtime validator both see that same key.
                with patch.object(ci,'build_dossier',return_value=deepcopy(card['evidence'])):
                    contract=ci.analyze(card,{N:study})
                kept,=select(contract['claims'],'contrast',PRIMARY)
                self.assertIs(kept['value']['analysis_set'],None) if unknown is None else self.assertEqual(kept['value']['analysis_set'],'')
                self.assertEqual(kept['origin_claim_id'],legacy['id'])
                self.assertEqual(kept['source'],legacy['source'])
                self.assertIn('clinical_projection_metadata_bound_unknown',contract['gap_codes'])
                self.assertTrue(any(r['claim_id']==kept['id'] and 'analysis_set' in r['fields']
                                    for r in contract['projection_metadata_gaps']))
                self.assert_runtime_valid(card,contract)

    def test_conflicting_known_metadata_is_not_silently_preferred(self):
        card,study,_=prepared()
        legacy,=select(card['evidence']['claims'],'contrast',PRIMARY)
        legacy['value']['analysis_set']='SYNTHETIC OTHER BOUND POPULATION'
        legacy['id']=digest([card['key'],{k:v for k,v in legacy.items() if k!='id'}])
        with patch.object(ci,'build_dossier',return_value=deepcopy(card['evidence'])):
            contract=ci.analyze(card,{N:study})
        self.assertEqual(select(contract['claims'],'contrast',PRIMARY),[])
        record,=contract['projection_conflicts']
        self.assertIn('value.analysis_set',record['conflicting_fields'])
        self.assertEqual(record['original']['value']['analysis_set'],'SYNTHETIC OTHER BOUND POPULATION')
        self.assertEqual(record['richer']['value']['analysis_set'],ITT)
        self.assert_runtime_valid(card,contract)

    def test_unknown_unit_representations_preserve_original_without_inference(self):
        for original_unit in (None,''):
            for projected_unit in (None,''):
                with self.subTest(original=original_unit,projected=projected_unit):
                    card,study,_=prepared()
                    legacy,=select(card['evidence']['claims'],'contrast',PRIMARY)
                    legacy['value']['unit']=original_unit
                    legacy['id']=digest([card['key'],{k:v for k,v in legacy.items() if k!='id'}])
                    extra=registry.project(study,'Candidate')
                    richer,=select(extra['claims'],'contrast',PRIMARY)
                    richer['value']['unit']=projected_unit
                    # The origin replay binds the exact null/empty representation.
                    with patch.object(ci,'build_dossier',return_value=deepcopy(card['evidence'])), \
                         patch.object(ci.registry,'project',return_value=extra):
                        contract=ci.analyze(card,{N:study})
                    kept,=select(contract['claims'],'contrast',PRIMARY)
                    self.assertEqual(kept['value']['unit'],original_unit)
                    self.assertEqual(kept['origin_claim_id'],legacy['id'])
                    self.assertEqual(kept['source'],legacy['source'])
                    self.assertEqual(kept['value']['analysis_set'],ITT)
                    self.assertNotIn('projection_conflicts',contract)
                    self.assert_runtime_valid(card,contract)

    def test_absent_window_remains_unknown_without_dropping_the_source_count(self):
        _,_,raw=prepared()
        raw['resultsSection']['adverseEventsModule'].pop('timeFrame')
        card,study=from_raw(raw)
        contract=ci.analyze(card,{N:study})
        kept,=select(contract['claims'],'safety_counts',SAFETY)
        legacy,=select(card['evidence']['claims'],'safety_counts',SAFETY)
        self.assertEqual(kept['value']['timeframe'],legacy['value']['timeframe'])
        self.assertEqual(kept['value']['analysis_set'],SAFETY_SET)
        self.assertEqual(kept['source'],legacy['source'])
        self.assertNotIn('projection_conflicts',contract)
        self.assert_runtime_valid(card,contract)


if __name__=='__main__':
    unittest.main()
