"""Synthetic source-routing checks; never evidence of market or license rights."""
from copy import deepcopy
import unittest

from biomedical_normalization.contract import digest
import publication_evidence_runtime as publication
import semantic_enforcement as enforcement
import semantic_query
from semantic_predicates import verify_record_scope
from test_publication_evidence_runtime import xml, snap, compiled, admitted, card


def market_compiled():
    c = compiled(exclusions=[{'kind':'market_country','value':'US'}])
    c['constraints'] = [{'id':'market-1','kind':'market_country','value':'US','polarity':'exclude',
                        'source':{'start':0,'end':17,'text':'outside US market'},'enforcement':'post_filter'}]
    c['interpretation_hash'] = digest(c)
    return c


class PublicationMarketObligations(unittest.TestCase):
    def test_real_publication_admission_defers_market_predicate_without_mutation(self):
        c = market_compiled(); before = deepcopy(c)
        out = admitted(c)
        self.assertEqual(c,before)
        self.assertEqual(len(out['accepted']),1)
        verdict = out['accepted'][0]['scope_verification']
        self.assertTrue(verdict['passed'])
        self.assertEqual(verdict['status'],'verified')
        self.assertEqual(verdict['verification_scope'],'clinical_publication_admission')
        self.assertFalse(verdict['all_user_obligations_resolved'])
        self.assertFalse(verdict['commercial_obligations_closed'])
        pending = verdict['pending_obligations'][0]
        self.assertEqual(pending['status'],'deferred_to_commercial_review')
        self.assertEqual(pending['assessment'],'not_assessed')
        self.assertFalse(pending['rights_verified'])
        self.assertFalse(pending['jurisdiction_verified'])
        self.assertEqual(pending['constraint'],c['retrieval']['exclusions'][0])
        self.assertEqual(pending['original_constraints'],c['constraints'])
        self.assertEqual(pending['interpretation_hash'],c['interpretation_hash'])
        self.assertEqual(pending['source_record']['source_snapshot_sha256'],snap()['sha256'])
        check = next(x for x in verdict['checks'] if x['kind']=='exclude_market_country')
        self.assertEqual(check['status'],'not_applicable')
        self.assertFalse(check['jurisdiction_verified'])

    def test_compiler_market_exclusion_reaches_synthetic_publication(self):
        c = semantic_query.compile_query('Оцените bevacizumab для лицензирования за пределами США для метастатического колоректального рака по состоянию на 31.12.2012.',today='2012-12-31',use_model=False)
        self.assertEqual(c['status'],'admitted',c.get('unresolved'))
        body = xml(title='SYNTHETIC bevacizumab in metastatic colorectal cancer',
            methods='Patients with metastatic colorectal cancer received bevacizumab or placebo.',
            results='Progression-free survival with bevacizumab versus placebo: hazard ratio 0.62; 95% CI 0.41 to 0.93.')
        out = publication.extract_publications([snap(body)],c)
        self.assertEqual(len(out['accepted']),1,out['held'])
        self.assertEqual(out['accepted'][0]['scope_verification']['pending_obligations'][0]['value'],'US')

    def test_pending_obligation_survives_card_calculation_and_source_replay(self):
        c = market_compiled(); evidence = admitted(c)
        article = evidence['accepted'][0]
        pending = article['scope_verification']['pending_obligations']
        self.assertEqual(article['record']['semantic_scope']['pending_obligations'],pending)
        out = publication.attach_publications(card(c),evidence,c)
        attached = out['publication_evidence']['accepted'][0]
        self.assertEqual(attached['scope_verification']['pending_obligations'],pending)
        self.assertEqual(attached['record']['semantic_scope']['pending_obligations'],pending)
        self.assertTrue(publication.verify_attached(out)['valid'])
        self.assertEqual(out['publication_evidence']['compiled'],c)
        self.assertFalse(attached['scope_verification']['commercial_obligations_closed'])

    def test_study_site_exclusion_remains_strict(self):
        c = compiled(exclusions=[{'kind':'country','value':'US'}])
        c['constraints'] = [{'kind':'country','value':'US','polarity':'exclude'}]
        out = admitted(c)
        self.assertEqual(out['accepted'],[])
        v = out['held'][0]['verdict']
        self.assertFalse(v['passed'])
        self.assertNotIn('pending_obligations',v)
        check = next(x for x in v['checks'] if x['kind']=='exclude_country')
        self.assertFalse(check['passed'])
        self.assertEqual(check['status'],'unknown')

    def test_commercial_deferral_cannot_hide_missing_study_geography(self):
        c = market_compiled()
        c['retrieval']['exclusions'].append({'kind':'country','value':'US'})
        c['constraints'].append({'kind':'country','value':'US','polarity':'exclude'})
        out = admitted(c)
        self.assertEqual(out['accepted'],[])
        v = out['held'][0]['verdict']
        self.assertFalse(v['passed'])
        self.assertEqual(len(v['pending_obligations']),1)
        self.assertEqual(v['pending_obligations'][0]['kind'],'market_country')

    def test_nonpublication_behavior_is_unchanged(self):
        c = market_compiled()
        record = deepcopy(admitted(compiled())['accepted'][0]['record'])
        for event in ('regulatory','trial_results','trial_first'):
            record['event']=event;record['countries']=['US']
            v = enforcement._basic_record_verdict(record,c)
            self.assertNotIn('pending_obligations',v)
            row = next(x for x in v['checks'] if x['kind']=='exclude_market_country')
            self.assertFalse(row['passed'])
            self.assertEqual(row['status'],'unknown')

    def test_inherited_market_constraint_is_retained(self):
        c = market_compiled()
        inherited = {'status':'inherited','constraint':c['constraints'][0]}
        c['constraints']=[];c['inherited_constraints']=[inherited]
        out = admitted(c)
        self.assertEqual(out['accepted'][0]['scope_verification']['pending_obligations'][0]['inherited_constraints'],[inherited])

    def test_event_ledger_and_original_query_constraint_are_preserved(self):
        c = market_compiled()
        item = deepcopy(admitted(c)['accepted'][0]['record'])
        request={'semantic_query':c,'items':[item],'event_ledger':[{'event_id':item['event_id'],'source':'synthetic'}]}
        out=enforcement.enforce_items(request)
        self.assertEqual(out['event_ledger'],request['event_ledger'])
        self.assertEqual(out['semantic_query'],c)
        self.assertEqual(len(out['items']),1)
        self.assertFalse(out['items'][0]['semantic_scope']['commercial_obligations_closed'])


if __name__=='__main__':unittest.main()
