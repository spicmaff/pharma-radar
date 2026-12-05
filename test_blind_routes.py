"""No real reviewer data are supplied by these tests."""
import csv
import io
import json
import unittest
from unittest.mock import patch

import blind_routes as br
import export_rights

X='request_expert'
Y='defer_route'
Z='shortlist_for_review'

def matrix(txt):
    return list(csv.reader(io.StringIO(txt.removeprefix('\ufeff')),delimiter=';'))

def encode(rows):
    b=io.StringIO(newline='')
    csv.writer(b,delimiter=';').writerows(rows)
    return b.getvalue()

class BlindRoutesTests(unittest.TestCase):
    def setUp(self):
        mock=patch.object(export_rights,'denied_hashes',return_value=frozenset())
        self.denied=mock.start()
        self.addCleanup(mock.stop)
        self.base=br.dispatch({})
        self.t=self.base['templates']
        self.cases=[(r['asset_id'],r['route']) for r in self.base['rows']]

    def fill(self,role,actions):
        grid=matrix(self.t[role])
        for r in grid[1:]:
            i=self.cases.index((r[3],r[7]))
            if i<len(actions) and actions[i]:
                r[-2:]=[actions[i],'yes'] if isinstance(actions[i],str) else actions[i]
        return encode(grid)

    def check_votes(self,a,b):
        return br.dispatch({'A':self.fill('A',a),'B':self.fill('B',b)})['summary']

    def test_pinned_design(self):
        d=self.base
        self.assertEqual(len(d['source_index']),6)
        self.assertEqual(len(set(self.cases)),24)
        self.assertEqual(set(k[1] for k in self.cases),set(br.ROUTES))
        self.assertEqual(len({x['manifest'] for x in d['source_index']}),6)
        self.assertEqual(len(set(d['reviewers'].values())),2)
        self.assertEqual(len(d['run_sha256']),64)
        self.assertEqual(d['summary']['machine_requests'],24)
        self.assertEqual(br.dispatch({})['templates'],self.t)

    def test_blank_distinct_pseudonyms_and_shuffle_no_labels(self):
        self.assertNotEqual([x[3:8] for x in matrix(self.t['A'])],[x[3:8] for x in matrix(self.t['B'])])
        for role in 'AB':
            raw=self.t[role]
            self.assertNotIn(self.base['reviewers']['B' if role=='A' else 'A'],raw)
            for code in br.CHOICES:self.assertNotIn(code,raw)
            self.assertEqual(len(matrix(raw)),25)
            for row in matrix(raw)[1:]:
                self.assertEqual(row[-2:],['',''])
                self.assertEqual(row[1],self.base['reviewers'][role])
            self.assertNotIn('machine',json.dumps(self.base['source_index']))

    def test_zero_observations_do_not_become_zero_agreement(self):
        s=br.dispatch(self.t)['summary']
        for k in ('agreement','kappa','human_agreement','machine_kappa','classified_agreement'):
            self.assertIsNone(s[k])
        self.assertEqual(s['status_counts'],{'missing':24})

    def test_one_sided_counts_only(self):
        d=br.dispatch({'B':self.fill('B',[X]*24)})
        self.assertEqual(d['summary']['rated_b'],24)
        self.assertIsNone(d['summary']['agreement'])
        self.assertEqual(d['summary']['paired'],0)

    def test_consensus_not_majority_and_abstention_not_negative(self):
        s=self.check_votes([X,Y,Z,None,'abstain',('','no')],[X,Y,Y,Z,X,X])
        self.assertEqual(s['status_counts'],dict(match=1,mismatch=1,disagreement=1,
            missing=19,abstained=1,different_packet=1))
        self.assertEqual((s['paired'],s['comparable'],s['matches'],s['disagreements']),(3,2,1,1))
        self.assertAlmostEqual(s['agreement'],.5)
        self.assertAlmostEqual(s['human_agreement'],2/3)
        self.assertAlmostEqual(s['kappa'],.5)
        self.assertAlmostEqual(s['machine_kappa'],0)
        self.assertEqual(s['classified'],0)
        self.assertIsNone(s['classified_agreement'])

    def test_all_same_disposition_kappa_undefined(self):
        s=self.check_votes([X]*24,[X]*24)
        self.assertEqual(s['agreement'],1)
        self.assertIsNone(s['kappa'])
        self.assertEqual(s['matches'],24)
        self.assertEqual(s['classified'],0)

    def test_disagreement_is_not_label(self):
        s=self.check_votes([X,Y],[Y,X])
        self.assertEqual(s['kappa'],-1)
        self.assertEqual(s['comparable'],0)
        self.assertIsNone(s['agreement'])

    def test_nonunanimous_machine_disposition_excluded(self):
        panel=br._get()
        panel['items'][0]['full'][0]=Z
        with patch.object(br,'_get',return_value=panel):
            s=self.check_votes([X],[X])
            self.assertEqual(s['consensus'],1)
            self.assertEqual(s['comparable'],0)
            self.assertEqual(s['status_counts']['mixed_policies'],1)

    def test_form_version_assignment_scope_and_manifest_are_immutable(self):
        for col in range(9):
            rows=matrix(self.t['A']);rows[1][col]+='x'
            with self.subTest(col=col),self.assertRaises(ValueError):
                br.dispatch({'A':encode(rows)})

    def test_cross_assignment_rejected(self):
        for value in ({'A':self.t['B']},{'A':self.t['A'],'B':self.t['A']},{'C':''},[],{'A':None},{'A':'x'*19501}):
            with self.assertRaises(ValueError):br.dispatch(value)

    def test_invalid_answer_or_formula_rejected(self):
        for action in [('','yes'),(X,''),('=1+1','yes'),('a','no'),('anonymous','yes'),(X,'maybe')]:
            with self.assertRaises(ValueError):self.check_votes([action],[X])

    def test_missing_duplicate_columns_and_duplicates_fail(self):
        r=matrix(self.t['A'])
        for rows in (r[:1]+r[2:],r+[r[1]],r[:2]+r[1:2]+r[3:],[r[0]+['name']]+r[1:],[r[0],r[1][:-1]]+r[2:]):
            with self.assertRaises(ValueError):br.dispatch({'A':encode(rows)})

    def test_reordering_cannot_change_pairing(self):
        a=matrix(self.fill('A',[Y,X]))
        d=br.dispatch({'A':encode([a[0]]+a[1:][::-1]),'B':self.fill('B',[Y,X])})
        self.assertEqual(d['summary']['comparable'],2)
        self.assertEqual(d['summary']['agreement'],.5)
        self.assertEqual(d['summary']['kappa'],1)

    def test_legal_withdrawal_stops_form_reissue_and_scoring(self):
        self.denied.return_value={self.base['source_index'][0]['sources'][0]['sha256']}
        for body in ({},self.t):
            with self.assertRaises(ValueError):br.dispatch(body)

    def test_unpinned_artifact_fails_closed(self):
        with patch.object(br,'PIN','0'*64):
            with self.assertRaises(ValueError):br.dispatch({})
