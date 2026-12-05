"""Evidence requirements for the twelve portfolio criteria; never manufactures scores.

This is a research work queue, not a utility model or a source authenticity check.
Only the caller's validated clinical-intelligence contract can contribute facts.
Public queries are templates: private candidate/cohort values are never inserted.
"""
from copy import deepcopy
from collections import Counter
from datetime import date
from calendar import monthrange
import hashlib
import json
import math
from urllib.parse import urlsplit

SCHEMA = 'clinical-criterion-requirements/1'
KEYS = ('clinical', 'safety', 'literature', 'need', 'market', 'rights',
        'production', 'competition', 'funding', 'economics', 'regulatory', 'novelty')
LABELS = ('Клиническая база', 'Безопасность', 'Публикации', 'Потребность', 'Рынок',
          'Права', 'Производство', 'Конкурентная позиция', 'Финансирование',
          'Экономика', 'Регистрация', 'Новизна')

def _input(key, label, kinds, method, query):
    return dict(id=key, label=label, accepted_claim_kinds=kinds.split(),
                method=method, public_query=query)

_SPECS = {
'clinical': dict(
    inputs=[
        _input('population_estimand','Когорта, estimand, роль продукта и время отсчёта',
               'contrast endpoint_proportion published_endpoint study_population',
               'Протокол/SAP; CONSORT; ICH E9(R1)',
               'ClinicalTrials.gov "[PUBLIC_PRODUCT]" "[PUBLIC_INDICATION]" protocol estimand population'),
        _input('effect','Оценка эффекта или описательный исход допустимого дизайна',
               'contrast endpoint_proportion published_endpoint',
               'Сохранить опубликованный HR/ORR/PFS/OS/DOR; RR/OR/RD только из согласованных числителей',
               'PubMed "[PUBLIC_PRODUCT]" "[PUBLIC_INDICATION]" primary efficacy results'),
        _input('precision','Интервал неопределённости для того же исхода',
               'contrast endpoint_proportion published_endpoint',
               'Опубликованный CI; Wilson/exact binomial; Newcombe RD при применимых входах',
               'PubMed "[PUBLIC_PRODUCT]" confidence interval primary endpoint supplementary appendix'),
        _input('study_design','Дизайн, рандомизация, censoring/intercurrent-event strategy',
               'study_design',
               'Проверка протокола и плана статистического анализа',
               'ClinicalTrials.gov "[PUBLIC_PRODUCT]" protocol statistical analysis plan'),
        _input('bias_assessment','Оценка риска смещения с доменными основаниями',
               'risk_of_bias',
               'RoB 2 для RCT; ROBINS-I для нерандомизированного сравнительного исследования',
               'Cochrane risk of bias randomized nonrandomized "[PUBLIC_PRODUCT]"'),
        _input('clinical_importance','Заранее обоснованная клиническая значимость эффекта',
               'clinical_significance_threshold',
               'Документированная clinically important difference/валидированная шкала для контекста',
               'ESMO MCBS clinically meaningful benefit "[PUBLIC_INDICATION]" endpoint')],
    sources=['https://clinicaltrials.gov/', 'https://pubmed.ncbi.nlm.nih.gov/', 'https://www.fda.gov/'],
    limits=['Медианы PFS/OS не являются HR.', 'Однораменный ORR не идентифицирует сравнительную пользу.',
            'Эффект схемы не приписывается компоненту.', 'Нельзя получать utility 0–100 из наличия статьи или p-value.']),
'safety': dict(
    inputs=[
        _input('toxicity_counts','Число пациентов с событием и знаменатель safety population',
               'safety_counts toxicity_counts',
               'Биномиальная частота с CI; отдельные знаменатели для AE/SAE/grade≥3',
               'ClinicalTrials.gov "[PUBLIC_PRODUCT]" adverse events safety population'),
        _input('toxicity_precision','Интервал неопределённости частоты токсичности',
               'safety_counts toxicity_counts',
               'Опубликованный CI или воспроизводимый Wilson/Clopper–Pearson из точных patient counts',
               'ClinicalTrials.gov "[PUBLIC_PRODUCT]" safety adverse events confidence interval'),
        _input('toxicity_definition','Тип, степень, причинная атрибуция и система градации',
               'toxicity_definition',
               'CTCAE; ASTCT для CRS/ICANS; отдельная атрибуция лечения и режима',
               'PubMed "[PUBLIC_PRODUCT]" CTCAE ASTCT CRS ICANS adverse events'),
        _input('safety_follow_up','Экспозиция, горизонт и полнота наблюдения',
               'safety_follow_up',
               'Общий горизонт для рисков; person-time для incidence rate; CIF при competing risks',
               'PubMed "[PUBLIC_PRODUCT]" safety exposure follow-up adverse event person years'),
        _input('safety_comparator','Сопоставимая контрольная группа или обоснование её отсутствия',
               'safety_comparison_design',
               'RR/OR/RD/NNH только для совместимых независимых групп; single-arm CI без причинного вывода',
               'PubMed "[PUBLIC_PRODUCT]" randomized comparator safety analysis'),
        _input('risk_tolerance','Контекст тяжести болезни и обоснованный порог приемлемого риска',
               'safety_acceptability_threshold',
               'Контекстная оценка benefit–risk, без универсального процента допустимой токсичности',
               'FDA benefit risk assessment "[PUBLIC_INDICATION]" serious adverse reactions')],
    sources=['https://clinicaltrials.gov/', 'https://www.fda.gov/', 'https://ctep.cancer.gov/'],
    limits=['События и пациенты с событием — разные числители.', 'Отсутствие опубликованных AE не означает нулевой риск.',
            'Нельзя сравнивать safety и ITT знаменатели без обоснования.', 'NNH без общего горизонта не допускается.']),
'literature': dict(
    inputs=[
        _input('primary_sources','Датированные первичные результаты с точными локаторами',
               'contrast endpoint_proportion published_endpoint safety_counts study_report',
               'Evidence extraction с provenance и версиями',
               'PubMed "[PUBLIC_PRODUCT]" "[PUBLIC_INDICATION]" trial results'),
        _input('study_families','Связь публикаций, регистров и обновлений одной семьи исследования',
               'study_family_map',
               'Дедупликация trial families; учёт зависимых outcomes и общих контролей',
               'PubMed ClinicalTrials.gov "[PUBLIC_PRODUCT]" trial registration secondary analysis'),
        _input('bias_assessment','Риск смещения и независимость экспертизы',
               'risk_of_bias',
               'Доменные RoB 2/ROBINS-I; оценка пропущенных результатов',
               'Cochrane "[PUBLIC_PRODUCT]" risk of bias reporting'),
        _input('search_completeness','Воспроизводимая стратегия и границы поиска',
               'systematic_search_log',
               'PRISMA-S; реестры, препринты, публикации, протоколы; журнал дат и запросов',
               'PRISMA-S systematic review search reporting trial registries'),
        _input('certainty','Уверенность по каждому исходу с причинами понижения',
               'evidence_certainty',
               'GRADE с явными доменами; без подмены качества числом публикаций',
               'GRADE certainty of evidence imprecision inconsistency indirectness')],
    sources=['https://pubmed.ncbi.nlm.nih.gov/', 'https://clinicaltrials.gov/', 'https://www.cochrane.org/'],
    limits=['Несколько отчётов одной выборки не являются независимыми исследованиями.',
            'Число статей не является качеством доказательства.', 'Метаанализ требует сопоставимого estimand.']),
'need': dict(
    inputs=[
        _input('target_cohort','Когорта РФ: показание, стадия, линия, биомаркер',
               'ru_target_cohort',
               'Вложенные условные доли без двойного учёта',
               'Минздрав клинические рекомендации "[PUBLIC_INDICATION]" стадия линия биомаркер'),
        _input('burden','Заболеваемость/распространённость и исходы для этой когорты',
               'ru_burden',
               'Возрастная стандартизация, uncertainty intervals, согласованные годы',
               'Россия онкологический регистр "[PUBLIC_INDICATION]" заболеваемость распространенность'),
        _input('unmet_need','Неудовлетворённая потребность и реально доступный стандарт',
               'unmet_need',
               'Сопоставление клинических рекомендаций с доступом и outcome gaps',
               'Минздрав клинические рекомендации "[PUBLIC_INDICATION]" последующие линии терапии')],
    sources=['https://cr.minzdrav.gov.ru/', 'https://rosstat.gov.ru/'],
    limits=['Зарубежная распространённость не заменяет численность целевой когорты РФ.',
            'Наличие регистрации не доказывает доступность лечения.']),
'market': dict(
    inputs=[
        _input('eligible_population','Численность подходящей когорты РФ в нужный период',
               'ru_target_cohort',
               'Population funnel с зависимыми условными долями и неопределённостью',
               'Россия "[PUBLIC_INDICATION]" эпидемиология стадия биомаркер'),
        _input('access','Доля диагностируемых, направляемых и получающих лечение',
               'market_access',
               'Наблюдаемые patient flows; отдельные сценарии внедрения',
               'Россия "[PUBLIC_INDICATION]" доступность диагностика лечение регистр'),
        _input('net_price','Реальная цена и дата/условия закупки',
               'net_price',
               'Нормализация дозы, упаковки, НДС, года и валюты',
               'ЕИС закупки "[PUBLIC_PRODUCT]" цена контракт'),
        _input('adoption','Подтверждённая динамика объёма или явно обозначенный сценарий',
               'market_adoption_evidence',
               'Проверка временных рядов и внешняя/временная валидация прогноза',
               'Россия "[PUBLIC_PRODUCT]" объем закупок динамика')],
    sources=['https://zakupki.gov.ru/', 'https://grls.rosminzdrav.ru/'],
    limits=['Продажи другой страны не являются рынком РФ.', 'Размер рынка не вычисляется из общей заболеваемости без eligibility/access.',
            'Сценарная доля рынка не становится наблюдаемым фактом.']),
'rights': dict(
    inputs=[
        _input('territorial_rights','Права на молекулу, форму и показание в РФ',
               'territorial_rights',
               'Патентные семейства, объём claims, срок и правовой статус на дату',
               'Роспатент "[PUBLIC_PRODUCT]" патент Российская Федерация'),
        _input('license_scope','Возможность и условия лицензирования у правообладателя',
               'license_scope',
               'Документальный анализ territory/field-of-use/exclusivity/encumbrances',
               '"[PUBLIC_PRODUCT]" licensing territorial rights official'),
        _input('legal_review','Проверенное заключение специалиста об ограничениях',
               'rights_legal_review',
               'FTO review по конкретному продукту, способу и рынку',
               'Роспатент патентный поиск правовой статус')],
    sources=['https://new.fips.ru/', 'https://patentscope.wipo.int/'],
    limits=['Истечение одного патента не означает FTO.', 'Публичный патент не доказывает готовность правообладателя дать лицензию.']),
'production': dict(
    inputs=[
        _input('process','Документированная технология, спецификация и transferability',
               'manufacturing_process',
               'CMC gap analysis; критические атрибуты качества и process parameters',
               '"[PUBLIC_PRODUCT]" manufacturing process quality attributes CMC'),
        _input('capacity','Площадка, мощность, yield и цепочка поставок',
               'manufacturing_capacity',
               'Материальный баланс; bottleneck/capacity analysis; uncertainty',
               '"[PUBLIC_PRODUCT]" manufacturing capacity yield supply chain'),
        _input('quality','Контроль качества, стабильность, potency и release',
               'manufacturing_quality',
               'Согласованные release assays; comparability; для клеток viability/potency',
               'FDA cell gene therapy potency comparability manufacturing guidance'),
        _input('technology_transfer','Трансфер, GMP и подтверждённые затраты/сроки',
               'technology_transfer',
               'План валидации процесса и документированная оценка ресурсов',
               'ICH Q5E comparability technology transfer GMP')],
    sources=['https://www.ich.org/', 'https://www.fda.gov/'],
    limits=['Тип молекулы не определяет производственную готовность компании.',
            'Для клеточного продукта не заменять viability и potency одной частотой клинического ответа.']),
'competition': dict(
    inputs=[
        _input('ru_alternatives','Зарегистрированные и реально доступные альтернативы РФ',
               'ru_alternative',
               'Показание/линия/биомаркер/режим/территория на дату',
               'Минздрав клинические рекомендации "[PUBLIC_INDICATION]" "[PUBLIC_PRODUCT]"'),
        _input('comparability','Сопоставимость estimand и модификаторов эффекта',
               'cohort_comparability',
               'PICO/estimand matrix; overlap; missing effect modifiers',
               'PubMed "[PUBLIC_INDICATION]" comparative effectiveness effect modifiers'),
        _input('relative_effect','Прямое сравнение либо допустимое anchored indirect/NMA',
               'comparative_effect',
               'NMA только connected network, transitivity, covariance и consistency assessment',
               'PubMed "[PUBLIC_INDICATION]" randomized network meta analysis transitivity')],
    sources=['https://cr.minzdrav.gov.ru/', 'https://grls.rosminzdrav.ru/', 'https://pubmed.ncbi.nlm.nih.gov/'],
    limits=['Разность медиан из разных исследований не является сравнительным эффектом.',
            'Без transitivity и связанной сети NMA не допускается.', 'SUCRA не является доказательством пользы или оптимальной стратегии.']),
'funding': dict(
    inputs=[
        _input('funding_source','Подтверждённый источник и доступность финансирования',
               'funding_commitment',
               'Договор/решение программы, целевое назначение и условия',
               'официальная программа финансирования разработка лекарственных средств'),
        _input('funding_schedule','Суммы, периоды, milestones и ограничения',
               'funding_schedule',
               'Датированный денежный календарь; условные выплаты отдельно',
               'официальная программа лекарственные средства условия финансирования этапы'),
        _input('funding_sufficiency','Сопоставление обязательств с бюджетом и рисками',
               'funding_sufficiency',
               'Cash-flow coverage и stress scenarios по одной валюте/периоду',
               'clinical development funding budget cash flow milestone obligations')],
    sources=['https://minpromtorg.gov.ru/', 'https://minzdrav.gov.ru/'],
    limits=['Наличие программы не означает одобрение конкретного проекта.',
            'Гипотетический грант не заполняет подтверждённое финансирование.']),
'economics': dict(
    inputs=[
        _input('costs','Полные затраты по перспективе, периоду и когорте',
               'economic_costs',
               'Cost ledger: приобретение, введение, AE, диагностика, производство, follow-up',
               '"[PUBLIC_PRODUCT]" cost effectiveness resource use adverse events'),
        _input('health_outcomes','Сопоставимые эффекты, utilities и время',
               'economic_health_outcomes',
               'QALY/RMST с обоснованной экстраполяцией; отдельная неопределённость модели',
               '"[PUBLIC_INDICATION]" health utility survival cost effectiveness'),
        _input('economic_inputs','Цена, объём, дисконтирование, перспектива и порог',
               'economic_inputs',
               'BIA/CEA/NMB по согласованному горизонту и проверенным единицам',
               'Россия оценка технологий здравоохранения экономическая оценка методические рекомендации'),
        _input('economic_uncertainty','Параметрическая и структурная неопределённость',
               'economic_uncertainty',
               'Сценарии, PSA/EVPI/EVSI только при обоснованных распределениях',
               'health economic evaluation probabilistic sensitivity analysis structural uncertainty')],
    sources=['https://rosmedex.ru/', 'https://pubmed.ncbi.nlm.nih.gov/'],
    limits=['PFS не заменяет длительность терапии.', 'rNPV не вычисляется из выдуманной вероятности успеха.',
            'Сценарный диапазон не является доверительным интервалом.']),
'regulatory': dict(
    inputs=[
        _input('jurisdiction_status','Статус продукта/формы/показания в целевой юрисдикции',
               'regulatory_status',
               'Датированное решение, действующий label и последующие изменения',
               'ГРЛС "[PUBLIC_PRODUCT]" регистрационное удостоверение показания'),
        _input('regulatory_path','Обоснованный путь и требования к доказательствам',
               'regulatory_path',
               'Gap analysis с учётом modality, ранней фазы, biomarker, surrogate endpoint',
               'ЕАЭС правила регистрации лекарственных препаратов клеточная терапия'),
        _input('regulatory_obligations','Пострегистрационные обязательства и риски',
               'regulatory_obligations',
               'Confirmatory trial/долгосрочное наблюдение, withdrawals и safety changes',
               'FDA "[PUBLIC_PRODUCT]" postmarketing requirements withdrawal safety')],
    sources=['https://grls.rosminzdrav.ru/', 'https://eec.eaeunion.org/', 'https://www.fda.gov/'],
    limits=['Одобрение FDA не является регистрацией в РФ.', 'Подача заявки не является одобрением.',
            'Ускоренная регистрация не подтверждает OS автоматически.']),
'novelty': dict(
    inputs=[
        _input('identity_novelty','Различение новой молекулы, платформы, режима и показания',
               'novelty_identity',
               'Entity resolution с датированными событиями и сопоставимыми идентификаторами',
               '"[PUBLIC_PRODUCT]" first in class mechanism of action indication approval'),
        _input('mechanistic_evidence','Механистические и трансляционные основания',
               'mechanistic_evidence',
               'Цепь target engagement→biomarker→clinical endpoint; проверка альтернативных объяснений',
               'PubMed "[PUBLIC_PRODUCT]" mechanism target engagement translational biomarker'),
        _input('prior_art','Датированные аналоги и отличия в проверяемых свойствах',
               'prior_art',
               'Ландшафт публикаций/патентов/регуляторных событий с temporal cutoff',
               'PubMed patent "[PUBLIC_PRODUCT]" "[PUBLIC_INDICATION]" mechanism analogues')],
    sources=['https://pubmed.ncbi.nlm.nih.gov/', 'https://patentscope.wipo.int/', 'https://clinicaltrials.gov/'],
    limits=['Новый target или патент не доказывает клиническое преимущество.',
            'Гипотеза механизма не является валидированным прогнозом успеха.']),
}

