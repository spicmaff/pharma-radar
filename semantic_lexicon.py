"""Controlled query vocabulary. Labels are search concepts, never product identity."""
from functools import lru_cache
import gzip, hashlib, json, re
from pathlib import Path
import query_indications as legacy
VERSION='semantic-lexicon/1.1'
# Russian wording is a versioned editorial translation. MeSH IDs are resolved
# from the pinned NLM snapshot by exact preferred/entry terms, not invented.
DISEASES={
'Renal Cell Carcinoma':['почечно-клеточный рак','почечноклеточный рак','RCC'],
"Parkinson's Disease":['Parkinson Disease','болезнь Паркинсона','болезни Паркинсона','паркинсонизм'],
'Rheumatoid Arthritis':['ревматоидный артрит','ревматоидного артрита','RA'],
'Multiple Sclerosis':['рассеянный склероз','рассеянного склероза','MS'],
'Asthma':['бронхиальная астма','бронхиальной астмы','астма','asthmatic'],
'Psoriasis':['псориаз','псориаза'],
'Crohn Disease':["Crohn's disease",'болезнь Крона','болезни Крона'],
'Ulcerative Colitis':['язвенный колит','язвенного колита'],
'Inflammatory Bowel Diseases':['inflammatory bowel disease','IBD','воспалительные заболевания кишечника','ВЗК'],
'Diabetes Mellitus, Type 2':['type 2 diabetes','type II diabetes','T2DM','сахарный диабет 2 типа','сахарного диабета 2 типа','диабет второго типа','СД2'],
'Diabetes Mellitus, Type 1':['type 1 diabetes','type I diabetes','T1DM','сахарный диабет 1 типа','сахарного диабета 1 типа','диабет первого типа','СД1'],
'Chronic Kidney Disease':['chronic kidney diseases','renal insufficiency, chronic','хроническая болезнь почек','хронической болезни почек','ХБП','CKD'],
'Heart Failure':['сердечная недостаточность','сердечной недостаточности','CHF','HFrEF','HFpEF'],
'Hypertension':['гипертония','артериальная гипертензия','артериальной гипертензии'],
'Myocardial Infarction':['инфаркт миокарда','инфаркта миокарда'],
'Stroke':['инсульт','инсульта'],
'Epilepsy':['эпилепсия','эпилепсии'],
'Migraine Disorders':['migraine','мигрень','мигрени'],
'Depressive Disorder':['depression','депрессия','депрессии'],
'Schizophrenia':['шизофрения','шизофрении'],
'Amyotrophic Lateral Sclerosis':['ALS','боковой амиотрофический склероз','БАС'],
'Huntington Disease':["Huntington's disease",'болезнь Гентингтона','болезни Гентингтона'],
'Duchenne Muscular Dystrophy':['muscular dystrophy, Duchenne','мышечная дистрофия Дюшенна','дистрофия Дюшенна'],
'Spinal Muscular Atrophy':['SMA','спинальная мышечная атрофия','спинальной мышечной атрофии'],
'Cystic Fibrosis':['муковисцидоз','муковисцидоза'],
'Pulmonary Disease, Chronic Obstructive':['COPD','chronic obstructive pulmonary disease','ХОБЛ','хроническая обструктивная болезнь легких'],
'Hepatitis B':['гепатит B','гепатит В','гепатита B','гепатита В','HBV'],
'Hepatitis C':['гепатит C','гепатит С','гепатита C','гепатита С','HCV'],
'Tuberculosis':['туберкулез','туберкулеза','TB'],
'COVID-19':['COVID','ковид','коронавирусная инфекция'],
'Influenza, Human':['influenza','грипп','гриппа'],
'Bacterial Infections':['bacterial infection','бактериальные инфекции','бактериальных инфекций'],
'Gram-Negative Bacterial Infections':['gram negative infections','грамотрицательные инфекции','грамотрицательных инфекций'],
'Sepsis':['сепсис','сепсиса'],
'Obesity':['ожирение','ожирения','ожирении'],
'Triple Negative Breast Neoplasms':['triple negative breast cancer','triple-negative breast cancer','TNBC','трижды негативный рак молочной железы'],
'Ovarian Cancer':['ovarian neoplasms','рак яичников','рака яичников','рак яичника','рака яичника','РЯ'],
'Gastric Cancer':['stomach neoplasms','stomach cancer','рак желудка','рака желудка'],
'Liver Cancer':['liver neoplasms','hepatocellular carcinoma','HCC','рак печени','гепатоцеллюлярный рак','ГЦК'],
'Cervical Cancer':['uterine cervical neoplasms','рак шейки матки','рака шейки матки'],
'Endometrial Cancer':['endometrial neoplasms','рак эндометрия','рака эндометрия'],
'Glioblastoma':['глиобластома','глиобластомы','GBM'],
'Multiple Myeloma':['множественная миелома','множественной миеломы','MM'],
'Acute Myeloid Leukemia':['leukemia, myeloid, acute','AML','острый миелоидный лейкоз','острого миелоидного лейкоза','ОМЛ'],
'Acute Lymphoblastic Leukemia':['precursor cell lymphoblastic leukemia-lymphoma','ALL','острый лимфобластный лейкоз','острого лимфобластного лейкоза','ОЛЛ'],
'Chronic Lymphocytic Leukemia':['leukemia, lymphocytic, chronic, B-cell','CLL','хронический лимфолейкоз','хронического лимфолейкоза','ХЛЛ'],
'Chronic Myeloid Leukemia':['leukemia, myelogenous, chronic, BCR-ABL positive','CML','хронический миелоидный лейкоз','ХМЛ'],
'Diffuse Large B-Cell Lymphoma':['lymphoma, large B-cell, diffuse','DLBCL','диффузная B-крупноклеточная лимфома','ДВККЛ'],
'Hodgkin Lymphoma':['Hodgkin disease','лимфома Ходжкина','лимфомы Ходжкина'],
'Atopic Dermatitis':['dermatitis, atopic','атопический дерматит','атопического дерматита'],
'Systemic Lupus Erythematosus':['lupus erythematosus, systemic','SLE','системная красная волчанка','СКВ'],
'Psoriatic Arthritis':['arthritis, psoriatic','псориатический артрит'],
'Ankylosing Spondylitis':['spondylitis, ankylosing','анкилозирующий спондилит','болезнь Бехтерева'],
'Osteoporosis':['остеопороз','остеопороза'],
'Pulmonary Arterial Hypertension':['hypertension, pulmonary','PAH','легочная артериальная гипертензия'],
'Nonalcoholic Steatohepatitis':['NASH','MASH','стеатогепатит','метаболический стеатогепатит'],
'Pyoderma Gangrenosum':['гангренозная пиодермия','гангренозной пиодермии'],
}
# No disease parent is silently substituted for a recognized subtype.
PARENTS={'Diabetes Mellitus, Type 1':'Diabetes Mellitus','Diabetes Mellitus, Type 2':'Diabetes Mellitus',
         'Non-Small Cell Lung Cancer':'Lung Cancer','Small Cell Lung Cancer':'Lung Cancer',
         'Non-Muscle Invasive Bladder Cancer':'Bladder Cancer','Muscle Invasive Bladder Cancer':'Bladder Cancer',
         'Acute Myeloid Leukemia':'Leukemia','Acute Lymphoblastic Leukemia':'Leukemia',
         'Chronic Lymphocytic Leukemia':'Leukemia','Chronic Myeloid Leukemia':'Leukemia',
         'Diffuse Large B-Cell Lymphoma':'Lymphoma','Hodgkin Lymphoma':'Lymphoma'}
