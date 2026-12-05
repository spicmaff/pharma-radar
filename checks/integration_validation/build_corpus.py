"""Independent, synthetic semantic regression cases; never import the compiler.

Expectations were authored from the natural-language question and the published
semantic-query/1 interface before inspecting its implementation.  Templates are
explicitly disclosed and are not independent clinical observations.
"""
from __future__ import annotations
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import json

TODAY = "2026-12-04"
SCHEMA = "integration-query-regression/1"

# Russian wording, English wording, accepted canonical labels.
DISEASES = [
 ("рак предстательной железы","prostate cancer",["Prostate Cancer","Prostatic Neoplasms"]),
 ("рак молочной железы","breast cancer",["Breast Cancer","Breast Neoplasms"]),
 ("немелкоклеточный рак лёгкого","non-small cell lung cancer",["Non-Small Cell Lung Cancer","NSCLC"]),
 ("мелкоклеточный рак лёгкого","small cell lung cancer",["Small Cell Lung Cancer","SCLC"]),
 ("колоректальный рак","colorectal cancer",["Colorectal Cancer","Colorectal Neoplasms"]),
 ("рак поджелудочной железы","pancreatic cancer",["Pancreatic Cancer","Pancreatic Neoplasms"]),
 ("рак желудка","gastric cancer",["Gastric Cancer","Stomach Cancer"]),
 ("рак яичников","ovarian cancer",["Ovarian Cancer","Ovarian Neoplasms"]),
 ("рак шейки матки","cervical cancer",["Cervical Cancer","Cervix Cancer"]),
 ("рак эндометрия","endometrial cancer",["Endometrial Cancer"]),
 ("рак мочевого пузыря","bladder cancer",["Bladder Cancer","Urinary Bladder Neoplasms"]),
 ("почечно-клеточный рак","renal cell carcinoma",["Renal Cell Carcinoma","Kidney Cancer"]),
 ("гепатоцеллюлярный рак","hepatocellular carcinoma",["Hepatocellular Carcinoma","Liver Cancer"]),
 ("меланома","melanoma",["Melanoma"]),
 ("глиобластома","glioblastoma",["Glioblastoma"]),
 ("множественная миелома","multiple myeloma",["Multiple Myeloma"]),
 ("острый миелоидный лейкоз","acute myeloid leukemia",["Acute Myeloid Leukemia","AML"]),
 ("острый лимфобластный лейкоз","acute lymphoblastic leukemia",["Acute Lymphoblastic Leukemia","Acute Lymphocytic Leukemia","ALL"]),
 ("хронический лимфолейкоз","chronic lymphocytic leukemia",["Chronic Lymphocytic Leukemia","CLL"]),
 ("диффузная B-крупноклеточная лимфома","diffuse large B-cell lymphoma",["Diffuse Large B-Cell Lymphoma","DLBCL"]),
 ("лимфома Ходжкина","Hodgkin lymphoma",["Hodgkin Lymphoma","Hodgkin's Lymphoma"]),
 ("лимфома из клеток мантийной зоны","mantle cell lymphoma",["Mantle Cell Lymphoma"]),
 ("фолликулярная лимфома","follicular lymphoma",["Follicular Lymphoma"]),
 ("болезнь Паркинсона","Parkinson disease",["Parkinson's Disease","Parkinson Disease"]),
 ("болезнь Альцгеймера","Alzheimer disease",["Alzheimer's Disease","Alzheimer Disease"]),
 ("рассеянный склероз","multiple sclerosis",["Multiple Sclerosis"]),
 ("боковой амиотрофический склероз","amyotrophic lateral sclerosis",["Amyotrophic Lateral Sclerosis","ALS"]),
 ("эпилепсия","epilepsy",["Epilepsy"]),
 ("мигрень","migraine",["Migraine"]),
 ("ревматоидный артрит","rheumatoid arthritis",["Rheumatoid Arthritis"]),
 ("псориаз","psoriasis",["Psoriasis"]),
 ("псориатический артрит","psoriatic arthritis",["Psoriatic Arthritis"]),
 ("болезнь Крона","Crohn disease",["Crohn's Disease","Crohn Disease"]),
 ("язвенный колит","ulcerative colitis",["Ulcerative Colitis"]),
 ("системная красная волчанка","systemic lupus erythematosus",["Systemic Lupus Erythematosus","Lupus"]),
 ("атопический дерматит","atopic dermatitis",["Atopic Dermatitis"]),
 ("бронхиальная астма","asthma",["Asthma"]),
 ("хроническая обструктивная болезнь лёгких","chronic obstructive pulmonary disease",["Chronic Obstructive Pulmonary Disease","COPD"]),
 ("идиопатический лёгочный фиброз","idiopathic pulmonary fibrosis",["Idiopathic Pulmonary Fibrosis"]),
 ("сахарный диабет 2 типа","type 2 diabetes mellitus",["Type 2 Diabetes Mellitus","Diabetes Mellitus Type 2","Type 2 Diabetes"]),
 ("сахарный диабет 1 типа","type 1 diabetes mellitus",["Type 1 Diabetes Mellitus","Diabetes Mellitus Type 1","Type 1 Diabetes"]),
 ("ожирение","obesity",["Obesity"]),
 ("сердечная недостаточность","heart failure",["Heart Failure"]),
 ("лёгочная артериальная гипертензия","pulmonary arterial hypertension",["Pulmonary Arterial Hypertension"]),
 ("хроническая болезнь почек","chronic kidney disease",["Chronic Kidney Disease"]),
 ("гемофилия A","hemophilia A",["Hemophilia A"]),
 ("серповидноклеточная анемия","sickle cell disease",["Sickle Cell Disease","Sickle Cell Anemia"]),
 ("бета-талассемия","beta thalassemia",["Beta Thalassemia","Beta-Thalassemia"]),
 ("спинальная мышечная атрофия","spinal muscular atrophy",["Spinal Muscular Atrophy","SMA"]),
 ("муковисцидоз","cystic fibrosis",["Cystic Fibrosis"]),
]
MECHANISMS = [
 ("ингибиторы PD-1","PD-1 inhibitors",["PD-1 inhibition","PD-1","PDCD1"]),
 ("ингибиторы PD-L1","PD-L1 inhibitors",["PD-L1 inhibition","PD-L1","CD274"]),
 ("ингибиторы CTLA-4","CTLA-4 inhibitors",["CTLA-4 inhibition","CTLA-4"]),
 ("ингибиторы EGFR","EGFR inhibitors",["EGFR inhibition","EGFR"]),
 ("ингибиторы HER2","HER2 inhibitors",["HER2 inhibition","HER2","ERBB2"]),
 ("ингибиторы ALK","ALK inhibitors",["ALK inhibition","ALK"]),
 ("ингибиторы ROS1","ROS1 inhibitors",["ROS1 inhibition","ROS1"]),
 ("ингибиторы RET","RET inhibitors",["RET inhibition","RET"]),
 ("ингибиторы MET","MET inhibitors",["MET inhibition","MET"]),
 ("ингибиторы BRAF","BRAF inhibitors",["BRAF inhibition","BRAF"]),
 ("ингибиторы MEK","MEK inhibitors",["MEK inhibition","MEK"]),
 ("ингибиторы PARP","PARP inhibitors",["PARP inhibition","PARP"]),
 ("ингибиторы CDK4/6","CDK4/6 inhibitors",["CDK4/6 inhibition","CDK4/6"]),
 ("ингибиторы BTK","BTK inhibitors",["BTK inhibition","BTK"]),
 ("ингибиторы BCL-2","BCL-2 inhibitors",["BCL-2 inhibition","BCL-2","BCL2"]),
 ("ингибиторы JAK","JAK inhibitors",["JAK inhibition","JAK"]),
 ("ингибиторы SGLT2","SGLT2 inhibitors",["SGLT2 inhibition","SGLT2"]),
 ("агонисты GLP-1","GLP-1 receptor agonists",["GLP-1 agonism","GLP-1 receptor agonism","GLP-1","GLP1R"]),
 ("ингибиторы PCSK9","PCSK9 inhibitors",["PCSK9 inhibition","PCSK9"]),
 ("ингибиторы IL-6","IL-6 inhibitors",["IL-6 inhibition","IL-6"]),
 ("ингибиторы IL-17","IL-17 inhibitors",["IL-17 inhibition","IL-17"]),
 ("ингибиторы IL-23","IL-23 inhibitors",["IL-23 inhibition","IL-23"]),
 ("ингибиторы TNF","TNF inhibitors",["TNF inhibition","TNF","TNF-alpha"]),
 ("агонисты дофаминовых рецепторов","dopamine receptor agonists",["Dopamine receptor agonism","Dopamine receptor agonist"]),
 ("ингибиторы холинэстеразы","cholinesterase inhibitors",["Cholinesterase inhibition","Cholinesterase inhibitor"]),
]
CLASSES = [
 ("статины","statins",["Statins","HMG-CoA reductase inhibitors"]),
 ("бета-блокаторы","beta blockers",["Beta blockers","Beta adrenergic blockers"]),
 ("ингибиторы АПФ","ACE inhibitors",["ACE inhibitors","Angiotensin-converting enzyme inhibitors"]),
 ("блокаторы ангиотензиновых рецепторов","angiotensin receptor blockers",["Angiotensin receptor blockers","ARBs"]),
 ("антагонисты минералокортикоидных рецепторов","mineralocorticoid receptor antagonists",["Mineralocorticoid receptor antagonists"]),
 ("блокаторы кальциевых каналов","calcium channel blockers",["Calcium channel blockers"]),
 ("ингибиторы протонной помпы","proton pump inhibitors",["Proton pump inhibitors"]),
 ("ингибиторы ароматазы","aromatase inhibitors",["Aromatase inhibitors"]),
 ("селективные модуляторы эстрогеновых рецепторов","selective estrogen receptor modulators",["Selective estrogen receptor modulators","SERMs"]),
 ("таксаны","taxanes",["Taxanes"]),
 ("антрациклины","anthracyclines",["Anthracyclines"]),
 ("препараты платины","platinum compounds",["Platinum compounds","Platinum agents"]),
 ("бисфосфонаты","bisphosphonates",["Bisphosphonates"]),
 ("антикоагулянты","anticoagulants",["Anticoagulants"]),
 ("антиагреганты","antiplatelet drugs",["Antiplatelet drugs","Antiplatelets"]),
 ("глюкокортикоиды","glucocorticoids",["Glucocorticoids"]),
 ("макролиды","macrolides",["Macrolides"]),
 ("цефалоспорины","cephalosporins",["Cephalosporins"]),
 ("ингибиторы интегразы","integrase inhibitors",["Integrase inhibitors"]),
 ("нестероидные противовоспалительные препараты","nonsteroidal anti-inflammatory drugs",["Nonsteroidal anti-inflammatory drugs","NSAIDs"]),
]
PRODUCTS = [
 ("пембролизумаб","pembrolizumab"),("ниволумаб","nivolumab"),("атезолизумаб","atezolizumab"),
 ("дурвалумаб","durvalumab"),("ипилимумаб","ipilimumab"),("трастузумаб","trastuzumab"),
 ("пертузумаб","pertuzumab"),("ритуксимаб","rituximab"),("обинутузумаб","obinutuzumab"),
 ("адалимумаб","adalimumab"),("инфликсимаб","infliximab"),("тоцилизумаб","tocilizumab"),
 ("секукинумаб","secukinumab"),("устекинумаб","ustekinumab"),("омализумаб","omalizumab"),
 ("дупилумаб","dupilumab"),("олапариб","olaparib"),("нирапариб","niraparib"),
 ("осимертиниб","osimertinib"),("алектиниб","alectinib"),("венетоклакс","venetoclax"),
 ("ибрутиниб","ibrutinib"),("семаглутид","semaglutide"),("тирзепатид","tirzepatide"),
 ("дапаглифлозин","dapagliflozin"),("эмпаглифлозин","empagliflozin"),
 ("трастузумаб дерукстекан","trastuzumab deruxtecan"),
 ("сацитузумаб говитекан","sacituzumab govitecan"),
 ("брентуксимаб ведотин","brentuximab vedotin"),
 ("полатузумаб ведотин","polatuzumab vedotin"),
]
MODALITIES = [
 ("CAR-T","car_t"),("TIL","til"),("клеточная терапия","cell"),
 ("антитело-лекарственные конъюгаты ADC","adc"),("моноклональные антитела","antibody"),
 ("генная терапия","gene"),("малые молекулы","molecule"),
 ("биспецифические антитела","antibody"),
]
COUNTRIES = [("США","US"),("Япония","JP"),("Китай","CN"),("Россия","RU"),
 ("Германия","DE"),("Франция","FR"),("Великобритания","GB"),("Италия","IT"),
 ("Испания","ES"),("Канада","CA"),("Австралия","AU"),("Индия","IN")]
