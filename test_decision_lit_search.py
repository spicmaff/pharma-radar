import json
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import decision_bulk
import decision_papers
import decision_lit_search as lit

EV = 'NCT04223856'
KN = 'NCT02853305'
ME = 'NCT01866319'
SCOPE = dict(query=dict(indication='Bladder Cancer', terms=['Bladder Cancer', 'Urothelial Carcinoma'],
                        question='DO NOT SEND THIS OPERATOR QUESTION', start='2025-01-01', mode='full'),
             candidate=dict(name='Pembrolizumab', aliases=['Keytruda', 'MK-3475']),
             study_conditions={EV:['Urothelial Carcinoma'], KN:['Urothelial Carcinoma']})
ENTRY = dict(key='p', name='Pembrolizumab', ncts=[EV, KN], conditions=['Bladder Cancer'], scope=SCOPE)

def row(pmid, title, abstract, nct=None, types=('Randomized Controlled Trial',), **extra):
    return dict(pmid=str(pmid), title=title, abstract=abstract, types=list(types), registry=[nct] if nct else [],
                date='2024-03-01', indexed='2024-03-07', journal='Test journal', **extra)

class LiteratureSearch(unittest.TestCase):
    def entries(self, rows, entry=ENTRY):
        def read(budget, provider, stage, plan, end, limit):
            budget.take()
            return rows, len(rows), len(rows)
        with patch.object(lit, '_read', side_effect=read), patch.object(lit.protocol,'fetch',return_value=([],0,[],0)):
            return lit.batch([entry], '2025-06-01', grouped=False)[entry['key']]

    def test_primary_secondary_negative_wrong_population_and_dates(self):
        rows = [
            row(1,'Pembrolizumab plus another drug in untreated urothelial cancer',
                'The primary endpoints were overall survival and progression-free survival; patients were randomized. Median overall survival was 20 months.',EV),
            row(2,'Keytruda and chemotherapy in advanced urothelial carcinoma',
                'Patients were randomly assigned. The primary endpoint was overall survival. At final analysis, treatment did not significantly improve overall survival.',KN),
            row(3,'Pembrolizumab for advanced melanoma','Median survival was measured in this randomized trial.',ME),
            row(4,'Pembrolizumab in urothelial carcinoma: subgroup analysis','Subgroup report of the randomized trial '+EV),
            row(5,'Pembrolizumab for urothelial carcinoma','The review discusses '+EV,types=['Review']),
            row(6,'Pembrolizumab for upper tract urothelial carcinoma','Patients were randomized. Median survival was 18 months.',EV),
            row(7,'Pembrolizumab and bladder cancer','Patients were randomized. Median survival was 12 months.',EV),
            row(8,'Unrelated in bladder cancer','The primary end point was response. Median survival was 10 months.',EV),
            row(9,'Pembrolizumab for advanced melanoma','Earlier trials in patients with bladder cancer are discussed. Current patients were randomly assigned.',ME)]
        rows[6]['indexed']='2026-01-01'
        got=self.entries(rows)
        self.assertEqual(got['status'],'ok')
        papers={p['pmid']:p for p in got['papers']}
        self.assertEqual(set(papers),{'1','2','4','5'})
        self.assertEqual((papers['1']['relationship'],papers['1']['population_scope']),('primary_candidate','broader_population'))
        self.assertEqual(papers['2']['outcome_signal'],'explicit_negative')
        self.assertFalse(papers['1']['individual_effect_verified'])
        self.assertEqual(papers['4']['relationship'],'secondary')
        self.assertEqual(papers['5']['relationship'],'review')
        self.assertEqual(got['metrics']['primary_candidates'],2)
        self.assertEqual(got['metrics']['negative_reports'],1)
        self.assertEqual(got['search']['rejected'],5)
        self.assertEqual(got['search']['screened'],9)

    def test_stage_order_budgets_raw_question_and_modes(self):
        captured=[]
        def read(budget,provider,stage,plan,end,limit):
            budget.take()
            captured.append((provider, stage, lit._query(provider,stage,plan,end),limit))
            return [],62,0
        with patch.object(lit,'_read',side_effect=read):
            full=decision_papers.analyze(ENTRY['name'],ENTRY['ncts'],ENTRY['conditions'],'2025-06-01',scope=SCOPE)
            fast_scope=dict(SCOPE,query=dict(SCOPE['query'],mode='fast'))
            fast=decision_bulk.batch([dict(ENTRY,scope=fast_scope)],'2025-06-01')['p']
        self.assertEqual([x[1] for x in captured],['registry','product_condition']*2)
        self.assertNotIn('DO NOT SEND',str(captured))
        self.assertNotIn('2025-01-01',str(captured))
        self.assertIn('[si]',captured[0][2])
        self.assertIn('bladder',captured[1][2].lower())
        self.assertIn('mk-3475',captured[1][2].lower())
        self.assertGreater(full['search']['limits']['deadline_s'],fast['search']['limits']['deadline_s'])
        self.assertGreater(captured[0][3],captured[2][3])
        self.assertTrue(full['search']['truncated'])

    def test_fallback_partial_and_group_cap(self):
        calls=[]
        def read(budget,provider,stage,plan,end,limit):
            budget.take()
            calls.append((stage,provider))
            if stage=='registry' and provider=='Europe PMC':
                return [],0,0
            raise TimeoutError('secret')
        with patch.object(lit,'_read',side_effect=read):
            entries=[dict(ENTRY,key=str(i)) for i in range(10)]
            res=decision_bulk.batch(entries,'2025-06-01')
        a=res['0'];self.assertEqual(len(res),10)
        self.assertEqual(a['status'],'partial')
        self.assertFalse(a['search']['complete'])
        self.assertLessEqual(len(calls),a['search']['limits']['max_requests'])
        self.assertNotIn('secret',str(a))
        self.assertEqual(a['search']['scope'],'batch')
        self.assertIn('unavailable',[s['status'] for s in a['search']['stages']])
        self.assertEqual(a['search']['coverage'],'partial_source')

    def test_protocol_only_is_not_candidate_evidence(self):
        got=self.entries([row(10,'An alternative drug in bladder cancer','Patients were enrolled.',EV)])
        self.assertEqual(got['status'],'registry_only')
        self.assertEqual(got['papers'],[])
        self.assertEqual(got['metrics']['linked'],0)
        self.assertEqual(got['protocol_papers'][0]['matched_ncts'],[EV])
        no_identity=dict(ENTRY,name='Unknown / operator content',scope=dict(SCOPE,candidate=dict(aliases=[])))
        self.assertEqual(self.entries([],no_identity)['status'],'unresolved_identity')

    def test_fair_refinement_and_record_budget(self):
        calls=[]
        active=row(11,'Pembrolizumab in bladder cancer','The primary end point was response. Median survival was 10 months.',EV)
        def read(budget,provider,stage,plan,end,limit):
            budget.take()
            calls.append((stage,plan.copy(),limit))
            if stage=='registry':
                return [],0,0
            if not plan.get('title_only'):
                return [active],130,1
            return [],0,0
        other=dict(ENTRY,key='other',name='Capivasertib',ncts=[ME],scope=dict(SCOPE,candidate=dict(aliases=['Capivasertib'])))
        with patch.object(lit,'_read',side_effect=read):
            got=decision_bulk.batch([ENTRY,other],'2025-06-01')
        self.assertTrue(any(p['names']==['capivasertib'] and p.get('title_only') for _,p,_ in calls))
        self.assertIn(got['other']['status'],('bounded_empty','partial'))
        self.assertIn('candidate_title',[s['strategy'] for s in got['other']['search']['stages']])
        self.assertLessEqual(got['other']['search']['screened'],got['other']['search']['limits']['max_records'])

    def test_real_missing_records_and_excluded_books(self):
        xml=b'<PubmedArticleSet><PubmedBookArticle><BookDocument><PMID>1</PMID></BookDocument></PubmedBookArticle></PubmedArticleSet>'
        api=[b'{"esearchresult":{"idlist":["1"],"count":"1"}}',xml]
        with patch.object(lit.ql,'_ncbi',side_effect=api):
            vals,total,requested=lit._read(lit._Budget('full'),'PubMed','registry',dict(ncts=[EV],names=[],terms=[]),'2025-06-01',4)
        self.assertEqual((len(vals),total,requested),(1,1,1))
        self.assertEqual(self.entries(vals)['search']['excluded'],{'excluded_design':1})
        def partial(budget,*args):
            budget.take()
            return vals,2,2
        with patch.object(lit,'_read',side_effect=partial):
            result=lit.batch([ENTRY],'2025-06-01')['p']
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['search']['coverage'],'partial_response')
        self.assertEqual(result['search']['errors'][0]['reason'],'missing_records')

    def test_pubmed_structured_registry_accession_only(self):
        article=ET.fromstring('<PubmedArticle><MedlineCitation><PMID>1</PMID><Article><ArticleTitle>Title</ArticleTitle>'
           '<DataBankList><DataBank><DataBankName>ClinicalTrials.gov</DataBankName><AccessionNumberList>'
           '<AccessionNumber>NCT04223856</AccessionNumber></AccessionNumberList></DataBank><DataBank><DataBankName>Other</DataBankName>'
           '<AccessionNumberList><AccessionNumber>NCT01866319</AccessionNumber></AccessionNumberList></DataBank></DataBankList>'
           '</Article></MedlineCitation></PubmedArticle>')
        self.assertEqual(lit._xml_row(article)['registry'],[EV])

if __name__=='__main__':
    unittest.main()
