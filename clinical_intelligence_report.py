"""Escaped scientific report shared by ordinary exports and offline case dossiers."""
from html import escape
import json

LABELS={
 'proportion':'Доля, Wilson','exact_proportion':'Доля, Clopper–Pearson',
 'risk_treatment':'Доля в первой группе','risk_control':'Доля в группе сравнения',
 'risk_difference':'Разность долей','risk_ratio':'Относительный риск','odds_ratio':'Отношение шансов',
 'ratio':'Опубликованное отношение','number_needed':'NNT / NNH',
 'relative_risk_reduction':'Относительное снижение риска',
 'survival_difference':'Разность вероятностей выживания',
}
PERCENT={'proportion','exact_proportion','risk_treatment','risk_control','risk_difference',
         'relative_risk_reduction','survival_difference'}


def e(value):
    return escape(str(value if value is not None else 'не установлено'),quote=True)


def number(value,percent=False,unit=None):
    if type(value) not in (int,float):
        return e(value)
    return ('%.4g' % (value*100 if percent else value))+(' '+(unit or '%') if percent else '')


def _interval(value,percent=False,unit=None):
    interval=value.get('ci')
    if not interval:
        return 'интервал не вычислен'
    kind=value.get('interval_type')
    title='Байесовский интервал' if kind=='credible_interval' else 'Прогностический интервал' if kind=='prediction_interval' else 'ДИ'
    level=value.get('ci_level')
    if type(level) in (float,int):title=number(level,True)+' '+title
    return title+' '+number(interval[0],percent,unit)+' … '+number(interval[1],percent,unit)


def _source(source):
    url=source.get('url') or ''
    label=e(source.get('locator'))
    link='<a href="'+e(url)+'" rel="noreferrer">'+label+'</a>' if url.startswith('https://') else label
    return link+' · '+e(source.get('date'))


def _context_value(field):
    if field.get('status') == 'unknown':
        return 'не указано в структурированном входе'
    value=field.get('value')
    translations={'participant_proportion':'доля участников (тип наблюдения)',
                  'censored_event_accounting':'учёт событий с цензурированием',
                  'first_arm_over_second_arm':'первая группа относительно второй'}
    if isinstance(value,str):
        return e(translations.get(value,value))
    if isinstance(value,list):
        return e('; '.join(str(item) for item in value))
    if isinstance(value,dict):
        return e(json.dumps(value,ensure_ascii=False))
    return e(value)


def _effect_context(contract):
    from clinical_effect_context import build_effect_context
    context=build_effect_context(contract)
    if not context['entries']:
        return ''
    out=['<details class="clinical-effect-context" data-contract-hash="'+e(context['input_contract_hash'])+'">',
         '<summary>К какому клиническому вопросу относятся результаты · '+str(len(context['entries']))+' записей</summary>',
         '<p>Здесь показано, для кого, какой схемы, исхода и срока получен результат. '
         'Отсутствующее поле означает пробел в структурированном входе; содержание статьи этим не оценено. '
         'Наличие полей само по себе не подтверждает сопоставимость исследований или достоверность эффекта.</p>']
    for entry in context['entries']:
        dimensions=entry['dimensions']
        endpoint=dimensions['endpoint'].get('value') or 'исход не указан'
        treatment=dimensions['treatment'].get('value')
        title=str(entry.get('study') or 'исследование не указано')+' · '+str(endpoint)
        if treatment:title+=' · '+str(treatment)
        out.append('<details data-claim-id="'+e(entry['claim_id'])+'"><summary>'+e(title)+'</summary><dl>')
        for field in dimensions.values():
            out.append('<dt>'+e(field['label'])+'</dt><dd>'+_context_value(field)+'</dd>')
        out.append('</dl>')
        if entry['attribution_scope']=='regimen':
            out.append('<p>Результат относится к схеме целиком; отдельный вклад компонента здесь не установлен.</p>')
        if 'calendar_date_is_not_followup_horizon' in entry['interpretation_flags']:
            out.append('<p>Указана календарная дата. Она не устанавливает длительность наблюдения.</p>')
        if 'alignment_flag_is_not_estimand_description' in entry['interpretation_flags']:
            out.append('<p>Технический признак согласованности не заменяет описание оцениваемого эффекта.</p>')
        if entry['study_context']:
            out.append('<p>Общее описание исследования; применимость этих характеристик к конкретному исходу требует проверки.</p><dl>')
            for key,field in entry['study_context'].items():
                label={'endpoint_assessor':'Оценщик, указанный для исследования','line_of_therapy':'Линия лечения',
                       'biomarker':'Биомаркер','cohort_limitations':'Ограничения когорты'}.get(key,key)
                out.append('<dt>'+e(label)+'</dt><dd>'+_context_value(field)+'</dd>')
            out.append('</dl>')
        out.append('<p><small>'+_source(entry['source'])+'</small></p></details>')
    if context['research_questions']:
        out.append('<p><b>Что уточнить в первоисточниках</b></p><ul>')
        for question in context['research_questions']:
            out.append('<li>'+e(question['question'])+'</li>')
        out.append('</ul>')
    out.append('</details>')
    return ''.join(out)


