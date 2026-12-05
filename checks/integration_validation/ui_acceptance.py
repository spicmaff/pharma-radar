"""Ordinary-browser FAST/FULL/DEEP, repeat, history, scenario and export checks.

Only a private loopback preview whose data belong to this integration cycle is
accepted. Missing UI controls are failures, never bypassed with injected DOM.
"""
from __future__ import annotations
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener,ProxyHandler,Request
import argparse
import json
import os
import re
import subprocess
import time
import traceback

ROOT=Path(__file__).resolve().parents[2]
CYCLE=ROOT.parent
QUESTION="Разбери исследование NCT02032823 при раке молочной железы."

def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
def digest(p):return sha256(p.read_bytes()).hexdigest()
def git(*a):return subprocess.check_output(["git","-C",str(ROOT),*a],text=True).strip()

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--server-info",type=Path,required=True)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--deadline",type=float,default=900)
    cli.add_argument("--control-deadline",type=float,default=120)
    cli.add_argument("--chromium")
    cli.add_argument("--require-sealed",action="store_true")
    cli.add_argument("--question",default=QUESTION)
    cli.add_argument("--modes",nargs="+",choices=["fast","full","deep"],default=["fast","full","deep"])
    args=cli.parse_args(argv)
    info=json.loads(args.server_info.read_bytes());data=Path(info["data"]).resolve()
    origin=urlsplit(info["url"]);out=args.out.resolve()
    if origin.scheme!="http" or origin.hostname!="127.0.0.1" or origin.port in {8926,18946}:
        cli.error("private loopback preview required")
    if info.get("deploy_authorized") is not False or not data.is_relative_to(CYCLE) or data.is_relative_to(ROOT):
        cli.error("integration-cycle private preview receipt required")
    if not out.is_relative_to(CYCLE/"qa") or out.is_relative_to(data):
        cli.error("new output must be under integration cycle/qa and outside runtime data")
    os.umask(0o077);out.mkdir(parents=True,exist_ok=False)
    token=(data/"operator.token").read_text().strip()
    base=info["url"].rstrip("/")
    opener=build_opener(ProxyHandler({}))
    result={"schema":"integration-browser-acceptance/1","started_at":datetime.now(timezone.utc).isoformat(),
       "candidate":info.get("sha"),"source_sha":git("rev-parse","HEAD"),"dirty":bool(git("status","--porcelain")),
       "preview":base,"checks":[],"cases":[],"page_errors":[],"network_errors":[],
       "chatgpt_comparison":"not_run","deployment":False,
       "history_scope":"Persisted query history plus browser navigation back to exact saved query/dossier",
       "controls":{"valid":False,"status":"not_run","events":[]}}
    def check(ok,name,**extra):
        result["checks"].append({"name":name,"passed":bool(ok),**extra})
        save(out/"receipt.json",result)
        if not ok:raise AssertionError(name)
    def api(op,body=None):
        request=Request(base+"/api/science/"+op,data=json.dumps(body or {},ensure_ascii=False).encode(),
            headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","X-Radar-UI":"1"})
        with opener.open(request,timeout=60) as response:return json.load(response)
    def wait(ident):
        until=time.monotonic()+args.deadline
        while time.monotonic()<until:
            question=api("ask/read",{"id":ident})
            state=question.get("state")
            if state in {"error","failed","cancelled","needs_clarification","unsupported"}:
                raise AssertionError("query stopped: "+str(state))
            if state=="done":
                if not question.get("items"):raise AssertionError("ordinary exact-NCT query has no items")
                status=api("decisions/status",{"id":ident})
                if status.get("state") in {"done","partial"}:
                    check(status["state"]=="done","all_dossiers_completed",id=ident,state=status["state"])
                    return question,api("decisions/report",{"id":ident})
            time.sleep(.5)
        raise TimeoutError("saved query remains incomplete: "+ident)
    if args.require_sealed:
        check(not result["dirty"] and result["source_sha"]==info.get("sha") and info.get("stage_dirty") is False,"sealed_candidate")
    from playwright.sync_api import sync_playwright,expect
    chrome=args.chromium
    if not chrome:
        cached=sorted((Path.home()/".cache/ms-playwright").glob("chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
        if cached:chrome=str(cached[-1])
    try:
        with sync_playwright() as pw:
            app=pw.chromium.launch(headless=True,executable_path=chrome)
            context=app.new_context(viewport={"width":1440,"height":900},locale="ru-RU",accept_downloads=True)
            page=context.new_page();page.set_default_timeout(30000)
            page.on("pageerror",lambda e:result["page_errors"].append(str(e).replace(token,"[REDACTED]")))
            page.on("requestfailed",lambda r:result["network_errors"].append({"url":r.url.split("?")[0],"reason":r.failure}))
            page.goto(base+"/#atlas/ask",wait_until="domcontentloaded")
            page.locator("#qtext:visible,#auth input:visible").first.wait_for()
            if page.locator("#auth").is_visible():
                page.get_by_label("Локальный ключ").fill(token)
                page.get_by_role("button",name="Открыть",exact=True).click()
                page.locator("#auth").wait_for(state="hidden")
            def submit(mode):
                page.goto(base+"/#atlas/ask",wait_until="domcontentloaded")
                page.locator("#qhistory").wait_for()
                expect(page.locator("#main")).not_to_have_attribute("aria-busy","true")
                page.locator("#qtext").wait_for()
                control=page.locator(f'[name="speed"][value="{mode}"]')
                check(control.count()==1,"ordinary_mode_control_present",mode=mode)
                control.check()
                page.locator("#qtext").fill(args.question)
                if page.locator("#pages12").count():page.locator("#pages12").uncheck()
                expect(control).to_be_checked()
                with page.expect_response(lambda r:r.url.endswith("/api/science/ask/submit") and r.request.method=="POST") as response:
                    page.locator("#qgo").click()
                res=response.value
                check(res.ok,"ordinary_submit_http",mode=mode,status=res.status)
                body=res.request.post_data_json
                check(body.get("speed")==mode and body.get("question")==args.question,"ordinary_submit_intent",mode=mode,actual_speed=body.get("speed"),question_matches=body.get("question")==args.question)
                payload=res.json()
                check(isinstance(payload.get("id"),str) and bool(re.fullmatch("[0-9a-f]{32}",payload["id"])),"ordinary_query_id",mode=mode)
                return payload["id"]
            # Use a cold, ordinary exact-NCT FULL request for real controls.
            # A request finishing before a control is never a successful pause.
            controls=result["controls"]
            control_id=None
            def observe_control(j,stage):
                controls["events"].append({"stage":stage,"state":j.get("state"),
                    "cancel_requested":j.get("cancel_requested"),
                    "pause_requested":j.get("pause_requested"),
                    "jobs":[{"stage":v.get("stage"),"status":v.get("status"),
                             "attempts":v.get("attempts"),"progress":v.get("progress")}
                            for v in j.get("jobs",[])]})
                save(out/"controls.json",controls)
            def wait_control_state(states,stage):
                until=time.monotonic()+args.control_deadline
                last=None
                while time.monotonic()<until:
                    j=api("ask/jobs",{"id":control_id})
                    signature=(j.get("state"),tuple((v.get("stage"),v.get("status")) for v in j.get("jobs",[])))
                    if signature!=last:observe_control(j,stage);last=signature
                    if j.get("state") in states:return j
                    if j.get("state") in {"done","failed","cancelled","unknown"}:
                        raise AssertionError("control scenario unreachable: "+str(j.get("state"))+" before "+stage)
                    time.sleep(.25)
                raise TimeoutError("real control did not reach "+str(sorted(states)))
            try:
                control_id=submit("full");controls["id"]=control_id;controls["status"]="running"
                page.wait_for_url(lambda u:("#atlas/ask/"+control_id) in str(u))
                active=wait_control_state({"queued","running"},"before_pause")
                check(any(j.get("status") in {"queued","running"} for j in active.get("jobs",[])),
                      "real_control_active_before_pause",id=control_id)
                expect(page.locator("#qpause")).to_be_visible(timeout=5000)
                with page.expect_response(lambda r:r.url.endswith("/api/science/ask/pause")) as response:
                    page.locator("#qpause").click()
                check(response.value.ok,"real_pause_http",status=response.value.status)
                paused=wait_control_state({"paused"},"paused")
                check(paused.get("pause_requested") is True,"real_pause_acknowledged",id=control_id)
                expect(page.locator("#qresume")).to_be_visible(timeout=5000)
                with page.expect_response(lambda r:r.url.endswith("/api/science/ask/resume")) as response:
                    page.locator("#qresume").click()
                check(response.value.ok,"real_resume_http",status=response.value.status)
                resumed=wait_control_state({"queued","running"},"resumed")
                check(resumed.get("pause_requested") is not True,"real_resume_released_pause",id=control_id)
                expect(page.locator("#qcancel")).to_be_visible(timeout=5000)
                with page.expect_response(lambda r:r.url.endswith("/api/science/ask/cancel")) as response:
                    page.locator("#qcancel").click()
                check(response.value.ok,"real_cancel_http",status=response.value.status)
                cancelled=wait_control_state({"cancelled"},"cancelled")
                check(cancelled.get("cancel_requested") is True,"real_cancel_acknowledged",id=control_id)
                saved_query=api("ask/read",{"id":control_id})
                save(out/"cancelled-query.json",saved_query)
                check(saved_query.get("id")==control_id and saved_query.get("question")==args.question,
                      "cancel_preserves_saved_query_identity",id=control_id)
                controls.update(valid=True,status="passed")
            except Exception as exc:
                controls.update(status="inconclusive_or_failed",
                    error={"type":type(exc).__name__,"message":str(exc).replace(token,"[REDACTED]")})
                page.screenshot(path=str(out/"controls-failure.png"))
            finally:
                # The only cleanup target is this runner's own control request.
                # Preserve all raw progress; never cancel other queued research.
                if control_id and not controls["valid"]:
                    try:
                        cleanup=api("ask/cancel",{"id":control_id})
                        observe_control(cleanup,"cleanup_cancel_own_request")
                    except Exception as exc:
                        controls["cleanup_error"]=str(exc).replace(token,"[REDACTED]")
                save(out/"controls.json",controls)
                save(out/"receipt.json",result)
            original={}
            for mode in args.modes:
                record={"mode":mode,"valid":False};result["cases"].append(record)
                try:
                    ident=submit(mode);record["id"]=ident
                    q,report=wait(ident)
                    save(out/(mode+"-query.json"),q);save(out/(mode+"-report.json"),report)
                    check(q.get("speed")==mode,"persisted_mode",mode=mode,actual=q.get("speed"))
                    check(bool(report.get("cards")),"ordinary_query_has_dossiers",mode=mode)
                    original[mode]=(q,report)
                    page.goto(base+"/#atlas/ask/"+ident,wait_until="domcontentloaded")
                    expect(page.locator("[data-dreport]:enabled")).to_be_visible(timeout=60000)
                    card=report["cards"][0];key=card["key"]
                    card_path=data/"decisions-v5"/ident/(key+".json")
                    before=digest(card_path)
                    page.goto(base+"/#atlas/ask/"+ident+"/"+key,wait_until="domcontentloaded")
                    dlg=page.locator("#dcard[open]")
                    expect(dlg.locator("#dinner h2")).to_have_text(card["name"],ignore_case=True,timeout=60000)
                    check(key in page.url,"exact_card_navigation",mode=mode)
                    evidence=dlg.get_by_text("Доказательства и ограничения решения",exact=True)
                    check(evidence.count()==1,"source_evidence_panel_present",mode=mode)
                    evidence.click()
                    expect(dlg).to_contain_text("Клинические доказательства")
                    recommendation=(card.get("unified_decision") or {}).get("recommendation",{}).get("text")
                    check(bool(recommendation) and recommendation in dlg.inner_text(),"unified_recommendation_visible",mode=mode)
                    for width,height in [(1440,900),(390,844),(320,740)]:
                        page.set_viewport_size({"width":width,"height":height})
                        geo=page.evaluate("({viewport:innerWidth,document:document.documentElement.scrollWidth})")
                        check(geo["document"]<=geo["viewport"]+2,"minimal_interface_width",mode=mode,width=width,geometry=geo)
                        page.screenshot(path=str(out/f"{mode}-card-{width}.png"),animations="disabled",caret="hide")
                    page.set_viewport_size({"width":1440,"height":900})
                    # Ordinary UI scenario form; no scores are presented as evidence.
                    scenario=dlg.locator('[data-dtab="decision"],[data-dtab="policy"],[data-dtab="review"]').first
                    if scenario.count():scenario.click()
                    form=dlg.locator("#dwhat")
                    if not form.count():
                        for button in dlg.locator("[data-dtab]").all():
                            button.click()
                            if dlg.locator("#dwhat").count():break
                        form=dlg.locator("#dwhat")
                    check(form.count()==1,"scenario_form_present",mode=mode)
                    field=form.locator('input[name="clinical"]')
                    check(field.count()==1,"scenario_input_present",mode=mode)
                    field.fill("50")
                    with page.expect_response(lambda r:r.url.endswith("/api/science/decisions/whatif12")) as response:
                        form.locator('button[type="submit"],button:not([type])').first.click()
                    scenario_payload=response.value.json()
                    save(out/(mode+"-scenario.json"),scenario_payload)
                    check(response.value.ok and bool(scenario_payload.get("work")),"scenario_recalculation",mode=mode)
                    check(digest(card_path)==before,"scenario_preserves_saved_dossier",mode=mode)
                    dlg.locator("[data-dclose]").click()
                    with page.expect_download(timeout=90000) as download:
                        page.locator("[data-dreport]:enabled").click()
                    target=out/(mode+"-portfolio.html");download.value.save_as(target)
                    html=target.read_text()
                    check(card["name"].casefold() in html.casefold(),"export_contains_candidate",mode=mode)
                    check(digest(card_path)==before,"export_preserves_saved_dossier",mode=mode)
                    record["export_sha256"]=digest(target)
                    # Explicit history navigation after a real card page visit.
                    page.goto(base+"/#atlas/ask/"+ident+"/"+key,wait_until="domcontentloaded")
                    expect(page.locator("#dcard[open] #dinner h2")).to_have_text(card["name"],ignore_case=True,timeout=60000)
                    page.goto(base+"/#atlas/ask",wait_until="domcontentloaded")
                    page.go_back(wait_until="domcontentloaded")
                    expect(page.locator("#dcard[open] #dinner h2")).to_have_text(card["name"],ignore_case=True,timeout=60000)
                    check("/"+ident+"/"+key in page.url,"history_returns_to_exact_dossier",mode=mode)
                    page.goto(base+"/#atlas/ask",wait_until="domcontentloaded")
                    page.locator("#qhistory summary").click()
                    saved_link=page.locator('#qhistory a[href="#atlas/ask/'+ident+'"]')
                    expect(saved_link).to_be_visible(timeout=10000)
                    check(args.question in saved_link.inner_text(),"saved_query_history_contains_question",mode=mode)
                    saved_link.click()
                    expect(page.locator("[data-dreport]:enabled")).to_be_visible(timeout=60000)
                    check(page.url.endswith("#atlas/ask/"+ident),"saved_history_opens_original_query",mode=mode)
                    record["valid"]=True
                except Exception as exc:
                    record["error"]={"type":type(exc).__name__,"message":str(exc).replace(token,"[REDACTED]")}
                    page.screenshot(path=str(out/(mode+"-failure.png")))
                    save(out/"receipt.json",result)
            if "fast" in original:
                mode="fast";qid=submit(mode);q2,r2=wait(qid);q1,r1=original[mode]
                save(out/"repeat-query.json",q2);save(out/"repeat-report.json",r2)
                check(q2["question"]==q1["question"],"repeated_question_preserved")
                candidate=lambda r:sorted((c["name"].casefold(),tuple(sorted(c.get("ncts",[])))) for c in r["cards"])
                check(candidate(r1)==candidate(r2),"repeated_candidate_identity")
                record={"id":qid,"parent":q1["id"],"question_preserved":True,
                        "cache_evidence":q2.get("runtime"),"tokens_saved":"not_inferred_without_call_measurements"}
                save(out/"repeat.json",record)
            check(not result["page_errors"],"no_browser_javascript_errors")
            failures=[e for e in result["network_errors"] if "ERR_ABORTED" not in str(e["reason"])]
            check(not failures,"no_unexpected_browser_transport_errors",errors=failures)
            context.close();app.close()
    except Exception as exc:
        result["fatal"]={"type":type(exc).__name__,"message":str(exc).replace(token,"[REDACTED]"),"traceback":traceback.format_exc().replace(token,"[REDACTED]")}
    result["finished_at"]=datetime.now(timezone.utc).isoformat()
    result["valid"]=not result.get("fatal") and result["controls"]["valid"] and len(result["cases"])==len(args.modes) and all(c["valid"] for c in result["cases"]) and all(c["passed"] for c in result["checks"])
    result["final_sha"]=git("rev-parse","HEAD")
    result["final_dirty"]=bool(git("status","--porcelain"))
    if args.require_sealed:result["valid"] &= result["final_sha"]==result["source_sha"] and not result["final_dirty"]
    save(out/"receipt.json",result)
    print(json.dumps({"out":str(out),"valid":result["valid"],"checks":len(result["checks"]),"cases":result["cases"]},ensure_ascii=False))
    return 0 if result["valid"] else 1

if __name__=="__main__":raise SystemExit(main())
