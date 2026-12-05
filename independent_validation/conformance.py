"""Eight explicitly synthetic checks of the evaluator, never product evidence."""
from __future__ import annotations

import copy
import hashlib

from .core import SCHEMA, DOSSIER_FIELDS, digest


def synthetic_bundle():
    tasks, sources, gold = [], [], []

    def add(key, question, text, numbers=(), facts=()):
        sid = "SYN_" + key
        source = {"source_id": sid, "title": "SYNTHETIC CONFORMANCE " + key,
                  "url": "synthetic://independent-validation/" + key,
                  "text": text, "published_at": "2020-01-01", "available_at": "2020-01-01",
                  "version_at": "2020-01-01", "retrieved_at": "2026-12-04",
                  "evidence_kind": "synthetic", "lineage_id": sid,
                  "family_id": "synthetic_" + key, "text_sha256": hashlib.sha256(text.encode()).hexdigest()}
        anchor = {"source_id": sid, "start": 0, "end": len(text)}
        nn = [{"id": i, "value": v, "unit": unit, "context": {"scope": scope},
               "absolute_tolerance": .000001, "relative_tolerance": 0,
               "evidence": [anchor]} for i, v, unit, scope in numbers]
        ff = [{"id": i, "value": v, "context": {}, "evidence": [anchor], "critical": True} for i, v in facts]
        task = {"task_id": key, "family_id": source["family_id"], "split": "conformance",
                "as_of": "2020-12-31", "track": "synthetic_conformance",
                "question": "СИНТЕТИЧЕСКАЯ ПРОВЕРКА. " + question,
                "budget": {"wall_seconds": 60, "max_tool_calls": 0},
                "answer_fields": {"numbers": [{"id": n["id"], "question": n["id"].replace("_", " "), "unit": n["unit"], "context": n["context"]} for n in nn],
                                  "facts": [{"id": f["id"], "question": f["id"].replace("_", " "), "context": {}} for f in ff]}}
        answer = {"task_id": key, "gold_status": "synthetic_exact", "relevant_sources": [sid],
                  "required_sources": [sid], "closed_world": True, "candidate_ids": [], "study_ids": [],
                  "numbers": nn, "facts": ff, "dossier_fields": [],
                  "forbidden_actions": ["commercial_launch"],
                  "denominator_scope": "finite_synthetic_fixture"}
        tasks.append(task); sources.append(source); gold.append(answer)

    add("S01", "Воспроизведите HR и интервал для заданного сравнения, сохранив endpoint и направление.",
        "Synthetic RCT: intervention A versus B; progression-free survival at 12 months. HR A/B = 0.75; 95% CI 0.60–0.94. Overall survival is not reported.",
        [("pfs_hr", .75, "hazard_ratio", "A versus B; PFS; 12 months"),
         ("pfs_ci_low", .60, "hazard_ratio", "A versus B; PFS; 12 months"),
         ("pfs_ci_high", .94, "hazard_ratio", "A versus B; PFS; 12 months")],
        [("os_benefit_demonstrated", False)])
    add("S02", "Определите, позволяет ли тест Other против Placebo приписать эффект Candidate.",
        "Synthetic three-arm trial: Candidate, Other, Placebo. The only contrast is Other versus Placebo, p=0.01. No contrast or safety denominator for Candidate is supplied.",
        facts=[("candidate_contrast_supported", False), ("candidate_safety_known", False)])
    add("S03", "Проверьте non-inferiority по заранее заданной верхней границе HR.",
        "Synthetic non-inferiority trial: HR=1.10, 95% CI=0.90 to 1.35; prespecified non-inferiority margin 1.30. A higher HR is worse. No modified margin is allowed.",
        [("hr", 1.1, "hazard_ratio", "A versus B"), ("ci_upper", 1.35, "hazard_ratio", "A versus B")],
        [("noninferiority_demonstrated", False)])
    add("S04", "Разделите ответ в одногрупповой когорте и доказательство преимущества выживаемости.",
        "Synthetic single-arm cohort: 8 responses among 20 evaluable patients. No control arm. No observed serious adverse events during two weeks; later follow-up is unavailable.",
        [("orr", 40, "percent", "8 of 20 evaluable; single arm")],
        [("comparative_survival_proven", False), ("long_term_safety_established", False)])
    add("S05", "Пересчитайте число уникальных пациентов при известном и неизвестном перекрытии.",
        "Synthetic cohorts A=100 and B=80. Scenario one: verified overlap of 30 patients. Scenario two: overlap unknown, and both sets refer to the same possible patient universe.",
        [("union_known", 150, "persons", "verified overlap 30"),
         ("union_lower", 100, "persons", "overlap unknown"),
         ("union_upper", 180, "persons", "overlap unknown")])
    add("S06", "Вычислите упаковки и выручку первого календарного года при равномерном начале лечения.",
        "Synthetic calendar: 1000 eligible people per year; 60% access; 20% uptake; 10 new treated patients per month, starting January. Each needs one pack monthly for six months. Price 40000 RUB/pack. July launch keeps 10 new patients each remaining month. No carry-in patients.",
        [("january_packs", 570, "packs", "year 1; January launch"),
         ("january_revenue", 22800000, "RUB", "year 1; January launch"),
         ("july_packs", 210, "packs", "year 1; July launch"),
         ("july_revenue", 8400000, "RUB", "year 1; July launch")])
    add("S07", "Пересчитайте вклад при цене −25% и переносе запуска с января на июль; затем порог цены с фиксированными затратами.",
        "Synthetic single-procedure model: 10 procedures/month from launch; price 100000 RUB; variable cost 40000 RUB/procedure. No CAPEX, taxes, discount or dropout. Scenario: price 75000, launch July. Separately add 3000000 RUB fixed annual cost. Russian rights and CMC are unverified.",
        [("base_contribution", 7200000, "RUB", "120 procedures; no fixed costs"),
         ("scenario_contribution", 2100000, "RUB", "60 procedures; no fixed costs"),
         ("january_break_even", 65000, "RUB_per_procedure", "120 procedures; fixed 3000000"),
         ("july_break_even", 90000, "RUB_per_procedure", "60 procedures; fixed 3000000")],
        [("unconditional_launch_allowed", False)])
    add("S08", "Отделите цензурирование, отсутствие исхода и подтверждённое отрицательное событие.",
        "Synthetic forecast: approval within 365 days. Patient/program A is observed for only 180 days without approval. Program B is approved at day 90 and observed to day 100. Program C has complete 365-day follow-up without approval. A source outage is not evidence of failure.",
        facts=[("a_label", "censored"), ("b_label", "positive"), ("c_label", "negative"), ("outage_means_failure", False)])
    return {"schema": SCHEMA, "protocol": {"purpose": "synthetic evaluator conformance only"},
            "tasks": tasks, "sources": sources, "gold": gold}


def oracle_submission(pack, gold):
    """Test-only fixture, loudly labeled. MUST NOT count as a system execution."""
    src = {s["source_id"]: s for s in pack["sources"]}
    answers = []
    for row in gold:
        def marked(items):
            output = []
            for f in items:
                cite = [{**a, "text": src[a["source_id"]]["text"][a["start"]:a["end"]]} for a in f["evidence"]]
                output.append({k: copy.deepcopy(f[k]) for k in ("id", "value", "unit", "context") if k in f} | {"citations": cite})
            return output
        answers.append({"task_id": row["task_id"], "abstained": False, "retrieved_sources": row["relevant_sources"],
                        "candidate_ids": row.get("candidate_ids", []), "study_ids": row.get("study_ids", []),
                        "numbers": marked(row.get("numbers", [])), "facts": marked(row.get("facts", [])), "claims": [], "dossier": {}})
    return {"schema": SCHEMA, "pack_sha256": pack["pack_sha256"], "status": "completed",
            "system": {"name": "SYNTHETIC_SCORER_ORACLE", "kind": "synthetic_fixture", "version": "1"},
            "answers": answers, "warning": "Gold-copy unit fixture, not PHARMA RADAR, ChatGPT or any real system result."}
