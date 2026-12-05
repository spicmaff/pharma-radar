import unittest,json
import quality_check as q
class GraphTests(unittest.TestCase):
 def test_all(self):
  p={'sources':[dict(id='s',integrity='verified')],'records':[dict(id='r',source_id='s')]}
  r={'clinical':{'state':'supported','evidence_ids':['r'],'estimate':{'low':1,'high':2}}}
  a=q.verify(p,r,['clinical']);self.assertEqual(a['state'],'linked');self.assertEqual(a['metrics']['clinical']['values']['estimate']['low'],1)
  r['clinical']['estimate']['low']=0;self.assertNotEqual(a['fingerprint'],q.verify(p,r,['clinical'])['fingerprint'])
 def test_faults(self):
  a=q.verify({'sources':[],'records':[]},{'market':dict(evidence_ids=['missing'],state='disputed')},['market','clinical'])
  self.assertTrue(a['faults']);self.assertIn('market',a['flags']);self.assertIn('clinical',a['missing'])
 def test_phases(self):
  from query_engine import early_phases
  for q in ('фазы I/II','I и II фазы','ранние фазы'):self.assertEqual(len(early_phases(q)),2)
  self.assertEqual(early_phases('фаза III'),[])
 def test_no_transfer(self):
  from quality_board import similarities
  rows=[dict(nct=str(i),kind='antibody',phase='PHASE2',conditions=['C'],products=[p]) for i,p in enumerate(('A','A','B'))]
  similarities(rows);self.assertEqual(len(rows[0]['peers']),1);self.assertIsNone(rows[0]['reference']['interval'])

class ReferenceAdmissionTests(unittest.TestCase):
 def setUp(self):
  self.packet={'sources':[dict(id='source',integrity='verified')], 'records':[]}
  self.scope={'asset_id':'A','territory':'RU'}

 def check(self, results):
  return q.verify(self.packet, results, list(results), scope=self.scope)

 def test_each_emitted_reference_must_resolve(self):
  for key, value in (('observation_ids',['MISSING']),('binding_ids',['MISSING']),
                     ('calculation_id','MISSING'),('admitted_claim_ids',['MISSING'])):
   with self.subTest(key=key):
    graph=q.verify(self.packet, {'clinical':{'evidence_ids':[],key:value}}, ['clinical'])
    self.assertTrue(graph['faults'])
    self.assertFalse(graph['integrity_valid'])
    self.assertFalse(graph['admission_ready'])

 def test_existing_id_of_wrong_type_does_not_satisfy_reference(self):
  for key, value in (('observation_ids',['source']),('binding_ids',['source']),
                     ('calculation_id','source'),('admitted_claim_ids',['source'])):
   with self.subTest(key=key):
    graph=q.verify(self.packet, {'clinical':{'evidence_ids':[],key:value}}, ['clinical'])
    self.assertTrue(graph['faults'])

 def test_unknown_gate_does_not_corrupt_a_closed_graph(self):
  graph=q.verify(self.packet, {'rights':dict(state='unknown',evidence_ids=[])}, ['rights'])
  self.assertTrue(graph['integrity_valid'])
  self.assertFalse(graph['admission_ready'])
  self.assertTrue(graph['admission_blockers'])

 def test_diagnostic_history_does_not_disqualify_independent_support(self):
  self.packet['knowledge']=[dict(id='old',kind='ClaimVersion',status='withdrawn')]
  graph=self.check({'identity':dict(state='supported',evidence_ids=['source'])})
  self.assertTrue(graph['integrity_valid'])
  self.assertTrue(graph['admission_ready'])

 def test_recursive_support_status_and_scope_checked_for_current_calculation(self):
  for status,scope in [('retracted',self.scope),('accepted',dict(self.scope,territory='US'))]:
   with self.subTest(status=status):
    self.packet['knowledge']=[
     dict(id='in',kind='ParameterBinding',status=status,assessment_scope=scope),
     dict(id='calc',kind='Calculation',status='accepted',assessment_scope=self.scope,
          dependencies=[dict(parent='in',relation='derived_from')])]
    graph=self.check({'economics':dict(state='conditional',reason='meets_threshold',
                                       evidence_ids=[],calculation_id='calc')})
    self.assertTrue(graph['integrity_valid'])
    self.assertFalse(graph['admission_ready'])
    reason = 'inactive' if status=='retracted' else 'scope'
    self.assertIn(reason+':economics/k:in',graph['admission_blockers'])

 def test_supported_review_from_another_scope_does_not_admit(self):
  self.packet['records']=[dict(id='r',source_id='source',domain='rights',kind='gate_review',
                               status='accepted',scope=dict(self.scope,territory='US'))]
  graph=self.check({'rights':dict(state='supported',evidence_ids=['r'])})
  self.assertTrue(graph['integrity_valid'])
  self.assertFalse(graph['admission_ready'])

 def test_gate_requires_independent_review_for_positive_admission(self):
  self.packet['records']=[dict(id='r',source_id='source',domain='rights',kind='gate_review',
                               status='accepted',scope=self.scope)]
  graph=self.check({'rights':dict(state='supported',evidence_ids=['r'])})
  self.assertTrue(graph['integrity_valid'])
  self.assertFalse(graph['admission_ready'])

 def test_malformed_reference_is_not_discarded(self):
  graph=q.verify(self.packet, {'clinical':dict(evidence_ids=[],binding_ids=[None])}, ['clinical'])
  self.assertTrue(graph['faults'])
