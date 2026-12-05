"""Operator-only, non-persistent blind sheet comparison, never expert authentication.

Distribute only the blank CSV for the corresponding code and the common source index.
No enrolment, credential minting, outbound requests, dossier writes or automatic clearance.
"""
from collections import Counter
from pathlib import Path
import csv
import hashlib
import io
import json

PANEL=Path(__file__).with_name('blind_routes_panel.json')
PIN='9d7ccd47b20304beb9d014a49279a227d3b9f6abc3bc555e337fd86c925860ab'
CHOICES={
 'request_expert':'Запросить экспертизу из-за недостатка оснований',
 'defer_route':'Отложить маршрут из-за подтверждённого препятствия',
 'defer_pending_expert':'Отложить до проверки отрицательного свидетельства',
 'defer_route_under_scenario':'Отложить при указанных экономических предпосылках',
 'shortlist_for_review':'Включить в предварительный отбор для проверки',
 'abstain':'Не могу оценить, исключить из сравнения'}
ROUTES={'license_import':'Лицензия и импорт','license_local_manufacture':'Лицензия и местный выпуск',
        'contract_manufacture':'Контрактное производство','own_development':'Собственная разработка'}
RUBRIC=('Какой следующий шаг обоснован по данному маршруту в РФ на замороженных материалах? '
        'Компания, площадка и горизонт не конкретизированы. Оцените идентичность, клиническую применимость, '
        'регистрацию, права, производство, рынок, конкурентов и экономику. Не подменяйте отсутствие данных запретом. '
        'Выберите один код, не давая рекомендаций по лечению или безусловному инвестированию.')
INSTRUCTIONS=('Передайте разным рецензентам по одному пустому файлу, единый список источников, вопрос и коды. '
 'Не показывайте им результаты системы и чужие ответы. В CSV UTF-8 разделитель — точка с запятой. '
 'Заполняйте только decision и same_packet. Укажите yes, если изучен тот же набор документов с указанными '
 'хешами, либо no, если версия или область различается. Оставьте оба поля пустыми при пропуске. '
 'Не вводите имена или контакты. Для повторного анализа загрузите оба файла заново.')
LIMIT=('Независимость людей, подлинность их ответов и доступ к тем же снимкам подтверждает организатор. '
 'Идентификаторы в CSV различают назначения, но не удостоверяют личность. Совпадение следующего шага '
 'не подтверждает правильность, клиническую пользу или выбор инвестиционной стратегии.')
COLS=('version','reviewer_id','item','asset_id','drug','nct','territory','route','manifest','decision','same_packet')

def _hash(b):
    return hashlib.sha256(b).hexdigest()

def _get():
    raw=PANEL.read_bytes()
    if _hash(raw)!=PIN:
        raise ValueError('Версия панели изменилась. Необходимо заново проверить пакет.')
    panel=json.loads(raw)
    from export_rights import denied_hashes
    blocked=denied_hashes()
    if any(s['sha256'] in blocked for x in panel['source_index'] for s in x['sources']):
        raise ValueError('Источник из замороженной панели отозван. Требуется новый пакет.')
    return panel

def _assign(panel,version,role):
    who='R-'+role+'-'+_hash((version+'|'+role).encode())[:10]
    index={x['asset_id']:x for x in panel['source_index']}
    result={}
    for case in panel['items']:
        a=index[case['asset_id']]
        uid='I-'+_hash((who+'|'+a['asset_id']+'|'+case['route']).encode())[:18]
        fixed=[version,who,uid,a['asset_id'],a['name'],a['nct'],panel['territory'],case['route'],a['manifest']]
        result[uid]=(fixed,(a['asset_id'],case['route']))
    if len(result)!=24:
        raise ValueError('Нарушена структура панели.')
    return who,result

def _blank(expected):
    out=io.StringIO(newline='')
    writer=csv.writer(out,delimiter=';',lineterminator='\r\n')
    writer.writerow(COLS)
    for uid in sorted(expected):
        writer.writerow(expected[uid][0]+['',''])
    return '\ufeff'+out.getvalue()