# These are minimum payload semantics, not an appraisal of whether findings are favourable.
# A dated source and a claim kind alone cannot satisfy a substantive obligation.
_VALUE_FIELDS = {
 'population_estimand': ('endpoint','estimand','time_origin','timeframe','analysis_set'),
 'study_design': ('design','allocation','analysis_set','time_origin','intercurrent_strategy'),
 'bias_assessment': ('tool','domains','overall_judgement'),
 'clinical_importance': ('endpoint','threshold','unit','population','rationale'),
 'toxicity_definition': ('endpoint','grading_system','grade','attribution'),
 'safety_follow_up': ('timeframe','analysis_set','exposure_definition','censoring'),
 'safety_comparator': ('design','population','timeframe','comparison_scope'),
 'risk_tolerance': ('endpoint','population','decision_context','rationale'),
 'study_families': ('trial_id','reports','overlap_assessment'),
 'search_completeness': ('sources','queries','searched_at','eligibility'),
 'certainty': ('framework','domains','outcome','overall_judgement'),
 'target_cohort': ('territory','indication','line','biomarker','period','population'),
 'burden': ('territory','population','period','value','unit'),
 'unmet_need': ('territory','population','standard_of_care','access_gap','outcome_gap'),
 'eligible_population': ('territory','population','period','value','unit','eligibility'),
 'access': ('territory','population','period','eligible_denominator','treated_numerator'),
 'net_price': ('territory','amount','currency','unit','date','terms'),
 'adoption': ('territory','population','observations','unit','method'),
 'territorial_rights': ('territory','product','field_of_use','status','effective_date','review_date'),
 'license_scope': ('territory','rights_holder','field_of_use','exclusivity','document_basis'),
 'legal_review': ('territory','reviewer','review_date','scope','conclusions'),
 'process': ('platform','process_stages','critical_quality_attributes','transfer_constraints'),
 'capacity': ('site','capacity','capacity_unit','period','yield','yield_basis'),
 'quality': ('specifications','assays','acceptance_criteria','stability'),
 'technology_transfer': ('site','gmp_status','transfer_plan','resources','timeline'),
 'ru_alternatives': ('name','stage','applies_if','source_ids'),
 'comparability': ('source_population','target_population','estimand','effect_modifiers','overlap_assessment'),
 'relative_effect': ('endpoint','estimand','estimate','ci','ci_level','comparison_method','assumption_evidence'),
 'funding_source': ('source_name','commitment_status','amount','currency','conditions','period'),
 'funding_schedule': ('payments','currency','milestones','conditions'),
 'funding_sufficiency': ('budget','committed_funding','currency','period','stress_assumptions'),
 'costs': ('cost_items','currency','perspective','period','population'),
 'health_outcomes': ('outcomes','utilities','horizon','population','extrapolation_assumptions'),
 'economic_inputs': ('price','volume','discount_rate','currency','perspective','horizon','threshold_basis'),
 'economic_uncertainty': ('parameter_distributions','structural_scenarios','dependence','outputs'),
 'jurisdiction_status': ('territory','product','indication','form','status','effective_date'),
 'regulatory_path': ('territory','product','path','required_evidence','remaining_gaps'),
 'regulatory_obligations': ('territory','product','obligations','status','review_date'),
 'identity_novelty': ('product_identity','novelty_type','prior_comparator','event_date','basis'),
 'mechanistic_evidence': ('target','exposure','target_engagement','clinical_link','limitations'),
 'prior_art': ('comparators','search_date','differences','search_scope'),
}
_NUMERIC_FIELDS = {'threshold','value','amount','capacity','yield','eligible_denominator',
                   'treated_numerator','estimate','ci_level','budget','committed_funding',
                   'price','volume','discount_rate'}
