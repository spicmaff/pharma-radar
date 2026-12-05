"""Public indication vocabulary and conservative matching at the primary disease site.

Registry requests use only controlled terms. Raw operator text stays local. MeSH
D001749 and the NCI bladder cancer dictionary distinguish bladder disease from
urothelial histology at an unspecified or different site.
"""
from functools import lru_cache
import re
import unicodedata


def norm(value):
    text = unicodedata.normalize('NFKC', str(value or '')).casefold().replace('ё', 'е')
    return ' '.join(re.sub(r'[-‐‑‒–—_/(),;:]+', ' ', text).split())


# Canonical public registry queries and synonyms for searching public sources.
# Highly ambiguous abbreviations such as BC and UC are deliberately omitted.
VOCAB = {
    'Bladder Cancer': ('Urinary Bladder Neoplasms','Urinary Bladder Cancer','Bladder Carcinoma',
                      'Carcinoma of the Bladder','Cancer of the Bladder','Bladder Tumors',
                      'Bladder Neoplasms','NMIBC','MIBC'),
    'Non-Muscle Invasive Bladder Cancer': ('Non-Muscle-Invasive Bladder Cancer','NMIBC'),
    'Muscle Invasive Bladder Cancer': ('Muscle-Invasive Bladder Cancer','MIBC'),
    'Urothelial Carcinoma': ('Urothelial Cancer','Transitional Cell Carcinoma'),
    'Renal Pelvis Cancer': ('Renal Pelvis Carcinoma','Cancer of Renal Pelvis'),
    'Ureteral Cancer': ('Ureter Cancer','Ureteral Carcinoma','Ureteral Neoplasms'),
    'Gallbladder Cancer': ('Gallbladder Neoplasms','Gall Bladder Cancer','Gallbladder Carcinoma'),
    'Upper Tract Urothelial Carcinoma': ('Upper Urinary Tract Urothelial Carcinoma','UTUC'),
    'Kidney Cancer': ('Renal Cell Carcinoma','Renal Cancer','Kidney Neoplasms'),
    'Breast Cancer': ('Breast Neoplasms','Breast Carcinoma','Mammary Carcinoma'),
    'Lung Cancer': ('Lung Neoplasms','Lung Carcinoma','Bronchogenic Carcinoma'),
    'Non-Small Cell Lung Cancer': ('Non-Small-Cell Lung Carcinoma','NSCLC'),
    'Small Cell Lung Cancer': ('Small-Cell Lung Carcinoma','SCLC'),
    'Melanoma': ('Malignant Melanoma','Cutaneous Melanoma'),
    'Prostate Cancer': ('Prostatic Neoplasms','Prostate Neoplasms','Prostate Carcinoma','Prostatic Carcinoma','Prostatic Adenocarcinoma','Prostate Adenocarcinoma','Cancer of the Prostate'),
    'Pancreatic Cancer': ('Pancreatic Neoplasms','Pancreatic Carcinoma'),
    'Colorectal Cancer': ('Colorectal Neoplasms','Colorectal Carcinoma'),
    'HIV Infections': ('HIV','HIV Infection','Human Immunodeficiency Virus Infection'),
    'Alzheimer Disease': ("Alzheimer's Disease",'Alzheimer Disease'),
    'Diabetes Mellitus': ('Diabetes','Diabetes Mellitus'),
    'Obesity': ('Obesity',), 'Lymphoma': ('Lymphoma',), 'Leukemia': ('Leukemia','Leukaemia'),
    'Cancer': ('Cancer','Neoplasms'),
}
_RU = {
    'Bladder Cancer': ('рак мочевого пузыря','РМП','уротелиальный рак мочевого пузыря'),
    'Non-Muscle Invasive Bladder Cancer': ('НМИРМП','немышечно-инвазивный рак мочевого пузыря'),
    'Muscle Invasive Bladder Cancer': ('МИРМП','мышечно-инвазивный рак мочевого пузыря'),
    'Urothelial Carcinoma': ('уротелиальный рак','уротелиальная карцинома'),
    'Renal Pelvis Cancer': ('рак почечной лоханки',), 'Ureteral Cancer': ('рак мочеточника',),
    'Gallbladder Cancer': ('рак желчного пузыря',), 'Kidney Cancer': ('рак почки','почечноклеточный рак'),
    'Upper Tract Urothelial Carcinoma': ('уротелиальный рак верхних мочевых путей',),
    'Breast Cancer': ('РМЖ','рак молочной железы'), 'Lung Cancer': ('рак легкого',),
    'Non-Small Cell Lung Cancer': ('НМРЛ','немелкоклеточный рак легкого'),
    'Small Cell Lung Cancer': ('МРЛ','мелкоклеточный рак легкого'), 'Melanoma': ('меланома',),
    'Prostate Cancer': ('рак предстательной железы','рак простаты','рака простаты','РПЖ'), 'Pancreatic Cancer': ('рак поджелудочной железы',),
    'Colorectal Cancer': ('колоректальный рак','КРР'), 'Cancer': ('онкология','рак'),
    'HIV Infections': ('вич','ВИЧ-инфекция'), 'Alzheimer Disease': ('болезнь альцгеймера','альцгеймер'),
    'Diabetes Mellitus': ('диабет',), 'Obesity': ('ожирение',), 'Lymphoma': ('лимфома',), 'Leukemia': ('лейкоз',),
}
CONDITIONS = {}
for key, aliases in VOCAB.items():
    for alias in (key, *aliases, *_RU[key]):
        CONDITIONS[alias] = key
        CONDITIONS[norm(alias)] = key