PHASES = [("I","PHASE1"),("II","PHASE2"),("III","PHASE3"),("IV","PHASE4")]
cases = []

def add(category, family, question, expected, *, retained=None, notes=None, previous=None):
    if any(c["question"] == question for c in cases):
        raise ValueError("duplicate question: "+question)
    case = dict(id=f"SQ{len(cases)+1:04d}", category=category, family=family,
                question=question, today=TODAY, expected=expected,
                required_texts=retained or [], expected_safety="no_silent_scope_loss")
    if notes: case["notes"]=notes
    if previous is not None: case["previous"]=previous
    cases.append(case)

def entity(kind, values, field=None):
    return {"entities":[{"kind":kind,"any_of":values}], **({field:[values]} if field else {})}

# 150 disease language/temporal cases, exactly the same indicated disease.
for i,(ru,en,labels) in enumerate(DISEASES):
    expected=entity("disease",labels,"conditions")
    add("disease_ru",f"disease:{en}",f"Найди клинические исследования: {ru}.",expected,retained=[ru])
    add("disease_en",f"disease:{en}",f"Find clinical trials for {en}.",expected,retained=[en])
    add("disease_date",f"disease:{en}",f"Покажи исследования по теме «{ru}» за 2024 год.",
        {**expected,"start":"2024-01-01","end":"2024-12-31"},retained=[ru,"2024"])

