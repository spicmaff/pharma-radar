from copy import deepcopy
from unittest import TestCase
import decision_hub
import query_engine

NEWS_URL='https://english.nmpa.gov.cn/2024-01/09/c_986529.htm'
DRUGS_URL='https://english.nmpa.gov.cn/2024-01/09/c_986552.htm'
NEWS_SHA='94e0b14488684a7dbcbbca2751938812911619f288bf4bc08cb93c3ae8129aaf'
INDEX_SHA='c32eeec23522263bbdc5b1bac4ca0d6579a1a0571a41af65df1198bd9a08b993'
DRUGS_SHA='0bdf7c259f3776663c68d3e126dcb661c487e795fc369d3a948346ff43e2e81a'
SPEC=dict(event_classes=['regulatory'],regulatory_classes=['marketing_authorization','new_indication','refusal'],
          start='2024-01-09',end='2024-01-09',phases=[])


def recorded():
    common=dict(country='CN',countries=['CN'],kind='molecule',event='regulatory',geo_role='regulator',nct='',
                event_type='marketing_approval_notice',regulatory_class='marketing_authorization',date='2024-01-09',
                date_basis='publication_date',effective_date=None,phase='')
    news=dict(common,name='Lecanemab',product_names=['Lecanemab'],source='NMPA',asset_id='lecanemab',
              title='Lecanemab · опубликовано сообщение об одобрении',status='',observation_id='news-snapshot',
              source_record_id=NEWS_URL,source_version=NEWS_SHA,source_snapshot_sha256=NEWS_SHA,url=NEWS_URL)
    drugs=dict(common,name='Lecanemab Injection',product_names=['Lecanemab Injection'],title='Lecanemab Injection',
               source='NMPA · Drugs (EN) · публикации',asset_id=None,observation_id='NMPA-986552',
               source_record_id='NMPA-986552',source_version=INDEX_SHA,status='REPORTED_APPROVAL',url=DRUGS_URL)
    return news,drugs


def queue(*rows):
    return query_engine._queue_rows(rows,SPEC,{})


class ReviewedNoticePair(TestCase):
    def test_two_sources_one_event_and_dossier(self):
        news,drugs=recorded()
        originals=deepcopy((news,drugs))
        result=queue(drugs,news)
        self.assertEqual(len(result),1)
        item=result[0]
        self.assertEqual(len(decision_hub.identify(result)[0]),1)
        self.assertEqual(item['product_identity']['inn'],'lecanemab')
        self.assertEqual(item['product_identity']['form'],'injection')
        self.assertEqual((item['name'],item['date'],item['date_basis'],item['effective_date']),
                         ('Lecanemab Injection','2024-01-09','publication_date',None))
        refs={m['url']:m for m in item['mirror_sources']}
        self.assertEqual(set(refs),{NEWS_URL,DRUGS_URL})
        for row,primary in [(news,NEWS_SHA),(drugs,DRUGS_SHA)]:
            actual=refs[row['url']]
            self.assertEqual(actual['primary_sha256'],primary)
            self.assertEqual(actual['source_version'],row['source_version'])
            self.assertEqual(actual['observation_id'],row['observation_id'])
            self.assertEqual(actual['source_record_id'],row['source_record_id'])
            self.assertEqual(actual['raw_product_names'],row['product_names'])
            self.assertEqual(actual['raw_name'],row['name'])
        self.assertEqual(item['mirror_review']['matching_content_sha256'],
                         'cda473f6fbcb9d3f56ed4e201cdee558705bfb9d41218bca6d577a2123f89bf5')
        self.assertEqual(queue(news,drugs,news),result)
        self.assertEqual((news,drugs),originals)

    def test_untested_sources_indications_and_forms_stay_separate(self):
        news,drugs=recorded()
        for change in [dict(url=DRUGS_URL.replace('986552','986777')),dict(source='Other authority'),
                       dict(source_record_id='NMPA-111111'),dict(source_version='0'*64),dict(source_snapshot_sha256='1'*64),
                       dict(countries=['JP']),dict(date='2024-01-10'),dict(date_basis='action_date'),
                       dict(effective_date='2024-01-09'),dict(kind='cell'),dict(regulatory_class='new_indication'),
                       dict(event_type='supplemental_approval'),dict(name='Lecanemab Tablets'),
                       dict(product_names=['Lecanemab','Other']),dict(conditions=['Different indication']),
                       dict(form='oral solution'),dict(country='JP'),dict(jurisdiction='EU'),
                       dict(indications=['Another indication']),dict(formulation='tablet'),dict(status='WITHDRAWN')]:
            with self.subTest(change=change):
                rows=queue(news,dict(drugs,**change))
                self.assertEqual(len(rows),2)
                self.assertTrue(all('mirror_sources' not in r for r in rows))

    def test_no_alias_for_unchanged_single_or_unknown_third_record(self):
        news,drugs=recorded()
        self.assertNotIn('mirror_sources',queue(news)[0])
        self.assertNotIn('product_identity',queue(drugs)[0])
        other=dict(drugs,url=DRUGS_URL.replace('986552','123456'),source_record_id='NMPA-123456')
        result=queue(other,drugs,news)
        self.assertEqual(len(result),2)
        self.assertEqual(sum('mirror_sources' in it for it in result),1)
        self.assertIn(other['url'],[it['url'] for it in result])

    def test_dossier_and_printable_article_preserve_both_sources(self):
        from decision_export import card
        rows=queue(*recorded())
        group=decision_hub.identify(rows)[0][0]
        gate=dict(deep=False,reason='offline test',audit=False)
        dossier=decision_hub.make(group,rows,{},'2024-01-09',gate)
        self.assertEqual(len(dossier['inputs']),1)
        record=dossier['inputs'][0]
        self.assertEqual(record['mirror_sources'],rows[0]['mirror_sources'])
        self.assertEqual(record['product_identity'],rows[0]['product_identity'])
        article=card(dossier)
        for link in (NEWS_URL,DRUGS_URL):
            self.assertIn('href="'+link+'"',article)
        self.assertIn('Дата решения · не установлена',article)

    def test_coexisting_unreviewed_version_prevents_merge(self):
        news,drugs=recorded()
        rows=queue(news,drugs,dict(drugs,source_version='f'*64))
        self.assertEqual(len(rows),3)
        self.assertTrue(all('mirror_sources' not in r for r in rows))
