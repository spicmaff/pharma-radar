"""Self-contained printable portfolio report. Only public evidence and explicitly marked assumptions."""
from html import escape
import re
from decision_hub import VERSION,ledger,readpath
from query_engine import read
# These labels describe the next portfolio review. The persisted routing decision is retained.
ACTION_GROUPS = {
 'review': {'label':'Оценить клинические данные', 'description':'Клинический эксперт проверяет величину эффекта, безопасность и применимость к показанию. Для уже зарегистрированного средства он также сверяет форму и режим.'},
 'license': {'label':'Проверить права на лицензию', 'description':'Регуляторное решение служит поводом проверить одобренное показание, территорию прав и доступность лицензии в России.'},
 'combo': {'label':'Разобрать комбинацию', 'description':'Опубликовано сравнение схем лечения. Нужно установить, какие компоненты и последовательности различаются между группами.'},
 'early': {'label':'Проверить ранний сигнал', 'description':'В фазе I или II найдены численный исход, данные безопасности и связанная статья. Следующий шаг — проверить первоисточник и искать независимое подтверждение.'},
 'watch': {'label':'Наблюдать', 'description':'Кандидат остаётся в наблюдении. Основание в строке показывает, каких данных по этой группе или показанию пока не хватает для углублённого разбора.'},
 'hold': {'label':'Приостановить разбор', 'description':'Приостанавливается оценка кандидата для этого показания. Причиной может быть остановка всех связанных исследований, роль только в группе контроля или регуляторное ограничение.'},
 'resolve': {'label':'Уточнить данные о кандидате', 'description':'До оценки эффекта нужно установить состав, роль в исследовании или проверить подлинность записи и расхождения источников. В строке указано, что именно требует сверки.'},
}
_ACTION_NEXT = {
 'review':'Проверить направление, размер и доверительный интервал эффекта, а также риски для выбранной когорты.',
 'license':'Сверить одобренную форму и показание. Запросить у правообладателя подтверждение территории и доступности прав в РФ.',
 'combo':'Сверить состав групп и найти сравнение, в котором можно выделить вклад этого компонента.',
 'early':'Сверить исход и безопасность в первичной публикации. Искать независимое подтверждение для той же когорты.',
 'watch':'Вернуться к разбору при публикации недостающих данных для этой группы и показания.',
 'hold':'Вернуться к разбору после появления нового основания для того же показания.',
 'resolve':'Сверить название, состав вмешательства и роль кандидата с карточкой реестра.',
}
def action_guide(record):
 t=record.get('triage',record)
 if t.get('action_code')=='verify_protocol_status':
  return {'label':'Проверить подлинность и статус протокола',
          'reason':t.get('why') or 'В описании реестра исследование названо примером протокола.',
          'next':t.get('next_step') or 'Запросить у исследовательского центра или спонсора датированное подтверждение проведения исследования и набора по этому NCT.'}
 bucket=t.get('bucket','')
 reason=(t.get('why') or '').casefold()
 context=record.get('context') or {}
 label=ACTION_GROUPS.get(bucket,{}).get('label',t.get('title') or 'Открыть основание')
 step=_ACTION_NEXT.get(bucket,'Открыть досье и сверить исходную запись.')
 if bucket=='hold':
  if context.get('stopped') or reason.startswith(('в реестре указана причина остановки','все связанные протоколы остановлены')):
   step='Вернуться к оценке при датированном возобновлении исследования или появлении независимого подтверждения в этой когорте.'
  elif context.get('comparator') or 'это контроль' in reason or 'групп' in reason and 'только' in reason and 'контрол' in reason:
   step='Сохранить как препарат сравнения. Возобновить оценку кандидата при появлении протокола с его собственной экспериментальной группой.'
  elif 'отказ' in reason or 'отзыв' in reason:
   step='Сверить причину отказа или отзыва. Пересмотреть дело при новом решении для той же территории и показания.'
 elif bucket=='review' and ('связанно' in reason or 'форму и показание' in reason):
  step='Сопоставить показание, зарегистрированную форму и режим с исследованием, затем оценить клиническую значимость эффекта.'
 elif bucket=='resolve' and 'противореч' in reason:
  step='Сверить расходящиеся сведения с первоисточниками и повторить оценку после устранения противоречия.'
 elif bucket in ('resolve','watch') and 'отдельной когорты' in reason:
  step='Найти первичный исход и состав групп именно для запрошенного показания.'
 elif bucket=='watch' and 'регуляторн' in reason:
  step='Проверить статус заявки при следующем решении регулятора по этому показанию.'
 elif bucket=='watch' and 'таблиц' in reason and 'сопоставить' in reason:
  step='Связать строки опубликованной таблицы с экспериментальной группой этого кандидата.'
 elif bucket=='watch' and 'схем' in reason:
  step='При появлении отдельного сравнения проверить вклад кандидата в схему лечения.'
 elif bucket=='watch' and ('знаменател' in reason or 'безопасности' in reason):
  step='Сопоставить группы, доверительный интервал эффекта и число участников при оценке безопасности.'
 detail=(t.get('why') or '').strip()
 first=detail.partition('. ')[0]
 if first and not first.endswith(('.', '!', '?')):first+='.'
 return {'label':label,'reason':first,'next':step}

def e(v):return escape(str(v if v is not None else '—'))
def n(v):return '—' if v is None else f'{v:,.1f}'.replace(',',' ').replace('.',',')
def url(s):
 u=s.get('url') or '';title=e(s.get('title') or s.get('label') or u)
 return f'<a href="{e(u)}" rel="noreferrer">{title}</a>' if u.startswith('https://') else title
def block(title,a):
 return '<h3>'+e(title)+'</h3><p>'+e(a.get('text'))+'</p><aside>'+e(a.get('review'))+'</aside>'+' · '.join(url(v) for v in a.get('sources',[]))
def registry_observation_block(c):
 obs=c.get('registry_observations') or {}
 if not obs:
  return ''
 out=['<details><summary>Опубликованные группы и даты реестра</summary><p>'+e(obs.get('scope_note'))+'</p>']
 if obs.get('availability_note'):
  out.append('<p>'+e(obs['availability_note'])+'</p>')
 for row in obs.get('display_rows',[]):
  path=row.get('source_path')
  base=obs.get('source_url') or ''
  link=url(dict(url=base+('?tab=results' if path and path.startswith('resultsSection.') else ''), title=path)) if path and base else ''
  out.append('<p>'+e(row['text'])+('<br><small>'+link+'</small>' if link else '')+'</p>')
 return ''.join(out)+'</details>'

