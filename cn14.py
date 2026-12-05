"""China NMPA English drug notices. Dates are dates of publication only."""
import datetime as dt
import html
import re
from http.client import HTTPException
from urllib.request import urlopen
from urllib.parse import urljoin

INDEX = 'https://english.nmpa.gov.cn/drugs.html'
SOURCE = 'NMPA · Drugs (EN) · публикации'
_TITLE = re.compile(r'\bapproved (?:with conditions? )?for marketing\b', re.I)
_ITEM = re.compile(r'''<h3\b[^>]*>\s*<a\b[^>]*?href=["']([^"']+)["'][^>]*>(.*?)</a>\s*</h3>\s*<p\s+class=["']list-date["']>\s*(\d{4}-\d\d-\d\d)\s*</p>''', re.S | re.I)


def _day(s):
    if not isinstance(s, str) or dt.date.fromisoformat(s).isoformat() != s:
        raise ValueError('Требуется дата ГГГГ-ММ-ДД.')
    return s


def _parse(page):
    dates, rows = [], []
    for href, title, day in _ITEM.findall(page):
        dates.append(_day(day))
        title = ' '.join(html.unescape(re.sub('<[^>]+>', '', title)).split())
        link = urljoin(INDEX, href)
        match = re.fullmatch(r'https://english\.nmpa\.gov\.cn/(\d{4}-\d\d/\d\d)/c_(\d+)\.htm', link)
        if match and _TITLE.search(title):
            product = title[:_TITLE.search(title).start()].strip()
            if re.search(r'with conditions?\b', title, re.I):
                product += ' (условное одобрение)'
            rows.append((day, match[2], product, match[1]))
    if not dates:
        raise ValueError('No dated notices')
    return dates, rows


def _read(page):
    url = INDEX if page == 1 else INDEX.replace('.html', f'_{page}.html')
    with urlopen(url, timeout=6) as response:
        return response.read(500_000).decode('utf-8')


def fetch(start, end):
    """Inclusive ISO dates. Empty matches never establish an absence of approvals."""
    if _day(start) > _day(end):
        raise ValueError('Проверьте интервал дат.')
    notes = ['Дата публикации NMPA. Дата решения не установлена. Английская подборка неполна и может запаздывать.']
    rows = list(_ARCHIVE)
    pages = 0
    try:
        for page in range(1, 4):
            dates, entries = _parse(_read(page))
            pages += 1
            rows.extend(entries)
            if min(dates) < start:
                break
    except (OSError, ValueError, EOFError, HTTPException):
        notes.append('Не удалось обновить страницу NMPA.')
    notes.append(f'Проверено страниц онлайн — {pages}. Включена архивная подборка за {_FIRST} — {_LAST}.')
    records = {}
    for day, key, title, path in rows:
        if start <= day <= end:
            records[key] = dict(id='NMPA-' + key, title=title, date=day,
                                url=urljoin(INDEX, f'{path}/c_{key}.htm'),
                                country='CN', event='registration', source=SOURCE,
                                product_name=title.removesuffix(' (условное одобрение)'),
                                date_basis='publication_date', effective_date=None)
    if not records:
        notes.append('В доступной подборке совпадений нет. Другие регистрации возможны.')
    return dict(status='partial' if pages or records else 'unavailable', source=SOURCE,
                source_url=INDEX, records=sorted(records.values(), key=lambda r: (r['date'], r['id']), reverse=True),
                notes=notes)


