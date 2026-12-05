"""Compare company actions with a historical rule and the current evidence policy.

All inputs are project files. Each current-policy replay is computed before labels
are opened. Public chronology and enriched case cards are used only for evaluation.
"""
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
import json
from math import comb
from pathlib import Path
from statistics import median

import bench12
import decision_policy_v2
import dossier_evidence
import historical_screen
import quality_history
import run_evidence
from quality_check import digest

ROOT = Path(__file__).resolve().parent
SCHEMA = 'quality-company-comparison/1'
ACTION_SCOPE = {
    'LEC': ('Подача заявки', 'US'), 'DON': ('Подача заявки', 'JP'),
    'ADU': ('Прекращение программы', 'Программа компании'),
    'GAN': ('Прекращение программы', 'Международная программа'),
    'SOL': ('Отказ от подачи заявки', 'Программа компании'),
    'GSK': ('Подтверждение подачи при принятии заявки', 'US'),
    'PFE': ('Подтверждение подачи при принятии заявки', 'US'),
    'AMX': ('Начало отзыва с рынка', 'US / CA'),
    'BEL': ('Начало отзыва с рынка', 'US'),
    'ELE': ('Подача заявки', 'US'), 'OCA': ('Подача заявки', 'US'),
}
# Audit annotations are joined after the policy run, never passed to either method.
# An unlocated plan means unknown. A filing plan does not predict agency acceptance.
PLANS = {
    'LEC': ('explicit', '2022-09-27',
            'https://investors.biogen.com/news-releases/news-release-details/lecanemab-confirmatory-phase-3-clarity-ad-study-met-primary',
            'До даты статьи Eisai назвала цель подать заявку на обычное одобрение в США.'),
    'DON': ('broader', '2023-07-17',
            'https://investor.lilly.com/news-releases/news-release-details/results-lillys-landmark-phase-3-trial-donanemab-presented',
            'В США заявка уже подана. Компания сообщила о подготовке заявок в других странах без указания Японии.'),
    'ADU': ('different_action', '2020-07-08', None,
            'Сигнал опубликован при подаче BLA. В журнале сравнивается последующее прекращение программы после промежуточного одобрения.'),
    'GSK': ('broader', '2022-06-10',
            'https://www.gsk.com/en-gb/media/press-releases/gsk-announces-positive-pivotal-phase-iii-data-for-its-respiratory-syncytial-virus-rsv-vaccine-candidate-for-older-adults/',
            'GSK сообщила о планируемых заявках во втором полугодии. Территория и решение агентства в этом плане не определены.'),
    'PFE': ('explicit', '2022-08-25', None,
            'Pfizer обозначила осеннюю подачу в FDA. Фактическая метка удостоверяет подачу при принятии заявки агентством.'),
    'AMX': ('conditional', '2024-03-08',
            'https://www.sec.gov/Archives/edgar/data/1658551/000119312524062878/d787565dex991.htm',
            'Amylyx назвала добровольный отзыв одним из вариантов и сразу приостановила продвижение.'),
    'ELE': ('explicit', '2023-10-30', None,
            'С публикацией EMBARK компания объявила о намерении быстро подать дополнение к показанию в США.'),
    'OCA': ('explicit', '2019-02-19', None,
            'В датированном сообщении уже указано намерение подать заявки в США и Европе во втором полугодии.'),
    'SOL': ('same_document', '2016-11-23', None,
            'Отказ от подачи заявки прямо опубликован вместе с результатом в том же документе.'),
}