_LIST_FIELDS = {'reports','sources','queries','observations','process_stages','critical_quality_attributes',
                'specifications','assays','acceptance_criteria','source_ids','effect_modifiers','ci',
                'payments','milestones','stress_assumptions','cost_items','outcomes','utilities',
                'parameter_distributions','structural_scenarios','outputs','required_evidence',
                'remaining_gaps','obligations','comparators'}
_DATE_FIELDS = {'searched_at','date','effective_date','review_date','event_date','search_date'}
_BIAS_DOMAINS = {
 'rob2': {'randomization','deviations_from_intended_interventions','missing_outcome_data',
          'outcome_measurement','selective_reporting'},
 'robinsi': {'confounding','selection_of_participants','classification_of_interventions',
             'deviations_from_intended_interventions','missing_data','measurement_of_outcomes',
             'selection_of_reported_result'},
}
_GRADE_DOMAINS = {'risk_of_bias','inconsistency','indirectness','imprecision','publication_bias'}

def requirements():
    """Return a versioned, editable-by-evidence requirement catalogue without scores."""
    criteria = []
    for key, label in zip(KEYS, LABELS):
        spec = _SPECS[key]
        inputs = deepcopy(spec['inputs'])
        for item in inputs:
            item['required_value_fields'] = list(_VALUE_FIELDS.get(item['id'], ()))
        criteria.append(dict(key=key, label=label, required_inputs=inputs,
                             target_sources=spec['sources'][:], prohibited_substitutions=spec['limits'][:],
                             acceptance=['Источник и точный локатор доступны для проверки.',
                                         'Продукт, роль, когорта, endpoint, единицы и дата согласованы.',
                                         'Факт, вычисление, экстраполяция и гипотеза явно разделены.',
                                         'Utility-шкала требует отдельного обоснования и проверки.']))
    return dict(schema=SCHEMA, criteria=criteria, criteria_total=len(criteria), scores_generated=False)

