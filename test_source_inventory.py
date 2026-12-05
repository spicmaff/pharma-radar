from unittest import TestCase
from unittest.mock import patch
import json

class SourceInventory(TestCase):
    def test_dictionary_snapshot_has_units_and_no_cross_source_sum(self):
        import source_inventory as m
        state=m.inventory()
        self.assertIn('schema',state)
        self.assertNotIn('world_total',state)
        self.assertTrue(all(v.get('url') and v.get('as_of') and v.get('unit') for v in state['sources']))
        counts={v['id']:v for v in state['sources']}
        self.assertGreater(counts['ctgov']['count'],100000)
        self.assertGreater(counts['pubmed']['count'],counts['ctgov']['count'])
        self.assertIsNone(counts['who_ictrp']['count'])
        atlas=json.loads((m.BASE/'atlas_data.json').read_text())['compact']['inventory']
        self.assertEqual(next(v['count'] for v in state['local'] if v['id']=='atlas'),len({v['nct'] for v in atlas['records']}))

    def test_coincident_action_count_and_nct_are_different(self):
        import source_inventory as m
        q=dict(id='a'*32,params=dict(start='2026-01-01',end='2026-02-01',countries=['JP']),
               items=[dict(nct='NCT00000001',event_id='a'),dict(nct='NCT00000001',event_id='a'),dict(nct='NCT00000002',event_id='b')],
               event_ledger=[{'event_id':'a'},{'event_id':'b'}],coverage=[{'country':'JP','loaded':2,'results_total':None,'status':'partial'}])
        d=dict(total=87,done=87,state='done',counts={'watch':59,'resolve':28})
        view=m.query_view(q,d)
        self.assertEqual((view['unique_trials'],view['dated_events'],view['product_dossiers'],view['action_counts']['watch']),(2,2,87,59))
        self.assertIsNone(view['coverage'][0]['results_total'])
        self.assertIsNone(m.query_view({},None)['unique_trials'])
        with self.assertRaises(ValueError):m.inventory('../other')

    def test_catalogue_is_not_capped_at_59(self):
        import query_engine as e
        rows=[dict(id='code'+str(n),name='the-product-'+str(n)) for n in range(70)]
        q=' '.join(r['id'] for r in rows)
        self.assertEqual(e.resolve(q,rows),[r['id'] for r in rows])


class RegistryID(TestCase):
    def test_explicit_external_nct_independent_of_default_month(self):
        import query_registry_id as m
        import query_engine as e
        from test_decision_geo import trial
        n='NCT00000007';p=trial(7,('Japan',))['protocolSection']
        p['conditionsModule']={'conditions':['Bladder Cancer']}
        p['statusModule']['lastUpdatePostDateStruct']['date']='2022-10-10'
        p['statusModule'].pop('resultsFirstPostDateStruct')
        x=dict(question='Покажи '+n)
        with patch.object(m,'_fetch',return_value=[{'protocolSection':p}]) as upstream:
            m.lookup(x,e.params(x['question']),[n])
            self.assertEqual([r['nct'] for r in x['items']],[n])
            self.assertNotIn('Покажи',str(upstream.call_args_list))
            wrong=dict(question=n+' только в США с 01.01.2020 по 01.01.2023')
            m.lookup(wrong,e.params(wrong['question']),[n])
            self.assertFalse(wrong['items'])
            canada=dict(question=n+' только в Канаде')
            m.lookup(canada,e.params(canada['question']),[n])
            self.assertFalse(canada['items'])
            outside=dict(question=n+' в 2019')
            m.lookup(outside,e.params(outside['question']),[n])
            self.assertEqual(outside['params']['end'],'2019-12-31')
            self.assertFalse(outside['items'])
            phase=dict(question=n+' только фаза I')
            m.lookup(phase,e.params(phase['question']),[n])
            self.assertFalse(phase['items'])
            history=dict(question=n+' на 01.01.2020')
            m.lookup(history,e.params(history['question']),[n])
            self.assertFalse(history['items'])
            self.assertTrue(history['direct_registry']['newer_than_cutoff'])

    def test_private_words_and_missing_network(self):
        import query_registry_id as m,query_engine as e
        self.assertEqual(m.ids('private NCT00000001 NCT000000011 nct00000001'),['NCT00000001'])
        q=dict(question='Уточни NCT00000001')
        with patch.object(m,'_fetch',side_effect=TimeoutError):
            m.lookup(q,e.params(q['question']),['NCT00000001'])
        self.assertFalse(q['items'])
        self.assertEqual(q['source_coverage'][0]['status'],'unavailable')
        self.assertIsNone(q['source_coverage'][0]['loaded'])

    def test_expanded_phase_window_reads_fourth_page(self):
        import quality_early as e
        def page(country,group,start,end,condition,phases,token,bucket):
            index=int(token or '0')
            response=dict(studies=[dict(probe=index)],totalCount=4)
            if index<3:response['nextPageToken']=str(index+1)
            return response
        args=('US','updates','2026-01-01','2026-12-01','Melanoma',('PHASE1',),0)
        with patch.object(e,'_page',side_effect=page):
            self.assertEqual(e._collect(*args)[1]['reasons'],['page_limit'])
            result,meta=e._collect(*args,full=True)
        self.assertEqual(len(result),4)
        self.assertFalse(meta['truncated'])

