"""Explicit synthetic fixtures, never clinical facts or candidate defaults."""
from commercial_intelligence import SCHEMA, INPUT_UNITS, CHANNEL_UNITS, GATE_LABELS, assumption


def synthetic_case():
    reason = 'Синтетический контроль арифметики и реакции решения; не данные препарата или компании'
    values = {
        'eligible_new_per_year': 1000, 'annual_patient_growth': 0, 'eligible_backlog': 0,
        'backlog_monthly_hazard': 0, 'unmet_need_fraction': .5, 'units_per_patient_month': 1,
        'dose_units_per_day': 4, 'dose_units_per_pack': 56, 'units_per_episode': 1,
        'net_price_rub': 40000, 'payer_price_rub': 45000, 'variable_cost_rub': 10000,
        'annual_net_price_growth': 0, 'annual_variable_cost_growth': 0,
        'fixed_cost_monthly_rub': 500000, 'development_cost_monthly_rub': 300000,
        'upfront_rub': 30000000, 'royalty_fraction': 0, 'corporate_tax_rate': 0,
        'annual_discount_rate': .12, 'receivable_delay_months': 0,
        'start_capacity_monthly': 1000, 'unit_capacity_monthly': 1000,
        'launch_month': 1, 'patent_entry_month': 1, 'regulatory_ready_month': 1,
        'production_ready_month': 1, 'fixed_cost_start_month': 1,
    }
    channel = {'population_fraction': 1, 'access_fraction': .6, 'funding_fraction': 1,
               'share_initial': .2, 'share_peak': .2, 'ramp_months': 1,
               'reimbursement_ready_month': 1, 'payer_price_rub': 45000, 'monthly_budget_rub': 10000000}
    case = {'schema': SCHEMA, 'synthetic': True, 'scope': {'candidate_id': 'synthetic_arithmetic', 'name': 'Синтетический кандидат',
                'indication': 'Синтетическая точно заданная когорта', 'cohort_id': 'synthetic_cohort', 'territory': 'RU', 'as_of': '2026-12-04'},
            'modality': 'molecule', 'sku': {'id': 'synthetic_sku', 'form': 'synthetic tablet', 'strength': 'synthetic dose',
                                          'pack': 'synthetic pack', 'unit_type': 'pack_equivalent'},
            'population_definition': {'status': 'assumption', 'text': reason},
            'model': {'start_month': '2027-01', 'horizon_months': 60, 'route': 'license_import', 'decision_metric': 'npv', 'population_basis': 'incident_eligible_patients',
                      'treatment_mode': 'monthly_units', 'persistence_basis': 'treatment_continuation', 'currency': 'RUB',
                      'price_basis': 'constant', 'tax_basis': 'pre_tax', 'funding_mode': 'budget_capped', 'include_backlog': False,
                      'sales_basis': 'consumption_equals_sales_scenario', 'seasonality': [1/12]*12},
            'inputs': {k: assumption(v, INPUT_UNITS[k], reason, 'synthetic_fixture') for k, v in values.items()},
            'persistence': assumption([1]*6, 'fraction', reason, 'synthetic_fixture'), 'opening_cohorts': [],
            'channels': [{'id': 'synthetic_payer', 'label': 'Условный плательщик', 'partition_definition': 'Одна непересекающаяся синтетическая когорта',
                          'inputs': {k: assumption(v, CHANNEL_UNITS[k], reason, 'synthetic_fixture') for k, v in channel.items()}}],
            'gates': {k: assumption(True, 'boolean', reason, 'synthetic_fixture') for k in GATE_LABELS},
            'sources': [], 'investment': [], 'competition_events': [], 'alternatives': [], 'competitors': [],
            'information_requests': [{'topic': 'price_and_access', 'acquisition_cost_rub': None, 'expected_information_value_rub': None,
                                      'reason': 'Реальная стоимость исследования не известна.'}]}
    return case
