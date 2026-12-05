"""Escaped, source-bound views for ordinary scientific HTML and optional MD.

No discovery, name-based join, source refetch, effect inference or raw-body
redistribution occurs here. Reported source ratios remain unoriented.
"""
from html import escape
import math
import re
from urllib.parse import quote, urlsplit

from quality_check import digest

UNKNOWN = "не установлено"
HOSTS = {"pubmed.ncbi.nlm.nih.gov", "eutils.ncbi.nlm.nih.gov",
         "www.fda.gov", "fda.gov", "www.accessdata.fda.gov", "accessdata.fda.gov"}


def _s(value):
    return str(value) if value not in (None, "", [], {}) else UNKNOWN


def _e(value):
    return escape(_s(value), quote=True)


def _md(value):
    text = escape(_s(value), quote=True).replace("\r", " ").replace("\n", " ")
    return re.sub(r"([\\*_{}\[\]()#+.!|>-])", r"\\\1", text).replace(chr(96), "\\"+chr(96))


def _url(value):
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or parts.hostname not in HOSTS or parts.username
                or parts.password or parts.port not in (None, 443)):
            return None
    except ValueError:
        return None
    return value


def _link(value, label, md=False):
    address = _url(value)
    if not address:
        return _md(label) if md else _e(label)
    if md:
        return "[" + _md(label) + "](<" + quote(address, safe="/:#?&=%+~._-") + ">)"
    return '<a href="' + escape(address, quote=True) + '" rel="noreferrer">' + _e(label) + "</a>"


def _number(value):
    return str(value) if type(value) in (int, float) and math.isfinite(value) else UNKNOWN


def clinical_status(card):
    """Use the same current-card verdict as runtime; never migrate archived data."""
    contract=card.get("clinical_intelligence")
    reason=("Контекст клинического досье не прошёл повторную проверку. "
            "Нужна явная пересборка по исходным данным; сохранённые числа не допущены.")
    if not isinstance(contract,dict):
        traces=[card.get("research_trace"),card.get("trace")]
        evidence=card.get("evidence")
        if isinstance(evidence,dict):
            traces.append(evidence.get("research_trace_binding"))
        expected=any(isinstance(trace,dict) and isinstance(trace.get("nodes"),list)
                     and any(isinstance(node,dict) and node.get("id")=="clinical_intelligence"
                             for node in trace["nodes"]) for trace in traces)
        if contract is None and not expected:
            return dict(present=False,valid=False,errors=["clinical_contract_missing"],reason=None)
        error="clinical_contract_missing" if contract is None else "clinical_contract_malformed"
        return dict(present=True,valid=False,errors=[error],reason=reason)
    try:
        from science_runtime import verify_clinical
        verdict,_=verify_clinical(card)
        valid=verdict.get("valid") is True
        return dict(present=True,valid=valid,errors=verdict.get("errors",[]),
            reason=None if valid else reason)
    except (ValueError,TypeError,KeyError,AttributeError,ImportError) as error:
        return dict(present=True,valid=False,errors=[type(error).__name__],
            reason="Контекст клинического досье не прошёл повторную проверку: "+type(error).__name__)


def publication_status(card):
    contract = card.get("clinical_intelligence")
    source = card.get("publication_evidence")
    claims = (contract.get("claims") or []) if isinstance(contract, dict) else []
    present = bool(source) or any(c.get("publication_binding") or (c.get("source") or {}).get("source_type") == "primary_publication"
                                  for c in claims if isinstance(c, dict))
    if not present:
        return {"present": False, "valid": True, "reason": None}
    check=clinical_status(card)
    return dict(present=True,valid=check["valid"],reason=check["reason"],
                errors=check["errors"])


def clinical_contract_for_export(card):
    """Only a contract bound to the current card may supply exported numbers."""
    check=clinical_status(card)
    return card.get("clinical_intelligence") if check["valid"] else None