MECHANISMS={
'CETP inhibition':['CETP inhibitor','CETP inhibitors','ингибитор CETP','ингибиторы CETP','ингибитором CETP'],
'PARP inhibition':['PARP inhibitor','PARP inhibitors','ингибиторы PARP','ингибиторов PARP','PARP-ингибиторы','ингибиторы ПАРП'],
'PD-1 inhibition':['PD-1 inhibitor','PD-1 inhibitors','anti-PD-1','анти-PD-1','ингибиторы PD-1','ингибиторов PD-1','блокада PD-1'],
'PD-L1 inhibition':['PD-L1 inhibitor','PD-L1 inhibitors','anti-PD-L1','анти-PD-L1','ингибиторы PD-L1','ингибиторов PD-L1'],
'CTLA-4 inhibition':['CTLA-4 inhibitor','CTLA-4 inhibitors','anti-CTLA-4','ингибиторы CTLA-4'],
'EGFR inhibition':['EGFR inhibitor','EGFR inhibitors','ингибиторы EGFR','ингибиторов EGFR'],
'HER2 inhibition':['HER2 inhibitor','HER2 inhibitors','ингибиторы HER2','ингибиторов HER2'],
'HER2 targeting':['HER2 targeted','HER2-targeted','anti-HER2','анти-HER2','нацеленные на HER2'],
'BTK inhibition':['BTK inhibitor','BTK inhibitors','ингибиторы BTK','ингибиторов BTK','ингибиторы тирозинкиназы Брутона'],
'JAK inhibition':['JAK inhibitor','JAK inhibitors','ингибиторы JAK','ингибиторов JAK','ингибиторы янус-киназ'],
'CDK4/6 inhibition':['CDK4/6 inhibitor','CDK4/6 inhibitors','ингибиторы CDK4/6','ингибиторов CDK4/6'],
'BCL-2 inhibition':['BCL-2 inhibitor','BCL2 inhibitor','BCL-2 inhibitors','ингибиторы BCL-2','ингибиторов BCL-2'],
'KRAS G12C inhibition':['KRAS G12C inhibitor','KRAS G12C inhibitors','ингибиторы KRAS G12C','ингибиторов KRAS G12C'],
'VEGF inhibition':['VEGF inhibitor','VEGF inhibitors','anti-VEGF','анти-VEGF','ингибиторы VEGF'],
'GLP-1 receptor agonism':['GLP-1 agonist','GLP-1 receptor agonists','GLP-1 receptor agonist','GLP-1 agonists','агонисты GLP-1','агонистов GLP-1','агонисты ГПП-1','агонисты рецептора GLP-1'],
'GIP/GLP-1 receptor agonism':['GIP/GLP-1 agonist','GIP/GLP-1 agonists','двойные агонисты GIP/GLP-1'],
'SGLT2 inhibition':['SGLT2 inhibitor','SGLT2 inhibitors','ингибиторы SGLT2','ингибиторов SGLT2'],
'DPP-4 inhibition':['DPP-4 inhibitor','DPP-4 inhibitors','ингибиторы DPP-4'],
'TNF inhibition':['TNF inhibitor','TNF inhibitors','anti-TNF','ингибиторы TNF','ингибиторы ФНО','анти-ФНО'],
'IL-6 inhibition':['IL-6 inhibitors','IL-6 inhibitor','ингибиторы IL-6','блокаторы IL-6'],
'IL-17 inhibition':['IL-17 inhibitors','IL-17 inhibitor','ингибиторы IL-17'],
'IL-23 inhibition':['IL-23 inhibitors','IL-23 inhibitor','ингибиторы IL-23'],
'ACE inhibition':['ACE inhibitor','ACE inhibitors','ингибиторы АПФ'],
'PCSK9 inhibition':['PCSK9 inhibitor','PCSK9 inhibitors','ингибиторы PCSK9'],
'Proteasome inhibition':['proteasome inhibitor','proteasome inhibitors','ингибиторы протеасомы'],
'BCR-ABL inhibition':['BCR-ABL inhibitor','BCR-ABL inhibitors','ингибиторы BCR-ABL'],
}
CLASSES={
'Antibiotics':['antibiotic','antibiotics','antibacterial','antibacterials','антибиотики','антибиотиков','антибиотикам','антибактериальные препараты','антибактериальных препаратов'],
'Carbapenems':['carbapenem','carbapenems','карбапенемы','карбапенемов'],
'Cephalosporins':['cephalosporin','cephalosporins','цефалоспорины','цефалоспоринов'],
'Penicillins':['penicillin','penicillins','пенициллины','пенициллинов'],
'Macrolides':['macrolide','macrolides','макролиды','макролидов'],
'Fluoroquinolones':['fluoroquinolone','fluoroquinolones','фторхинолоны','фторхинолонов'],
'Aminoglycosides':['aminoglycoside','aminoglycosides','аминогликозиды','аминогликозидов'],
'Tetracyclines':['tetracycline','tetracyclines','тетрациклины','тетрациклинов'],
'Beta-Lactams':['beta-lactams','beta-lactam antibiotics','бета-лактамы','бета-лактамные антибиотики'],
'Antiviral Agents':['antivirals','antiviral drugs','противовирусные препараты','противовирусных препаратов'],
'Antiretroviral Agents':['antiretrovirals','антиретровирусные препараты'],
'Antifungal Agents':['antifungals','противогрибковые препараты'],
'Immune Checkpoint Inhibitors':['checkpoint inhibitors','ингибиторы иммунных контрольных точек','ингибиторы контрольных точек'],
'Protein Kinase Inhibitors':['kinase inhibitors','tyrosine kinase inhibitors','ингибиторы тирозинкиназ','ингибиторы протеинкиназ'],
'Statins':['statin','статины','статинов','HMG-CoA reductase inhibitors'],
'Anticoagulants':['антикоагулянты','антикоагулянтов'],
'Vaccines':['vaccine','вакцины','вакцин'],
'Glucocorticoids':['glucocorticoid','глюкокортикоиды','глюкокортикостероиды'],
'Bisphosphonates':['бисфосфонаты'],
}
PRODUCTS={
'olaparib':['олапариб','олапариба','Lynparza'],
'trastuzumab deruxtecan':['трастузумаб дерукстекан','трастузумаба дерукстекана','T-DXd','Enhertu','DS-8201','DS-8201a'],
'trastuzumab emtansine':['трастузумаб эмтанзин','T-DM1','Kadcyla'],
'trastuzumab':['трастузумаб','трастузумаба','Herceptin'],
'capivasertib':['капивасертиб','капивасертиба','Truqap'],
'lecanemab':['леканемаб','леканемаба','Leqembi'],
'donanemab':['донанемаб','донанемаба','Kisunla'],
'pembrolizumab':['пембролизумаб','пембролизумаба','Keytruda'],
'nivolumab':['ниволумаб','ниволумаба','Opdivo'],
'semaglutide':['семаглутид','семаглутида','Ozempic','Wegovy'],
'tirzepatide':['тирзепатид','тирзепатида','Mounjaro','Zepbound'],
'osimertinib':['осимертиниб','осимертиниба','Tagrisso'],
'ibrutinib':['ибрутиниб','ибрутиниба','Imbruvica'],
'venetoclax':['венетоклакс','венетоклакса','Venclexta'],
'palbociclib':['палбоциклиб','палбоциклиба','Ibrance'],
'imatinib':['иматиниб','иматиниба','Gleevec','Glivec'],
'sacituzumab govitecan':['сацитузумаб говитекан','Trodelvy'],
'enfortumab vedotin':['энфортумаб ведотин','Padcev'],
'datopotamab deruxtecan':['датопотамаб дерукстекан','Dato-DXd'],
'tisagenlecleucel':['тисагенлеклейцел','Kymriah'],
'axicabtagene ciloleucel':['аксикабтаген силолейцел','Yescarta'],
'lisocabtagene maraleucel':['лизокабтаген маралейцел','Breyanzi'],
'ciltacabtagene autoleucel':['цилтакабтаген аутолейцел','Carvykti'],
'idecabtagene vicleucel':['идекабтаген виклейцел','Abecma'],
'lifileucel':['лифилейцел','Amtagvi'],
'cinpanemab':['цинпанемаб','цинпанемаба'],
'vilobelimab':['вилобелимаб','вилобелимаба'],
'retatrutide':['ретатрутид','ретатрутида'],
'orforglipron':['орфорглипрон','орфорглипрона'],
}
MODALITIES={
'car_t':['CAR-T','CAR T','CAR-T cells','CAR T-cell','CAR-T-клетки','CAR-T-терапия','CAR-positive T cells','CAR-positive viable T cells','human autologous T cells transduced with a retroviral vector containing a chimeric antigen receptor','chimeric antigen receptor T cells','chimeric antigen receptor-modified T cells'],
'car_nk':['CAR-NK','CAR NK'],
'til':['TIL','tumor-infiltrating lymphocytes','опухоль-инфильтрирующие лимфоциты','опухоль инфильтрирующие лимфоциты'],
'cell':['cell therapy','cell therapies','cellular therapy','cell products','cellular products','клеточные продукты','клеточных продуктов','клеточный продукт','клеточного продукта','клеточные терапевтические продукты','клеточные терапевтические препараты','клеточная терапия','клеточной терапии'],
'adc':['ADC','ADCs','antibody-drug conjugate','antibody-drug conjugates','конъюгаты антитело-лекарство','конъюгаты антител с лекарством','конъюгат антитела с лекарством','антитело-лекарственные конъюгаты'],
'antibody':['antibody','antibodies','monoclonal antibodies','monoclonal antibody','антитела','антител','моноклональные антитела','моноклональных антител'],
'bispecific_antibody':['bispecific antibodies','bispecific antibody','биспецифические антитела','биспецифических антител'],
'molecule':['small molecules','small molecule','малые молекулы','малых молекул','низкомолекулярные препараты'],
'gene':['gene therapy','gene therapies','генная терапия','генной терапии','генотерапия','генотерапии'],
}
# Editorial bilingual search names. These do not license identity transfer.
DISEASES.update({
'B-Cell Lymphoma':['lymphoma, B-cell','B-cell lymphoma','B-клеточная лимфома','B-клеточной лимфомы','В-клеточная лимфома'],
'Solid Tumors':['solid tumor','solid tumours','solid tumors','солидные опухоли','солидных опухолей'],
'Mantle Cell Lymphoma':['lymphoma, mantle-cell','лимфома из клеток мантийной зоны','мантийноклеточная лимфома','MCL'],
'Follicular Lymphoma':['lymphoma, follicular','фолликулярная лимфома'],
'Marginal Zone Lymphoma':['лимфома маргинальной зоны','лимфома из клеток маргинальной зоны'],
'Waldenstrom Macroglobulinemia':['макроглобулинемия Вальденстрема'],
})
for target in ('ALK','ROS1','RET','MET','BRAF','MEK'):
    MECHANISMS[target+' inhibition']=[target+' inhibitor',target+' inhibitors','ингибиторы '+target,'ингибиторов '+target]