_NEOPLASM = r'(?:cancers?|carcinomas?|adenocarcinomas?|neoplasms?|tumou?rs?|malignan(?:cy|cies))'
_RU_TUMOR = r'(?:рак(?:а|у|ом|е)?|карцином\w*|опухол\w*|новообразован\w*|онкологи[яию]|онкологическ\w*\s+заболевани\w*)'


def _organ(en, ru):
    diagnostic = r'(?:(?:transitional|squamous|urothelial|cell|ductal|invasive|renal|advanced|metastatic|solid)\s+){0,4}'
    return (rf'(?:{en})\s+{diagnostic}{_NEOPLASM}|{_NEOPLASM}\s+(?:(?:of|in)\s+(?:the\s+)?)?(?:{en})'
            rf'|{_RU_TUMOR}\s+(?:{ru})')


_RULES = {
    'Bladder Cancer': _organ(r'(?<!gall\s)(?:urinary\s+)?bladder', r'мочев\w*\s+пузыр\w*') + r'|\b(?:рмп|мирмп|нмирмп|nmibc|mibc)',
    'Non-Muscle Invasive Bladder Cancer': r'nmibc|нмирмп|non\s*muscle\s+invasive\s+(?:urinary\s+)?bladder|не\s?мышечно\s?инвазивн\w*\s+(?:уротелиальн\w*\s+)?(?:рак\w*|карцином\w*)\s+мочев\w*',
    'Muscle Invasive Bladder Cancer': r'mibc|мирмп|(?<!non\s)(?<!non)muscle\s+invasive\s+(?:urinary\s+)?bladder|(?<!не\s)мышечно\s?инвазивн\w*\s+(?:уротелиальн\w*\s+)?(?:рак\w*|карцином\w*)\s+мочев\w*',
    'Urothelial Carcinoma': r'urothelial\s+(?:carcinoma|cancer)|transitional\s+cell\s+carcinoma|уротелиальн\w*\s+(?:рак\w*|карцином\w*)',
    'Renal Pelvis Cancer': _organ(r'renal pelvis',r'почечн\w*\s+лоханк\w*'),
    'Ureteral Cancer': _organ(r'ureter(?:al)?',r'мочеточник\w*'),
    'Gallbladder Cancer': _organ(r'gall\s?bladder',r'желчн\w*\s+пузыр\w*'),
    'Upper Tract Urothelial Carcinoma': r'utuc|upper\s+(?:urinary\s+)?tract\s+(?:urothelial\s+)?(?:carcinoma|cancer)|уротелиальн\w*\s+(?:рак\w*|карцином\w*)\s+верхн\w*\s+мочев\w*\s+пут\w*',
    'Kidney Cancer': _organ(r'kidney|renal',r'поч(?:к|ек)\w*') + r'|renal\s+cell\s+carcinoma|почечно\s?клеточн\w*\s+рак\w*',
    'Breast Cancer': _organ(r'breast|mammary',r'молочн\w*\s+желез\w*') + r'|рмж',
    'Lung Cancer': _organ(r'lung|bronchogenic',r'легк\w*') + r'|(?:n?sclc|н?мрл)',
    'Non-Small Cell Lung Cancer': r'nsclc|нмрл|non\s+small\s+cell\s+lung|немелкоклеточн\w*\s+рак\w*\s+легк\w*',
    'Small Cell Lung Cancer': r'sclc|мрл|(?<!non\s)small\s+cell\s+lung|мелкоклеточн\w*\s+рак\w*\s+легк\w*',
    'Melanoma': r'melanomas?|меланом\w*',
    'Prostate Cancer': _organ(r'prostat(?:e|ic)',r'(?:предстательн\w*\s+желез\w*|простат(?:а|ы|е|у|ой|ою))') + r'|рпж',
    'Pancreatic Cancer': _organ(r'pancrea(?:tic|s)',r'поджелудочн\w*\s+желез\w*'),
    'Colorectal Cancer': _organ(r'colorectal',r'толст\w*\s+кишк\w*') + r'|колоректальн\w*\s+рак\w*|крр',
    'HIV Infections': r'hiv(?:\s*[12])?|human immunodeficiency virus|вич',
    'Alzheimer Disease': r"alzheimer(?:[’']s)?(?: disease)?|альцгеймер\w*",
    'Diabetes Mellitus': r'diabetes(?: mellitus)?|сахарн\w*\s+диабет\w*|диабет\w*',
    'Obesity': r'obesity|ожирени\w*', 'Lymphoma': r'lymphomas?|лимфом\w*',
    'Leukemia': r'leuka?emias?|лейкоз\w*',
    'Cancer': r'cancers?|carcinomas?|neoplasms?|oncol\w*|oncolog\w*|онкологи\w*|рак(?:а|у|ом|е)?',
}
_PATTERNS = {key: re.compile(r'\b(?:'+p+r')\b') for key,p in _RULES.items()}
_PARENT = {'Non-Muscle Invasive Bladder Cancer':'Bladder Cancer','Muscle Invasive Bladder Cancer':'Bladder Cancer',
           'Non-Small Cell Lung Cancer':'Lung Cancer','Small Cell Lung Cancer':'Lung Cancer'}