def scoped_evidence(a):
 evidence=a.get('evidence')
 if not evidence:
  return '<aside>Архивная карточка. Привязка оценок к группам кандидата в этой версии не проверялась. Ниже сохранены исходные формулировки.</aside>'
 out=['<h3>Доказательства по показаниям</h3>']
 for study in evidence['studies']:
  cohort=study.get('cohort') or {}
  out.append('<p><b>'+e(study['nct'])+'</b> · '+e(' / '.join(study['indications']))+' · '+e(study['role'])+'</p>')
  if cohort.get('criteria'):
   out.append('<details><summary>Критерии когорты</summary><p>'+e(cohort['criteria'])+'</p></details>')
  if study['why_stopped']:
   out.append('<p>Причина остановки по реестру · '+e(study['why_stopped'])+'</p>')
 for claim in evidence['claims']:
  value=claim['value']
  if claim['kind']=='contrast':
   desc=('Сравнение схем' if claim['scope']=='regimen' else 'Сравнение с участием кандидата')+' · '+str(value['endpoint'])
   group_labels=[g['label']+' ('+', '.join(g['members'])+')' for g in value.get('groups',[])]
   desc+=' · '+(' / '.join(group_labels) or str(value['candidate_arm'])+' / '+str(value['other_arm']))
   desc+=' · '+str(value['measure'] or 'тип не указан')+' '+str(value['estimate'] if value['estimate'] is not None else 'нет оценки')
   if value['interval_valid']:
    desc+=' ('+str(value['ci_pct'])+'% ДИ '+str(value['ci_low'])+' … '+str(value['ci_high'])+')'
  elif claim['kind']=='safety_counts':
   desc={'regimen':'Схема','candidate':'Кандидат','comparator':'Группа сравнения'}[claim['scope']]+' · '+str(value['arm'])+' · серьёзные нежелательные явления у '+str(value['affected'])+' из '+str(value['at_risk'])+' участников'+(' · '+value['timeframe'] if value.get('timeframe') else '')
  else:
   desc='Альтернатива в РФ · '+str(value['name'])+' · '+str(value['applies_if'])
  out.append('<p>'+e(claim['study'])+' · '+e(desc)+'</p>')
  for group in value.get('groups', []):
   detail=next((v for v in (group.get('description'),group.get('result_description')) if v and v.get('status')=='observed'),None)
   if detail:
    out.append('<details><summary>'+e(group['label'])+' · описание группы</summary><p>'+e(detail['text'])+'</p><small>'+e(detail['source_path'])+(' · фрагмент' if detail.get('truncated') else '')+'</small></details>')
  for source in claim.get('sources',[claim['source']]):
   out.append('<small>'+url(dict(url=source['url'],title=source['locator']))+' · '+e(source['date'])+'</small> ')
 if not evidence['claims']:
  out.append('<p>Для этого выпуска сравнение, безопасность и российская альтернатива с проверяемой привязкой пока не извлечены.</p>')
 for case in a['economics'].get('indication_cases', []):
  out.append('<h3>Сценарий по показанию в РФ · '+e(case['trial_id'])+'</h3><p>'+e(case['cohort'])+'</p>')
  annual=case['scenario']['annual']
  out.append('<p>Условный календарный расчёт за '+e(case['scenario']['year'])+' г. · '+n(annual['starts'])+
             ' начавших лечение · '+n(annual['packs'])+' эквивалента упаковки · '+n(annual['revenue_rub'])+' ₽.</p>')
  out.append('<aside>Для подтверждённого прогноза нужны '+e(', '.join(case['forecast']['missing']))+'.</aside>')
  out.append('<details><summary>Помесячный расчёт и единицы</summary><table><tr><th>Месяц</th><th>Новые пациенты</th><th>На лечении</th><th>Таблетки</th><th>Экв. упаковки</th><th>Условная выручка, ₽</th></tr>')
  for row in case['scenario']['monthly']:
   out.append('<tr><td>'+e(row['month'])+'</td>'+''.join('<td>'+n(row[k])+'</td>' for k in ('starts','active','tablets','packs','revenue_rub'))+'</tr>')
  out.append('</table></details>')
 out.append('<p><b>Основной риск.</b> '+e(a['triage'].get('risk'))+'</p>')
 return ''.join(out)

def criterion_coverage(a):
 v=a.get('metric_coverage')
 if not v:
  from decision_metric_coverage import describe
  v=describe(a)
 valid=v['scored_count']-v['legacy_score_count']
 out=['<h3>Протокол, наблюдения и оценки стратегий</h3>',
      '<p>Полнота протокола · '+n(a['triage'].get('depth'))+' / 100. Опорное исследование · '+e(v.get('focus') or 'не указано')+'.</p>']
 if v.get('scope_available'):
  out.append('<p>Сравнений с доверительным интервалом для препарата · '+e(v['candidate_contrasts'])+
             '. Групп препарата с числителем и знаменателем серьёзных нежелательных явлений · '+e(v['candidate_safety_groups'])+'.</p>')
 else:
  out.append('<p>Привязка клинических наблюдений к группе препарата в опорном протоколе не подтверждена.</p>')
 status=(a.get('papers') or {}).get('status')
 text=paper_count({'literature_status':status,'papers':v['papers_total']})
 if status not in PAPER_STATES and v.get('focus'):
  text+='. С проверяемой датой и номером опорного исследования · '+str(v['focus_papers'])
 out.append('<p>'+e(text)+'.</p>')
 out.append('<p><b>Критерии с обоснованным баллом · '+e(valid)+' из '+e(v['criteria_total'])+'</b>. Подтверждённые факты есть по '+e(v['documented_criteria'])+
            ' направлениям. Для балла стратегии нужны проверенные данные по показанию и правило перевода в шкалу 0–100.</p>')
 if v['legacy_score_count']:
  out.append('<p>В прежней версии сохранено баллов без документированной шкалы · '+e(v['legacy_score_count'])+'.</p>')
 states={'documented':'Факт подтверждён','context':'Сведения для проверки','missing':'Нет необходимых данных','scored':'Оценено по шкале','legacy_score':'Балл прежнего расчёта'}
 out.append('<details><summary>Обоснование по каждому критерию</summary>')
 for row in v.get('criteria', []):
  out.append('<p><b>'+e(row['label'])+'</b> · '+e(states.get(row['state'],row['state']))+
             (' · '+e(row['score'])+' / 100' if row.get('score') is not None else '')+'</p><p>'+e(row['reason'])+'</p>')
 return ''.join(out)+'</details>'


