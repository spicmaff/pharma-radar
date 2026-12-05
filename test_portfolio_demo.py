"""Focused release checks. No external network or production data writes."""
import unittest
from pathlib import Path
import tempfile,json,os
from portfolio_scope import parse
from portfolio_engine import classify,role_for,observed_ci,validate,project
from portfolio_registry import read_json,national_sources
from portfolio_market import scenario,reused_price_context
from portfolio_site import reportview, getpath

TODAY='2026-12-05'
class TestScope(unittest.TestCase):
    def test_variants(self):
        forms=[
         'Найди все молекулы и клеточные продукты из реестра США для лечения рака предстательной железы за последние 3 месяца и оцени перспективность для рынка РФ',
         'Найди все молекулы и клеточные продукты только США для лечения рака предстательной железы за последние три месяца и оцени их перспективность для рынка РФ',
         'Найди молекулы и клеточные продукты из трех реестров для лечения рака предстательной железы за последние три месяца и оцени перспективность рынка России',
         'Из трёх реестров найди молекулы и клеточные препараты от рака простаты за 3 месяца',
         'Найди молекулы и клеточные продукты из реестров США Японии Китая для рака предстательной железы за последние 3 месяца',
         'Найди молекулы и клеточные продукты ClinicalTrials.gov для рака простаты за последние три месяца',
         'Молекулы и клеточные продукты, рак предстательной железы, американский реестр, последние 3 месяца',
         'Найди клеточные продукты из реестра США для лечения рака предстательной железы за последние 3 месяца',
         'Найди молекулы в реестре США для лечения рака простаты за последние три месяца',
         'Найди молекулы или клеточные продукты из реестра США для лечения рака простаты за последние 3 месяца',
         'Найди все препараты из реестров США, Японии, Китая для лечения рака предстательной железы за последние 3 месяца',
         'Найди молекулы и клеточные продукты из трех национальных реестров для лечения рака предстательной железы за последние 3 месяца',
         'Найди все молекулы и клеточные продукты из всех реестров для лечения рака предстательной железы за последние 3 месяца',
         'Найди молекулы и клеточные продукты по раку простаты в американском реестре за последние три месяца',
         'Найди молекулы и клеточные продукты по раку предстательной железы в US за последние 3 месяца',
         'Найди все молекулы и клеточные продукты для лечения рака простаты за последние 3 месяца только США',
         'Найди все молекулы и клеточные продукты для лечения рака предстательной железы за последние три месяца из трех реестров',
         'Для рынка РФ оцени молекулы и клеточные продукты по раку предстательной железы из реестра США за последние 3 месяца',
         'Найди клеточные препараты от рака простаты в США за последние три месяца',
         'Найди молекулы и клеточные продукты по раку простаты на площадках США за последние 3 месяца']
        for ix,q in enumerate(forms):
            with self.subTest(q=q):
                r=parse(q,TODAY)
                self.assertEqual((r['start'],r['end']),('2026-09-05',TODAY))
                self.assertEqual(r['condition'],'Prostate Cancer')
                self.assertEqual(r['market'],'RU')
                self.assertIn('licensing',r['obligations'])
                self.assertIn('dossiers',r['deliverables'])
                if ix in (7,18):self.assertEqual(r['modalities'],['cell'])
                elif ix==8:self.assertEqual(r['modalities'],['molecule'])
                else:self.assertEqual(r['modalities'],['molecule','cell'])
                self.assertEqual(r['registries'],['US','JP','CN'] if ix in (2,3,4,10,11,12,16) else ['US'])
                self.assertEqual(r['sites'],['US'] if ix==19 else [])
    def test_unsupported(self):
        for q in ['Найди молекулы от рака легкого','Найди малые молекулы для рака предстательной железы','Найди только CAR-T для рака простаты',
                  'Найди молекулы без клеток для рака простаты','Найди молекулы для рака простаты фаза 3','Найди молекулы PSMA для рака простаты']:
            with self.subTest(q=q):self.assertRaises(ValueError,parse,q,TODAY)
    def test_events(self):
        self.assertEqual(parse('Найди только результаты исследований молекул рака простаты в США за последние 3 месяца',TODAY)['events'],['results_posted'])
        self.assertEqual(parse('Найди только новые исследования молекул рака простаты в США за последние 3 месяца',TODAY)['events'],['first_posted'])

