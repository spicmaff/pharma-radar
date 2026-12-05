"""Exercise the Quality page through a private local service and desktop/mobile Chromium."""
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve()
ARCHIVE_ID = "11001100110011001100110011001100"
TAB_NAMES = ["Оркестр и ChatGPT", "Решения фармкомпаний", "Сравнить досье",
             "Ранние сигналы", "Стресс-тест стратегий"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def first_screen(page):
    return page.evaluate("""() => {
      const area = document.querySelector('#vp');
      const grid = [...area.querySelectorAll('[data-quality-answer=radar],.vcompare,.vstats')].find(x => x.getClientRects().length);
      const nav = document.querySelector('#vnav');
      const buttons = [...nav.querySelectorAll('button')].map(x => x.getBoundingClientRect());
      return {viewport: innerWidth, height: innerHeight, doc_width: document.documentElement.scrollWidth,
        nav_rows: new Set(buttons.map(b=>Math.round(b.top))).size,
        nav_button_max: Math.round(Math.max(...buttons.map(b=>b.width))), nav_width: nav.clientWidth,
        content_width: area.clientWidth, content_scroll: area.scrollWidth,
        summary_top: Math.round(grid.getBoundingClientRect().top),
        summary_bottom: Math.round(grid.getBoundingClientRect().bottom)};
    }""")


def validate_width(page):
    geometry = first_screen(page)
    require(geometry["doc_width"] <= geometry["viewport"] + 1 and
            geometry["content_scroll"] <= geometry["content_width"] + 1,
            "Horizontal overflow: " + str(geometry))
    return geometry


def press_mode(page, mode):
    page.locator('#vnav button[data-mode="' + mode + '"]').click()
    page.locator('#vnav button[aria-pressed=true][data-mode="' + mode + '"]').wait_for()


def visit(page, url, target, selector):
    page.goto(url + "/#atlas/quality" + ("/" + target if target else ""))
    page.locator(selector).first.wait_for()


def edge_cases(page, url, board):
    # Short synthetic projections are exercised only here, after the measured report.
    # Both arms have a response to a different task. They form no comparable pair.
    systems = [{"id": key, "label": label, "status": "partial", "tasks_completed": 1,
                "tasks_total": 2, "quality": {"correct": None, "total": None},
                "timing": {}, "tokens": {}} for key, label in
               [("radar", "Оркестр"), ("chatgpt", "ChatGPT")]]
    token = {"visible_input": 11, "visible_output": 13, "encoding": "o200k_base",
             "kind": "visible_text", "model_total": None, "scope": "Серверный счётчик недоступен"}
    systems[1]["tokens"] = token
    sides = ["radar", "chatgpt"]
    pairs = [{"id": side, "title": "Задание " + side, "prompt": "Проверка отображения",
              "answers": [{"system": side, "display": "<i>Только текст</i>", "correct": 0,
                           "total": 1, "seconds": .003, "checks": [{"label": "Контроль", "passed": False}]}]}
             for side in sides]
    state = {"results": systems, "pairs": pairs}
    route_pattern = "**/science/quality/board"
    page.route(route_pattern, lambda route: route.fulfill(json={**board, "head_to_head": state}))
    try:
        page.reload()
        page.locator(".vpaircount").wait_for()
        require("0 из 2" in page.locator(".vpaircount").inner_text(), "Unmatched responses formed a false pair")
        token_text = page.locator(".vcompare tr").filter(has_text="Токены").first.inner_text()
        require(all(t in token_text for t in ["Нет счётчика модели", "11 вход / 13 выход", "o200k_base"]),
                "Missing or visible-only tokens rendered as provider counts")
        require("Нет оценки" in page.locator(".vcompare tr").filter(has_text="Качество ответа").first.inner_text(),
                "Missing quality appeared as zero")
        page.locator(".vcase summary").filter(has_text="Задание radar").click()
        case = page.locator(".vcomparison>.vcase[open]").first
        require(case.get_by_text("<i>Только текст</i>", exact=True).count() == 1 and
                case.get_by_text("Ответ отсутствует.", exact=True).count() == 1,
                "Answer was attached to the wrong side, or rendered as markup")
        state["pairs"] = []
        page.reload()
        page.locator(".vpaircount").wait_for()
        require("0 из 0" in page.locator(".vpaircount").inner_text(), "Empty sample claims a paired result")
        groups = []
        for key, size in (("retest", 4), ("holdout", 2)):
            new_systems = [{**s, "tasks_completed": size, "tasks_total": size,
                            "timing": {"n": size, "median_s": .09, "total_s": .09 * size,
                                       "total_kind": "sum_request_intervals"},
                            "quality": {"correct": size, "total": size * 2, "initial_correct": size}} for s in systems]
            cases = [{"id": str(j), "title": f"UI {j}", "prompt": "Задание",
                      "paired": True, "answers": [{"system": s["id"], "display": "UI"} for s in systems]}
                     for j in range(size)]
            groups.append({"id": key, "results": new_systems, "pairs": cases})
        state["iteration"] = {"groups": groups}
        page.reload()
        page.locator('[data-igroup=holdout][aria-pressed=true]').wait_for()
        require(page.locator("[data-iteration=holdout]").is_visible(), "No default independent control")
        page.locator("[data-igroup=retest]").focus()
        page.keyboard.press("Enter")
        require(page.locator("[data-iteration=retest]").is_visible() and
                not page.locator("[data-iteration=holdout]").is_visible(), "Datasets became mixed")
        page.locator("[data-qbaseline]").click()
        require(page.locator("#vbaseline").evaluate("(el)=>document.activeElement===el"), "Missing baseline jump")
    finally:
        page.unroute(route_pattern)


def verify_reviewed_cases(page):
    from playwright.sync_api import expect

    report = json.loads((ROOT / "validation/quality_comparison_ru.json").read_bytes())
    cases = report["cases"]
    picker = page.locator("#quality-case")
    expect(picker.locator("option")).to_have_count(10)
    require({option.get_attribute("value"): option.text_content() for option in picker.locator("option").all()}
            == {case["id"]: case["title"] for case in cases}, "Research questions differ from the reviewed set")
    short_questions = {
        "economic_e01_trodelvy_vials_75kg_4c":
            "Сколько флаконов Trodelvy потребуется пациенту весом 75 кг на четыре цикла лечения?",
        "clinical_select_population":
            "Какие результаты показал семаглутид в исследовании SELECT? Насколько он снижает риск сердечно-сосудистых осложнений?",
    }
    expect(picker).to_have_value("economic_e01_trodelvy_vials_75kg_4c")
    for case in cases:
        picker.select_option(case["id"])
        expect(page.locator("#quality-question")).to_have_text(case["title"])
        expect(page.locator("[data-quality-answer=radar] p")).to_have_text(case["answer"])
        expect(page.locator("[data-quality-answer=reference] p")).to_have_text(case["reference"])
        sources = page.locator(".qrsources a")
        require(sources.evaluate_all("(links) => links.map(a => a.getAttribute('href'))")
                == [source["url"] for source in case["sources"]], "Wrong sources for " + case["id"])
        question = page.locator("details").filter(has=page.get_by_text("Исходный вопрос исследования", exact=True))
        question.locator("summary").click()
        expect(question.locator("p")).to_have_text(case["question"])
        grading = page.locator("details").filter(has=page.get_by_text("Проверка ответа и досье по критериям", exact=True))
        grading.locator("summary").click()
        expect(grading.locator("li")).to_have_count(len(case["criteria"]))
        for row, criterion in zip(grading.locator("li").all(), case["criteria"], strict=True):
            expect(row).to_contain_text(criterion["criterion"])
            expect(row).to_contain_text(criterion["reason"])
            expect(row.locator("b")).to_have_class("qrmark " + criterion["status"])
        edit = page.locator("[data-quality-edit]")
        expect(edit).to_have_attribute("href", "#atlas/ask/review/" + case["id"])
        edit.click()
        expect(page.locator("#qtext")).to_have_value(short_questions.get(case["id"], case["question"]))
        page.go_back()
        expect(picker).to_have_value(case["id"])
    for fragment in ("benchmarks", "audit"):
        expect(page.locator('a[href="#atlas/quality/' + fragment + '"]')).to_be_visible()
    page.locator('a[href="#atlas/quality/audit"]').click()
    expect(page.locator("#audit-heading")).to_be_visible()
    page.go_back()
    expect(picker).to_be_visible()
    return len(cases)


def browser(job):
    from playwright.sync_api import sync_playwright
    url = job["url"]
    out = Path(job["receipts"])
    token = (Path(job["data"]) / "operator.token").read_text().strip() if job.get("data") else None
    served = bool(job.get("served"))
    prefix = "ui-served-" if served else "ui-"
    browser_path = job["chromium"]
    if not browser_path:
        cached = sorted((Path.home() / ".cache/ms-playwright").glob(
            "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
        browser_path = str(cached[-1]) if cached else None
    with sync_playwright() as pw:
        app = pw.chromium.launch(headless=True, executable_path=browser_path)
        page = app.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(30000)
        replies = []
        page.on("response", lambda r: replies.append(r) if r.url.endswith("/science/quality/board") else None)
        page.goto(url + "/#atlas/quality")
        page.locator("#auth input, #vnav button").first.wait_for()
        if page.locator("#auth").is_visible():
            require(token, "Operator authentication is required. Supply a local --data directory.")
            page.get_by_label("Локальный ключ").fill(token)
            page.get_by_role("button", name="Открыть", exact=True).click()
        nav = page.locator("#vnav")
        nav.locator("button").first.wait_for()
        require(not replies, "The demonstration should not load the archived benchmark")
        board = None
        require(nav.locator("button").all_text_contents() == TAB_NAMES, "Quality navigation changed")
        require(nav.locator('[aria-pressed=true]').inner_text() == TAB_NAMES[0], "Wrong default tab")
        result = {"browser": app.version, "tabs": TAB_NAMES, "viewports": {},
                  "mode": "read-only deployed service" if served else "isolated local service"}
        if not job["edges_only"]:
            page.locator("[data-quality-answer=radar]").wait_for()
            require(not page.locator(".vcompare").count(), "The archived benchmark is open on the reviewed report")
            for width, height in [(1440, 900), (390, 844), (320, 740)]:
                page.set_viewport_size({"width": width, "height": height})
                page.mouse.move(1, 1)
                geometry = validate_width(page)
                require(geometry["nav_rows"] == 1 and geometry["nav_button_max"] < geometry["nav_width"],
                        "Navigation did not fit one compact line: " + str(geometry))
                require(geometry["summary_top"] < height, "The first answer is below the fold: " + str(geometry))
                result["viewports"][str(width)] = geometry
                page.screenshot(path=str(out / (prefix + "head-" + str(width) + ".png")))
            result["reviewed_cases"] = verify_reviewed_cases(page)
            page.locator('a[href="#atlas/quality/benchmarks"]').click()
            page.locator(".vcompare:visible").first.wait_for()
            require(bool(replies) and replies[-1].ok, "Could not read the archived Quality board")
            board = replies[-1].json()
            head, companies = board["head_to_head"], board["company_comparison"]
            require(head["results"] and companies["rows"], "Archived comparisons missing")
            groups = (head.get("iteration") or {}).get("groups", [])
            scored_groups = [g for g in groups if any(p.get("paired") for p in g.get("pairs", []))]
            require(page.locator("[data-igroup]").count() == len(scored_groups), "An unmeasured iteration was shown")
            for group in scored_groups:
                control = page.locator('[data-igroup="' + group["id"] + '"]')
                control.click()
                panel = page.locator('[data-iteration="' + group["id"] + '"]')
                require(panel.is_visible() and control.get_attribute("aria-pressed") == "true", "Wrong active dataset")
                for system in group["results"]:
                    if system["id"] in ("radar", "chatgpt"):
                        q = system["quality"]
                        text = control.inner_text()
                        require(f'{q["correct"]} из {q["total"]}' in text or f'{q["correct"]}/{q["total"]}' in text,
                                "Dataset grade was pooled or attached to the wrong sample")
                        index = 0 if system["id"] == "radar" else 1
                        grade = panel.locator(".vcompare:visible tr").filter(has_text="Качество ответа").first
                        require(grade.locator("td").nth(index).locator("b").inner_text() ==
                                f'{q["correct"]} из {q["total"]}', "Visible grade belongs to another arm")
                        compact = system["tokens"].get("compact_visible_output")
                        if compact is not None:
                            cell = panel.locator(".vcompare tr").filter(has_text="Токены").first.locator("td").nth(index)
                            require("Компактный JSON" in cell.inner_text() and str(compact) in cell.inner_text(),
                                    "Compact JSON diagnostic tokens missing or assigned to the wrong arm")
                access = panel.locator(":scope > details > summary")
                access.focus()
                page.keyboard.press("Enter")
                for task in group["pairs"]:
                    task_panel = panel.locator(":scope > details > .vcasebody > .vcase").filter(
                        has=page.locator("summary>b", has_text=task["title"])).first
                    task_panel.locator(":scope > summary").click()
                    require(task_panel.get_by_text(task["prompt"], exact=True).count() == 1, "Wrong iteration protocol")
                    urls = task_panel.locator("a").evaluate_all("(a)=>a.map(x=>x.href)")
                    require(task["source_url"] in urls, "Iteration protocol has no source URL")
                    for answer in task["answers"]:
                        require(answer["display"] in task_panel.locator(".vanswer pre").all_text_contents(),
                                "Iteration response was taken from another task")
                    task_panel.locator(":scope > summary").click()
                access.click()
            if scored_groups:
                page.locator("[data-qbaseline]").click()
                require(page.locator("#vbaseline").evaluate("(el)=>document.activeElement===el"),
                        "Cannot navigate to the frozen original comparison")
            result["iteration_groups"] = [g["id"] for g in scored_groups]
            primary = page.locator("#vbaseline + .vcompare")
            require(primary.locator("thead th").count() == 3 and
                    primary.locator("tbody th").all_text_contents() ==
                    ["Время на задание", "Токены", "Качество ответа", "Покрытие заданий"],
                    "The first screen lacks required measures")
            for pair in head["pairs"]:
                case = page.locator(".vcomparison>.vcase").filter(
                    has=page.locator("summary>b", has_text=pair["title"])).first
                case.locator("summary").first.focus()
                page.keyboard.press("Enter")
                require(case.get_attribute("open") is not None, "Keyboard failed to open a task")
                require(case.get_by_text(pair["prompt"], exact=True).count() == 1, "Wrong prompt")
                urls = case.locator("a").evaluate_all("(a)=>a.map(x=>x.href)")
                if pair.get("source_url"):
                    require(pair["source_url"] in urls, "Task source missing")
                for arm in pair["answers"]:
                    if arm["system"] in ("radar", "chatgpt") and isinstance(arm["display"], str) and arm["display"]:
                        require(arm["display"] in case.locator(".vanswer pre").all_text_contents(),
                                "Answer from a different task")
                case.locator("summary").first.click()
            result["tasks"] = len(head["pairs"])
            press_mode(page, "companies")
            require(page.url.endswith("/companies"), "Companies deep link missing")
            result["viewports"]["companies_320"] = validate_width(page)
            require(page.locator(".vcompanyrow").count() == len(companies["rows"]), "Lost company cases")
            require(page.locator(".vstats + [data-mode=history]").count() == 1, "History shortcut is misplaced")
            for row, item in zip(companies["rows"], page.locator(".vcompanyrow").all(), strict=True):
                item.locator("summary").click()
                urls = item.locator("a").evaluate_all("(a)=>a.map(x=>x.href)")
                for k in ("signal", "action"):
                    if row["urls"][k]:
                        require(row["urls"][k] in urls, "Missing source for " + row["id"])
                codes = {"US": "США", "JP": "Япония", "CA": "Канада"}
                territory = " / ".join(codes.get(part, part) for part in row["territory"].split(" / "))
                require(row["action_public_date"] in item.inner_text() and territory in item.inner_text(),
                        "Dates or territory missing")
                item.locator("summary").click()
            for classification in ("match", "mismatch", "abstain", "unscored"):
                page.locator("#vcompanyfilter").select_option(classification)
                visible = page.locator(".vcompanyrow:visible").count()
                expected = sum(r["strict"]["classification"] == classification for r in companies["rows"])
                require(visible == expected, "Company filter omitted or misclassified a case")
            page.locator("#vcompanyfilter").select_option("")
            result["companies"] = len(companies["rows"])
            result["deep_cases"] = page.locator(".vdeep").count()
            require(result["deep_cases"] == len(companies["deep_cases"]), "Missing detailed dossiers")
            if companies["deep_cases"]:
                first = page.locator(".vdeep").first
                first.locator(":scope > summary").click()
                require(first.locator("a").count() >= 2, "Detailed dossier lacks sources")
                validate_width(page)
            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("window.scrollTo(0,0)")
            page.screenshot(path=str(out / (prefix + "companies-390.png")))
        else:
            press_mode(page, "companies")
            page.locator("#vcompanyfilter").wait_for()
            board = replies[-1].json()
        page.locator("[data-mode=history]").click()
        page.get_by_text("Сигнал и последующее действие", exact=True).wait_for()
        require(page.url.endswith("/history") and "даты первоначальной разметки" in page.locator("#vp").inner_text(),
                "Old history URL or date qualification missing")
        page.go_back()
        page.locator("#vnav [data-mode=companies][aria-pressed=true]").wait_for()
        require(page.url.endswith("/companies"), "Back did not restore the Companies tab")
        for mode, selector in [("archive", "#vsearch"), ("early", "#vperiod"), ("game", "#vgame")]:
            press_mode(page, mode)
            page.locator(selector).wait_for()
        issue_id = job.get("issue_id") if served else ARCHIVE_ID
        if issue_id:
            visit(page, url, issue_id, ".vqjump")
            require(page.locator(".vqjump").get_attribute("href") == "#atlas/ask/" + issue_id,
                    "Archived issue deep link changed")
        if not served:
            # Inactive iteration panels precede the visible holdout table in the DOM.
            visit(page, url, "benchmarks", ".vcompare:visible")
            edge_cases(page, url, board)
            result.update(empty_and_disjoint_pairs=True, unknown_and_visible_tokens=True)
        require(not errors, "Browser errors: " + str(errors))
        result.update(page_errors=errors, old_issue_deep_link=bool(issue_id), history_round_trip=True)
        app.close()
        return result


def run_browser(job, interpreter, filename):
    reply = subprocess.run([interpreter, "-B", str(SCRIPT), "--browser-worker"],
                           input=json.dumps(job), capture_output=True, text=True, timeout=220)
    require(reply.returncode == 0, "Browser check failed:\n" + reply.stderr[-4500:])
    result = json.loads(reply.stdout)
    (Path(job["receipts"]) / filename).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-python", default=sys.executable)
    parser.add_argument("--chromium")
    parser.add_argument("--served-url", help="Read an existing service without starting a worker or using fixtures")
    parser.add_argument("--data", type=Path, help="Local service data directory to read the operator token from")
    parser.add_argument("--issue-id", help="Optional existing 32-character early issue for read-only verification")
    parser.add_argument("--receipts", type=Path)
    parser.add_argument("--browser-worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--edges-only", action="store_true", help="Exercise navigation and missing-data fixtures")
    args = parser.parse_args()
    if args.browser_worker:
        print(json.dumps(browser(json.load(sys.stdin)), ensure_ascii=False))
        return
    if not args.receipts:
        parser.error("--receipts is required")
    out = args.receipts.resolve()
    if args.data and out.is_relative_to(args.data.resolve()):
        parser.error("Use a receipt directory outside service data")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.served_url:
        endpoint = urlsplit(args.served_url)
        if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username or endpoint.query:
            parser.error("--served-url must be a service URL")
        if args.data and endpoint.hostname not in ("127.0.0.1", "::1", "localhost"):
            parser.error("Use a loopback URL to send the local operator token")
        if args.edges_only:
            parser.error("Fixture checks require an isolated service")
        job = dict(url=args.served_url.rstrip("/"), data=str(args.data.resolve()) if args.data else None,
                   receipts=str(out), chromium=args.chromium, served=True, edges_only=False, issue_id=args.issue_id)
        run_browser(job, args.browser_python, "ui-served-browser.json")
        return
    if args.data or args.issue_id:
        parser.error("--data and --issue-id apply to --served-url")
    with tempfile.TemporaryDirectory(prefix="radar-quality-ui-") as work, socket.socket() as listener:
        data = Path(work)
        (data / "questions").mkdir()
        issue = dict(id=ARCHIVE_ID, state="done", items=[], coverage=[], notes=[],
                     params=dict(start="2026-01-01", end="2026-01-31"))
        (data / "questions" / (ARCHIVE_ID + ".json")).write_text(json.dumps(issue))
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        url = "http://127.0.0.1:" + str(port)
        os.environ.update(RADAR_DATA=str(data), RADAR_FACTORY=str(data / "factory"),
                          RADAR_LOCAL_DIR=str(data / "no-model"), RADAR_AUTO_RUN="0", RADAR_PORT=str(port))
        sys.path.insert(0, str(ROOT))
        import server
        import uvicorn
        service = uvicorn.Server(uvicorn.Config(server.app, log_level="warning", access_log=False))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [listener]}, daemon=True)
        with patch.object(server, "ts", side_effect=OSError("private browser replay")):
            thread.start()
            try:
                deadline = time.monotonic() + 40
                while not service.started:
                    require(thread.is_alive() and time.monotonic() < deadline, "Private service failed to start")
                    time.sleep(.05)
                job = dict(url=url, data=str(data), receipts=str(out), chromium=args.chromium,
                           edges_only=args.edges_only)
                name = "ui-edge-check.json" if args.edges_only else "ui-browser.json"
                run_browser(job, args.browser_python, name)
            finally:
                service.should_exit = True
                thread.join(10)
                require(not thread.is_alive(), "Private service failed to stop")


if __name__ == "__main__":
    main()
