"""Release v5.6 browser acceptance against an explicitly isolated loopback preview.

Usage:
  ../qa/release-v56/browser/venv/bin/python -B checks/release_v56_ui.py \
    --server-info ../qa/release-v56/browser/preview/server.json \
    --output ../qa/release-v56/browser/acceptance --live-deepen --require-sealed

The existing saved public cases are controls, not new clinical validation.
Synthetic comparison states are covered separately by quality_comparison_ui.py.
"""
from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request
import json
import os
import re
import subprocess
import time
import traceback

from playwright.sync_api import sync_playwright, expect

from quality_comparison_ui import verify_reviewed_cases

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "3fbea5708ae8479d9380c1bef1e36cc3"
LARGE_ARCHIVE = "7842222464d6415fa5db33d1916e0e90"
OLAPARIB = "9952dd9ddafc399a11"
CURRENT = "3eb866d3811f46d7a91d3b52cba9cb68"
CURRENT_KEY = "956ee2251cf5760a8c"
MONTH = "46da081ca2d940f6a94c2ff5bd953ffb"
VIEWPORTS = ((1440, 900), (390, 844), (320, 740))


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--server-info", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live-deepen", action="store_true")
    parser.add_argument("--require-sealed", action="store_true",
                        help="Require a clean worktree and a preview started from that same complete commit SHA")
    parser.add_argument("--chromium")
    args = parser.parse_args()
    private = (ROOT.parent / "qa/release-v56").resolve()
    info = read(args.server_info.resolve())
    data = Path(info["data"]).resolve()
    out = args.output.resolve()
    endpoint = urlsplit(info["url"])
    if (endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1"
            or endpoint.username or endpoint.query or endpoint.path not in ("", "/")
            or endpoint.port in (8926, 18946)
            or not data.is_relative_to(private)
            or not out.is_relative_to(private / "browser")
            or out.is_relative_to(data)):
        parser.error("Use a new private release-v56 loopback preview and a separate browser output directory.")
    os.umask(0o077)
    out.mkdir(parents=True, exist_ok=True)
    token = (data / "operator.token").read_text().strip()
    base = info["url"].rstrip("/")
    opener = build_opener(ProxyHandler({}))
    source_sha = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    source_dirty = bool(subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain"]))
    candidate = info.get("sha")
    sealed_at_start = (bool(re.fullmatch(r"[0-9a-f]{40}", candidate or ""))
                       and candidate == source_sha and not source_dirty and info.get("stage_dirty") is False)
    result = {
        "schema": "release-v56-browser/1", "started_at": datetime.now(timezone.utc).isoformat(),
        "candidate": candidate, "source_sha": source_sha,
        "code_clean": not source_dirty, "sealed": sealed_at_start,
        "require_sealed": args.require_sealed,
        "source_files": {name: digest(ROOT / name) for name in
                         ("static/decisions.js", "static/research_tools.js", "static/quality.js",
                          "static/quality.css", "validation/quality_comparison_ru.json",
                          "checks/quality_comparison_ui.py", "checks/release_v56_ui.py")},
        "preview": base, "preview_sha": info.get("sha"), "preview_stage_dirty": info.get("stage_dirty"),
        "source_dirty": source_dirty,
        "checks": [], "page_errors": [], "failed_requests": [],
        "live_deepening_requested": args.live_deepen,
    }
    starts = []
    checks = result["checks"]

    def check(value, label, **extra):
        checks.append(dict(name=label, passed=bool(value), **extra))
        if not value:
            raise AssertionError(label + (": " + repr(extra) if extra else ""))

    def api(route, body):
        req = Request(base + "/api/science/" + route, data=json.dumps(body).encode(),
                      headers={"Authorization": "Bearer " + token, "X-Radar-UI": "1",
                               "Content-Type": "application/json"})
        with opener.open(req, timeout=60) as response:
            return json.load(response)

    def saved_hashes():
        files = []
        for run in (ARCHIVE, LARGE_ARCHIVE, CURRENT, MONTH):
            files.extend((data / "decisions-v5" / run).glob("*.json"))
            path = data / "questions" / (run + ".json")
            if path.exists():
                files.append(path)
        return {str(p.relative_to(data)): digest(p) for p in files}

    def wire(page):
        page.on("pageerror", lambda exc: result["page_errors"].append(str(exc)))
        page.on("requestfailed", lambda req: result["failed_requests"].append(
            {"url": req.url.split("?")[0], "failure": req.failure}))
        def requested(req):
            if req.url.endswith("/api/science/ask/deepen") and req.method == "POST":
                body = req.post_data_json or {}
                if body.get("action") == "start":
                    starts.append({k: body.get(k) for k in ("id", "key", "revision")})
        page.on("request", requested)
        page.set_default_timeout(30000)

    def login(page):
        page.goto(base + "/#atlas/ask", wait_until="domcontentloaded")
        page.locator("#qtext:visible,#auth input:visible").first.wait_for()
        if page.locator("#auth").is_visible():
            page.get_by_label("Локальный ключ").fill(token)
            page.get_by_role("button", name="Открыть", exact=True).click()
            page.locator("#auth").wait_for(state="hidden")

    def navigate(page, fragment):
        page.goto(base + "/#atlas/" + fragment, wait_until="domcontentloaded")

    def open_issue(page, run, total):
        def response_matches(response):
            if not response.url.endswith("/api/science/decisions/status"):
                return False
            return (response.request.post_data_json or {}).get("id") == run
        with page.expect_response(response_matches, timeout=60000) as response:
            navigate(page, "ask/" + run)
        payload = response.value.json()
        check(response.value.ok and payload["total"] == total, "intended_portfolio_response",
              run=run, total=total)
        expect(page.locator("#dstatus")).to_contain_text(f"{total} из {total} карточек", timeout=60000)
        expect(page.locator("[data-dreport]:enabled")).to_be_visible(timeout=60000)

    def open_card(page, run, key, name):
        # Wait for the intended card response and exact heading. A hash transition can
        # otherwise satisfy a generic h2 locator with the previous still-open card.
        def response_matches(response):
            if not response.url.endswith("/api/science/prism/card"):
                return False
            body = response.request.post_data_json or {}
            return body.get("id") == run and body.get("key") == key
        with page.expect_response(response_matches, timeout=60000) as response:
            navigate(page, "ask/" + run + "/" + key)
        payload = response.value.json()
        check(response.value.ok and payload["card"]["key"] == key, "intended_dossier_response",
              run=run, key=key)
        card = page.locator("#dcard[open]")
        expect(card.locator("#dinner h2")).to_have_text(name, ignore_case=True, timeout=60000)
        return card

    def shot(page, name):
        page.screenshot(path=str(out / (name + ".png")), animations="disabled", caret="hide")

    def fit(page, card=None):
        geometry = page.evaluate("({viewport:innerWidth,document:document.documentElement.scrollWidth})")
        check(geometry["document"] <= geometry["viewport"] + 2, "document_width", **geometry)
        if card is not None:
            geom = card.evaluate("(el)=>({width:el.clientWidth,scroll:el.scrollWidth})")
            check(geom["scroll"] <= geom["width"] + 2, "dossier_width", **geom)

    def safe_prompt(text, label):
        check("https://" in text, label + "_public_sources")
        check(all(value not in text for value in (token, ".ts.net", "/mnt/", "127.0.0.1",
                                                  "operator.token")), label + "_no_private_routes")
        hosts = [urlsplit(raw.rstrip(".,;")).hostname or ""
                 for raw in re.findall(r"https?://[^\s<>()\[\]]+", text)]
        invalid = [host for host in hosts if host.endswith((".local", ".internal"))
                   or host in ("", "localhost", "127.0.0.1")]
        check(not invalid, label + "_public_hosts", inspected_links=len(hosts), invalid_hosts=invalid)

    before = saved_hashes()
    (out / "history-before.json").write_text(json.dumps(before, indent=2) + "\n")
    check(bool(before), "saved_controls_present", files=len(before))
    try:
        if args.require_sealed:
            check(sealed_at_start, "sealed_candidate_at_start", candidate=candidate, source_sha=source_sha,
                  source_dirty=source_dirty, preview_stage_dirty=info.get("stage_dirty"))
        chrome = args.chromium
        if not chrome:
            cached = sorted((Path.home() / ".cache/ms-playwright").glob(
                "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
            chrome = str(cached[-1]) if cached else None
        with sync_playwright() as pw:
            app = pw.chromium.launch(headless=True, executable_path=chrome)
            result["browser"] = app.version
            context = app.new_context(viewport=dict(width=1440, height=900), locale="ru-RU",
                                      timezone_id="Europe/Moscow", accept_downloads=True)
            page = context.new_page()
            wire(page)
            login(page)
            navigate(page, "quality")
            count = verify_reviewed_cases(page)
            check(count == 10 and page.locator(".vcompare").count() == 0,
                  "reviewed_answers_and_editable_searches", cases=count)
            for width, height in VIEWPORTS:
                page.set_viewport_size(dict(width=width, height=height))
                fit(page)
                shot(page, "reviewed-answers-" + str(width))
            page.set_viewport_size(dict(width=1440, height=900))
            with page.expect_response(lambda r: r.url.endswith("/api/science/quality/board")) as response:
                page.locator('a[href="#atlas/quality/benchmarks"]').click()
            board = response.value.json()
            expect(page.locator(".vcompare:visible").first).to_be_visible()
            groups = (board["head_to_head"].get("iteration") or {}).get("groups", [])
            active_groups = [g for g in groups if any(p.get("paired") for p in g.get("pairs", []))]
            check(page.locator("[data-igroup]").count() == len(active_groups), "comparison_independent_samples")
            for group in active_groups:
                page.locator('[data-igroup="' + group["id"] + '"]').click()
                panel = page.locator('[data-iteration="' + group["id"] + '"]')
                expect(panel).to_be_visible()
                check(page.locator("[data-iteration]:visible").count() == 1, "one_comparison_sample_visible",
                      sample=group["id"])
                for index, system in enumerate(s for s in group["results"] if s["id"] in ("radar", "chatgpt")):
                    quality = system["quality"]
                    actual = panel.locator(".vcompare tr").filter(has_text="Качество ответа").locator("td").nth(index)
                    check(actual.locator("b").inner_text() == f'{quality["correct"]} из {quality["total"]}',
                          "comparison_grade_matches_sample", sample=group["id"], system=system["id"])
            for width, height in VIEWPORTS:
                page.set_viewport_size(dict(width=width, height=height))
                fit(page)
                shot(page, "comparison-" + str(width))
            page.set_viewport_size(dict(width=1440, height=900))
            card = open_card(page, CURRENT, CURRENT_KEY, "Adoptive Cell Therapy with Tumor-infiltrating Lymphocytes (TIL)")
            observed = card.locator(".rsourceobs")
            check(all(text in observed.inner_text() for text in
                      ("9 из 9", "0 из 9", "5 из 7", "Тезисы конференции", "NCT05768347")),
                  "quantitative_observations_visible")
            check(observed.locator('a[href^="https://"]').count() == 3, "quantitative_sources_visible")
            calculation = card.locator("details").filter(
                has=page.get_by_text("Клинические расчёты и сроки пересмотра", exact=True)).first
            calculation.locator(":scope > summary").click()
            check(all(text in calculation.inner_text() for text in ("28,3%", "2027-01", "план спонсора", "не указано")),
                  "conditional_bound_and_milestone_are_labelled")
            plan = card.locator("details").filter(
                has=page.get_by_text("Как исследовали досье", exact=False)).first
            plan.locator(":scope > summary").click()
            check("Расчёт показателей" in plan.inner_text() and "Европейский реестр" in plan.inner_text(),
                  "full_research_plan_visible")
            for width, height in VIEWPORTS:
                page.set_viewport_size(dict(width=width, height=height))
                fit(page, card)
                shot(page, "current-dossier-" + str(width))
            card.locator('[data-dtab="papers"]').first.click()
            exhausted = card.locator("[data-rdeepen]")
            expect(exhausted).to_contain_text("Доступные страницы этого поиска проверены.")
            check(exhausted.locator("[data-rmorepapers]").count() == 0, "exhausted_search_has_no_start_button")
            check(not starts, "reading_current_dossier_does_not_start_search")
            card.locator("[data-dclose]").click()
            with page.expect_download(timeout=90000) as download:
                page.locator("[data-dreport]:enabled").click()
            report = out / "current-portfolio.html"
            download.value.save_as(report)
            html = report.read_text()
            check(all(text in html for text in ("NCT05768347", "9 из 9", "0 из 9", "5 из 7", "28,3%")),
                  "current_export_contains_quantitative_analysis")
            result["export_sha256"] = digest(report)

            # Reproduce the previously unfinished TIL -> old Olaparib transition.
            page.set_viewport_size(dict(width=390, height=844))
            card = open_card(page, LARGE_ARCHIVE, OLAPARIB, "Olaparib")
            card.locator('[data-dtab="papers"]').first.click()
            extension = card.locator("[data-rdeepen]")
            expect(extension.get_by_role("button", name="Продолжить поиск статей", exact=True)).to_be_visible()
            check(not starts, "archive_search_requires_manual_start")
            check("Архивная версия" in card.inner_text(), "archive_version_visible")
            shot(page, "old-archive-continuation-390")

            # Use the small archived public case for a bounded real continuation.
            card = open_card(page, ARCHIVE, OLAPARIB, "Olaparib")
            hand = card.locator("[data-rhandoff]")
            hand.locator(":scope > summary").click()
            prompt = hand.locator("textarea")
            expect(prompt).to_be_visible(timeout=60000)
            safe_prompt(prompt.input_value(), "card_handoff")
            check("Olaparib" in prompt.input_value() and "NCT02032823" in prompt.input_value(),
                  "card_handoff_matches_candidate")
            hand.locator("[data-rcopy]").click()
            expect(hand.locator("[data-rnotice]")).to_contain_text("скопир", ignore_case=True)
            check(hand.locator('a[href="https://chatgpt.com/"]').count() == 1, "handoff_opens_manual_research_entry")
            hand.locator(":scope > summary").click()
            card.locator('[data-dtab="papers"]').first.click()
            section = card.locator("[data-rdeepen]")
            initial = api("ask/deepen", dict(action="status", id=ARCHIVE, key=OLAPARIB))
            result["live_before"] = {key: initial.get(key) for key in ("state", "revision", "basis", "remaining", "can_continue")}
            if args.live_deepen:
                expect(section.locator("[data-rmorepapers]")).to_be_visible()
                with page.expect_response(lambda r: r.url.endswith("/api/science/ask/deepen")
                                          and (r.request.post_data_json or {}).get("action") == "start") as response:
                    section.locator("[data-rmorepapers]").click()
                check(response.value.ok, "manual_continuation_accepted")
                deadline = time.monotonic() + 240
                while time.monotonic() < deadline:
                    current = api("ask/deepen", dict(action="status", id=ARCHIVE, key=OLAPARIB))
                    if current["state"] not in ("queued", "running") and current["revision"] > initial["revision"]:
                        break
                    page.wait_for_timeout(500)
                else:
                    raise AssertionError("The live continuation did not settle in 240 seconds.")
                check(current["revision"] == initial["revision"] + 1 and len(starts) == 1,
                      "one_click_creates_one_continuation", starts=starts)
                expect(section).to_contain_text("Дополнительно просмотрено", timeout=30000)
                check("новых источников" in section.inner_text() and "новых PMID" in section.inner_text(),
                      "source_and_pmid_denominators_are_distinct")
                result["live_after"] = {key: current.get(key) for key in
                                        ("state", "revision", "basis", "remaining", "remaining_unknown", "last",
                                         "can_continue", "additional_screened", "additional_unique_screened",
                                         "new_source_count", "new_count")}
                result["live_after"]["public_sources"] = [
                    {k: item.get(k) for k in ("id", "title", "url", "source_label", "relationship", "population_scope")}
                    for item in current.get("papers", [])]
                if current.get("papers"):
                    section.locator("details > summary").click()
                    shown = section.locator("[data-rnewrefs] li").count()
                    check(shown == min(24, len(current["papers"])), "continuation_first_page",
                          shown=shown, total=len(current["papers"]))
                    if len(current["papers"]) > 24:
                        section.locator("[data-rnextrefs]").click()
                        check(section.locator("[data-rnewrefs] li").count() == min(48, len(current["papers"])),
                              "continuation_next_page")
                shot(page, "manual-continuation-390")
            card.locator("[data-dclose]").click()
            page.set_viewport_size(dict(width=1440, height=900))
            # The small control fits all sources inline; the large archive exercises the full file.
            open_issue(page, LARGE_ARCHIVE, 1249)
            hand = page.locator(".dd > .rtools [data-rhandoff]")
            hand.locator(":scope > summary").click()
            prompt = hand.locator("textarea")
            expect(prompt).to_be_visible(timeout=60000)
            safe_prompt(prompt.input_value(), "portfolio_handoff")
            with page.expect_download() as download:
                hand.locator("[data-rdownload]").click()
            task = out / "public-deep-research-task.md"
            download.value.save_as(task)
            safe_prompt(task.read_text(), "downloaded_handoff")
            check(len(task.read_text()) > len(prompt.input_value()), "handoff_download_contains_all_links")
            result["handoff_sha256"] = digest(task)
            open_issue(page, MONTH, 87)
            inventory = page.locator(".dd > .rtools [data-rinventory]")
            inventory.locator(":scope > summary").click()
            expect(inventory).to_contain_text("Уникальных протоколов NCT")
            values = inventory.locator(".rfig dd").all_text_contents()
            check(values[:4] == ["68", "74", "87", "59"], "inventory_denominators_are_separate", values=values)
            for width, height in VIEWPORTS:
                page.set_viewport_size(dict(width=width, height=height))
                fit(page)
                shot(page, "inventory-" + str(width))
            check(len(starts) == int(args.live_deepen), "no_implicit_search_start")
            context.close()
            app.close()
        check(saved_hashes() == before, "frozen_history_and_dossiers_unchanged", files=len(before))
        check(not result["page_errors"], "no_javascript_errors", errors=result["page_errors"])
        # Aborted requests caused by an explicit navigation are diagnostic, not source failures.
        failures = [r for r in result["failed_requests"] if "ERR_ABORTED" not in (r["failure"] or "")]
        check(not failures, "no_unexpected_browser_network_failures", failures=failures)
        final_sha = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
        final_dirty = bool(subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain"]))
        final_info = read(args.server_info.resolve())
        sources_unchanged = all(digest(ROOT / name) == expected for name, expected in result["source_files"].items())
        result["code_clean"] = not source_dirty and not final_dirty
        result["sealed"] = (sealed_at_start and result["code_clean"] and sources_unchanged
                            and final_sha == candidate and final_info.get("sha") == candidate
                            and final_info.get("stage_dirty") is False and final_info.get("pid") == info.get("pid"))
        if args.require_sealed:
            check(result["sealed"], "sealed_candidate_at_end", candidate=candidate, source_sha=final_sha,
                  source_dirty=final_dirty, sources_unchanged=sources_unchanged)
        result["valid"] = True
    except Exception as exc:
        result.update(valid=False, error=str(exc), traceback=traceback.format_exc())
        raise
    finally:
        after = saved_hashes()
        (out / "history-after.json").write_text(json.dumps(after, indent=2) + "\n")
        result["frozen_history_unchanged"] = before == after
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        result["checks_passed"] = sum(bool(check["passed"]) for check in checks)
        (out / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({key: result.get(key) for key in
                          ("valid", "checks_passed", "browser", "source_sha", "error")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
