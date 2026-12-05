"""Calendar windows and study locations. Target markets do not imply study sites."""
import datetime as dt
import calendar
import re

_DATE=re.compile(r'\b(?:20\d\d-\d\d-\d\d|\d{1,2}\.\d{1,2}\.20\d\d)\b')
_MONTHS=('январ[ьяе]','феврал[ьяе]','март[ае]?','апрел[ьяе]','ма[йяе]','июн[ьяе]','июл[ьяе]','август[ае]?','сентябр[ьяе]','октябр[ьяе]','ноябр[ьяе]','декабр[ьяе]')
_MONTH=re.compile(r'\b('+'|'.join(_MONTHS)+r')\s+(20\d\d)\b')
_REGIONS=(('US',r'сша|америк|fda|\b(?:united states(?: of america)?|american|u\.s\.a?\.?|usa?)\b'),('JP',r'япон|pmda|\b(?:jp|japan(?:ese)?)\b'),('CN',r'кита|nmpa|кнр|\b(?:cn|chin(?:a|ese))\b'),
          ('RU',r'\b(?:рф|ru|russia(?:n federation)?|росси(?:я|и|ю|ей))\b|российск\w*\s+(?:цент|исследован|площад|реестр|клиник)'),
          ('EU',r'европ|\b(?:ес|eu|european union|europe)\b'))
_MARKET=re.compile(r'\b(?:производств\w*|разработк\w*|лицензирован\w*|коммерциализаци\w*|локализаци\w*|продаж\w*|запуск\w*|вывод\w*|выпуск\w*|сбыт\w*|потенциал\w*|рын(?:ок|к\w*)|коммерческ\w*|доступност\w*|для(?=\s+(?:рф|росси|сша|китая|японии|ес|европы)\b)|выручк\w*|перспектив\w*\s+для)\b')
_SEARCH=re.compile(r'\b(?:найди\w*|поиск\w*|исследован\w*|данн\w*|событи\w*|площад\w*|реестр\w*|одобрени\w*|испытани\w*|регистраци\w*|только|сравни\w*|центры)\b')

def regions(q):
    q=q.casefold().replace('ё','е')
    out=[]
    for code,pattern in _REGIONS:
        for m in re.finditer(pattern,q):
            before=re.split(r'[.!?;\n]',q[:m.start()])[-1]
            market=max((v.start() for v in _MARKET.finditer(before)),default=-1)
            search=max((v.start() for v in _SEARCH.finditer(before)),default=-1)
            if market>search and not re.search(r'(?:только|площадк\w*|исследован\w*)\s+(?:в|по)\s*$',before):
                continue
            out.append(code)
            break
    return out

def has_period(q):
    return bool(_DATE.search(q) or _MONTH.search(q) or re.search(r'\b(?:в|за|in|during)\s+20\d\d\b',q,re.I) or re.search(r'недел|месяц|\bгод|квартал|\bлет\b|\d+\s*(?:дн|день)|\b(?:days?|weeks?|months?|years?|quarter|as of|since|through)\b',q,re.I))

def _date(s):
    return dt.date.fromisoformat(s) if '-' in s else dt.datetime.strptime(s,'%d.%m.%Y').date()

def scope(q,today):
    q=q.casefold().replace('ё','е')
    dates=list(_DATE.finditer(q))
    words=_DATE.sub(' ',q)
    days=7 if 'недел' in words else 90 if 'квартал' in words else 365 if re.search(r'за год|последний год',words) else 30
    m=re.search(r'(?<!\d)(?!20\d\d\s*год)(\d{1,4})\s*(дн|день|недел|месяц|год|лет)',words)
    if m:
        days=max(1,min(3650,int(m[1])*{'дн':1,'день':1,'недел':7,'месяц':30,'год':365,'лет':365}[m[2]]))
    if re.search(r'\b(?:last|past) week\b',words):
        days=7
    elif re.search(r'\b(?:last|past) year\b',words):
        days=365
    en_period=re.search(r'\b(?:last|past|previous)\s+(\d{1,4})\s+(day|week|month|year)s?\b',words)
    if en_period:
        days=max(1,min(3650,int(en_period[1])*{'day':1,'week':7,'month':30,'year':365}[en_period[2]]))
    end=today
    start=end-dt.timedelta(days=days-1)
    month=_MONTH.search(words)
    if len(dates)>2:
        raise ValueError('Уточните период поиска. Укажите не более двух дат.')
    if len(dates)==2:
        start,end=(_date(d.group()) for d in dates)
    elif dates:
        when=_date(dates[0].group())
        if re.search(r'\b(?:на|по|до|на дату|по состоянию на|по состоянию на дату|as of|through|until|by|on)\s*$',q[:dates[0].start()]):
            end=when
            start=end-dt.timedelta(days=days-1)
        else:
            start=when
    elif month:
        n=next(i for i,s in enumerate(_MONTHS,1) if re.fullmatch(s,month[1]))
        year=int(month[2])
        start=dt.date(year,n,1)
        end=min(today,start.replace(day=calendar.monthrange(year,n)[1]))
    elif 'прошлый месяц' in q or 'прошлом месяце' in q:
        end=today.replace(day=1)-dt.timedelta(days=1)
        start=end.replace(day=1)
    elif (m:=re.search(r'\b(?:за|в|in|during)\s+(20\d\d)\b',q)):
        start=dt.date(int(m[1]),1,1)
        end=min(today,start.replace(month=12,day=31))
    if end<start or end>today:
        raise ValueError('Проверьте границы периода. Нужны прошедшие даты.')
    return start,end,regions(q) or ['US','JP','CN']
