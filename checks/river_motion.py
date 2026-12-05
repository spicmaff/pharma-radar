"""Offline browser acceptance for River motion, source links and year navigation."""
import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def history_case(page, root, collection, width, reduced):
    data = json.loads((root / "river_{}.json".format(collection)).read_text())
    page.set_content('<meta name="viewport" content="width=device-width, initial-scale=1">'
                     '<style>*{box-sizing:border-box}body{margin:0}</style><main></main>')
    page.add_style_tag(path=str(root / "static/river.css"))
    page.add_script_tag(path=str(root / "static/river.js"))
    page.evaluate("([key,data]) => window.mountRiver(document.querySelector('main'),async()=>data,key)", [collection,data])
    entries = page.locator(".rvindex button[data-event]")
    total = entries.count()
    links = page.locator(".rvindex div div").evaluate_all(
        "(rows)=>rows.filter(r=>r.querySelector('button')&&r.querySelector('a')).map(r=>"
        "[Number(r.querySelector('button').dataset.event),r.querySelector('a').getAttribute('href')])")
    same = sum(data["events"][i]["url"] == url for i,url in links)
    slider = page.get_by_role("slider",name="Год среза")
    slider.fill("2000")
    ids = entries.evaluate_all("(els)=>els.map(e=>Number(e.dataset.event))")
    expected = {i for i,r in enumerate(data["events"]) if int(str(r["date"])[:4]) <= 2000}
    actual = set(ids)
    first = page.locator("[data-line]").first
    idx = int(first.get_attribute("data-line"))
    first.focus()
    first.press("Enter")
    selected = page.locator(".rvread a").first.get_attribute("href") == data["events"][idx]["url"]
    duration = page.locator(".rvthread").first.evaluate(
        "el => Math.max(...getComputedStyle(el).transitionDuration.split(',').map(d=>"
        "parseFloat(d)*(d.trim().endsWith('ms')?1:1000)))")
    slider.focus()
    slider.press("ArrowRight")
    immediate = page.locator(".rvtools strong").text_content() == "2001"
    button = page.locator(".rvplay")
    play_offered = button.is_visible() and button.is_enabled()
    # Dispatch even on a hidden button to cover the controller guard.
    button.evaluate("b=>b.click()")
    if reduced:
        page.wait_for_timeout(620)
    else:
        page.wait_for_function("document.querySelector('.rvtools input[type=range]').value !== '2001'")
    advanced = slider.input_value() != "2001"
    stopped_on_change = None
    if not reduced:
        page.emulate_media(reduced_motion="reduce")
        year = slider.input_value()
        page.wait_for_timeout(620)
        stopped_on_change = slider.input_value() == year
    if button.text_content().startswith("Ⅱ"):
        button.evaluate("b=>b.click()")
    return dict(width=width,collection=collection,motion="reduce" if reduced else "no-preference",
                all_rows=total,expected_rows=len(data["events"]),exact_url_targets=same,
                rows_through_2000=len(ids),cutoff_exact=actual==expected,keyboard_opens_exact_source=selected,
                manual_year_immediate=immediate,focus_transition_ms=duration,
                play_offered=play_offered,autoplay_advanced=advanced,
                stopped_when_switched_to_reduce=stopped_on_change,
                horizontal_document_overflow_px=page.evaluate("Math.max(0,document.documentElement.scrollWidth-innerWidth)"))


def exercise(root=ROOT):
    rows = []
    cached = sorted((Path.home()/".cache/ms-playwright").glob("chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True,executable_path=str(cached[-1]) if cached else None)
        for width in (1440,375):
            for reduced in (True,False):
                for collection in ("hiv","bc","gn"):
                    page = browser.new_page(viewport={"width":width,"height":920},reduced_motion="reduce" if reduced else "no-preference")
                    page.route("**/*",lambda route:route.abort())
                    rows.append(history_case(page,root,collection,width,reduced))
                    page.close()
        browser.close()
    faults = []
    for row in rows:
        basic = (row["all_rows"]==row["expected_rows"]==row["exact_url_targets"] and row["cutoff_exact"]
                 and row["keyboard_opens_exact_source"] and row["manual_year_immediate"] and not row["horizontal_document_overflow_px"])
        motion = ((not row["play_offered"] and not row["autoplay_advanced"] and row["focus_transition_ms"]==0)
                  if row["motion"]=="reduce" else
                  (row["play_offered"] and row["autoplay_advanced"] and row["stopped_when_switched_to_reduce"]))
        if not basic or not motion:
            faults.append(dict(width=row["width"],collection=row["collection"],motion=row["motion"],
                               navigation_passed=bool(basic),motion_passed=bool(motion)))
    return dict(spec="river-motion/1",scope="frozen local collections, actual River browser component, offline",
                browser_cases=len(rows),passed_cases=len(rows)-len(faults),faults=faults,rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    result = exercise()
    args.receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print("browser cases",result["browser_cases"],"passed",result["passed_cases"],"faults",len(result["faults"]))
    raise SystemExit(1 if result["faults"] else 0)