def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)

def _date(value):
    if not isinstance(value, str):
        return None
    try:
        if len(value) == 7:
            first = date.fromisoformat(value + '-01')
            return first.replace(day=monthrange(first.year, first.month)[1])
        return date.fromisoformat(value[:10])
    except ValueError:
        return None

def _has_value(claim):
    value = claim.get('value')
    if isinstance(value, dict):
        return bool(value)
    return value is not None and value != ''

def _has_precision(claim):
    value = claim.get('value') or {}
    if not isinstance(value, dict):
        return False
    ci = value.get('ci95') or value.get('ci') or [value.get('ci_low'), value.get('ci_high')]
    declared = (value.get('interval_valid') is True or 'ci95' in value or
                _finite(value.get('ci_level')) and 0 < value['ci_level'] < 1 or
                _finite(value.get('ci_pct')) and 0 < value['ci_pct'] < 100)
    return (declared and isinstance(ci, (list, tuple)) and len(ci) == 2 and
            all(_finite(v) for v in ci) and ci[0] <= ci[1])

def _has_counts(claim):
    value = claim.get('value') or {}
    if not isinstance(value, dict):
        return False
    numerator = value.get('affected', value.get('events'))
    denominator = value.get('at_risk', value.get('total', value.get('n')))
    return (type(numerator) is int and type(denominator) is int and
            denominator > 0 and 0 <= numerator <= denominator)

