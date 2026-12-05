"""Additive commercial contract for decision_hub; existing clinical decisions persist."""
from copy import deepcopy
from datetime import date
from html import escape
import json
from pathlib import Path
import re

import commercial_intelligence as ci


def scope_for_card(card, as_of=None):
    # Direct template/recalculation endpoints use the same market gate as science.
    from science_runtime import market_scope
    market = market_scope(card)
    if not market['evaluation_allowed']:
        raise ValueError(market['reason'])
    research = card.get('research_scope') or {}
    query = research.get('query') or {}
    cutoff = as_of or (card.get('evidence') or {}).get('as_of') or (card.get('economics') or {}).get('as_of') or query.get('end')
    if not isinstance(cutoff, str):
        raise ValueError('У карточки нет даты среза для коммерческого контракта')
    date.fromisoformat(cutoff)
    indication = query.get('indication') or ' / '.join(card.get('conditions') or []) or 'Показание требует уточнения'
    focus = (card.get('evidence') or {}).get('focus') or (card.get('triage') or {}).get('study')
    cohort = {'focus': focus, 'conditions': card.get('conditions') or [],
              'query_indication': query.get('indication'), 'cohort_status': research.get('cohort_status') or {}}
    return {'candidate_id': str(card['key']), 'name': str(card['name']), 'indication': indication,
            'cohort_id': ci.canonical_hash(cohort)[:20], 'territory': 'RU', 'as_of': cutoff}


def template_for_card(card, *, as_of=None, route='license_import'):
    scope = scope_for_card(card, as_of)
    year = date.fromisoformat(scope['as_of']).year+1
    unit_mode = 'one_time_episode' if card.get('modality') == 'cell' else 'monthly_units'
    # This scaffold has no default population, price, dose, access, capacity or cost.
    case = {'schema': ci.SCHEMA, 'scope': scope, 'modality': card.get('modality', 'unknown'),
            'sku': {'id': None, 'form': None, 'strength': None, 'pack': None,
                    'unit_type': 'episode' if unit_mode == 'one_time_episode' else 'unit_unresolved'},
            'population_definition': {'status': 'unknown', 'text': 'Уточнить стадию, линию, биомаркер, диагностическую доступность и год; все случаи заболевания не являются целевой когортой.'},
            'model': {'start_month': f'{year}-01', 'horizon_months': 60, 'route': route, 'decision_metric': 'npv',
                      'route_selection': 'assessment_template_not_recommendation',
                      'population_basis': 'incident_eligible_patients', 'treatment_mode': unit_mode,
                      'persistence_basis': 'treatment_continuation', 'currency': 'RUB', 'price_basis': 'constant',
                      'tax_basis': 'pre_tax', 'funding_mode': 'budget_capped', 'include_backlog': False,
                      'sales_basis': 'consumption_equals_sales_scenario', 'seasonality': [1/12]*12,
                      'structure_assumptions': ['60 месяцев — редактируемый горизонт анализа, не прогноз.',
                                                'Равномерная сезонность, отсутствие начального запаса и переходящих курсов — только структура пустого шаблона.']},
            'inputs': {k: ci.unknown(unit) for k, unit in ci.INPUT_UNITS.items()},
            'persistence': ci.unknown('fraction', 'Нужна наблюдаемая длительность именно лечения или явный сценарий продолжения'),
            'sources': [], 'opening_cohorts': [], 'investment': [], 'competition_events': [],
            'channels': [{'id': 'unresolved_ru', 'label': 'Канал финансирования требует подтверждения',
                          'partition_definition': 'Непересекающаяся часть целевой когорты РФ; распределение ещё неизвестно',
                          'inputs': {k: ci.unknown(unit) for k, unit in ci.CHANNEL_UNITS.items()}}],
            'gates': {k: ci.unknown('boolean', ci.GATE_LABELS[k]) for k in ci.GATE_LABELS},
            'alternatives': [], 'competitors': [], 'information_requests': [], 'retained_context': []}
    for existing in (card.get('economics') or {}).get('indication_cases', []):
        if existing.get('jurisdiction') != 'RU' or existing.get('as_of') != scope['as_of']:
            continue
        for option in existing.get('ru_alternatives', []):
            case['alternatives'].append(dict(option, status='retained_documented_option', access_status='unknown', funding_status='unknown'))
        case['retained_context'].append({'cohort': existing.get('cohort'), 'trial_id': existing.get('trial_id'),
                                         'product': existing.get('product'), 'sources': existing.get('sources', []),
                                         'used_in_calculation': False})
    existing_competition = ((card.get('industry') or {}).get('competition') or {})
    if existing_competition:
        case['competitors'].append({'status': 'context_only', 'record': deepcopy(existing_competition), 'used_in_calculation': False})
    for topic, owner, text in [
        ('population', 'medical_market_access', 'Число новых и уже подходящих пациентов, последовательные знаменатели по стадии/линии/биомаркеру.'),
        ('price', 'commercial_finance', 'Чистая цена после НДС, скидок, ретро-бонусов и канала; не переносить потолок ЖНВЛП.'),
        ('funding', 'market_access', 'Категория получателей, регион, источник оплаты, лимит и реально оплаченные объёмы.'),
        ('rights', 'patent_counsel', 'Проверка RU/EA семейства, действующих пунктов формулы и территории предлагаемой лицензии.'),
        ('production', 'industrial_team', 'Продуктовая GMP, технология, выход, свободная мощность, АФС, CAPEX и COGS.'),
        ('benefit_risk', 'clinical_reviewer', 'Клинически значимая польза и приемлемость риска именно когорты.')]:
        case['information_requests'].append({'topic': topic, 'owner': owner, 'request': text,
                                              'acquisition_cost_rub': None, 'expected_information_value_rub': None,
                                              'reason': 'Нужна оценка трудозатрат/коммерческое предложение; стоимость информации не выдумана.'})
    return case


