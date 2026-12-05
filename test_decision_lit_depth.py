import json
import unittest
from unittest.mock import patch

import decision_lit_search as lit
import decision_lit_depth as depth

END='2025-06-01'
NCT='NCT04223856'

def entry(i=1,nct=None):
    name=f'Trialdrug{i}'
    nct=nct or f'NCT{i:08d}'
    scope=dict(query=dict(mode='full',indication='Bladder Cancer',end=END,question='PRIVATE QUESTION'),
               candidate=dict(key=str(i),name=name,kind='molecule',aliases=[name]),ncts=[nct],
               conditions=['Bladder Cancer'],study_conditions={nct:['Bladder Cancer']},cohort_status={nct:'in_scope'})
    return dict(key=str(i),name=name,ncts=[nct],conditions=['Bladder Cancer'],scope=scope)

def article(i,name,nct):
    return dict(pmid=str(i),date='2024-01-01',indexed='2024-01-03',journal='Journal',registry=[nct],
                title=name+' in bladder cancer',abstract='The primary endpoint was overall survival. Patients were randomized. Median overall survival was 10 months.',
                types=['Randomized Controlled Trial'])

class FullDepth(unittest.TestCase):
    def test_prefetch_ids_and_real_pubmed_offset(self):
        def ncbi(service,params,**kwargs):
            if service=='esearch':
                ids=[str(i+1) for i in range(params['retstart'],min(110,params['retstart']+params['retmax']))]
                return json.dumps(dict(esearchresult=dict(idlist=ids,count='110'))).encode()
            return ('<PubmedArticleSet>'+''.join('<PubmedArticle><MedlineCitation><PMID>'+i+'</PMID></MedlineCitation></PubmedArticle>' for i in params['id'].split(','))+'</PubmedArticleSet>').encode()
        plan=dict(ncts=[NCT],names=['trialdrug'],terms=['bladder cancer'],_paging=True,_offset=0)
        with patch.object(lit.ql,'_ncbi',side_effect=ncbi) as api:
            _,total,k=lit._read(lit._Budget('full'),'PubMed','registry',plan,END,32)
            self.assertEqual(len(plan['_next_ids']),64)
            plan.update(_offset=32,_pending_ids=plan['_next_ids'],_total=total)
            rows,_,_=lit._read(lit._Budget('full'),'PubMed','registry',plan,END,32)
            self.assertEqual(rows[0]['pmid'],'33')
            self.assertEqual([x.args[0] for x in api.call_args_list],['esearch','efetch','efetch'])
            fresh=dict(plan,_offset=96,_pending_ids=[])
            rows,_,n=lit._read(lit._Budget('full'),'PubMed','registry',fresh,END,32)
            self.assertEqual((rows[0]['pmid'],n),('97',14))

    def test_87_independent_budgets_find_third_page(self):
        calls=[]
        def read(b,provider,kind,plan,end,limit):
            b.take()
            if kind=='registry':
                calls.append(('shared',len(plan['ncts'])))
                return [],0,0
            name=plan['names'][0];i=int(name.removeprefix('trialdrug'))
            start=plan.get('_offset',0)
            calls.append((name,start))
            if plan.get('title_only'):
                return [],0,0
            vals=[article(i*1000+j+1,name if j==66 else 'Another medicine',f'NCT{i+9000000:08d}' if j!=66 else f'NCT{i:08d}')
                  for j in range(start,min(72,start+limit))]
            return vals,72,len(vals)
        cards=[entry(i) for i in range(1,88)];out={}
        with patch.object(lit,'_read',side_effect=read):
            for start in range(0,len(cards),5):
                out.update(lit.batch(cards[start:start+5],END))
        self.assertEqual(len(out),87)
        self.assertEqual(sum(name=='shared' for name,_ in calls),18)
        for e in cards:
            r=out[e['key']];d=r['search']['depth']
            self.assertTrue(any(p['pmid']==str(int(e['key'])*1000+67) for p in r['papers']))
            self.assertLessEqual(d['requests'],d['max_requests'])
            self.assertTrue(any(p['offset']==64 for p in r['search']['stages']))
            self.assertEqual(d['remaining'],0)
        self.assertTrue(all('PRIVATE' not in p['query'] for p in out['1']['search']['stages']))

    def test_serialized_resume_stale_and_exhaustion(self):
        e=entry(3,NCT)
        def read(b,prov,stage,p,end,limit):
            b.take()
            if stage=='registry':
                return [],0,0
            start=p.get('_offset',0)
            rows=[article(20000+i,e['name'],NCT) for i in range(start,min(420,start+limit))]
            return rows,420,len(rows)
        with patch.object(lit,'_read',side_effect=read):
            first=lit.batch([e],END,grouped=False)['3']
            token=first['search']['depth']['resume_token']
            self.assertEqual(first['search']['depth']['remaining'],100)
            self.assertEqual(first['search']['limits']['max_requests'],18)
            self.assertEqual((len(first['papers']),len(first['sources']),first['search']['matched']),(320,320,320))
            saved=json.loads(json.dumps(first))
            next_=lit.continue_candidate(e['scope'],saved,token,max_pages=2)
            step=next_['continuation']
            self.assertEqual(step['status'],'advanced')
            self.assertEqual([p['offset'] for p in step['pages']],[320,352])
            self.assertEqual((step['new_refs'],step['remaining']),(64,36))
            self.assertNotEqual(token,step['next_token'])
            self.assertEqual(saved,first)
            stale=lit.continue_candidate(e['scope'],next_,token)
            self.assertEqual((stale['continuation']['status'],stale['continuation']['requests']),('stale_cursor',0))
            last=lit.continue_candidate(e['scope'],json.loads(json.dumps(next_)),step['next_token'])
            self.assertEqual((last['continuation']['status'],last['continuation']['remaining']),('exhausted',0))
            self.assertIsNone(last['continuation']['next_token'])
            self.assertEqual(len(last['papers']),len({p['pmid'] for p in last['papers']}))

    def test_europe_provider_cursor_is_pinned_and_stalls_are_visible(self):
        e=entry(7);seen=[]
        def read(b,provider,stage,p,end,limit):
            b.take()
            if stage=='registry':return [],0,0
            if provider=='PubMed':raise TimeoutError()
            seen.append((p.get('_offset'),p.get('_cursor')))
            off=p.get('_offset',0)
            p['_next_cursor']='next-'+str(off+limit)
            rows=[article(7000+i,e['name'],e['ncts'][0]) for i in range(off,min(39,off+limit))]
            return rows,39,len(rows)
        with patch.object(lit,'_read',side_effect=read):
            val=lit.batch([e],END,grouped=False)['7']
        self.assertEqual(seen,[(0,None),(16,'next-16'),(32,'next-32')])
        self.assertTrue(val['search']['depth']['exhaustive'])
        self.assertFalse(val['search']['depth']['remaining_unknown'])

    def test_safety_gap_target_and_mixed_cohort(self):
        e=entry(4,NCT);seen=[]
        def read(b,provider,stage,p,end,limit):
            b.take();seen.append(lit._query(provider,stage,p,end))
            if p.get('safety'):
                return [article(93,e['name'],NCT),article(94,e['name'],'NCT01866319')],2,2
            return [],0,0
        with patch.object(lit,'_read',side_effect=read):
            old=lit.batch([e],END,grouped=False)['4']
            got=lit.deepen(old,e['scope'],[dict(nct=NCT)],gap=dict(code='safety_evidence',nct=NCT))
            twice=lit.deepen(got,e['scope'],[],gap=dict(code='safety_evidence',nct=NCT))
        self.assertEqual(got['deepening']['source_ids'],['pubmed-93'])
        self.assertIn('adverse events',seen[-1]);self.assertIn(NCT,seen[-1])
        self.assertEqual(twice['deepening']['requests'],0)
        e['scope']['cohort_status'][NCT]='mixed_indications'
        spec=lit._prepare(e,lit._LIMITS['full'])
        p,_=lit._classify(spec,article(93,e['name'],NCT),END)
        self.assertEqual(p['relationship'],'protocol_associated')
        self.assertFalse(p['individual_effect_verified'])