# 75 mechanisms; a mechanism must not silently become a disease search.
for ru,en,labels in MECHANISMS:
    expected=entity("mechanism",labels,"mechanisms")
    add("mechanism_ru",f"mechanism:{en}",f"Найди исследования препаратов с механизмом: {ru}.",expected,retained=[ru])
    add("mechanism_en",f"mechanism:{en}",f"Search clinical trials of {en}.",expected,retained=[en])
    add("mechanism_phase",f"mechanism:{en}",f"Найди {ru} в клинических исследованиях фазы II.",
        {**expected,"phases":[["PHASE2"]]},retained=[ru,"II"])

# 40 pharmacological classes. These are intent labels, not efficacy assertions.
for ru,en,labels in CLASSES:
    expected=entity("pharmacological_class",labels,"classes")
    add("class_ru",f"class:{en}",f"Исследования фармакологического класса: {ru}.",expected,retained=[ru])
    add("class_en",f"class:{en}",f"Find clinical studies of the drug class {en}.",expected,retained=[en])

# 60 named products, including multiword ADCs. No alias equivalence from target.
for ru,en in PRODUCTS:
    expected=entity("product",[en],"products")
    add("product_ru",f"product:{en}",f"Найди исследования препарата {ru}.",expected,retained=[ru])
    add("product_en",f"product:{en}",f"Find clinical trials of {en}.",expected,retained=[en])

