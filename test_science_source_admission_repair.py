"""Synthetic engineering regressions; no clinical gold or expected real outcomes."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import publication_evidence_runtime as publication
import regulatory_admission
import semantic_enforcement
import semantic_query
from retrieval_coverage import fda_events as fda
from retrieval_coverage.registries import FDACBERAdapter
from test_integration_validation_fda import (
    SourceTransport, query as fda_query, detail, DETAIL, LETTER, LETTER_TEXT,
    minimal_pdf, IDENTITY, text_pdf, REVIEW, REVIEW_TEXT, reseal,
)
from test_publication_evidence_runtime import compiled, query, xml, snap, card


def notices(*relations):
    return '<CommentsCorrectionsList>' + ''.join(
        '<CommentsCorrections RefType="'+kind+'"><RefSource>Later discussion, 2025.</RefSource>'
        '<PMID>900001234</PMID><Note>Contents not reviewed.</Note></CommentsCorrections>'
        for kind in relations) + '</CommentsCorrectionsList>'


class PrimaryReadingRepairTests(unittest.TestCase):
    def test_primary_beyond_budget_is_read_without_dropping_other_candidates(self):
        original = query(ids=tuple(str(900000001+i) for i in range(13)))
        candidate = original['retrieval_evidence']['candidates'][-1]
        candidate.update(title='Examplemab maintenance in Example disease',
                         abstract='Randomized maintenance comparison in Example disease.',
                         provenance=[{'metadata': {'publication_types': ['Randomized Controlled Trial']}}])
        before = deepcopy(original)
        seen = []
        def acquire(ids):
            seen.extend(ids)
            return xml(pmid='900000013')
        out = publication.enrich_query_record(original, acquire=acquire)
        evidence = out['publication_evidence']
        receipt = evidence['acquisition']
        self.assertEqual(original, before)
        self.assertEqual(seen[0], '900000013')
        self.assertEqual(len(seen), publication.MAX_PMIDS)
        self.assertEqual({*receipt['selected_pmids'], *receipt['deferred_pmids']},
                         {str(900000001+i) for i in range(13)})
        self.assertEqual(len(receipt['deferred_pmids']), 5)
        self.assertIn('evidence_unknown', receipt['deferred_status'])
        self.assertFalse(receipt['all_discovered_pmids_selected'])
        self.assertEqual(evidence['accepted'][0]['pmid'], '900000013')
        self.assertFalse(receipt['reading_priority'][0]['admission_evidence'])
        self.assertEqual(out['retrieval_evidence'], before['retrieval_evidence'])

    def test_primary_hint_cannot_override_actual_review_or_future_source(self):
        original = query()
        original['retrieval_evidence']['candidates'][0].update(
            title='Examplemab in Example disease',
            provenance=[{'metadata': {'publication_types': ['Randomized Controlled Trial']}}])
        for body in [xml(pubtype='Review'), xml(year='2013')]:
            with self.subTest(body=body[:20]):
                out = publication.enrich_query_record(original, acquire=lambda _: body)
                self.assertEqual(out['publication_evidence']['accepted'], [])
                self.assertEqual(out['items'], [])

    def test_comment_link_preserved_through_clinical_claim_and_replay(self):
        raw = xml(extra=notices('CommentIn'))
        c = compiled()
        evidence = publication.extract_publications([snap(raw)], c)
        evidence['snapshots'] = [snap(raw)]
        self.assertEqual(len(evidence['accepted']), 1)
        article = evidence['accepted'][0]
        links = article['record']['source_notices']
        self.assertEqual(links[0]['relation'], 'CommentIn')
        self.assertEqual(links[0]['reference_source'], 'Later discussion, 2025.')
        self.assertEqual(links[0]['clinical_implications'], 'not_assessed')
        self.assertEqual(links[0]['historical_availability'], 'not_established')
        self.assertEqual(links[0]['source_snapshot_sha256'], snap(raw)['sha256'])
        self.assertFalse(article['record']['historical_snapshot'])
        self.assertIn('CommentsCorrections[1]', links[0]['locator'])
        out = publication.attach_publications(card(c), evidence, c)
        claims = out['clinical_intelligence']['claims']
        self.assertEqual(claims[0]['source']['source_notices'], links)
        self.assertTrue(publication.verify_attached(out)['valid'])
        tampered = deepcopy(out)
        tampered['publication_evidence']['accepted'][0]['record']['source_notices'] = []
        self.assertFalse(publication.verify_attached(tampered)['valid'])

    def test_correction_retraction_concern_update_and_unknown_remain_held(self):
        for kind in ['ErratumIn', 'RetractionIn', 'RetractionOf', 'ExpressionOfConcernIn',
                     'CorrectedandRepublishedIn', 'UpdateIn', 'FutureUnknownRelation']:
            with self.subTest(kind=kind):
                evidence = publication.extract_publications([snap(xml(extra=notices('CommentIn', kind)))], compiled())
                self.assertEqual(evidence['accepted'], [])
                self.assertEqual([x['relation'] for x in evidence['held'][0]['source_notices']], ['CommentIn', kind])
                self.assertTrue(evidence['held'][0]['source_notices'][1]['blocks_primary_admission'])
        evidence = publication.extract_publications([snap(xml(pubtype='Retracted Publication', extra=notices('CommentIn')))], compiled())
        self.assertEqual(evidence['accepted'], [])


class FdaLiteralSourceRepairTests(unittest.TestCase):
    def test_stn_optional_bl_or_bla_is_exact_six_digit_identity(self):
        for prefix in ['', 'BL ', 'BLA ', 'bl\n']:
            parsed = fda.parse_detail(detail().decode().replace('STN: 123456', 'STN: '+prefix+'123456'), DETAIL)
            self.assertEqual(parsed['bla'], '123456')
            self.assertEqual(parsed['proper_name'], 'testacel')
        from retrieval_coverage.models import SourceError
        for bad in ['BL 12345', 'BL 1234567', 'BLX 123456']:
            with self.assertRaises(SourceError):
                fda.parse_detail(detail().decode().replace('STN: 123456', 'STN: '+bad), DETAIL)

    def test_car_positive_viable_t_is_literal_but_nk_and_negation_are_not(self):
        for phrase in ['CAR-positive viable T cells', 'CAR-positive T cells',
                       'CAR‐positive viable T‐cells', 'CAR-positive\nviable T cells']:
            self.assertTrue(semantic_enforcement._matches('modality', 'car_t', phrase), phrase)
        for phrase in ['CAR-positive viable NK cells', 'CD19-directed genetically modified T cells',
                       'not CAR-positive viable T cells', 'without any CAR-positive viable T cells']:
            self.assertFalse(semantic_enforcement._matches('modality', 'car_t', phrase), phrase)
        event = fda.verify_letter(text_pdf(LETTER_TEXT), IDENTITY, '2021-03-26')
        event['description_evidence'] = [dict(event['description_evidence'][0], text='CAR-positive viable NK cells')]
        self.assertNotIn('modalities', fda.source_properties(event))

    def test_literal_licensed_t_cells_reach_ordinary_admission_and_normalization(self):
        import decision_context
        import normalization_runtime
        import semantic_candidate_scope
        # No CAR-T keyword in the identity sentence; the original licensed
        # presentation contains the explicit receptor-positive T-cell wording.
        text = LETTER_TEXT.replace('autologous CAR-T cell immunotherapy', 'autologous T cell immunotherapy')
        text = text.replace('CAR-positive T cells', 'CAR-positive viable T cells')
        compiled_query = semantic_query.compile_query(
            'Найди первоначальные одобрения FDA BCMA-направленных аутологичных CAR-T продуктов в марте 2021 года. Не включай антитела.',
            today='2021-12-31', use_model=False)
        self.assertEqual(compiled_query['status'], 'admitted')
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root)/'integrated-research/http-cache'
            transport = SourceTransport(cache, body_overrides={
                DETAIL: detail().replace(b'STN: 123456', b'STN: BL 123456'), LETTER: minimal_pdf(text)})
            page = FDACBERAdapter(transport).search(fda_query())
            self.assertEqual(len(page.records), 1)
            proof = page.records[0].metadata['regulatory_event']
            candidate = {'candidate_id': 'synthetic-fda', 'record_type': 'regulatory_approval',
                         'identifier_conflicts': [], 'provenance': [{'metadata': {'regulatory_event': proof}}]}
            original = dict(question=compiled_query['question'], semantic_query=compiled_query,
                            params=semantic_query.legacy_params(compiled_query), phases=[], items=[],
                            event_ledger=[], notes=[], retrieval_evidence={'candidates': [candidate]})
            out = regulatory_admission.admit_regulatory_events(original, directory=root)
            self.assertEqual(len(out['items']), 1)
            item = out['items'][0]
            self.assertFalse(item['clinical_claims_admitted'])
            self.assertFalse(item['effect_transfer_allowed'])
            self.assertEqual(item['source_associated_ncts'], ['NCT00000001'])
            scope = decision_context.query(out, compiled_query['retrieval']['end'])
            normalized = normalization_runtime.normalize_query_items(out['items'], scope['end'], query=scope)
            scoped = semantic_candidate_scope.scope_groups(normalized['groups'], out['items'], compiled_query)
            self.assertEqual(len(scoped['groups']), 1)
            self.assertTrue(all(x['passed'] for x in scoped['groups'][0]['semantic_candidate_scope']['checks']))



class OriginalReviewBindingRepairTests(unittest.TestCase):
    def source(self):
        event=fda.verify_letter(text_pdf(LETTER_TEXT), IDENTITY, '2021-03-26')
        parsed=fda.parse_detail(detail().decode(), DETAIL)
        text=REVIEW_TEXT.replace('March 26, 2021\nBLA/STN 123456/0',
                                'Date: March 26, 2021\nBLA #:123456\nRecommended Action: Approval')
        return event,parsed,text

    def test_exact_same_day_bare_bla_review_is_bound_to_original_letter_and_page(self):
        event,parsed,text=self.source()
        rows=fda.review_descriptions(text_pdf(text,url=REVIEW),event,detail=parsed)
        self.assertTrue(rows)
        for row in rows:
            bound=row['review_original_event_binding']
            self.assertEqual(bound['original_bla_evidence'],event['bla_evidence'])
            self.assertEqual(bound['product_detail_url'],DETAIL)
            self.assertEqual(bound['review_bla_evidence']['text'],'BLA #:123456')
            self.assertEqual(bound['review_date_evidence']['text'],'Date: March 26, 2021')
            self.assertIn('targeting BCMA',row['text'])
            self.assertNotIn('CD19',row['text'])

    def test_review_wrong_dates_bla_inn_supplement_and_action_stay_rejected(self):
        from retrieval_coverage.models import SourceError
        event,parsed,text=self.source()
        for changed in [text.replace('March 26','March 25'),text.replace('March 26','March 27'),
                        text.replace('BLA #:123456','BLA #:654321'),
                        text.replace('Proper Name: testacel','Proper Name: otheracel'),
                        text.replace('Summary Basis for Regulatory Action','Supplemental Summary Basis for Regulatory Action'),
                        text.replace('Recommended Action: Approval','Recommended Action: Complete response'),
                        text.replace('BLA #:123456','BLA #:123456/1')]:
            with self.subTest(header=changed[:100]),self.assertRaises(SourceError):
                fda.review_descriptions(text_pdf(changed,url=REVIEW),event,detail=parsed)

    def test_bare_review_cannot_bypass_original_zero_or_same_product_dated_link(self):
        from retrieval_coverage.models import SourceError
        event,parsed,text=self.source()
        variants=[None,dict(parsed,bla='654321'),dict(parsed,proper_name='otheracel'),
                  dict(parsed,trade_name='OTHER'),dict(parsed,source_url='https://example.com/product'),
                  dict(parsed,reviews=[])]
        shifted=deepcopy(parsed);shifted['reviews'][0]['label']='March 25, 2021 Summary Basis for Regulatory Action'
        variants.append(shifted)
        for bad in variants:
            with self.subTest(detail=bad and bad.get('source_url')),self.assertRaises(SourceError):
                fda.review_descriptions(text_pdf(text,url=REVIEW),event,detail=bad)
        changed=deepcopy(event);changed['bla_evidence']['text']=changed['bla_evidence']['text'].replace('/0','/1')
        with self.assertRaises(SourceError):
            fda.review_descriptions(text_pdf(text,url=REVIEW),changed,detail=parsed)

    def test_original_raw_source_reconstruction_checks_new_review_binding(self):
        from retrieval_coverage.models import SourceError
        event,parsed,text=self.source()
        # Missing receptor property in the letter requires the linked review.
        letter=LETTER_TEXT.replace('CAR-T cell immunotherapy','T cell immunotherapy')
        letter=letter.replace('CAR-positive T cells','viable T cells')
        with tempfile.TemporaryDirectory() as root:
            transport=SourceTransport(root,body_overrides={LETTER:minimal_pdf(letter),REVIEW:minimal_pdf(text)})
            page=FDACBERAdapter(transport).search(fda_query())
            self.assertEqual(len(page.records),1)
            proof=page.records[0].metadata['regulatory_event']
            self.assertTrue(fda.verify_saved_proof(proof,root)['verified'])
            changed=deepcopy(proof)
            linked=next(x for x in changed['event']['description_evidence'] if x.get('review_original_event_binding'))
            linked['review_original_event_binding']['approval_date']='2021-03-27'
            with self.assertRaises(SourceError):
                fda.verify_saved_proof(reseal(changed),root)

    def test_explicit_receptor_expression_is_t_cell_specific_and_positive(self):
        positive=['T cells transduced with a retroviral vector containing a chimeric antigen receptor (CAR)',
                  'T cells expressing a chimeric antigen receptor',
                  'T cell product expressing a chimeric antigen receptor']
        negative=['NK cells transduced with a retroviral vector containing a chimeric antigen receptor',
                  'T cells and NK cells expressing a chimeric antigen receptor',
                  'T cells transduced with a retroviral vector not containing a chimeric antigen receptor',
                  'T cells not expressing a chimeric antigen receptor',
                  'T cells used as controls for chimeric antigen receptor NK cells']
        import semantic_candidate_scope
        for phrase in positive+negative:
            with self.subTest(phrase=phrase):
                expected=phrase in positive
                self.assertEqual(semantic_enforcement._matches('modality','car_t',phrase),expected)
                categories,_=semantic_candidate_scope._modalities({'names':['Testacel'],'description':phrase,'source_path':'engineering-only'})
                self.assertEqual('car_t' in categories,expected)

if __name__ == '__main__':
    unittest.main()