class TestClinical(unittest.TestCase):
    def test_classification(self):
        def kind(name,typ='DRUG',description=''):return classify({'name':name,'type':typ,'description':description},'Prostate Cancer')[0]
        self.assertEqual(kind('HSV-tk with Valacyclovir & Brachytherapy'),'regimen')
        self.assertEqual(kind('Enzalutamide'),'molecule')
        self.assertEqual(kind('JANX007'),'molecule')
        self.assertEqual(kind('ADT'),'excluded')
        self.assertEqual(kind('PSMA imaging agent'),'excluded')
        self.assertEqual(kind('68Ga-PSMA-11'),'excluded')
        self.assertEqual(kind('18F-DCFPyL'),'excluded')
        self.assertEqual(kind('Androgen receptor pathway inhibitors (ARPIs)'),'excluded')
        self.assertEqual(kind('177Lu-PSMA-617'),'molecule')
        self.assertEqual(kind('CAR-T cells','BIOLOGICAL'),'cell')
        self.assertEqual(kind('unspecified biological product','BIOLOGICAL'),'unknown')
        self.assertIsNone(kind('Radiation','RADIATION'))
    def test_arm(self):
        ai={'armGroups':[{'label':'A','type':'EXPERIMENTAL'},{'label':'B','type':'ACTIVE_COMPARATOR'}]}
        self.assertEqual(role_for({'name':'test','armGroupLabels':['A']},ai),'experimental')
        self.assertEqual(role_for({'name':'test','armGroupLabels':['B']},ai),'control')
        self.assertEqual(role_for({'name':'test','armGroupLabels':['A','B']},ai),'shared')
    def test_ci(self):
        a={'binding':{'interval_valid':True,'scope':'regimen','source_path':'x'},'ciLowerLimit':'.66','paramValue':'.81','ciUpperLimit':'.98'}
        p=[{'title':'rPFS','regimen_analyses':[a]}]
        self.assertEqual(observed_ci(p)[0]['scope'],'regimen')
        a['paramValue']='1.5'
        self.assertEqual(observed_ci(p),[])
    def test_price_reuse(self):
        self.assertEqual(reused_price_context('Capivasertib','2026-12-02'),[])
        a=reused_price_context('Capivasertib','2026-12-05')
        self.assertTrue(a)
        self.assertEqual(a[0]['price_rub'],139000)
        self.assertEqual(a[0]['status'],'reused_prior_retail_observation')
        self.assertEqual(reused_price_context('Pembrolizumab','2026-12-05'),[])
    def test_scenario(self):
        s=scenario(1000,.4,.1,1e6)
        self.assertEqual(s['revenue_rub'],4e7)
        self.assertEqual(scenario(100,1,1,100)['sensitivity']['access'][1],10000)
        self.assertRaises(ValueError,scenario,100,1.1,.1,1000)
        self.assertRaises(ValueError,scenario,None,.1,.1,1000)
    def test_no_native_export(self):
        with tempfile.TemporaryDirectory() as d:
            rows,records=national_sources({'registries':['US','JP','CN']},d)
            self.assertEqual(records,[])
            self.assertEqual([x['status'] for x in rows],['export_required','export_required'])
            self.assertTrue(all(x['found'] is None for x in rows))
    def test_path(self):
        for x in ['../archive','/tmp','live-123',None]:self.assertRaises(ValueError,getpath,x)

class TestSealedDemo(unittest.TestCase):
    def setUp(self):
        self.root=Path(os.environ.get('PORTFOLIO_DEMO_ROOT',Path(__file__).parent.parent/'data'))
        if not (self.root/'demo-us/report.json').is_file():self.skipTest('Sealed demo captures absent')
    def test_reports(self):
        for ident in ('demo-us','demo-three','demo-cell'):
            with self.subTest(ident=ident):
                r=read_json(self.root/ident/'report.json')
                self.assertTrue(validate(r)['valid'])
                self.assertEqual(r['summary']['raw_protocols'],770)
                self.assertEqual(r['summary']['raw_events'],884)
                self.assertEqual(r['screening_version'],'1.1')
                if ident!='demo-cell':
                    self.assertEqual(r['summary']['candidate_label_groups'],371)
                    self.assertEqual(r['summary']['candidate_protocols'],333)
                    self.assertEqual(len(r['cards']),391)
                self.assertTrue(all(len(g['market']['readiness'])==6 for g in r['cards']))
                self.assertEqual(r['summary']['fda_exact_match_groups'],0 if ident=='demo-cell' else 51)
                self.assertEqual(r['execution']['mode'],'replay_live_capture')
                self.assertTrue(all(g['market']['overall_score'] is None for g in r['cards']))
                self.assertTrue(all(g['market']['market']['eligible_patients'] is None for g in r['cards']))
                v=reportview(r);self.assertEqual(len(v['rows']),len(r['cards']))
                self.assertTrue(set(v['shortlist'])<=set(g['id'] for g in v['rows']))
                if ident=='demo-three':
                    self.assertEqual(r['status'],'partial_national')
                    self.assertEqual(len([s for s in r['source_coverage'] if s['status']=='export_required']),2)
                if ident=='demo-cell':self.assertEqual(r['summary']['modalities'],{'cell':11})
    def test_independent(self):
        d=read_json(self.root.parent/'qa/independent.json')
        self.assertTrue(d['same_event_ids'])
        self.assertTrue(d['both_complete'])
        self.assertEqual(d['first_count'],884)

if __name__=='__main__':unittest.main()