def handoff(a):
 f=a.get('research_scope')
 if not f:
  return '<p>В этой версии отдельный журнал переданного показания, когорты и ограничений отсутствует.</p>'
 q=f.get('query') or {}
 out=['<details><summary>Что передавалось между модулями</summary><p>'+e(q.get('question'))+'</p><p>'+
      e((f.get('candidate') or {}).get('name'))+' · '+e(q.get('indication') or q.get('filter_text') or 'без фильтра по показанию')+
      ' · '+e(q.get('start'))+' — '+e(q.get('end'))+' · '+e(' / '.join(q.get('countries') or []))+' · '+e(q.get('mode'))+'</p>']
 if q.get('terms'):
  out.append('<p>Термины поиска · '+e(' / '.join(q['terms']))+'</p>')
 for nct,conditions in (f.get('study_conditions') or {}).items():
  out.append('<p>'+e(nct)+' · '+e(' / '.join(conditions) or 'показание не указано')+'</p>')
 for v in f.get('sources',[]):
  out.append('<p>'+url(dict(url=v.get('url'),title=v.get('source') or v.get('nct'))) + ' · '+e(v.get('event_id') or v.get('source_record_id'))+
             ' · '+e(v.get('date'))+' · '+e(v.get('source_version') or 'версия не указана')+'</p>')
 out.append('<p>Исключено по области запроса · '+e(len(f.get('excluded') or []))+'.</p>')
 for v in f.get('unknowns',[]):
  out.append('<p>'+e(v.get('nct') or '')+' '+e(v['text'])+'</p>')
 return ''.join(out)+'</details>'


PAPER_STATES={'skipped':'Поиск статей пропущен','unavailable':'Источники статей не ответили',
              'invalid':'Запрос статей требует уточнения','unresolved_identity':'Название для поиска статей не подтверждено',
              'bounded_empty':'В просмотренной части выдачи совпадений нет','partial':'Поиск статей частично выполнен',
              'registry_only':'Статьи связаны только с протоколом'}

def paper_count(row):
 status=row.get('literature_status')
 label=PAPER_STATES.get(status)
 if label and row.get('papers'):label+=' · в досье '+str(row['papers'])
 if not label:label='Публикаций · '+str(row.get('papers',0))
 if row.get('literature_limited') and status!='bounded_empty':label+=' · охват ограничен'
 return label

def bibliography(papers):
 h=papers.get('search')
 out=[]
 if not h:
  out.append('<p>'+('Поиск статей в этом выпуске пропущен.' if papers.get('status')=='skipped'
             else 'Число просмотренных записей и границы поиска по этапам в журнале этой версии отсутствуют.')+'</p>')
 else:
  lim=h.get('limits') or {}
  out.append('<p>'+('FAST' if h.get('mode')=='fast' else 'Полный поиск')+' · публикации по '+e(h.get('cutoff'))+'. '+
             ('Запланированные этапы завершены в пределах лимитов.' if h.get('complete') else 'Охват неполный.')+(' Выдача ограничена.' if h.get('truncated') else '')+'</p>')
  out.append('<p>'+('На всю группу' if h.get('scope')=='batch' else 'По кандидату')+' · запросов '+e(h.get('requests'))+
             ', просмотрено записей '+e(h.get('screened'))+'. Для кандидата отобрано '+e(h.get('matched'))+', отклонено '+e(h.get('rejected'))+'.</p>')
  out.append('<p>Лимиты · запросов '+e(lim.get('max_requests'))+', записей '+e(lim.get('max_records'))+', время '+e(lim.get('deadline_s'))+' с.</p>')
  for stage in h.get('stages',[]):
   label={'registry':'По номерам протоколов','product_condition':'По препарату и показанию','protocol_fulltext':'Сверка номера протокола в полном тексте'}.get(stage.get('stage'),stage.get('stage'))
   out.append('<p>'+e(label)+' · '+e(stage.get('provider'))+' · '+e(stage.get('status'))+' · просмотрено '+e(stage.get('screened'))+'</p>')
 relations={'primary_candidate':'Возможный первичный отчёт','secondary':'Вторичный анализ','review':'Обзор','protocol_associated':'Связь по протоколу','candidate_context':'Контекст кандидата'}
 for row in papers.get('papers',[]):
  relation=relations.get(row.get('relationship')) or row.get('evidence') or row.get('limits') or ''
  out.append('<p>'+url(row)+' · '+e(row.get('date'))+' · '+e(relation)+'</p>')
  if row.get('outcome_signal')=='explicit_negative':
   out.append('<p>В тексте отмечен возможный отрицательный результат. Требуется сверка с первичным исходом.</p>')
 if papers.get('protocol_papers'):
  out.append('<p>Только по номеру протокола · '+e(len(papers['protocol_papers']))+'. Прямая связь с препаратом не подтверждена.</p>')
  types={'preprint':'Препринт','conference_abstract':'Тезисы конференции','journal_article':'Журнальная статья'}
  for row in papers['protocol_papers']:
   ident='PMID '+str(row['pmid']) if row.get('pmid') else 'DOI '+str(row['doi']) if row.get('doi') else ''
   meta=[types.get(row.get('source_type'),row.get('source_label')),row.get('date'),', '.join(row.get('matched_ncts') or []),ident,row.get('locator')]
   out.append('<p>'+url(dict(row,title=row.get('title') or row.get('label') or ident or 'Источник'))+
              '<br><small>'+' · '.join(e(v) for v in meta if v and isinstance(v,str))+'</small></p>')
 return ''.join(out)


