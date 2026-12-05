"""Verified EMA names narrow the CT registry upstream of study pagination."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import decision_eu_registry as eu
import decision_geo as geo
from test_decision_eu_registry import medicine
from test_decision_geo import trial


class RegistryIntervention(unittest.TestCase):
    def setUp(self):
        data = TemporaryDirectory()
        self.addCleanup(data.cleanup)
        loc = Path(data.name)
        mock = patch.object(eu.store, 'DATA', loc)
        mock.start()
        self.addCleanup(mock.stop)
        self.day = '2024-12-01'
        branded = medicine('one', 'Kisqali', 'ribociclib')
        branded['active_substance'] = 'ribociclib succinate'
        self.rows = [branded, medicine('two', 'Other Brand', 'substance x;substance y'),
                     medicine('three', 'Ambiguous Brand', 'substance x'),
                     medicine('four', 'Ambiguous Brand', 'substance y'),
                     medicine('five', 'Enhertu', 'trastuzumab deruxtecan')]
        self.folder = loc / 'source-index' / 'ema-human-v1'
        eu._save(self.folder, eu._parse({'meta': {'total_records':len(self.rows), 'timestamp': self.day + 'T12:00:00Z'}, 'data':self.rows}))

    def test_exact_brand_field_before_pagination(self):
        self.assertNotIn('ribociclib', geo.PUBLIC_INN)
        target, note = geo.resolve_filter('  KISQALI  ', self.day)
        self.assertEqual(target.ingredient, 'ribociclib')
        self.assertIn(self.day, note)
        params = geo._params('US','updates','2024-11-01',self.day,target)
        self.assertNotIn('query.cond',params)
        self.assertIn('AREA[InterventionName]"ribociclib"',params['query.term'])
        self.assertIn('AREA[InterventionName]"Kisqali"',params['query.term'])
        self.assertIn('AREA[InterventionOtherName]"ribociclib"',params['query.term'])
        self.assertEqual(geo.resolve_filter('trastuzumab deruxtecan',self.day)[0].ingredient,'trastuzumab deruxtecan')
        self.assertEqual(geo.resolve_filter('ribociclib succinate',self.day)[0].ingredient,'ribociclib')
        self.assertEqual(geo.resolve_filter('Лимфома',self.day)[0],'Lymphoma')
        self.assertEqual(geo.resolve_filter('olaparib',self.day)[0], 'olaparib')

    def test_unknown_ambiguous_combination_and_future_snapshot(self):
        with patch.object(eu,'_fetch',side_effect=AssertionError('unexpected outgoing lookup')):
            for text in ['Confidential Project 7', 'ribocic', 'Kisqali OR surprise', 'Other Brand', 'Ambiguous Brand',
                         'substance x + substance y', 'T-Cell agent', 'NCT00000001']:
                with self.subTest(text=text):
                    target, note = geo.resolve_filter(text,self.day)
                    self.assertFalse(target)
                    self.assertIn('локально',note)
                    self.assertNotIn(text.casefold(),geo._params('US','updates','2024-11-01',self.day,target)['query.term'].casefold())
            self.assertFalse(geo.resolve_filter('Kisqali','2024-11-30')[0])
            self.assertFalse(eu.intervention_identity('Kisqali','2024-11-30')['ingredient'])

    def test_full_returns_target_intervention_only_with_registry_names(self):
        study = trial(345,('United States',),'LEE011')
        p = study['protocolSection']
        p['armsInterventionsModule']['interventions'][0]['otherNames'] = ['Ribociclib']
        p['armsInterventionsModule']['interventions'].extend([{'name':'Letrozole','type':'DRUG'},
                        {'name':'Ribociclib + Letrozole','type':'DRUG','otherNames':['Kisqali']}, {'name':'Kisqali placebo','type':'DRUG'}])
        unrelated = trial(346,('United States',),'Other product')
        unrelated['protocolSection']['identificationModule']['briefTitle'] = 'Kisqali comparison discussed in title only'
        for record in [study,unrelated]:
            s=record['protocolSection']['statusModule']
            for field in ('lastUpdatePostDateStruct','resultsFirstPostDateStruct'):
                s[field]['date']='2024-11-22'
        with patch.object(geo,'_page',return_value={'studies':[study,unrelated],'totalCount':2}) as pages:
            output=geo.regular('2024-11-01',self.day,['US'],['molecule','cell'],'Kisqali',full=True)
        for args in pages.call_args_list:
            self.assertEqual(args.args[4].ingredient,'ribociclib')
        rows=output['items']+output['unknown']
        self.assertEqual([row['interventions'] for row in rows],[['LEE011']])
        self.assertIn('Letrozole',rows[0]['source_interventions'])
        self.assertEqual(rows[0]['intervention_identity']['ingredient'],'ribociclib')
        self.assertEqual(rows[0]['indication_basis'],'registry_intervention')
        self.assertEqual(output['coverage'][0]['invalid'],0)
