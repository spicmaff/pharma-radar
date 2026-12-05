"""Dated disease context and transparent scenario arithmetic for prostate cancer.
Clinical guideline mention is not a Russian registration, price, market share, or FTO.
"""
from datetime import date
import math
import json, hashlib
from pathlib import Path

GUIDELINE="https://cr.minzdrav.gov.ru/view-cr/12_4"
TEXT="https://bazanpa.ru/minzdrav-rossii-klinicheskie-rekomendatsii-ot01012026-h7292751/"
STAT="https://www.rosstat.gov.ru/storage/mediabank/Zdravooxran_2025.pdf#page=41"
ONCO="https://oncology-association.ru/wp-content/uploads/2025/10/zis_2024_elektronnaya-versiya_itog.pdf"
# Explicitly reviewed guideline sections, not a market-share list.
SEGMENTS=[
 {"id":"nmCRPC","label":"Неметастатический КРРПЖ высокого риска","comparators":["apalutamide","enzalutamide","darolutamide"],"locator":"3.5.3.1; сочетание с АДТ"},
 {"id":"mCRPC","label":"мКРРПЖ, первая линия (с учетом предшествующей терапии)","comparators":["abiraterone","enzalutamide","docetaxel"],"locator":"3.5.3.2.1"},
 {"id":"HRR","label":"мКРРПЖ с подходящими нарушениями репарации ДНК","comparators":["olaparib + abiraterone","talazoparib + enzalutamide"],"locator":"3.5.3.2.1; разные наборы генов и условия"},
 {"id":"post-taxane","label":"мКРРПЖ после доцетаксела","comparators":["cabazitaxel"],"locator":"3.5.3.2.2"},
 {"id":"PSMA","label":"ПСМА-положительный мКРРПЖ, соответствующий критериям РНТ","comparators":["177Lu-PSMA","225Ac-PSMA"],"locator":"3.5.3.2; показания и последовательность проверять отдельно"}
]
SOURCE_GAPS=[
 {"label":"ГРЛС: точное МНН, форма, показание, держатель РУ","url":"https://grls.minzdrav.gov.ru/grls.aspx"},
 {"label":"Предельная цена ЖНВЛП; не равна чистой цене","url":"https://roszdravnadzor.gov.ru/drugs/monitoringzhnvlp/faq/c1028"},
 {"label":"ЕИС: исполненные контракты, единицы, цена, плательщик","url":"https://zakupki.gov.ru/"},
 {"label":"ФИПС: патентные семейства, правовой статус и притязания","url":"https://new.fips.ru/registers-web/"},
 {"label":"ЕАПО: евразийские патенты, территория и действительность","url":"https://www.eapo.org/"},
]
def context():
    return {"incidence":{"value":66600,"unit":"впервые выявленные случаи, округлено","year":2024,
          "source":STAT,"locator":"Таблица 2.9, все стадии; не целевая когорта"},
          "share":{"value":20.7,"unit":"% всех впервые выявленных ЗНО у мужчин","year":2024,
          "source":ONCO,"locator":"Рисунок 1, стр. 9"},
          "segments":SEGMENTS,"guideline":GUIDELINE,"guideline_text":TEXT,
          "source_status":"guideline_context_checked_not_registration",
          "gaps":SOURCE_GAPS,
          "limitations":["Нет подтвержденной численности по линии терапии, молекулярным критериям и доступу.",
                         "Не подтверждены регистрации, цены, патентная чистота и наличие коммерческих прав конкретного кандидата.",
                         "Рекомендации описывают медицинский контекст, не факт закупки или доступности."]}

def reused_price_context(name, cutoff):
    """Reuse the earlier qualified market capture, never treat a retail offer as net revenue."""
    if name.casefold()!="capivasertib" or not cutoff or cutoff<"2026-12-03":return []
    from ru_market import RETAIL, RETAIL_AT, RETAIL_URL
    p=Path(__file__).parent/"fixtures/stage_ru_market_capture.json"
    if not p.is_file():return []
    raw=p.read_bytes();c=json.loads(raw)
    if c.get("schema")!="pharma_radar.ru_market_capture.v1":return []
    return [{"sku":r["sku"],"price_rub":float(r["pack_price_low"]),"effective_date":r["effective_date"],
       "source_url":r["source_ref"],"source_hash_reported":r["source_hash"],"capture_fixture_sha256":hashlib.sha256(raw).hexdigest(),
       "captured_at":r["captured"],"status":"reused_prior_retail_observation",
       "limit":"Исторический зафиксированный розничный оффер; не подтверждает сделку, регистрацию по раку простаты, нетто-цену или объем спроса. Первичный HTML не перепроверялся."}
       for r in c["observations"] if r.get("asset_id")==name.casefold() and r.get("state")=="active"
          and r.get("source_basis")=="verified_retail_listing" and r.get("source_ref")==RETAIL_URL
          and r.get("source_hash")==RETAIL["source_hash"] and r.get("sku")==RETAIL["sku"]
          and r.get("pack_price_low")==r.get("pack_price_high")==RETAIL["price_low"]
          and r.get("currency")=="RUB" and r["effective_date"]<=cutoff]