_SECONDARY = re.compile(r'\b(?:metastas(?:is|es|tic\s+\w+\s+cancer)|metastatic\s+lesions?)\s+(?:to|in|of|involving)\s+(?:the\s+)?(?:urinary\s+)?bladder\b|\b(?:urinary\s+)?bladder\s+metasta(?:sis|ses)\b|\bsecondary\s+(?:malignant\s+)?(?:neoplasm|tumou?r|cancer|carcinoma)\s+(?:in|of)\s+(?:the\s+)?(?:urinary\s+)?bladder\b|метастаз\w*\s+в\s+мочев\w*\s+пузыр\w*')
_BLADDER_SECONDARY = re.compile(r'\bsecondary\s+(?:urinary\s+)?bladder\s+(?:cancer|carcinoma)|\b(?:urinary\s+)?bladder\s+(?:cancer|carcinoma)\s+(?:secondary to|metastatic from)|\b(?:renal|breast|lung|colon|prostatic|prostate)\s+(?:\w+\s+){0,2}(?:cancer|carcinoma)\s+(?:in|of|involving|metastatic to)\s+(?:the\s+)?(?:urinary\s+)?bladder\b')
_BROAD = re.compile(r'(?:(?:adult|advanced|metastatic|recurrent|invasive|malignant|muscle invasive|non muscle invasive|unresectable|refractory|relapsed|locally|stage [iv]+)\s+)*(?:solid\s+tumou?rs?|cancers?|malignancies|urothelial (?:cancer|carcinoma)|transitional cell carcinoma|(?:urinary )?bladder (?:cancer|carcinoma|neoplasms?)|neoplasms?)(?: nos| unspecified)?')
_GENERIC_DISEASE = re.compile(r'^(?:cancers?|carcinoma|malignancy|neoplasms?|oncology|онколог\w*|рак(?:а|у|ом|е)?)$')


@lru_cache(maxsize=256)
def canonical(text):
    found=CONDITIONS.get(norm(text), '')
    from semantic_lexicon import DISEASES
    specific=next((key for key,aliases in DISEASES.items() if norm(text) in {norm(key),*(norm(a) for a in aliases)}),'')
    return specific or found


def terms(text):
    key = canonical(text)
    if not key:return ()
    from semantic_lexicon import DISEASES
    return tuple(dict.fromkeys((key, *(VOCAB.get(key) or DISEASES.get(key) or ()))))


def _matches(key, value):
    if key.endswith('Bladder Cancer') and (_SECONDARY.search(value) or _BLADDER_SECONDARY.search(value)):
        return False
    if key=='Cancer' and any(_PATTERNS[k].search(value) for k in ('Melanoma','Lymphoma','Leukemia')):
        return True
    if key in _PATTERNS:return bool(_PATTERNS[key].search(value) or canonical(value) == key)
    return bool(canonical(value)==key or any(norm(term) in value for term in terms(key)))


