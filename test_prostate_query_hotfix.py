from datetime import date
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import query_engine as q
import query_indications as i
import decision_geo

class ProstateQuery(TestCase):
    def test_russian_synonyms_and_registry_filter(self):
        for text in ('Препараты для терапии рака простаты за последние 2 месяца',
                     'Найди препараты для лечения рака предстательной железы',
                     'РПЖ', 'рак простаты', 'Препараты при раке простаты'):
            with self.subTest(text=text):
                p=q.params(text,date(2026,12,4))
                self.assertEqual(p['text'],'Prostate Cancer')
                self.assertEqual(decision_geo._params('JP','updates',p['start'],p['end'],p['text'])['query.cond'],'Prostate Cancer')
        self.assertEqual(q.params('Препараты для терапии рака простаты за последние 2 месяца',date(2026,12,4))['start'],'2026-10-06')
        self.assertEqual(i.canonical('рак простаты'),'Prostate Cancer')
        self.assertEqual(i.canonical('Prostatic adenocarcinoma'),'Prostate Cancer')

    def test_indication_specificity(self):
        for label in ('Prostate Cancer','Prostatic Neoplasms','Prostatic adenocarcinoma','Metastatic castration-resistant prostate cancer','Cancer of the Prostate'):
            self.assertEqual(i.indication_basis('Prostate Cancer',[label]),'condition')
        for label in ('Prostatitis','Benign prostatic hyperplasia','Bladder Cancer','Breast Cancer'):
            self.assertEqual(i.indication_basis('Prostate Cancer',[label]),'')
        self.assertEqual(i.question_indication('простатит'),'')
        self.assertEqual(i.question_indication('доброкачественная гиперплазия простаты'),'')

    def test_only_placeholder_gets_catalog_choices(self):
        js=(Path(__file__).parent/'static/ask.js').read_text()
        self.assertNotIn("(x.clarify?'<div class=\"qchips\">'+['Capivasertib'",js)
        self.assertIn("x.clarify_kind==='asset'",js)