MECHANISMS.update({
'Dopamine receptor agonism':['dopamine receptor agonists','dopamine receptor agonist','агонисты дофаминовых рецепторов','агонистов дофаминовых рецепторов'],
'Cholinesterase inhibition':['cholinesterase inhibitors','cholinesterase inhibitor','ингибиторы холинэстеразы','ингибиторов холинэстеразы'],
})
CLASSES.update({
'Beta blockers':['beta adrenergic blockers','бета-блокаторы','бета блокаторы','beta-adrenoceptor antagonists'],
'ACE inhibitors':['Angiotensin-converting enzyme inhibitors','ингибиторы АПФ'],
'Angiotensin receptor blockers':['ARBs','блокаторы рецепторов ангиотензина','антагонисты рецепторов ангиотензина','сартаны'],
'Mineralocorticoid receptor antagonists':['антагонисты минералокортикоидных рецепторов'],
'Calcium channel blockers':['блокаторы кальциевых каналов'],
'Proton pump inhibitors':['ингибиторы протонной помпы'],
'Aromatase inhibitors':['ингибиторы ароматазы'],
'Selective estrogen receptor modulators':['SERMs','селективные модуляторы эстрогеновых рецепторов'],
'Taxanes':['таксаны','таксанов'],
'Anthracyclines':['антрациклины','антрациклинов'],
'Platinum compounds':['platinum agents','препараты платины','соединения платины'],
'Antiplatelet drugs':['antiplatelets','антиагреганты'],
'Integrase inhibitors':['ингибиторы интегразы'],
'Nonsteroidal anti-inflammatory drugs':['NSAIDs','нестероидные противовоспалительные препараты','НПВП'],
})
PRODUCTS.update({
'atezolizumab':['атезолизумаб','Tecentriq'],
'durvalumab':['дурвалумаб','Imfinzi'],
'ipilimumab':['ипилимумаб','Yervoy'],
'pertuzumab':['пертузумаб','Perjeta'],
'rituximab':['ритуксимаб','Rituxan','MabThera'],
'obinutuzumab':['обинутузумаб','Gazyva','Gazyvaro'],
'adalimumab':['адалимумаб','Humira'],
'infliximab':['инфликсимаб','Remicade'],
'tocilizumab':['тоцилизумаб','Actemra','RoActemra'],
'secukinumab':['секукинумаб','Cosentyx'],
'ustekinumab':['устекинумаб','Stelara'],
'omalizumab':['омализумаб','Xolair'],
'dupilumab':['дупилумаб','Dupixent'],
'niraparib':['нирапариб','Zejula'],
'alectinib':['алектиниб','Alecensa'],
'dapagliflozin':['дапаглифлозин','Farxiga','Forxiga'],
'empagliflozin':['эмпаглифлозин','Jardiance'],
'brentuximab vedotin':['брентуксимаб ведотин','Adcetris'],
'polatuzumab vedotin':['полатузумаб ведотин','Polivy'],
})

