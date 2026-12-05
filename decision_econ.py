"""Russian market screening. No live I/O. Candidate evidence never synthesized from demo assumptions."""
import re
from urllib.parse import quote

from indication_economics import indication_cases, unknown_forecast

DEMO={'LOW':('Низкий спрос',900,.4,.1,7,4,1,45000),
      'BASE':('Базовый спрос',1000,.6,.2,1,6,1,40000),
      'HIGH':('Высокий спрос',1200,.8,.25,1,8,1,35000)}
FIELDS=('eligible','access','share','launch','duration','packsPerMonth','price')
OPTIONAL=('payerPrice','publicShare','unitCost','fixed','upfront')
ROS='https://rosstat.gov.ru/storage/mediabank/Zdravooxran_2025.pdf#page=41'
MIN='https://static-0.minzdrav.gov.ru/system/attachments/attaches/000/'
AD=MIN+'055/537/original/'+quote('2021-3-2_НМИЦ_Алмазова.pdf')+'?1618912115=#page=4'
DM=MIN+'062/056/original/'+quote('2023-15-3_НМИЦ_эндокринологии.pdf')+'?1682062243=#page=9'
OB='https://futuredoc.minzdrav.gov.ru/news/predstavlena-statistika-rasprostranennosti-ozhireniya-v-rossii'
# The period described in a source can precede its release by years. File timestamps
# for AD and DM and the dated Minzdrav bulletin for OB delimit historical replay.
# The Rosstat volume was signed 26.12.2025 and is cited as accessed on 14.02.2026.
CONTEXT_PUBLIC_BY={ROS:'2026-02-14',AD:'2021-04-20',DM:'2023-04-21',OB:'2024-09-17'}
INC='Росстат, «Здравоохранение в России — 2025», табл. 2.9. Оба пола, все стадии. Нет фильтра по подтипу, линии или биомаркерам.'
CONTEXT=(
 (r'breast (?:cancer|carcinoma|neoplasm)|(?:рак\w*|карцином\w*|злокачественн\w* новообразовани\w*) молочн\w* желез|\bрмж\b','Рак молочной железы',85000,2024,'впервые выявленных случаев',ROS,INC),
 (r'lung (?:cancer|carcinoma|neoplasm)|рак\w* легк|\bnsclc\b|\bнмрл\b','Рак трахеи, бронхов и лёгкого',59900,2024,'впервые выявленных случаев',ROS,INC),
 (r'prostat(?:e|ic) (?:cancer|carcinoma|neoplasm)|(?:рак\w*|карцином\w*) предстательн\w* желез','Рак предстательной железы',66600,2024,'впервые выявленных случаев',ROS,'Росстат. Все стадии и подтипы.'),
 (r'pancrea\w* (?:cancer|carcinoma|neoplasm)|рак\w* поджелудочн','Рак поджелудочной железы',20900,2024,'впервые выявленных случаев',ROS,INC),
 (r'альцгеймер|alzheimer','Болезнь Альцгеймера',8831,2014,'зарегистрированный случай',AD,'Историческое число в протоколе НМИЦ им. Алмазова, с. 4. Авторы отмечают недоучёт. Не использовать как текущий рынок.'),
 (r'ожирен|obesit|obese','Ожирение · около',40000000,2024,'человек',OB,'Приблизительная публичная оценка, приведённая порталом Минздрава 17.09.2024. Методика и возрастные границы не указаны.'),
 (r'диабет\w* (?:второго|2|ii)|сд[- ]?2\b|type[ -]?(?:2|ii) diabetes|diabetes.{0,18}type[ -]?(?:2|ii)|t2dm','Сахарный диабет 2-го типа · около',4430000,2021,'человек на учёте',DM,'Федеральный регистр на 01.01.2021 в протоколе НМИЦ эндокринологии, с. 9. Исторический показатель.'))
OFFICIAL=(
 ('Росздравнадзор · сведения о реестре цен ЖНВЛП','https://roszdravnadzor.gov.ru/drugs/monitoringzhnvlp/faq/c1028'),
 ('Пример территориальной программы на 2026 год · только Калужская область','https://publication.pravo.gov.ru/document/4000202602160009?index=40'))
CHECKS=['Сверить регистрационную запись РФ, показание, форму, упаковку и дату с ГРЛС.',
        'Проверить действующую редакцию перечня ЖНВЛП и ценовую запись. Предельная цена не определяет чистую выручку.',
        'Подтвердить регион, категорию получателей, канал оплаты, тариф или условия программы на нужную дату.',
        'Найти лимит средств и документы фактической закупки или оплаты для этой когорты.']