def policy_replay(case):
    """Call the installed dossier policy on admissible fields without outcome text."""
    source = case.get('source') or {}
    cutoff = historical_screen._date(case.get('cutoff'))
    evidence_date = historical_screen._date(source.get('date'))
    flags = case.get('endpoints')
    result = dict(engine='decision_policy_v2.evaluate', method=None, prediction=None,
                  classification='unscored', input_digest=None, eligible_routes=[],
                  as_of_archive_admitted=False, archived_forecast=False)
    if (not cutoff or not evidence_date or evidence_date > cutoff
            or not historical_screen._doc(source.get('url'))
            or historical_screen.predict(flags)['always_positive'] is None):
        return dict(result, reason='Срез пропущен. Для исходного сигнала не подтверждены дата, источник или результаты.')
    # The source locator and dated endpoint flags form a retrospective input pin.
    # No row in this journal has an archived primary-source snapshot at the cutoff.
    frozen = dict(id=case['id'], asset=case['asset'], cutoff=cutoff.isoformat(),
                  source_date=evidence_date.isoformat(), source_url=source['url'], endpoints=flags)
    subject = {'key': frozen['id'], 'name': frozen['asset']}
    evidence = dossier_evidence.build(subject, [], {}, {}, None, frozen['cutoff'])
    # The policy requires justified 0–100 value scales and separately bound claims.
    # Endpoint flags alone supply neither. Unknown metrics and context stay unknown.
    policy = decision_policy_v2.evaluate({}, {}, evidence=evidence)
    packet = dict(asset_id=subject['key'], access='public', source_mode='stored_dossier',
                  historical_cutoff=frozen['cutoff'], sources=[], records=[])
    archive_reason = None
    try:
        run_evidence.validate_packet(packet, {'asset_id': subject['key']}, frozen['cutoff'])
    except ValueError as exc:
        archive_reason = str(exc)
    return dict(result, method=policy['method'], classification='abstain',
                input_digest=digest(frozen), policy_result_digest=digest(policy),
                evidence_hash=policy['evidence_hash'], eligible_routes=policy['eligible_routes'],
                leader=policy['leader'], route_count=len(policy['scenarios']),
                missing_scales=len(policy['missing_value_scales']),known_utility_scales=sum(v is not None for v in policy['metrics'].values()),
                structured_claims=len(evidence['claims']),endpoint_flags_used_as_utility=False,
                as_of_archive_admitted=archive_reason is None, archive_reason=archive_reason,
                reason=policy['text']+' Направленный ответ о будущем действии компании отсутствует.')


def _classify(prediction, observed, eligible):
    if not eligible:
        return 'unscored'
    if prediction is None:
        return 'abstain'
    return 'match' if prediction == observed else 'mismatch'


def _row(case, replay):
    key, label = case['id'], case['label'] or {}
    kind, territory = ACTION_SCOPE.get(key, ('Не классифицировано', None))
    eligible = case['status'] == 'eligible'
    outcome, pred, day = case['outcome'], case['predictions']['strict'], label.get('date')
    src, dst = case['source'].get('url'), label.get('url')
    status, planned_at, plan_src, detail = PLANS.get(key, (
        'unknown', None, None, 'В проверенных материалах намерение о данном шаге к срезу не установлено.'))
    if planned_at and (not historical_screen._date(case['cutoff']) or planned_at > case['cutoff']):
        status, planned_at, plan_src, detail = 'unknown', None, None, 'Указание на намерение опубликовано позднее среза.'
    return dict(id=key, asset=case['asset'], company=label.get('actor'),
                study=case['study'], indication=case['study'].partition('•')[2].strip(),
                territory=territory, action_type=kind, public_action=label.get('note'),
                outcome=outcome, evidence_date=case['source'].get('date'), cutoff=case['cutoff'],
                journal_date=day, action_date=None, action_date_kind=None, action_public_date=None,
                internal_decision_date=None,
                source_type='secondary' if key=='GAN' else 'primary',
                lag_to_journal_days=case.get('lag_days'),
                lag_to_public_days=None, lag_to_action_days=None,
                urls=dict(signal=src,action=dst,public_confirmation=None),
                endpoint=case['endpoint'], endpoints=case['endpoints'],
                inclusion=case['status'], exclusion=case['reason'].split(',') if case['reason'] else [],
                preannouncement=dict(status=status, date=planned_at, url=(plan_src or src) if planned_at else None,
                                     note=detail),
                strict=dict(prediction=pred,classification=_classify(pred,outcome,eligible)),
                policy_replay=replay,
                later_disclosed_discussions=[],prior_archive=dict(predicted_at=None,prediction_ref=None,available=False))


