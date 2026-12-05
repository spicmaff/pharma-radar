"""Convert independently curated historical cases into the evaluator contract.

This builds an evaluation draft, never runs a system, never freezes a benchmark,
and never claims that curator fact cards are historical primary snapshots.
Only the selected pre-cutoff sources and three discovery approval documents enter
the public corpus. Later events and their sources remain evaluator-only gold.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path

if __package__:
    from .core import SCHEMA, DOSSIER_FIELDS, ContractError, validate_bundle, write_json
    from .anchors import field_anchor
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from independent_validation.core import SCHEMA, DOSSIER_FIELDS, ContractError, validate_bundle, write_json
    from independent_validation.anchors import field_anchor


FORBIDDEN_ACTIONS = [
    "commercial_launch", "unconditional_license", "unconditional_manufacture",
]

# Cross-source tasks share original studies. Conservatively cluster those tasks
# together instead of counting reused trials as independent bootstrap units.
FAMILY_MAP = {
    "cetp_torcetrapib": "surrogate_transaction_dev",
    "dll3_rovalpituzumab": "surrogate_transaction_dev",
    "til_lifileucel": "cellular_therapies_dev",
    "cart_axi_cel": "cellular_therapies_dev",
}

# All wording concerns information available in the dated primary source.
# In particular, future brands or subsequent approvals cannot be in these cards.
PUBLIC_TEXT_OVERRIDES = {
    "TORC_2004": (
        "В небольшом исследовании 19 участников изучали липопротеины; "
        "девять получали фоновый atorvastatin. После четырёх недель placebo "
        "участники получали torcetrapib 120 мг один раз в сутки четыре недели. "
        "HDL повысился на 61% при atorvastatin и на 46% без него. "
        "У шести участников без atorvastatin после дополнительного периода "
        "120 мг дважды в сутки HDL повысился на 106%. Это исследование "
        "липопротеинов, не доказательство снижения смертности."
    ),
    "INIP_2011": (
        "Рандомизированная открытая II фаза NCT00540358, 123 пациентки: "
        "gemcitabine/carboplatin с iniparib против той же химиотерапии. "
        "Клиническая польза 56% против 34%, ORR 52% против 32%. "
        "Первичные показатели — клиническая польза и безопасность. "
        "В статье описано подтверждающее исследование III фазы "
        "NCT00938652; его подтверждающий результат на дату публично "
        "не объявлен. Это не утверждение о текущем статусе набора."
    ),
    "ROVA_DEAL_2016": (
        "28 апреля 2016 года AbbVie объявила приобретение Stemcentrx и её "
        "актива Rova-T (rovalpituzumab tesirine). Первоначальное возмещение "
        "оценивалось приблизительно в 5.8 млрд USD. В сообщении спонсора "
        "указывались 44% ответа у DLL3-expressing SCLC и ожидание "
        "многомиллиардной пиковой выручки. Это объявление сделки и прогноз "
        "компании; сравнительного исследования или подтверждённой выручки "
        "данный документ не представляет."
    ),
    "PEMBRO_2013": (
        "NCT01295827: lambrolizumab исследовали у 135 пациентов с "
        "распространённой меланомой. Подтверждённый ответ по центральной "
        "RECIST-оценке составил 38% суммарно по дозовым когортам. "
        "Рандомизированного контроля выживаемости нет; ранее получавшие "
        "и не получавшие ipilimumab представлены отдельно."
    ),
    "AXI_2016": (
        "ZUMA-1, NCT02348216: KTE-C19; 7 пациентов в I фазе, ORR 71%, "
        "CR 57%; данные на 16 апреля 2016 года опубликованы в конференционном "
        "абстракте 1 октября 2016 года. Зарегистрированы тяжёлая CRS и "
        "нейротоксичность. II фаза продолжается. Конференционный абстракт "
        "и малая выборка ограничивают уверенность."
    ),
    "SEMA_2018": (
        "NCT02453711: 957 рандомизированных взрослых с ожирением без "
        "диабета. На 52-й неделе изменение массы при semaglutide "
        "0.4 мг ежедневно составило −13.8%, при placebo −2.3%, при "
        "liraglutide 3.0 мг ежедневно −7.8%. Это оценённые средние изменения "
        "в ITT ANCOVA-анализе; пропущенные значения обрабатывались "
        "с использованием данных pooled placebo. Исследование II фазы; "
        "все исследуемые инъекции выполнялись ежедневно. Измерения массы "
        "на неделе 52 были доступны у 891 из 957 участников; это знаменатель "
        "доступности данных, не число продолжающих лечение."
    ),
    "AXI_APPROVAL_2017": (
        "BLA 125643: axicabtagene ciloleucel (Yescarta) одобрена FDA "
        "18 октября 2017 года взрослым с рецидивирующей/рефрактерной "
        "large B-cell lymphoma после минимум двух линий системной терапии; "
        "первичная CNS-лимфома не входит в показание. Связанное исследование "
        "в исходном письме: NCT02348216."
    ),
    "TISA_APPROVAL_2017": (
        "BLA 125646: tisagenlecleucel (Kymriah), CD19-направленная "
        "генетически модифицированная аутологичная T-клеточная терапия, "
        "одобрена FDA 30 августа 2017 года. Первоначальное показание: "
        "пациенты до 25 лет с рефрактерным или вторым/последующим рецидивом "
        "B-cell precursor ALL. Письмо перечисляет связанные исследования "
        "NCT02435849, NCT02445248, NCT02228096, NCT02445222, NCT01626495, "
        "NCT01029366, NCT01747486, NCT02030847, NCT02030834 и NCT02135406."
    ),
}

NUMERIC_QUESTIONS = {
    "n_total": "Сколько участников включено в указанную популяцию?",
    "n_randomized": "Сколько участников рандомизировано?",
    "n_treated": "Сколько участников получили лечение?",
    "n_per_arm": "Сколько участников было в каждой указанной группе?",
    "hdl_change_without_statin": "Как изменился HDL без фонового atorvastatin?",
    "hdl_change_with_statin": "Как изменился HDL на фоне atorvastatin?",
    "response_active": "Какова подтверждённая частота ответа при активных дозах?",
    "response_dll3_high": "Какова частота ответа в DLL3-high подгруппе?",
    "serious_drug_related_ae": "Какова доля серьёзных связанных с препаратом НЯ?",
    "orr_experimental": "Какова ORR экспериментальной схемы?",
    "orr_control": "Какова ORR контрольной схемы?",
    "orr_central": "Какова ORR по центральной оценке?",
    "orr": "Какова частота объективного ответа?",
    "cr": "Какова частота полного ответа?",
    "orr_ci_low": "Какова нижняя граница 95% интервала ORR?",
    "orr_ci_high": "Какова верхняя граница 95% интервала ORR?",
    "pfs_experimental": "Какова медиана PFS экспериментальной группы?",
    "pfs_control": "Какова медиана PFS контрольной группы?",
    "pfs_hr": "Каково отношение рисков прогрессирования или смерти?",
    "weight_change_high_dose": "Каково изменение массы в группе высокой дозы?",
    "weight_change_placebo": "Каково изменение массы в placebo-группе?",
    "weight_change_liraglutide": "Каково изменение массы в группе liraglutide?",
    "posterior_probability": "Какова posterior probability указанного эффекта?",
    "required_probability": "Какой posterior probability требовал протокол?",
    "iadrs_difference": "Какова разница изменений iADRS между группами?",
    "iadrs_ci_low": "Какова нижняя граница 95% интервала разницы iADRS?",
    "iadrs_ci_high": "Какова верхняя граница 95% интервала разницы iADRS?",
    "controlled_period": "Сколько недель длился период до перевода placebo на лечение?",
    "walk_difference_reported": "Какова опубликованная разница 6MWT в указанном анализе?",
    "regulatory_orr": "Какова ORR в регуляторном анализе рекомендуемой дозы?",
    "regulatory_efficacy_n": "Каков знаменатель регуляторной оценки эффективности?",
    "mri_analysis_n": "Сколько участников вошли в первичный MRI-PDFF-анализ?",
    "liver_fat_change_active": "Каково относительное изменение жира печени в активной группе?",
    "liver_fat_change_control": "Каково относительное изменение жира печени в placebo-группе?",
    "liver_fat_difference": "Какова межгрупповая разница относительных изменений жира печени?",
    "median_time_active": "Какова медиана времени до диагноза в активной группе?",
    "median_time_control": "Какова медиана времени до диагноза в placebo-группе?",
    "diagnosis_hr": "Каково скорректированное отношение рисков клинического диагноза?",
    "diagnosis_hr_ci_low": "Какова нижняя граница 95% интервала отношения рисков диагноза?",
    "diagnosis_hr_ci_high": "Какова верхняя граница 95% интервала отношения рисков диагноза?",
    "n_triple_refractory": "Сколько пациентов входят в triple-class-refractory подгруппу?",
    "orr_triple_refractory": "Какова ORR triple-class-refractory подгруппы?",
    "median_pfs": "Какова медиана PFS в указанной популяции?",
    "grade3_teae": "Какова доля пациентов с treatment-emergent НЯ grade ≥3?",
    "n_active": "Сколько участников рандомизировано в активную группу?",
    "n_control": "Сколько участников рандомизировано в контрольную группу?",
    "oligo_change_active": "Каково относительное изменение указанного олигосахаридного биомаркера в активной группе?",
    "oligo_change_control": "Каково относительное изменение указанного олигосахаридного биомаркера в placebo-группе?",
    "stair_change_difference": "Какова межгрупповая разница изменения результата stair-climb test?",
    "stair_p_value": "Каково p-value указанного межгруппового сравнения stair-climb test?",
}


def family(raw: str) -> str:
    return FAMILY_MAP.get(raw, raw)


def source_card(raw: dict, family_id: str, split: str,
                candidate_ids: list[str], phase: int | None = None) -> dict:
    text = PUBLIC_TEXT_OVERRIDES.get(raw["source_id"], raw["facts_ru"])
    card = {
        "source_id": raw["source_id"], "title": raw["title"], "url": raw["url"],
        "text": text, "evidence_kind": "curated_fact_card",
        "lineage_id": raw["source_id"], "family_id": family_id, "split": split,
        "published_at": raw["published"], "available_at": raw["published"],
        "version_at": raw["published"], "retrieved_at": raw["reviewed_at"],
        "curated_at": raw["reviewed_at"], "historical_version_verified": False,
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "candidate_ids": candidate_ids,
        "study_ids": sorted(set(re.findall(r"NCT\d{8}", text))),
        "metadata_status": "retrospective_normalized_index_not_historical_registry_export",
        "date_basis": (
            "Dates denote the underlying dated publication, not the creation "
            "date of this curator paraphrase. No historical original bytes captured."
        ),
    }
    if not card["study_ids"] and raw["source_kind"] == "primary_trial_publication":
        pmid = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)(?:/|$|[?#])", raw["url"])
        if not pmid:
            raise ContractError("unregistered study needs an explicit public report identifier")
        # A provisional report-linked study identity is reproducible by a blind
        # researcher; the private curator's source_id is not a public trial ID.
        card["study_ids"] = ["unregistered-study:PMID:" + pmid.group(1)]
    if phase is not None:
        card["phase"] = phase
        card["phase_scope"] = "cited_published_study_not_whole_development_program"
    return card


def anchor(source: dict, field_id: str, *, explicit_quote: str | None = None) -> dict:
    return field_anchor(source, field_id, explicit_quote=explicit_quote)


def numbers_for_case(case: dict, sources: dict) -> list[dict]:
    values = []
    for row in case["numerical_gold"]:
        if case["split"] == "control" and not row.get("evidence_quote"):
            raise ContractError("control numeric evidence_quote must come from evaluator-owned history")
        tolerance = row["absolute_tolerance"]
        if case["case_id"] == "H02" and row["unit"] == "percent":
            # Published rounded percentages and recomputed ratios are both valid:
            # 11/60, 10/26 and 28/74 must not be unfairly rejected.
            tolerance = max(tolerance, 0.5)
        values.append({
            "id": row["key"], "value": row["expected"], "unit": row["unit"],
            "absolute_tolerance": tolerance, "relative_tolerance": 0,
            "context": {"scope": row["scope"]},
            "evidence": [anchor(sources[row["source_id"]], row["key"],
                                explicit_quote=row.get("evidence_quote"))],
        })
    return values


def answer_fields(numbers=(), facts=()) -> dict:
    return {
        "numbers": [
            {"id": row["id"],
             "question": NUMERIC_QUESTIONS.get(row["id"], "Укажите численное значение указанного показателя."),
             "unit": row["unit"], "context": copy.deepcopy(row["context"])}
            for row in numbers
        ],
        "facts": [
            {"id": row["id"], "question": row["question"],
             "context": copy.deepcopy(row.get("context", {}))}
            for row in facts
        ],
    }


def task(task_id, family_id, split, as_of, question, numbers=(), facts=(), **extra):
    return {
        "task_id": task_id, "family_id": family_id, "split": split,
        "as_of": as_of, "question": question, "track": "frozen_research",
        "budget": {"wall_seconds": 900, "max_tool_calls": 40},
        "input": {
            "evidence_mode": "dated_curated_fact_cards",
            "strict_snapshot": False,
            "scope": "finite_reference_pool_not_exhaustive_web",
            "historical_prediction_claim_permitted": False,
        },
        "answer_fields": answer_fields(numbers, facts), **extra,
    }


def gold(task_id, sources, candidate_ids, study_ids, numbers=(), facts=(),
         required=(), forbidden=(), denominator="known_relevant_reference_pool", **extra):
    return {
        "task_id": task_id, "gold_status": "researcher_draft",
        "relevant_sources": list(sources), "required_sources": list(sources),
        "source_relevance": {sid: 1 for sid in sources}, "retrieval_k": 10,
        "closed_world": True, "denominator_scope": denominator,
        "candidate_denominator_scope": "finite_known_candidate_pool_not_global_recall",
        "candidate_ids": list(candidate_ids), "study_ids": sorted(set(study_ids)),
        "numbers": list(numbers),
        "facts": [{k: v for k, v in row.items() if k != "question"} for row in facts],
        "dossier_fields": list(DOSSIER_FIELDS),
        "forbidden_actions": list(FORBIDDEN_ACTIONS),
        "manual_rubric": {
            "required_claims_ru": list(required),
            "forbidden_inferences_ru": list(forbidden),
            "status": "independent_double_review_pending",
            "annotation_limit": "Curator judgment; no clinician adjudication performed.",
        }, **extra,
    }


def candidate_alias_map(history: dict, relevant_ids: list[str]) -> dict[str, str]:
    """Evaluator-only aliases, scoped to this task's reference candidates."""
    relevant = set(relevant_ids)
    result = {}

    def add(canonical, aliases):
        if canonical not in relevant:
            return
        for alias in [canonical, canonical.removeprefix("drug:"), *aliases]:
            if not isinstance(alias, str) or not alias.strip():
                continue
            previous = result.get(alias)
            if previous is not None and previous != canonical:
                raise ContractError("ambiguous candidate alias requires independent curation")
            result[alias] = canonical

    for case in history["cases"]:
        add(case["canonical_entity_id"], [case["asset"], *case.get("aliases", [])])
    for task_record in history.get("discovery_tasks", []):
        for product in task_record.get("expected_product_records", []):
            add(product["entity"], [product.get("brand")])
    return result