def _has_effect(claim):
    value = claim.get('value') or {}
    if not isinstance(value, dict):
        return False
    if claim.get('kind') == 'endpoint_proportion':
        return _has_counts(claim) or any(_finite(value.get(k)) for k in ('estimate', 'value', 'percent'))
    return any(_finite(value.get(k)) for k in ('estimate', 'value', 'numeric_value', 'median', 'percent'))

def _claim_eligible(claim, cutoff):
    if not isinstance(claim, dict) or claim.get('validated') is not True:
        return False
    if claim.get('status') != 'published_fact' or not isinstance(claim.get('id'), str) or not claim['id']:
        return False
    source = claim.get('source') or {}
    if not isinstance(source, dict) or not isinstance(source.get('url'), str):
        return False
    try:
        parsed = urlsplit(source['url'])
    except ValueError:
        return False
    when = _date(source.get('date')) or _date(source.get('version'))
    revision = _date(source.get('version'))
    if revision is not None and cutoff is not None and revision > cutoff:
        return False
    return (parsed.scheme == 'https' and bool(parsed.netloc) and parsed.username is None and
            bool(source.get('locator')) and when is not None and cutoff is not None and when <= cutoff and
            bool(claim.get('population')) and _has_value(claim))

def _meaningful(value):
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().casefold() not in {'unknown','n/a','tbd','?'}
    if isinstance(value, (list, dict)):
        return bool(value)
    return False