DISEASES.update({
'Idiopathic Pulmonary Fibrosis':['идиопатический легочный фиброз','идиопатический лёгочный фиброз','IPF'],
'Hemophilia A':['гемофилия A','гемофилия А','гемофилии А'],
'Sickle Cell Disease':['sickle cell anemia','anemia, sickle cell','серповидноклеточная анемия','серповидноклеточная болезнь'],
'beta-Thalassemia':['beta thalassemia','бета-талассемия','бета талассемия'],
})
CLASSES['Angiotensin receptor blockers'].append('блокаторы ангиотензиновых рецепторов')
PRODUCTS['brexucabtagene autoleucel']=['брексуккабтаген аутолейцел','brexu-cel','Tecartus']

# Search vocabulary, not manufactured-product identity or historical outcomes.
# Pinned MeSH aliases are added below only to an already typed product concept;
# arbitrary biomedical proteins/classes are never promoted to drugs en masse.
PRODUCTS.update({
    'natalizumab':['натализумаб'],
    'etanercept':['этанерцепт','TNFR:Fc','TNFR-Fc'],
    'rofecoxib':['рофекоксиб','Vioxx'],
    'torcetrapib':['торцетрапиб'],
    'bevacizumab':['бевацизумаб'],
    'lapatinib':['лапатиниб'],
    'rimonabant':['римонабант'],
    'mibefradil':['мибефрадил'],
    'troglitazone':['троглитазон'],
    'dexfenfluramine':['дексфенфлурамин'],
    'atorvastatin':['аторвастатин','Lipitor'],
    # Keep a named inhalation product distinct from generic human insulin and
    # other inhaled presentations. No insulin-wide alias is assigned to it.
    'Exubera':['Exubera'],
})
PRODUCTS['trastuzumab'].extend(['rhuMAb HER2','rhuMAbHER2'])
PRODUCTS['infliximab'].append('cA2')
PRODUCTS['imatinib'].extend(['STI571','STI-571','CGP57148B','CGP 57148B'])
DISEASES['Hypertension'].append('гипертензия')
DISEASES['Diabetes Mellitus, Type 2'].append('диабет 2 типа')
DISEASES['Diabetes Mellitus, Type 1'].append('диабет 1 типа')
DISEASES['Dyslipidemias']=['дислипидемия','дислипидемии','dyslipidemia']