def input_filename(scope):
    for key in ('candidate_id', 'cohort_id'):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', scope[key]):
            raise ValueError('Небезопасный идентификатор коммерческого входа')
    return f'{scope["candidate_id"]}_{scope["cohort_id"]}_{scope["as_of"]}.json'


def load_case(card, data_root=None, *, as_of=None):
    template = template_for_card(card, as_of=as_of)
    if data_root is None:
        import store
        data_root = store.DATA
    directory = Path(data_root) / 'commercial-inputs'
    path = directory / input_filename(template['scope'])
    if not path.exists():
        return template, 'empty_scaffold'
    if path.is_symlink() or path.resolve().parent != directory.resolve():
        raise ValueError('Коммерческий вход должен быть обычным файлом собственного RADAR_DATA')
    return json.loads(path.read_text(encoding='utf-8')), 'explicit_local_input'


def _bound(case, card, as_of=None):
    expected = scope_for_card(card, as_of)
    if any(case.get('scope', {}).get(k) != expected[k] for k in ('candidate_id', 'cohort_id', 'territory', 'as_of', 'name', 'indication')):
        raise ValueError('Коммерческая модель относится к другой карточке, когорте или дате')


def apply_to_policy(policy, report):
    """Monetary decision overlay never fills arbitrary MCDA scales or grants launch."""
    result = deepcopy(policy)
    selected = report['route_screen']['route']
    code = report['recommendation']['action_code']
    restrictive = code != 'consider_route_under_assumptions'
    clinical_hold = code in ('clinical_scope_hold', 'clinical_hold')
    result['commercial_decision'] = {'case_hash': report['case_hash'], 'schema': report['schema'], 'route': selected,
                                     'npv_rub': report['finance']['npv_rub'], 'decision_metric': report['finance']['decision_metric'],
                                     'decision_value_rub': report['finance']['decision_value_rub'], 'action_code': code,
                                     'text': report['recommendation']['text'], 'implementation_allowed': False}
    for row in result.get('scenarios', []):
        if clinical_hold:
            row['robust'] = False
            if row.get('admission'):
                row['admission']['ready_for_review'] = False
        if row.get('id') == selected:
            row['commercial_admission'] = deepcopy(report['route_screen'])
            if restrictive and row.get('admission'):
                row['admission']['ready_for_review'] = False
    if restrictive:
        if result.get('leader') == selected:
            result['leader'] = None
            result.setdefault('disagreement', {})['robust'] = False
        result['eligible_routes'] = [r for r in result.get('eligible_routes', []) if r != selected]
    if clinical_hold:
        result['leader'] = None
        result['eligible_routes'] = []
        result.setdefault('disagreement', {})['robust'] = False
    if restrictive and (clinical_hold or not result.get('leader')):
        # A saved positive strategy sentence must not survive its blocked leader.
        # Keep its provenance once, including when a card is attached repeatedly.
        if result.get('text') != report['recommendation']['text']:
            if result.get('text'):
                result.setdefault('prior_text', result['text'])
            result['text'] = report['recommendation']['text']
    result.setdefault('implementation', {})['allowed'] = False
    return result