def admit_unique_events(rows):
    """Deduplicate a dated company event even if it has another program-row ID."""
    groups = defaultdict(list)
    for row in rows:
        if row['inclusion']=='eligible':
            key = (row['asset'].strip().casefold(), row['company'].strip().casefold(), row['journal_date'])
            groups[key].append(row)
    for group in groups.values():
        if len(group) < 2:
            continue
        fingerprints = {(r['cutoff'],tuple(r['endpoints']),r['outcome']) for r in group}
        consistent = len(fingerprints)==1
        duplicates = sorted(group,key=lambda r:r['id'])[1:] if consistent else group
        for row in duplicates:
            row['inclusion'] = 'excluded'
            row['exclusion'].append('duplicate_event' if consistent else 'conflicting_duplicate_event')
            row['strict']['classification'] = 'unscored'


def rates(rows, method='strict', total=None):
    """Rows are the comparison subset. Matrix rows are the observed company action."""
    matrix = {key:dict.fromkeys(('continue','stop','abstain'), 0) for key in ('continue','stop')}
    for row in rows:
        observed = 'continue' if row['outcome'] == 1 else 'stop'
        prediction = 1 if method == 'always_continue' else row[method]['prediction']
        answer = 'abstain' if prediction is None else 'continue' if prediction == 1 else 'stop'
        matrix[observed][answer] += 1
    n = len(rows)
    abstained = sum(x['abstain'] for x in matrix.values())
    scored = n-abstained
    matched = sum(matrix[x][x] for x in matrix)
    return dict(total=n if total is None else total, eligible=n, scored=scored, abstained=abstained,
                matched=matched, mismatched=scored-matched,
                agreement=matched/scored if scored else None,coverage=scored/n if n else None,
                matched_of_eligible=matched/n if n else None,
                ci95=quality_history._wilson(matched, scored),matrix=matrix)


def _exact_interval(k, n, alpha):
    """Clopper–Pearson binomial interval, inverting the binomial tail."""
    def solve(start, stop, increasing):
        low, high = 0., 1.
        for _ in range(53):
            p = (low+high)/2
            tail = sum(comb(n,j)*p**j*(1-p)**(n-j) for j in range(start,stop))
            if (tail < alpha/2) == increasing:
                low = p
            else:
                high = p
        return (low+high)/2
    return (solve(k,n+1,True) if k else 0., solve(0,k+1,False) if k<n else 1.)


def paired_comparison(rows):
    answered = [r for r in rows if r['strict']['prediction'] is not None]
    differences = [int(r['strict']['prediction']==r['outcome']) - int(r['outcome']==1)
                   for r in answered]
    n = len(differences)
    wins, losses = differences.count(1), differences.count(-1)
    discordant = wins+losses
    # Simultaneous 97.5% marginal exact intervals, then difference. Conservative
    # 95% under independent sampling of programs; selection is not corrected.
    ci = [None,None]
    if n:
        win, loss = _exact_interval(wins,n,.025), _exact_interval(losses,n,.025)
        ci = [win[0]-loss[1], win[1]-loss[0]]
    p = min(1.,2*sum(comb(discordant,j) for j in range(min(wins,losses)+1)) / 2**discordant) if discordant else None
    return dict(scored=n,wins=wins,losses=losses,ties=n-discordant,
                delta=(wins-losses)/n if n else None,ci95=ci,exact_p_two_sided=p,
                ci_method='Разность долей парных выигрышей и проигрышей. Одновременные точные интервалы Клоппера–Пирсона с поправкой Бонферрони, консервативные 95%.',
                p_method='Двусторонний точный знаковый тест на расходящихся парах.')


def _comparison(rows):
    answered = [r for r in rows if r['strict']['prediction'] is not None]
    return dict(strict=rates(rows),baseline=rates(answered, 'always_continue'),
                baseline_all=rates(rows, 'always_continue'),paired=paired_comparison(rows))


def _groups(rows, key):
    return [dict(name=name,**_comparison([r for r in rows if r[key]==name]))
            for name in sorted({r[key] for r in rows})]


