from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET

import decision_lit_search as lit
import decision_protocol_papers as proto

NCT='NCT05768347'
OTHER='NCT07492628'
NAME='Adoptive Cell Therapy with Tumor-infiltrating Lymphocytes (TIL)'
SCOPE=dict(query=dict(mode='full',indication='Bladder Cancer',question='private prompt'),
           candidate=dict(name=NAME,kind='cell',aliases=[NAME]),study_conditions={NCT:['Non-Muscle Invasive Bladder Cancer']})
ENTRY=dict(key='til',name=NAME,ncts=[NCT],conditions=['Bladder Cancer'],scope=SCOPE)
def sample(in_body=True):
    return ET.fromstring(f'<article article-type="research-article"><front><journal-meta><journal-title-group><journal-title>bioRxiv</journal-title></journal-title-group></journal-meta><article-meta>'
        '<article-id pub-id-type="pmcid">PMC13060882</article-id><article-id pub-id-type="pmid">41959383</article-id>'
        '<title-group><article-title>Bladder cancer study</article-title></title-group><pub-date pub-type="epub"><year>2026</year><month>3</month><day>13</day></pub-date>'
        '</article-meta></front><body><sec><title>Study design</title><p>'+('Samples from '+NCT if in_body else 'Other source')+'</p></sec></body>'
        +'<back><ref-list><ref>'+NCT+'</ref></ref-list></back></article>')

class ProtocolPublicationTests(TestCase):
    def test_jats_locators_version_and_references(self):
        row=proto._jats(sample(),{NCT},'2026-06-01')
        self.assertEqual(row['source_type'],'preprint')
        self.assertEqual(row['locations'][NCT],('methods_mention','Study design'))
        self.assertNotIn('Samples',str(row))
        self.assertIsNone(proto._jats(sample(False),{NCT},'2026-06-01'))
        self.assertIsNone(proto._jats(sample(),{OTHER},'2026-06-01'))
        self.assertIsNone(proto._jats(sample(),{NCT},'2026-03-12'))

    def test_bounded_live_entry_without_safe_product(self):
        row=proto._jats(sample(),{NCT},'2026-12-04')
        def empty(budget,*args):
            budget.take();return [],0,0
        def lookup(budget,ncts,end,limit):
            self.assertEqual(ncts,[NCT])
            budget.take();budget.take()
            return [row],1,['41959383'],0
        with patch.object(lit,'_read',side_effect=empty),patch.object(proto,'fetch',side_effect=lookup):
            r=lit.batch([ENTRY],'2026-12-04',grouped=False)['til']
        self.assertEqual(r['status'],'registry_only')
        self.assertEqual(r['metrics']['papers'],0)
        self.assertEqual(r['papers'],[])
        self.assertEqual({p['source_type'] for p in r['protocol_papers']},{'preprint','conference_abstract'})
        self.assertEqual(r['search']['requests'],3)
        obs={o['code']:o for o in r['reported_observations']}
        self.assertEqual({k:(v['numerator'],v['denominator']) for k,v in obs.items()},
                         {'completed_treatment':(9,9),'related_grade_3_or_higher':(0,9),'recurrence_at_surveillance':(5,7)})
        self.assertIn('цистоскопию',obs['recurrence_at_surveillance']['population'])
        self.assertTrue(all(o['applicability']=='protocol_reported' and o['nct']==NCT and o['source_locator'] for o in obs.values()))
        self.assertFalse(any(o['individual_effect_verified'] for o in obs.values()))
        self.assertFalse(any(p['individual_effect_verified'] for p in r['protocol_papers']))
        self.assertNotIn('private prompt',str(r))

    def test_local_doi_cutoff_and_outage(self):
        self.assertEqual(proto.curated([NCT],'2025-11-06'),[])
        self.assertEqual(proto.curated([OTHER],'2026-12-04'),[])
        self.assertEqual(proto.curated([NCT],'2025-11-07')[0]['date_source'].split('/')[2],'api.crossref.org')
        with patch.object(lit,'_read',side_effect=TimeoutError),patch.object(proto,'fetch',side_effect=TimeoutError):
            got=lit.batch([ENTRY],'2026-12-04')['til']
        self.assertEqual(got['status'],'registry_only')
        self.assertEqual(got['protocol_papers'][0]['source_type'],'conference_abstract')
        self.assertFalse(got['search']['complete'])

    def test_direct_preprint_association_never_scores(self):
        a=dict(pmid='42',title='Pembrolizumab in bladder cancer',abstract=NCT+' Patients were randomized. Median overall survival was 10 months.',
               types=['Preprint','Randomized Controlled Trial'],date='2026-04-04',indexed='2026-04-10',registry=[])
        spec=lit._prepare(dict(ENTRY,name='Pembrolizumab'),lit._LIMITS['full'])
        p,reason=lit._classify(spec,a,'2026-12-04')
        self.assertEqual(reason,'protocol_only');self.assertEqual(p['source_type'],'preprint')
        self.assertFalse(p['individual_effect_verified'])
        self.assertEqual(lit._classify(spec,dict(a,notice=True),'2026-12-04')[1],'excluded_design')