def issuance_counts(question,state):
 """Count the distinct units actually recorded by search and by completed dossiers."""
 items=question.get('items')
 if not isinstance(items,list):
  items=None
 recorded=state.get('records')
 rows=len(items) if items is not None else (recorded if type(recorded) is int and recorded>=0 else None)
 ids=None
 source=items if items is not None else question.get('event_ledger')
 if isinstance(source,list) and (source or rows==0) and all(
       isinstance(r,dict) and isinstance(r.get('event_id'),str) and r['event_id'].strip() for r in source):
  ids=len({r['event_id'] for r in source})
 nct=re.compile(r'NCT[0-9]{8}')
 def valid(v):
  return isinstance(v,str) and nct.fullmatch(v) is not None
 search_protocols=None
 if items is not None and all(isinstance(r,dict) and
       (valid(r.get('nct')) or (not r.get('nct') and r.get('event')=='regulatory')) for r in items):
  search_protocols=len({r['nct'] for r in items if r.get('nct')})
 dossiers=state.get('rows')
 dossier_protocols=None
 if state.get('state') in ('done','partial') and isinstance(dossiers,list) and state.get('done',len(dossiers))==len(dossiers) and all(
       isinstance(r,dict) and isinstance(r.get('ncts'),list) and all(valid(v) for v in r['ncts']) for r in dossiers):
  dossier_protocols=len({v for r in dossiers for v in r['ncts']})
 return dict(event_rows=rows,unique_events=ids,search_protocols=search_protocols,dossier_protocols=dossier_protocols)


def issuance_summary(counts):
 labels=(('event_rows','Строк выдачи по типам продукта'),('unique_events','Уникальных событий'),
         ('search_protocols','Исследований в выдаче (NCT)'),('dossier_protocols','Исследований в готовых досье (NCT)'))
 values=[label+' · '+e(counts[key]) for key,label in labels if counts.get(key) is not None]
 if not values:return ''
 note=' Одно событие может попасть в несколько строк, если в нём представлены разные типы продуктов.'
 if any(counts.get(k) is None for k,_ in labels):note+=' Часть счётчиков отсутствует в сохранённых данных.'
 return '<p>'+'. '.join(values)+'.</p><p>'+note.strip()+'</p>'


def protocol_panel(a):
 checks=(a.get('research_scope') or {}).get('protocol_checks') or {}
 out=[]
 for nct,v in checks.items():
  if not isinstance(v,dict) or v.get('status')!='needs_verification':continue
  mark=[m.get('text') for m in v.get('markers',[]) if isinstance(m,dict) and m.get('text')]
  status=v.get('registry_status')
  status_text={'RECRUITING':'объявлен набор (RECRUITING)','NOT_YET_RECRUITING':'набор ещё не начат (NOT_YET_RECRUITING)',
               'ACTIVE_NOT_RECRUITING':'исследование продолжается без набора (ACTIVE_NOT_RECRUITING)','COMPLETED':'завершено (COMPLETED)',
               'SUSPENDED':'приостановлено (SUSPENDED)','TERMINATED':'остановлено (TERMINATED)','WITHDRAWN':'отозвано (WITHDRAWN)'}.get(status,status or 'не указан')
  out.append('<aside><b>Подлинность протокола требует проверки</b><p>'+e(nct)+' · статус в реестре '+e(status_text)+
             ('. Версия записи от '+e(v['record_version']) if v.get('record_version') else '')+'.</p>')
  out.append('<p>'+e(v.get('message') or 'До подтверждения источника доступна только регистрационная запись.')+'</p>')
  if mark:
   out.append('<p>Формулировка источника · '+', '.join('«'+e(t)+'»' for t in mark)+'.</p>')
  out.append('<p><b>Следующий шаг.</b> '+e(v.get('next_step') or 'Запросить у исследовательского центра или спонсора датированное подтверждение проведения исследования и набора по этому NCT.')+'</p>')
  if v.get('condition'):
   out.append('<p><b>Условие пересмотра.</b> '+e(v['condition'])+'</p>')
  out.append('<p>'+url(dict(url=v.get('source_url'),title='ClinicalTrials.gov · статус набора и описание исследования'))+'</p></aside>')
 return ''.join(out)

def execution(x):
 from ask_runtime import public
 model=public(x)['model']
 status={'used':'локальная '+model['label']+' участвовала','failed':'вызов локальной модели завершился ошибкой',
         'unavailable':'локальная модель была недоступна','not_used':'модель не вызывалась','pending':'запрос обрабатывается',
         'unknown_legacy':('в архиве указана '+str(x['model'])+'. ' if x.get('model') else '')+'для этого архива нет полного журнала вызовов'}
 out=['<p><b>Как выполнен запрос</b> · Модули Python. '+e(status.get(model['state'],model['state']))+'.</p>']
 q=x.get('params') or {}
 kinds={'cell':'клеточные продукты','molecule':'лекарственные молекулы','antibody':'антитела'}
 specific={'small_molecule':'только малые молекулы','antibody':'только антитела'}.get((x.get('query_spec') or {}).get('product_scope'))
 out.append('<p>События · '+e(q.get('start'))+' — '+e(q.get('end'))+' · '+e(' / '.join(q.get('countries') or []))+
            ' · '+e(specific or ', '.join(kinds.get(k,k) for k in q.get('kinds') or []))+'</p>')
 if model.get('loaded_model'):
  out.append('<p>'+e(model['backend'])+' · '+e(model['loaded_model'])+'</p>')
 for call in model.get('calls') or []:
  stage={'query_term':'выделение темы','dossier_sections':'выбор разделов досье'}.get(call.get('stage'),call.get('stage'))
  status={'used':'получен ответ','failed':'ошибка','unavailable':'модель недоступна'}.get(call.get('status'),call.get('status'))
  out.append('<p>'+e(stage)+' · '+e(status)+' · '+e(call.get('elapsed_ms'))+' мс'+
             (' · вход '+e(call['input_tokens'])+' ток.' if call.get('input_tokens') is not None else '')+
             (' · выход '+e(call['output_tokens'])+' ток.' if call.get('output_tokens') is not None else '')+'</p>')
 source_states={'ok':'загрузка завершена','partial':'частичный охват','no_live_adapter':'прямой поиск не подключён','unavailable':'источник недоступен','skipped':'поиск пропущен'}
 if x.get('source_coverage'):
  out.append('<details><summary>Охват источников до отбора по кандидату</summary>')
  for row in x['source_coverage']:
   name='Локальные снимки' if row.get('source')=='local_snapshots' else row.get('source') or 'Другие регуляторные события'
   out.append('<p>'+e(name)+' · '+e(' / '.join(row.get('countries') or [row.get('country') or '']))+' · '+
              e(source_states.get(row.get('status'),row.get('status')))+(' · загружено '+e(row['loaded']) if row.get('loaded') is not None else '')+'</p>')
  out.append('</details>')
 return ''.join(out)