def _context(name,conditions):
    words=conditions if isinstance(conditions,(tuple,list)) else [conditions]
    text=' '.join(str(t) for t in words if t).lower().replace('ё','е')
    fallback=False
    if text.strip() in ('','онкология','неврология','сигнал реестра','unknown','неизвестно'):
        fallback=True
        text={'capivasertib':'breast cancer','капивасертиб':'breast cancer','lecanemab':'alzheimer',
              'леканемаб':'alzheimer','donanemab':'alzheimer','донанемаб':'alzheimer'}.get(name.lower().strip(),name.lower())
    return [dict(label=label,value=value,year=year,unit=unit,url=url,note=note+(' Тематическое сопоставление по названию, показание требует проверки.' if fallback else ''),used_in_calculation=False)
            for pattern,label,value,year,unit,url,note in CONTEXT if re.search(pattern,text)]

def _validated(key,x):
    if x is None or x=='':return None
    if type(x) not in (float,int) or not 0<=x<=1e12:raise ValueError('Недопустимое значение '+key)
    if key in ('share','publicShare','access') and x>1:raise ValueError(key+' задаётся долей от 0 до 1')
    if key in ('horizon','duration','launch'):
        if int(x)!=x or not 1<=x<=600:raise ValueError('Нужно 1–600 целых месяцев для '+key)
        return int(x)
    if key=='packsPerMonth' and x<=0:raise ValueError('Объём за месяц должен быть положительным')
    return x

def _mul(*args):
    y=1.
    for x in args:
        if x is None:return None
        y*=x
    return y

def _compute(x):
    sam=_mul(x['eligible'],x['access'])
    rate=_mul(sam,x['share'],1/12)
    launch,duration=x['launch'],x['duration']
    months=max(0,13-launch) if launch else None
    som=_mul(rate,months)
    def sales(t):
        return _mul(rate,min(max(0,t-launch+1),duration),x['packsPerMonth']) if launch and duration else None
    packs=None if sales(1) is None else sum(sales(t) for t in range(1,13))
    revenue=_mul(packs,x['price'])
    budget=_mul(packs,x['payerPrice'],x['publicShare'])
    payback=None
    status='unknown'
    if revenue is not None and all(x[k] is not None for k in ('horizon','unitCost','fixed','upfront')):
        bal=-x['upfront']
        status='outside_horizon'
        if x['upfront']==0:payback,status=0,'no_upfront'
        else:
            for t in range(launch,x['horizon']+1):
                bal+=sales(t)*(x['price']-x['unitCost'])-x['fixed']
                if bal>=0:
                    payback,status=t,'recovered'
                    break
    return dict(tam=x['eligible'],sam=sam,som=som,packs=packs,revenue=revenue,budget=budget,
                payback_months=payback,payback_status=status)

def _scenario(key,values,cell):
    if not isinstance(values,dict) or set(values)-set(FIELDS+OPTIONAL+('horizon',)):raise ValueError('Проверьте поля сценария '+key)
    label,*defaults=DEMO[key]
    x={**dict.fromkeys(OPTIONAL),**dict(zip(FIELDS,defaults)), 'horizon':36}
    if cell:x.update(duration=1,packsPerMonth=1,price=None)
    x.update({k:_validated(k,v) for k,v in values.items()})
    y=_compute(x)
    missing=[k for k,v in x.items() if v is None]
    flags=['Условный расчёт']
    if y['budget'] is None:flags.append('Нет входов для расходов плательщика')
    if y['payback_status']=='unknown':flags.append('Недостаточно данных для окупаемости')
    if y['payback_status']=='outside_horizon':flags.append('Вложения не возвращаются в пределах горизонта')
    sensitivity=[]
    for k,tag,factor in [('price','Чистая цена',.10),('eligible','Когорта',.10),('share','Доля',.05),('launch','Срок запуска',1),('duration','Период',1)]:
        if x[k] is None:continue
        for s,sign in [(-1,'−'),(1,'+')]:
            if k in ('price','eligible'):v=x[k]*(1+s*factor);u='10%'
            elif k=='share':v=x[k]+s*factor;u='5 п. п.'
            else:v=x[k]+s;u='1 мес.'
            if k=='share' and not 0<=v<=1:continue
            if k in ('launch','duration') and (v<1 or v>600 or (cell and k=='duration')):continue
            if v>1e12:continue
            r=_compute({**x,k:v})
            sensitivity.append(dict(label=tag+' '+sign+u,key=k,value=v,revenue=r['revenue'],packs=r['packs'],
                delta=None if y['revenue'] is None else r['revenue']-y['revenue'],budget=r['budget'],payback_months=r['payback_months']))
    return dict(id=key,label=label,**x,**y,missing=missing,flags=flags,sensitivity=sensitivity,
                status='unresolved' if y['revenue'] is None else 'illustrative',edited=list(values),
                unit='условная единица' if cell else 'упаковка')

