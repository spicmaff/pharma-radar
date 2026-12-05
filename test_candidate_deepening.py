"""Durable and concurrent operator continuation of a specific dated dossier."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

import candidate_deepening as app


RUN='a'*32
KEY='b'*18
NCT='NCT00001234'
DAY='2026-03-19'


def paper(pmid,kind='primary_candidate'):
    return dict(pmid=str(pmid),id='pubmed-'+str(pmid),title='Report '+str(pmid),date='2026-01-01',
                relationship=kind,matched_ncts=[NCT],url='https://pubmed.ncbi.nlm.nih.gov/'+str(pmid)+'/')


def checkpoint(ids, cursor='next', remaining=2, unknown=False):
    return dict(cutoff=DAY,status='ok',papers=[paper(i) for i in ids],protocol_papers=[],
                search=dict(cutoff=DAY,requests=2,screened=len(ids),stages=[dict(screened=len(ids),status='ok')],
                            depth=dict(policy='real-policy',scope_key='abc',resume_token=cursor,
                                       seen_pmids=[str(i) for i in ids],protocol_ids=[],
                                       remaining=remaining,remaining_unknown=unknown,exhaustive=not cursor and not unknown)))


def continuation(ids,next_cursor=None,remaining=0,unknown=False):
    result=checkpoint(ids,next_cursor,remaining,unknown)
    result['continuation']=dict(status='advanced' if next_cursor else 'exhausted',next_token=next_cursor,
                                more=bool(next_cursor),remaining=remaining,remaining_unknown=unknown,
                                requests=1,cache_hits=0,elapsed_ms=20,pages=[dict(screened=2,stage='registry',provider='PubMed',status='ok')])
    return result


class CandidateDeepening(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for obj,key,val in ((app.store,'DATA',self.root/'data'),(app.decision_hub,'ROOT',self.root/'archive')):
            call=patch.object(obj,key,val);call.start();self.addCleanup(call.stop)
        self.path=self.card()
        self.original=self.path.read_bytes()

    def card(self,key=KEY,legacy=False,empty=False):
        scope=dict(candidate={'name':'Agent X','key':key,'aliases':['Agent X']},
                   query={'mode':'full','end':DAY,'question':'private freeform'},ncts=[NCT],conditions=['Breast Cancer'],
                   study_conditions={NCT:['Breast Cancer']},cohort_status={NCT:'in_scope'})
        record=checkpoint([100],None,0) if empty else checkpoint([100])
        card=dict(key=key,name='Agent X',kind='molecule',version='archived',ncts=[NCT],conditions=['Breast Cancer'],
                  clinical=[dict(nct=NCT,conditions=['Breast Cancer'])],research_scope=scope,papers=record,evidence={'as_of':DAY})
        if legacy:
            del card['research_scope'];record.pop('search')
        file=self.root/'archive'/RUN/(key+'.json');file.parent.mkdir(exist_ok=True,parents=True)
        file.write_text(json.dumps(card));return file

    def request(self,action='status',key=KEY,**kw):
        return app.dispatch(dict(action=action,id=RUN,key=key,**kw))

    def terminal(self,key=KEY):
        until=time.monotonic()+6
        while time.monotonic()<until:
            v=self.request(key=key)
            if v['state'] not in app.ACTIVE:return v
            time.sleep(.015)
        self.fail('worker did not finish')

    def test_revision_and_parallel_posts_advance_the_cursor_once(self):
        entered=threading.Event(); release=threading.Event()
        def follow(scope,previous,cursor,max_pages):
            self.assertNotIn('question',scope['query'])
            self.assertEqual(max_pages,3)
            entered.set();self.assertTrue(release.wait(5))
            result=continuation([100,101],next_cursor='round2',remaining=2) if cursor=='next' else continuation([100,101,102])
            result['protocol_papers']=[paper(101,'protocol_associated')]
            return result
        with patch.object(app.decision_lit_search,'continue_candidate',side_effect=follow) as call:
            self.assertEqual(self.request()['state'],'idle')
            self.assertFalse((app.store.DATA/'candidate-deepening-v1').exists())
            with ThreadPoolExecutor(5) as pool:
                results=list(pool.map(lambda _:self.request('start',revision=0),range(5)))
            self.assertTrue(entered.wait(2));self.assertEqual({v['revision'] for v in results},{1})
            self.assertEqual(call.call_count,1);release.set()
            one=self.terminal()
            self.assertEqual((one['new_count'],one['additional_screened'],one['remaining'],one['state']),(1,2,2,'done'))
            self.assertFalse(one['papers'][0]['individual_effect_verified'])
            self.assertEqual(self.request('start',revision=0)['revision'],1)
            self.assertEqual(self.request('start')['revision'],1)
            self.request('start',revision=1)
            two=self.terminal()
            self.assertEqual((two['new_count'],two['additional_screened'],two['additional_unique_screened'],two['state']),
                             (2,4,2,'exhausted'))
            self.assertFalse(two['can_continue'])
            self.assertEqual([x['revision'] for x in two['rounds']],[1,2])
            self.assertEqual(self.request('start',revision=2)['revision'],2)
            self.assertEqual(call.call_count,2)
            self.assertFalse(any(k.startswith('_') for k in two))
        self.assertEqual(self.path.read_bytes(),self.original)

    def test_archive_restart_preserves_cutoff_and_does_not_count_old_pmid(self):
        self.path=self.card(legacy=True);before=self.path.read_bytes()
        with patch.object(app.decision_papers,'analyze',return_value=checkpoint([100,200],'more')) as first:
            self.assertEqual(self.request()['basis'],'archive_restart')
            self.request('start')
            answer=self.terminal()
            self.assertEqual((answer['new_count'],answer['additional_unique_screened']), (1,1))
            self.assertEqual(answer['papers'][0]['pmid'],'200')
            _,ncts,_,cutoff=first.call_args.args
            self.assertEqual((ncts,cutoff),([NCT],DAY))
            self.assertEqual(first.call_args.kwargs['scope']['cohort_status'][NCT],'cohort_unverified')
        self.assertEqual(self.path.read_bytes(),before)
        self.card(empty=True)
        new=self.request()
        self.assertNotEqual(new['session_id'],answer['session_id'])
        self.assertEqual((new['state'],new['revision']),('exhausted',0))

    def test_abandoned_worker_recovers_same_revision_and_api_errors(self):
        card,sha=app._anchor(RUN,KEY);data=app._first(card,sha)
        path=app.store.DATA/'candidate-deepening-v1'/RUN/KEY/sha/'session.json'
        data.update(revision=1,state='running',can_continue=False)
        app.decision_hub.save(path,data)
        with patch.object(app.decision_lit_search,'continue_candidate',side_effect=RuntimeError('test')):
            v=self.terminal()
            self.assertEqual((v['state'],v['revision']),('error',1))
            self.assertEqual(v['new_count'],0)
        with patch.object(app.decision_lit_search,'continue_candidate',return_value=continuation([100,102])) as again:
            self.request('start',revision=1)
            v=self.terminal();self.assertEqual((v['state'],v['new_count'],v['revision']),('exhausted',1,2))
            self.assertEqual(again.call_args.args[2],'next')

    def test_concurrent_source_work_is_bounded_across_different_cards(self):
        keys=[KEY,'c'*18,'d'*18]
        for k in keys[1:]: self.card(k)
        both=threading.Event();release=threading.Event();guard=threading.Lock();started=[]
        def follow(scope,prev,cursor,max_pages):
            with guard:
                started.append(1)
                if len(started)==2:both.set()
            self.assertTrue(release.wait(5))
            return continuation([100,8])
        with patch.object(app.decision_lit_search,'continue_candidate',side_effect=follow):
            for k in keys[:2]:self.request('start',k,revision=0)
            self.assertTrue(both.wait(2))
            blocked=self.request('start',keys[2],revision=0)
            self.assertTrue(blocked['busy']);self.assertEqual(blocked['revision'],0)
            release.set()
            for k in keys[:2]:self.terminal(k)
            self.request('start',keys[2],revision=0)
            self.assertEqual(self.terminal(keys[2])['new_count'],1)

    def test_conference_doi_survives_without_pmid_and_deduplicates_followup(self):
        doi='10.1136/jitc-2025-SITC2025.1321'
        abstract=dict(doi=doi,title='TIL phase I',url='https://jitc.bmj.com/content/13/Suppl_3/A1559.full.pdf',
                      source_type='conference_abstract',source_label='Тезисы конференции',
                      relationship='protocol_associated',matched_ncts=['NCT05768347'],locator='Abstract 1321, Trial Registration')
        plus=continuation([100],next_cursor='two',remaining=1)
        plus['protocol_papers']=[abstract,dict(abstract,doi=doi.lower())]
        later=continuation([100,3434])
        later['papers'][-1].update(doi=doi.lower())
        with patch.object(app.decision_lit_search,'continue_candidate',side_effect=[plus,later]):
            self.request('start'); one=self.terminal()
            self.assertEqual((one['new_source_count'],one['new_count']), (1,0))
            row,=one['papers']
            self.assertEqual((row['url'],row['source_type'],row['relationship']),
                             ('https://doi.org/'+doi,'conference_abstract','protocol_associated'))
            self.assertFalse(row['individual_effect_verified'])
            self.request('start',revision=1); two=self.terminal()
            self.assertEqual((two['new_source_count'],two['new_count']),(1,1))
            self.assertEqual(two['papers'][0]['pmid'],'3434')
            self.assertEqual(two['last']['new_count'],1)
        bridged=app._papers(dict(papers=[paper(3434),abstract,dict(paper(3434),doi=doi)]))
        self.assertEqual(len(bridged),1)
        unsafe=dict(abstract,doi='10.1136/invalid?redirect=http://example.com')
        self.assertEqual(app._papers({'protocol_papers':[unsafe]}),{})

    def test_unknown_remaining_without_cursor_is_not_exhaustion(self):
        self.card(legacy=True)
        with patch.object(app.decision_papers,'analyze',return_value=checkpoint([100],None,0,True)):
            self.request('start')
            v=self.terminal();self.assertEqual(v['state'],'partial')
            self.assertTrue(v['can_continue'] and v['remaining_unknown'])
        for bad in (-1,True,'0'):
            with self.assertRaises(ValueError):self.request('start',revision=bad)
        with self.assertRaises(ValueError):self.request('start',url='https://example.com')
        with self.assertRaises(ValueError):self.request(key='../x')


if __name__=='__main__':
    unittest.main()
