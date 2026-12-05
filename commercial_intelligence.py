"""Auditable RU commercial scenarios. Pure stdlib, no I/O, no inferred market inputs.

Patients are expected counts, units are pack equivalents or treatment episodes.
Every quantity is a typed datum; assumptions never become verified forecasts.
"""
from __future__ import annotations

import calendar
from copy import deepcopy
from datetime import date
import hashlib
import itertools
import json
import math

SCHEMA = 'commercial-case/1'
RESULT_SCHEMA = 'commercial-dossier/1'
METHOD = 'commercial-monthly-cohorts/1'
STATES = {'observed', 'assumption', 'unknown', 'disputed'}
ROUTES = {
    'license_import': ('clinical_benefit_risk', 'license_ru', 'regulatory_path_ru'),
    'license_local_manufacture': ('clinical_benefit_risk', 'license_ru', 'regulatory_path_ru', 'site_qualified', 'technology_transfer'),
    'own_development': ('clinical_benefit_risk', 'fto_ru', 'regulatory_path_ru', 'site_qualified'),
    'co_development': ('clinical_benefit_risk', 'fto_ru', 'regulatory_path_ru', 'site_qualified', 'partner_available'),
    'contract_manufacture': ('manufacturing_rights_ru', 'regulatory_path_ru', 'site_qualified', 'contract_secured'),
}
GATE_LABELS = {
    'clinical_benefit_risk': 'Польза и риск для выбранной когорты',
    'license_ru': 'Право лицензировать продукт и показание в РФ',
    'fto_ru': 'Свобода действий в РФ по форме, применению и технологии',
    'manufacturing_rights_ru': 'Право производить продукт для территории договора',
    'regulatory_path_ru': 'Российский регуляторный путь',
    'site_qualified': 'Квалификация конкретной площадки и формы',
    'technology_transfer': 'Доступность технологии и передачи',
    'partner_available': 'Подтверждённое участие партнёра',
    'contract_secured': 'Контракт и экономика услуг производителя',
}
INPUT_UNITS = {
    'eligible_new_per_year': 'patients/year', 'annual_patient_growth': 'fraction/year',
    'eligible_backlog': 'patients', 'backlog_monthly_hazard': 'fraction/month',
    'unmet_need_fraction': 'fraction', 'units_per_patient_month': 'units/patient_month',
    'dose_units_per_day': 'dose_units/day', 'dose_units_per_pack': 'dose_units/pack',
    'units_per_episode': 'units/episode', 'net_price_rub': 'RUB/unit',
    'payer_price_rub': 'RUB/unit', 'variable_cost_rub': 'RUB/unit',
    'annual_net_price_growth': 'fraction/year', 'annual_variable_cost_growth': 'fraction/year',
    'fixed_cost_monthly_rub': 'RUB/month', 'development_cost_monthly_rub': 'RUB/month',
    'upfront_rub': 'RUB', 'royalty_fraction': 'fraction', 'corporate_tax_rate': 'fraction',
    'annual_discount_rate': 'fraction/year', 'receivable_delay_months': 'months',
    'start_capacity_monthly': 'patients/month', 'unit_capacity_monthly': 'units/month',
    'launch_month': 'month_index', 'patent_entry_month': 'month_index',
    'regulatory_ready_month': 'month_index', 'production_ready_month': 'month_index',
    'fixed_cost_start_month': 'month_index',
}
CHANNEL_UNITS = {
    'population_fraction': 'fraction', 'access_fraction': 'fraction',
    'funding_fraction': 'fraction', 'share_initial': 'fraction', 'share_peak': 'fraction',
    'ramp_months': 'months', 'reimbursement_ready_month': 'month_index',
    'payer_price_rub': 'RUB/unit', 'monthly_budget_rub': 'RUB/month',
}
PRODUCTION_REQUIREMENTS = {
    'molecule': ['Права на технологию и АФС', 'GMP именно для формы', 'Валидация процесса и аналитики', 'Доступная мощность, выход и себестоимость'],
    'antibody': ['Клеточная линия и права', 'Upstream/downstream и аналитическая сопоставимость', 'Стерильный розлив и GMP', 'Холодовая цепь и выпуск серии'],
    'adc': ['Антитело, линкер и payload', 'Высокоактивные вещества и контейнмент', 'Контролируемая конъюгация и DAR', 'Стерильный розлив и комплексная аналитика'],
    'cell': ['Исходный клеточный материал и цепочка идентичности', 'Вектор, закрытый процесс и биобезопасность', 'Выпуск каждой серии и жизнеспособность', 'Лечебные центры, логистика и финансируемые слоты'],
    'unknown': ['Класс продукта и форма', 'Подтверждённая площадка и маршрут производства'],
}


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _number(value, label, low=0, high=1e15, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}: ожидается конечное число {low}..{high}')
    if integer and type(value) is not int:
        raise ValueError(label + ': ожидается целое число')
    return value


def _day(value, label):
    if not isinstance(value, str):
        raise ValueError(label + ': нужна ISO-дата')
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(label + ': нужна ISO-дата') from exc


def unknown(unit, reason='Вход не подтверждён'):
    return {'value': None, 'unit': unit, 'status': 'unknown', 'reason': reason, 'source_ids': []}


def assumption(value, unit, reason, owner='scenario_author'):
    return {'value': value, 'unit': unit, 'status': 'assumption', 'reason': reason, 'owner': owner, 'source_ids': []}