def _publications(card):
    check = publication_status(card)
    if not check["present"] or not check["valid"]:
        return check, []
    claims = (card.get("clinical_intelligence") or {}).get("claims") or []
    rows = []
    for article in card["publication_evidence"].get("accepted", []):
        own = [c for c in claims if (c.get("publication_binding") or {}).get("pmid") == article["pmid"]]
        reported = []
        descriptive = []
        for claim in own:
            value, source = claim.get("value") or {}, claim.get("source") or {}
            if value.get("schema") == "publication-reported-observations/1" and claim.get("kind") in {"published_endpoint","study_population"}:
                descriptive.append({"value": value, "scope": claim.get("scope"),
                    "locator": source.get("locator"), "claim_id": claim.get("id"),
                    "source_quote": (source.get("extraction") or {}).get("source_quote"),
                    "evidence": (source.get("extraction") or {}).get("evidence") or []})
                continue
            if claim.get("kind") != "contrast" or value.get("measure") not in {"HR", "RR", "OR"}:
                continue
            reported.append({"endpoint": value.get("endpoint"), "measure": value.get("measure"),
                             "estimate": value.get("estimate"), "ci_pct": value.get("ci_pct"),
                             "ci_low": value.get("ci_low"), "ci_high": value.get("ci_high"),
                             "orientation": value.get("orientation") or "not_verified",
                             "locator": source.get("locator"), "claim_id": claim.get("id")})
        record = article["record"]
        qualifiers = (article.get("population") or {}).get("requested_qualifiers") or []
        cohort = [("исключить " if q.get("polarity") == "exclude" else "") +
                  str((q.get("source") or {}).get("text") or q.get("value") or UNKNOWN) for q in qualifiers]
        rows.append({"pmid": article["pmid"], "title": record.get("source_title"),
                     "date": record.get("source_publication_date"), "captured_at": record.get("captured_at"),
                     "url": record.get("url"), "locator": record.get("source_locator"),
                     "sha256": article["snapshot_sha256"], "reported": reported,
                     "descriptive": descriptive, "analysis_status": article.get("descriptive_analysis"),
                     "indication": (article.get("population") or {}).get("requested_indication"),
                     "qualifiers": cohort, "held_observations": len(article.get("held_observations") or [])})
    return check, rows