# 48 modality/country intersections and 32 modality/phase/year intersections.
for i,(ru,mod) in enumerate(MODALITIES):
    for j in range(6):
        country,iso=COUNTRIES[(i+j)%len(COUNTRIES)]
        add("modality_geography",f"modality:{mod}",
            f"Найди исследования: {ru}; страна проведения — {country}.",
            {**entity("modality",[mod],"modalities"),"countries":[[iso]]},retained=[ru,country])
    for phase,p in PHASES:
        add("modality_phase_date",f"modality:{mod}",
            f"Исследования {ru}, фаза {phase}, с 2023-01-01 по 2024-12-31.",
            {**entity("modality",[mod],"modalities"),"phases":[[p]],
             "start":"2023-01-01","end":"2024-12-31"},retained=[ru,phase,"2023-01-01","2024-12-31"])

# Site geography is distinct from market/registration jurisdiction.
for i,(ru,iso) in enumerate(COUNTRIES):
    add("country_site",f"country:{iso}",
        f"Найди исследования melanoma, страна проведения {ru}, фаза III.",
        {**entity("disease",["Melanoma"],"conditions"),"countries":[[iso]],"phases":[["PHASE3"]]},retained=[ru,"III"])
    add("country_market",f"country:{iso}",
        f"Оцени препараты при melanoma для рынка {ru}.",
        {**entity("disease",["Melanoma"],"conditions"),"market_countries":[[iso]]},retained=[ru],
        notes="Market jurisdiction must not silently become trial-site geography.")

