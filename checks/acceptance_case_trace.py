"""Offline free-query → ranking → HTML → archive replay on four dated registry records.

Run with the project's Python: python checks/acceptance_case_trace.py OUTPUT_DIRECTORY
Optionally pass --archive-data /path/to/archived/var to trace the original 851-card run.
Every mode uses a new database. Only the four public ClinicalTrials.gov responses and
the saved demonstration window are in scope. Other external providers are unavailable.
"""
import argparse
from copy import deepcopy
import hashlib
from html import unescape
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FROZEN = ROOT / "fixtures" / "acceptance_case_trace.json"
WINDOW = ROOT / "static" / "window2.json"
ARCHIVE = "7530b997d9aa43bbad4efa0d97693c1b"
QUESTION = ("Найди клинические исследования лекарственных молекул и клеточных продуктов "
            "в США, Японии и Китае за 28.11.2026–04.12.2026.")
CASES = {
    "NCT01081951": "olaparib",
    "NCT05113251": "Trastuzumab Deruxtecan",
    "NCT06213636": "CD19/CD22-CAR T cells",
    "NCT05964413": "vilobelimab",
}


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def selected_inputs():
    from quality_check import digest
    window = read(WINDOW)
    assert digest(window["rows"]) == window["sha256"]
    selected = {row["nct"]: row for row in window["rows"] if row["nct"] in CASES}
    fixtures = read(FROZEN)
    assert selected.keys() == fixtures.keys() == CASES.keys()
    for nct, row in selected.items():
        p = fixtures[nct]["projection"]["protocolSection"]
        assert p["identificationModule"]["nctId"] == nct
        source_day = p["statusModule"][row["date_basis"]]["date"]
        assert source_day == row["date"] and p["statusModule"]["overallStatus"] == row["status"]
        assert CASES[nct].casefold() in {v.casefold() for v in row["interventions"]}
    return fixtures, selected