def evaluate(candidate,cutoff=None):
    tags=set(candidate.get("segments",[])); name=candidate["name"].casefold()
    comp=[s for s in SEGMENTS if s["id"] in tags]
    guideline_matches=[s["id"] for s in SEGMENTS if any(name in p.casefold().split(" + ") for p in s["comparators"])]
    clinical=candidate.get("clinical",[])
    signals=candidate.get("signals",{})
    if candidate["kind"]=="cell":
        cmc="Для клеточного продукта нужны проверка происхождения клеток, мощностей GMP, выпуска серии, контроля качества, логистики и центров введения."
    else:
        cmc="Установить точную модальность, состав, форму, производственный процесс, субстанцию и доступность технологического трансфера."
    if candidate.get("stopped_all"):
        action="Разобрать причины остановки до коммерческой оценки."
    elif signals.get("candidate_ci",0):
        action="Приоритет научной проверки: есть связанный сравнительный эффект; проверить применимость к российскому сегменту и первичную статью."
    elif signals.get("regimen_ci",0):
        action="Разобрать вклад кандидата в схему, не переносить эффект комбинации на продукт."
    elif signals.get("numeric_primary",0):
        action="Проверить численные исходы, контроль, безопасность и клиническую значимость."
    elif candidate["kind"]=="cell":
        action="Технологический мониторинг: проверить воспроизводимость, производимость, дизайн и безопасность; коммерческий вывод преждевременен."
    else:
        action="Мониторинг; нужны первичные результаты, дифференциация и идентификация продукта."
    effects=[a for c in clinical for a in c.get("effects",[]) if a.get("scope")=="regimen"]
    hr=[a for a in effects if any(w in str(a.get("type","")).casefold() for w in ("hazard","cox")) and a.get("ci_level")==95]
    if hr and all(a["low"]<=1<=a["high"] for a in hr):
        action+=" Во всех извлеченных 95%-ных HR-интервалах схем включена единица: превосходство по этим оценкам не установлено."
    elif any(a["high"]<1 for a in hr):
        action+=" Есть 95%-ный HR-интервал схемы ниже 1; проверить направление исхода, дизайн, дозу, популяцию и клиническую значимость."
    if guideline_matches:
        action+=" Препарат упомянут в российской клинической рекомендации: сравнить новое показание/режим с существующими, не считать новым веществом."
    price_refs=reused_price_context(name,cutoff)
    readiness=[
      {"criterion":"Клинические данные","status":"evidence" if signals.get("candidate_ci") else "context" if effects or signals.get("numeric_primary") else "gap","basis":"Связанные исходы; схемы не приписываются отдельному компоненту."},
      {"criterion":"Потребность рынка РФ","status":"context" if comp else "gap","basis":"Сегменты клинических рекомендаций; доступная когорта не рассчитана."},
      {"criterion":"Дифференциация / конкуренция","status":"context" if comp else "gap","basis":"Стандарт терапии, без межисследовательского ранжирования эффекта."},
      {"criterion":"Права / лицензирование","status":"gap","basis":"Нет подтвержденного заключения FTO или договора."},
      {"criterion":"Производство","status":"gap","basis":cmc},
      {"criterion":"Экономика","status":"context" if price_refs else "gap","basis":"Исторический розничный оффер не равен выручке." if price_refs else "Нет подтвержденных цены курса и доступной когорты."}]
    return {"readiness":readiness,"retail_references":price_refs,"clinical_segment_context":comp,"guideline_mentions":guideline_matches,
      "clinical":{"status":"documented" if clinical else "unknown","basis":"Протоколы и типизированные показатели, не вероятность успеха."},
      "competition":{"status":"context" if comp else "unknown","basis":"Российские клинические рекомендации по сопоставимому сегменту.","segments":[s["id"] for s in comp]},
      "market":{"status":"unknown","eligible_patients":None,"net_course_price_rub":None,"revenue_rub":None},
      "rights":{"status":"unknown","rf_fto":None,"license_available":None},
      "cmc":{"status":"research_required","basis":cmc},
      "funding":{"status":"unknown"},"recommendation":action,
      "overall_score":None,"decision_status":"research_priority_only",
      "next_steps":[x["label"] for x in SOURCE_GAPS]}

def scenario(eligible, access, share, net_course_price):
    """Annual treated cohort scenario, no incident-population default."""
    vals=[eligible,access,share,net_course_price]
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in vals): raise ValueError("Все четыре параметра должны быть конечными числами")
    if eligible<0 or int(eligible)!=eligible or not 0<=access<=1 or not 0<=share<=1 or net_course_price<0:
        raise ValueError("Некорректная когорта, доля или цена")
    sam=eligible*access; som=sam*share
    base=som*net_course_price
    names=("eligible","access","share","net_course_price")
    sensitivity={}
    for ix,k in enumerate(names):
        out=[]
        for factor in (.9,1.1):
            v=vals[:];v[ix]*=factor
            if ix in (1,2):v[ix]=min(v[ix],1)
            out.append(math.prod(v))
        sensitivity[k]=out
    return {"status":"operator_assumption","eligible":eligible,"accessible":sam,"treated":som,
        "net_course_price":net_course_price,"revenue_rub":base,"sensitivity":sensitivity,
        "formula":"eligible × access × share × net_course_price",
        "warning":"Пользовательские допущения. Не прогноз фактической выручки; NPV не рассчитан."}