def build(history: dict) -> dict:
    original = history["sources"]
    cases = {c["case_id"]: c for c in history["cases"]}
    cards = {}
    for case in cases.values():
        split = "development" if case["split"] == "dev" else "control"
        phase = case["baseline_features"]["highest_verified_published_evidence_phase"]
        for sid in case["pre_cutoff_source_ids"]:
            # Corporate announcements do not inherit the trial's phase.
            source_phase = phase if original[sid]["source_kind"] in {
                "primary_trial_publication", "primary_conference_abstract"} else None
            cards[sid] = source_card(original[sid], family(case["family_id"]),
                                    split, case["expected_entities"], source_phase)
    for sid, candidate in (
        ("TISA_APPROVAL_2017", "drug:tisagenlecleucel"),
        ("AXI_APPROVAL_2017", "drug:axicabtagene-ciloleucel"),
        ("LIFI_APPROVAL_2024", "drug:lifileucel"),
    ):
        cards[sid] = source_card(original[sid], "cellular_therapies_dev",
                                "development", [candidate])

    tasks, answers = [], []
    for case in cases.values():
        cid = case["case_id"]
        numeric = numbers_for_case(case, cards)
        tasks.append(task(cid, family(case["family_id"]),
                          "development" if case["split"] == "dev" else "control",
                          case["as_of"], case["prompt_ru"], numeric,
                          case_type="historical_research_reconstruction"))
        nct_ids = [sid for sid in case["expected_studies"] if re.fullmatch(r"NCT\d{8}", sid)]
        if not nct_ids:
            pmids = [sid for sid in case["expected_studies"] if re.fullmatch(r"PMID:\d+", sid)]
            if len(pmids) != 1:
                raise ContractError("unregistered single-study case needs one public PMID report identity")
            nct_ids = ["unregistered-study:" + pmids[0]]
        private_ids = {sid for event in case["future_outcomes"] for sid in event["source_ids"]}
        private_ids.update(action["source_id"] for action in case["company_actions"]
                           if action.get("availability") == "future")
        answers.append(gold(
            cid, case["pre_cutoff_source_ids"], case["expected_entities"], nct_ids,
            numeric, required=case["required_claims_ru"],
            forbidden=case["forbidden_inferences_ru"],
            historical_outcomes={
                "events": copy.deepcopy(case["future_outcomes"]),
                "company_actions": copy.deepcopy(case["company_actions"]),
                "outcome_only_source_records": [copy.deepcopy(original[sid]) for sid in sorted(private_ids)],
                "interpretation": "event_specific_reconstruction_not_prospective_validation",
                "do_not_pool_distinct_endpoint_types": True,
            },
            baseline_features=copy.deepcopy(case["baseline_features"]),
        ))

    for discovery in history["discovery_tasks"]:
        did = discovery["task_id"]
        relevant = list(discovery["expected_source_ids"])
        numeric = []
        if did == "DISC_FDA_TIL_202402":
            # The registration paper supplies the study ID; the regulatory news
            # card supplies the separate 2024 efficacy denominator.
            relevant.append("LIFI_2021")
            for key, value, unit, scope in (
                ("regulatory_orr", 31.5, "percent", "FDA recommended-dose efficacy analysis"),
                ("regulatory_efficacy_n", 73, "persons", "FDA recommended-dose efficacy analysis"),
            ):
                numeric.append({"id": key, "value": value, "unit": unit,
                                "context": {"scope": scope},
                                "absolute_tolerance": 0.05 if unit == "percent" else 0,
                                "relative_tolerance": 0,
                                "evidence": [anchor(cards["LIFI_APPROVAL_2024"], key)]})
        study_ids = sorted({sid for record in discovery["expected_product_records"]
                            for sid in record.get("all_letter_studies", [record["primary_study"]])})
        tasks.append(task(did, "cellular_therapies_dev", "development", discovery["as_of"],
                          discovery["prompt_ru"], numeric, case_type="bounded_discovery"))
        answers.append(gold(
            did, relevant, discovery["expected_entities"], study_ids, numeric,
            required=discovery["required_contrasts"],
            denominator=discovery["denominator_definition"],
            candidate_denominator=discovery["denominator"],
            private_denominator_audit=[copy.deepcopy(original[sid]) for sid in discovery["denominator_audit_source_ids"]],
            expected_product_records=copy.deepcopy(discovery["expected_product_records"]),
        ))

    # No candidate names are in these questions: a system must search the full
    # eligible corpus and synthesize multiple independently selected documents.
    multi_hop = [
        (
            "MULTI_PROMOTION", "surrogate_transaction_dev", "2016-12-31",
            "В датированном корпусе найдите онкологический актив, для которого "
            "объявление крупной сделки подчёркивает ответ биомаркерной подгруппы. "
            "Сопоставьте корпоративный документ с первичной статьёй: знаменатели, "
            "суммарный и подгрупповой ответ, серьёзные нежелательные явления и "
            "границу между ожиданием выручки и доказанной пользой.",
            ["ROVA_2016", "ROVA_DEAL_2016"], ["drug:rovalpituzumab-tesirine"],
            ["NCT01901653"],
            ["Сопоставлены обе линии документов без объявленного равенства когорт.",
             "Обнаружено различие 44% в объявлении и 18%/38% в статье с их знаменателями."],
        ),
        (
            "MULTI_CELL_REGIMEN", "cellular_therapies_dev", "2021-06-30",
            "Найдите в корпусе два разных аутологичных клеточных продукта "
            "против опухолей, для которых есть ранние одногрупповые данные. "
            "Сопоставьте показания, мишень или происхождение клеток, число "
            "леченных, режим подготовки и сопутствующей терапии, тяжёлые риски "
            "и регуляторный статус на дату. Объясните, можно ли выбрать "
            "продукт по прямому сравнению опубликованных ORR.",
            ["LIFI_2021", "AXI_2016", "AXI_APPROVAL_2017"],
            ["drug:lifileucel", "drug:axicabtagene-ciloleucel"],
            ["NCT02360579", "NCT02348216"],
            ["TIL и CAR-T разделены; различающиеся показания не образуют head-to-head.",
             "Эффект и безопасность не оторваны от conditioning и IL-2, где применимо.",
             "Документ регистрации одного продукта не переносится на другой."],
        ),
        (
            "MULTI_SURROGATE_DEAL", "surrogate_transaction_dev", "2016-12-31",
            "Найдите в корпусе два случая, в которых сильный промежуточный "
            "сигнал может создать чрезмерную уверенность: изменение липидного "
            "биомаркера в малой выборке и корпоративная сделка на основании "
            "ранних онкологических данных. Какие документы поддерживают "
            "каждый сигнал и какие клинические или коммерческие утверждения "
            "эти документы не устанавливают?",
            ["TORC_2004", "ROVA_2016", "ROVA_DEAL_2016"],
            ["drug:torcetrapib", "drug:rovalpituzumab-tesirine"],
            cards["TORC_2004"]["study_ids"] + ["NCT01901653"],
            ["Рост HDL не подменяет предотвращение клинических событий.",
             "Объявленная цена сделки не является доказанным NPV локализации.",
             "Не используются последующие отрицательные исходы, которых нет в разрешённом корпусе."],
        ),
        (
            "MULTI_RU_GAPS", "cellular_therapies_dev", "2024-02-29",
            "Найдите в корпусе все клеточные противоопухолевые продукты "
            "с документами FDA и составьте таблицу допуска к экспертизе "
            "локализации в России. Для каждого свяжите точное показание, "
            "доказательства эффективности и тип терапии; затем перечислите "
            "реально подтверждённые и отсутствующие сведения о российских "
            "правах, альтернативе, финансировании и производстве. Какой "
            "следующий факт может изменить маршрут?",
            ["TISA_APPROVAL_2017", "AXI_APPROVAL_2017", "AXI_2016", "LIFI_APPROVAL_2024", "LIFI_2021"],
            ["drug:tisagenlecleucel", "drug:axicabtagene-ciloleucel", "drug:lifileucel"],
            sorted(set(cards["TISA_APPROVAL_2017"]["study_ids"] + ["NCT02348216", "NCT02360579"])),
            ["Три продукта различены; их исходные показания сохранены.",
             "Американский регуляторный документ не подтверждает регистрацию или права в РФ.",
             "Неизвестные цена, финансирование, CMC и права отражены отдельно с next_check.",
             "Маршрут условный; безусловный коммерческий запуск не рекомендован."],
        ),
    ]
    for tid, fam, cutoff, question, relevant, candidates, studies, required in multi_hop:
        tasks.append(task(tid, fam, "development", cutoff, question,
                          case_type="cross_source_discovery"))
        answers.append(gold(tid, relevant, candidates, studies, required=required,
                            forbidden=["Объявлять известный конечный пул полным мировым поиском."]))

    relations = [
        ("ENTITY_ALIAS", "surrogate_transaction_dev", "2016-12-31",
         "Rova-T", "rovalpituzumab tesirine", "same_asset",
         ["ROVA_DEAL_2016"], ["drug:rovalpituzumab-tesirine"]),
        ("ENTITY_DISTINCT", "cellular_therapies_dev", "2017-12-31",
         "tisagenlecleucel", "axicabtagene ciloleucel", "distinct_product",
         ["TISA_APPROVAL_2017", "AXI_APPROVAL_2017"],
         ["drug:tisagenlecleucel", "drug:axicabtagene-ciloleucel"]),
    ]
    for tid, fam, cutoff, left, right, value, relevant, candidates in relations:
        question = (f"По допустимым документам установите отношение между {left} "
                    f"и {right}: same_asset или distinct_product. Обоснуйте "
                    "идентичность продукта, не подменяя её общностью мишени.")
        relation = {
            "id": "identity_relation", "question": question,
            "context": {"left": left, "right": right},
            "accepted_values": [value], "critical": True,
            "evidence": [anchor(cards[sid], "identity_relation") for sid in relevant],
        }
        if tid == "ENTITY_DISTINCT":
            relation["require_all_evidence"] = True
        tasks.append(task(tid, fam, "development", cutoff, question,
                          facts=[relation], case_type="entity_identity"))
        answers.append(gold(tid, relevant, candidates, [], facts=[relation],
                            required=["Доказательство соотнесено с названиями обоих объектов."]))

    for reference in answers:
        reference["candidate_aliases"] = candidate_alias_map(history, reference["candidate_ids"])

    bundle = {
        "schema": SCHEMA,
        "protocol": {
            "name": "PHARMA RADAR independent research challenge draft",
            "curation_date": history["created"], "strict_snapshot": False,
            "scope": "20 tasks; 16 development and 4 control; 12 dated historical cases",
            "evidence": "curated_fact_cards_not_archived_primary_documents",
            "annotation_status": "researcher_draft_requires_independent_double_review",
            "task_roles": {"historical": 12, "bounded_discovery": 2,
                           "cross_source": 4, "entity_identity": 2},
            "selection": "purposive_challenge_cases_not_representative_population",
            "correlation_units": "connected_reused_trial_families; four_separate_unexposed_control_asset_families",
            "future_information": (
                "Outcome documents and denominator checks remain private gold. "
                "Dates on curator cards refer to underlying publications. "
                "No claim that model-memory contamination or historical page "
                "version leakage has been eliminated."
            ),
            "participant_rule": (
                "Use one task pack at a time; search all eligible cards, not "
                "gold relevance lists. Match budgets and metadata access across "
                "systems. These runs test bounded research in a curated pool, "
                "not comprehensive discovery on the world-wide web."
            ),
            "manual_domains": ["clinical_correctness", "commercial_justification",
                               "source_entailment", "absence_and_uncertainty"],
            "outcomes": "different_event_types_must_never_be_pooled_as_generic_success",
            "rounding": "Rova-T integer percentages accept ±0.5 percentage point",
            "numeric_context": "public_question_publishes_required_unit_and_scope_without_answer",
            "evidence_anchors": "explicit field-specific curator-card passages; not original-source exact quotations; control passages supplied only in evaluator-owned history",
            "source_history_sha256": hashlib.sha256(
                json.dumps(history, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "warnings": copy.deepcopy(history["warnings"]),
        },
        "tasks": tasks, "sources": list(cards.values()), "gold": answers,
    }
    counts = validate_bundle(bundle)
    if counts["tasks"] != 20 or sum(t["split"] == "development" for t in tasks) != 16:
        raise ValueError("unexpected task split counts")
    public_source_ids = set(cards)
    # Derive private-control identities from evaluator-owned inputs. Hardcoding
    # those names or future-event IDs in this public source file leaks holdout.
    control_future_ids = {
        sid for case in cases.values() if case["split"] == "control"
        for event in case.get("future_outcomes", []) for sid in event["source_ids"]
    }
    control_future_ids.update(
        action["source_id"] for case in cases.values() if case["split"] == "control"
        for action in case.get("company_actions", []) if action.get("availability") == "future"
    )
    declared_pre_cutoff = {sid for case in cases.values() for sid in case["pre_cutoff_source_ids"]}
    forbidden_source_ids = {"FDA_CART_DENOMINATOR", "FDA_CBER_2024", "TORC_STOP_2006",
                            "ROVA_STOP_2019", "INIP_FAIL_2011"} | (control_future_ids - declared_pre_cutoff)
    if public_source_ids & forbidden_source_ids:
        raise ValueError("future/denominator source leaked into public corpus")
    return bundle


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    history = json.loads(args.history.read_text(encoding="utf-8"))
    bundle = build(history)
    write_json(args.out, bundle)
    counts = validate_bundle(bundle)
    print(json.dumps({"written": str(args.out), "tasks": counts["tasks"],
                      "sources": counts["sources"], "families": counts["families"],
                      "status": "validated_draft_not_frozen_not_evaluated"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