def research_depth(a):
 from scientific_source_export import clinical_status
 context=clinical_status(a)
 if context['present'] and not context['valid']:
  return '<h3>Научный контекст</h3><p>'+e(context['reason'])+'</p>'
 plan=a.get('research_plan') or {}
 q=a.get('quantitative_analysis') or {}
 out=[]
 if plan:
  tools={'quantitative_analysis':'Расчёт показателей','focused_literature':'Поиск публикаций по кандидату','registry_archive':'Сохранённая версия реестра','regulatory_label':'Маркировка FDA','eu_registry':'Европейский реестр','local_planner':'Выбор следующей проверки'}
  statuses={'found':'найдено','not_found':'совпадений нет','unavailable':'источник не ответил','completed':'завершено','limited':'охват ограничен','skipped':'пропущено','selected':'выбрано моделью','fallback':'порядок определён правилами','used':'выполнен','failed':'ошибка','ok':'проверено','partial':'частично'}
  out.append('<h3>Как исследовали досье · '+e(str(plan.get('mode','')).upper())+'</h3><p>'+e((plan.get('stop') or {}).get('text'))+'</p>')
  for step in plan.get('steps',[]):
   tool=step.get('tool');status=step.get('status');res=step.get('result') or {}
   details=[step.get('goal'),step.get('nct')]
   if step.get('executed') is False:details.append('Нового обращения к источнику не было.')
   if res.get('new_refs') is not None:details.append('Новых ссылок · '+str(res['new_refs']))
   if res.get('requests') is not None:details.append('Запросов · '+str(res['requests']))
   out.append('<p><b>'+e(tools.get(tool,tool))+'</b> · '+e(statuses.get(status,status))+' · '+e(step.get('elapsed_ms'))+' мс. '+e(' · '.join(v for v in details if v))+
              (' · '+url(dict(url=res['source_url'],title='Источник')) if res.get('source_url') else '')+'</p>')
  model=plan.get('model') or {};calls=model.get('calls') or []
  if calls:
   out.append('<p>Локальная модель '+e(model.get('name'))+' · успешных вызовов '+str(sum(c.get('status')=='used' for c in calls))+' из '+str(len(calls))+'.</p>')
   for call in calls:
    nums=[f'{call[k]} {t}' for k,t in [('input_tokens','токенов на входе'),('output_tokens','токенов на выходе'),('elapsed_ms','мс')] if call.get(k) is not None]
    out.append('<p>'+e(statuses.get(call.get('status'),call.get('status')))+' · '+e(' · '.join(nums))+'</p>')
  else:out.append('<p>На этапе углубления модель не вызывалась.</p>')
  for gap in plan.get('remaining',[]):out.append('<p>Осталось проверить · '+e(gap.get('text'))+'</p>')
 if q:
  out.append('<h3>Клинические расчёты и сроки пересмотра</h3>')
  clinical=q.get('clinical') or {}
  def source(value):
   return ' · '+url(dict(url=value.get('url'),title=value.get('locator') or 'Источник')) if isinstance(value,dict) and value.get('url') else ''
  for risk in clinical.get('risks',[]):
   iv=' … '.join(n(z) for z in risk.get('ci95',[]))
   out.append('<p>Серьёзные нежелательные явления · '+e(risk.get('arm'))+' · '+e(risk.get('affected'))+' из '+e(risk.get('at_risk'))+' ('+n(risk.get('percent'))+'%, 95% ДИ '+e(iv)+'%). '+e(risk.get('timeframe'))+source(risk.get('source'))+'</p>')
  for diff in clinical.get('differences',[]):
   iv=' … '.join(n(z) for z in diff.get('ci95_pp',[]))
   out.append('<p>Разность рисков · '+e(diff.get('candidate_arm'))+' и '+e(diff.get('other_arm'))+' · '+n(diff.get('difference_pp'))+' п.п. (95% ДИ '+e(iv)+' п.п.). '+e(diff.get('timeframe'))+source(next(iter(diff.get('sources') or []),{}))+'</p>')
  for case in clinical.get('design_scenarios',[]):
   out.append('<p>Если бы у всех '+e(case.get('assumed_evaluable'))+' полностью наблюдаемых участников было '+e(case.get('assumed_events'))+' событий, верхняя односторонняя граница 95% составила бы '+n(case.get('upper95_percent'))+'%. Число событий для этого расчёта в реестре '+('не указано' if case.get('observed_events') is None else e(case['observed_events']))+'.'+source(case.get('source'))+'</p>')
  for record in clinical.get('protocols',[]):
   facts=[]
   if record.get('enrollment') is not None:facts.append(('Включено' if record.get('enrollment_type')=='ACTUAL' else 'План включения')+' · '+str(record['enrollment'])+' для всего протокола')
   for k,label in [('primary_completion','Сбор данных по первичной точке'),('study_completion','Сбор всех данных')]:
    milestone=record.get(k) or {}
    if milestone.get('date'):facts.append(label+' · '+milestone['date']+' ('+('фактически' if milestone.get('type')=='ACTUAL' else 'план спонсора')+')')
   if facts:out.append('<p>'+url(dict(url=record['source']['url'],title=record['nct']))+' · '+e(' · '.join(facts))+'</p>')
  economy=q.get('economics') or {}
  for v in (economy.get('quantities') or [])+(economy.get('scenarios') or []):
   out.append('<p>'+e(v.get('label'))+' · '+n(v.get('value'))+' '+e(v.get('unit'))+' · '+e(v.get('assumption') or ' '.join(v.get('assumptions') or []))+source(v.get('source') or next(iter(v.get('sources') or []),{}))+'</p>')
  revisit=q.get('revisit') or {}
  if revisit.get('text'):out.append('<p><b>Когда вернуться к оценке</b> · '+e(revisit['text'])+(' '+e(revisit['milestone']['date'])+' · '+e(revisit.get('meaning')) if revisit.get('milestone') else '')+'</p>')
  forecast=economy.get('forecast') or {}
  if forecast:out.append('<p>Прогноз выручки РФ · '+('нет проверенной оценки' if forecast.get('revenue_rub') is None else n(forecast['revenue_rub'])+' ₽')+'. Господдержка · '+('сумма не установлена' if forecast.get('funding_rub') is None else n(forecast['funding_rub'])+' ₽')+'.</p>')
  for gap in q.get('gaps',[]):out.append('<p>'+e(gap)+'</p>')
 return ''.join(out)