class Resolver:
    """All values used in calculations pass the same date/scope/unit admission."""
    def __init__(self, case):
        self.scope = case['scope']
        self.sku = case.get('sku') or {}
        self.cutoff = _day(self.scope['as_of'], 'as_of')
        self.sources = {}
        self.records = {}
        for source in case.get('sources', []):
            if not isinstance(source, dict) or not isinstance(source.get('id'), str) or not source['id']:
                raise ValueError('Источник должен иметь id')
            if source['id'] in self.sources:
                raise ValueError('Повтор id источника: ' + source['id'])
            self.sources[source['id']] = source

    def get(self, datum, unit, path, *, kind='number', low=0, high=1e15, integer=False):
        datum = unknown(unit) if datum is None else datum
        if not isinstance(datum, dict) or datum.get('status') not in STATES or datum.get('unit') != unit:
            raise ValueError(path + ': неверный статус или единица, нужна ' + unit)
        value, state = datum.get('value'), datum['status']
        reason = datum.get('reason') or ''
        refs = datum.get('source_ids', [])
        if not isinstance(refs, list) or not all(isinstance(s, str) for s in refs):
            raise ValueError(path + ': source_ids должны быть списком идентификаторов')
        if state in ('unknown', 'disputed'):
            value = None
        elif state == 'assumption':
            if not datum.get('owner') or not reason:
                raise ValueError(path + ': у допущения нужны владелец и основание')
        else:
            if not refs or any(s not in self.sources for s in refs):
                raise ValueError(path + ': наблюдение без проверяемой ссылки')
            bound = datum.get('scope') or {}
            if any(bound.get(k) != self.scope[k] for k in ('candidate_id', 'cohort_id', 'territory')):
                state, value, reason = 'unknown', None, 'Не совпадает препарат, когорта или территория'
            sku_fields = {'net_price_rub', 'payer_price_rub', 'variable_cost_rub', 'units_per_patient_month',
                          'dose_units_per_day', 'dose_units_per_pack', 'units_per_episode', 'unit_capacity_monthly'}
            if path.rsplit('.', 1)[-1] in sku_fields:
                specified = all(isinstance(self.sku.get(k), str) and self.sku[k].strip() for k in ('id', 'form', 'strength', 'pack', 'unit_type'))
                if not specified or bound.get('sku_id') != self.sku['id']:
                    state, value, reason = 'unknown', None, 'Не подтверждена привязка цены/расхода к точной форме, дозировке и упаковке (SKU)'
            for sid in refs:
                source = self.sources[sid]
                if not source.get('locator') or not str(source.get('url', '')).startswith(('https://', 'local:')):
                    raise ValueError(path + ': нужен документ и точный locator')
                if not source.get('sha256') or len(source['sha256']) != 64 or any(c not in '0123456789abcdef' for c in source['sha256']):
                    raise ValueError(path + ': нужен SHA-256 исходного документа/снимка')
                doc = _day(source.get('document_date'), 'document_date')
                public = _day(source.get('available_by'), 'available_by')
                retrieved = _day(source.get('retrieved_at'), 'retrieved_at')
                if public < doc or retrieved < public:
                    raise ValueError(path + ': противоречивые даты источника')
                if max(doc, public) > self.cutoff:
                    state, value, reason = 'unknown', None, 'Источник опубликован после даты решения'
            if datum.get('valid_from') and _day(datum['valid_from'], 'valid_from') > self.cutoff:
                state, value, reason = 'unknown', None, 'Факт ещё не действовал на дату решения'
            if datum.get('valid_to') and _day(datum['valid_to'], 'valid_to') < self.cutoff:
                state, value, reason = 'unknown', None, 'Истёк период действия факта'
        if value is None and state in ('observed', 'assumption'):
            raise ValueError(path + ': отсутствие значения должно иметь статус unknown/disputed')
        if value is not None:
            if kind == 'boolean':
                if type(value) is not bool:
                    raise ValueError(path + ': ожидается boolean')
            elif kind == 'persistence':
                if not isinstance(value, list) or not 1 <= len(value) <= 600:
                    raise ValueError(path + ': нужен ряд 1..600 месяцев')
                for v in value:
                    _number(v, path, 0, 1)
                if value[0] != 1 or any(b > a for a, b in zip(value, value[1:])):
                    raise ValueError(path + ': продолжение терапии начинается с 1 и не возрастает')
            else:
                _number(value, path, low, high, integer)
        if datum.get('bounds') is not None:
            bounds = datum['bounds']
            if not isinstance(bounds, list) or len(bounds) != 2 or kind != 'number':
                raise ValueError(path + ': bounds должны быть двумя числами')
            for x in bounds:
                _number(x, path, low, high, integer)
            if bounds[0] > bounds[1] or value is not None and not bounds[0] <= value <= bounds[1]:
                raise ValueError(path + ': неверный порядок границ')
        self.records[path] = {'value': value, 'unit': unit, 'status': state, 'reason': reason,
                              'source_ids': refs, 'bounds': datum.get('bounds')}
        return value


def _limits(unit, key):
    if unit == 'fraction':
        return {'high': 1}
    if unit == 'fraction/month':
        return {'high': 1}
    if unit == 'fraction/year':
        return {'low': -.99 if 'growth' in key else 0, 'high': 10}
    if unit in ('month_index', 'months'):
        return {'low': 1 if unit == 'month_index' or key == 'ramp_months' else 0, 'high': 1200, 'integer': True}
    return {}


def _month(start, t):
    index = start.year * 12 + start.month - 1 + t - 1
    return index // 12, index % 12 + 1


def _sum(values):
    values = list(values)
    return None if any(v is None for v in values) else math.fsum(values)


def _mul(*values):
    return None if any(v is None for v in values) else math.prod(values)


def population_funnel(base, conditional_factors):
    """Named conditional denominators, not an independence assumption."""
    _number(base, 'base')
    value = base
    steps = []
    for row in conditional_factors:
        if not row.get('denominator') or not row.get('label'):
            raise ValueError('Для этапа воронки нужен условный знаменатель и название')
        fraction = row.get('fraction')
        if fraction is not None:
            _number(fraction, row['label'], 0, 1)
        value = _mul(value, fraction)
        steps.append(dict(row, remaining=value))
    return {'eligible': value, 'steps': steps, 'basis': 'sequential_conditional_fractions',
            'validated': False, 'warning': 'Функция арифметики не подтверждает источники и не превращает все случаи заболевания в пациентов когорты.'}