# References attest a search-name relation only. They are never supplied to a
# historical evidence packet and do not establish clinical benefit or identity.
ALIAS_REFERENCES = {
    ('trastuzumab','rhuMAb HER2'):['https://pubmed.ncbi.nlm.nih.gov/8622019/','https://pubmed.ncbi.nlm.nih.gov/9661897/'],
    ('trastuzumab','rhuMAbHER2'):['https://pubmed.ncbi.nlm.nih.gov/8622019/','https://pubmed.ncbi.nlm.nih.gov/9661897/'],
    ('etanercept','TNFR:Fc'):['https://pubmed.ncbi.nlm.nih.gov/9219699/'],
    ('etanercept','TNFR-Fc'):['https://pubmed.ncbi.nlm.nih.gov/9219699/'],
    ('infliximab','cA2'):['https://pubmed.ncbi.nlm.nih.gov/9321530/'],
    ('imatinib','STI571'):['https://pubmed.ncbi.nlm.nih.gov/11287972/','https://pubmed.ncbi.nlm.nih.gov/11705489/'],
    ('imatinib','STI-571'):['https://pubmed.ncbi.nlm.nih.gov/11287972/','https://pubmed.ncbi.nlm.nih.gov/11705489/'],
    ('imatinib','CGP57148B'):['https://pubmed.ncbi.nlm.nih.gov/11287972/'],
    ('imatinib','CGP 57148B'):['https://pubmed.ncbi.nlm.nih.gov/11287972/'],
    ('rofecoxib','Vioxx'):['https://www.accessdata.fda.gov/drugsatfda_docs/label/2004/21647_vioxx_lbl.pdf'],
    ('Exubera','Exubera'):['https://dailymed.nlm.nih.gov/dailymed/fda/fdaDrugXsl.cfm?setid=4e25a881-dfc3-44a2-9ede-49f7443776d8'],
}
# A target-directed antibody phrase is not globally synonymous with one drug.
# It is usable only when the query explicitly pairs it with an anchored product
# name. It is intentionally absent from aliases() used for source-title proof.
CONTEXTUAL_PRODUCT_ALIASES = {
    'anti-p185HER2':dict(canonical='trastuzumab',references=['https://pubmed.ncbi.nlm.nih.gov/8622019/']),
}

