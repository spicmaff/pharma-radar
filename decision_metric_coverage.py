"""Read-only explanation of dossier facts, dated bibliography and MCDA inputs."""
import re
from urllib.parse import urlsplit

from clinical_arm_scope import RATIO_MEASURES, label, numeric_value
from decision_policy_v2 import KEYS, LABELS
from decision_industry import documented_actions
from dossier_evidence import SCHEMA, dated
from quality_check import digest


VERSION = 'decision-metric-coverage/1'
SUMMARY_FIELDS = ('schema', 'focus', 'criteria_total', 'scored_count', 'legacy_score_count',
                  'documented_criteria', 'candidate_contrasts', 'candidate_safety_groups',
                  'regimen_contrasts', 'regimen_safety_groups', 'focus_papers', 'papers_total',
                  'registry_contrasts', 'registry_safety_groups', 'scope_available')
REQUIREMENT = {
    'clinical': 'Для балла нужны направление эффекта, клинически значимая граница и шкала для той же популяции.',
    'safety': 'Для балла нужны сравнимые группы, срок наблюдения и шкала приемлемого риска.',
    'literature': 'Для балла нужны оценка качества исследований, независимости выборок и заранее заданная шкала.',
    'need': 'Нужны данные о неудовлетворённой потребности для этой линии, подгруппы и территории и соответствующая шкала.',
    'market': 'Нужны численность подходящей когорты РФ, доступ к терапии и шкала размера рынка.',
    'rights': 'Нужны проверенные права для РФ, формы и показания и критерии оценки их доступности.',
    'production': 'Нужны документы о технологии, площадке, мощности для этой формы и шкала готовности.',
    'competition': 'Нужны сопоставимые альтернативы для данной линии в РФ и шкала конкурентной позиции.',
    'funding': 'Нужны утверждённые суммы, период, источник финансирования и критерии достаточности.',
    'economics': 'Нужны документированные цена, объём, затраты для этой когорты и шкала экономической привлекательности.',
    'regulatory': 'Нужны подтверждения пути регистрации в целевой юрисдикции для этой популяции и формы и шкала оценки.',
    'novelty': 'Нужны датированные аналоги и различение нового вещества и нового показания, затем шкала новизны.',
}


def summary(coverage):
    return {k: coverage[k] for k in SUMMARY_FIELDS}


def _links(rows):
    return list(dict.fromkeys(r['url'] for r in rows if isinstance(r, dict) and
                              isinstance(r.get('url'), str) and r['url'].startswith('https://')))