def _validate_case(case):
    if not isinstance(case, dict) or case.get('schema') != SCHEMA:
        raise ValueError('Нужен контракт ' + SCHEMA)
    scope = case.get('scope') or {}
    for k in ('candidate_id', 'name', 'indication', 'cohort_id', 'territory', 'as_of'):
        if not isinstance(scope.get(k), str) or not scope[k].strip():
            raise ValueError('Не задан scope.' + k)
    if scope['territory'] != 'RU':
        raise ValueError('Данная версия модели предназначена для RU')
    m = case.get('model') or {}
    if m.get('route') not in ROUTES:
        raise ValueError('Нужен маршрут с собственной моделью денежных потоков')
    if m.get('decision_metric') not in ('npv', 'rnpv'):
        raise ValueError('Нужно явно выбрать decision_metric=npv или rnpv')
    _number(m.get('horizon_months'), 'horizon_months', 1, 120, True)
    start = _day(str(m.get('start_month')) + '-01', 'start_month')
    if m.get('population_basis') != 'incident_eligible_patients':
        raise ValueError('Число случаев болезни нужно преобразовать в incident_eligible_patients с явной воронкой')
    if m.get('treatment_mode') not in ('monthly_units', 'daily_pack', 'one_time_episode'):
        raise ValueError('Неизвестная единица терапии')
    sku = case.get('sku')
    if sku is not None:
        if not isinstance(sku, dict) or sku.get('unit_type') not in ('pack_equivalent', 'episode', 'unit_unresolved'):
            raise ValueError('SKU должен явно указывать упаковку, эпизод или неизвестную единицу')
        if m['treatment_mode'] == 'one_time_episode' and sku['unit_type'] == 'pack_equivalent' or m['treatment_mode'] != 'one_time_episode' and sku['unit_type'] == 'episode':
            raise ValueError('Единица SKU несовместима с режимом терапии')
    if m.get('persistence_basis') != 'treatment_continuation':
        raise ValueError('PFS/OS нельзя автоматически подставлять как продолжение терапии')
    if m.get('currency') != 'RUB' or m.get('price_basis') not in ('constant', 'nominal'):
        raise ValueError('Нужны RUB и согласованная constant/nominal база цены и дисконтирования')
    if m.get('tax_basis') not in ('pre_tax', 'cash_tax_approximation'):
        raise ValueError('Нужно явно выбрать базу налогов')
    if m.get('funding_mode') not in ('budget_capped', 'access_fraction_scenario'):
        raise ValueError('Нужен явный способ ограничения финансирования')
    if type(m.get('include_backlog')) is not bool or not isinstance(case.get('opening_cohorts'), list):
        raise ValueError('Нужно явно задать запас пациентов и переходящие когорты, включая пустой список')
    if m.get('sales_basis') != 'consumption_equals_sales_scenario':
        raise ValueError('Реальные заказы/поставки/оплаты следует сверять через price_bridge; здесь сценарий потребления')
    weights = m.get('seasonality')
    if not isinstance(weights, list) or len(weights) != 12:
        raise ValueError('Нужны 12 явных долей сезонности')
    for value in weights:
        _number(value, 'seasonality', 0, 1)
    if not math.isclose(sum(weights), 1, abs_tol=1e-10):
        raise ValueError('Сумма сезонных долей должна быть 1')
    if not isinstance(case.get('channels'), list) or not case['channels']:
        raise ValueError('Нужен хотя бы один непересекающийся канал финансирования')
    if set(case.get('inputs', {})) - set(INPUT_UNITS):
        raise ValueError('Неизвестное поле inputs')
    if set(case.get('gates', {})) - set(GATE_LABELS):
        raise ValueError('Неизвестный gate')
    return start


