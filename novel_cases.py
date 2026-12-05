"""AT-NOVEL: frozen reference population read-only through authenticated science API.

Trial metadata are real, the pre-existing identity set is a *test assumption*.
Never insert the examples into the operational asset or identity tables.
"""
from datetime import datetime,timezone,date,time
from pathlib import Path
from collections import Counter
import json,hashlib,unicodedata
from entity_workbench import _novelty
from export_rights import denied_hashes

PIN='ae2aa65e27cbd52f0fca51ece8f9c2c4d554807fd9b1aaefd903f1fa1cb63f19'
FILE=Path(__file__).with_name('novel_cases.json')
AREAS={'oncology':'Онкология','metabolic':'Метаболические заболевания','vascular':'Сосудистые заболевания'}
CLASSES={'small_molecule':'Малая молекула','cell_therapy':'Клеточная терапия','antibody':'Антитело','peptide':'Пептид','combination':'Комбинация'}
# References substantiate the scope of the product name. A name match does
# not establish world novelty, indication equivalence, or market permission.
BOOK={
 'NCT04305496':('Capivasertib','small_molecule','oncology','https://pubmed.ncbi.nlm.nih.gov/40310965/'),
 'NCT02348216':('Axicabtagene Ciloleucel','cell_therapy','oncology','https://www.cancer.gov/publications/dictionaries/cancer-drug/def/axicabtagene-ciloleucel'),
 'NCT02142738':('Pembrolizumab','antibody','oncology','https://www.cancer.gov/publications/dictionaries/cancer-drug/def/pembrolizumab'),
 'NCT03574597':('Semaglutide','peptide','metabolic','https://www.accessdata.fda.gov/drugsatfda_docs/label/2025/215256s024lbl.pdf#page=17'),
 'NCT00991029':('Clopidogrel + aspirin','combination','vascular','https://clinicaltrials.gov/study/NCT00991029'),
}
LABELS={'regimen_of_known_components':'Новый режим без нового актива',
 'first_identified_in_local_comparison':'Впервые в контрольном наборе',
 'known_local_product':'Ранее известный актив',
 'component_identity_requires_review':'Уточнить идентичность',
 'regimen_components_require_review':'Проверить состав режима'}
def _fold(v):
    return ' '.join(unicodedata.normalize('NFKC',v).casefold().split())
def _read():
    raw=FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError('Изменился контрольный набор. Требуется повторная приёмка.')
    data=json.loads(raw)
    seen=set()
    for r in data:
        if hashlib.sha256(r['raw'].encode()).hexdigest()!=r['sha256']:raise ValueError('Изменён исходный ответ реестра')
        p=json.loads(r['raw'])['protocolSection']
        n=p['identificationModule']['nctId']
        if n not in BOOK or n in seen or not r['api'].startswith('https://clinicaltrials.gov/api/v2/studies/'+n+'?fields='):raise ValueError('Несовпадение протокола')
        seen.add(n)
    if seen!=set(BOOK):raise ValueError('Неполный контрольный набор')
    return data

