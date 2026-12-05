import json
import unittest
from unittest.mock import patch
import decision_papers as dp

NCT='NCT04305496'


def record(i, title='Capivasertib in breast cancer', text='Overall survival '+NCT, kind='Randomized Controlled Trial', year=2023):
    return f"""<PubmedArticle><MedlineCitation><PMID>{i}</PMID>
    <Article><ArticleTitle>{title}</ArticleTitle><Abstract><AbstractText>{text}</AbstractText></Abstract>
    <PublicationTypeList><PublicationType>{kind}</PublicationType></PublicationTypeList>
    <Journal><JournalIssue><PubDate><Year>2023</Year><Month>Jun</Month><Day>01</Day></PubDate></JournalIssue>
    <Title>Example</Title></Journal></Article></MedlineCitation>
    <PubmedData><History><PubMedPubDate PubStatus="pubmed"><Year>{year}</Year><Month>6</Month><Day>2</Day>
    </PubMedPubDate></History></PubmedData></PubmedArticle>"""


class PaperTests(unittest.TestCase):
    def setUp(self):
        dp._records.cache_clear()
        self.addCleanup(dp._records.cache_clear)
        m=patch.object(dp,'_ncbi')
        self.api=m.start()
        self.addCleanup(m.stop)

    def feed(self,*items):
        ids=[str(i+1) for i in range(len(items))]
        self.api.side_effect=[json.dumps(dict(esearchresult=dict(idlist=ids,count=str(len(ids))))).encode(),
                              ('<PubmedArticleSet>'+''.join(items)+'</PubmedArticleSet>').encode()]

    def run_search(self,conditions=('Breast Cancer',)):
        return dp.analyze('Capivasertib',[NCT],conditions,'2023-06-02')

    def test_groups_citations_topics_and_cache(self):
        self.feed(record(1),record(2,text='NCT02345678'),record(3,text='review',kind='Review'),record(4,text='unlinked trial'))
        r=self.run_search()
        self.assertEqual(r['status'],'ok')
        self.assertEqual([p['kind'] for p in r['papers']],['linked','other_trial','review','other'])
        self.assertEqual(len(r['sources']),4)
        self.assertEqual(r['metrics']['condition_matches'],4)
        self.assertIn('общая выживаемость',r['text'])
        self.assertEqual(r['sources'][0]['url'],'https://pubmed.ncbi.nlm.nih.gov/1/')
        r['papers'][0]['title']='changed'
        self.assertNotEqual(self.run_search()['papers'][0]['title'],'changed')
        self.assertEqual(self.api.call_count,2)
        self.assertNotIn('Breast Cancer',str(self.api.call_args_list))

    def test_exclusions(self):
        self.feed(record(1,title='Notcapivasertib in breast cancer'),record(2,year=2024),
                  record(3,kind='Retracted Publication'),record(4,title='Capivasertib in mice'),
                  record(5,title='Capivasertib in liver disease',text=NCT+'0'),
                  record(6,text='not linked',kind='Journal Article'))
        self.assertEqual(self.run_search()['status'],'empty')

    def test_dedup_and_limits(self):
        self.feed(*(record(i) for i in range(1,15)),record(1))
        r=self.run_search()
        self.assertEqual(r['metrics']['papers'],7)
        self.assertEqual(len(set(p['id'] for p in r['papers'])),7)

    def test_condition_local_and_linked_exception(self):
        self.feed(record(1),record(2,text='A review',kind='Review'))
        result=self.run_search(['Rare disorder'])
        self.assertEqual(result['metrics']['condition_matches'],0)
        self.assertEqual(len(result['papers']),1)
        self.assertIn('показания',result['papers'][0]['limits'])
        self.assertNotIn('Rare disorder',str(self.api.call_args_list))

    def test_invalid(self):
        for args in [('placebo',[],[],None),('Aspirin AND foo[ti]',[],[],None),('Capivasertib',[NCT+'0'],[],None),
                     ('Capivasertib',[],[],'2023-02-29'),('Capivasertib / Other',[],[],None)]:
            self.assertEqual(dp.analyze(*args)['status'],'invalid')
        self.api.assert_not_called()

    def test_failure_is_not_empty(self):
        self.api.side_effect=TimeoutError('private server path')
        r=self.run_search()
        self.assertEqual(r['status'],'unavailable')
        self.assertNotIn('private server path',str(r))
        self.feed()
        self.assertEqual(self.run_search()['status'],'empty')

    def test_alzheimer_normalization(self):
        self.feed(record(1,title="Lecanemab in early Alzheimer's disease",text='CDR-SB',kind='Review'))
        r=dp.analyze('Lecanemab',[],['Alzheimer Disease'],'2023-06-02')
        self.assertEqual(r['metrics']['reviews'],1)
        self.assertIn('CDR-SB',r['papers'][0]['evidence'])