def normalize(s):
    return ' '.join(re.sub(r'[^\w]+',' ',str(s).casefold().replace('ё','е')).split())
@lru_cache(maxsize=1)
def mesh():
    p=Path(__file__).parent/'fixtures/semantic_query/mesh2026.json.gz'
    if not p.exists():return {'records':[],'unavailable':True}
    with gzip.open(p,'rt',encoding='utf-8') as f:return json.load(f)
DIRECTION_PROOF_FILE = "fixtures/semantic_query/bounded-direction-lexicon-v1.json"
DIRECTION_PROOF_SHA256 = "5d065ec376bc799016bfe2caeec864673d4b386a1c9aa5acf685a0a7f2a8a2df"
DIRECTION_TARGET_FILE = "fixtures/semantic_query/ncbi-gene-2346-20261204.json"

@lru_cache(maxsize=1)
def direction_vocabulary():
    """Pinned exact query terms; never company, product or clinical admission."""
    root=Path(__file__).parent;proof_path=root/DIRECTION_PROOF_FILE;target_path=root/DIRECTION_TARGET_FILE
    state=dict(schema="bounded-direction-lexicon-status/1",valid=False,entries=[],
               proof_file=DIRECTION_PROOF_FILE,proof_sha256=None,target_source_sha256=None,
               clinical_evidence=False,identity_decision=False,historical_source_version_established=False)
    try:
        if proof_path.is_symlink() or target_path.is_symlink():
            raise ValueError("lexicon_provenance_symlink")
        if proof_path.stat().st_size>131072 or target_path.stat().st_size>262144:
            raise ValueError("lexicon_provenance_bound")
        body=proof_path.read_bytes();state["proof_sha256"]=hashlib.sha256(body).hexdigest()
        if state["proof_sha256"]!=DIRECTION_PROOF_SHA256:raise ValueError("lexicon_provenance_hash")
        proof=json.loads(body)
        if proof.get("schema")!="bounded-direction-lexicon-provenance/1":
            raise ValueError("lexicon_provenance_schema")
        pinned=mesh();mesh_path=root/"fixtures/semantic_query/mesh2026.json.gz"
        if (hashlib.sha256(mesh_path.read_bytes()).hexdigest()!=proof["mesh"]["derived_sha256"]
                or pinned.get("raw_sha256")!=proof["mesh"]["raw_sha256"]):
            raise ValueError("lexicon_mesh_source_changed")
        source={r["id"]:r for r in pinned["records"]}
        for ident,row in proof["mesh"]["selected_records"].items():
            if source.get(ident)!=row:raise ValueError("lexicon_mesh_record_changed")
        raw=target_path.read_bytes();state["target_source_sha256"]=hashlib.sha256(raw).hexdigest()
        if state["target_source_sha256"]!=proof["target_source"]["source_sha256"]:
            raise ValueError("lexicon_target_source_hash")
        target=json.loads(raw)["result"]["2346"]
        if (target["name"]!="FOLH1" or target["organism"]["taxid"]!=9606
                or "PSMA" not in target["otheraliases"].split(", ")
                or "glutamate carboxypeptidase II" not in target["otherdesignations"].split("|")):
            raise ValueError("lexicon_target_alias_not_exact")
        entries=proof["entries"]
        allowed={"Chronic Myeloid Leukemia","Diffuse Large B-Cell Lymphoma","Kidney Transplantation",
                 "tacrolimus","lopinavir","ritonavir","PSMA"}
        if not isinstance(entries,list) or {e["canonical"] for e in entries}!=allowed or len(entries)!=len(allowed):
            raise ValueError("lexicon_bounded_concepts")
        for entry in entries:
            if entry["kind"] not in {"disease","product","target"}:
                raise ValueError("lexicon_semantic_kind")
            if not entry["mesh_ids"] or any(i not in source for i in entry["mesh_ids"]):
                raise ValueError("lexicon_source_ids")
            if entry["canonical"]!="PSMA" and not any(
                normalize(entry["canonical"])==normalize(name)
                for ident in entry["mesh_ids"] for name in [source[ident]["label"],*source[ident]["aliases"]]):
                raise ValueError("lexicon_exact_mesh_name")
            if entry["canonical"]=="Kidney Transplantation" and (
                    entry["domain"]!="procedure_context" or not all(v.startswith("E") for v in source["MESH:D016030"]["trees"])):
                raise ValueError("lexicon_procedure_is_not_renal_disease")
        state.update(valid=True,entries=entries,reason=None,
                     concepts=[dict(canonical=e["canonical"],kind=e["kind"],domain=e["domain"],
                         ontology_ids=e["mesh_ids"],
                         source_categories=[dict(id=i,kind=source[i]["kind"],trees=source[i]["trees"])
                                            for i in e["mesh_ids"]],
                         clinical_diagnosis_inferred=False) for e in entries],
                     source_kind="pinned_mesh_plus_official_target_record; Russian editorial translations",
                     company_source_role="Russian MNN spelling only; no brand/form equivalence")
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as error:
        state.update(valid=False,entries=[],reason=str(error))
    return state