def _classify(n,p,rec,cap):
    name,typ,area,ref=BOOK[n]
    m=p['armsInterventionsModule']
    branch='protocolSection.armsInterventionsModule.'
    regime=typ=='combination'
    if regime:
        # POINT used aspirin as background therapy. It is not listed as a
        # stand-alone arm intervention; the documented same-arm link matters.
        ids=['clopidogrel','aspirin']
        groups=[i for i,g in enumerate(m['armGroups']) if 'Drug: Clopidogrel' in g.get('interventionNames',[]) and
                _fold(g.get('description',''))=='patients assigned to clopidogrel in addition to aspirin']
        resolved=len(groups)==1
        locator=branch+('armGroups[%d].description'%groups[0] if resolved else 'armGroups')
    else:
        ids=[_fold(name)]
        idx=[i for i,x in enumerate(m['interventions']) if _fold(x['name'])==ids[0] and x['type']==('BIOLOGICAL' if typ=='cell_therapy' else 'DRUG')]
        resolved=len(idx)==1
        locator=branch+('interventions[%d].name'%idx[0] if resolved else 'interventions')
    # Fixed hypothetical local inventory before the five events. A real
    # portfolio would require signed, versioned identity review.
    baseline={'clopidogrel','aspirin'}
    target='regimen:'+n if regime else ids[0]
    entity=dict(id=target,kind='regimen' if regime else 'product',component_ids=ids if regime else [],
                source_refs=[{'id':rec['sha256']}],basis='frozen_identity_fixture')
    mapping={k:k for k in set(ids)|baseline|{target}}
    if regime and not resolved:
        mapping.pop('aspirin')
    result=_novelty(entity,baseline,baseline,{},mapping,baseline.union(ids) if resolved else baseline,cap)
    state=result['classification']
    s=p['statusModule']
    return dict(nct=n,name=name,modality=typ,modality_label=CLASSES[typ],area=area,area_label=AREAS[area],
        classification=state,label=LABELS[state],identity_check='reference_match' if resolved else 'requires_review',
        assessment_candidate=state=='first_identified_in_local_comparison',new_entities=result['new_molecules_local'],
        monitoring=result['competitive_monitoring'],own_manufacturing=result['own_manufacturing'] if not regime else 'not_applicable',
        review_routes=result['feasible_review_routes'] if resolved and not regime else [],world_novelty='unknown',
        url='https://clinicaltrials.gov/study/'+n,modality_source=ref,sha256=rec['sha256'],captured_at=rec['captured'],
        updated=s['lastUpdatePostDateStruct']['date'],first_posted=s['studyFirstPostDateStruct']['date'],
        phases=p['designModule']['phases'],status=s['overallStatus'],locator=locator,
        indication=p['conditionsModule']['conditions'][0],requires_expert=True)
def dispatch(body):
    allowed={'query','modality','area','own_capacity','as_of'}
    if not isinstance(body,dict) or set(body)-allowed:raise ValueError('Неизвестные параметры фильтра')
    if any(type(x)!=str or len(x)>120 or not x.isprintable() for x in body.values()):raise ValueError('Некорректная строка')
    query=_fold(body.get('query',''))
    area=body.get('area','');typ=body.get('modality','');cap=body.get('own_capacity','unknown')
    if cap not in ('unknown','available','blocked') or area and area not in AREAS or typ and typ not in CLASSES:raise ValueError('Неизвестный фильтр')
    cutoff=body.get('as_of','')
    dt=datetime.combine(date.fromisoformat(cutoff),time.max,tzinfo=timezone.utc) if cutoff else datetime.now(timezone.utc)
    if cutoff and dt.date().isoformat()!=cutoff:raise ValueError('Дата должна иметь вид ГГГГ-ММ-ДД')
    records=_read()
    denied=denied_hashes()
    # Evaluate availability before applying user filters or publishing totals.
    rows=[]
    for rec in records:
        if rec['sha256'] in denied or datetime.fromisoformat(rec['captured'])>dt:continue
        p=json.loads(rec['raw'])['protocolSection']
        row=_classify(p['identificationModule']['nctId'],p,rec,cap)
        if area and row['area']!=area or typ and row['modality']!=typ:continue
        if query and not any(query in _fold(row[k]) for k in ('nct','name','area_label','modality_label','indication')):continue
        rows.append(row)
    return dict(version='novel-cases/1',source='ClinicalTrials.gov',terms='https://clinicaltrials.gov/terms-conditions',
        processed_at=max((r['captured_at'] for r in rows),default=None),count=len(rows),rows=rows,
        as_of=dt.isoformat(),own_capacity=cap,areas=AREAS,modalities=CLASSES,
        totals=dict(candidates=sum(r['assessment_candidate'] for r in rows),regimen_only=sum(r['classification']=='regimen_of_known_components' for r in rows),
                    monitored=sum(r['monitoring'] for r in rows),by_area=dict(Counter(r['area'] for r in rows))),
        scope='Контрольная выборка из пяти протоколов ClinicalTrials.gov. В исходном учебном каталоге известны только клопидогрел и аспирин. Классы продуктов размечены по справочным источникам. Мировая новизна и доступность мощностей не установлены. Дата среза относится к получению протокола. Назначения и результаты лечения не оцениваются.')