def research_inventory(i,x,s):
 from source_inventory import inventory
 from deep_research_handoff import _brief
 data=inventory(i);out=['<details><summary>Источники и охват поиска</summary><p>'+e(data['limits'])+'</p>']
 for group,title in [('local','В проекте'),('sources','В каталогах первоисточников')]:
  out.append('<h3>'+title+'</h3>')
  for r in data[group]:
   value=str(r['count']) if r.get('count') is not None else 'Число не установлено'
   out.append('<p><b>'+e(r['label'])+'</b> · '+e(value)+' '+e(r['unit'])+' · '+e(r.get('scope'))+' · '+e(r.get('as_of'))+'. '+e(r.get('limit') or '')+' '+(url(dict(url=r['url'],title='Источник')) if str(r.get('url')).startswith('https://') else '')+'</p>')
 out.append('</details>')
 h=_brief(x,s)
 out.append('<details><summary>Задание для Deep Research · '+str(h['source_count'])+' публичных ссылок</summary><p>В Work откройте Deep research в меню «+» или Plugins. Скопируйте задание и запустите исследование вручную.</p><pre style="white-space:pre-wrap">'+e(h['markdown'])+'</pre></details>')
 return ''.join(out)

def corporate_forecast(a,*,query_level=False):
 """Separate the source-bound corporate forecast from clinical and MCDA scores."""
 value=a.get('decision_forecast')
 if not value:return ''
 from historical_forecast_runtime import verify_card,verify_query
 if not (verify_query(a) if query_level else verify_card(a))['valid']:
  return '<aside>Прогноз корпоративного действия требует повторной проверки исходных документов.</aside>'
 prediction=value.get('corporate_prediction') or {}
 target=prediction.get('target') or {}
 action={'advance':'Продолжение программы','stop':'Остановка программы'}.get(prediction.get('action'),'Недостаточно оснований для прогноза')
 out=['<section class="corporate-forecast"><h3>Корпоративное действие · '+e(action)+'</h3>']
 out.append('<p>Научный срез · '+e(value.get('cutoff'))+'. Дата выполнения · '+e(value.get('generated_at'))+'.</p>')
 if target.get('company_name'):
  horizon=target.get('horizon') or {}
  out.append('<p>'+e(target['company_name'])+' · '+e(target.get('asset_name'))+' · '+e(target.get('indication_name'))+
             '. Горизонт · '+e(horizon.get('start'))+' — '+e(horizon.get('end'))+'.</p>')
 if prediction.get('action') is not None:
  out.append('<p>Основание: проверяемое заявление компании о намерении. Это простая модель по объявленному плану; точность и вероятность исполнения не установлены.</p>')
 else:
  out.append('<p>Для оценки нужны конкретная компания, действие, горизонт и доступные к выбранной дате документы. Клинический эффект и стратегический балл не заменяют эти сведения.</p>')
 if (value.get('ordinary_binding') or {}).get('pending_obligations'):
  out.append('<p>Условия о компании, действии и горизонте сохранены, но ещё не проверены для этого прогноза.</p>')
 scenarios=(value.get('scenario_sensitivity') or {}).get('scenarios') or []
 if isinstance(scenarios,list) and scenarios:
  changed=sum(s.get('differs_from_baseline') is True for s in scenarios)
  out.append('<p>Проверка зависимости от источников и условий: изменение вывода в '+e(changed)+' из '+e(len(scenarios))+' сценариев. Это чувствительность правила, а не вероятность исхода.</p>')
 out.append('</section>')
 return ''.join(out)

def query_forecast_report(x):
 """A terminal query can export its verified refusal without a fake dossier."""
 from historical_forecast_runtime import verify_query
 if not verify_query(x)['valid']:
  raise ValueError('Прогноз запроса требует повторной проверки исходных данных.')
 binding=x['decision_forecast'].get('ordinary_binding') or {}
 obligations=binding.get('scope_obligations') or {}
 out=['<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Pharma Radar · Разбор запроса</title><style>body{font:16px/1.48 system-ui;color:#eef2e8;background:#101715;margin:4% auto;max-width:1150px;padding:0 3%;overflow-wrap:anywhere}h1,h2{letter-spacing:-.035em}h1{font-size:42px}details{margin:20px 0}a{color:#dffc84}p{margin:8px 0}</style><main><b>ИЗВАРИНО ФАРМА / PHARMA RADAR</b><h1>Разбор запроса</h1><p>',e(x.get('question')),'</p>',
      corporate_forecast(x,query_level=True),'<p>Клинические досье не сформированы. ',e(x.get('summary')),'</p>']
 unresolved=obligations.get('unresolved') or []
 if unresolved:
  out.append('<details open><summary>Условия, требующие уточнения</summary>')
  for item in unresolved:out.append('<p>'+e(item.get('text'))+'</p>')
  out.append('</details>')
 tasks=obligations.get('analysis_obligations') or []
 if tasks:
  out.append('<details><summary>Сохранённые задачи исследования</summary>')
  for item in tasks:out.append('<p>'+e(item.get('text'))+'</p>')
  out.append('</details>')
 out.append('</main></html>')
 return dict(html=''.join(out),count=0,query_level=True)