def _semantic_payload(claim, item):
    fields = _VALUE_FIELDS.get(item['id'], ())
    if not fields:
        return True
    value = claim.get('value')
    if not isinstance(value, dict):
        return False
    for field in fields:
        v = value.get(field)
        if field in _NUMERIC_FIELDS:
            if not _finite(v):
                return False
        elif field in _LIST_FIELDS:
            if not isinstance(v, list) or not v or any(x is None for x in v):
                return False
        elif field in _DATE_FIELDS:
            if _date(v) is None:
                return False
        elif not _meaningful(v):
            return False
    key = item['id']
    if key in ('bias_assessment', 'certainty'):
        domains = value.get('domains')
        if not isinstance(domains, dict):
            return False
        if key == 'bias_assessment':
            tool = ''.join(c for c in str(value.get('tool','')).casefold() if c.isalnum())
            required = _BIAS_DOMAINS.get(tool)
            if not required:
                return False
        else:
            if str(value.get('framework','')).upper() != 'GRADE':
                return False
            required = _GRADE_DOMAINS
        if not required <= domains.keys():
            return False
        for domain in required:
            assessment = domains[domain]
            if not isinstance(assessment, dict) or not all(_meaningful(assessment.get(k))
                    for k in ('judgement','rationale','source_locator')):
                return False
    if key in ('target_cohort','eligible_population','burden','unmet_need','access','net_price','adoption'):
        if str(value.get('territory','')).casefold() not in {'ru','rf','russia','россия','рф','российская федерация'}:
            return False
    if key == 'access':
        n, total = value['treated_numerator'], value['eligible_denominator']
        if type(n) is not int or type(total) is not int or not 0 <= n <= total or total <= 0:
            return False
    if key == 'capacity' and (value['capacity'] < 0 or not 0 <= value['yield'] <= 1):
        return False
    if key == 'relative_effect':
        ci = value['ci']
        if len(ci) != 2 or not all(_finite(v) for v in ci) or not ci[0] <= value['estimate'] <= ci[1] or not 0 < value['ci_level'] < 1:
            return False
    return True