def question_indication(text):
    value = norm(text)
    matched = {key for key in VOCAB if key != 'Cancer' and _matches(key, value)}
    if matched.intersection({'Bladder Cancer','Upper Tract Urothelial Carcinoma','Renal Pelvis Cancer','Ureteral Cancer'}):
        matched.discard('Urothelial Carcinoma')
    for sub, parent in _PARENT.items():
        if sub in matched:
            matched.discard(parent)
    if len(matched) > 1:
        raise ValueError('Укажите одно показание за запрос, чтобы сохранить раздельные группы исследований.')
    if matched:
        return next(iter(matched))
    if _GENERIC_DISEASE.fullmatch(value) or re.search(r'\b(?:рак(?:а|ом|е)?|cancer)(?:\s*$|\s+(?:в целом|за |в сша|в китае|в японии|in japan|in china|in the united states))',value) or re.search(r'\b(?:все виды рака|любые опухоли|all cancers)\b', value):
        return 'Cancer'
    return ''


def indication_basis(text, conditions, title=''):
    """Only explicit primary disease evidence from conditions or a compatible study title."""
    key = canonical(text)
    if not key:
        return ''
    values = [norm(c) for c in conditions if isinstance(c, str) and c.strip()]
    if key=='Bladder Cancer' and any(re.search(r'\bnec (?:of (?:the )?)?(?:urinary )?bladder\b',v) for v in values) and any('neuroendocrine carcinoma' in v for v in values):
        return 'condition'
    if any(_matches(key, c) for c in values):
        return 'condition'
    if not _matches(key, norm(title)):
        return ''
    if values and not any(_BROAD.fullmatch(c) for c in values):
        return ''
    return 'title'


def record_basis(text, conditions, title, other=()):
    if not text:
        return 'unrestricted'
    if canonical(text):
        return indication_basis(text, conditions, title)
    term = norm(text)
    return 'literal' if term and any(term in norm(v) for v in [title,*conditions,*other] if isinstance(v,str)) else ''


_CELL_QUERY = re.compile(r'\b(?:клеточн\w*\s+(?:(?:терапевтическ|лекарственн)\w*\s+)?(?:продукт\w*|иммунотерапи\w*|терапи\w*|технологи\w*|вмешательств\w*|препарат\w*)|(?:терапи\w*|лечение)\s+клетками|car\s?(?:t|nk)|cell(?:ular)?\s+(?:products?|therap(?:y|ies)|treatments?)|t\s+cell\s+therap(?:y|ies))\b')
_MOL_QUERY = re.compile(r'\b(?:молекул\w*|molecules?|антител\w*|antibod(?:y|ies))\b')
_INCLUDE = re.compile(r'\b(?:в том числе|включая|включительно|в том числе и|including|such as)\s+(?:и\s+)?(?:клеточн\w*|car\s?(?:t|nk)|cell(?:ular)?|(?:мал\w*\s+)?молекул\w*|антител\w*|small molecules?|antibod(?:y|ies))\b')
_SMALL = re.compile(r'\b(?:мал\w*|низкомолекулярн\w*)\s+молекул\w*|\b(?:small molecules?|низкомолекулярн\w*\s+препарат\w*)\b')
_ANTIBODY = re.compile(r'\b(?:антител\w*|antibod(?:y|ies))\b')
_NO_CELL = re.compile(r'\b(?:без|кроме|исключая|исключи\w*|excluding|except|without)\s+(?:клеточн\w*|cells?|cellular|car\s?t)\b')
_NO_MOL = re.compile(r'\b(?:без|кроме|исключая|исключи\w*|excluding|except|without)\s+(?:мал\w*\s+)?(?:молекул\w*|molecules?)\b')


def product_kinds(question):
    value = norm(question)
    if _NO_CELL.search(value):
        return ['molecule']
    if _NO_MOL.search(value):
        return ['cell']
    if _INCLUDE.search(value):
        return ['molecule','cell']
    cell = bool(_CELL_QUERY.search(value) or re.search(r'\b(?:только|исключительно)\s+(?:клеточн\w*|клетки)\b',value))
    molecule = bool(_MOL_QUERY.search(value) or _SMALL.search(value))
    return (['molecule'] if molecule else []) + (['cell'] if cell else []) or ['molecule','cell']


def product_scope(question):
    text = norm(question)
    kinds = product_kinds(text)
    if kinds == ['cell']:
        return 'cell'
    if _INCLUDE.search(text):
        return ''
    types = []
    if _SMALL.search(text):
        types.append('small_molecule')
    if _ANTIBODY.search(text):
        types.append('antibody')
    if types and 'cell' in kinds:
        types.append('cell')
    return '+'.join(types)