def historical_cards(data):
    from quality_check import digest
    question = read(data / "questions" / (ARCHIVE + ".json"))
    ledger = data / "decisions-v5" / ARCHIVE
    status = read(ledger / "status.json")
    assert status["hash"] == digest(question["items"])
    rows = {r["name"].casefold(): r for r in status["rows"]}
    records = {}
    for nct, name in CASES.items():
        row = rows[name.casefold()]
        file = ledger / (row["key"] + ".json")
        card = read(file)
        assert card["key"] == row["key"] and card["input_hash"] == status["hash"]
        assert any(it.get("nct") == nct for it in question["items"])
        assert any(it["nct"] == nct for it in card["inputs"])
        records[nct] = {"key": row["key"], "name": card["name"], "bucket": card["triage"]["bucket"],
                        "study": card["triage"]["study"], "role": card["roles"][nct],
                        "trace_hash": card["trace"]["hash"], "file_sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
    return {"id": ARCHIVE, "question": question["question"], "hash": status["hash"],
            "total": status["total"], "source": "historical outputs (read-only)", "cases": records}


def worker(output, job):
    speed = "fast" if job == "fast" else "full"
    import decision_clinic
    import decision_geo
    import decision_hub
    import query_engine
    import store
    from quality_check import digest

    sources, rows = selected_inputs()
    if job == "mask-stop":
        status = sources["NCT05964413"]["projection"]["protocolSection"]["statusModule"]
        status["overallStatus"] = "UNKNOWN"
        status.pop("whyStopped")
    if job == "admin-date":
        status = sources["NCT05113251"]["projection"]["protocolSection"]["statusModule"]
        status["lastUpdatePostDateStruct"]["date"] = "2026-12-04"
    store.init()
    unexpected = []

    def offline(event, args):
        if event == "socket.connect":
            unexpected.append(str(args[1]))
            raise RuntimeError("The case trace is offline")
    sys.addaudithook(offline)

    def page(region, group, start, end, condition, token, bucket):
        # Model only the selection of a fixed registry source page, never its normalization.
        assert not token and not condition
        key = {"results": "resultsFirstPostDateStruct", "first": "studyFirstPostDateStruct",
               "updates": "lastUpdatePostDateStruct", "cells": "lastUpdatePostDateStruct"}[group]
        cases = []
        for nct, item in sources.items():
            p = item["projection"]["protocolSection"]
            locations = {v["country"] for v in p["contactsLocationsModule"]["locations"]}
            field = p["statusModule"].get(key, {})
            if group == "cells" and rows[nct]["kind"] != "cell":
                continue
            if (locations.intersection(decision_geo.REGIONS[region])
                    and start <= field.get("date", "") <= end and field.get("type") == "ACTUAL"):
                cases.append({"protocolSection": p})
        return {"studies": cases, "totalCount": len(cases)}

    def clinical(nct, cutoff, bucket):
        return decision_clinic._parse(deepcopy(sources[nct]["projection"]), nct, cutoff)

    def papers(*args):
        return dict(decision_hub.failed("Поиск публикаций отключён в фиксированной трассе."),
                    term=args[0], papers=[])

    def national(country):
        return {"source": country, "country": country, "records": [], "status": "unavailable",
                "notes": ["Национальная выдача не включена в набор трассировки."]}

    from contextlib import ExitStack
    with ExitStack() as stack:
        for target, new in [
            ("decision_geo._page", page), ("decision_clinic._read", clinical),
            ("decision_hub.searchpapers", papers), ("decision_industry._index", lambda: (None, None)),
            ("decision_industry._orange", lambda: (None, None)),
            ("query_fda.fda", lambda *a, **k: {"available": False, "items": [], "notes": ["Внешняя выдача FDA отключена."]}),
            ("cn14.fetch", lambda *a, **k: national("CN")), ("national14.fetch", lambda *a, **k: national("JP")),
        ]:
            stack.enter_context(patch(target, new))
        run_id = query_engine.dispatch("submit", {"question": QUESTION, "speed": speed})["id"]
        deadline = time.monotonic() + 95
        while time.monotonic() < deadline:
            query = query_engine.dispatch("read", {"id": run_id})
            if query["state"] == "error":
                raise RuntimeError(query["summary"])
            if query["state"] == "done":
                status = decision_hub.dispatch("status", {"id": run_id})
                if status.get("state") in {"done", "partial", "error"}:
                    break
            time.sleep(.04)
        else:
            raise TimeoutError("offline query")
        assert query["params"]["start"] == "2026-11-28" and query["params"]["end"] == "2026-12-04"
        assert {it["nct"] for it in query["items"]} == set(CASES)
        assert status["state"] == "done" and status["total"] == status["done"], status
        assert not status["failures"] and not unexpected, (status["failures"], unexpected)
        args = {"id": run_id}
        cards = decision_hub.dispatch("report", args)["cards"]
        exported = decision_hub.dispatch("export", args)
        html = exported["html"]
        assert exported["count"] == len(cards)
        for card in cards:
            assert f'id="a{card["key"]}"' in html
        # Both exports must be fully reconstructible from the archived local ledger.
        assert decision_hub.dispatch("export", args)["html"] == html
        assert decision_hub.dispatch("report", args)["cards"] == cards
        if job in ("mask-stop", "admin-date"):
            nct = "NCT05964413" if job == "mask-stop" else "NCT05113251"
            case = next(c for c in cards if c["name"].casefold() == CASES[nct].casefold())
            save(output / (job + ".json"), {"synthetic": True, "variant": job, "nct": nct,
                                            "change": ("recorded stop and its reason masked together" if job == "mask-stop"
                                                       else "administrative posting date moved by one day; outcomes unchanged"),
                                            "triage": case["triage"], "rank_inputs": case["metrics"]})
            return
        (output / (speed + ".html")).write_text(html, encoding="utf-8")
        traces = {}
        checks = {}
        for nct, name in CASES.items():
            card = next(c for c in cards if c["name"].casefold() == name.casefold())
            assert card["input_hash"] == digest(query["items"])
            assert nct in card["ncts"] and card["triage"]["study"] == nct
            assert not card["triage"]["authorized"] and not card["policy"]["implementation"]["allowed"]
            clinical_result = next(c for c in card["clinical"] if c["nct"] == nct)
            primary = clinical_result["primary"]
            candidate = [a for p in primary for a in p.get("analyses", [])]
            regimen = [a for p in primary for a in p.get("regimen_analyses", [])]
            m = clinical_result["metrics"]
            def estimates(analyses):
                return [dict(groups=a.get("groupIds"), value=a.get("paramValue"), low=a.get("ciLowerLimit"),
                             high=a.get("ciUpperLimit"), binding=a.get("binding")) for a in analyses]
            t = card["triage"]
            article = html.split(f'id="a{card["key"]}"', 1)[1].split("</article>", 1)[0]
            checks.update(export_checks(nct, card, article))
            traces[nct] = {"key": card["key"], "role": card["roles"][nct], "name": card["name"],
                           "phase": clinical_result["phase"], "conditions": clinical_result["conditions"],
                           "input_events": [i for i in card["inputs"] if i["nct"] == nct],
                           "registry_updated": sources[nct]["projection"]["protocolSection"]["statusModule"]["lastUpdatePostDateStruct"]["date"],
                           "registry": sources[nct]["url"], "registry_source_sha256": sources[nct]["source_sha256"],
                           "comparison_candidate": estimates(candidate), "comparison_regimen": estimates(regimen),
                           "safety": clinical_result.get("safety"), "why_stopped": clinical_result.get("why_stopped"),
                           "triage": t, "rank": next(i for i, v in enumerate(status["rows"], 1) if v["key"] == card["key"]),
                           "metrics": card["metrics"], "claims": (card.get("evidence") or {}).get("claims", []),
                           "trace_hash": card["trace"]["hash"]}
            if nct == "NCT01081951":
                checks["olaparib_no_separate_component_contrast"] = not candidate and not m.get("candidate_contrasts_with_ci")
                if speed == "full":
                    data, econ_checks = price_replay(run_id, card)
                    traces[nct]["price_sensitivity"] = data
                    checks.update(econ_checks)
            elif nct == "NCT05113251":
                checks["tdxd_mono_only_negative_estimate"] = [(s.get("paramValue"), s.get("groupIds")) for s in candidate] == [("-13.18", ["OG000", "OG002"])]
                checks["tdxd_positive_estimate_scoped_to_sequence"] = [(s.get("paramValue"), s.get("groupIds")) for s in regimen] == [("11.17", ["OG001", "OG002"])]
            elif nct == "NCT06213636":
                checks["cell_no_posted_results"] = not primary and "PHASE1 / PHASE2" == clinical_result["phase"]
                checks["cell_no_efficacy_or_commercial_escalation"] = t["bucket"] in ("watch", "hold", "resolve") and not candidate
            elif nct == "NCT05964413":
                checks["stopped_indication_held"] = t["bucket"] == "hold" and t["stopped"] == [nct]
                checks["futility_reaches_dossier"] = "futility" in str(clinical_result.get("why_stopped") or "").lower()
                checks["futility_reaches_export"] = "futility" in article.lower()
        result = {"mode": speed, "question": query["question"], "params": query["params"], "input_hash": status["hash"],
                  "records": status["records"], "nct": status["ncts"], "candidates": status["total"],
                  "saved": status["done"], "deep": status.get("deep"), "html_replay_equal": True,
                  "positions": [(r["name"], r["bucket"]) for r in status["rows"]],
                  "cases": traces, "checks": checks}
    save(output / (speed + ".json"), result)


def export_checks(nct, card, article):
    # Inspect the visible evidence and its adjacent references in this article only.
    segment = article.partition("<h3>Доказательства по показаниям</h3>")[2].partition("<h3>Повторная проверка")[0]
    def visible(markup):
        return " ".join(unescape(re.sub(r"<[^>]*>", " ", markup)).casefold().replace("−", "-").split())
    paragraphs = [(visible(text), unescape(links)) for text, links in
                  re.findall(r"<p>(.*?)</p>((?:\s*(?:<details>.*?</details>|<small>.*?</small>))*)", segment, re.S)]
    summary = visible(segment)
    trigger = card["triage"].get("change_if") or ""
    condition = "критерии когорты" in summary and nct.casefold() in summary
    checked = {f"html_{nct}_cohort_and_revisit": bool(trigger and condition and visible(trigger) in summary)}
    if nct == "NCT05113251":
        contrasts = [
            ("mono", "с участием кандидата", "arm a", "-13.18", "-20.84", "-5.41", 0),
            ("regimen", "сравнение схем", "arm b", "11.17", "3.95", "18.28", 1),
        ]
        for label, scope, group, estimate, low, high, index in contrasts:
            numbers = (estimate, low, high)
            members = ["trastuzumab deruxtecan", "paclitaxel", "pertuzumab", "doxorubicin"]
            source = f"resultsSection.outcomeMeasuresModule.outcomeMeasures[0].analyses[{index}]"
            def descriptions(links):
                fragments = {visible(g).split(" ·", 1)[0]: (visible(t), visible(locator))
                             for g, t, locator in re.findall(r"<details><summary>(.*?)</summary><p>(.*?)</p><small>(.*?)</small></details>", links, re.S)}
                if not all(g in fragments and fragments[g][1].endswith(".description") for g in (group, "arm c")):
                    return False
                return ("followed by" in fragments["arm c"][0]
                        and (label == "mono" or "followed by" in fragments[group][0]))
            checked["html_tdxd_" + label + "_arms_estimate_interval_and_source"] = any(
                all(term in text for term in (scope, group, "arm c", "95", "ди", *members))
                and all(term in text.replace(",", ".") for term in numbers)
                and f'https://clinicaltrials.gov/study/{nct}?tab=results' in links and source in links and descriptions(links)
                for text, links in paragraphs)
    if nct == "NCT01081951":
        options = [c for c in (card.get("evidence") or {}).get("claims", []) if c["kind"] == "ru_alternative"]
        origin_ids = set()
        for option in options:
            v = option["value"]
            for source in option.get("sources", []):
                if any(visible(v["name"]) in line and visible(v["applies_if"]) in line
                       and f'href="{source["url"]}"' in links and source["date"] in visible(links)
                       and visible(source["locator"]) in visible(links) for line, links in paragraphs):
                    origin_ids.add(source["id"])
        checked["html_ru_options_with_conditions_and_distinct_sources"] = (
            len(options) >= 2 and {"ru_guideline", "bevacizumab_label"} <= origin_ids)
        year_case = next((v for v in card["economics"].get("indication_cases", []) if v["trial_id"] == nct), {})
        checked["html_scoped_monthly_units_and_forecast_gap"] = (
            len((year_case.get("scenario") or {}).get("monthly", [])) == 12
            and all(term in summary for term in ("условный календарный расчёт", "помесячный расчёт",
                                                 "таблетки", "экв. упаковки", "для подтверждённого прогноза")))
    return checked


def price_replay(run_id, card):
    import decision_hub
    from math import isclose

    args = {"id": run_id, "key": card["key"]}
    samples = []
    for price in (40000, 30000):
        inputs = {"eligible": 1000, "access": .6, "share": .2, "launch": 1, "duration": 6, "price": price}
        reply = decision_hub.dispatch("whatif12", dict(args, inputs={"BASE": inputs}))
        disease_case = next((v for v in reply["economics"].get("indication_cases", [])
                             if v["trial_id"] == "NCT01081951"), None)
        if disease_case:
            samples.append({"inputs": disease_case["scenario"]["inputs"], "annual": disease_case["scenario"]["annual"],
                            "forecast": disease_case["forecast"], "status": disease_case["scenario"]["status"],
                            "allowed": reply["work"]["allowed"]})
    checks = {"price_only_changed": False, "conditional_revenue_scaled": False, "forecast_still_unknown": False,
              "archived_card_preserved_after_whatif": decision_hub.dispatch("card", args) == card}
    if len(samples) == 2:
        first, second = samples
        checks["price_only_changed"] = {k for k in first["inputs"] if first["inputs"][k] != second["inputs"][k]} == {"price"}
        a, b = first["annual"], second["annual"]
        checks["conditional_revenue_scaled"] = (a["packs"] == b["packs"] > 0 and a["starts"] == b["starts"] > 0
                                                 and isclose(a["revenue_rub"] * .75, b["revenue_rub"]))
        checks["forecast_still_unknown"] = all(not v["allowed"] and v["forecast"]["eligible"] is None
                                               and v["forecast"]["revenue_rub"] is None and not v["forecast"]["ranking_eligible"]
                                               and v["status"] == "illustrative" for v in samples)
    return samples, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive-data", type=Path)
    parser.add_argument("--worker", choices=["fast", "full", "mask-stop", "admin-date"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.worker:
        worker(output, args.worker)
        return
    results = {}
    for speed in ("fast", "full", "mask-stop", "admin-date"):
        with tempfile.TemporaryDirectory(prefix="radar-trace-") as directory:
            env = dict(os.environ, RADAR_DATA=directory, RADAR_LOCAL_DIR=str(Path(directory) / "no-model"),
                       PYTHONDONTWRITEBYTECODE="1")
            subprocess.run([sys.executable, __file__, str(output), "--worker", speed], check=True, env=env)
        results[speed] = read(output / (speed + ".json"))
    a, b = results["fast"], results["full"]
    checks = {"same_input": a["input_hash"] == b["input_hash"],
              "same_positions": {n for n, _ in a["positions"]} == {n for n, _ in b["positions"]}}
    for speed in ("fast", "full"):
        checks.update({f"{speed}.{k}": value for k, value in results[speed]["checks"].items()})
    stopped, admin = results["mask-stop"], results["admin-date"]
    base_stop = b["cases"][stopped["nct"]]
    base_admin = b["cases"][admin["nct"]]
    checks["disclosure_of_stopping_changes_scoped_route"] = stopped["triage"]["bucket"] != "hold" and base_stop["triage"]["bucket"] == "hold"
    checks["administrative_date_preserves_route_and_scores"] = (admin["triage"]["bucket"] == base_admin["triage"]["bucket"]
                                                                and admin["rank_inputs"] == base_admin["metrics"])
    rows = {"checks": checks, "modes": {k: {"candidates": v["candidates"], "saved": v["saved"], "hash": v["input_hash"],
                                           "deep": v["deep"]} for k, v in (("fast", a), ("full", b))},
            "counterfactuals": {"stop_masked_to_disclosed": [stopped["triage"]["bucket"], base_stop["triage"]["bucket"]],
                                "updated_date_only": [base_admin["triage"]["bucket"], admin["triage"]["bucket"]]},
            "route_differences": {n: [x, dict(b["positions"])[n]] for n, x in a["positions"]
                                  if dict(b["positions"]).get(n) != x},
            "sources": {"scope": "Four fixed public records. Literature, industry indexes, national feeds and FDA search offline.",
                        "window_file_sha256": hashlib.sha256(WINDOW.read_bytes()).hexdigest(),
                        "fixture_file_sha256": hashlib.sha256(FROZEN.read_bytes()).hexdigest()}}
    if args.archive_data:
        rows["historical"] = historical_cards(args.archive_data)
    save(output / "summary.json", rows)
    for name, result in checks.items():
        print(f"{'PASS' if result else 'FAIL'} {name}")
    print(f"{len(checks)} checks; {a['saved']}/{a['candidates']} FAST and {b['saved']}/{b['candidates']} FULL")
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