class NamedFull(TestCase):
    def test_all_ordinary_modes_reenter_scope_pipeline_and_keep_archive_context_only(self):
        import query_engine as e,decision_hub,query_registry_id as direct
        from test_decision_geo import trial
        from test_release_search_v56 import isolated_query_acquisition
        n='NCT00000007'
        q='Разбери капивасертиб и его коммерческий потенциал в России'
        src=dict(id='capivasertib',name='Capivasertib',brand='Truqap',nct=n)
        profile=dict(id='capivasertib',name='Capivasertib',summary='Сохраненная оценка',sections=[dict(key='clinical')],sources=[dict(url='https://clinicaltrials.gov/study/'+n)])
        p=trial(7,('Japan',),'Capivasertib')['protocolSection']
        p['armsInterventionsModule']['interventions'].append(dict(type='DRUG',name='Fulvestrant'))
        for speed in ('fast','full','deep'):
            x=dict(id='a'*32,question=q,speed=speed)
            with isolated_query_acquisition() as enrichment, \
                 patch.object(e.store,'db'),patch.object(e.store,'asset_list',return_value=[src]),patch.object(e.query_asset,'profile',return_value=profile),\
                 patch.object(e,'model',return_value=''),patch.object(e,'save'),patch.object(e,'LIMIT'),patch.object(e.R,'begin'),patch.object(e.R,'finish'),\
                 patch.object(e.query_replay,'link'),patch.object(direct,'_fetch',return_value=[{'protocolSection':p}]) as upstream,patch.object(decision_hub,'ensure') as ensure:
                e.research(x)
            self.assertEqual(x['state'],'done')
            self.assertNotEqual(x['summary'],profile['summary'])
            self.assertNotIn('profiles',x)
            self.assertTrue(x['stored_profiles_context']['context_only'])
            self.assertEqual(x['stored_profiles_context']['profiles'],[profile])
            self.assertEqual(x['params']['countries'],['US','JP','CN'])
            self.assertEqual(x['semantic_query']['retrieval']['market_countries'],['RU'])
            self.assertTrue(x.get('event_ledger'))
            self.assertEqual({r['name'] for r in x['items']},{'Capivasertib'})
            ensure.assert_called_once()
            self.assertEqual(upstream.call_args.args[0],[n])
            enrichment.assert_called_once()
            self.assertEqual(x['integration_research']['status'],'not_run')
            self.assertEqual(x['retrieval_evidence']['candidates'],[])
            self.assertEqual(x['retrieval_admission']['requested'],[])