def _matches(claim, item):
    if claim.get('kind') not in item['accepted_claim_kinds'] or not _semantic_payload(claim, item):
        return False
    key = item['id']
    if key in ('precision', 'toxicity_precision'):
        return _has_precision(claim)
    if key == 'toxicity_counts':
        return _has_counts(claim)
    if key == 'effect':
        return _has_effect(claim)
    if key == 'primary_sources':
        if claim['kind'] == 'study_report':
            value = claim.get('value') or {}
            return isinstance(value, dict) and all(_meaningful(value.get(k)) for k in
                                                    ('title','trial_id','report_type','results_summary'))
        return _has_effect(claim) or _has_counts(claim)
    if key == 'population_estimand':
        return bool(claim.get('study')) and bool(claim.get('population'))
    return True

def _calculation_precision(calculation, item, claims):
    """Credit precision as a derived result with exact input lineage, never a fact."""
    if item['id'] not in ('precision', 'toxicity_precision'):
        return False
    if calculation.get('operation') not in ('binary_single', 'binary_comparison', 'published_ratio'):
        return False
    if calculation.get('evidence_class') != 'reproducible_calculation':
        return False
    dependencies = [claims[i] for i in calculation.get('input_claim_ids', []) if i in claims]
    if not dependencies or any(c.get('kind') not in item['accepted_claim_kinds'] or
                               not isinstance(c.get('value'), dict) for c in dependencies):
        return False
    endpoints = {(c.get('study'), str(c.get('population')), c['value'].get('endpoint'),
                  c['value'].get('analysis_set'), c['value'].get('timeframe')) for c in dependencies}
    if len(endpoints) != 1 or not dependencies[0]['value'].get('endpoint'):
        return False
    if any(c.get('scope') not in ('candidate', 'regimen', 'comparator') for c in dependencies):
        return False
    result = calculation.get('result') or {}
    if result.get('status') != 'calculated':
        return False
    for estimate in (result.get('estimates') or {}).values():
        if not isinstance(estimate, dict) or estimate.get('status') == 'abstained':
            continue
        if estimate.get('interval_type') not in ('confidence_interval', 'reported_confidence_interval'):
            continue
        ci = estimate.get('ci')
        level = estimate.get('ci_level')
        if (isinstance(ci, (list, tuple)) and len(ci) == 2 and all(_finite(v) for v in ci)
                and ci[0] <= ci[1] and _finite(level) and 0 < level < 1):
            return True
    return False

