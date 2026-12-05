"""Control cohort tests; expert sign-off remains a separate decision."""
import copy,datetime,hashlib,json,unittest
from unittest.mock import patch
import novel_cases as mod

class Intake(unittest.TestCase):
    def setUp(self):
        m=patch.object(mod,'denied_hashes',return_value=set())
        self.denied=m.start()
        self.addCleanup(m.stop)
        self.rows=mod.dispatch({})['rows']
    def test_five_protocols_three_same_area(self):
        d=mod.dispatch({})
        self.assertEqual(d['count'],5)
        self.assertEqual(d['totals']['candidates'],4)
        self.assertEqual(d['totals']['regimen_only'],1)
        self.assertEqual(d['totals']['monitored'],5)
        self.assertEqual(len(set(r['modality'] for r in self.rows)),5)
        self.assertEqual({x['nct'] for x in mod.dispatch({'area':'oncology'})['rows']},{'NCT02142738','NCT04305496','NCT02348216'})
        for row in self.rows:
            self.assertEqual(row['world_novelty'],'unknown')
            self.assertEqual(len(row['sha256']),64)
            self.assertTrue(row['requires_expert'])
            self.assertNotIn('raw',row)
    def test_unavailable_plant(self):
        for mode in ['antibody','cell_therapy','small_molecule','peptide']:
            row,=mod.dispatch({'modality':mode,'own_capacity':'blocked'})['rows']
            self.assertTrue(row['assessment_candidate'] and row['monitoring'])
            self.assertCountEqual(row['review_routes'],['licensing_review','partnership_review'])
            self.assertEqual(row['own_manufacturing'],'blocked_under_declared_assumption')
        self.assertTrue(all(x['own_manufacturing']!='approved' for x in mod.dispatch({'own_capacity':'available'})['rows']))
    def test_regimen_is_not_two_new_assets(self):
        row,=mod.dispatch({'query':'ASpiRin'})['rows']
        self.assertFalse(row['assessment_candidate'])
        self.assertEqual(row['new_entities'],0)
        self.assertEqual(row['classification'],'regimen_of_known_components')
        self.assertIn('description',row['locator'])
        self.assertEqual(row['review_routes'],[])
        self.assertEqual(row['status'],'TERMINATED')
    def test_conflicting_arm_and_wrong_name(self):
        for r in mod._read():
            p=json.loads(r['raw'])['protocolSection']
            n=p['identificationModule']['nctId']
            p['armsInterventionsModule']['armGroups']=[]
            p['armsInterventionsModule']['interventions']=[dict(name='Placebo (semaglutide)',type='DRUG')]
            row=mod._classify(n,p,r,'unknown')
            self.assertFalse(row['assessment_candidate'])
            self.assertIsNone(row['new_entities'])
            self.assertEqual(row['identity_check'],'requires_review')
            self.assertEqual(row['review_routes'],[])
    def test_time_and_rights(self):
        self.assertEqual(mod.dispatch({'as_of':'2026-12-03'})['count'],0)
        self.assertEqual(mod.dispatch({'as_of':'2026-12-04'})['count'],5)
        self.denied.return_value={r['sha256'] for r in self.rows}
        d=mod.dispatch({})
        self.assertFalse(d['rows'])
        self.assertIsNone(d['processed_at'])
        self.assertEqual(d['totals']['by_area'],{})
    def test_bad_filters(self):
        for body in [{'as_of':'20261204'},{'as_of':'2019-02-29'},{'own_capacity':True},{'area':'unsupported'},{'query':'x'*121},{'modality':'x'},{'oracle':True},[]]:
            with self.assertRaises(ValueError):mod.dispatch(body)
    def test_digest_check(self):
        raw=mod.FILE.read_bytes()
        with patch.object(mod,'FILE') as f:
            f.read_bytes.return_value=raw+b' '
            with self.assertRaisesRegex(ValueError,'набор'):mod.dispatch({})
        d=json.loads(raw);d[0]['raw']+=' '
        changed=json.dumps(d).encode()
        with patch.object(mod,'FILE') as f,patch.object(mod,'PIN',hashlib.sha256(changed).hexdigest()):
            f.read_bytes.return_value=changed
            with self.assertRaisesRegex(ValueError,'исходный'):mod.dispatch({})
    def test_repeatable(self):
        req=dict(as_of='2026-12-04',own_capacity='blocked')
        self.assertEqual(mod.dispatch(req),mod.dispatch(req))

if __name__=='__main__':unittest.main()