@lru_cache(maxsize=1)
def catalog():
    m=mesh(); by_name={};by_id={row['id']:row for row in m['records']}
    for row in m['records']:
        for name in [row['label'],*row['aliases']]:
            by_name.setdefault(normalize(name),[]).append(row['id'])
    diseases={k:list(dict.fromkeys([*v,*legacy._RU[k]])) for k,v in legacy.VOCAB.items()}
    diseases.update(DISEASES)
    diseases.setdefault('Breast Cancer',[]).extend(['рак груди','рака груди'])
    diseases.setdefault('Non-Small Cell Lung Cancer',[]).append('НМРЛ')
    rows=[]
    for kind,values in [('disease',diseases),('mechanism',MECHANISMS),('pharmacological_class',CLASSES),('product',PRODUCTS),('modality',MODALITIES)]:
        for label,aliases in values.items():
            terms=list(dict.fromkeys(aliases if kind=='modality' and label in ('cell','gene','molecule') else [label,*aliases]))
            ids=sorted({ident for name in terms for ident in by_name.get(normalize(name),[])})
            if kind=='product':
                product_ids=[ident for ident in ids if by_id[ident]['kind']=='biomedical_concept']
                # Ambiguous cross-concept entry terms do not get synonym union.
                if len(product_ids)==1:
                    pinned=by_id[product_ids[0]]
                    terms=list(dict.fromkeys([*terms,pinned['label'],*pinned['aliases']]))
                ids=product_ids
            alias_provenance={term:dict(mapping_basis='exact_pinned_mesh_entry' if by_name.get(normalize(term)) else 'curated_mapping',
                                        ontology_ids=sorted(set(by_name.get(normalize(term),[])))) for term in terms}
            for term in terms:
                references=ALIAS_REFERENCES.get((label,term))
                if references and alias_provenance[term]['mapping_basis']!='exact_pinned_mesh_entry':
                    alias_provenance[term].update(mapping_basis='curated_primary_source_alias',references=list(references))
            mixed=any(v['mapping_basis']=='curated_mapping' for v in alias_provenance.values())
            rows.append(dict(id=kind+':'+normalize(label).replace(' ','-'),kind=kind,label=label,
                             aliases=terms,ontology_ids=ids,alias_provenance=alias_provenance,
                             canonical_mapping_basis='exact_pinned_mesh_entry' if by_name.get(normalize(label)) else 'curated_mapping',
                             mapping_basis='curated_mapping_with_pinned_mesh_reference' if ids and mixed else 'exact_pinned_mesh_entry' if ids else 'curated_mapping',
                             identity_decision=False))
    extension=direction_vocabulary()
    if extension["valid"]:
        source={r["id"]:r for r in m["records"]}
        for entry in extension["entries"]:
            row=next((v for v in rows if v["kind"]==entry["kind"] and v["label"]==entry["canonical"]),None)
            if row is None:
                row=dict(id=entry["kind"]+":"+normalize(entry["canonical"]).replace(" ","-"),
                         kind=entry["kind"],label=entry["canonical"],aliases=[entry["canonical"]],
                         ontology_ids=[],identity_decision=False)
                rows.append(row)
            row["aliases"]=list(dict.fromkeys([*row["aliases"],*entry["aliases"]]))
            row["ontology_ids"]=sorted(set(row["ontology_ids"])|set(entry["mesh_ids"]))
            row["mapping_basis"]="exact_pinned_sources_with_versioned_query_translation"
            row["query_scope_domain"]=entry["domain"]
            row["clinical_diagnosis_inferred"]=False
            row["source_concept_metadata"]=[dict(id=i,kind=source[i]["kind"],label=source[i]["label"],trees=source[i]["trees"])
                                            for i in entry["mesh_ids"]]
            row["vocabulary_provenance"]=dict(proof_sha256=extension["proof_sha256"],
                target_source_sha256=extension["target_source_sha256"] if entry["kind"]=="target" else None,
                scope="query_linking_only",company_clinical_authority=False)
    return rows
