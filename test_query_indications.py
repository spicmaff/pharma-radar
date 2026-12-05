from datetime import date
from unittest import TestCase
from unittest.mock import patch

import decision_geo
import query_engine
import query_live
from test_decision_geo import trial

ORIGINAL = 'Найди перспективные терапевтические продукты, в том числе клеточные, для лечения рака мочевого пузыря'
TODAY = date(2026, 12, 4)


class IndicationTests(TestCase):
    def plan(self, q):
        return query_engine.params(q, TODAY)

    def test_failed_question_and_constraints(self):
        plan = self.plan(ORIGINAL)
        self.assertEqual(plan['kinds'], ['molecule', 'cell'])
        self.assertEqual(plan['text'], 'Bladder Cancer')
        self.assertEqual((plan['start'], plan['end'], plan['countries']), ('2026-11-05', '2026-12-04', ['US','JP','CN']))
        p = self.plan('Только клеточные продукты при РМП в Японии 01.05.2025–31.05.2025')
        self.assertEqual((p['kinds'], p['countries'], p['text'], p['start'], p['end']),
                         (['cell'], ['JP'], 'Bladder Cancer', '2025-05-01', '2025-05-31'))
        self.assertEqual(self.plan('Products including cell therapies for bladder cancer in Japan')['countries'], ['JP'])

    def test_aliases_and_specificity(self):
        from query_indications import canonical
        for txt in ['РМП', 'рак мочевого пузыря', 'Carcinoma of the bladder', 'Urinary Bladder Neoplasms']:
            self.assertEqual(canonical(txt), 'Bladder Cancer')
        for q, term in [('у больных меланомой', 'Melanoma'), ('опухоли молочной железы', 'Breast Cancer'),
                        ('лечение рака желчного пузыря', 'Gallbladder Cancer'), ('лечить рак почки', 'Kidney Cancer'),
                        ('мышечно-инвазивный рак мочевого пузыря', 'Muscle Invasive Bladder Cancer'),
                        ('исследования при NMIBC', 'Non-Muscle Invasive Bladder Cancer')]:
            self.assertEqual(self.plan(q)['text'], term)
        self.assertEqual(canonical('personal project 53'), '')
        self.assertEqual(canonical('premelanoma'), '')
        self.assertEqual(self.plan('American cell therapies for bladder cancer')['kinds'], ['cell'])
        self.assertEqual(self.plan('малые молекулы при РМЖ')['kinds'], ['molecule'])
        self.assertEqual(self.plan('Find therapies for small cell lung cancer')['kinds'], ['molecule', 'cell'])
        self.assertNotEqual(self.plan('рак неизвестного органа')['text'], 'Cancer')

    def test_registry_and_local_check(self):
        def row(n, conditions, title, med='Pembrolizumab'):
            obj = trial(n, ('Japan',), med)
            p = obj['protocolSection']
            p['conditionsModule'] = {'conditions':conditions}
            p['identificationModule']['briefTitle'] = title
            return obj
        cases = [
            row(1, ['Non-muscle-invasive bladder cancer'], 'Study'),
            row(2, ['Advanced Urothelial Carcinoma'], 'An intravesical treatment for NMIBC'),
            row(3, ['Upper Tract Urothelial Carcinoma'], 'Study'),
            row(4, ['Gall Bladder Cancer'], 'Study'),
            row(5, ['Renal Pelvis Carcinoma'], 'Study'),
            row(6, ['Melanoma with metastases to the urinary bladder'], 'Study'),
            row(7, ['Cystitis'], 'Bladder cancer survivors with chronic cystitis'),
            row(8, ['Urothelial carcinoma'], 'Study'),
            row(9, ['Melanoma'], 'Study', 'Bladder Cancer Vaccine'),
            row(10, ['Metastatic bladder carcinoma'], 'Study'),
        ]
        for q in ['Carcinoma of the bladder','РМП']:
            with patch.object(decision_geo, '_page', return_value=dict(studies=cases,totalCount=len(cases))) as page:
                out = decision_geo.combined('2026-11-05','2026-12-04',['JP'],['molecule','cell'],q)
            self.assertEqual(page.call_args.args[4], 'Bladder Cancer')
            self.assertEqual(decision_geo._params('JP','updates','2026-11-05','2026-12-04',page.call_args.args[4])['query.cond'], 'Bladder Cancer')
            self.assertEqual({r['nct'] for r in out['items']}, {'NCT00000001','NCT00000002','NCT00000010'})
            self.assertEqual([r['indication_basis'] for r in out['items'] if r['nct']=='NCT00000002'], ['title'])
        with patch.object(query_live, '_read', return_value=dict(studies=cases,totalCount=len(cases))):
            out = query_live.live('2026-11-05','2026-12-04',['JP'],['molecule','cell'],'РМП')
        self.assertEqual({r['nct'] for r in out['items']}, {'NCT00000001','NCT00000002','NCT00000010'})

    def test_mixed_regimen_strict_small_molecule(self):
        import query_indications as i
        rows=[dict(kind='molecule',name='Nivolumab / Dabrafenib',interventions=['Nivolumab','Dabrafenib'],nct='NCT00000012'),
              dict(kind='molecule',name='Cemiplimab',interventions=['Cemiplimab']),dict(kind='unknown',name='ABC-42')]
        out = i.filter_products(rows, i.product_scope('малые молекулы для терапии меланомы'))
        self.assertEqual([r['interventions'] for r in out], [['Dabrafenib']])
        self.assertEqual(out[0]['source_interventions'], ['Nivolumab','Dabrafenib'])
        self.assertEqual(rows[0]['interventions'], ['Nivolumab','Dabrafenib'])

    def test_histology_secondary_and_incomplete_terms(self):
        import query_indications as i
        self.assertEqual(self.plan('терапия уротелиального рака')['text'],'Urothelial Carcinoma')
        self.assertEqual(self.plan('уротелиальная карцинома верхних мочевых путей')['text'],'Upper Tract Urothelial Carcinoma')
        self.assertEqual(self.plan('рак почечной лоханки')['text'],'Renal Pelvis Cancer')
        for label in ('Upper Tract Urothelial Carcinoma','Urothelial Carcinoma','Secondary bladder cancer from melanoma','Renal cell carcinoma in the bladder','Gall bladder cancer','Bladder metastases from breast cancer'):
            with self.subTest(label=label):
                self.assertEqual(i.indication_basis('Bladder Cancer',[label]),'')
        self.assertEqual(i.indication_basis('Bladder Cancer',['Liver Neoplasm'],'Treatment for bladder cancer survivors'),'')
        self.assertEqual(i.indication_basis('Bladder Cancer',['Non-Invasive Bladder Urothelial Carcinoma']),'condition')
        self.assertEqual(i.indication_basis('Melanoma',['Premelanoma']),'')
        self.assertEqual(i.product_scope('малые молекулы и клеточные продукты при РМП'),'small_molecule+cell')
        self.assertEqual(i.product_scope('низкомолекулярные препараты при раке мочевого пузыря'),'small_molecule')
        self.assertEqual(i.product_kinds('только клеточные при РМП'),['cell'])

    def test_no_model_unrecognized_disease_preserves_geography_and_abstains(self):
        from unittest.mock import patch
        q='Найди препараты для лечения болезни фиолетовых облаков в Японии за 7 дней'
        x=dict(question=q,id='a'*32)
        with patch.object(query_engine,'model',return_value=''), patch.object(query_engine,'lookup') as lookup, \
             patch.object(query_engine,'save'), patch.object(query_engine.R,'begin'), patch.object(query_engine.R,'finish'), \
             patch.object(query_engine,'LIMIT'), patch.object(query_engine.store,'db'), patch.object(query_engine.store,'asset_list',return_value=[]):
            query_engine.research(x)
        self.assertTrue(x.get('clarify'))
        self.assertEqual(x['state'],'done')
        self.assertEqual(x['params']['countries'],['JP'])
        self.assertIn('фиолетовых',x['params']['text'])
        lookup.assert_not_called()

    def test_primary_purpose_and_source_names(self):
        import query_indications as i
        self.assertFalse(i.filter_purpose([dict(event='trial_update',primary_purpose='TREATMENT',
                             title='Prophylactic Antibiotics in Cystectomy With Diversion')],True))
        self.assertFalse(i.filter_purpose([dict(event='trial_update',primary_purpose='PREVENTION',
                             title='A bladder cancer trial')],True))
        for name in ('Rescue medications for sacituzumab tirumotecan',"Investigator's Choice of Intravesical Chemotherapy",'Continue PD-1/PD-L1 Inhibitors treatment'):
            self.assertEqual(query_live._kind(dict(type='DRUG',name=name)),'unknown')
        obj=trial(7,('Japan',),'Nivolumab')
        p=obj['protocolSection']
        p['armsInterventionsModule']['interventions'].append(dict(type='BIOLOGICAL',name='ABC-123'))
        rows=list(decision_geo.study_rows(p,'NCT00000007','2026-11-05','2026-12-04',['JP'],['Japan'],['molecule','cell'],''))
        self.assertEqual([(r['kind'],r['interventions']) for r in rows],[('molecule',['Nivolumab']),('unknown',['ABC-123'])])

    def test_registered_modality_and_conditioning_require_their_own_source(self):
        import query_indications as i
        p=trial(11,('Japan',),'ABC')['protocolSection']
        p['identificationModule']['briefTitle']='CAR-NK Cells in Bladder Cancer'
        p['conditionsModule']={'conditions':['Urothelial Carcinoma Bladder','Upper Tract Urothelial Carcinoma']}
        p['designModule']['designInfo']={'primaryPurpose':'TREATMENT'}
        p['armsInterventionsModule']['interventions']=[
            dict(name='ABC-111',type='BIOLOGICAL',description='Allogeneic CAR-NK cells given after lymphodepletion.'),
            dict(name='Fludarabine',type='DRUG',description='Lymphodepleting chemotherapy given before the first CAR-NK treatment.'),
            dict(name='XYZ-002',type='BIOLOGICAL',description='An antibody that recruits NK cells.'),
        ]
        rows=list(decision_geo.study_rows(p,'NCT00000011','2026-11-05','2026-12-04',['JP'],['Japan'],['molecule','cell'],'Bladder Cancer'))
        out=i.filter_purpose(rows,True)
        self.assertEqual([(r['kind'],r['name']) for r in out],[('cell','ABC-111'),('unknown','XYZ-002')])
        self.assertEqual(out[0]['modality_basis']['ABC-111'],'intervention_description_and_title')
        self.assertEqual(out[0]['intervention_roles'],{'Fludarabine':'conditioning'})
        self.assertEqual(i.indication_basis('Bladder Cancer',['NEC of the Bladder','Extrapulmonary Neuroendocrine Carcinoma']),'condition')
        self.assertEqual(i.indication_basis('Bladder Cancer',['NEC of the Bladder']),'')
        self.assertEqual(self.plan('онкология мочевого пузыря')['text'],'Bladder Cancer')
