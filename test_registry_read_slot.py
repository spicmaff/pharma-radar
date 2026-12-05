from copy import deepcopy
from unittest import TestCase
from trial_publication_lanes import reserved_registry_read

class RegistrySlot(TestCase):
    def setUp(self):
        nct='NCT43000000'
        self.r={'semantic_query':{'analysis':{'obligations':[{'kind':'primary_sources'}]},'retrieval':{'identifiers':[nct]}},
            'direct_registry':{'requested':[nct],'records':[{'nct':nct,'updated':'2010-10-10'}],
            'reference_hints':[{'nct':nct,'pmid':'956','source':'ClinicalTrials.gov','scientific_admission':False,
            'registry_relation':'DERIVED','protocol_version':'2010-10-10','reference_module_sha256':'a'*64}]}}

    def test_found_but_deferred_reference_gets_one_bounded_read(self):
        rank=[str(x) for x in range(945,960)]
        slot=reserved_registry_read(self.r,rank)
        self.assertEqual(slot['previous_reading_rank'],12)
        self.assertFalse(slot['selection_is_admission'])
        self.assertIsNone(reserved_registry_read(self.r,['955']))

    def test_conflict_wrong_trial_and_background_are_ineligible(self):
        for field,value in [('nct','NCT93000000'),('registry_relation','BACKGROUND'),('scientific_admission',True),('protocol_version','2012-01-01')]:
            r=deepcopy(self.r);r['direct_registry']['reference_hints'][0][field]=value
            self.assertIsNone(reserved_registry_read(r,['956']))
        self.r['retrieval_evidence']={'candidates':[{'identifier_conflicts':['id'],'identifiers':{'pmid':['956']}}]}
        self.assertIsNone(reserved_registry_read(self.r,['956']))