def _hex(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _regulatory(card):
    """Check the saved admission projection, without claiming raw source replay."""
    evidence = card.get("regulatory_evidence")
    if not isinstance(evidence, dict):
        return {"present": False, "valid": True}, [], {}
    records = evidence.get("records")
    receipt = evidence.get("receipt")
    valid = (evidence.get("schema") == "card-regulatory-evidence/1"
             and isinstance(records, list) and isinstance(receipt, dict)
             and receipt.get("result_sha256") == digest(records)
             and receipt.get("projected_records") == len(records)
             and evidence.get("clinical_effect_inferred") is False
             and evidence.get("historical_web_version_established") is False)
    if valid:
        for record in records:
            if not isinstance(record, dict):
                valid = False
                break
            documents = record.get("source_documents")
            indication = record.get("original_indication")
            action = record.get("original_action")
            if (not isinstance(documents, list) or not documents
                    or any(not isinstance(d, dict) or not _hex(d.get("sha256")) for d in documents)
                    or not isinstance(indication, dict) or not isinstance(action, dict)):
                valid = False
                break
            hashes = {d["sha256"] for d in documents}
            cites = indication.get("evidence")
            if (not isinstance(cites, list) or not cites
                    or any(not isinstance(c, dict) or not isinstance(c.get("source_quote"), str)
                           or not _hex(c.get("source_sha256")) or c.get("source_sha256") not in hashes
                           or not c.get("source_locator") for c in cites)
                    or action.get("source_sha256") not in hashes or not action.get("source_locator")
                    or indication.get("text") != "\n\n".join(c["source_quote"] for c in cites)
                    or not all(_hex(record.get(k)) for k in ("proof_sha256", "event_sha256", "source_snapshot_sha256"))
                    or record.get("clinical_effect_inferred") is not False
                    or record.get("historical_web_version_established") is not False):
                valid = False
                break
            # A saved ordinary card also binds this projection to its selected event.
            inputs = card.get("inputs")
            if isinstance(inputs, list):
                matches = [r for r in inputs if isinstance(r, dict)
                           and r.get("event_id") == record.get("source_event_id")
                           and r.get("source_record_id") == record.get("source_record_id")]
                if not any(r.get("name") == record.get("proper_name")
                           and r.get("date") == record.get("original_approval_date")
                           and r.get("source_snapshot_sha256") == record.get("source_snapshot_sha256")
                           and r.get("source_version") == record.get("proof_sha256") for r in matches):
                    valid = False
                    break
            links = record.get("associated_ncts") or []
            if not isinstance(links, list) or any(not isinstance(r, dict) or r.get("clinical_effect_attribution") is not False
                                                  for r in links):
                valid = False
                break
    coverage = evidence.get("coverage")
    return {"present": True, "valid": valid}, records if valid else [], coverage


def _coverage_text(coverage):
    rows = coverage if isinstance(coverage, list) else [coverage]
    labels = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        label = _s(row.get("source") or "источник") + ": " + _s(row.get("status"))
        for key, title in (("processed", "обработано"), ("found", "найдено"), ("remaining", "остаток")):
            value = row.get(key)
            if type(value) is int and value >= 0:
                label += "; " + title + " " + str(value)
        label += "; полнота этого канала " + ("заявлена источником" if row.get("complete") is True else "не подтверждена")
        labels.append(label)
    return " | ".join(labels) if labels else UNKNOWN


def _ratio(row):
    return (_s(row["measure"]) + " " + _number(row["estimate"]) + "; "
            + _number(row["ci_pct"]) + "% ДИ " + _number(row["ci_low"]) + " … " + _number(row["ci_high"]))


def _descriptive_sources(rows):
    seen=set();result=[]
    for row in rows:
        for proof in row.get("evidence") or []:
            key=(proof.get("locator"),tuple(proof.get("span") or []),proof.get("source_quote"))
            if key not in seen:
                seen.add(key);result.append(proof)
    return result


def _descriptive_text(row):
    """Human view of source-reported fields; no arithmetic or inferred arm join."""
    v = row["value"]
    labels = {"estimated_arm_mean_change": "Оценённое авторами среднее изменение",
              "reported_arm_mean_change": "Сообщённое среднее изменение",
              "reported_mean_reduction_magnitude": "Сообщённая величина снижения",
              "reported_available_followup_count": "Участники с доступным измерением",
              "reported_randomized_count": "Рандомизированы",
              "reported_arm_response_percent": "Сообщённая частота ответа",
              "reported_arm_median": "Сообщённая медиана"}
    units = {"percent_baseline_weight": "% от исходной массы", "kg": "кг",
             "participants": "участников", "percent_participants": "% участников",
             "months": "мес.", "weeks": "нед."}
    title = labels.get(v.get("statistic"), v.get("statistic") or UNKNOWN)
    value = _number(v.get("value")) + " " + units.get(v.get("unit"), _s(v.get("unit")))
    if v.get("metric") == "reported_followup_availability":
        value += " из " + _number(v.get("denominator"))
        if v.get("reported_percent") is not None:
            value += "; " + _number(v["reported_percent"]) + "% — сообщено авторами"
    pieces = [title + ": " + value, "группа: " + _s(v.get("arm"))]
    role={"primary":"первичный", "additional":"дополнительный", "secondary":"вторичный"}
    if v.get("endpoint_role") in role:
        pieces.append("исход: " + role[v["endpoint_role"]])
    dose = v.get("dose")
    if dose:
        frequencies={"once_daily":"один раз в сутки", "once_weekly":"один раз в неделю"}
        routes={"subcutaneous":"подкожно", "oral":"внутрь", "intravenous":"внутривенно"}
        pieces += ["доза: " + _number(dose.get("value")) + " " + _s(dose.get("unit")),
                   frequencies.get(dose.get("frequency"), UNKNOWN),
                   routes.get(dose.get("route"), "путь введения не установлен")]
    if v.get("timeframe"):
        pieces.append("срок: " + _s(v["timeframe"]))
    if row.get("scope") == "regimen":
        pieces.append("результат комбинационной схемы; эффективность монотерапии не установлена")
    if v.get("metric") == "reported_response_proportion":
        pieces.append("знаменатель группы и число ответивших не выведены из процента")
    return "; ".join(pieces)


def render_html(card, *, include_unified=True):
    out = []
    context=clinical_status(card)
    if context["present"] and not context["valid"]:
        out.append('<section class="clinical-context-invalid"><h3>Научный контекст</h3><p>'
                   +_e(context["reason"])+" Сохранённые разделы не показаны.</p></section>")
        return "".join(out)
    check, papers = _publications(card)
    if check["present"]:
        out.append('<section class="primary-publication-evidence"><h3>Первичные публикации и границы вывода</h3>')
        if not check["valid"]:
            out.append("<p>" + _e(check["reason"]) + " Численные публикационные оценки не показаны.</p>")
        else:
            out.append("<p>Показаны только допущенные статьи этой карточки. Полнота литературы вне этой выборки не установлена.</p>")
            for paper in papers:
                out.append("<h4>" + _link(paper["url"], "PMID " + paper["pmid"]) + " · " + _e(paper["title"]) + "</h4>")
                out.append("<p>Опубликовано: " + _e(paper["date"]) + ". Capture: " + _e(paper["captured_at"])
                           + ". Текущие байты не объявляются исторической веб-версией.</p>")
                out.append("<p>Показание: " + _e(paper["indication"]) + ". Ограничения когорты: "
                           + _e("; ".join(paper["qualifiers"]) or "отдельно не заданы") + ".</p>")
                for row in paper["reported"]:
                    out.append("<p><b>" + _e(row["endpoint"]) + "</b> · сообщено авторами: " + _e(_ratio(row))
                               + ". Направление: " + _e(row["orientation"]) + "; клиническая польза не установлена.<br><small>"
                               + _e(row["locator"]) + "</small></p>")
                for row in paper["descriptive"]:
                    out.append("<p><b>" + _e(row["value"].get("endpoint")) + "</b> · " + _e(_descriptive_text(row))
                               + ".<br><small>" + _e(row["locator"]) + "</small></p>")
                if paper["descriptive"]:
                    out.append("<p>Это опубликованные описательные наблюдения. Сравнительный эффект, SD/SE и доверительный интервал не вычислялись; клиническая польза и причинность не установлены.</p>")
                    proofs=_descriptive_sources(paper["descriptive"])
                    out.append("<details><summary>Исходные фрагменты наблюдений и назначения групп</summary>" +
                        "".join("<blockquote>"+_e(proof["source_quote"])+"</blockquote><p><small>"+
                                _e(proof["locator"])+": "+_e(str(proof["span"][0])+"–"+str(proof["span"][1]))+
                                "</small></p>" for proof in proofs)+"</details>")
                if paper["analysis_status"]:
                    out.append("<p>Ответ частичный: описательные данные извлечены. Сравнительная оценка, долгосрочная безопасность, подтверждение в другой фазе и рыночные входы требуют отдельной проверки.</p>")
                if not paper["reported"]:
                    out.append("<p>Однозначное опубликованное HR/RR/OR с интервалом: не установлено.</p>")
                out.append("<p><small>Недопущенных численных фрагментов: " + str(paper["held_observations"])
                           + ". Источник SHA-256: " + _e(paper["sha256"]) + ".</small></p>")
            out.append("<p>PMID обозначает документ. Независимость исследований, NNT, переносимость эффекта и причинный вывод не установлены.</p>")
        out.append("</section>")
    status, records, coverage = _regulatory(card)
    if status["present"]:
        out.append('<section class="regulatory-source-evidence"><h3>Оригинальные решения FDA</h3>')
        if not status["valid"]:
            out.append("<p>Привязка сохранённой регуляторной проекции к источникам не прошла проверку. Реквизиты решения не допущены для экспорта.</p>")
        elif not records:
            out.append("<p>Допущенное первоначальное решение FDA: не установлено.</p>")
        for row in records:
            out.append("<h4>" + _e(row.get("proper_name")) + "</h4><p>FDA proper name; статус WHO INN отдельно не установлен. "
                       + "Торговое название: " + _e(row.get("brand")) + ". BLA: " + _e(row.get("bla"))
                       + ". Первоначальная дата одобрения: " + _e(row.get("original_approval_date"))
                       + ". Территория: " + _e(row.get("regulatory_jurisdiction")) + ".</p>")
            indication = row.get("original_indication") or {}
            out.append("<p><b>Исходное показание.</b> " + _e(indication.get("text")) + "</p>")
            for evidence in [row.get("original_action") or {}, *indication.get("evidence", [])]:
                out.append("<p><small>" + _link(evidence.get("source_url"), evidence.get("source_locator"))
                           + " · SHA-256 " + _e(evidence.get("source_sha256")) + "</small></p>")
            for document in row.get("source_documents") or []:
                out.append("<p><small>" + _link(document.get("url"), document.get("role"))
                           + " · capture " + _e(document.get("fetched_at"))
                           + " · SHA-256 " + _e(document.get("sha256")) + "</small></p>")
            conflict = row.get("index_date_conflict")
            if conflict:
                out.append("<p>Дата текущего каталога: " + _e(conflict.get("index")) + "; оригинального письма: "
                           + _e(conflict.get("original_letter")) + ". Различие сохранено.</p>")
            links = row.get("associated_ncts") or []
            out.append("<p>Связанные NCT: " + _e(", ".join(str(v.get("nct")) for v in links) if links else None)
                       + ". Это ссылки из регуляторного документа; клинический эффект препарата из этой связи не выводится.</p>")
            out.append("<p><small>Proof SHA-256: " + _e(row.get("proof_sha256")) + "</small></p>")
        out.append("<p>Статус охвата запроса: " + _e(_coverage_text(coverage))
                   + ". Сверена сохранённая проекция допуска; исходные FDA байты при экспорте повторно не загружались. Текущий FDA OTP каталог ограничивает рамку поиска; мировой охват не установлен. "
                   "Эквивалентность производства, права и разрешение реализации не установлены этим событием.</p></section>")
    if include_unified and (not context["present"] or context["valid"]):
        from unified_decision import render_html as unified_html
        out.append(unified_html(card.get("unified_decision")))
    return "".join(out)


def render_markdown(card):
    """Pure optional view; no new public endpoint or name-based graph join."""
    out = ["# " + _md(card.get("name") or card.get("key")), ""]
    context=clinical_status(card)
    if context["present"] and not context["valid"]:
        out += ["## Научный контекст", "", _md(context["reason"]), ""]
        return "\n".join(out)
    recommendation = (card.get("unified_decision") or {}).get("recommendation") or {}
    out += ["## Исследовательское решение", "", _md(recommendation.get("text")), "",
            "Допуск к реализации: " + _md("не выдан" if recommendation.get("implementation_allowed") is False else UNKNOWN) + ".", ""]
    check, papers = _publications(card)
    if check["present"]:
        out += ["## Первичные публикации", ""]
        if not check["valid"]:
            out += [_md(check["reason"]) + " Численные оценки не показаны.", ""]
        for paper in papers:
            out += ["### PMID " + _md(paper["pmid"]), "", _md(paper["title"]), "",
                    "Публикация: " + _md(paper["date"]) + "; capture: " + _md(paper["captured_at"]) + ".", "",
                    "Показание: " + _md(paper["indication"]) + "; ограничения когорты: "
                    + _md("; ".join(paper["qualifiers"]) or "отдельно не заданы") + ".", ""]
            for row in paper["reported"]:
                out += [_md(row["endpoint"]) + " — сообщено авторами: " + _md(_ratio(row)) + ". Направление: "
                        + _md(row["orientation"]) + "; клиническая польза не установлена.", "",
                        "Локатор: " + _md(row["locator"]) + ".", ""]
            for row in paper["descriptive"]:
                out += [_md(row["value"].get("endpoint")) + " — " + _md(_descriptive_text(row)) + ".", "",
                        "Локатор: " + _md(row["locator"]) + ".", ""]
            if paper["descriptive"]:
                out += ["Опубликованные описательные наблюдения. Сравнительный эффект, SD/SE и интервал не вычислялись; клиническая польза не установлена.", ""]
                for proof in _descriptive_sources(paper["descriptive"]):
                    out += ["Исходный фрагмент: «"+_md(proof["source_quote"])+"».", "",
                            "Локатор: "+_md(proof["locator"])+": "+str(proof["span"][0])+"–"+str(proof["span"][1])+".", ""]
            if paper["analysis_status"]:
                out += ["Ответ частичный: сравнение, долгосрочная безопасность, подтверждение в другой фазе и рынок требуют отдельной проверки.", ""]
            if not paper["reported"]:
                out += ["Однозначное опубликованное HR/RR/OR с интервалом: не установлено.", ""]
            out += [_link(paper["url"], "Источник PMID " + paper["pmid"], True), "",
                    "SHA-256: " + _md(paper["sha256"]) + ".", ""]
        out += ["Полнота вне выборки, независимость исследований, NNT и переносимость эффекта не установлены. "
                "Текущие байты не объявляются исторической веб-версией.", ""]
    check, records, coverage = _regulatory(card)
    if check["present"]:
        out += ["## Оригинальные решения FDA", ""]
        if not check["valid"]:
            out += ["Привязка сохранённой регуляторной проекции к источникам не прошла проверку.", ""]
        elif not records:
            out += ["Допущенное первоначальное решение FDA: не установлено.", ""]
        for row in records:
            out += ["### " + _md(row.get("proper_name")), "", "FDA proper name; статус WHO INN отдельно не установлен.", "",
                    "BLA: " + _md(row.get("bla")) + "; торговое название: " + _md(row.get("brand"))
                    + "; первоначальная дата: " + _md(row.get("original_approval_date")) + ".", "",
                    "**Исходное показание.** " + _md((row.get("original_indication") or {}).get("text")), ""]
            for evidence in [row.get("original_action") or {}, *(row.get("original_indication") or {}).get("evidence", [])]:
                out += [_link(evidence.get("source_url"), evidence.get("source_locator"), True)
                        + " · SHA-256 " + _md(evidence.get("source_sha256")), ""]
            for document in row.get("source_documents") or []:
                out += [_link(document.get("url"), document.get("role"), True) + " · capture "
                        + _md(document.get("fetched_at")) + " · SHA-256 " + _md(document.get("sha256")), ""]
            associated = ", ".join(str(v.get("nct")) for v in row.get("associated_ncts") or [])
            out += ["Proof SHA-256: " + _md(row.get("proof_sha256")) + ".", "",
                    "Связанные NCT: " + _md(associated or None)
                    + ". Только связи регуляторного документа; клинический эффект из них не выводится.", ""]
        out += ["Охват запроса: " + _md(_coverage_text(coverage)) + ". Сверена сохранённая проекция допуска; исходные FDA байты при экспорте повторно не загружались. Рамка текущего FDA OTP каталога ограничена; "
                "мировой охват, права и производственная эквивалентность не установлены.", ""]
    return "\n".join(out)
