"""Physical procurement scenarios from a pinned FDA label and explicit user assumptions."""
from calendar import monthrange
from copy import deepcopy
from datetime import date, timedelta
from functools import lru_cache
from hashlib import sha256
import io
import json
from pathlib import Path
import re

ROOT = Path(__file__).parent / "fixtures" / "course_labels"
NUMBER = r"[0-9]+(?:[.][0-9]+)?"

@lru_cache(maxsize=8)
def _source(file, checksum, brand, proper, revision, page_ids):
    from pypdf import PdfReader
    body = (ROOT / file).read_bytes()
    if sha256(body).hexdigest() != checksum:
        raise ValueError("FDA label checksum mismatch")
    pdf = PdfReader(io.BytesIO(body))
    text = [" ".join(pdf.pages[n-1].extract_text().split()) for n in page_ids]
    identity, dose, discard, supply = text
    if (not re.search(re.escape(brand) + r"®?\s*\(" + re.escape(proper) + r"\)", identity, re.I)
            or "Revised: " + revision not in identity):
        raise ValueError("FDA product or revision mismatch")
    dose_row = re.search(r"The recommended dosage of " + re.escape(brand) + r" is (" + NUMBER +
               r") mg/kg administered as an intravenous infusion once weekly on Days ([0-9]+) and ([0-9]+) of ([0-9]+)-day treatment cycles[.]", dose, re.I)
    carton = re.search(r"Each " + re.escape(brand) +
             r" vial is individually boxed in a carton:\s*•?\s*NDC [0-9-]+ contains one (" + NUMBER + r") mg vial", supply, re.I)
    discard_row = re.search(r"Discard any unused portion remaining in the vial\(s\)[.]", discard, re.I)
    if not (dose_row and carton and discard_row):
        raise ValueError("Required FDA route, schedule, single-vial or disposal passage missing")
    mgkg, first, second, cycle = dose_row.groups()
    days = tuple(map(int, (first, second)))
    if not 1 <= days[0] < days[1] <= int(cycle):
        raise ValueError("Invalid source schedule")
    return (mgkg, days, int(cycle), carton[1]), [
        {"page": page, "quote": match.group()} for page, match in
        zip((page_ids[1], page_ids[2], page_ids[3]), (dose_row, discard_row, carton))]


def _scenario(question, period):
    # Restrict natural-language calculation to one explicit, unreduced
    # single-patient regimen. Ambiguous or hypothetical alternatives abstain.
    q = question.casefold().replace("ё", "е")
    weights = re.findall(r"(?<![\d.,-])(\d+(?:[.,]\d+)?)\s*(?:кг|kg)\b", q)
    cycles = re.findall(r"(?<![\d.,-])(\d+)\s+(?:полных\s+)?(?:(\d+)[- ]дневн\w*\s+)?цикл\w*", q)
    if len(weights) != 1 or len(cycles) != 1:
        return None
    count, stated_period = cycles[0]
    if not 1 <= int(count) <= 100 or stated_period and int(stated_period) != period:
        return None
    no_dates = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "", q)
    if re.search(r"\d\s*[-–—]\s*\d|(?:мг|mg)\s*/\s*(?:кг|kg)|вместо|сравн|пациент(?:ов|ам)\b", no_dates):
        return None
    conditions = (r"(?:одного|один)\s+пациент", r"масс[аы]\s+постоянн|постоянн\w*\s+масс",
                  r"доз[аыу]\s+не\s+снижа|без\s+(?:редукци|снижени)\w*\s+доз",
                  r"пропусков\s+нет|без\s+пропусков", r"не\s+используются\s+повторно|без\s+повторного\s+использования",
                  r"не\s+делятся|не\s+разделяются|без\s+(?:разделения|совместного использования)")
    if not all(re.search(pattern, q) for pattern in conditions):
        return None
    weight = weights[0].replace(",", ".")
    return (weight, int(count)) if 0 < float(weight) <= 1000 else None


def _counted(value, singular, few, many):
    n = int(value)
    if 11 <= n % 100 <= 14:
        word = many
    elif n % 10 == 1:
        word = singular
    elif 2 <= n % 10 <= 4:
        word = few
    else:
        word = many
    return f"{n} {word}"