def apply_snapshot_policy(policy, card):
    """Reapply saved constraints to an MCDA or monetary scenario preview.

    Archived cards must be integrity-checked by the caller. This function copies
    the policy and consumes the saved decision snapshot; it never reruns science,
    loads a commercial case or promotes evidence.
    """
    report = card.get('commercial')
    result = apply_to_policy(policy, report) if report else deepcopy(policy)
    if 'unified_decision' in card:
        from unified_decision import _apply_policy, VERSION
        snapshot = card['unified_decision']
        if not isinstance(snapshot, dict) or snapshot.get('schema') != VERSION:
            raise ValueError('Неизвестный сохранённый контракт единого решения')
        view = {'policy': result, 'triage': {}}
        _apply_policy(view, snapshot)
        result = view['policy']
        recommendation = snapshot.get('recommendation') or {}
        code = recommendation.get('action_code')
        global_hold = code in {'resolve_clinical_blocker', 'repair_evidence_contract', 'resolve_product_identity'}
        global_hold |= code == 'collect_decision_inputs' and (snapshot.get('market_scope') or {}).get('evaluation_allowed') is False
        # A commercial veto may already have removed the leader. Preserve the
        # leading source-snapshot restriction even in that order of overlays.
        if global_hold and not result.get('leader') and recommendation.get('text'):
            if result.get('text') and result['text'] != recommendation['text']:
                result.setdefault('prior_text', result['text'])
            result['text'] = recommendation['text']
    return result


def attach(card, case=None, *, data_root=None, as_of=None):
    out = deepcopy(card)
    origin = 'supplied_case'
    if case is None:
        case, origin = load_case(card, data_root, as_of=as_of)
    _bound(case, card, as_of)
    report = ci.evaluate_case(case)
    report['origin'] = origin
    report['retained_context'] = deepcopy(case.get('retained_context', []))
    from commercial_context import for_card
    report['public_context'] = for_card(card, report['scope']['as_of'])
    triage = out.get('triage') or {}
    context = out.get('context') or {}
    clinical_hold = bool(context.get('stopped') or context.get('comparator') or triage.get('bucket') in ('hold', 'resolve', 'combo')
                         or triage.get('action_code') == 'verify_protocol_status')
    if clinical_hold:
        report['economic_only_recommendation'] = deepcopy(report['recommendation'])
        report['recommendation'] = {'action_code': 'clinical_scope_hold', 'implementation_allowed': False,
                                    'text': 'Сначала закрыть клиническое ограничение или привязку к продукту: '+str(triage.get('why') or 'см. клинический раздел'),
                                    'change_if': triage.get('change_if') or 'Нужно датированное подтверждение для той же когорты и роли продукта.'}
    out['commercial'] = report
    from lab_capabilities import attach as attach_lab
    out['lab_runtime'] = attach_lab(out, case, report)
    out['policy'] = apply_to_policy(out.get('policy') or {}, report)
    out.setdefault('triage', {})['commercial_next_step'] = report['recommendation']['text']
    return out


def recalculate(card, case, changes=None, *, as_of=None):
    """Compute a monetary preview under the saved source dossier's constraints."""
    _bound(case, card, as_of)
    if changes is not None and not isinstance(changes, dict):
        raise ValueError('changes должен быть отображением пути параметра в новое значение')
    revised = deepcopy(case)
    for path, value in (changes or {}).items():
        revised = ci.set_parameter(revised, path, value)
    before = attach(card, case, as_of=as_of)
    after = attach(card, revised, as_of=as_of)
    comparison = ci.compare_cases(case, revised)
    comparison['before_recommendation'] = before['commercial']['recommendation']
    comparison['after_recommendation'] = after['commercial']['recommendation']
    comparison['route_changed'] = comparison['before_recommendation']['action_code'] != comparison['after_recommendation']['action_code']
    comparison.pop('before')
    comparison.pop('after')
    after['policy'] = apply_snapshot_policy(after['policy'], after)
    return {'commercial': after['commercial'], 'lab_runtime': after['lab_runtime'],
            'policy': after['policy'], 'triage': after['triage'],
            'comparison': comparison, 'persisted': False, 'case': revised}


