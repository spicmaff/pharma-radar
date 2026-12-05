#!/usr/bin/env python3
"""Offline, source-versioned clinical case experiment; never opens a live DB."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_FIXTURE = ROOT / "fixtures" / "clinical_intelligence_cases.json"


def load_fixture(path: Path = DEFAULT_FIXTURE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_fixture(data: dict) -> list[str]:
    """Catch source/denominator/cohort mistakes before invoking any calculation."""
    errors = []
    sources = data.get("sources", {})
    ids = set()
    for case in data.get("cases", []):
        cid = case.get("case_id")
        if not cid or cid in ids:
            errors.append(f"duplicate_or_missing_case_id:{cid}")
        ids.add(cid)
        arm_ids = set(case.get("arm_ids", []))
        if not arm_ids:
            errors.append(f"{cid}:missing_arm_scope")
        outcome_ids = set()
        for outcome in case.get("binary_outcomes", []):
            oid = outcome.get("outcome_id")
            if not oid or oid in outcome_ids:
                errors.append(f"{cid}:duplicate_or_missing_outcome_id:{oid}")
            outcome_ids.add(oid)
            if outcome.get("endpoint") in {"OS", "PFS", "DOR", "EFS"}:
                errors.append(f"{cid}:{oid}:censored_survival_is_not_binary")
            for arm in outcome.get("arms", []):
                e, n = arm.get("events"), arm.get("total")
                if type(e) is not int or type(n) is not int or n <= 0 or not 0 <= e <= n:
                    errors.append(f"{cid}:{oid}:invalid_exact_counts")
                if arm.get("arm_id") not in arm_ids:
                    errors.append(f"{cid}:{oid}:unknown_arm")
        for group in ("binary_outcomes", "reported_outcomes", "survival_event_counts"):
            for outcome in case.get(group, []):
                sid = outcome.get("source_id")
                if sid not in sources:
                    errors.append(f"{cid}:{group}:unknown_source:{sid}")
                elif not sources[sid].get("publication_date") or not sources[sid].get("url"):
                    errors.append(f"{cid}:{group}:incomplete_source:{sid}")
                if not outcome.get("source_locator"):
                    errors.append(f"{cid}:{group}:missing_locator")
                for aid in outcome.get("comparator_arms", []):
                    if aid not in arm_ids:
                        errors.append(f"{cid}:{group}:unknown_comparator")
        if not case.get("data_gaps"):
            errors.append(f"{cid}:missing_limitations")
    return errors


def snapshot_checks(sources: dict, directory: Path) -> list[dict]:
    results = []
    for sid, source in sources.items():
        snapshot = source.get("snapshot")
        if not snapshot:
            results.append({"source_id": sid, "status": "not_snapshotted",
                            "reason": "Verified source reference retained; no local XML snapshot."})
            continue
        path = directory / snapshot["file"]
        if not path.is_file():
            results.append({"source_id": sid, "status": "skipped",
                            "reason": "Optional primary-source snapshot absent on this machine."})
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        results.append({"source_id": sid, "status": "passed" if actual == snapshot["sha256"] else "failed",
                        "expected_sha256": snapshot["sha256"], "actual_sha256": actual})
    return results


def published_ci_checks(data: dict) -> list[dict]:
    """An external numeric oracle: exact intervals rounded in the primary paper."""
    from clinical_statistics import binary_single

    checks = []
    for case in data["cases"]:
        for outcome in case.get("binary_outcomes", []):
            for arm in outcome["arms"]:
                references = [x for x in case.get("reported_outcomes", [])
                              if x.get("endpoint") == outcome["endpoint"]
                              and x.get("arm_id") == arm["arm_id"]
                              and x.get("method") == "Clopper–Pearson"
                              and x.get("ci95")]
                for ref in references:
                    result = binary_single(arm["events"], arm["total"])
                    exact = result.get("estimates", {}).get("exact_proportion")
                    identity = {"case_id": case["case_id"], "outcome_id": outcome["outcome_id"],
                                "arm_id": arm["arm_id"], "source_id": ref["source_id"],
                                "source_locator": ref["source_locator"]}
                    if not exact or exact.get("status") == "not_estimable":
                        checks.append({**identity, "status": "skipped",
                                       "reason": "Exact Clopper–Pearson implementation/dependency unavailable."})
                        continue
                    calculated = exact.get("ci")
                    tolerance = 0.00051
                    passed = isinstance(calculated, (list, tuple)) and len(calculated) == 2 and all(abs(x-y) <= tolerance
                                                      for x, y in zip(calculated, ref["ci95"]))
                    checks.append({**identity, "status": "passed" if passed else "failed",
                                   "calculated_ci": calculated, "published_ci": ref["ci95"],
                                   "tolerance_probability": tolerance})
    return checks


def summarize_contract(contract: dict) -> dict:
    by_operation = Counter(x["operation"] for x in contract.get("calculations", []))
    by_status = Counter(x["status"] for x in contract.get("calculations", []))
    reason_counts = Counter()
    estimates_without_full_uncertainty = []
    for calculation in contract.get("calculations", []):
        result = calculation["result"]
        for reason in result.get("reason_codes", []):
            reason_counts[reason] += 1
        for metric, estimate in result.get("estimates", {}).items():
            if isinstance(estimate, dict) and (estimate.get("status") in
                                               {"not_estimable", "estimate_only", "abstained"}
                                               or estimate.get("reason_codes")):
                estimates_without_full_uncertainty.append({
                    "calculation_id": calculation["id"], "operation": calculation["operation"],
                    "metric": metric, "status": estimate.get("status"),
                    "reason_codes": estimate.get("reason_codes", [])})
    return {"claim_count": len(contract.get("claims", [])),
            "calculation_counts_by_operation": dict(sorted(by_operation.items())),
            "calculation_counts_by_status": dict(sorted(by_status.items())),
            "reason_counts": dict(sorted(reason_counts.items())),
            "estimates_without_full_uncertainty": estimates_without_full_uncertainty,
            "interpretation": "Execution inventory, not quality, efficacy or completeness scores."}


def exercise_research_packet(case: dict, sources: dict, as_of: str, contract: dict) -> dict:
    """Explicit extra-research import; does not claim free-text retrieval succeeded."""
    from clinical_intelligence import analyze_case, apply_research_packet, validate_contract
    from quality_check import digest

    empty_case = deepcopy(case)
    for field in ("binary_outcomes", "reported_outcomes", "survival_event_counts"):
        empty_case[field] = []
    empty_contract = analyze_case(empty_case, sources, as_of=as_of)
    card = {"key": case["case_id"], "name": case["study_id"],
            "conditions": [case["indication"]],
            "clinical": [{"nct": case["nct_id"], "role": "EXPERIMENTAL",
                          "cohort_status": "in_scope", "conditions": deepcopy(case["population"])}],
            "policy": {"route": "research", "status": "pending_general_acceptance"},
            "clinical_intelligence": empty_contract}
    original = deepcopy(card)
    packet = {"schema": "clinical-research-packet/1", "public_sources_only": True,
              "curator": "source-versioned offline benchmark",
              "binding": {"asset": card["key"], "as_of": as_of,
                          "scope_hash": digest({"conditions": card["conditions"],
                                                "clinical": [case["nct_id"]]})},
              "claims": deepcopy(contract["claims"])}
    enriched = apply_research_packet(card, packet)
    preserved = all(enriched["policy"].get(k) == v for k, v in original["policy"].items())
    return {"mode": "explicit_curated_packet_import_into_isolated_test_card",
            "source_card_unchanged": card == original, "existing_policy_preserved": preserved,
            "validation": validate_contract(enriched["clinical_intelligence"], recompute=True),
            "summary": summarize_contract(enriched["clinical_intelligence"]),
            "contract": enriched["clinical_intelligence"],
            "free_text_retrieval_claimed": False}


def build_report(data: dict, as_of: str, fixture_sha256: str, snapshot_dir: Path) -> dict:
    from clinical_intelligence import analyze_case

    errors = validate_fixture(data)
    if errors:
        raise ValueError("; ".join(errors))
    code_hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                   for name in ("clinical_intelligence.py", "clinical_statistics.py",
                                "clinical_registry_results.py", "clinical_criterion_requirements.py",
                                "checks/clinical_intelligence_cases.py")}
    contracts = []
    for case in data["cases"]:
        contract = analyze_case(case, data["sources"], as_of=as_of)
        if not isinstance(contract, dict):
            raise TypeError("analyze_case must return a serializable evidence contract")
        contracts.append({"case_id": case["case_id"], "study_id": case["study_id"],
                          "data_cutoff": case.get("data_cutoff"), "contract": contract,
                          "execution_summary": summarize_contract(contract),
                          "declared_data_gaps": case.get("data_gaps", [])})
    packet_replay = exercise_research_packet(data["cases"][0], data["sources"], as_of,
                                             contracts[0]["contract"])
    if code_hashes != {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                       for name in code_hashes}:
        raise RuntimeError("Calculation source changed during experiment; rerun after editing stops.")
    return {
        "schema_version": "clinical-intelligence-case-results/1",
        "as_of": as_of,
        "data_class": "public_aggregate_trial_data",
        "fixture_sha256": fixture_sha256,
        "code_sha256": code_hashes,
        "runtime": {"python": platform.python_version()},
        "source_snapshot_checks": snapshot_checks(data["sources"], snapshot_dir),
        "published_ci_checks": published_ci_checks(data),
        "cases": contracts,
        "explicit_research_packet_replay": packet_replay,
        "limitations": [
            "Five manually curated frozen analyses; no systematic-review completeness claim.",
            "No patient-level survival or target-population covariate data.",
            "No calibrated trial-success forecast or comparative single-arm causal estimate.",
            "Source snapshot absence is explicit and never replaced with fabricated counts.",
        ],
    }


def render_summary(report: dict) -> str:
    lines = ["# Проверка реальных клинических случаев", "",
             f"Дата анализа: {report['as_of']}. Данные публичные, агрегированные, с фиксированными срезами.", "",
             "| Исследование | Срез | Объявленные ограничения |",
             "| --- | --- | --- |"]
    for row in report["cases"]:
        reasons = "; ".join(g["reason"] for g in row["declared_data_gaps"])
        lines.append(f"| {row['study_id']} | {row['data_cutoff'] or 'не установлен'} | {reasons} |")
    lines += ["", "## Выполнение расчётов", "",
              "Числа ниже описывают выполненные операции и причины отказа. Это не оценки качества или полноты доказательств.", "",
              "| Исследование | Операции | Статусы | Причины ограничений |",
              "| --- | --- | --- | --- |"]
    for row in report["cases"]:
        summary = row["execution_summary"]
        operations = ", ".join(f"{k}: {v}" for k, v in summary["calculation_counts_by_operation"].items())
        statuses = ", ".join(f"{k}: {v}" for k, v in summary["calculation_counts_by_status"].items())
        reasons = ", ".join(f"{k}: {v}" for k, v in summary["reason_counts"].items()) or "Нет полного отказа; ограничения отдельных оценок в JSON"
        lines.append(f"| {row['study_id']} | {operations} | {statuses} | {reasons} |")
    lines += ["", "## Вычисленные контрасты", "",
              "Бинарные контрасты при разном времени наблюдения описательные. Для KM-точек без Greenwood SE "
              "NNT приведён только как условная точечная оценка без доверительного интервала.", "",
              "| Исследование | Исход и направление | Разность | RR | OR | NNT/NNH |",
              "| --- | --- | --- | --- | --- | --- |"]
    for row in report["cases"]:
        claims = {c["id"]: c for c in row["contract"]["claims"]}
        for calc in row["contract"]["calculations"]:
            if calc["status"] != "calculated" or calc["operation"] not in {"binary_comparison", "landmark_comparison"}:
                continue
            value = claims[calc["input_claim_ids"][0]]["value"]
            control = claims[calc["input_claim_ids"][1]]["value"]
            endpoint = value.get("endpoint", "") + f": {value.get('arm')} vs {control.get('arm')}"
            if value.get("timepoint_months") is not None:
                endpoint += f"; {value['timepoint_months']} месяцев"
            estimates = calc["result"]["estimates"]
            def fmt(item):
                if not item or item.get("value") is None:
                    return "не вычислено"
                out = f"{item['value']:.6g}"
                if item.get("ci") is not None:
                    out += " [" + "; ".join(f"{v:.6g}" for v in item["ci"]) + "]"
                else:
                    out += " (без ДИ)"
                return out
            diff = estimates.get("risk_difference") or estimates.get("survival_difference")
            needed = estimates.get("number_needed")
            lines.append(f"| {row['study_id']} | {endpoint} | {fmt(diff)} | "
                         f"{fmt(estimates.get('risk_ratio'))} | {fmt(estimates.get('odds_ratio'))} | {fmt(needed)} |")
    packet = report["explicit_research_packet_replay"]
    lines += ["", "## Дополнительное исследование через контракт", "",
              "Проверен явный импорт опубликованных фактов в изолированную тестовую карточку. "
              "Это отдельный импорт, не утверждение об автоматическом поиске по свободному вопросу.",
              f"Валидность: {packet['validation']['valid']}; исходная карточка сохранена: "
              f"{packet['source_card_unchanged']}; прежняя политика сохранена: {packet['existing_policy_preserved']}.",
              "", "## Проверка опубликованных доверительных интервалов", ""]
    for check in report["published_ci_checks"]:
        lines.append(f"- {check['case_id']}, {check['arm_id']}: {check['status']}; "
                     f"расчёт {check.get('calculated_ci')}, публикация {check.get('published_ci')}; "
                     f"{check.get('reason', 'допуск равен округлению публикации')}.")
    lines += ["", "Полные проверяемые контракты и причины пропусков находятся в clinical_cases_results.json.",
              "Выход не является клинической рекомендацией или автоматическим портфельным рейтингом.", ""]
    return "\n".join(lines)


def numeric_extract(report: dict) -> dict:
    """Small reviewable extract; reported HR and newly calculated effects stay labeled."""
    rows = []
    interesting_binary = {"ORR", "CR_CRI", "AUTO3_RELATED_CRS_GRADE_3_PLUS_LEE"}
    for row in report["cases"]:
        contract = row["contract"]
        claims = {c["id"]: c for c in contract["claims"]}
        selected = []
        for calc in contract["calculations"]:
            inputs = [claims[cid] for cid in calc["input_claim_ids"]]
            first = inputs[0]["value"]
            operation = calc["operation"]
            if (operation == "binary_single" and first.get("endpoint") not in interesting_binary):
                continue
            if operation not in {"binary_single", "binary_comparison", "landmark_comparison", "published_ratio"}:
                continue
            selected.append({"operation": operation, "endpoint": first.get("endpoint"),
                             "status": calc["status"],
                             "evidence_class": "published_effect_preserved" if operation == "published_ratio"
                                               else "reproducible_calculation",
                             "arms": [c["value"].get("arm") or c["value"].get("comparator_arms")
                                      for c in inputs],
                             "time_horizon": calc["result"].get("time_horizon"),
                             "estimates": calc["result"].get("estimates"),
                             "limitations": calc["result"].get("limitations"),
                             "reason_codes": calc["result"].get("reason_codes"),
                             "sources": list(dict.fromkeys(c["source"]["url"] for c in inputs))})
        rows.append({"study_id": row["study_id"], "data_cutoff": row["data_cutoff"],
                     "contract_hash": contract["contract_hash"], "selected_results": selected})
    return {"schema_version": "clinical-intelligence-numeric-extract/1",
            "as_of": report["as_of"], "fixture_sha256": report["fixture_sha256"],
            "interpretation": "Descriptive effects and conditional fixed-horizon arithmetic; no ranking.",
            "cases": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--as-of", default="2026-12-04")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    raw = args.fixture.read_bytes()
    data = json.loads(raw)
    report = build_report(data, args.as_of, hashlib.sha256(raw).hexdigest(),
                          args.output_dir / "source_snapshots")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "clinical_cases_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (args.output_dir / "clinical_cases_summary.md").write_text(render_summary(report), encoding="utf-8")
    (args.output_dir / "clinical_cases_numeric_extract.json").write_text(
        json.dumps(numeric_extract(report), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    failed = [x for x in report["published_ci_checks"] + report["source_snapshot_checks"]
              if x["status"] == "failed"]
    print(json.dumps({"cases": len(report["cases"]),
                      "published_ci_checks": report["published_ci_checks"],
                      "failures": len(failed),
                      "output": str(args.output_dir / "clinical_cases_results.json")},
                     ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