def study_observations(card, evidence, focus, study, claims=None):
    """Keep only claim versions with their original payload, population, dates and result-table address."""
    result = []
    population = study.get('conditions') or []
    if (not focus or not population or not evidence or evidence.get('schema') != SCHEMA
            or evidence.get('asset') != card.get('key') or study.get('nct') != focus):
        return result
    expected_url = 'https://clinicaltrials.gov/study/' + focus + '?tab=results'
    seen = set()
    for claim in evidence.get('claims', []) if claims is None else claims:
        kind = claim.get('kind')
        ref = claim.get('source') or {}
        locator = ref.get('locator')
        if (claim.get('study') != focus or not claim.get('id') or claim['id'] in seen or
                claim['id'] != digest([card['key'], {k:v for k,v in claim.items() if k != 'id'}]) or
                not locator or not dated(ref.get('date'), evidence['as_of'])):
            continue
        seen.add(claim['id'])
        if kind == 'ru_alternative' and claim.get('scope') == 'indication' and claim.get('status') == 'documented_option':
            if claim.get('population') and all(s.get('locator') and s.get('url','').startswith('https://') and
                    dated(s.get('public_by', s.get('date')), evidence['as_of']) for s in claim.get('sources', [])) and claim.get('sources'):
                result.append({k:claim[k] for k in ('id','kind','scope','population','value','source')})
            continue
        if (claim.get('status') != 'observed' or claim.get('population') != population or
                ref.get('url') != expected_url or not dated(ref.get('version'), evidence['as_of']) or
                not ref.get('normalized_sha256') or not locator.startswith('resultsSection.')):
            continue
        value = claim.get('value') or {}
        if kind == 'contrast':
            estimate, lo, hi, pct = [numeric_value(value.get(k)) for k in ('estimate','ci_low','ci_high','ci_pct')]
            measure = label(value.get('measure'))
            if (value.get('interval_valid') is not True or not value.get('endpoint') or not measure or
                    None in (estimate, lo, hi, pct) or not (lo < hi and lo <= estimate <= hi and 0 < pct < 100) or
                    measure in RATIO_MEASURES and lo <= 0):
                continue
            observed = dict(endpoint=value['endpoint'], timeframe=value.get('timeframe'), measure=value['measure'],
                            endpoint_unit=value.get('unit'), estimate=estimate, ci_low=lo, ci_high=hi, ci_pct=pct,
                            ratio_unit='1' if measure in RATIO_MEASURES else None,
                            candidate_arm=value.get('candidate_arm'), other_arm=value.get('other_arm'))
        elif kind == 'safety_counts':
            num, den = value.get('affected'), value.get('at_risk')
            if type(num) is not int or type(den) is not int or not (0 <= num <= den and den > 0) or value.get('unit') != 'participants':
                continue
            observed = dict(affected=num, at_risk=den, unit='participants', timeframe=value.get('timeframe'),
                            arm=value.get('arm'), percent=100*num/den)
        else:
            continue
        result.append(dict(id=claim['id'], kind=kind, scope=claim['scope'], study=focus,
                           population=population, source=ref, value=observed))
    return result


def _focus_papers(papers, focus, cutoff):
    result = {}
    for p in papers:
        if not focus or focus not in (p.get('matched_ncts') or []) or not dated(p.get('date'), cutoff):
            continue
        if p.get('indexed') and not dated(p['indexed'], cutoff):
            continue
        pmid = str(p.get('pmid') or '')
        if not re.fullmatch(r'[1-9]\d{0,8}', pmid):
            continue
        url = p.get('url') or ''
        try:
            loc = urlsplit(url)
        except ValueError:
            continue
        recognized = ((loc.netloc == 'pubmed.ncbi.nlm.nih.gov' and loc.path.strip('/') == pmid)
                      or (loc.netloc == 'europepmc.org' and loc.path.strip('/').casefold() == 'article/med/'+pmid))
        if loc.scheme == 'https' and recognized:
            result[pmid] = url
    return list(result.values())