def _parse(text,expected,role):
    if not isinstance(text,str) or len(text)>19500 or '\x00' in text:
        raise ValueError('Ожидается один CSV назначения '+role+' в UTF-8.')
    if text=='':
        return {}
    seen=set()
    entries={}
    try:
        reader=csv.reader(io.StringIO(text.removeprefix('\ufeff'),newline=''),delimiter=';',strict=True)
        if tuple(next(reader,[]))!=COLS:
            raise ValueError('Неизвестная структура CSV '+role+'. Сохраните заголовок и разделитель ;')
        for row in reader:
            if not row: continue
            if len(row)!=len(COLS) or row[2] not in expected or row[2] in seen:
                raise ValueError('Неверная версия, назначение, структура или повтор строки CSV '+role+'.')
            fixed,key=expected[row[2]]
            if row[:-2]!=fixed:
                raise ValueError('Изменён пакет, идентификатор рецензента или область CSV '+role+'.')
            seen.add(row[2])
            action,attest=(x.strip() for x in row[-2:])
            if not action and not attest: continue
            if attest not in ('yes','no') or (action not in CHOICES and not (attest=='no' and not action)):
                raise ValueError('Проверьте decision и same_packet в CSV '+role+', строка '+str(reader.line_num)+'.')
            entries[key]=action if attest=='yes' else 'different_packet'
    except csv.Error as err:
        raise ValueError('Повреждён CSV '+role+'.') from err
    if seen!=set(expected):
        raise ValueError('Нужно сохранить все 24 строки CSV '+role+'. Для пропуска оставьте ответ пустым.')
    return entries

def _fraction(n,d):
    return n/d if d else None

def _kappa(pairs):
    if not pairs: return None
    x,y=map(Counter,zip(*pairs))
    n=len(pairs)
    chance=sum(x[k]*y[k] for k in x)
    return _fraction(n*sum(a==b for a,b in pairs)-chance,n*n-chance)

def _eligible(x):
    return x in CHOICES and x!='abstain'

def _compare(panel,a,b):
    rows=[]
    names={x['asset_id']:x['name'] for x in panel['source_index']}
    for case in panel['items']:
        key=case['asset_id'],case['route']
        x,y=a.get(key),b.get(key)
        machine=case['full'][0] if len(set(case['full']))==1 else None
        if 'different_packet' in (x,y): status='different_packet'
        elif 'abstain' in (x,y): status='abstained'
        elif None in (x,y): status='missing'
        elif x!=y: status='disagreement'
        elif machine is None: status='mixed_policies'
        elif machine==x: status='match'
        else: status='mismatch'
        rows.append(dict(asset_id=key[0],name=names[key[0]],route=key[1],a=x,b=y,machine=machine,
                         status=status,match=(status=='match') if status in ('match','mismatch') else None))
    human=[(r['a'],r['b']) for r in rows if _eligible(r['a']) and _eligible(r['b'])]
    compared=[(r['a'],r['machine']) for r in rows if r['match'] is not None]
    substantive=[(x,y) for x,y in compared if 'request_expert' not in (x,y)]
    consensus=sum(x==y for x,y in human)
    matches=sum(x==y for x,y in compared)
    summary=dict(total=len(rows),rated_a=sum(_eligible(x) for x in a.values()),rated_b=sum(_eligible(x) for x in b.values()),
       submitted_a=len(a),submitted_b=len(b),paired=len(human),disagreements=len(human)-consensus,
       consensus=consensus,comparable=len(compared),matches=matches,agreement=_fraction(matches,len(compared)),
       human_agreement=_fraction(consensus,len(human)),kappa=_kappa(human),machine_kappa=_kappa(compared),
       classified=len(substantive),classified_agreement=_fraction(sum(x==y for x,y in substantive),len(substantive)),
       machine_requests=sum(r['machine']=='request_expert' for r in rows),
       status_counts=dict(Counter(r['status'] for r in rows)),
       confusion=[dict(human=x,machine=y,count=n) for (x,y),n in sorted(Counter(compared).items())])
    return summary,rows

def dispatch(body):
    if not isinstance(body,dict) or not set(body)<=set('AB'):
        raise ValueError('Допустимы только назначения A и B.')
    panel=_get()
    version='BR1-'+_hash(json.dumps([PIN,COLS,CHOICES,ROUTES,RUBRIC],ensure_ascii=False).encode())[:24]
    reviewers={};templates={};votes={}
    for role in 'AB':
        reviewers[role],expected=_assign(panel,version,role)
        templates[role]=_blank(expected)
        votes[role]=_parse(body.get(role,''),expected,role)
    summary,rows=_compare(panel,votes['A'],votes['B'])
    return dict(version=version,templates=templates,reviewers=reviewers,choices=CHOICES,routes=ROUTES,
                rubric=RUBRIC,instructions=INSTRUCTIONS,limit=LIMIT,source_index=panel['source_index'],
                summary=summary,rows=rows,panel_sha256=PIN,run_sha256=panel['input_sha256'],
                definition='Единица — препарат и маршрут. Одна пара учитывается один раз. Пять политик с лимитом 20 '
                 'должны совпасть. Сравниваются только совпавшие ответы двух рецензентов по одному пакету. '
                 'Запрос эксперта — отдельная категория действия. Пропуски, отказ от оценки, другой пакет и '
                 'спор исключаются. Каппа Коэна между экспертами не определена при нулевом знаменателе.')