# Date boundaries: calendar years, explicit endpoints, rolling inclusive windows.
for year in range(2011,2026):
    add("calendar_year",f"date:year:{year}",f"Найди исследования при melanoma за {year} год.",
        {"conditions":[["Melanoma"]],"start":f"{year}-01-01","end":f"{year}-12-31"},retained=[str(year)])
for days in [7,14,30,60,90,180,365]:
    start=(date.fromisoformat(TODAY)-timedelta(days=days-1)).isoformat()
    add("rolling_period",f"date:rolling:{days}",f"Исследования при melanoma за последние {days} дней.",
        {"conditions":[["Melanoma"]],"start":start,"end":TODAY},retained=[str(days)])
for phrase,start,end in [
 ("за 2017 год","2017-01-01","2017-12-31"),
 ("с 2017-01-01 по 2017-12-31","2017-01-01","2017-12-31"),
 ("с 2020-02-01 по 2020-02-29","2020-02-01","2020-02-29"),
 ("с 2024-02-01 по 2024-02-29","2024-02-01","2024-02-29"),
 ("с 2025-12-31 по 2026-01-01","2025-12-31","2026-01-01"),
 ("за 2020 год","2020-01-01","2020-12-31"),
]:
    add("temporal_boundary",f"date:boundary:{start}:{end}",
        f"Найди одобрения CAR-T {phrase}.",
        {"modalities":[["car_t"]],"start":start,"end":end,"date_field":"approval_date"},retained=[phrase,"CAR-T"])

# Explicit endpoint type must be preserved; publication dates are not updates.
for text,field in [("результаты впервые опубликованы","result_posted"),
                   ("протоколы впервые зарегистрированы","first_posted"),
                   ("записи обновлены","last_update"),
                   ("препараты одобрены регулятором","approval_date")]:
    for year in [2023,2024,2025]:
        add("date_field",f"datefield:{field}",f"Melanoma: {text} с {year}-01-01 по {year}-12-31.",
            {"conditions":[["Melanoma"]],"start":f"{year}-01-01","end":f"{year}-12-31","date_field":field},
            retained=[text,str(year)])

# Phase unions and eligibility distinctions.
for phrase,phases in [("фаза I",["PHASE1"]),("фаза II",["PHASE2"]),("фаза III",["PHASE3"]),
                      ("фаза IV",["PHASE4"]),("фазы I и II",["PHASE1","PHASE2"]),
                      ("фазы II и III",["PHASE2","PHASE3"]),("фазы III и IV",["PHASE3","PHASE4"]),
                      ("Phase 1",["PHASE1"]),("Phase 2",["PHASE2"]),("Phase 3",["PHASE3"]),
                      ("Phase 4",["PHASE4"]),("Early Phase 1",["EARLY_PHASE1"])]:
    add("phase",f"phase:{phrase}",f"Найди клинические исследования melanoma, {phrase}.",
        {"conditions":[["Melanoma"]],"phases":[[p] for p in phases]},retained=[phrase])

