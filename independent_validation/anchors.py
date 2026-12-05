"""Explicit field-level support spans in curator cards, never numeric matching.

Development quotes are public because the development references are public.
Control quotes must be supplied by the evaluator-owned history document as
``numerical_gold[*].evidence_quote``; control answers are not embedded here.
These are curator paraphrases, not quotations from archived primary papers.
"""
from __future__ import annotations

from .core import ContractError


# Each quote was selected for its field's arm/population/endpoint context.
# No substring search for a numeric value is used to infer evidentiary support.
_DEVELOPMENT_QUOTES = {
    "TORC_2004": [
        (("n_total",), "В небольшом исследовании 19 участников изучали липопротеины; девять получали фоновый atorvastatin."),
        (("hdl_change_without_statin", "hdl_change_with_statin"),
         "После четырёх недель placebo участники получали torcetrapib 120 мг один раз в сутки четыре недели. HDL повысился на 61% при atorvastatin и на 46% без него."),
    ],
    "ROVA_2016": [
        (("response_active", "response_dll3_high"),
         "При активных дозах подтверждённый ответ у 11/60 (18%); при высокой DLL3-экспрессии — 10/26 (38%)."),
        (("serious_drug_related_ae",), "Связанные с препаратом серьёзные НЯ у 28/74 (38%)."),
    ],
    "INIP_2011": [
        (("n_randomized",), "Рандомизированная открытая II фаза NCT00540358, 123 пациентки: gemcitabine/carboplatin с iniparib против той же химиотерапии."),
        (("orr_experimental", "orr_control"), "Клиническая польза 56% против 34%, ORR 52% против 32%."),
    ],
    "OLA_2012": [
        (("n_randomized",), "NCT00753545: двойное слепое плацебо-контролируемое исследование II фазы; 265 пациенток, 136 olaparib и 129 placebo."),
        (("pfs_experimental", "pfs_control", "pfs_hr"), "После ответа на платину медиана PFS 8.4 против 4.8 месяца; HR 0.35 (95% ДИ 0.25–0.49)."),
    ],
    "PEMBRO_2013": [
        (("n_total",), "NCT01295827: lambrolizumab исследовали у 135 пациентов с распространённой меланомой."),
        (("orr_central",), "Подтверждённый ответ по центральной RECIST-оценке составил 38% суммарно по дозовым когортам."),
    ],
    "LIFI_2021": [
        (("n_treated", "orr", "orr_ci_low", "orr_ci_high"), "NCT02360579, C-144-01: 66 ранее леченных пациентов, ORR 36% (95% ДИ 25–49), 2 полных и 22 частичных ответа."),
    ],
    "AXI_2016": [
        (("n_treated", "orr", "cr"), "ZUMA-1, NCT02348216: KTE-C19; 7 пациентов в I фазе, ORR 71%, CR 57%; данные на 16 апреля 2016 года опубликованы в конференционном абстракте 1 октября 2016 года."),
    ],
    "SEMA_2018": [
        (("n_randomized",), "NCT02453711: 957 рандомизированных взрослых с ожирением без диабета."),
        (("weight_change_high_dose", "weight_change_placebo", "weight_change_liraglutide"), "На 52-й неделе изменение массы при semaglutide 0.4 мг ежедневно составило −13.8%, при placebo −2.3%, при liraglutide 3.0 мг ежедневно −7.8%."),
    ],
    "LIFI_APPROVAL_2024": [
        (("regulatory_orr", "regulatory_efficacy_n"), "В анализе 73 пациентов с рекомендуемой дозой ORR 31.5%."),
    ],
    "ROVA_DEAL_2016": [
        (("identity_relation",), "28 апреля 2016 года AbbVie объявила приобретение Stemcentrx и её актива Rova-T (rovalpituzumab tesirine)."),
    ],
    "TISA_APPROVAL_2017": [
        (("identity_relation",), "BLA 125646: tisagenlecleucel (Kymriah), CD19-направленная генетически модифицированная аутологичная T-клеточная терапия, одобрена FDA 30 августа 2017 года."),
    ],
    "AXI_APPROVAL_2017": [
        (("identity_relation",), "BLA 125643: axicabtagene ciloleucel (Yescarta) одобрена FDA 18 октября 2017 года взрослым с рецидивирующей/рефрактерной large B-cell lymphoma после минимум двух линий системной терапии; первичная CNS-лимфома не входит в показание."),
    ],
}


def field_anchor(source: dict, field_id: str, *, explicit_quote: str | None = None) -> dict:
    """Resolve one preselected supporting quote; fail closed if it has drifted.

    ``explicit_quote`` comes from the private curator record when provided.
    Absence/ambiguity is a curation error, not permission to fall back to the
    entire card or to a coincidentally matching number from another context.
    """
    if not isinstance(field_id, str) or not field_id:
        raise ContractError("field-specific evidence needs a field ID")
    quote = explicit_quote
    if quote is None:
        matches = [text for fields, text in _DEVELOPMENT_QUOTES.get(source.get("source_id"), [])
                   if field_id in fields]
        if len(matches) != 1:
            raise ContractError(f"explicit curator evidence_quote required for {source.get('source_id')}/{field_id}")
        quote = matches[0]
    if not isinstance(quote, str) or not quote.strip():
        raise ContractError("curator evidence_quote must be a non-empty exact supporting passage")
    text = source.get("text")
    if not isinstance(text, str) or text.count(quote) != 1:
        raise ContractError(f"support quote absent or ambiguous in {source.get('source_id')}/{field_id}; re-curate before freeze")
    start = text.index(quote)
    return {"source_id": source["source_id"], "start": start, "end": start + len(quote)}
