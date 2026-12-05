"""Bounded natural-language admission for the expert portfolio workflow.

This is a distinct, explicit user-facing workflow; it does not change or bypass
the admission rules for the existing general query engine. Unknown constraints
require an explicit plan rather than silently dropping them.
"""
import re, calendar
from datetime import date, timedelta
from query_indications import question_indication
from query_scope_fix import scope as legacy_scope

DEMO_CONDITION="Prostate Cancer"
WORDS={"один":1,"одного":1,"два":2,"двух":2,"три":3,"трех":3,"четыре":4,"четырех":4,"шесть":6,"шести":6,"двенадцать":12}
OBLIGATIONS=["clinical","safety","competition","market_ru","rights","licensing","cmc","economics","sources"]
DELIVERABLES=["executive_summary","portfolio_matrix","charts","dossiers","evidence_ledger"]
REGISTRY_PATTERNS={"US":r"\b(?:сша|us|usa|clinicaltrials\.gov|американск\w*)\b",
                   "JP":r"\b(?:япони\w*|японск\w*|japan|jrct|umin)\b",
                   "CN":r"\b(?:кита\w*|китайск\w*|china|cde|chictr)\b"}

def parse(question,today=None):
    if not isinstance(question,str) or not 1<=len(question.strip())<=2000:
        raise ValueError("Введите исследовательский запрос (1–2000 символов)")
    today=today or date.today()
    if isinstance(today,str): today=date.fromisoformat(today)
    q=question.casefold().replace("ё","е")
    condition=question_indication(q)
    if condition!=DEMO_CONDITION:
        raise ValueError("Демонстрационный контур квалифицируется только для явно указанного рака предстательной железы; остальные задания доступны в основном интерфейсе.")
    if re.search(r"\b(?:рпж)\b",q) and not re.search(r"предстательн|простат|prostat",q):
        raise ValueError("Уточните полное название заболевания: РПЖ неоднозначно.")
    if re.search(r"\b(?:без|кроме|исключ\w*|не включая|only excluding|except|not including|не исследовать)\b",q):
        raise ValueError("Отрицательные фильтры требуют отдельного проверенного плана. Не будут проигнорированы.")
    if re.search(r"\b(?:brca\d?|hrr|msi|psma|mcrpc|mhspc|nmcrpc|метастатическ\w*|кастрационно\w*|биомаркер\w*|лини[яию]\s+(?:\d|перв|втор|трет)|антител\w*|adc|радиофарм\w*)\b",q):
        raise ValueError("Дополнительный подтип, мишень или класс требует отдельного проверенного плана.")
    dates=re.findall(r"\b(?:20\d\d-\d\d-\d\d|\d{1,2}\.\d{1,2}\.20\d\d)\b",q)
    if re.search(r"\b(?:европ\w*|евросоюз\w*|ctis|коре[яиюе]\w*|инди[яиюе]\w*|канад\w*|британи\w*)\b",q,re.I):
        raise ValueError("Этот демонстрационный контур ограничен реестрами США, Японии и Китая.")
    explicit_sites=bool(re.search(r"\b(?:площадк\w*|центры|мест[ао]\s+проведения|recruitment sites|trial sites)\b",q))
    market=re.search(r"(?:рын(?:ок|к\w*)|коммерциализаци\w*|локализаци\w*|лицензирован\w*|производств\w*|перспектив\w*)[^.;!?]{0,80}(?:\bрф\b|росси\w*|\brussia\b)",q)
    if re.search(r"(?:рын(?:ок|к\w*)|market)\s+(?:сша|япони\w*|кита\w*|eu|usa|japan|china)",q):
        raise ValueError("В этом контуре квалифицируется только коммерческий анализ для РФ.")
    explicit=[k for k,p in REGISTRY_PATTERNS.items() if re.search(p,q)]
    three=bool(re.search(r"\b(?:трех|три|3|всех|все)\s+(?:национальн\w*\s+)?реестр\w*",q))
    registries=["US","JP","CN"] if three else explicit or ["US","JP","CN"]
    if three and explicit and set(explicit)!={"US","JP","CN"}: raise ValueError("Несогласованное перечисление реестров.")
    sites=explicit if explicit_sites else []
    if explicit_sites: registries=["US"]
    cell=bool(re.search(r"клеточн\w*|cell(?:ular)?\s+(?:products?|therap\w*)|car[- ]?[tn]k?",q))
    molecule=bool(re.search(r"молекул\w*|molecules?|лекарственн\w*\s+(?:препарат\w*|продукт\w*)",q))
    # The phrase "молекулы и клеточные продукты" denotes a union of
    # product categories, not a simultaneous biological predicate.
    modalities=(["molecule","cell"] if (cell and molecule) or not (cell or molecule)
                else ["cell"] if cell else ["molecule"])
    narrow_small=bool(re.search(r"мал\w*\s+молекул\w*|small molecules?|низкомолекулярн\w*",q))
    if narrow_small: raise ValueError("Малые молекулы — более узкая модальность. Эта сборка не выдает все молекулярные препараты за малые молекулы.")
    if re.search(r"\bcar[- ]?[tn]k?\b",q): raise ValueError("Ограничение конкретным типом клеток пока не квалифицировано.")
    if re.search(r"\b(?:фаз\w*|phase)\b",q): raise ValueError("Для фаз используйте основной исследовательский контур; фильтр не будет потерян.")
    m=re.search(r"\b(?:последн\w*|past|last|за)\s+(?:(?:последн\w*)\s+)?(\d{1,2}|"+ "|".join(WORDS)+r")\s+(месяц\w*|months?|недел\w*|weeks?|дн\w*|days?)\b",q)
    start,end,_=legacy_scope(q,today)
    period_basis="legacy_explicit_date_or_default_30_days"
    if m and not dates:
        n=int(m[1]) if m[1].isdigit() else WORDS[m[1]]
        if not 1<=n<=12: raise ValueError("Для демонстрационного контура задайте период от 1 до 12 единиц.")
        unit=m[2]; end=today
        if unit.startswith(("месяц","month")):
            idx=end.year*12+end.month-1-n; yy,mm=divmod(idx,12); mm+=1
            start=date(yy,mm,min(end.day,calendar.monthrange(yy,mm)[1]))
            period_basis="calendar_months_inclusive"
        else:
            days=n*(7 if unit.startswith(("недел","week")) else 1)
            start=end-timedelta(days=days-1); period_basis="inclusive_days"
    elif dates: period_basis="explicit_dates_inclusive"
    if (end-start).days>366: raise ValueError("Ограничьте демонстрационный период одним годом.")
    if end<today: raise ValueError("Живой поиск не реконструирует исторические версии. Для исторического среза используйте основной контур или сохраненный отчет.")
    events=["first_posted","updated","results_posted"]
    if re.search(r"\b(?:только|лишь|only)\s+(?:опубликованн\w*\s+)?результат\w*",q): events=["results_posted"]
    elif re.search(r"\b(?:только|лишь|only)\s+(?:новые|впервые\s+зарегистрированн\w*)\s+исследован\w*",q): events=["first_posted"]
    if re.search(r"\b(?:одобрен\w*|регуляторн\w*\s+решени\w*|approval|withdrawal)\b",q):
        raise ValueError("Регуляторные события — отдельный тип источника; используйте специализированный основной контур.")
    return {"schema":"portfolio-scope/1","question":question,"condition":condition,"registries":registries,"sites":sites,
            "modalities":modalities,"start":start.isoformat(),"end":end.isoformat(),"period_basis":period_basis,
            "events":events,"phases":[],"market":"RU","market_requested":bool(market),"obligations":OBLIGATIONS[:],
            "deliverables":DELIVERABLES[:],"registry_semantics":"source_jurisdiction_not_site",
            "screening_semantics":"treatment; experimental role; unresolved retained separately",
            "notes":["Поиск всех записей для каждого заданного типа событий; не все продукты мира.",
                     "Выводы по РФ являются предварительной экспертизой, а не инвестиционной рекомендацией.",
                     "Если реестр недоступен, отчет явно помечается неполным."]}