# Compact archive of public product names and notice identifiers from the Drugs index.
_ARCHIVE = [
    ('2025-06-11', '1102176', 'Netanasvir Phosphate Capsules', '2025-06/11'),
    ('2025-06-11', '1102175', 'Finotonlimab Injection', '2025-06/11'),
    ('2025-06-11', '1102174', 'Siltartoxatug Injection', '2025-06/11'),
    ('2025-06-11', '1102173', 'Innovative TCM Compound Binafuxi Granules', '2025-06/11'),
    ('2025-06-11', '1101548', 'Zolbetuximab for Injection', '2025-06/11'),
    ('2025-06-11', '1101547', 'Tagitanlimab Injection', '2025-06/11'),
    ('2025-06-11', '1101546', 'Amimestrocel Injection (условное одобрение)', '2025-06/11'),
    ('2025-06-11', '1101545', 'Innovative TCM Xiao’er Huangjin Zhike Granules', '2025-06/11'),
    ('2025-06-11', '1101544', 'Recaticimab for Injection', '2025-06/11'),
    ('2025-06-11', '1101543', 'Prusogliptin Tablets', '2025-06/11'),
    ('2025-06-11', '1101542', 'Innovative TCM Qifang Bitong Tablets', '2025-06/11'),
    ('2025-06-11', '1101541', 'Limertinib Tablets', '2025-06/11'),
    ('2025-06-11', '1101540', 'Senaparib Capsules', '2025-06/11'),
    ('2025-06-11', '1101539', 'Efsubaglutide Alfa Injection', '2025-06/11'),
    ('2025-02-19', '1073664', 'Garsorasib Tablets (условное одобрение)', '2025-02/19'),
    ('2025-02-19', '1073663', 'Zorifertinib Hydrochloride Tablets', '2025-02/19'),
    ('2025-02-19', '1073654', 'Ebronucimab Injection', '2025-02/19'),
    ('2025-02-19', '1073653', 'Iparomlimab and Tuvonralimab Injection (условное одобрение)', '2025-02/19'),
    ('2025-02-19', '1073652', 'Ongericimab Injection', '2025-02/19'),
    ('2025-02-19', '1073651', 'Pradefovir Mesylate Tablets', '2025-02/19'),
    ('2025-02-19', '1073597', 'Ciltacabtagene Autoleucel Injection', '2025-02/19'),
    ('2025-02-19', '1073596', 'Vunakizumab Injection', '2025-02/19'),
    ('2025-02-19', '1073595', 'Xeligekimab Injection', '2025-02/19'),
    ('2025-02-19', '1073594', 'Stapokibart Injection', '2025-02/19'),
    ('2025-02-19', '1073558', 'Sulbactam Sodium for Injection/Durlobactam Sodium for Injection (co-packaged)', '2025-02/19'),
    ('2025-02-19', '1073557', 'Ivonescimab Injection', '2025-02/19'),
    ('2025-02-19', '1073556', 'Rilertinib Mesylate Tablets', '2025-02/19'),
    ('2025-02-19', '1073555', 'Envonalkib Citrate Capsules', '2025-02/19'),
    ('2025-02-19', '1073554', 'Insulin icodec Injection', '2025-02/19'),
    ('2025-02-19', '1073553', 'Cofrogliptin Tablets', '2025-02/19'),
    ('2025-02-19', '1073552', 'Golidocitinib Capsules (условное одобрение)', '2025-02/19'),
    ('2025-02-19', '1073551', 'Bevifibatide Citrate Injection', '2025-02/19'),
    ('2025-02-19', '1073550', 'Fultagliptin Benzoate Tablets', '2025-02/19'),
    ('2025-02-19', '1073549', 'Fulzerasib Tablets (условное одобрение)', '2025-02/19'),
    ('2024-05-20', '1050522', 'Rezivertinib Mesylate Capsules', '2024-05/20'),
    ('2024-05-20', '1050521', 'Crisugabalin Besilate Capsules', '2024-05/20'),
    ('2024-05-11', '1050520', 'Repotrectinib capsules (условное одобрение)', '2024-05/11'),
    ('2024-04-30', '1049692', 'Entinostat Tablets', '2024-04/30'),
    ('2024-04-30', '1049691', 'Iptacopan Hydrochloride Capsules', '2024-04/30'),
    ('2024-03-15', '1049684', 'Innovative TCM Qinwei Granules', '2024-03/15'),
    ('2024-03-15', '1049683', 'Tunlametinib Capsules (условное одобрение)', '2024-03/15'),
    ('2024-02-21', '986556', 'Innovative TCM Jiuwei Cough Syrup', '2024-02/21'),
    ('2024-02-07', '986555', 'Crovalimab Injection', '2024-02/07'),
    ('2024-01-31', '986554', 'Tegileridine Fumarate Injection', '2024-01/31'),
    ('2024-01-19', '986553', 'Ganagliflozin Proline Tablets', '2024-01/19'),
    ('2024-01-09', '986552', 'Lecanemab Injection', '2024-01/09'),
    ('2023-11-29', '964049', 'Dimdazenil Capsules', '2023-11/29'),
    ('2023-11-17', '964047', "Children's Chiqiao Qingre Syrup", '2023-11/17'),
    ('2023-11-16', '964046', 'Vebreltinib Enteric Capsules (условное одобрение)', '2023-11/16'),
    ('2023-11-14', '964045', 'Xianglei Tangzu Cream (условное одобрение)', '2023-11/14'),
    ('2023-11-08', '964044', 'Glofitamab Injection (условное одобрение)', '2023-11/08'),
    ('2023-11-02', '964043', 'Aponermin for Injection', '2023-11/02'),
    ('2023-10-19', '964042', "Children's Zibei Xuanfei Syrup", '2023-10/19'),
    ('2023-10-19', '964041', 'Tongluo Mingmu Capsules', '2023-10/19'),
    ('2023-10-19', '964040', 'Ritlecitinib Tosylate Capsules', '2023-10/19'),
    ('2023-10-19', '964039', 'Deucravacitinib Tablets', '2023-10/19'),
    ('2023-09-06', '964028', 'Narlumosbart Injection (условное одобрение)', '2023-09/06'),
    ('2023-08-23', '964025', 'Sunvozertinib Tablets', '2023-08/23'),
    ('2023-08-16', '964024', 'Tafolecimab Injection', '2023-08/16'),
    ('2023-07-27', '964023', 'TCM Compound Preparation Pipa Qingfei Granules', '2023-07/27'),
    ('2023-06-30', '940314', 'Telpegfilgrastim Injection', '2023-06/30'),
    ('2023-06-30', '940313', 'Pegmolesatide Injection', '2023-06/30'),
    ('2023-06-28', '940312', 'Iruplinalkib Tablets', '2023-06/28'),
    ('2023-06-28', '940311', 'Retagliptin Phosphate Tablets', '2023-06/28'),
    ('2023-06-28', '940310', 'Oteseconazole Capsules', '2023-06/28'),
    ('2023-06-25', '940309', 'Anaprazole Sodium Enteric-coated Tablets', '2023-06/25'),
    ('2023-06-08', '940308', 'Vorolanib Tablets', '2023-06/08'),
    ('2023-06-08', '940307', 'Innovative TCM Shenyu Ningshen Tablet', '2023-06/08'),
    ('2023-05-31', '923522', 'Befotertinib Mesylate Capsules', '2023-05/31'),
    ('2023-05-17', '923521', 'Alfosbuvir Tablets', '2023-05/17'),
    ('2023-05-17', '923520', 'Zuberitamab Injection', '2023-05/17'),
    ('2023-03-23', '896511', 'Leritrelvir Tablets for treating COVID-19 infection (условное одобрение)', '2023-03/23'),
    ('2023-03-08', '896510', 'Gumarontinib tablets (условное одобрение)', '2023-03/08'),
    ('2023-02-01', '896509', 'Keverprazan Hydrochloride Tablets', '2023-02/01'),
    ('2023-01-29', '888728', 'Simnotrelvir Tablets/Ritonavir Tablets(co-packaged) and Deuremidevir Hydrobromide Tablets for treating COVID-19 infection (условное одобрение)', '2023-01/29'),
    ('2023-01-18', '888727', 'Second Biosimilar Tocilizumab Injection', '2023-01/18'),
    ('2023-01-16', '888726', 'Biosimilar Tocilizumab Injection', '2023-01/16'),
    ('2023-01-11', '888725', 'Mobocertinib succinate capsules (условное одобрение)', '2023-01/11'),
    ('2023-01-04', '888724', 'Ainuovirine, Lamivudine and Tenofovir Disoproxil Fumarate Tablets', '2023-01/04'),
    ('2022-12-29', '964022', 'Shenge Bushen Capsule', '2022-12/29'),
    ('2022-12-28', '964021', 'Qijiao Tiaojing Granule', '2022-12/28'),
]
_FIRST, _LAST = _ARCHIVE[-1][0], _ARCHIVE[0][0]