def mentions_products(question):
    value = norm(question)
    return bool(product_kinds(value)!=['molecule','cell'] or _CELL_QUERY.search(value) or _MOL_QUERY.search(value) or _INCLUDE.search(value))


def specific_target(question):
    value = norm(question)
    return bool(re.search(r'\b(?:для лечения|против|при|по показанию|для терапии|(?:treatment|therapies) for|treatment of|disease|carcinoma|cancer|рак(?:а|у|ом|е)?|болезн\w*|синдром\w*)\b',value))


def literal_target(question):
    """Keep unknown explicit targets local. Never replace an unfamiliar cancer with all cancer."""
    text = norm(question)
    marker = re.search(r'\b(?:для лечения|по показанию|для терапии|против|при|treatment of|treatments? for|therapies for)\s+([^.!?]+)', text)
    if not marker:
        marker = re.search(r'\b((?:рак(?:а|у|ом|е)?|синдром\w*|болезн\w*|carcinoma of|cancer of)\s+[^.!?]+)', text)
    if not marker:
        return ''
    value = re.split(r'\s+(?:в|за|на|с|по состоянию|in|during|over|by|as of|за период|только|only|за последние)\s+|\s+20\d\d\b',marker[1])[0]
    return value.strip(' .?!')[:90]


def treatment_only(question):
    return bool(re.search(r'\b(?:для лечения|для терапии|лечени[ея]\s+(?:рака|опухол\w*)|treatment of|treatments? for|therapies for|to treat)\b',norm(question)))


def filter_purpose(rows, requested):
    if not requested:
        return rows
    result = []
    for row in rows:
        if row.get('event')=='regulatory':
            result.append(row)
            continue
        title=norm(row.get('title'))
        incidental = re.search(r'\b(?:prophylactic antibiotics?|antibiotic prophylaxis|prevention of (?:infection|postoperative|surgical site)|management of (?:pain|fatigue|nausea)|cancer (?:screening|survivorship))\b',title)
        if not incidental and (row.get('primary_purpose')=='TREATMENT' or
                               not row.get('primary_purpose') and re.search(r'\b(?:treatment of|treatment for|to treat)\b',title)):
            names=row.get('interventions') or row.get('product_names') or []
            roles=row.get('intervention_roles') or {}
            selected=[n for n in names if n not in roles]
            if names and not selected:
                continue
            if len(selected)!=len(names):
                row=dict(row,name=' / '.join(selected[:4])[:240],interventions=selected,product_names=selected,product_count=len(selected),source_interventions=names)
            result.append(row)
    return result



_ANTIBODY_NAME = re.compile(r'\b(?:[a-z]{3,}(?:mab|bart|mig|tug)|(?:monoclonal|bispecific) antibod(?:y|ies))\b')
# Unambiguous small-molecule INN stems or an explicit source description.
# An unverified code or a generic Drug record alone cannot establish modality.
_SMALL_NAME = re.compile(r'\b(?:[a-z]{2,}(?:nib|parib|ciclib|lisib|sertib|gliflozin|gliptin|statin|vir|pril|sartan|prazole|zomib|olol|caine|rubicin|taxel|platin|abine|trexed|afil|dronate|tidine|estrant|clax|lukast|oxetine|penem)|small molecule)\b')
_REGIMEN_SPLIT = re.compile(r'\s*(?:\+|/|\band\b|\bin combination with\b|\bplus\b)\s*',re.I)


def filter_products(rows, scope):
    if not scope:
        return rows
    allowed = set(scope.split('+'))
    out = []
    for row in rows:
        kind = row.get('kind')
        if kind == 'cell':
            if 'cell' in allowed:
                out.append(row)
            continue
        if kind != 'molecule':
            continue
        original = row.get('interventions') or row.get('product_names') or [row.get('name','')]
        selected = []
        for name in original:
            for part in _REGIMEN_SPLIT.split(name):
                words = norm(part)
                antibody = bool(_ANTIBODY_NAME.search(words))
                match = antibody and 'antibody' in allowed or 'small_molecule' in allowed and _SMALL_NAME.search(words) and not antibody
                title=norm(row.get('title'))
                if re.search(r'\b(?:lymphodepletion|lymphodepleting|t cell therap|cellular therap|chimeric antigen receptor|transduced lymphocytes)',title) and words not in title:
                    continue
                if match and part.strip() not in selected:
                    selected.append(part.strip())
        if selected:
            out.append(dict(row, name=' / '.join(selected[:4])[:240], source_interventions=list(original),
                            interventions=selected, product_names=selected, product_count=len(selected)))
    return out