def alias_mapping_basis(row, term):
    # A pinned concept does not make every translated abbreviation an NLM term.
    normalized=normalize(term)
    matches=[v['mapping_basis'] for name,v in row.get('alias_provenance',{}).items() if normalize(name)==normalized]
    return ('exact_pinned_mesh_entry' if 'exact_pinned_mesh_entry' in matches else
            'curated_primary_source_alias' if 'curated_primary_source_alias' in matches else 'curated_mapping')

def manifest():
    p=Path(__file__).parent/'fixtures/semantic_query/mesh2026.json.gz'
    m=mesh()
    return dict(version=VERSION,mesh_version=m.get('version'),mesh_raw_sha256=m.get('raw_sha256'),
                mesh_derived_sha256=hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None,
                mesh_records=len(m['records']),curated_concepts=len(catalog()),
                editorial_translations=True,identity_decision=False,
                alias_references=[dict(canonical=label,alias=alias,references=refs) for (label,alias),refs in ALIAS_REFERENCES.items()],
                alias_reference_scope='search_relation_only_not_historical_evidence_or_manufactured_product_identity',
                contextual_query_aliases=CONTEXTUAL_PRODUCT_ALIASES,
                bounded_direction_vocabulary={k:v for k,v in direction_vocabulary().items() if k!="entries"},
                code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())

@lru_cache(maxsize=1)
def ontology_alias_index():
    """All pinned MeSH disease/class entries, with ambiguous aliases preserved."""
    index={};blocked={'drugs','drug','diseases','disease','therapy','therapeutics','cells','antibodies','antibody','receptors','pharmaceutical preparations','clinical trial','clinical trials','placebos'}
    for row in mesh()['records']:
        if row['kind'] not in ('disease','pharmacological_class'):continue
        for alias in dict.fromkeys([row['label'],*row['aliases']]):
            value=normalize(alias)
            if value in blocked or len(value)<4 or len(value.split())>12:continue
            index.setdefault(value,[]).append(row)
    return index

def ontology_mentions(question):
    """Exact entry-term matching; no fuzzy similarity becomes a fact."""
    words=list(re.finditer(r'[A-Za-z0-9]+',question));index=ontology_alias_index();hits=[]
    for i,word in enumerate(words):
        for j in range(i,min(i+12,len(words))):
            start,end=word.start(),words[j].end();raw=question[start:end]
            if re.search(r'[А-Яа-яЁё;.!?]',raw):break
            value=normalize(raw)
            candidates=index.get(value,[])
            ids={r['id'] for r in candidates}
            if len(ids)!=1:continue
            row=candidates[0]
            hits.append(dict(kind=row['kind'],canonical=row['label'],term=raw,
                             ids=[row['id']],start=start,end=end,concept_id=row['id'],
                             mapping_basis='exact_pinned_mesh_entry'))
    return hits
