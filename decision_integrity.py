"""Second-pass, cross-domain checks using an explicit conservative name crosswalk."""
import re
def cross_name(name):
    stripped=re.sub(r'(?i) (?:injectable product|s\.c\. injection)$','',name)
    key=re.sub(r'(?i)^(?:high-dose|low-dose)\s+','',stripped)
    key=re.sub(r'(?i)\s+[0-9]+(?:\.[0-9]+)?\s*(?:mg|mcg|µg|g|ml)$','',key)
    return {'trastuzumab deruxtecan':'fam-trastuzumab deruxtecan-nxki','cemiplimab':'cemiplimab-rwlc','enfortumab vedotin':'enfortumab vedotin-ejfv'}.get(key.casefold(),key)
def reconcile(a):
    from decision_hub import trace
    t=a['triage']; k=t['study']
    best=next((c for c in a['clinical'] if c['nct']==k),None)
    m=best['metrics'] if best else {}
    reg=a['industry']['regulatory']['metrics'].get('fda_matches')
    match=bool(reg)
    alias=cross_name(a['name'])
    if alias!=a['name']:
        a['industry']['regulatory']['review']+=' При поиске использовано связанное название «'+alias+'». Не подтверждает ту же дозировку, форму, комбинацию или показание.'
    a['checks'].append(dict(stage='Идентичность заявки',passed=match and alias==a['name'],text='Проверено название «'+alias+'». '+('Есть связь с заявкой в США. Сверить форму и показание.' if match else 'Отсутствие совпадения не доказывает новизну.')))
    linked=any(k in p.get('matched_ncts',[]) for p in a['papers'].get('papers',[]))
    a['checks'].append(dict(stage='Статья и выбранный протокол',passed=linked,text=('Совпадает идентификатор '+k+'. Статья не считается независимой репликацией.' if linked else 'Прямая связь статьи с выбранным протоколом не установлена.')))
    if t['bucket']=='license' and match and alias!=a['name'] and not any(v.get('event')=='regulatory' for v in a['inputs']):
        t.update(bucket='review',title='Сверить форму и показание',why='Связанное название в США требует сверки формы, показания и источника решения регулятора.')
    if t['bucket']=='early' and (match or not linked or (m.get('comparative_analyses') and not m.get('nominal_p_lt_005'))):
        t.update(bucket='watch',title='Наблюдать',why=('Есть заявка по связанному названию в США. Уточнить, в чём новизна показания.' if match else 'Нет публикации, связанной именно с выбранным протоколом.' if not linked else 'В извлечённом сравнении первичной точки нет номинального p < 0,05. Дождаться подтверждающих данных, не считать доказательством пользы.'))
    elif t['bucket']=='review' and match:
        t.update(title='Сверить клиническое применение',why='В США есть заявка по связанному названию. Сопоставить показание, режим и зарегистрированную форму. Для оценки клинической значимости проверить направление эффекта и границу гипотезы.')
    if t['bucket'] in ('review','license','combo','early'):
        t['why']+=' '+k+' · '+(' / '.join((best or {}).get('conditions',[])[:2]) or 'сверить показание')+'.'
    if t['bucket']=='watch' and k and k not in t['why']:t['why']+=' '+k+'.'
    if not best and not a['clinical']:t['confidence']='Нет связанной клинической выборки.'
    a['checks'].append(dict(stage='Интерпретация эффекта',passed=False,text='Знак эффекта зависит от направления исхода, референсной группы, гипотезы и поправок. Приоритет проверки не доказывает превосходство.'))
    a['trace']=trace(a)
    return a