def research_plan(card, contract):
    """Explain gaps and return reproducible evidence acquisition tasks.

    No network I/O; no mutation; no promotion of raw card flags or numeric MCDA
    scores. A source URL is a locator, not proof that its contents are authentic.
    The caller must validate the full input evidence chain before setting valid.
    """
    if not isinstance(card, dict) or not isinstance(contract, dict):
        raise ValueError('Нужны словари card и contract')
    asset = contract.get('asset') or card.get('key')
    cutoff = _date(contract.get('as_of'))
    admitted = (contract.get('schema') == 'clinical-intelligence/1' and
                (contract.get('evidence_validation') or {}).get('valid') is True and
                (not card.get('key') or asset == card['key']) and cutoff is not None)
    raw = contract.get('claims') or []
    ids = [c.get('id') for c in raw if isinstance(c, dict) and isinstance(c.get('id'), str)]
    duplicate_ids = {i for i, count in Counter(ids).items() if count > 1}
    claims = [c for c in raw if admitted and _claim_eligible(c, cutoff) and c['id'] not in duplicate_ids]
    claim_ids = {c['id'] for c in claims}
    claims_by_id = {c['id']: c for c in claims}
    calculations = [c for c in contract.get('calculations', [])
                    if isinstance(c, dict) and c.get('status') == 'calculated' and c.get('reproducible') is True
                    and c.get('input_claim_ids') and set(c['input_claim_ids']) <= claim_ids]
    groups, tasks = [], []
    for spec in requirements()['criteria']:
        inputs = []
        available = []
        for item in spec['required_inputs']:
            refs = sorted(c['id'] for c in claims if _matches(c, item))
            derived = [c for c in calculations if _calculation_precision(c, item, claims_by_id)]
            calculated_ids = sorted(str(c['id']) for c in derived if c.get('id'))
            input_refs = sorted({i for c in derived for i in c['input_claim_ids']})
            inputs.append(dict(id=item['id'], label=item['label'],
                               status='documented_input' if refs else 'calculated_input' if calculated_ids else 'missing',
                               claim_ids=refs, calculation_ids=calculated_ids,
                               calculation_input_claim_ids=input_refs, method=item['method']))
            available.extend(refs + input_refs)
            if refs or calculated_ids:
                continue
            identity = [SCHEMA, asset, spec['key'], item['id'], contract.get('as_of')]
            task_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:20]
            tasks.append(dict(id=task_id, criterion=spec['key'], missing_input=item['id'],
                              candidate=dict(id=asset, name=card.get('name')),
                              cohort=contract.get('population') or list(dict.fromkeys(str(c['population']) for c in claims)),
                              as_of=contract.get('as_of'), endpoint=item['label'],
                              method=item['method'], accepted_claim_kinds=item['accepted_claim_kinds'],
                              required_value_fields=item['required_value_fields'],
                              target_sources=spec['target_sources'],
                              public_query=item['public_query'], public_query_is_template=True,
                              query_requires_public_identity=True, automatically_execute=False,
                              acceptance=spec['acceptance'], lineage=dict(existing_claim_ids=sorted(set(available))),
                              next_condition='Новый валидированный документ закрывает этот вход; численный балл не присваивается.'))
        missing = [v['id'] for v in inputs if v['status'] == 'missing']
        groups.append(dict(key=spec['key'], label=spec['label'],
                           status='documented_inputs' if not missing else 'partial' if available else 'missing',
                           inputs=inputs, missing_inputs=missing, claim_ids=sorted(set(available)),
                           numeric_score=None, score_status='requires_separate_validated_utility_scale',
                           limitations=spec['prohibited_substitutions']))
    return dict(schema=SCHEMA, asset=asset, as_of=contract.get('as_of'), criteria=groups, tasks=tasks,
                criteria_total=len(groups), documented_inputs=sum(v['status']=='documented_inputs' for v in groups),
                partial_criteria=sum(v['status']=='partial' for v in groups),
                accepted_claim_ids=sorted(claim_ids), rejected_duplicate_ids=sorted(str(i) for i in duplicate_ids),
                reproducible_calculation_ids=sorted(str(c.get('id')) for c in calculations),
                evidence_contract_admitted=admitted, scores_generated=False, raw_card_claims_used=False,
                limitation='Полнота входов не равна клинической достоверности, utility или разрешению на инвестицию.')