def summary(report):
    if not report:
        return None
    return {'status': report['status'], 'forecast_status': report['forecast_status'], 'case_hash': report['case_hash'],
            'action_code': report['recommendation']['action_code'], 'next_step': report['recommendation']['text'],
            'npv_rub': report['finance']['npv_rub'], 'revenue_rub': report['finance']['revenue_rub'],
            'missing_flow': len(report['population']['missing']), 'missing_finance': len(report['finance']['missing'])}


def render_html(report):
    if not report:
        return ''
    def e(v):
        return escape(str(v if v is not None else 'неизвестно'))
    def n(v):
        return 'неизвестно' if v is None else format(v, ',.2f').replace(',', ' ')
    finance = report['finance']
    out = ['<section class="commercial-dossier"><h3>Коммерческое досье РФ</h3>',
           '<p><b>'+e(report['recommendation']['text'])+'</b></p>',
           '<p>Статус: '+e(report['status'])+'. Прогноз продаж не валидирован. Разрешение на реализацию не выдаётся.</p>',
           '<p>Маршрут: '+e(report['route_screen']['route'])+' · Когорта: '+e(report['scope']['indication'])+'</p>',
           '<p>NPV: '+n(finance['npv_rub'])+' ₽. Условная rNPV: '+n(finance['rnpv'].get('rnpv_rub'))+' ₽. Возврат вложений в пределах горизонта: '+e(finance['payback']['sustained_month'])+' мес.</p>',
           '<table><tr><th>Год</th><th>Начали лечение</th><th>Единицы</th><th>Выручка, ₽</th><th>Денежный поток, ₽</th></tr>']
    for r in report['annual']:
        out.append('<tr><td>'+e(r['year'])+'</td>'+''.join('<td>'+n(r[k])+'</td>' for k in ('starts', 'delivered_units', 'revenue_rub', 'cashflow_rub'))+'</tr>')
    out.append('</table><details><summary>Помесячная модель</summary><table><tr><th>Месяц</th><th>Новые</th><th>Продолжают</th><th>Единицы</th><th>Выручка</th><th>Денежный поток</th></tr>')
    for r in report['monthly']:
        out.append('<tr><td>'+e(r['calendar_month'])+'</td>'+''.join('<td>'+n(r[k])+'</td>' for k in ('starts', 'continuing', 'delivered_units', 'revenue_rub', 'cashflow_rub'))+'</tr>')
    out.append('</table></details>')
    for context in report.get('public_context', []):
        out.append('<h4>Датированные документы и физический расчёт</h4><p>'+e(context['note'])+'</p>')
        for row in context['physical_calculations']:
            calc = row['calculation']
            out.append('<p>'+e(row['id'])+': '+e(calc['packs'])+' упаковок/флаконов за '+e(calc['duration_days'])+' дней; денежная стоимость неизвестна.</p>')
        for conflict in context['case'].get('source_scope_conflicts', [])+context['case'].get('eligibility_conflicts', []):
            out.append('<p>Требуется разрешить расхождение источника: '+e(conflict['id'])+'. Отсутствие показания в одном документе не считается его отзывом.</p>')
        for source in context['sources']:
            out.append('<p><a rel="noreferrer" href="'+e(source['url'])+'">'+e(source['title'])+'</a> · '+e(source.get('locator'))+'</p>')
    out.append('<details><summary>Обязательные условия и происхождение входов</summary>')
    for k, v in report['route_screen']['gates'].items():
        out.append('<p>'+e(v['label'])+': '+e(v['value'])+' · '+e(v['status'])+'</p>')
    for path, v in report['inputs'].items():
        out.append('<p>'+e(path)+' = '+e(v['value'])+' '+e(v['unit'])+' · '+e(v['status'])+' · '+e(v['reason'])+'</p>')
    out.append('</details><details><summary>Ограничения и источники</summary>')
    for limit in report['limitations']:
        out.append('<p>'+e(limit)+'</p>')
    for s in report['sources']:
        href = s.get('url', '')
        label = e(s.get('title') or s['id'])+' · '+e(s.get('locator'))
        out.append('<p>'+('<a rel="noreferrer" href="'+e(href)+'">'+label+'</a>' if href.startswith('https://') else label)+'</p>')
    return ''.join(out)+'</details><small>Хеш входов: '+e(report['case_hash'])+'</small></section>'
