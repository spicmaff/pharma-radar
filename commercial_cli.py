"""Offline CLI. Reads explicit contracts/archives and writes only the selected output directory."""
import argparse
import csv
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re

import commercial_bridge as bridge
import commercial_intelligence as model
from commercial_examples import synthetic_case


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def csv_write(path, rows, fields=None):
    rows = list(rows)
    if not rows:
        return
    fields = fields or list(rows[0])
    with Path(path).open('w', encoding='utf-8-sig', newline='') as stream:
        out = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        out.writeheader()
        out.writerows(rows)


def save_report(directory, report, case=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    write(directory/'dossier.json', report)
    if case is not None:
        write(directory/'inputs.json', case)
    csv_write(directory/'monthly.csv', report['monthly'], [k for k in report['monthly'][0] if k != 'channels'])
    csv_write(directory/'annual.csv', report['annual'])
    html = ('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>PHARMA RADAR · Коммерческое досье</title><style>body{font:16px/1.5 system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#172125}table{border-collapse:collapse;display:block;overflow:auto}td,th{padding:.4rem .8rem;border:1px solid #bdc8cc;text-align:right}h3{margin-top:2rem}details{margin:1rem 0}small{overflow-wrap:anywhere}p{overflow-wrap:anywhere}</style>'
            '<h1>'+escape(report['scope']['name'])+'</h1>'+bridge.render_html(report)+'</html>')
    (directory/'dossier.html').write_text(html, encoding='utf-8')


def archive_report(data_root, run_id, output):
    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('Нужен корректный run_id')
    source, output = Path(data_root).resolve(), Path(output).resolve()
    if output == source or source in output.parents:
        raise ValueError('Результаты нельзя писать в исходный архив/рабочий RADAR_DATA')
    state_path = source/'decisions-v5'/run_id/'status.json'
    question_path = source/'questions'/(run_id+'.json')
    state, question = read(state_path), read(question_path)
    if state.get('state') not in ('done', 'partial'):
        raise ValueError('Архивный запуск не завершён')
    cutoff = (question.get('params') or {}).get('end')
    rows, seen, original_hashes = [], set(), {}
    for row in state['rows']:
        key = row['key']
        if key in seen or not re.fullmatch(r'[a-f0-9]{18}', key):
            raise ValueError('Повтор или некорректный ключ карточки')
        seen.add(key)
        path = state_path.parent/(key+'.json')
        original = read(path)
        if original.get('key') != key or original.get('input_hash') != state.get('hash'):
            raise ValueError('Несогласованный архивный вход')
        original_hashes[key] = model.canonical_hash(original)
        case = bridge.template_for_card(original, as_of=cutoff)
        revised = bridge.attach(original, case, as_of=cutoff)
        report = revised['commercial']
        write(output/'dossiers'/(key+'.json'), report)
        write(output/'input_templates'/bridge.input_filename(case['scope']), case)
        if model.canonical_hash(read(path)) != original_hashes[key]:
            raise ValueError('Исходная карточка изменилась во время чтения; нужен замороженный снимок')
        rows.append(dict(key=key, name=original['name'], original_bucket=original['triage']['bucket'],
                         preserved_bucket=revised['triage']['bucket'], **bridge.summary(report)))
    if len(rows) != state.get('done', len(rows)):
        raise ValueError('Число досье не соответствует завершённому архиву')
    output.mkdir(parents=True, exist_ok=True)
    csv_write(output/'coverage.csv', rows)
    receipt = {'schema': 'commercial-archive-replay/1', 'run_id': run_id, 'as_of': cutoff,
               'input_hash': state.get('hash'), 'source_cards': len(rows), 'output_dossiers': len(rows),
               'unchanged_triage': sum(r['original_bucket'] == r['preserved_bucket'] for r in rows),
               'npv_known': sum(r['npv_rub'] is not None for r in rows),
               'forecast_validation_claims': 0, 'original_card_hashes': original_hashes,
               'output_summary_hash': model.canonical_hash(rows),
               'note': 'Новый контракт и пробелы по всем карточкам. Учебная выручка старой версии не перенесена. Исходные карточки только прочитаны.'}
    write(output/'receipt.json', receipt)
    return {k: v for k, v in receipt.items() if k != 'original_card_hashes'}


def synthetic_experiment(output):
    output = Path(output)
    case = synthetic_case()
    base = model.evaluate_case(case)
    save_report(output/'synthetic_base', base, case)
    scenarios = [
        ('price_minus_25pct', 'inputs.net_price_rub', 30000),
        ('access_to_25pct', 'channels.synthetic_payer.access_fraction', .25),
        ('patent_entry_month_37', 'inputs.patent_entry_month', 37),
        ('cost_25000', 'inputs.variable_cost_rub', 25000),
        ('no_ru_license', 'gates.license_ru', False),
        ('clinical_gate_negative', 'gates.clinical_benefit_risk', False),
    ]
    comparisons = []
    for name, path, value in scenarios:
        after = model.set_parameter(case, path, value)
        compared = model.compare_cases(case, after)
        save_report(output/name, compared['after'], after)
        comparisons.append({'scenario': name, 'parameter': path, 'value': value,
                            'npv_rub': compared['after']['finance']['npv_rub'], 'delta_npv_rub': compared['delta']['npv_rub'],
                            'annual_revenue_year1_rub': compared['after']['annual'][0]['revenue_rub'],
                            'action': compared['after_recommendation']['action_code'], 'route_changed': compared['route_changed']})
        write(output/name/'comparison.json', {k: v for k, v in compared.items() if k not in ('before', 'after')})
    csv_write(output/'counterfactuals.csv', comparisons)
    write(output/'counterfactuals.json', {'synthetic': True, 'base_npv_rub': base['finance']['npv_rub'],
                                         'base_action': base['recommendation']['action_code'], 'scenarios': comparisons})
    parameters = {
        'inputs.net_price_rub': {'distribution': 'triangular', 'low': 28000, 'mode': 40000, 'high': 45000, 'unit': 'RUB/unit'},
        'channels.synthetic_payer.access_fraction': {'distribution': 'triangular', 'low': .3, 'mode': .6, 'high': .8, 'unit': 'fraction'},
        'inputs.variable_cost_rub': {'distribution': 'triangular', 'low': 8000, 'mode': 10000, 'high': 18000, 'unit': 'RUB/unit'},
    }
    # Price/access dependence is hypothetical and explicit; the shared draws compare higher cost fairly.
    correlation = {'order': list(parameters), 'matrix': [[1, -.4, .2], [-.4, 1, 0], [.2, 0, 1]]}
    mc = model.uncertainty(case, parameters, n=500, seed=20261204, correlation=correlation,
                           counterfactual={'inputs.variable_cost_rub': 25000})
    write(output/'monte_carlo.json', mc)
    corners = model.range_scenarios(case, {'inputs.net_price_rub': [28000, 45000],
                                           'channels.synthetic_payer.access_fraction': [.3, .8],
                                           'inputs.variable_cost_rub': [8000, 18000]})
    write(output/'range_corners.json', corners)
    return {'synthetic': True, 'base_npv_rub': base['finance']['npv_rub'], 'comparisons': comparisons,
            'monte_carlo': {k: v for k, v in mc.items() if k not in ('sampling',)}, 'range': corners['npv_range_rub']}


def candidate_context_reports(output):
    from commercial_context import catalog
    output = Path(output)
    rows = []
    for example in catalog()['cases']:
        product = example['product_identity']
        name = product.get('inn') or product.get('intervention') or example['candidate_id']
        process = example.get('manufacturing', {}).get('process_class', '')
        modality = 'adc' if 'conjugate' in process else 'cell' if 'cell' in process else 'molecule'
        card = {'key': model.canonical_hash([example['candidate_id'], example.get('trial_id'), example['indication_id']])[:18],
                'name': name, 'aliases': [name], 'conditions': [example['indication_id']], 'modality': modality,
                'ncts': [example['trial_id']] if example.get('trial_id') else [],
                'evidence': {'as_of': catalog()['reviewed_at'], 'focus': example.get('trial_id')},
                'economics': {'as_of': catalog()['reviewed_at'], 'indication_cases': []},
                'context': {'stopped': None, 'comparator': False}, 'policy': {},
                'triage': {'bucket': 'watch', 'why': 'Проверяются документы и физические количества. Клиническая и коммерческая приёмка не выполнена.'}}
        case = bridge.template_for_card(card)
        report = bridge.attach(card, case)['commercial']
        report['context_dossier_kind'] = 'public_document_review_not_clinical_or_commercial_admission'
        save_report(output/example['candidate_id'], report, case)
        rows.append({'candidate_id': example['candidate_id'], 'key': card['key'], 'public_contexts': len(report['public_context']),
                     'physical_calculations': sum(len(c['physical_calculations']) for c in report['public_context']),
                     'npv_rub': report['finance']['npv_rub'], 'recommendation': report['recommendation']['action_code']})
    write(output/'index.json', rows)
    return {'candidates': rows, 'confirmed_market_forecasts': 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    template = commands.add_parser('template')
    template.add_argument('--card', required=True)
    template.add_argument('--as-of')
    template.add_argument('--output', required=True)
    evaluate = commands.add_parser('evaluate')
    evaluate.add_argument('--input', required=True)
    evaluate.add_argument('--output', required=True)
    compare = commands.add_parser('compare')
    compare.add_argument('--input', required=True)
    compare.add_argument('--change', action='append', required=True, help='inputs.net_price_rub=30000; value is JSON')
    compare.add_argument('--output', required=True)
    archive = commands.add_parser('archive')
    archive.add_argument('--data-root', required=True)
    archive.add_argument('--run-id', required=True)
    archive.add_argument('--output', required=True)
    experiment = commands.add_parser('experiment')
    experiment.add_argument('--output', required=True)
    candidates = commands.add_parser('candidates')
    candidates.add_argument('--output', required=True)
    portfolio = commands.add_parser('portfolio')
    portfolio.add_argument('--input', required=True)
    portfolio.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    if args.command == 'template':
        case = bridge.template_for_card(read(args.card), as_of=args.as_of)
        write(args.output, case)
        result = {'schema': case['schema'], 'scope': case['scope']}
    elif args.command == 'evaluate':
        case = read(args.input)
        result = model.evaluate_case(case)
        save_report(args.output, result, case)
        result = bridge.summary(result)
    elif args.command == 'compare':
        before = read(args.input)
        after = before
        for change in args.change:
            key, separator, raw = change.partition('=')
            if not separator:
                parser.error('--change needs PATH=JSON')
            after = model.set_parameter(after, key, json.loads(raw))
        result = model.compare_cases(before, after)
        save_report(Path(args.output)/'before', result.pop('before'), before)
        save_report(Path(args.output)/'after', result.pop('after'), after)
        write(Path(args.output)/'comparison.json', result)
    elif args.command == 'archive':
        result = archive_report(args.data_root, args.run_id, args.output)
    elif args.command == 'candidates':
        result = candidate_context_reports(args.output)
    elif args.command == 'portfolio':
        from commercial_portfolio import portfolio_from_cases
        data = read(args.input)
        result = portfolio_from_cases(data['entries'], data['budget'], data['capacities'],
                                      objective=data['objective'], allow_conditional=data.get('allow_conditional', False))
        write(args.output, result)
    else:
        result = synthetic_experiment(args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