def render(contract):
    if not contract:
        return ''
    from clinical_intelligence import validate_contract
    validity=validate_contract(contract,recompute=True)
    if validity.get('valid') is not True:
        return '<h3>Научный разбор</h3><p>Контракт доказательств не прошёл проверку. Расчёты не допущены.</p>'
    out=['<section class="clinical-intelligence"><h3>Научный и количественный разбор</h3>',
         '<p>Опубликованные наблюдения и воспроизводимые вычисления приведены раздельно. '
         'Результаты относятся к указанным группам, популяциям и срокам. '
         'Численные данные требуют оценки клинической значимости и риска смещения.</p>']
    out.append(_effect_context(contract))
    claims={c['id']:c for c in contract.get('claims',[])}
    out.append('<details><summary>Опубликованные наблюдения · '+str(len(claims))+'</summary>')
    for c in claims.values():
        v=c.get('value') or {}
        title=v.get('endpoint') or c.get('kind')
        arms=v.get('arm') or ' / '.join(str(v[k]) for k in ('candidate_arm','other_arm') if v.get(k))
        if c['kind'] in {'endpoint_proportion','safety_counts'}:
            value=str(v.get('events'))+' / '+str(v.get('total'))+' участников'
        elif c['kind']=='contrast':
            value=str(v.get('measure'))+' '+str(v.get('estimate'))+'; '+str(v.get('ci_pct'))+'% ДИ '+str(v.get('ci_low'))+' … '+str(v.get('ci_high'))
        elif c['kind']=='published_endpoint':
            point=v.get('value')
            value=str(v.get('statistic') or v.get('metric') or '')+' '+str(point if point is not None else 'не установлено')+' '+str(v.get('unit') or '')
            interval=v.get('ci95')
            if not interval and v.get('dispersion')=='CONFIDENCE_INTERVAL':
                interval=[v.get('ci_low'),v.get('ci_high')]
            if interval:
                level=v.get('ci_level',.95 if v.get('ci95') else None)
                value+='; '+(str(100*level)+'% ' if type(level) in (float,int) else '')+'ДИ '+str(interval[0])+' … '+str(interval[1])
            qualifiers=v.get('qualifiers') or []
            if qualifiers:value+='; '+('; '.join(qualifiers) if isinstance(qualifiers,list) else str(qualifiers))
        else:
            value=json.dumps(v,ensure_ascii=False)
        attribution={'candidate':'кандидат','regimen':'схема целиком','comparator':'группа сравнения'}.get(c['scope'],c['scope'])
        out.append('<p><b>'+e(c['study'])+' · '+e(title)+'</b> · '+e(arms)+' · '+e(attribution)+'<br>'+e(value)+
                   '<br><small>'+e(v.get('analysis_set') or c['population'])+' · '+e(v.get('timeframe'))+
                   ' · '+_source(c['source'])+'</small></p>')
    out.append('</details><h4>Воспроизводимые вычисления</h4>')
    for calc in contract.get('calculations',[]):
        deps=[claims[i] for i in calc.get('input_claim_ids',[]) if i in claims]
        endpoints=list(dict.fromkeys(str((c.get('value') or {}).get('endpoint')) for c in deps))
        result=calc.get('result') or {}
        out.append('<details><summary>'+e(' / '.join(endpoints))+' · '+e(calc.get('method'))+'</summary>')
        if calc.get('status')!='calculated':
            out.append('<p>Расчёт не выполнен: '+e('; '.join(result.get('reason_codes') or []))+'.</p>')
        else:
            out.append('<table><thead><tr><th>Показатель</th><th>Оценка</th><th>Интервал и условие</th></tr></thead><tbody>')
            for key,estimate in (result.get('estimates') or {}).items():
                if not isinstance(estimate,dict):
                    continue
                absent=estimate.get('status') in {'abstained','not_estimable'}
                unit='п.п.' if key in {'risk_difference','survival_difference'} else None
                value='не оценено' if absent else number(estimate.get('value'),key in PERCENT,unit)
                detail=e('; '.join(estimate.get('reason_codes') or [])) if absent else _interval(estimate,key in PERCENT,unit)
                if key=='number_needed' and not absent:
                    detail=e(estimate.get('kind'))+'; '+detail
                    if estimate.get('ci_branches'):
                        detail+='; множество интервалов: '+e(json.dumps(estimate['ci_branches'],ensure_ascii=False))
                out.append('<tr><td>'+e(LABELS.get(key,key))+'</td><td>'+value+'</td><td>'+detail+'</td></tr>')
            out.append('</tbody></table>')
        for limitation in result.get('limitations',[]):
            out.append('<p><small>'+e(limitation)+'</small></p>')
        for dep in deps:
            out.append('<p><small>'+_source(dep['source'])+'</small></p>')
        out.append('</details>')
    if not contract.get('calculations'):
        out.append('<p>Для безопасного расчёта недостаточно допустимых исходных данных.</p>')
    plan=contract.get('criterion_research') or {}
    out.append('<details><summary>Данные для 12 портфельных критериев</summary>')
    for criterion in plan.get('criteria',[]):
        states={'missing':'необходимые данные отсутствуют','partial':'часть входов подтверждена',
                'documented_inputs':'входы документированы; шкала оценки требуется отдельно'}
        out.append('<p><b>'+e(criterion['label'])+'</b> · '+e(states.get(criterion['status'],criterion['status']))+'</p>')
        for item in criterion.get('inputs',[]):
            if item.get('status')=='missing':
                out.append('<p>Получить: '+e(item['label'])+'. Метод: '+e(item.get('method'))+'.</p>')
    out.append('</details><details><summary>Ограничения и следующий поиск</summary>')
    for gap in contract.get('gaps',[]):
        out.append('<p>'+e(gap['reason'])+'</p>')
    for task in plan.get('tasks',[]):
        out.append('<p><b>'+e(task['endpoint'])+'</b> · '+e(task.get('public_query'))+'</p>')
    out.append('</details></section>')
    return ''.join(out)