def evaluate_case(case):
    """Return a dossier with no writes, network calls or automatic business approval."""
    start = _validate_case(case)
    model, h = case['model'], case['model']['horizon_months']
    resolve = Resolver(case)
    x = {k: resolve.get(case.get('inputs', {}).get(k), u, 'inputs.'+k, **_limits(u, k)) for k, u in INPUT_UNITS.items()}
    persist = resolve.get(case.get('persistence'), 'fraction', 'persistence', kind='persistence')
    if model['price_basis'] == 'constant' and any(x[k] not in (0, None) for k in ('annual_net_price_growth', 'annual_variable_cost_growth')):
        raise ValueError('Постоянные цены требуют явного нулевого роста цены и удельных затрат')
    if model['tax_basis'] == 'pre_tax' and x['corporate_tax_rate'] not in (0, None):
        raise ValueError('Налоговая ставка несовместима с pre_tax')
    gates = {k: resolve.get(case.get('gates', {}).get(k), 'boolean', 'gates.'+k, kind='boolean') for k in GATE_LABELS}
    channels, ids = [], set()
    for channel in case['channels']:
        cid = channel.get('id')
        if not isinstance(cid, str) or not cid or cid in ids or not channel.get('partition_definition'):
            raise ValueError('Нужны уникальный id канала и непересекающееся определение когорты')
        ids.add(cid)
        if set(channel.get('inputs', {})) - set(CHANNEL_UNITS):
            raise ValueError('Неизвестный вход канала')
        c = {k: resolve.get(channel.get('inputs', {}).get(k), u, f'channels.{cid}.{k}', **_limits(u, k)) for k, u in CHANNEL_UNITS.items()}
        c.update(id=cid, label=channel.get('label') or cid)
        channels.append(c)
    fraction_sum = _sum(c['population_fraction'] for c in channels)
    if fraction_sum is not None and fraction_sum > 1+1e-10:
        raise ValueError('Каналы двойным счётом превышают целевую популяцию')
    opening = []
    for i, cohort in enumerate(case['opening_cohorts']):
        if cohort.get('channel_id') not in ids:
            raise ValueError('Переходящая когорта ссылается на отсутствующий канал')
        age = _number(cohort.get('age_months'), 'opening age', 0, 599, True)
        patients = resolve.get(cohort.get('patients'), 'patients', f'opening_cohorts.{i}.patients')
        if persist is not None and (age >= len(persist) or persist[age] == 0):
            raise ValueError('Начальная активная когорта не согласуется с продолжением терапии')
        opening.append(dict(channel_id=cohort['channel_id'], age=age, patients=patients))
    investment = {}
    for i, row in enumerate(case.get('investment', [])):
        month = _number(row.get('month'), 'investment.month', 1, h, True)
        amount = resolve.get(row.get('amount'), 'RUB', f'investment.{i}.amount')
        investment[month] = _sum([investment.get(month, 0), amount])
    events = []
    for i, event in enumerate(case.get('competition_events', [])):
        month = _number(event.get('month'), 'competition.month', 1, 1200, True)
        if not event.get('label'):
            raise ValueError('Сценарию конкуренции нужно название/основание')
        share = resolve.get(event.get('share_multiplier'), 'fraction', f'competition_events.{i}.share_multiplier', high=1)
        price = resolve.get(event.get('price_multiplier'), 'fraction', f'competition_events.{i}.price_multiplier', high=1)
        events.append(dict(month=month, share=share, price=price, label=event['label']))
    mode_inputs = {'monthly_units': ('units_per_patient_month',), 'daily_pack': ('dose_units_per_day', 'dose_units_per_pack'), 'one_time_episode': ('units_per_episode',)}[model['treatment_mode']]
    flow_required = ['eligible_new_per_year', 'annual_patient_growth', 'start_capacity_monthly', 'unit_capacity_monthly', 'launch_month', 'patent_entry_month', 'regulatory_ready_month', 'production_ready_month', *mode_inputs]
    if model['include_backlog']:
        flow_required += ['eligible_backlog', 'backlog_monthly_hazard']
    channel_required = ['population_fraction', 'access_fraction', 'funding_fraction', 'share_initial', 'share_peak', 'ramp_months', 'reimbursement_ready_month']
    if model['funding_mode'] == 'budget_capped':
        channel_required += ['payer_price_rub', 'monthly_budget_rub']
    flow_known = (persist is not None and all(x[k] is not None for k in flow_required)
                  and all(c[k] is not None for c in channels for k in channel_required)
                  and all(c['patients'] is not None for c in opening))
    if any(x[k] == 0 for k in mode_inputs):
        raise ValueError('Доза и размер упаковки должны быть положительными')
    ready = max((x[k] for k in ('launch_month', 'patent_entry_month', 'regulatory_ready_month', 'production_ready_month')), default=None) if all(x[k] is not None for k in ('launch_month', 'patent_entry_month', 'regulatory_ready_month', 'production_ready_month')) else None
    starts = {c['id']: [] for c in channels}
    backlog = {c['id']: _mul(x['eligible_backlog'], c['population_fraction'], c['access_fraction'], c['funding_fraction']) if model['include_backlog'] else 0 for c in channels}
    rows = []
    for t in range(1, h+1):
        year, month = _month(start, t)
        days = calendar.monthrange(year, month)[1]
        per_active = (x['units_per_patient_month'] if model['treatment_mode'] == 'monthly_units' else
                      (_mul(x['dose_units_per_day'], days) / x['dose_units_per_pack'] if x['dose_units_per_day'] is not None and x['dose_units_per_pack'] else None) if model['treatment_mode'] == 'daily_pack' else 0)
        per_start = x['units_per_episode'] if model['treatment_mode'] == 'one_time_episode' else per_active
        channel_rows, continuing_total = [], 0
        if flow_known and all(e['share'] is not None for e in events if e['month'] <= t):
            incident = x['eligible_new_per_year'] * (1+x['annual_patient_growth']) ** ((t-1)//12) * model['seasonality'][month-1]
            competition_share = math.prod(e['share'] for e in events if e['month'] <= t)
            for c in channels:
                cid = c['id']
                existing = math.fsum(n*persist[t-j-1] for j, n in enumerate(starts[cid]) if t-j-1 < len(persist))
                existing += math.fsum(co['patients']*persist[co['age']+t]/persist[co['age']] for co in opening if co['channel_id'] == cid and co['age']+t < len(persist))
                continuing_units = existing*per_active
                continuing_total += continuing_units
                elapsed = t-max(ready, c['reimbursement_ready_month'])
                adoption = (c['share_peak'] if c['ramp_months'] == 1 else c['share_initial']+(c['share_peak']-c['share_initial'])*min(1, max(0, elapsed)/(c['ramp_months']-1))) if elapsed >= 0 else 0
                adoption *= competition_share
                accessible = incident*c['population_fraction']*c['access_fraction']*c['funding_fraction']
                new = accessible*adoption
                old = backlog[cid]*x['backlog_monthly_hazard']*adoption if model['include_backlog'] else 0
                proposed = new+old
                budget_cap = proposed
                short = 0
                if model['funding_mode'] == 'budget_capped':
                    if c['payer_price_rub'] <= 0:
                        raise ValueError('Цена плательщика должна быть положительной для бюджетного ограничения')
                    available_units = c['monthly_budget_rub']/c['payer_price_rub']
                    budget_cap = max(0, available_units-continuing_units)/per_start
                    short = max(0, continuing_units-available_units)
                proposed_capped = min(proposed, budget_cap)
                channel_rows.append(dict(id=cid, accessible_new=accessible, share=adoption, proposed=proposed,
                                         proposed_capped=proposed_capped, proposed_backlog=old, continuing=existing,
                                         continuing_units=continuing_units, funding_shortfall_units=short))
            requested = math.fsum(c['proposed_capped'] for c in channel_rows)
            supply_new_cap = max(0, x['unit_capacity_monthly']-continuing_total)/per_start
            accepted = min(requested, x['start_capacity_monthly'], supply_new_cap)
            ratio = accepted/requested if requested else 0
            for c, cfg in zip(channel_rows, channels):
                n = c['proposed_capped']*ratio
                from_backlog = n*c['proposed_backlog']/c['proposed'] if c['proposed'] else 0
                backlog[c['id']] -= from_backlog
                starts[c['id']].append(n)
                demand = c['continuing_units']+n*per_start
                funded = demand-c['funding_shortfall_units']
                c.update(starts=n, backlog_starts=from_backlog, incident_starts=n-from_backlog,
                         active=c['continuing']+n, demand_units=demand, funded_units=max(0, funded),
                         unserved_start_opportunities=c['proposed']-n)
            total_funded = math.fsum(c['funded_units'] for c in channel_rows)
            supplied = min(x['unit_capacity_monthly'], total_funded)
            ratio = supplied/total_funded if total_funded else 0
            for c, cfg in zip(channel_rows, channels):
                c['delivered_units'] = c['funded_units']*ratio
                c['payer_spend_rub'] = _mul(c['delivered_units'], cfg['payer_price_rub'])
            total = {k: math.fsum(c[k] for c in channel_rows) for k in ('starts', 'incident_starts', 'backlog_starts', 'continuing', 'active', 'demand_units', 'delivered_units', 'funding_shortfall_units', 'unserved_start_opportunities')}
            total['supply_shortfall_units'] = max(0, total_funded-supplied)
            total['payer_spend_rub'] = _sum(c['payer_spend_rub'] for c in channel_rows)
        else:
            incident = None
            total = {k: None for k in ('starts', 'incident_starts', 'backlog_starts', 'continuing', 'active', 'demand_units', 'delivered_units', 'funding_shortfall_units', 'unserved_start_opportunities', 'supply_shortfall_units', 'payer_spend_rub')}
        price_factor = None if x['annual_net_price_growth'] is None else (1+x['annual_net_price_growth'])**((t-1)/12)
        cost_factor = None if x['annual_variable_cost_growth'] is None else (1+x['annual_variable_cost_growth'])**((t-1)/12)
        competition_price = None if any(e['price'] is None for e in events if e['month'] <= t) else math.prod(e['price'] for e in events if e['month'] <= t)
        net_price = _mul(x['net_price_rub'], price_factor, competition_price)
        revenue = _mul(total['delivered_units'], net_price)
        variable = _mul(total['delivered_units'], x['variable_cost_rub'], cost_factor)
        royalty = _mul(revenue, x['royalty_fraction'])
        fixed = None if x['fixed_cost_start_month'] is None else 0 if t < x['fixed_cost_start_month'] else x['fixed_cost_monthly_rub']
        development = None if ready is None else x['development_cost_monthly_rub'] if t < ready else 0
        lag = x['receivable_delay_months']
        cash_in = None if lag is None else 0 if t <= lag else revenue if lag == 0 else rows[t-lag-1]['revenue_rub']
        capex = investment.get(t, 0)
        operating_costs = _sum([variable, royalty, fixed, development])
        pre_tax = None if cash_in is None or operating_costs is None else cash_in-operating_costs
        tax = 0 if model['tax_basis'] == 'pre_tax' else _mul(max(0, pre_tax) if pre_tax is not None else None, x['corporate_tax_rate'])
        cash = None if any(v is None for v in (pre_tax, tax, capex)) else pre_tax-tax-capex
        discount = None if x['annual_discount_rate'] is None else (1+x['annual_discount_rate'])**(t/12)
        dcf = None if cash is None or discount is None else cash/discount
        rows.append(dict(month=t, calendar_month=f'{year:04d}-{month:02d}', days=days, eligible_incident=incident, **total,
                         net_price_rub=net_price, revenue_rub=revenue, variable_cost_rub=variable, royalty_rub=royalty,
                         fixed_cost_rub=fixed, development_cost_rub=development, cash_collected_rub=cash_in,
                         tax_rub=tax, investment_rub=capex, cashflow_rub=cash, discounted_cashflow_rub=dcf, channels=channel_rows))
    totals_keys = ('eligible_incident', 'starts', 'incident_starts', 'backlog_starts', 'demand_units', 'delivered_units', 'revenue_rub',
                   'payer_spend_rub', 'cash_collected_rub', 'variable_cost_rub', 'royalty_rub', 'fixed_cost_rub', 'development_cost_rub',
                   'investment_rub', 'tax_rub', 'cashflow_rub', 'discounted_cashflow_rub', 'supply_shortfall_units', 'funding_shortfall_units')
    annual = []
    for yr in sorted({r['calendar_month'][:4] for r in rows}):
        selected = [r for r in rows if r['calendar_month'].startswith(yr)]
        annual.append(dict(year=int(yr), months=len(selected), **{k: _sum(r[k] for r in selected) for k in totals_keys}))
    totals = {k: _sum(r[k] for r in rows) for k in totals_keys}
    npv = None if totals['discounted_cashflow_rub'] is None or x['upfront_rub'] is None else totals['discounted_cashflow_rub']-x['upfront_rub']
    payback = _payback(rows, x['upfront_rub'], 'cashflow_rub')
    discounted_payback = _payback(rows, x['upfront_rub'], 'discounted_cashflow_rub')
    rnpv = _risk(case.get('risk_paths'), rows, x, resolve)
    decision_value = npv if model['decision_metric'] == 'npv' else rnpv.get('rnpv_rub')
    decision_label = 'NPV' if model['decision_metric'] == 'npv' else 'условная rNPV'
    risk_dissent = bool(npv is not None and npv > 0 and rnpv.get('rnpv_rub') is not None and rnpv['rnpv_rub'] <= 0)
    required = ROUTES[model['route']]
    route_gates = {k: dict(resolve.records['gates.'+k], label=GATE_LABELS[k]) for k in required}
    missing_flow = [f'inputs.{k}' for k in flow_required if x[k] is None]
    missing_flow += [f'channels.{c["id"]}.{k}' for c in channels for k in channel_required if c[k] is None]
    if persist is None:
        missing_flow.append('persistence')
    missing_flow += [f'opening_cohorts.{i}.patients' for i, c in enumerate(opening) if c['patients'] is None]
    missing_flow += [f'competition_events.{i}.share_multiplier' for i, e in enumerate(events) if e['month'] <= h and e['share'] is None]
    financial_keys = ['net_price_rub', 'annual_net_price_growth', 'variable_cost_rub', 'annual_variable_cost_growth', 'fixed_cost_monthly_rub',
                      'fixed_cost_start_month', 'development_cost_monthly_rub', 'upfront_rub', 'royalty_fraction', 'receivable_delay_months', 'annual_discount_rate']
    if model['tax_basis'] != 'pre_tax':
        financial_keys.append('corporate_tax_rate')
    missing_finance = ['inputs.'+k for k in financial_keys if x[k] is None]
    missing_finance += [f'competition_events.{i}.price_multiplier' for i, e in enumerate(events) if e['month'] <= h and e['price'] is None]
    missing_finance += [f'investment.{i}.amount' for i, row in enumerate(case.get('investment', [])) if resolve.records[f'investment.{i}.amount']['value'] is None]
    if model['decision_metric'] == 'rnpv' and decision_value is None:
        missing_finance.append('risk_paths')
    blocked = [k for k in required if gates[k] is False]
    unresolved = [k for k in required if gates[k] is None]
    conditional = [k for k in required if gates[k] is True and route_gates[k]['status'] != 'observed']
    shortfall = (totals['supply_shortfall_units'] or 0) > 1e-8 or (totals['funding_shortfall_units'] or 0) > 1e-8
    if 'clinical_benefit_risk' in blocked:
        code = 'clinical_hold'
        text = 'Приостановить коммерческий переход до решения клинического ограничения.'
    elif blocked:
        code, text = 'resolve_route_constraints', 'Маршрут заблокирован: '+', '.join(GATE_LABELS[k] for k in blocked)+'.'
    elif shortfall:
        code, text = 'resolve_delivery_capacity', 'Не хватает мощности или бюджета для уже продолжающих терапию; пересчитать обеспечение до запуска.'
    elif missing_flow:
        code, text = 'collect_population_access_inputs', 'Подтвердить целевую когорту, доступ, календарь и физический объём.'
    elif npv is None:
        code, text = 'collect_cost_and_price_inputs', 'Для оценки доходности не хватает чистой цены, затрат или денежного календаря.'
    elif decision_value is None:
        code, text = 'collect_risk_inputs', 'Выбрана rNPV: нужен полный явный набор исходов, вероятностей и дополнительных денежных потоков.'
    elif decision_value <= 0:
        code, text = 'redesign_or_decline_scenario', 'При заданных условиях '+decision_label+' не положительна; изменить цену, доступ, затраты или маршрут.'
    elif unresolved:
        code, text = 'resolve_route_evidence', 'Сценарная NPV положительна; сначала закрыть условия: '+', '.join(GATE_LABELS[k] for k in unresolved)+'.'
    else:
        code, text = 'consider_route_under_assumptions', 'Передать выбранный маршрут на независимую проверку при указанных коммерческих условиях.'
    if risk_dissent and model['decision_metric'] == 'npv' and code == 'consider_route_under_assumptions':
        code, text = 'resolve_risk_adjusted_conflict', 'NPV успешной ветви положительна, но заданное дерево риска даёт неположительную rNPV; согласовать критерий и риск до отбора.'
    needed_paths = ['inputs.'+k for k in set(flow_required+financial_keys)]+[f'channels.{c["id"]}.{k}' for c in channels for k in channel_required]+['persistence']
    needed_paths += [f'opening_cohorts.{i}.patients' for i in range(len(opening))]
    needed_paths += [f'investment.{i}.amount' for i in range(len(case.get('investment', [])))]
    needed_paths += [f'competition_events.{i}.{k}_multiplier' for i, e in enumerate(events) if e['month'] <= h for k in ('share', 'price')]
    if model['decision_metric'] == 'rnpv':
        needed_paths += [k for k in resolve.records if k.startswith('risk_paths.')]
    source_backed = bool(not missing_flow and decision_value is not None and all(resolve.records[k]['status'] == 'observed' for k in needed_paths))
    final_active = rows[-1]['active']
    lag = x['receivable_delay_months']
    receivables = None if lag is None else _sum(r['revenue_rub'] for r in rows[max(0, h-lag):]) if lag else 0
    return {
        'schema': RESULT_SCHEMA, 'method': METHOD, 'scope': deepcopy(case['scope']), 'case_hash': canonical_hash(case),
        'status': 'scenario' if not missing_flow else 'partial_scenario' if any(r['delivered_units'] is not None for r in rows) else 'insufficient_inputs', 'forecast_status': 'not_validated',
        'approval': False, 'commercial_ranking_eligible': False, 'source_backed_inputs': source_backed,
        'model': deepcopy(model), 'sku': deepcopy(case.get('sku')), 'inputs': resolve.records, 'used_input_paths': sorted(set(needed_paths)),
        'sources': deepcopy(case.get('sources', [])),
        'population': {'eligible_new_per_year': x['eligible_new_per_year'], 'unmet_new_per_year': _mul(x['eligible_new_per_year'], x['unmet_need_fraction']),
                       'unallocated_channel_fraction': None if fraction_sum is None else max(0, 1-fraction_sum),
                       'definition': case.get('population_definition'), 'missing': missing_flow},
        'alternatives': deepcopy(case.get('alternatives', [])), 'competitors': deepcopy(case.get('competitors', [])),
        'rights': {'territory': 'RU', 'earliest_entry_month': x['patent_entry_month'], 'gates': {k: resolve.records['gates.'+k] for k in ('fto_ru', 'license_ru', 'manufacturing_rights_ru')},
                   'note': 'Наличие/истечение одного патента не является FTO. Проверяются семейства, формула, применение, процесс и лицензия по территории.'},
        'production': {'modality': case.get('modality', 'unknown'), 'requirements': PRODUCTION_REQUIREMENTS.get(case.get('modality'), PRODUCTION_REQUIREMENTS['unknown']),
                       'site': resolve.records['gates.site_qualified'], 'start_capacity_monthly': x['start_capacity_monthly'], 'unit_capacity_monthly': x['unit_capacity_monthly']},
        'monthly': rows, 'annual': annual,
        'finance': dict(totals, upfront_rub=x['upfront_rub'], npv_rub=npv, rnpv=rnpv, decision_metric=model['decision_metric'],
                        decision_value_rub=decision_value, risk_adjusted_dissent=risk_dissent, payback=payback, discounted_payback=discounted_payback,
                        terminal_receivables_rub=receivables, active_patients_at_horizon=final_active, missing=missing_finance,
                        discount_convention='month-end effective annual rate; initial investment at t=0', terminal_value_rub=None),
        'route_screen': {'route': model['route'], 'gates': route_gates, 'blocked': blocked, 'unresolved': unresolved, 'conditional': conditional,
                         'status': 'blocked' if blocked or shortfall else 'unknown' if unresolved else 'conditional' if conditional else 'documented',
                         'other_routes': [{'id': r, 'required_gates': list(g), 'cashflow_status': 'requires_own_case'} for r, g in ROUTES.items() if r != model['route']]},
        'recommendation': {'action_code': code, 'text': text, 'implementation_allowed': False,
                           'change_if': 'Изменить источник/дату, цену, доступ, права, мощность или затраты и повторить расчёт с новым хешем; клинические запреты сохраняются.'},
        'information_requests': deepcopy(case.get('information_requests', [])),
        'limitations': [
            'Сценарий не является валидированным прогнозом продаж или инвестиционным разрешением.',
            'Новые курсы начинаются в начале месяца, доли задают ожидаемые числа пациентов; продолжение терапии не выводится из PFS/OS.',
            'Каналы должны быть непересекающимися. Не начавшие новые эпизоды не переносятся автоматически; исходный запас ведётся отдельно.',
            'Продажа приравнена потреблению по явному допущению; фактические партии, скидки, поставки и оплаты сверяются отдельным price_bridge.',
            'Денежный поток без долга, инфляции сверх явных темпов, налоговых убытков/амортизации и автоматической терминальной стоимости. Положительные остатки за горизонтом не капитализируются.',
            'Бюджет плательщика ограничивает физический объём только в budget_capped; расходы плательщика не равны чистой выручке производителя.',
            'Публичная лицензия площадки не подтверждает свободную мощность, COGS, технологию ADC или клеточную платформу.',
        ],
    }


def _payback(rows, upfront, field):
    if upfront is None or any(r[field] is None for r in rows):
        return {'status': 'unknown', 'first_month': None, 'sustained_month': None}
    balances = [-upfront]
    for row in rows:
        balances.append(balances[-1]+row[field])
    first = next((i for i, value in enumerate(balances) if value >= 0), None)
    sustained = next((i for i in range(len(balances)) if min(balances[i:]) >= 0), None)
    return {'status': 'outside_horizon' if sustained is None else 'recovered_within_horizon', 'first_month': first, 'sustained_month': sustained}


def _risk(spec, rows, x, resolver):
    if spec is None:
        return {'status': 'unknown', 'rnpv_rub': None, 'reason': 'Нет явного полного дерева исходов с вероятностями и затратами по ветвям.'}
    if not isinstance(spec, dict) or not isinstance(spec.get('paths'), list) or not 1 <= len(spec['paths']) <= 32:
        raise ValueError('risk_paths: нужен конечный список 1..32 путей')
    if type(spec.get('mutually_exclusive_exhaustive')) is not bool:
        raise ValueError('risk_paths: нужно явное допущение о полном непересекающемся разбиении')
    paths = []
    for i, path in enumerate(spec['paths']):
        if not isinstance(path, dict) or not isinstance(path.get('stage_flows'), list):
            raise ValueError('risk path: stage_flows должен быть явным списком, включая [] для отсутствия дополнительных потоков')
        probability = resolver.get(path.get('probability'), 'fraction', f'risk_paths.{i}.probability', high=1)
        flows = []
        flow_ids = set()
        for j, flow in enumerate(path.get('stage_flows', [])):
            fid = flow.get('id')
            if not isinstance(fid, str) or not fid or fid in flow_ids or fid.lower() in ('upfront', 'operating', 'investment', 'capex'):
                raise ValueError('risk stage flow: нужен уникальный id, не совпадающий с базовыми потоками')
            if flow.get('basis') != 'incremental_to_operating_and_upfront':
                raise ValueError('risk stage flow: нужно явно подтвердить, что поток дополнительный к базовым затратам и инвестициям')
            flow_ids.add(fid)
            month = _number(flow.get('month'), 'risk month', 0, len(rows), True)
            amount = resolver.get(flow.get('amount'), 'RUB', f'risk_paths.{i}.stage_flows.{j}.amount', low=-1e15)
            if amount is None:
                return {'status': 'unknown', 'rnpv_rub': None, 'reason': 'Неизвестны денежные потоки одной из ветвей риска'}
            flows.append({'id': fid, 'month': month, 'amount_rub': amount})
        paths.append({'id': path.get('id'), 'probability': probability, 'uses_operating_ledger': path.get('uses_operating_ledger'), 'stage_flows': flows})
    # Reuse the existing tested complete-path engine. It does NOT validate probabilities empirically.
    from economics_ledger import _risk as existing_risk
    known = all(p['probability'] is not None for p in paths)
    raw = {'paths': paths, 'probabilities_justified': known, 'joint_exhaustive': spec['mutually_exclusive_exhaustive'], 'evidence_ref': canonical_hash(spec)}
    result = existing_risk(raw, rows, {'annual_discount': x['annual_discount_rate'], 'upfront_rub': x['upfront_rub']})
    result.pop('probabilities_justified', None)
    result['probabilities_fully_specified'] = known
    result.update(probability_status='specified_not_empirically_validated', implementation_allowed=False,
                  engine='economics_ledger._risk', warning='Это условная rNPV по заданным вероятностям; качество доказательств не является вероятностью успеха.')
    return result


def set_parameter(case, path, value, reason='Контрфактический сценарий', owner='scenario_author'):
    """Replace a typed datum without preserving an observed label or source citation."""
    result = deepcopy(case)
    parts = path.split('.')
    obj = result
    if parts[0] == 'channels':
        if len(parts) != 3:
            raise ValueError('Нужен channels.<id>.<field>')
        obj = next((c['inputs'] for c in result['channels'] if c['id'] == parts[1]), None)
        if obj is None or parts[2] not in CHANNEL_UNITS:
            raise ValueError('Неизвестный параметр канала')
        obj[parts[2]] = assumption(value, CHANNEL_UNITS[parts[2]], reason, owner)
    elif parts[0] == 'inputs' and len(parts) == 2 and parts[1] in INPUT_UNITS:
        result['inputs'][parts[1]] = assumption(value, INPUT_UNITS[parts[1]], reason, owner)
    elif parts[0] == 'gates' and len(parts) == 2 and parts[1] in GATE_LABELS:
        result.setdefault('gates', {})[parts[1]] = assumption(value, 'boolean', reason, owner)
    else:
        raise ValueError('Параметр пересчёта не разрешён: '+path)
    return result


def compare_cases(before, after):
    for field in ('candidate_id', 'cohort_id', 'territory', 'as_of'):
        if before['scope'][field] != after['scope'][field]:
            raise ValueError('Сравнение требует одной когорты, территории и даты: '+field)
    a, b = evaluate_case(before), evaluate_case(after)
    diffs = []
    for path in sorted(set(a['inputs']) | set(b['inputs'])):
        if a['inputs'].get(path) != b['inputs'].get(path):
            diffs.append({'path': path, 'before': a['inputs'].get(path), 'after': b['inputs'].get(path)})
    changes = {k: None if a['finance'][k] is None or b['finance'][k] is None else b['finance'][k]-a['finance'][k]
               for k in ('npv_rub', 'decision_value_rub', 'revenue_rub', 'delivered_units', 'starts')}
    return {'before_hash': a['case_hash'], 'after_hash': b['case_hash'], 'changed_inputs': diffs,
            'delta': changes, 'before_recommendation': a['recommendation'], 'after_recommendation': b['recommendation'],
            'route_changed': a['recommendation']['action_code'] != b['recommendation']['action_code'], 'before': a, 'after': b}


def sensitivity(case, changes):
    return [{'path': path, 'value': value, **{k: v for k, v in compare_cases(case, set_parameter(case, path, value)).items() if k not in ('before', 'after')}}
            for path, values in changes.items() for value in values]


def uncertainty(case, parameters, *, n=500, seed=0, correlation=None, counterfactual=None):
    from commercial_methods import joint_draws, summarize_samples
    if not isinstance(parameters, dict) or not parameters:
        raise ValueError('Нужны именованные распределения параметров')
    integer_paths = set()
    for path, spec in parameters.items():
        parts = path.split('.')
        if len(parts) == 2 and parts[0] == 'inputs' and parts[1] in INPUT_UNITS:
            key, unit = parts[1], INPUT_UNITS[parts[1]]
        elif len(parts) == 3 and parts[0] == 'channels' and parts[2] in CHANNEL_UNITS and any(c['id'] == parts[1] for c in case['channels']):
            key, unit = parts[2], CHANNEL_UNITS[parts[2]]
        else:
            raise ValueError('Неизвестный параметр распределения: '+path)
        if not isinstance(spec, dict) or spec.get('unit') != unit:
            raise ValueError(path+': единица распределения должна быть '+unit)
        if _limits(unit, key).get('integer'):
            if spec.get('distribution') != 'fixed':
                raise ValueError('Для месяцев используйте явные дискретные сценарии, не непрерывное распределение')
            integer_paths.add(path)
    sampled = joint_draws(parameters, n=n, seed=seed, correlation=correlation)
    draws = sampled['draws']
    results, counter, deltas = [], [], []
    actions = {}
    for draw in draws:
        c = deepcopy(case)
        for path, value in draw.items():
            if path in integer_paths:
                if int(value) != value:
                    raise ValueError(path+': месяц должен быть целым')
                value = int(value)
            c = set_parameter(c, path, value, 'Monte Carlo: заданное распределение', 'uncertainty_scenario')
        report = evaluate_case(c)
        result = report['finance']['npv_rub']
        if result is None:
            raise ValueError('Monte Carlo не может заменить отсутствующие обязательные входы')
        results.append(result)
        action = report['recommendation']['action_code']
        actions[action] = actions.get(action, 0)+1
        if counterfactual:
            for path, value in counterfactual.items():
                c = set_parameter(c, path, value)
            other = evaluate_case(c)['finance']['npv_rub']
            if other is None:
                raise ValueError('Неизвестная NPV контрфактического сценария')
            counter.append(other)
            deltas.append(other-result)
    return {'status': 'conditional_simulation', 'case_hash': canonical_hash(case), 'sampling': {k: v for k, v in sampled.items() if k != 'draws'},
            'parameter_distributions': deepcopy(parameters), 'correlation_specification': deepcopy(correlation),
            'counterfactual': deepcopy(counterfactual),
            'counterfactual_semantics': 'fixed_parameter_override_with_common_draws_not_posterior_conditioning_or_estimated_causal_effect',
            'npv_rub': summarize_samples(results), 'action_counts': actions,
            'counterfactual_npv_rub': summarize_samples(counter) if counter else None,
            'paired_delta_npv_rub': summarize_samples(deltas) if deltas else None,
            'common_random_numbers': bool(counterfactual), 'validated_forecast': False,
            'warning': 'Частоты относятся к заданным распределениям и зависимостям, не к подтверждённым вероятностям коммерческого успеха.'}


def range_scenarios(case, ranges):
    if not 1 <= len(ranges) <= 8:
        raise ValueError('Перебор допускает 1..8 параметров')
    for pair in ranges.values():
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError('На каждый параметр нужны две явные границы')
        if any(type(x) not in (int, float) or not math.isfinite(x) for x in pair) or pair[0] > pair[1]:
            raise ValueError('Границы должны быть конечными числами low <= high')
    results = []
    for corner in itertools.product(*ranges.values()):
        c = deepcopy(case)
        for path, value in zip(ranges, corner):
            c = set_parameter(c, path, value, 'Граничный сценарий, не распределение вероятности')
        report = evaluate_case(c)
        results.append({'parameters': dict(zip(ranges, corner)), 'npv_rub': report['finance']['npv_rub'], 'action': report['recommendation']['action_code']})
    known = [r['npv_rub'] for r in results if r['npv_rub'] is not None]
    return {'status': 'evaluated_corners_only', 'cases': results, 'npv_range_rub': [min(known), max(known)] if known else None,
            'warning': 'Это диапазон проверенных углов, не доверительный интервал и не доказательство глобальных экстремумов нелинейной модели.'}