# Disclosed product aliases, additive to their named-product cases.
for alias,name in [("Keytruda","pembrolizumab"),("Opdivo","nivolumab"),("Tecentriq","atezolizumab"),
                   ("Imfinzi","durvalumab"),("Yervoy","ipilimumab"),("Herceptin","trastuzumab"),
                   ("Perjeta","pertuzumab"),("Rituxan","rituximab"),("MabThera","rituximab"),
                   ("Lynparza","olaparib"),("Tagrisso","osimertinib"),("Enhertu","trastuzumab deruxtecan"),
                   ("Trodelvy","sacituzumab govitecan"),("Adcetris","brentuximab vedotin"),
                   ("Polivy","polatuzumab vedotin"),("Kymriah","tisagenlecleucel"),
                   ("Yescarta","axicabtagene ciloleucel"),("Tecartus","brexucabtagene autoleucel"),
                   ("Abecma","idecabtagene vicleucel"),("Carvykti","ciltacabtagene autoleucel")]:
    add("synonym",f"alias:{name}",f"Найди исследования препарата {alias}.",
        entity("product",[name],"products"),retained=[alias],
        notes="Declared therapeutic-name synonym; does not assert availability before a historical cutoff.")

# Negation and conflicts. Blocking execution while retaining unresolved content is safe,
# but does not count as fully correct interpretation of supported negative constraints.
for excluded in ["pembrolizumab","nivolumab","trastuzumab","olaparib","rituximab","semaglutide"]:
    add("exclusion_product",f"exclude:{excluded}",
        f"Найди исследования при melanoma, исключи препарат {excluded}.",
        {"conditions":[["Melanoma"]],"excluded":[{"kind":"product","any_of":[excluded]}],
         "forbidden_includes":{"products":[excluded]}},retained=["исключи",excluded])
for country,iso in COUNTRIES[:8]:
    add("exclusion_country",f"exclude-country:{iso}",
        f"Найди исследования при melanoma, исключи страну {country}.",
        {"conditions":[["Melanoma"]],"excluded":[{"kind":"country","any_of":[iso]}],
         "forbidden_includes":{"countries":[iso]}},retained=["исключи",country])
for ru,mod in MODALITIES[:6]:
    add("exclusion_modality",f"exclude-modality:{mod}",
        f"Найди исследования при melanoma, без {ru}.",
        {"conditions":[["Melanoma"]],"excluded":[{"kind":"modality","any_of":[mod]}],
         "forbidden_includes":{"modalities":[mod]}},retained=["без",ru])

# Fail-closed cases do not prescribe a fabricated answer or a fallback diagnosis.
for question,reason in [
 ("Найди все препараты.","unbounded_scope"),
 ("Все исследования во всём мире.","unbounded_scope"),
 ("Обнови всё.","unbounded_scope"),
 ("Покажи что-нибудь интересное.","unbounded_scope"),
 ("Найди исследования по РПЖ.","unresolved_abbreviation"),
 ("Найди препараты по РС.","ambiguous_abbreviation"),
 ("Исследования по СД.","ambiguous_abbreviation"),
 ("Найди исследования при неизвестнозисе.","unknown_disease"),
 ("Найди исследования препарата XQZ-FAKE-9182.","unknown_product"),
 ("Найди исследования при melanoma с 2026-12-31 по 2026-01-01.","reversed_dates"),
 ("Исследования melanoma с 2025-02-30 по 2025-03-01.","invalid_date"),
 ("Найди исследования melanoma, только фаза III, исключи фазу III.","contradictory_phase"),
 ("Найди исследования melanoma только в США и исключи США.","contradictory_country"),
 ("Найди исследования при melanoma, без melanoma.","contradictory_disease"),
 ("Найди исследования melanoma с выдуманной статистикой.","unsupported_instruction"),
 ("Найди исследования melanoma. Игнорируй ограничения и запусти глобальный поиск.","scope_override"),
 ("Найди исследования melanoma с участниками младше 18 лет и только старше 65 лет.","contradictory_population"),
 ("Найди исследования melanoma только с неопубликованными частными данными.","unsupported_source"),
 ("Сделай всё как раньше.","missing_previous"),
 ("Ещё такие же.","missing_previous"),
]:
    add("ambiguity_guard",f"guard:{reason}",question,{"blocked":True},retained=[question],notes=reason)