def attach_query(record):
    """Offer a dated label as a product record when the prompt requests the physical course."""
    q = record.get("question") or ""
    compiled = record.get("semantic_query") or {}
    r = compiled.get("retrieval") or {}
    if compiled.get("status") != "admitted" or len(r.get("products") or []) != 1 or not r.get("end"):
        return
    from course_question import standard_course_question
    names = [entity.get("source", {}).get("text") for entity in compiled.get("entities", [])
             if entity.get("kind") == "product"]
    names += [role.get("source", {}).get("text") for role in (compiled.get("analysis") or {}).get("asset_roles", [])
              if role.get("role") == "primary"]
    planned = standard_course_question(q, names)
    if not planned and not (re.search(r"\bfda\b", q, re.I) and re.search(r"расход|флакон|упаков", q, re.I)
                            and re.search(r"инструкц|label", q, re.I)):
        return
    rows = json.loads((ROOT / "catalog.json").read_text())
    products = {v.casefold() for v in r["products"]}
    eligible = []
    for row in rows:
        aliases = {row[k].casefold() for k in ("product", "brand", "proper_name")}
        if products <= aliases:
            month, year = map(int, row["revision"].split("/"))
            upper = date(year, month, monthrange(year, month)[1]).isoformat()
            if (r.get("start") or "0001-01-01") <= upper <= r["end"]:
                eligible.append((upper, row))
    if not eligible:
        return
    newest = max(v[0] for v in eligible)
    eligible = [row for day,row in eligible if day == newest]
    if len(eligible) != 1:
        return
    label = eligible[0]
    try:
        (dose, days, period, strength), quotes = _source(label['file'], label['sha256'], label['brand'],
                label['proper_name'], label['revision'], tuple(label['pages'][k] for k in ('identity','dosage','discard','supply')))
    except (ImportError, ValueError, OSError):
        return
    scenario = planned or _scenario(q, period)
    row = dict(name=label["product"], product_names=[label["product"]], source_interventions=[label["proper_name"], label["brand"]],
               kind="molecule", nct="", countries=["US"], geo_role="regulator", event="regulatory",
               event_type="prescribing_information_revision", regulatory_class="prescribing_information",
               date=newest, date_basis="label_revision_month_upper_bound", source="FDA prescribing information",
               url=label["url"], source_version=label["sha256"], source_snapshot_sha256=label["sha256"],
               source_record_id=label["file"], title=label["brand"]+" · FDA · "+label['revision'],
               status="dated_label", phase="", priority=1, asset_id="", effective_date=None,
               reason="Параметры расхода и упаковка из датированной инструкции FDA. Дата указана с точностью до месяца.",
               event_id="fda-label:" + label['sha256'])
    from semantic_enforcement import record_verdict
    if not record_verdict(row, compiled).get("passed"):
        return
    if not any(i.get("event_id") == row["event_id"] for i in record.get("items", [])):
        record.setdefault("items", []).append(row)
        record.setdefault("event_ledger", []).append({k:row[k] for k in ('event_id','event','event_type','date','date_basis','source','source_record_id','source_version','url')})
    classes = record.setdefault("query_spec", {}).setdefault("regulatory_classes", [])
    if "prescribing_information" not in classes:
        classes.append("prescribing_information")
    if not scenario:
        record['physical_course_note'] = "Для индивидуального сценария нужны однозначные масса, число полных циклов и условия дозирования и расхода."
        return
    weight, count = scenario
    # Relative study days are mapped to an arbitrary calendar anchor solely
    # to use the existing explicit_dates tool, never to assert a treatment date.
    anchor = date(2000, 1, 1)
    source = {k:label[k] for k in ('url','sha256','revision','brand','proper_name')}
    source.update(passages=quotes, date_basis="revision_month_upper_bound", available_by=newest,
                  source_mode="archived_FDA_prescribing_information", calendar_anchor="arbitrary_for_relative_course_days")
    spec = dict(duration_days=period*count, duration_basis="specified_course", calendar_assumption="fixed_days",
                start_date=anchor.isoformat(), adherence_fraction=1, pack_rounding="whole_pack_per_patient",
                price_rub_per_pack=None, price_basis=None, source_ref=label['url']+' sha256:'+label['sha256'],
                route="intravenous", product_route="intravenous", schedule="explicit_dates", dose=dose, dose_unit="mg/kg",
                body_weight_kg=weight, administration_dates=[(anchor+timedelta(days=c*period+d-1)).isoformat()
                for c in range(count) for d in days], units_per_pack=1, strength_mg_per_unit=strength,
                pack_unit="vial", dose_rounding="whole_unit_per_administration")
    row["label_course"] = {"source":source, "user_conditions":{"weight_kg":weight, "cycles":count, "cycle_days":period},
                           "spec":spec}
    if planned:
        row["label_course"]["planning_assumptions"] = {
            "full_cycles": True, "stable_weight": True, "missed_doses": 0, "dose_reductions": 0,
            "unused_vial_contents": "discarded_per_label", "origin": "conditional_planning_scenario",
        }
    from commercial_evidence import course_consumption
    result = course_consumption(spec)
    vials = _counted(result["physical_units"], "флакон", "флакона", "флаконов")
    if planned:
        record["physical_course_note"] = (
            f"Потребуется {vials}. По архивной инструкции FDA ({label['revision']}) "
            f"плановая доза составляет {dose} мг/кг внутривенно в дни {days[0]} и {days[1]} "
            f"каждого {period}-дневного цикла. При массе {weight} кг на одно введение нужно "
            f"{result['dose_mg_per_administration']} мг. Флаконов по {strength} мг на одно введение — "
            f"{result['units_per_administration']}. Число циклов — {count}, введений — {result['administrations']}. "
            f"На весь курс закупается {result['supplied_mg']} мг, вводится {result['administered_mg']} мг, "
            f"остаток к утилизации — {result['discarded_mg']} мг. Расчёт предполагает постоянную массу, "
            "полную дозу, все плановые введения и утилизацию остатка после каждого введения."
        )
        return
    record["physical_course_note"] = (
        f"Инструкция FDA {label['revision']}, {dose} мг/кг внутривенно в дни {days[0]} и {days[1]} "
        f"каждого {period}-дневного цикла. При массе {weight} кг одно введение составляет "
        f"{result['dose_mg_per_administration']} мг. Флаконов по {strength} мг на одно введение — "
        f"{result['units_per_administration']}, по одному флакону в упаковке. Число циклов — {count}. "
        f"Продолжительность курса в днях — {result['duration_days']}, число введений — {result['administrations']}. "
        f"На курс потребуется {vials}. Упаковок — {result['packs']}. Введено {result['administered_mg']} мг, "
        f"поставлено {result['supplied_mg']} мг, остаток к утилизации {result['discarded_mg']} мг. "
        "Расчёт относится к заданному сценарию без пропусков и совместного использования остатка. Цена не задана.")