def conditional_analysis(economy, allowed_ncts, cutoff):
    """Report source-backed physical quantities and explicitly entered conditional balances."""
    from dossier_evidence import dated
    quantities, scenarios = [], []
    for case in economy.get('indication_cases', []):
        if (case.get('trial_id') not in allowed_ncts or case.get('as_of') != cutoff or
                case.get('jurisdiction') != 'RU' or not case.get('cohort')):
            continue
        product = case.get('product') or {}
        ref = next((s for s in case.get('sources',[]) if s.get('id') == product.get('source_id') and
                    s.get('locator') and s.get('url','').startswith('https://') and dated(s.get('date'),cutoff) and
                    dated(s.get('public_by',s.get('date')),cutoff)),None)
        daily, pack = product.get('tablets_per_day'), product.get('tablets_per_pack')
        if not ref or type(daily) not in (int,float) or type(pack) is not int or min(daily,pack) <= 0:
            continue
        scope = dict(study=case['trial_id'], population=case['cohort'], product=product['label'])
        assumption = 'Условие расхода — непрерывный приём по стандартной схеме указанной формы без перерывов и изменения дозы.'
        quantities.append(dict(**scope,label='На сколько дней хватает одной упаковки',value=pack/daily,
                               unit='дней на упаковку',source=ref,assumption=assumption,
                               inputs=dict(tablets_per_day=daily,tablets_per_pack=pack),formula='таблеток в упаковке ÷ таблеток за день'))
        for days in (28,56,84):
            scenarios.append(dict(**scope,label=f'Расход за {days} дней на одного участника',value=days*daily/pack,
                                  unit='эквивалентов упаковки',duration_days=days,
                                  assumptions=[assumption,'Горизонт задан для проверки объёма. Фактическая длительность лечения неизвестна.'],
                                  sources=[ref],formula='дни × таблеток за день ÷ таблеток в упаковке'))
    for scenario in economy.get('scenarios', []):
        supplied = set(scenario.get('edited', []))
        if not set(FIELDS[:-1]) <= supplied:
            continue
        x = {k:scenario.get(k) if k in supplied else None for k in FIELDS+OPTIONAL+('horizon',)}
        if any(x[k] is None for k in FIELDS[:-1]):
            continue
        native = _compute(x)
        reference = dict(kind='operator_assumption',locator='economics.'+scenario['id'],title='Введённые параметры сценария')
        assumptions = ['Пользователь задал параметры данного сценария. Подтверждение фактического спроса и цены отсутствует.',
                       'Равномерное начало курсов в году, фиксированные затраты с месяца запуска, без переходящих курсов, налога и дисконтирования.']
        base = dict(scenario=scenario['id'],assumptions=assumptions,sources=[reference],inputs={k:v for k,v in x.items() if v is not None})
        unit = scenario.get('unit','упаковка')
        scenarios.append(dict(**base,label='Условный объём за первый год',value=native['packs'],unit=unit))
        if native['revenue'] is not None:
            scenarios.append(dict(**base,label='Условная выручка за первый год',value=native['revenue'],unit='₽',
                                  sensitivity=dict(parameter='price',unit='₽ за единицу',change_percent=[-10,10],
                                                   revenue_rub=[.9*native['revenue'],1.1*native['revenue']])))
        if native['packs'] and all(x[k] is not None for k in ('unitCost','fixed','upfront')):
            months = max(0,13-x['launch'])
            threshold = x['unitCost']+(x['fixed']*months+x['upfront'])/native['packs']
            scenarios.append(dict(**base,label='Цена для покрытия затрат и инвестиций к концу первого года',value=threshold,
                                  unit='₽ за единицу',formula='переменные затраты за единицу + (инвестиции + постоянные затраты с запуска) ÷ годовой объём'))
    return dict(quantities=quantities,scenarios=scenarios,forecast=economy.get('forecast') or unknown_forecast(),
                basis='Подтверждённое количество единиц упаковки, условный горизонт или явно введённые параметры сценария.',
                teaching_defaults_used=False)