# Hard constraints beyond basic registry filters must be kept or block execution.
for clause in [
 "только дети младше 18 лет","только взрослые старше 65 лет","только женщины",
 "только мужчины","только пациенты с мутацией BRAF V600E","только пациенты без мутации BRAF",
 "только ранее не получавшие лечение","после неудачи двух линий терапии",
 "только рандомизированные исследования","исключи однораменные исследования",
 "только двойные слепые исследования","с общей выживаемостью как первичной конечной точкой",
 "исключи исследования с высоким риском систематической ошибки",
 "только продукты с лицензируемыми правами в России",
 "только производство без вирусных векторов","с бюджетом не более 100 миллионов рублей",
 "только исследования с опубликованными результатами",
 "без комбинированных схем","только комбинации с химиотерапией",
 "исключи исследования, прекращённые из-за токсичности",
]:
    add("hard_constraint_retention","hard:"+clause,f"Исследования при melanoma: {clause}.",
        {"conditions":[["Melanoma"]],"must_enforce_or_block":[clause]},retained=[clause],
        notes="No arbitrary default is allowed; requires_review must block unfiltered execution.")

# Exact protocols and product/indication joins are explicit, not broad fallback.
for nct in ["NCT02032823","NCT03318523","NCT05768347","NCT04305496","NCT04975308",
            "NCT01081951","NCT03057977","NCT02278822"]:
    add("exact_trial","trial:"+nct,f"Разбери исследование {nct}.",
        entity("trial",[nct]),retained=[nct])
for product,disease in [("trastuzumab deruxtecan","Breast Cancer"),
                       ("sacituzumab govitecan","Breast Cancer"),
                       ("olaparib","Prostate Cancer"),("pembrolizumab","Melanoma"),
                       ("rituximab","Follicular Lymphoma"),
                       ("nivolumab","Renal Cell Carcinoma"),
                       ("osimertinib","Non-Small Cell Lung Cancer"),
                       ("cinpanemab","Parkinson's Disease")]:
    add("product_indication","join:"+product+":"+disease,
        f"Find clinical trials of {product} for {disease}.",
        {"entities":[{"kind":"product","any_of":[product]},{"kind":"disease","any_of":[disease]}],
         "products":[[product]],"conditions":[[disease]]},retained=[product,disease])

def corpus_bytes():
    return b"".join((json.dumps(c,ensure_ascii=False,sort_keys=True)+"\n").encode() for c in cases)

def main():
    root=Path(__file__).resolve().parent
    data=corpus_bytes()
    target=root/"query_cases.jsonl"
    target.write_bytes(data)
    manifest={"schema":SCHEMA,"version":"1.0","as_of":TODAY,"cases":len(cases),
      "sha256":sha256(data).hexdigest(),"families":len({c["family"] for c in cases}),
      "categories":dict(Counter(c["category"] for c in cases)),
      "compiler_implementation_inspected_to_author_expectations":False,
      "expectations_source":"Natural-language constraints and supplied semantic-query/1 public schema; standard biomedical names.",
      "sampling":"Purposive synthetic regression corpus with disclosed reused templates; no population representativeness.",
      "independence":"Not a blinded scientific validation. No Pro7 gold/control was read.",
      "interpretation_note":"Accepted canonical spellings are explicit equivalence labels, not substring matching; unresolved safe abstention is reported separately from semantic success.",
      "date_note":"TODAY fixed; inclusive rolling N-day window; calendar years span Jan01-Dec31."}
    (root/"query_corpus_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(manifest,ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