def standalone_procurement(record):
    """Use a verified archived label when it supplies the entire standalone task."""
    question = record.get("question")
    compiled = record.get("semantic_query") or {}
    obligations = (compiled.get("analysis") or {}).get("obligations") or []
    if record.get("parent") or len(obligations) != 1 or obligations[0].get("kind") != "commercial_assumptions" or obligations[0].get("text") != question:
        return None
    candidate = dict(record)
    attach_query(candidate)
    rows = candidate.get("items") or []
    if len(rows) != 1 or not (rows[0].get("label_course") or {}).get("planning_assumptions"):
        return None
    from semantic_enforcement import enforce_items
    candidate = enforce_items(candidate)
    if len(candidate["items"]) != 1:
        return None
    event = candidate["items"][0]
    candidate.update(known=1, unknown_count=0, state="done", summary=candidate["physical_course_note"],
                     source_coverage=[{"source": event["source"], "status": "ok", "url": event["url"],
                                       "source_version": event["source_version"], "scope": "single_pinned_label"}])
    return candidate


def attach_card(card, events):
    """Bind the current card to the exact label and the request's typed quantities."""
    import science_runtime as science
    if not any(row.get("label_course") for row in events):
        return
    original = (card.get("research_scope") or {}).get("query") or {}
    replay = {"question": original.get("question"), "semantic_query": original.get("semantic_query")}
    attach_query(replay)
    confirmed = {r["event_id"]:r for r in replay.get("items", []) if r.get("label_course")}
    for row in events:
        if row.get("event_id") not in confirmed or confirmed[row["event_id"]]["label_course"] != row.get("label_course"):
            continue
        course = row.get("label_course")
        if not course or row.get("name", "").casefold() != (card.get("name") or "").casefold():
            continue
        basis = ("Масса и число циклов указаны в вопросе. Полный курс, постоянная масса и отсутствие снижения дозы "
                 "приняты для планового расчёта. Доза, календарь, упаковка и утилизация подтверждены архивной инструкцией FDA."
                 if course.get("planning_assumptions") else
                 "Масса, длительность и отсутствие пропусков заданы пользователем. Доза, календарь и упаковка привязаны к архивной инструкции FDA.")
        packet = {"schema":science.SCHEMA,"tool":"commercial.course_consumption",
                  "binding":science.request_binding(card),"inputs":{"spec":deepcopy(course["spec"])},
                  "basis":{"status":"assumption","owner":"economics",
                           "reason":basis,
                           "sources":[deepcopy(course["source"])]}}
        if packet not in card.setdefault("science_requests", []):
            card["science_requests"].append(packet)