def card(a,work=None):
 from scientific_source_export import clinical_status
 context=clinical_status(a)
 if context['present'] and not context['valid']:
  return ('<article class="clinical-context-invalid" id="a'+e(a.get('key'))+'"><h2>'+e(a.get('name'))+
          '</h2><h3>Досье требует пересборки</h3><p>'+e(context['reason'])+'</p></article>')
 t=a['triage'];p=a['policy'];eco=a['economics']
 guide=action_guide(a)
 out=[f'<article id="a{e(a["key"])}"><a href="#top">↑ К сравнению</a><h2>{e(a["name"])}</h2><h3>{e(guide["label"])}</h3><p><b>Основание.</b> {e(guide["reason"] or t["why"])}</p><p><b>Следующий шаг.</b> {e(guide["next"])}</p>']
 from execution_summary import render_execution_summary
 out.append(render_execution_summary(a))
 out.append(corporate_forecast(a))
 out.append(protocol_panel(a))
 if t.get('change_if') and t.get('action_code')!='verify_protocol_status':
  out.append('<p><b>Условие пересмотра.</b> '+e(t['change_if'])+'</p>')
 out.append('<details><summary>Формулировка исходного выпуска</summary><p>'+e(t['title'])+' · '+e(t['why'])+'</p></details>')
 out.extend(['<p>'+e(t['confidence'])+'</p><p>'+e(' · '.join(a['conditions']))+'</p>',criterion_coverage(a),handoff(a)])
 out.append(scoped_evidence(a))
 out.append(research_depth(a))
 from clinical_intelligence_report import render as render_science
 from scientific_source_export import clinical_contract_for_export, render_html as render_sources
 out.append(render_science(clinical_contract_for_export(a)))
 out.append(render_sources(a,include_unified=False))
 from unified_decision import render_html as render_unified
 out.append(render_unified(a.get('unified_decision')))
 from agent_research import render_html as render_agents
 out.append(render_agents(a.get('agent_research')))
 if a.get('commercial'):
  from commercial_bridge import render_html
  out.append(render_html(a['commercial']))
 if a.get('lab_runtime'):
  from lab_capabilities import render_html as render_lab
  out.append(render_lab(a['lab_runtime']))
 import review14
 rv=review14.review(a)
 out.append('<h3>Повторная проверка по правилам</h3><p>'+e(rv['summary'])+'</p>')
 for v in rv['findings']:out.append('<p><b>'+e(v['domain'])+'</b> · '+e(v['text'])+' '+e(v['action'])+'</p>')
 if work:
  out.append('<h3>План дополнительной проверки</h3><p>'+e(work['action'])+'</p><p>'+e(work['summary'])+'</p><p>'+e(work['swing'])+'</p><aside>'+e(' '.join(work['issues']))+'</aside>')
  out.append('<p>Проверка по правилам · '+e(work['code'][:12])+' · '+str(len(work['tasks']))+' шагов. Решение о запуске не выдано.</p>')
 for record in a['inputs']:
  mirrors=record.get('mirror_sources') or []
  if mirrors:
   product=record.get('product_identity') or {}
   identity=' · '.join(str(v) for v in (product.get('inn'),product.get('form')) if v)
   out.append('<h3>Публикации регулятора об одном решении</h3><p>'+e(identity)+'</p>')
   for source in mirrors:
    out.append('<p>'+url(dict(url=source['url'],title=source.get('raw_name') or source['source']))+
               ' · опубликовано '+e(source['date'])+' · '+e(source['source_record_id'])+'</p>')
   out.append('<p>Дата решения · '+e(record.get('effective_date') or 'не установлена')+'</p>')
  else:
   out.append(url(dict(url=record['url'],title=(record.get('nct') or record.get('name') or '')+' · '+(record.get('date') or '')))+' ')
 out.append('<h3>Стратегии · баллы для проверки</h3><p>'+e(p['text'])+' '+e(p['formula'])+'</p><table><tr><th>Сценарий</th><th>Балл</th><th>Охват весов</th><th>Границы</th><th>Ключевые веса</th></tr>')
 for s in p['scenarios']:
  top=sorted(s['weights'].items(),key=lambda t:-t[1])[:3]
  out.append('<tr><td>'+e(s['title'])+'</td><td>'+n(s['score'])+'</td><td>'+n(s['coverage'])+'%</td><td>'+n(s['low'])+'–'+n(s['high'])+'</td><td>'+e(' · '.join(p['labels'][k]+' '+n(v)+'%' for k,v in top))+'</td></tr>')
 out.append('</table><p>'+e(p['review'])+'</p>')
 for c in a['clinical']:
  if (c.get('protocol_integrity') or {}).get('status')!='needs_verification':
   out.append(block('Клиника · '+c['nct']+' · '+c['role'],c)+registry_observation_block(c))
 if a.get('gate'):
  g=a['gate'];out.append('<p>FAST · '+('Контроль' if g['audit'] else 'Углубление' if g['deep'] else 'Короткая проверка')+' · '+e(g['reason'])+'</p>')
 out.append(block('Литература',a['papers'])+bibliography(a['papers']))
 observations=a['papers'].get('reported_observations') or [v for paper in a['papers'].get('protocol_papers') or [] for v in paper.get('reported_observations') or []]
 if observations:out.append('<h3>Что сообщили авторы в публикации</h3>')
 for v in observations:
  out.append('<p><b>'+e(v['label'])+'</b> · '+e(v['numerator'])+' из '+e(v['denominator'])+' участников. '+e(v.get('population'))+' '+e(v.get('timepoint') or '')+' · '+e('Тезисы конференции' if v.get('source_type')=='conference_abstract' else v.get('source_type'))+' · '+e(v.get('date'))+' · '+url(dict(url=v['url'],title=v.get('source_locator') or v.get('doi') or 'Источник'))+'</p>')
 depth=(a['papers'].get('search') or {}).get('depth')
 if depth:
  out.append('<p>Поиск по кандидату · запросов '+e(depth.get('requests'))+' из '+e(depth.get('max_requests'))+', общих на группу '+e(depth.get('shared_requests'))+', прочитано страниц '+e(depth.get('pages'))+', из кэша '+e(depth.get('cache_hits'))+'. Остаток по отдельным выдачам · '+e(depth.get('remaining'))+'. Выдачи могут пересекаться.</p>')
 eu=a['industry'].get('eu_regulatory')
 if eu:out.append(block('Европейский реестр лекарств',eu))
 actions=(a.get('metric_coverage') or {}).get('regulatory_actions',[])
 if actions:
  out.append('<h3>Датированные решения FDA</h3>')
  for v in actions:
   out.append('<p>'+e(v['date'])+' · '+e(' + '.join(v['regimen']))+' · '+e(v['population'])+' · '+url(dict(url=v['source'].get('url'),title=v['source'].get('locator') or 'Решение FDA'))+'</p>')
 for k,title in [('competition','Альтернативы'),('rights','Права'),('regulatory','Регистрация в исходном выпуске' if actions else 'Регистрация'),('production','Производство')]:out.append(block(title,a['industry'][k]))
 out.append(block('Рынок РФ · сценарные допущения',eco))
 for v in eco.get('context',[]):out.append('<p>'+e(v['label'])+' · '+n(v['value'])+' '+e(v['unit'])+' · '+e(v['year'])+'. '+e(v['note'])+'</p>')
 out.append('<table><tr><th>Сценарий</th><th>Когорта</th><th>Доступ</th><th>Доля</th><th>Эпизоды</th><th>Объём</th><th>Цена ₽</th><th>Выручка ₽</th><th>Бюджет ₽</th></tr>')
 for r in eco.get('scenarios',[]):out.append('<tr><td>'+e(r['label'])+'</td>'+''.join('<td>'+n(r[k])+'</td>' for k in ('eligible','access','share','som','packs','price','revenue','budget'))+'</tr>')
 out.append('</table><h3>Условия проверки господдержки</h3><p>'+e(' '.join(eco.get('funding',{}).get('checks',[])))+'</p><h3>Повторная проверка</h3>')
 for v in a['checks']:out.append('<div>'+('✓ ' if v['passed'] else '○ ')+e(v['stage'])+' · '+e(v['text'])+'</div>')
 out.append('<p>Контрольная сумма · '+e(a['trace']['hash'])+'</p></article>')
 return ''.join(out)