def _periods(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    return dict(n=len(values), min_days=min(values,default=None), max_days=max(values,default=None),
                median_days=median(values) if values else None)


def _sensitivity(rows, eligible):
    hints = {'explicit','broader','conditional'}
    variants = [
        ('without_explicit_plan','Без конкретного предварительного плана по целевому шагу',
         [r for r in eligible if r['preannouncement']['status'] != 'explicit']),
        ('without_all_target_hints','Без конкретных, общих и условных указаний на целевой шаг',
         [r for r in eligible if r['preannouncement']['status'] not in hints]),
        ('without_public_hints_or_prior_private_discussions','Без публичных указаний и известных из поздних документов предварительных обсуждений',
         [r for r in eligible if r['preannouncement']['status'] not in hints and not r['later_disclosed_discussions']]),
        ('primary_sources_only','Событие удостоверено первичным источником',
         [r for r in eligible if r['source_type']=='primary']),
        ('public_within_180_days','Указанное публичное сообщение в пределах 180 дней',
         [r for r in eligible if r['lag_to_public_days'] is not None and r['lag_to_public_days']<=180]),
        ('same_day_included_diagnostic','Диагностика смещения при включении SOL с открытой меткой',
         [r for r in rows if r['inclusion']=='eligible' or
          (r['id']=='SOL' and set(r['exclusion'])=={'source_overlap','label_not_later'})]),
    ]
    return [dict(id=key,title=title,accepted=key!='same_day_included_diagnostic', **_comparison(data))
            for key,title,data in variants]

def validate_deep(fixture, historical_rows):
    """Validate the separate explanations without creating new comparison pairs."""
    cards = []
    ids = Counter(c.get('id') for c in fixture.get('cases', []))
    for card in fixture.get('cases', []):
        key = card.get('id')
        observed = historical_rows.get(key)
        cutoff = historical_screen._date(card.get('cutoff'))
        day = historical_screen._date(card.get('action_date'))
        errors = []
        if not key or ids[key] != 1:
            errors.append('missing_or_duplicate_id')
        public = historical_screen._date(card.get('public_report_date'))
        if not cutoff or not day or day <= cutoff or not public or public < day:
            errors.append('invalid_chronology')
        srcs = card.get('sources') or []
        for role in ('signal','action'):
            matches = [s for s in srcs if s.get('role') == role]
            if not matches:
                errors.append('missing_'+role+'_reference')
            for ref in matches:
                ref_date = historical_screen._date(ref.get('date'))
                if not historical_screen._doc(ref.get('url')) or not ref_date:
                    errors.append('invalid_'+role+'_reference')
                elif role=='signal' and cutoff and ref_date>cutoff:
                    errors.append('signal_after_cutoff')
                elif role=='action' and day and ref_date<day:
                    errors.append('action_source_before_event')
        if public and not any(s.get('role')=='action' and s.get('date')==public.isoformat() for s in srcs):
            errors.append('public_date_without_action_reference')
        signals = {historical_screen._doc(s.get('url')) for s in srcs if s.get('role')=='signal'}
        actions = {historical_screen._doc(s.get('url')) for s in srcs if s.get('role')=='action'}
        if signals & actions:
            errors.append('overlapping_signal_and_action_source')
        if observed:
            if card.get('cutoff') != observed['cutoff'] or card.get('baseline_label_date') != observed['journal_date']:
                errors.append('historical_date_mismatch')
            if (card.get('classification') != observed['strict']['classification']
                    or card.get('strict_value') != observed['strict']['prediction']
                    or card.get('observed_direction') != observed['outcome']):
                errors.append('strict_classification_mismatch')
        elif card.get('classification') != 'unscored':
            errors.append('outside_sample_scored')
        cards.append(dict(card, historical_row_id=key if observed else None,
                          adds_observation=False,validated=not errors,validation_errors=list(dict.fromkeys(errors))))
    return cards, dict(available=bool(fixture), valid=bool(cards) and all(c['validated'] for c in cards),
                       total=len(cards), historical_examples=sum(c['historical_row_id'] is not None for c in cards),
                       outside_sample=sum(c['historical_row_id'] is None for c in cards),
                       scoring_contribution=0,errors={c['id']:c['validation_errors'] for c in cards if not c['validated']})


def _journal(history, compact_result, raw, rows):
    """Reconcile the archived compact projection at the row as well as count level."""
    columns = ('total','eligible','scored','matched','abstained')
    raw_counts = raw['groups']['company']['metrics']['strict']
    checks = {k:compact_result[k] == raw_counts[k] for k in columns}
    by_asset = {r['asset']:r for r in compact_result['rows']}
    for row in rows:
        other = by_asset.get(row['asset'])
        if row['inclusion'] != 'eligible':
            checks[row['id']] = other is None
            continue
        checks[row['id']] = bool(other and
            (other['actor'], other['date'], other['cutoff'], other['outcome'], other['prediction'],
             other['source'], other['url'], other['endpoints']) ==
            (row['company'], row['journal_date'], row['cutoff'], row['outcome'], row['strict']['prediction'],
             row['urls']['signal'], row['urls']['action'], row['endpoints']))
    return dict(name='Журнал действий компаний',inputs='historical_inputs.json',labels='historical_labels.json',
                compact='atlas_data.json#compact.history.company',origin_commit=history['meta'].get('commit'),
                compiled_at=history['meta'].get('at'), compact_input_sha256=compact_result['input_sha256'],
                raw_sha256=raw['sha256'],reconciled=all(checks.values()),
                discrepancies=[k for k,ok in checks.items() if not ok],
                scope='Вложенные группы и две популяции одного испытания образуют одну строку программы.')


def _review_alignment(fixture, raw, atlas_hash, rows):
    """Match the later editorial packet back to its original files and every label."""
    base = fixture.get('baseline', {})
    checks = {
        'input_hashes': base.get('input_hashes') == dict(raw['sha256'],atlas_data=atlas_hash),
        'strict_metrics': base.get('strict_metrics') == raw['groups']['company']['metrics']['strict'],
        'comparators': base.get('comparators') ==
            {k:raw['groups']['company']['metrics'][k] for k in ('always_positive','any_positive')},
    }
    reviewed = base.get('rows', [])
    source = {r['id']:r for r in rows}
    keys = [r.get('id') for r in reviewed]
    checks['row_ids'] = len(set(keys))==len(keys) and set(keys)==set(source)
    for review in reviewed:
        key = review.get('id')
        row = source.get(key)
        if not row:
            continue
        admission = row['inclusion']=='eligible'
        checks[key] = (review.get('asset'), review.get('cutoff'), review.get('strict'),
            review.get('outcome'), review.get('primary_endpoint_flags'), review.get('eligible'),
            review.get('baseline_label_date'), review.get('baseline_label_url'),
            (review.get('anchor') or {}).get('url'), review.get('classification')) == (
            row['asset'], row['cutoff'], row['strict']['prediction'], row['outcome'],
            row['endpoints'], admission, row['journal_date'], row['urls']['action'],
            row['urls']['signal'], row['strict']['classification'] if admission else 'excluded')
    return [k for k,ok in checks.items() if not ok]


def _apply_review(rows, fixture, cards):
    by_id = {r['id']:r for r in rows}
    deep = {c['id']:c for c in cards}
    errors = {}
    for original in fixture['baseline']['rows']:
        key, review = original['id'], original['review']
        row = by_id[key]
        card = deep.get(review.get('case_ref'), {})
        refs = card.get('sources') or review.get('sources', [])
        day, public = review.get('event_date'), review.get('public_report_date')
        public_ref = next((ref for ref in refs if ref['role'] in ('action','signal_and_action')
                           and ref.get('date')==public and historical_screen._doc(ref.get('url'))),None)
        if ((card and (not card['validated'] or card['action_date']!=day or card['public_report_date']!=public))
                or (review.get('case_ref') and not card) or not public_ref
                or not historical_screen._date(public)
                or (day and (not historical_screen._date(day) or day>public))):
            errors[key] = 'Нельзя связать пересмотренную хронологию с датированным сообщением.'
            continue
        cutoff = date.fromisoformat(row['cutoff'])
        row.update(action_date=day, action_date_kind=review['date_kind'],action_public_date=public,
                   lag_to_public_days=(date.fromisoformat(public)-cutoff).days,
                   lag_to_action_days=(date.fromisoformat(day)-cutoff).days if day else None,
                   public_action=card.get('public_action') or review.get('finding') or row['public_action'],
                   date_basis=card.get('basis_of_action_date') or review.get('finding'),
                   sources=refs)
        row['urls']['public_confirmation'] = public_ref['url']
        if review.get('intent_at_cutoff') == 'prior_private_discussion_disclosed_later':
            row['later_disclosed_discussions'] = [event for event in card.get('timeline', [])
                if historical_screen._date(event.get('date')) and event['date'] < row['cutoff']]
            row['preannouncement']['note'] = card['interpretation']
    return errors


def build(directory=ROOT):
    directory = Path(directory)
    with (directory/'historical_inputs.json').open(encoding='utf-8') as stream:
        inputs = json.load(stream, object_pairs_hook=historical_screen._unique)
    replays = {r['id']:policy_replay(r) for r in inputs}
    predictions_digest = digest(replays)
    # Only now open outcomes, the compact cross-check and illustrative case cards.
    raw = historical_screen.run(directory)
    atlas_raw = (directory/'atlas_data.json').read_bytes()
    compact = json.loads(atlas_raw)['compact']
    history = compact['history']
    canonical = quality_history.build(history)
    rows = [_row(r, replays[r['id']]) for r in raw['groups']['company']['rows']]
    admit_unique_events(rows)
    eligible = [r for r in rows if r['inclusion']=='eligible']
    answered = [r for r in eligible if r['strict']['prediction'] is not None]
    methods = dict(strict_reconstruction=rates(eligible,total=len(rows)),
                   always_continue_same_cases=rates(answered,'always_continue'),
                   always_continue_all=rates(eligible,'always_continue',total=len(rows)),
                   policy_replay=rates(eligible,'policy_replay',total=len(rows)))
    # No 'system' field for a missing prediction. bench12 distinguishes it from
    # a stored null (abstention) and requires a separately dated prediction_ref.
    archive = bench12.evaluate([dict(id=r['id'],source=r['urls']['signal'],
        evidence_at=r['evidence_date'],cutoff=r['cutoff'],decision_source=r['urls']['action'],
        human=r['outcome'],decision_at=r['internal_decision_date'],**{
            k:r['prior_archive'][k] for k in ('prediction_ref','predicted_at')})
        for r in eligible])
    deep_path = directory/'fixtures'/'quality_company_cases.json'
    fixture = json.loads(deep_path.read_text(encoding='utf-8'),object_pairs_hook=historical_screen._unique) if deep_path.is_file() else {}
    deep, validation = validate_deep(fixture,{r['id']:r for r in rows})
    alignment = _review_alignment(fixture,raw,sha256(atlas_raw).hexdigest(),rows)
    validation['baseline_match'] = not alignment
    validation['baseline_discrepancies'] = alignment
    validation['chronology_errors'] = _apply_review(rows,fixture,deep) if not alignment else {}
    validation['valid'] = validation['valid'] and not alignment and not validation['chronology_errors']
    duplicate = quality_history.build(dict(history,company=history['company']+history['company'][:1]))
    counts = dict(Counter(r['preannouncement']['status'] for r in eligible))
    groups = _groups(eligible,'company')
    leave_one = [dict(omitted=row['name'],**paired_comparison([r for r in eligible if r['company']!=row['name']]))
                 for row in groups]
    paired = paired_comparison(eligible)
    journal = _journal(compact,canonical,raw,rows)
    journal['case_fixture'] = 'fixtures/quality_company_cases.json'
    journal['case_fixture_sha256'] = sha256(deep_path.read_bytes()).hexdigest() if deep_path.is_file() else None
    summary = dict(**methods,methods=methods,paired=paired,archived_pre_event_predictions=archive['eligible'],
                   raw=len(rows),eligible=len(eligible),excluded=len(rows)-len(eligible),
                   public_confirmations=len([r for r in eligible if r['action_public_date']]),
                   known_internal_dates=sum(r['internal_decision_date'] is not None for r in eligible))
    controls = dict(by_company=groups,by_action_type=_groups(eligible,'action_type'),
                    sensitivity=_sensitivity(rows,eligible),leave_one_company_out=leave_one,
                    leakage=dict(counts=counts, exact_intent_cases=[r['id'] for r in eligible if r['preannouncement']['status']=='explicit'],
                                 broader_intent_cases=[r['id'] for r in eligible if r['preannouncement']['status']=='broader'],
                                 conditional_cases=[r['id'] for r in eligible if r['preannouncement']['status']=='conditional'],
                                 later_disclosed_prior_discussions=[r['id'] for r in eligible if r['later_disclosed_discussions']]),
                    periods=dict(journal=_periods(eligible,'lag_to_journal_days'),
                                 public_confirmation=_periods(eligible,'lag_to_public_days'),
                                 documented_action=_periods(eligible,'lag_to_action_days'),
                                 internal_lead=None,
                                 meaning='От среза до указанной публикации или документированного действия. Для GAN точный день действия неизвестен. Для сроков внутреннего решения данных нет.'),
                    duplicate_check=dict(injected=1 if history['company'] else 0,
                        added_eligible=duplicate['eligible']-canonical['eligible'],
                        added_matched=duplicate['matched']-canonical['matched'],
                        rejected=duplicate['excluded']-canonical['excluded'],
                        observed_excluded_ids=[r['id'] for r in rows if any('duplicate_event' in x for x in r['exclusion'])]),
                    archive_audit=archive, policy_inputs=dict(engine='decision_policy_v2.evaluate',
                        cutoff_rule='Дата сигнала не позднее среза. Политика получает только документированные для её схемы признаки.',
                        projection='Датированные бинарные отметки сохранены в хеше входа. Метод MCDA не принимает их как шкалы полезности. В каждом вызове metrics={} и context={}, в контракте досье нет проверенных строк клинических таблиц.',
                        full_pipeline='Реальный валидатор run_evidence.validate_packet отклоняет архивный AS-OF без материала, захваченного к срезу. Полный запуск оркестра на этих событиях не выполнен.',
                        replayed_eligible=sum(r['policy_replay']['method'] is not None for r in eligible),
                        as_of_archive_admitted=sum(r['policy_replay']['as_of_archive_admitted'] for r in eligible),
                        prelabel_result_digest=predictions_digest),
                    deep_case_validation=validation)
    return dict(schema=SCHEMA, summary=summary, rows=rows, deep_cases=deep, controls=controls,
                source_journal=journal, limitations=[
                    'Ручная ретроспективная подборка известных событий с разными горизонтами и показаниями. Одна строка соответствует одной программе и одному выбранному шагу. Шаг не обязательно был первым после среза.',
                    'Направления означают продвижение заявки либо сворачивание конкретной программы или рыночного маршрута. Совпадение с действием компании само по себе не подтверждает медицинскую или коммерческую правоту.',
                    'В исходном пакете есть датированные ссылки и отметки основных точек. Снимков, захваченных к историческому срезу, и зафиксированных в тот момент ответов для этих программ нет. Повтор действующей политики выполнен сейчас; профессиональный архивный режим AS-OF проверяет более строгий допуск.',
                    'Строгое правило читает только бинарные отметки. Политика MCDA требует обоснованных шкал и адресных подтверждений для маршрута. Направление фактического действия компании не выводится из ранга маршрута.',
                    'Публичная дата означает дату найденного сообщения. Первенство публикации и момент внутреннего решения не установлены. Для GSK и Pfizer день получения заявок известен из отдельных писем FDA, опубликованных позднее.',
                    'Доля совпадений рассчитана среди данных ответов, охват среди допустимых событий. Публичные планы спонсоров, корреляция внутри компаний и отбор по известным исходам ограничивают интерпретацию интервалов и парного теста.',
                    'Для оценки опережения нужны заранее зарегистрированная программа и горизонт, независимый временной архив входов и хеш датированного ответа до объявления действия. Для сравнения с внутренним решением требуется отдельно датированная запись компании.'])


if __name__ == '__main__':
    print(json.dumps(build(),ensure_ascii=False,indent=2,allow_nan=False))