from agent_observer import observed_tool
@observed_tool('economics', 'decision_econ.analyze')
def analyze(name,conditions,kind,inputs=None,trial_ids=(),as_of=None):
    if inputs is None:inputs={}
    if not isinstance(inputs,dict) or set(inputs)-set(DEMO):raise ValueError('Ожидаются ключи LOW, BASE, HIGH')
    name=str(name or 'Кандидат')
    cell=str(kind).lower() in ('cell','cellular','car-t','клеточная терапия')
    context=[dict(row,public_by=CONTEXT_PUBLIC_BY[row['url']])
             for row in R.call('market',name,_context,name,conditions)
             if not as_of or CONTEXT_PUBLIC_BY[row['url']]<=as_of]
    sources=[dict(title=OFFICIAL[0][0],url=OFFICIAL[0][1],reference_only=True)]
    if not as_of or as_of>='2026-02-16':
        sources.append(dict(title=OFFICIAL[1][0],url=OFFICIAL[1][1],date='2026-02-16',reference_only=True))
    for row in context:
        if not any(s['url']==row['url'] for s in sources):sources.append(dict(title=row['label']+' · РФ, '+str(row['year']),url=row['url'],public_by=row['public_by'],scope='disease_context'))
    scenarios=[_scenario(k,inputs.get(k,{}),cell) for k in DEMO]
    b=scenarios[1]
    flags=['Целевой размер когорты в РФ не установлен.','Фактическая чистая цена и государственное финансирование не подтверждены.']
    if cell:flags.append('Для клеточного продукта задана одна условная единица на эпизод. Цена упаковки не переносится.')
    assumptions=['Учебные параметры из economics_model_specification_ru(1).md, § 12. Изменённые значения остаются допущениями.',
      'Равномерный приток новых эпизодов. Год 1 начинается в январе, переходящих курсов на старте нет. Продажа совпадает с потреблением.',
      'Расходы плательщика за год = объём × закупочная цена × оплачиваемая доля. Без стоимости сопутствующих услуг и экономии от замещения.',
      'Простая окупаемость от начала прогноза. Вложения в месяц 0, фиксированные затраты с запуска. Приток и цены постоянны, без налогов и дисконтирования.',
      'Статистика заболеваний служит контекстом и не подставляется в расчёт.']
    if cell:assumptions.append(flags[-1])
    text=name+' · РФ. '+('В базовом учебном сценарии за первый год '+format(b['packs'],'.2f').replace('.',',')+' '+('усл. ед.' if cell else 'уп.') if b['packs'] is not None else 'Для расчёта объёма не хватает данных.')
    if b['revenue'] is not None:text+=' Выручка по условной чистой цене '+format(b['revenue']/1e6,'.2f').replace('.',',')+' млн ₽.'
    else:text+=' Выручка не определена.'
    review='Уточнить по показанию стадию, критерии отбора, доступ к диагностике и число новых подходящих эпизодов в РФ. Запросить чистую цену, условия оплаты, инвестиции и затраты.'
    if cell:review+=' Проверить доступность центров, финансируемых мест и единицу тарифа.'
    cases=indication_cases(name,trial_ids,as_of,b)
    if cases:
        for case in cases:
            sources.extend(s for s in case['sources'] if not any(x['url']==s['url'] for x in sources))
        case=cases[0]
        text=case['cohort']+' Число подходящих пациенток и выручка производителя в РФ неизвестны.'
        review=case['revisit']
    elif as_of:
        text=name+' · РФ. Для показания отсутствует подтверждённый расчёт выручки. В таблице приведён общий учебный пример.'
    report=dict(name=name,text=text,review=review,status='illustrative',as_of=as_of,indication_cases=cases,
      forecast=unknown_forecast(),metrics=dict(eligible=None,base_revenue=b['revenue'],base_budget=b['budget'],
      base_payback_months=b['payback_months'],base_packs=b['packs']),scenarios=scenarios,sources=sources,context=context,
      flags=flags,quality=dict(status='illustrative',verified_market=False,verified_funding=False,context_count=len(context)),
      funding=dict(status='unknown',checks=list(CHECKS)),assumptions=assumptions,approval=False,illustrative=True)
    report['conditional_analysis']=conditional_analysis(report, set([trial_ids] if isinstance(trial_ids,str) else trial_ids or ()), as_of)
    return report

def analyze_card(card,inputs,run_id=None):
    """Reuse the original question cutoff when recalculating pre-contract saved cards."""
    cutoff=(card.get('economics') or {}).get('as_of')
    if not cutoff and run_id:
        import query_engine
        try:
            cutoff=(query_engine.read(run_id).get('params') or {}).get('end')
        except ValueError:
            cutoff=None
    return analyze(card['name'],card['conditions'],card['modality'],inputs,card.get('ncts',[]),cutoff)


import relay15 as R