def describe(card):
    evidence = card.get('evidence') or {}
    if evidence.get('schema') != SCHEMA:
        evidence = {}
    focus = (card.get('triage') or {}).get('study') or None
    study = next((s for s in card.get('clinical', []) if focus and s.get('nct') == focus), {})
    observations = study_observations(card, evidence, focus, study) if focus == evidence.get('focus') else []
    source_ids = {(kind, scope): [c['id'] for c in observations if c['kind'] == kind and c['scope'] == scope]
                  for kind, scope in {('contrast','candidate'), ('contrast','regimen'), ('safety_counts','candidate'),
                                      ('safety_counts','regimen'), ('ru_alternative','indication')}}
    contrasts = source_ids['contrast','candidate']
    safety = source_ids['safety_counts','candidate']
    regimens = source_ids['contrast','regimen']
    regimen_safety = source_ids['safety_counts','regimen']
    alternatives = source_ids['ru_alternative','indication']
    publication = card.get('papers') or {}
    papers = publication.get('papers') or []
    cutoff = evidence.get('as_of') or publication.get('cutoff')
    linked = _focus_papers(papers, focus, cutoff)
    registry = study.get('registry_observations') or {}
    registry_available = registry.get('scope') == 'registry_group' and registry.get('status') != 'projection_required'
    economy = card.get('economics') or {}
    industry = card.get('industry') or {}
    values = card.get('metrics') or {}
    rows = {k:dict(key=k, label=LABELS[k], state='missing', score=None, reason=REQUIREMENT[k], source_ids=[])
            for k in KEYS}

    def set_row(key, state, detail, refs):
        rows[key].update(state=state, reason=detail+' '+REQUIREMENT[key], source_ids=list(dict.fromkeys(refs)))

    if contrasts:
        set_row('clinical','documented',f'Для препарата в {focus} есть сравнительные оценки с интервалом — {len(contrasts)}.',contrasts)
    elif study:
        set_row('clinical','context','Протокол найден. Подходящий контраст препарата с интервалом не подтверждён.',
                regimens or _links(study.get('sources', [])))
    if safety:
        set_row('safety','documented',f'В {focus} указан числитель и знаменатель серьёзных нежелательных явлений для групп препарата — {len(safety)}.',safety)
    elif regimen_safety or (registry_available and registry.get('safety_groups')):
        set_row('safety','context','Есть таблица безопасности группы или схемы. Привязка числа событий к отдельному препарату не подтверждена.',regimen_safety)
    if linked:
        set_row('literature','documented',f'Публикаций с номером {focus} и проверяемой датой — {len(linked)} из {len(papers)}.',linked)
    elif papers:
        set_row('literature','context',f'В библиографии {len(papers)} записей. Датированная публикация с номером опорного исследования не подтверждена.',_links(papers))
    if economy.get('context'):
        set_row('need','context','Есть общая статистика заболеваемости. Потребность в конкретной линии терапии неизвестна.',_links(economy['context']))
        set_row('market','context','Эпидемиологическая статистика относится к более широкой популяции.',_links(economy['context']))
    if alternatives:
        set_row('competition','documented','Найдена российская альтернатива с указанными популяцией, условиями применения и источником.',alternatives)
    sections = (('rights','us_patent_count','В досье есть сведения патентного реестра США.'),
                ('production','forms','В досье указаны формы выпуска по заявкам FDA.'),
                ('competition','peer_count','В протоколах перечислены возможные препараты сравнения.'),
                ('regulatory','fda_matches','Обнаружена связь названия с заявкой в США. Совпадение одобренной популяции требует отдельной сверки.'))
    for key, field, detail in sections:
        block = industry.get(key) or {}
        if rows[key]['state'] == 'missing' and (block.get('metrics') or {}).get(field):
            set_row(key,'context',detail,_links(block.get('sources', [])))
    actions = documented_actions(card.get('name'), cutoff)
    if actions:
        dated_regimens = ', '.join(a['date']+' ('+' + '.join(a['regimen'])+')' for a in actions)
        detail = 'FDA зарегистрировало схемы в США — '+dated_regimens+'. '+actions[-1]['population']
        set_row('regulatory','context',detail,_links(a['source'] for a in actions))
    if economy.get('status') == 'illustrative':
        set_row('economics','context','В досье рассчитан иллюстративный сценарий с допущениями.',[])
    # Older releases stored proxy scores without a dated value-function contract. Preserve their provenance.
    for key, row in rows.items():
        score = values.get(key)
        if type(score) in (float, int) and 0 <= score <= 100:
            row.update(score=score, state='legacy_score', reason='Сохранён балл прежнего расчёта без документированной шкалы. '+row['reason'])
    count = sum(row['score'] is not None for row in rows.values())
    documented = sum(bool(refs) for refs in (contrasts, safety, linked, alternatives))
    return dict(schema=VERSION, focus=focus, criteria_total=len(KEYS), scored_count=count,
                legacy_score_count=count, documented_criteria=documented, candidate_contrasts=len(contrasts),
                candidate_safety_groups=len(safety), regimen_contrasts=len(regimens),
                regimen_safety_groups=len(regimen_safety), focus_papers=len(linked), papers_total=len(papers),
                registry_contrasts=len(registry.get('contrasts', [])) if registry_available else None,
                registry_safety_groups=len(registry.get('safety_groups', [])) if registry_available else None,
                scope_available=bool(focus and study and evidence and evidence.get('focus') == focus),
                observations=observations, regulatory_actions=actions, criteria=list(rows.values()))
