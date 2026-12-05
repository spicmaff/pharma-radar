#!/usr/bin/env python3
"""Offline browser acceptance of the real saved overview plus the isolated UI widget.

HTTP delivery is separately covered by test_result_dossier_integration. Widget
transport here is deliberately stubbed with the actual saved summary response.
"""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import tempfile
from playwright.sync_api import sync_playwright


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser", type=Path, required=True)
    args = parser.parse_args()
    source, replay, out = (getattr(args, k).resolve() for k in ("source", "replay", "output"))
    if out.exists() and any(out.iterdir()):
        parser.error("Use a fresh output directory")
    out.mkdir(parents=True, exist_ok=True)
    # Chromium's UNIX singleton socket needs a short path. This fresh private
    # directory is ours only; durable evidence stays in the requested output.
    owned_tmp = tempfile.TemporaryDirectory(prefix="radar-info-", dir="/tmp")
    temporary = Path(owned_tmp.name)
    os.environ["TMPDIR"] = str(temporary)
    tempfile.tempdir = str(temporary)
    summary = json.loads((replay / "summary.json").read_text())
    widget = (source / "static/dossier_information.js").read_text()
    results, errors, requests = [], [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(args.browser), headless=True,
                                   args=["--disable-gpu"])
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url) if r.url.startswith(("http:", "https:")) else None)
        page.route("http**", lambda route: route.abort())
        for name in ("summary.html", "report.html"):
            page.goto((replay / name).as_uri(), wait_until="load")
            assert page.locator(".radar-information").count() == 1
            assert page.locator(".ri-metrics article").count() <= 6
            assert page.locator(".radar-information").get_by_text("Что охватил поиск", exact=True).is_visible()
            assert "модели не запускались" not in page.locator("body").inner_text()
            for width in (360, 768, 1440):
                page.set_viewport_size({"width": width, "height": 1000})
                dimensions = page.evaluate("({width:innerWidth,scroll:document.documentElement.scrollWidth})")
                assert dimensions["scroll"] <= width + 1, (name, dimensions)
                results.append({"case": name, "width": width, "no_page_overflow": True})
            first = page.locator(".radar-information summary").first
            first.focus()
            page.keyboard.press("Enter")
            assert first.evaluate("el=>el.parentElement.open")
            page.screenshot(path=str(out / (name.replace(".html", "") + "-desktop.png")))
            if name == "report.html":
                page.locator('[data-section="models"]').click()
                assert page.locator('[data-panel="models"]').is_visible()
                page.locator('[data-section="results"]').click()
                link = page.locator('.radar-information a[href^="#result-"]').first
                if link.count():
                    target = link.get_attribute("href")
                    link.click()
                    assert page.locator(target).is_visible(), target
            page.set_viewport_size({"width": 360, "height": 1000})
            page.screenshot(path=str(out / (name.replace(".html", "") + "-mobile.png")))

        # Real emitted HTML in the actual separate widget, without starting a service.
        page.close()
        page = browser.new_page(viewport={"width": 1200, "height": 1000})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url) if r.url.startswith(("http:", "https:")) else None)
        page.route("http**", lambda route: route.abort())
        page.set_content('<!doctype html><html lang="ru"><body><div id="target"></div></body></html>')
        page.add_script_tag(content=widget)
        page.evaluate("""async payload => {
          window.calls=[];
          await window.radarDossierInformation.mount(document.querySelector('#target'),
            async (op,body)=>{window.calls.push({op,body});return payload;},
            {id:payload.question_id,key:payload.candidate_key});
        }""", summary)
        assert page.locator("#target .radar-information").count() == 1
        calls = page.evaluate("window.calls")
        assert len(calls) == 1 and calls[0]["op"] == "results-dossier/summary"
        assert set(calls[0]["body"]) == {"id", "key"}
        assert page.locator("#target").get_attribute("aria-busy") == "false"
        results.append({"case": "widget actual response", "calls": calls, "transport": "stubbed_saved_response"})

        # A stale/mismatched response may not overwrite the selected card.
        wrong = dict(summary, candidate_key="not-the-selected-candidate")
        page.evaluate("""async payload => {
          await window.radarDossierInformation.mount(document.querySelector('#target'),
            async ()=>payload,{id:payload.question_id,key:'expected-key'});
        }""", wrong)
        assert page.locator("#target .radar-information").count() == 0
        assert page.locator("#target button").inner_text() == "Повторить чтение сводки"
        assert "не соответствует" in page.locator("#target").inner_text()
        results.append({"case": "mismatched widget response", "held": True})
        page.evaluate("""async payload => {
          const node=document.querySelector('#target'), request={id:payload.question_id,key:payload.candidate_key};
          const pending=[];
          const call=()=>new Promise(resolve=>pending.push(resolve));
          const first=window.radarDossierInformation.mount(node,call,request);
          const second=window.radarDossierInformation.mount(node,call,request);
          pending[1](payload);await second;
          pending[0]({...payload,html:'<p>STALE_GENERATION</p>'});await first;
        }""", summary)
        assert page.locator("#target .radar-information").count() == 1
        assert "STALE_GENERATION" not in page.locator("#target").inner_text()
        results.append({"case": "out-of-order widget responses", "stale_held": True})
        assert errors == [], errors
        assert requests == [], requests
        browser.close()
    owned_tmp.cleanup()
    receipt = {"schema": "dossier-information-browser/1", "passed": True, "cases": results,
               "page_errors": errors, "http_requests": requests, "model_calls": 0,
               "production_services_started": False,
               "widget_source_sha256": hashlib.sha256(widget.encode()).hexdigest(),
               "summary_sha256": hashlib.sha256((replay / "summary.json").read_bytes()).hexdigest(),
               "limitations": ["Offline files and stubbed UI transport; real HTTP read-only route tested separately.",
                               "No human comprehension/usability score is inferred from layout checks."]}
    receipt["screenshots"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob("*.png")}
    (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"passed": True, "cases": len(results), "page_errors": errors, "http_requests": requests}))


if __name__ == "__main__":
    main()
