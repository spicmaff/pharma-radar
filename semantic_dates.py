"""Literal calendar-day grammar shared by cutoff and event-window compilers.

No date is inferred from a missing day.  Russian grammatical forms and English
day/month order resolve to the same calendar date; source offsets stay intact.
"""
from datetime import date
import re

VERSION = 'semantic-calendar-days/1'
RUSSIAN_MONTHS = (
    ('январь', 'января', 'январе'), ('февраль', 'февраля', 'феврале'),
    ('март', 'марта', 'марте'), ('апрель', 'апреля', 'апреле'),
    ('май', 'мая', 'мае'), ('июнь', 'июня', 'июне'),
    ('июль', 'июля', 'июле'), ('август', 'августа', 'августе'),
    ('сентябрь', 'сентября', 'сентябре'), ('октябрь', 'октября', 'октябре'),
    ('ноябрь', 'ноября', 'ноябре'), ('декабрь', 'декабря', 'декабре'),
)
ENGLISH_MONTHS = ('january', 'february', 'march', 'april', 'may', 'june',
                  'july', 'august', 'september', 'october', 'november', 'december')
MONTH_NUMBER = {name: index for index, names in enumerate(RUSSIAN_MONTHS, 1) for name in names}
MONTH_NUMBER.update({name: index for index, name in enumerate(ENGLISH_MONTHS, 1)})
MONTH = '(?:' + '|'.join(sorted(MONTH_NUMBER, key=len, reverse=True)) + ')'
YEAR = r'(?:19|20)\d{2}'
YEAR_SUFFIX = r'(?:\s+(?:года|году|год|г\.))?'
DATE = (r'(?:' + YEAR + r'-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.' + YEAR
        + r'|\d{1,2}\s+' + MONTH + r'\s+' + YEAR + YEAR_SUFFIX
        + r'|' + MONTH + r'\s+\d{1,2},?\s+' + YEAR + r')')
DAY_PATTERN = re.compile(r'(?<!\w)' + DATE + r'(?!\w)', re.I)


def parse_day(text):
    text = re.sub(r'\s+(?:года|году|год|г\.)$', '', text.strip(), flags=re.I)
    if re.fullmatch(YEAR + r'-\d{2}-\d{2}', text):
        return date.fromisoformat(text)
    if re.fullmatch(r'\d{1,2}\.\d{1,2}\.' + YEAR, text):
        day, month, year = map(int, text.split('.'))
        return date(year, month, day)
    match = re.fullmatch(r'(\d{1,2})\s+(' + MONTH + r')\s+(' + YEAR + r')', text, re.I)
    if match:
        return date(int(match[3]), MONTH_NUMBER[match[2].casefold()], int(match[1]))
    match = re.fullmatch(r'(' + MONTH + r')\s+(\d{1,2}),?\s+(' + YEAR + r')', text, re.I)
    if match:
        return date(int(match[3]), MONTH_NUMBER[match[1].casefold()], int(match[2]))
    raise ValueError('Укажите полную календарную дату; отсутствующий день не подставляется.')


def day_mentions(text):
    return list(DAY_PATTERN.finditer(text))
