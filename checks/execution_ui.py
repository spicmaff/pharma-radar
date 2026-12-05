"""Small browser acceptance for execution visibility on an isolated preview.

No research is submitted, no model is launched, no external page is visited.
Use the real preview API and a deliberately prepared private dossier fixture.
Chromium must already be installed; this script never downloads a browser.
"""
from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
CYCLE = ROOT.parent
FILES = ("execution_availability.py", "execution_summary.py", "science_api.py", "server.py", "prism.py",
         "decision_export.py", "static/execution.js", "static/execution.css", "static/ask.js",
         "static/decisions.js", "static/prism.js", "static/index.html", "checks/execution_ui.py")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--server-info", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--card-key", required=True)
    parser.add_argument("--chromium", type=Path)
    parser.add_argument("--require-sealed", action="store_true")
    args = parser.parse_args()
    info_path = args.server_info.resolve()
    if not info_path.is_relative_to((CYCLE / "runtime").resolve()):
        parser.error("The preview receipt must belong to this cycle's runtime.")
    info = json.loads(info_path.read_text())
    data = Path(info.get("data", "")).resolve()
    out = args.output.resolve()
    endpoint = urlsplit(info.get("url", ""))
    if (info.get("schema") != "isolated-integration-preview/1" or info.get("bind") != "127.0.0.1"
            or info.get("deploy_authorized") is not False or info.get("auto_run") is not False
            or endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1"
            or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
            or endpoint.path not in ("", "/") or not endpoint.port
            or endpoint.port in {8926, 18946} or not 1024 <= endpoint.port <= 65535
            or not data.is_relative_to((CYCLE / "runtime").resolve())
            or data.is_relative_to(ROOT)
            or not out.is_relative_to((CYCLE / "qa/browser").resolve())
            or out.is_relative_to(data)):
        parser.error("An isolated loopback preview and this cycle's separate qa/browser output are required.")
    if not re.fullmatch(r"[a-f0-9]{32}", args.run_id) or not re.fullmatch(r"[a-f0-9]{18}", args.card_key):
        parser.error("Provide an exact saved run identifier and dossier key.")
    token = (data / "operator.token").read_text().strip()
    if not token:
        parser.error("The isolated preview has no operator token.")
    base = info["url"].rstrip("/")
    os.umask(0o077)
    out.mkdir(parents=True, exist_ok=True)

    def git(*words):
        return subprocess.check_output(["git", "-C", str(ROOT), *words], text=True).strip()

    def source_hashes():
        return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES}

    def redact(value):
        return str(value).replace(token, "[redacted]")

    source_sha = git("rev-parse", "HEAD")
    source_dirty = bool(git("status", "--porcelain"))
    sealed = (info.get("sha") == source_sha and info.get("stage_dirty") is False and not source_dirty)
    result = dict(schema="execution-browser-checks/1", started_at=datetime.now(timezone.utc).isoformat(),
                  preview=base, run_id=args.run_id, card_key=args.card_key,
                  source_sha=source_sha, preview_sha=info.get("sha"), source_dirty=source_dirty,
                  preview_stage_dirty=info.get("stage_dirty"), sealed=sealed,
                  require_sealed=args.require_sealed, source_files=source_hashes(),
                  fixture_only=True, research_submitted=False, model_launched=False,
                  checks=[], page_errors=[], console_errors=[], failed_requests=[], http_errors=[],
                  denied_external_requests=[], screenshots=[])

    def check(value, name, **details):
        result["checks"].append(dict(name=name, passed=bool(value), **details))
        if not value:
            raise AssertionError(name)

    def clean_url(url):
        parsed = urlsplit(url)
        return redact(parsed.scheme + "://" + parsed.netloc + parsed.path)

    app = None
    try:
        check(not args.require_sealed or sealed, "source_sealed_when_required")
        with sync_playwright() as pw:
            chromium = args.chromium
            if chromium is None:
                candidate = Path(pw.chromium.executable_path)
                if candidate.is_file():
                    chromium = candidate
                else:
                    candidates = sorted((Path.home() / ".cache/ms-playwright").glob(
                        "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
                    chromium = candidates[-1] if candidates else None
            check(chromium is not None and chromium.is_file(), "cached_chromium_present")
            app = pw.chromium.launch(headless=True, executable_path=str(chromium))
            context = app.new_context(viewport={"width": 1440, "height": 1000},
                                      locale="ru-RU", timezone_id="Europe/Moscow", accept_downloads=False)
            context.add_init_script("if (location.origin === " + json.dumps(base) + ") {sessionStorage.setItem('radarToken', " + json.dumps(token) + ");}")

            def guard_route(route):
                parsed = urlsplit(route.request.url)
                if parsed.scheme in {"about", "data", "blob"} or (
                    parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and parsed.port == endpoint.port):
                    route.continue_()
                else:
                    result["denied_external_requests"].append(clean_url(route.request.url))
                    route.abort("blockedbyclient")

            context.route("**/*", guard_route)
            page = context.new_page()
            page.set_default_timeout(30000)
            page.on("pageerror", lambda error: result["page_errors"].append(redact(error)))
            page.on("console", lambda message: result["console_errors"].append(redact(message.text))
                    if message.type == "error" else None)
            page.on("requestfailed", lambda request: result["failed_requests"].append(
                dict(url=clean_url(request.url), failure=redact(request.failure or "unknown"))))
            page.on("response", lambda response: result["http_errors"].append(
                dict(url=clean_url(response.url), status=response.status)) if response.status >= 400 else None)

            def api(route, body):
                response = context.request.post(base + "/api/science/" + route, data=body,
                    headers={"Authorization": "Bearer " + token, "X-Radar-UI": "1",
                             "Content-Type": "application/json"}, timeout=60000, max_redirects=0)
                if not response.ok:
                    raise AssertionError("Isolated API returned HTTP " + str(response.status) + " for " + route)
                return response.json()

            def response_for(route, **criteria):
                def matches(response):
                    if urlsplit(response.url).path != "/api/science/" + route:
                        return False
                    body = response.request.post_data_json or {}
                    return isinstance(body, dict) and all(body.get(k) == v for k, v in criteria.items())
                return matches

            def availability(mode, trigger):
                with page.expect_response(response_for("execution/preflight", mode=mode)) as future:
                    trigger()
                payload = future.value.json()
                deadline = time.monotonic() + 15
                while payload.get("probe_pending") and time.monotonic() < deadline:
                    expect(page.locator("[data-availability-refresh]")).to_be_enabled()
                    page.wait_for_timeout(250)
                    with page.expect_response(response_for("execution/preflight", mode=mode)) as future:
                        page.locator("[data-availability-refresh]").click()
                    payload = future.value.json()
                expect(page.locator("#qavailability .execution-components")).to_be_visible()
                return payload

            fast = availability("FAST", lambda: page.goto(base + "/#atlas/ask", wait_until="domcontentloaded"))
            check(fast.get("schema") == "execution-availability/1" and fast.get("mode") == "FAST", "fast_snapshot_contract")
            fast_model = next((row for row in fast.get("components", []) if row.get("id") == "research_model"), {})
            check(fast_model.get("status") == "not_required", "fast_model_review_not_required")
            expect(page.locator("#qavailability")).to_contain_text("не запрашивается")
            check(page.locator("#qgo").is_enabled(), "fast_launch_button_enabled")
            full = availability("FULL", lambda: page.locator('[name="speed"][value="full"]').check())
            check(full.get("mode") == "FULL" and not full.get("probe_pending"), "full_snapshot_finished")
            model = next((row for row in full.get("components", []) if row.get("id") == "research_model"), {})
            check(model.get("inference_tested") is False, "preflight_does_not_claim_inference")
            check(full.get("blocks_launch") is False and page.locator("#qgo").is_enabled(), "availability_never_disables_launch",
                  observed_model_status=model.get("status"))
            check("Проверяю доступность" not in page.locator("#qavailability").inner_text(), "availability_loading_replaced")
            page.locator("#qavailability").get_by_text("Границы проверки", exact=True).click()
            expect(page.locator("#qavailability")).to_contain_text("Основной поиск по реестрам")
            expect(page.locator("#qavailability")).to_contain_text("Разбор самого вопроса")
            check(True, "availability_scope_visible")
            result["availability"] = dict(fast=fast, full=full)
            page.screenshot(path=str(out / "availability-desktop.png"), full_page=False, animations="disabled")
            result["screenshots"].append("availability-desktop.png")

            with page.expect_response(response_for("prism/card", id=args.run_id, key=args.card_key), timeout=60000) as future:
                page.goto(base + "/#atlas/ask/" + args.run_id + "/" + args.card_key, wait_until="domcontentloaded")
            dossier = future.value.json()
            check(future.value.ok and dossier.get("card", {}).get("key") == args.card_key, "exact_fixture_dossier_opened")
            summary = dossier.get("execution_summary") or {}
            check(summary.get("schema") == "execution-summary/1", "dossier_summary_contract")
            panel = page.locator("#dinner [data-execution-summary]")
            expect(panel).to_be_visible(timeout=60000)
            panel.locator(":scope > summary").click()
            expect(panel).to_contain_text("Что реально выполнено")
            rows = summary.get("items", [])
            check(panel.locator(".execution-items > li").count() == len(rows), "rendered_items_match_api", items=len(rows))
            displayed = panel.inner_text()
            check(all(row.get("status_label", "") in displayed for row in rows), "rendered_statuses_match_controller")
            input_index = next((i for i, row in enumerate(rows) if isinstance(row.get("details"), dict)
                                and "inputs" in row["details"] and "result" in row["details"]), None)
            check(input_index is not None, "fixture_has_saved_input_and_result")
            evidence = panel.locator(".execution-items > li").nth(input_index).locator(".execution-evidence")
            evidence.locator(":scope > summary").click()
            values = evidence.locator(".execution-values")
            expect(values).to_be_visible()
            expect(values).to_contain_text('"inputs"')
            expect(values).to_contain_text('"result"')
            check(True, "saved_inputs_and_result_visible")
            check("сам по себе не подтверждает" in panel.inner_text(), "calculation_truth_boundary_visible")
            result["dossier_summary"] = summary

            for width, height in ((1440, 1000), (390, 844), (320, 740)):
                page.set_viewport_size({"width": width, "height": height})
                expect(values).to_be_visible()
                geometry = page.evaluate("""() => {
                  const d=document.documentElement, dialog=document.querySelector('dialog[open]');
                  const panel=document.querySelector('#dinner [data-execution-summary]');
                  const box=panel?.getBoundingClientRect();
                  return {width:innerWidth, document:d.scrollWidth,
                    dialogClient:dialog?.clientWidth, dialogScroll:dialog?.scrollWidth,
                    panelLeft:box?.left, panelRight:box?.right};
                }""")
                check(geometry["document"] <= width + 1 and geometry["panelLeft"] >= -1
                      and geometry["panelRight"] <= width + 1
                      and geometry["dialogScroll"] <= geometry["dialogClient"] + 1,
                      "no_horizontal_overflow_" + str(width), geometry=geometry)
                name = "dossier-execution-" + str(width) + ".png"
                page.screenshot(path=str(out / name), full_page=False, animations="disabled", caret="hide")
                result["screenshots"].append(name)

            export = api("decisions/export", {"id": args.run_id})
            html = export.get("html", "")
            check(isinstance(html, str) and "Что реально выполнено" in html, "html_export_contains_execution_summary")
            check(rows[input_index]["label"] in html, "html_export_contains_same_calculation")
            check("Исходные данные" in html and "inputs" in html and "result" in html, "html_export_contains_input_and_result")
            (out / "fixture-export.html").write_text(html, encoding="utf-8")
            result["export_sha256"] = sha256(html.encode()).hexdigest()
            check(not result["page_errors"], "no_page_errors")
            check(not result["console_errors"], "no_console_errors")
            failures = [item for item in result["failed_requests"] if "ERR_ABORTED" not in item["failure"]]
            check(not failures, "no_network_failures", navigation_aborts=len(result["failed_requests"]) - len(failures))
            check(not result["http_errors"], "no_http_errors")
            check(not result["denied_external_requests"], "no_external_requests")
            context.close()
            app.close()
            app = None
        check(source_hashes() == result["source_files"] and git("rev-parse", "HEAD") == source_sha,
              "source_unchanged_during_browser_check")
        result["passed"] = True
    except Exception as error:
        result["passed"] = False
        result["error"] = dict(type=type(error).__name__, message=redact(error))
    finally:
        if app is not None:
            try:
                app.close()
            except Exception:
                pass
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        result["checks_passed"] = sum(item["passed"] for item in result["checks"])
        result["checks_total"] = len(result["checks"])
        (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in ("passed", "checks_passed", "checks_total", "sealed")}, ensure_ascii=False))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