def report(i):
 x=read(i)
 if x.get('state')=='done' and not x.get('items') and x.get('decision_forecast'):
  return query_forecast_report(x)
 d=ledger(i);s=readpath(d/'status.json')
 if s['state'] not in ('done','partial'):raise ValueError('Сравнение ещё не завершено.')
 o=['''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Pharma Radar · Портфельный разбор</title><style>body{font:16px/1.48 system-ui;color:#eef2e8;background:#101715;margin:4% auto;max-width:1150px;padding:0 3%;overflow-wrap:anywhere}h1,h2{letter-spacing:-.035em}h1{font-size:42px}h2{font-size:30px}aside{border-left:3px solid #a2c3f6;padding:10px;background:#1a2a27}a{color:#dffc84}h3{margin:22px 0 8px}article{padding:26px 0;border-top:2px solid #163335;margin-top:44px}table{width:100%;border-collapse:collapse;font-size:14px;display:block;overflow:auto}td,th{text-align:left;padding:9px;border-bottom:1px solid #b8cdcb}th{background:#153733;color:#fff}tr{break-inside:avoid}p{margin:8px 0}@media print{body{background:white;color:#19332f}a{color:#00675d}aside,th{background:#e8efeb;color:#19332f}article{break-before:page}table{font-size:10px;overflow:visible}td,th{padding:4px}}</style><main id="top"><b>ИЗВАРИНО ФАРМА / PHARMA RADAR</b><h1>Портфельный разбор</h1>''',e(x['question']),'<p>'+e(s['updated'])+' · '+str(s['done'])+' / '+str(s['total'])+' досье.</p><aside>Экспертный отбор. Различные формы и коды могут относиться к одному веществу. Эффект комбинации не присваивается отдельному препарату. Веса сценарные. Расчётные цены и когорты — примеры, пока их не заменили проверенными данными. Все решения о запуске требуют экспертизы.</aside>']
 o.append(issuance_summary(issuance_counts(x,s)))
 o.append(execution(x))
 o.append(research_inventory(i,x,s))
 if s.get('speed')=='fast':o.append('<p>FAST · углублённых проверок '+str(s.get('deep',0))+', из них контрольных '+str(s.get('audit',0))+'. На коротком пути внешняя проверка публикаций и отраслевых данных пропущена.</p>')
 if s.get('review_queue') is not None:
  queue=s['review_queue']
  o.append('<h2>Очередь на экспертный разбор</h2><p>Основание для разбора есть у '+e(queue['eligible'])+' из '+e(s['done'])+' позиций.</p>')
  for row in queue['selected']:
   o.append('<p><b>'+e(row['name'])+'</b> · '+e(row['title'])+' · '+e(row['why'])+'</p>')
 for feed in x.get('national14',[]):
  o.append('<details><summary>'+e(feed['source'])+' · '+e(len(feed['records']))+' исходных сообщений</summary><p>Состояние охвата · '+e(feed['status'])+'. В очередь включено проверенных записей · '+e(feed.get('queue_counts',{}).get('admitted',0))+'.</p>')
  for record in feed['records']:o.append('<p>'+e(record['date'])+' · '+url(record)+'</p>')
  o.append('</details>')
 if s.get('version') and s.get('version') != VERSION:
  o.append('<aside>Архивный порядок отбора из версии '+e(s['version'])+'.</aside>')
 for v in x.get('notes',[]):o.append('<p>'+e(v)+'</p>')
 o.append('<table><tr><th>Продукт</th><th>Действие</th><th>Фаза</th><th>Публикации</th><th>Полнота протокола / 100</th><th>Критерии стратегии</th><th>Основание и следующий шаг</th></tr>')
 for r in s['rows']:
  g=action_guide(r)
  flags=r.get('protocol_verification_ncts') or []
  v=r.get('metric_coverage')
  grades=(str(v['scored_count']-v['legacy_score_count'])+' из '+str(v['criteria_total'])+' с обоснованным баллом'
          if v else 'В архиве сохранено баллов · '+str(r.get('known',0))+' из 12')
  o.append('<tr><td><a href="#a'+e(r['key'])+'">'+e(r['name'])+'</a></td><td>'+e(g['label'])+('<br>Требует проверки протокол · '+e(', '.join(flags)) if flags else '')+'</td><td>'+e(r['phase'])+'</td><td>'+
           e(paper_count(r))+'</td><td>'+n(r['depth'])+'</td><td>'+e(grades)+'</td><td>'+e(g['reason'])+' '+e(g['next'])+'</td></tr>')
 o.append('</table>')
 for failure in s.get('failures', []):
  o.append('<p>Досье требует повтора · '+e(failure.get('name'))+' · '+e(failure.get('problem'))+'</p>')
 for skipped in s.get('excluded', []):
  o.append('<p>Исключено из продуктовой очереди · '+e(skipped.get('label'))+' · '+e(skipped.get('reason'))+'</p>')
 o.append('<p>Полнота протокола · запланированная первичная точка 15, рандомизация 15, контроль 10, числовой исход 20, сравнение 25, знаменатели безопасности 15. Не является вероятностью эффекта.</p>')
 import review12
 for r in s['rows']:
  a=readpath(d/(r['key']+'.json'))
  o.append(card(a,review12.attach(a,i)))
 # A srcdoc frame resolves fragment URLs against its parent document.
 # Keep export navigation inside the same report when a viewer embeds the HTML inline.
 frame_navigation="""<script>if(document.URL==='about:srcdoc'){
 document.addEventListener('click',function(event){
  const link=event.target.closest('a[href^="#"]');
  if(!link)return;
  const section=document.getElementById(link.hash.slice(1));
  if(section){event.preventDefault();section.scrollIntoView();section.setAttribute('tabindex','-1');section.focus({preventScroll:true});}
 });
}</script>"""
 return dict(html=''.join(o)+'</main>'+frame_navigation+'</html>',count=s['done'])
