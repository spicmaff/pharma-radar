"""Private temporary SQLite and two independent bearer identities; no external calls."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import expert_desk as desk


class ExpertWorkflow(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.db=self.root/"data.sqlite3"
        self.base=datetime.now(timezone.utc)
        self.expiry=desk.serial(self.base+timedelta(days=7))
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("CREATE TABLE asset(id TEXT PRIMARY KEY,revision INTEGER NOT NULL)")
            c.executemany("INSERT INTO asset VALUES(?,?)",[("a",1),("b",1)])
            desk.init(c)
        self.form=dict(asset_id="a",territory="RU",indication="I",as_of="2026-12-03",
             source_ref="foreign-regulator:example",decision_ref="preliminary:1",dossier_revision=1,
             role="legal",assignee="lawyer-17",question="Какие ограничения действуют в РФ?",
             missing_evidence="Локальные применимые документы",decision="Выяснить до принятия решения",
             challenge="Зарубежное разрешение не устанавливает объём локальных прав.",
             due_at=desk.serial(self.base+timedelta(days=2)),revisit_on="2027-01-03",idempotency_key="new-1")
        self.r=self.operator("create",self.form)
        self.out=self.root/"reviewer.token"
        self.credential=desk.issue_credential(self.db,self.r["id"],"lawyer-17","legal",self.expiry,self.out)
        self.token=self.out.read_text().strip()

    def tearDown(self):
        self.temp.cleanup()

    def operator(self,action,body):
        return desk.operator_action(action,body,self.db)

    def review(self,action,body):
        return desk.reviewer_action(action,body,self.token,self.db)

    def response(self,revision=1,key="answer-1"):
        return dict(id=self.r["id"],expected_revision=revision,idempotency_key=key,
                    position="insufficient",statement="Проверена область документа. Допуск РФ не подтверждён.",
                    evidence_refs=["foreign-regulator:example"])

    def transition(self,revision,key):
        return dict(id=self.r["id"],expected_revision=revision,idempotency_key=key,reason="Оператор зафиксировал разбор материалов.")

    def error(self,status,fn,*args):
        with self.assertRaises(desk.DeskError) as ctx:fn(*args)
        self.assertEqual(ctx.exception.status,status)

    def test_uat10_foreign_document_separate_local_rights_and_request_full_scope(self):
        r=self.review("get",{"id":self.r["id"]})
        self.assertEqual(r["scope"],{k:self.form[k] for k in ("asset_id","territory","indication","as_of","source_ref","decision_ref","dossier_revision")})
        self.assertEqual(r["role"],"legal")
        self.assertEqual(r["challenge"],self.form["challenge"])
        self.assertEqual(r["status"],"open")
        self.assertEqual(r["deadline_state"],"pending")
        self.assertEqual(r["pending_with"],"reviewer")
        self.assertNotIn("approved",r)
        self.assertEqual(self.operator("create",self.form),self.r)
        self.error(409,self.operator,"create",dict(self.form,question="Different"))
        with closing(sqlite3.connect(self.db)) as c, c:self.assertEqual(c.execute("select revision from asset where id='a'").fetchone()[0],1)

    def test_uat11_current_dossier_revision_diff_and_one_attestation_after_retry(self):
        with closing(sqlite3.connect(self.db)) as c, c:c.execute("UPDATE asset SET revision=2 WHERE id='a'")
        self.error(412,self.review,"respond",self.response())
        old=self.review("get",{"id":self.r["id"]})
        self.assertTrue(old["scope_stale"])
        edit=dict(self.transition(1,"rev-2"),reason="Появился конкурент; доля пересчитана.",
                  dossier_revision=2,as_of="2026-12-04",decision_ref="preliminary:2",decision="Использовать новую долю",
                  source_ref="market-event:2",retained_evidence=["clinical-trial:stable"])
        revised=self.operator("revise",edit)
        change=revised["history"][-1]["details"]
        self.assertEqual(change["previous"]["scope"]["source_ref"],"foreign-regulator:example")
        self.assertEqual(change["updated"]["scope"]["source_ref"],"market-event:2")
        self.assertEqual(change["updated"]["scope"]["as_of"],"2026-12-04")
        self.assertEqual(change["previous"]["scope"]["as_of"],"2026-12-03")
        self.assertEqual(change["retained_evidence"],["clinical-trial:stable"])
        self.assertEqual(revised["challenge"],self.r["challenge"])
        self.assertEqual(revised["due_at"],self.r["due_at"])
        self.error(412,self.review,"respond",self.response(1,"stale"))
        body=self.response(2,"fresh")
        first=self.review("respond",body)
        self.assertEqual(self.review("respond",body),first)
        self.assertEqual(first["revision"],3)
        response=first["latest_response"]
        self.assertEqual((response["reviewed_dossier_revision"],response["reviewed_request_revision"]),(2,2))
        self.assertEqual(response["reviewer"],"lawyer-17")
        self.assertEqual(response["role"],"legal")
        self.assertEqual(sum(r["action"]=="respond" for r in first["history"]),1)
        self.assertEqual(self.operator("accept",self.transition(3,"accept-1"))["status"],"accepted")

    def test_expired_revoked_rotate_and_wrong_actor(self):
        self.error(401,desk.reviewer_action,"get",{"id":self.r["id"]},"operator-token",self.db)
        self.error(404,self.operator,"respond",self.response())
        self.error(400,self.review,"respond",dict(self.response(),reviewer="other"))
        self.error(404,self.review,"accept",self.transition(1,"impersonation"))
        self.error(403,desk.issue_credential,self.db,self.r["id"],"attacker","legal",self.expiry,self.root/"nope")
        self.error(403,desk.issue_credential,self.db,self.r["id"],"lawyer-17","clinical",self.expiry,self.root/"nope")
        self.error(409,desk.issue_credential,self.db,self.r["id"],"lawyer-17","legal",self.expiry,self.out)
        self.assertEqual(self.out.read_text().strip(),self.token)
        signed=self.review("respond",self.response())
        self.assertEqual(signed["status"],"responded")
        with patch("expert_desk.utcnow",return_value=self.base+timedelta(days=8)):
            self.error(401,self.review,"respond",self.response())
            self.error(401,self.review,"list",{})
        cid=self.credential["credential_id"]
        revoked=desk.revoke_credential(self.db,cid)
        self.assertEqual(revoked,desk.revoke_credential(self.db,cid))
        self.error(401,self.review,"respond",self.response())
        self.error(401,self.review,"get",{"id":self.r["id"]})
        self.assertFalse((self.root/"nope").exists())

    def test_one_request_even_same_reviewer_same_asset_no_expansion(self):
        second=self.operator("create",dict(self.form,idempotency_key="new-2"))
        self.assertEqual([x["id"] for x in self.review("list",{})["items"]],[self.r["id"]])
        self.error(404,self.review,"get",{"id":second["id"]})
        self.error(404,self.review,"respond",dict(self.response(),id=second["id"]))
        self.error(400,self.review,"list",{"asset_id":"a"})
        out=self.root/"second"
        desk.issue_credential(self.db,second["id"],"lawyer-17","legal",self.expiry,out)
        self.error(404,desk.reviewer_action,"get",{"id":self.r["id"]},out.read_text().strip(),self.db)

    def test_all_states_history_compare_and_swap_and_overdue(self):
        self.error(409,self.operator,"accept",self.transition(1,"early"))
        self.review("respond",self.response())
        returned=self.operator("return",self.transition(2,"return-1"))
        self.assertEqual(returned["status"],"returned")
        self.assertEqual(returned["pending_with"],"reviewer")
        self.error(412,self.review,"respond",self.response(2,"stale-2"))
        revised=self.review("respond",dict(self.response(3,"fresh-2"),position="challenge"))
        self.assertEqual(revised["status"],"responded")
        with patch("expert_desk.utcnow",return_value=self.base+timedelta(days=3)):
            self.assertEqual(self.operator("get",{"id":self.r["id"]})["deadline_state"],"overdue")
        last=self.operator("withdraw",self.transition(4,"withdrawn"))
        self.assertEqual(last["status"],"withdrawn")
        self.assertIsNone(last["pending_with"])
        self.assertEqual(last["deadline_state"],"closed")
        self.error(409,self.operator,"accept",self.transition(5,"after-close"))
        self.assertEqual([x["revision"] for x in last["history"]],[1,2,3,4,5])
        with closing(sqlite3.connect(self.db)) as c, c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute("DELETE FROM expert_event")
            with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE expert_event SET actor_id='fake'")
        self.assertEqual(self.operator("get",{"id":self.r["id"]})["history"],last["history"])

    def test_credential_hash_no_plaintext_cli_no_stdout_token(self):
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode),0o600)
        digest=hashlib.sha256(self.token.encode()).hexdigest()
        with closing(sqlite3.connect(self.db)) as c, c:
            data=c.execute("SELECT * FROM expert_credential").fetchall()
            self.assertEqual(data[0][1],digest)
            self.assertNotIn(self.token,str(data))
        self.assertNotIn(self.token,self.db.read_bytes().decode(errors="ignore"))
        cli=Path(desk.__file__).with_name("expertctl.py")
        tokenfile=self.root/"cli.key"
        cmd=[sys.executable,str(cli),"--db",str(self.db),"issue","--request",self.r["id"],"--reviewer","lawyer-17",
             "--role","legal","--expires-at",self.expiry,"--out",str(tokenfile)]
        p=subprocess.run(cmd,capture_output=True,text=True,check=True)
        meta=json.loads(p.stdout)
        self.assertNotIn(tokenfile.read_text().strip(),p.stdout+p.stderr)
        denied=subprocess.run(cmd,capture_output=True,text=True)
        self.assertNotEqual(denied.returncode,0)
        subprocess.run([sys.executable,str(cli),"--db",str(self.db),"revoke","--credential-id",meta["credential_id"]],check=True,capture_output=True)
        self.error(401,desk.reviewer_action,"list",{},tokenfile.read_text().strip(),self.db)

    def test_concurrent_signs_and_wrong_idempotent_payload(self):
        def respond(key):
            try:return self.review("respond",self.response(1,key))["status"]
            except desk.DeskError as exc:return exc.status
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(respond,["concurrent-a","concurrent-b"]))
        self.assertCountEqual(outcomes,["responded",412])
        used="concurrent-a" if outcomes[0]=="responded" else "concurrent-b"
        self.error(409,self.review,"respond",dict(self.response(1,used),statement="changed"))
        latest=self.operator("get",{"id":self.r["id"]})
        self.assertEqual(len(latest["history"]),2)
        self.assertEqual(latest["revision"],2)

    def test_no_assignment_mutation_invalid_dates_and_nonexistent_asset(self):
        self.error(400,self.operator,"create",dict(self.form,idempotency_key="bad",assignee="operator"))
        self.error(400,self.operator,"create",dict(self.form,idempotency_key="bad",due_at="2029-01-01T12:00:00"))
        self.error(400,self.operator,"return",dict(self.transition(1,"change"),role="regulatory"))
        self.error(404,self.operator,"create",dict(self.form,idempotency_key="unknown",asset_id="unknown"))
        self.error(412,self.operator,"create",dict(self.form,idempotency_key="stale",dossier_revision=2))
        self.error(400,desk.issue_credential,self.db,self.r["id"],"lawyer-17","legal","2020-01-01T00:00:00Z",self.root/"expired")
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertEqual(c.execute("SELECT count(*) FROM expert_credential").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT count(*) FROM expert_request").fetchone()[0],1)


def real_reviewer_drill(pilot,cycle,report_path):
    """Isolated real HTTP+Chromium drill for a staged release. No retained identities."""
    import contextlib
    import socket
    import time
    import urllib.error
    import urllib.request
    from playwright.sync_api import sync_playwright
    report_path=report_path.resolve()
    if report_path.parent != cycle.resolve()/"ops" or report_path.suffix != ".json":
        raise ValueError("QA result must be a JSON report in the cycle ops directory")
    stage=cycle/"stage"
    port=18952
    base=f"http://127.0.0.1:{port}"
    public=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    result=dict(started_utc=desk.serial(desk.utcnow()),port=port,passed=False,
                scope="Disposable private copies of staging databases; two distinct fixture assignees and request-scoped keys; no production identity, service, or credential created.",
                code={n:hashlib.sha256((stage/n).read_bytes()).hexdigest() for n in
                      ("server.py","science_api.py","expert_desk.py","expertctl.py","static/reviewer.js")})
    def call(path,token=None,body=None):
        headers={"X-Radar-UI":"1","Origin":base}
        if token:headers["Authorization"]="Bearer "+token
        data=None
        if body is not None:
            data=json.dumps(body).encode()
            headers["Content-Type"]="application/json"
        request=urllib.request.Request(base+path,data=data,headers=headers)
        try:
            with public.open(request,timeout=10) as r:
                if not r.headers.get("content-type","").startswith("application/json"):return r.status,None
                return r.status,json.load(r)
        except urllib.error.HTTPError as e:
            code=e.code
            try:return code,json.load(e)
            except ValueError:return code,None
            finally:e.close()
    def ok(path,token,body=None):
        code,out=call(path,token,body)
        if code!=200:raise AssertionError(f"{path} expected 200, observed {code}")
        return out
    def backup_file(src,dst):
        dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with contextlib.closing(sqlite3.connect(src.resolve().as_uri()+"?mode=ro",uri=True)) as a,contextlib.closing(sqlite3.connect(dst)) as b:
            a.backup(b)
    def isolated_key(path,person,rid):
        cmd=[str(pilot/".venv/bin/python"),str(stage/"expertctl.py"),"--db",str(db),"issue","--request",rid,
             "--reviewer",person,"--role","legal","--expires-at",desk.serial(desk.utcnow()+timedelta(hours=1)),"--out",str(path)]
        process=subprocess.run(cmd,capture_output=True,check=True)
        value=path.read_text().strip()
        assert value.encode() not in process.stdout+process.stderr
        assert stat.S_IMODE(path.stat().st_mode)==0o600
        return value,json.loads(process.stdout)["credential_id"]
    start=time.monotonic()
    try:
        if socket.socket().connect_ex(("127.0.0.1",port))==0:raise ValueError("Reserved QA port already occupied")
        with tempfile.TemporaryDirectory(prefix="expert-http-qa-") as directory:
            tmp=Path(directory);db=tmp/"product/radar.sqlite3"
            backup_file(cycle/"stage-data/radar.sqlite3",db)
            backup_file(cycle/"stage-factory/releases.sqlite3",tmp/"factory/releases.sqlite3")
            with closing(sqlite3.connect(db)) as c, c:c.execute("UPDATE watch SET enabled=0")
            env=dict(os.environ,RADAR_DATA=str(db.parent),RADAR_FACTORY=str(tmp/"factory"),RADAR_PORT=str(port),
                     RADAR_AUTO_RUN="0",PYTHONDONTWRITEBYTECODE="1")
            cmd=[str(pilot/".venv/bin/python"),"-B","-m","uvicorn","server:app","--host","127.0.0.1","--port",str(port),"--no-access-log","--log-level","warning"]
            proc=subprocess.Popen(cmd,cwd=stage,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                for _ in range(150):
                    if proc.poll() is not None:raise RuntimeError("QA service exited during startup")
                    try:
                        if call("/review")[0]==200:break
                    except OSError:pass
                    time.sleep(.2)
                else:raise RuntimeError("QA service unavailable")
                op=(db.parent/"operator.token").read_text().strip()
                asset="capivasertib"
                dossier=ok("/api/dossier/"+asset,op)
                revision=dossier["revision"]
                form=dict(asset_id=asset,territory="RU",indication="учебное показание",as_of="2026-12-03",
                          source_ref="QA foreign regulator document",decision_ref="QA market version 1",dossier_revision=revision,
                          role="legal",question="QA проверить территориальную применимость",missing_evidence="Локальный источник прав отсутствует",
                          decision="Отложить до уточнения",challenge="Зарубежный документ не подтверждает права РФ",
                          due_at=desk.serial(desk.utcnow()+timedelta(days=2)),revisit_on="2027-01-03")
                operator=lambda action,body:ok("/api/science/expert/"+action,op,body)
                a=operator("create",dict(form,assignee="qa-reviewer-a",idempotency_key="QA-expert-new-a"))
                b=operator("create",dict(form,assignee="qa-reviewer-b",idempotency_key="QA-expert-new-b"))
                one,one_id=isolated_key(tmp/"one",a["assignee"],a["id"])
                two,_=isolated_key(tmp/"two",b["assignee"],b["id"])
                restricted={
                    "market":("/api/science/economy",{}),"dossier":("/api/dossier/"+asset,None),
                    "export":("/api/exports/demo/pdf",None),"run_status":("/api/science/run/status",{"id":"demo"}),
                    "operator_queue":("/api/science/expert/list",{}),"state":("/api/state",None)}
                result["reviewer_forbidden"]={k:call(url,one,body)[0] for k,(url,body) in restricted.items()}
                assert all(v==403 for v in result["reviewer_forbidden"].values())
                controls={"unassigned_request":call("/api/review/get",one,{"id":b["id"]})[0],
                          "operator_on_review":call("/api/review/get",op,{"id":a["id"]})[0],
                          "unauthenticated":call("/api/review/list",None,{})[0]}
                result["auth_controls"]=controls
                assert controls=={"unassigned_request":404,"operator_on_review":401,"unauthenticated":401}
                shell=next((Path.home()/".cache/ms-playwright").glob("chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(executable_path=str(shell),headless=True)
                    page=browser.new_page(viewport={"width":1000,"height":780})
                    page.set_default_timeout(12000)
                    errors=[];sent=[]
                    page.on("pageerror",lambda e: errors.append(type(e).__name__))
                    page.on("request",lambda req: sent.append(req.post_data_json) if req.url.endswith("/api/review/respond") and req.method=="POST" else None)
                    page.goto(base+"/review")
                    page.locator("input[name=credential]").fill(one)
                    page.locator("#review-auth button").click()
                    page.locator("#review-response").wait_for()
                    assert page.locator("#review-selection option").count()==1
                    assert page.locator("#review-selection option").get_attribute("value")==a["id"]
                    # Exercise the normal protected dossier edit; the second frozen request becomes stale too.
                    ok("/api/dossier/"+asset+"/edit",op,dict(version=revision,kind="decision",
                        data={"choice":"Наблюдать","note":"QA new competitor and share; retains original clinical evidence"},key="QA-new-market-version"))
                    newer=ok("/api/dossier/"+asset,op)["revision"]
                    assert newer>revision
                    page.locator("textarea[name=statement]").fill("QA ответ с ограничениями к локальному решению")
                    page.locator("textarea[name=refs]").fill("QA recorded document")
                    with page.expect_response(lambda r:r.url.endswith("/api/review/respond")) as stale:
                        page.locator("#review-response button").click()
                    assert stale.value.status==412
                    page.locator("#review-message").get_by_text("Версия или состояние",exact=False).wait_for()
                    assert page.locator("#review-response button").is_disabled()
                    other=dict(id=b["id"],expected_revision=b["revision"],idempotency_key="QA-stale-second",position="challenge",
                               statement="QA second stale review",evidence_refs=[])
                    result["stale_second_reviewer"]=call("/api/review/respond",two,other)[0]
                    assert result["stale_second_reviewer"]==412
                    reworked=operator("revise",dict(id=a["id"],expected_revision=a["revision"],idempotency_key="QA-revise",
                         reason="QA competitor changed the market assumption",dossier_revision=newer,decision_ref="QA market version 2",
                         decision="Пересчитать долю",source_ref="QA market change",retained_evidence=["QA stable clinical source"]))
                    page.locator("[data-review=refresh]").click()
                    page.locator("#review-message").get_by_text("Текущая версия загружена",exact=False).wait_for()
                    assert page.locator("textarea[name=statement]").input_value().startswith("QA")
                    with page.expect_response(lambda r:r.url.endswith("/api/review/respond")) as submitted:
                        page.locator("#review-response button").click()
                    assert submitted.value.status==200
                    page.locator("#review-message").get_by_text("Ответ передан",exact=False).wait_for()
                    reviewed=ok("/api/review/get",one,{"id":a["id"]})
                    repeated=ok("/api/review/respond",one,sent[-1])
                    assert reviewed["revision"]==repeated["revision"]
                    assert sum(row["action"]=="respond" for row in reviewed["history"])==1
                    accepted=operator("accept",dict(id=a["id"],expected_revision=reviewed["revision"],idempotency_key="QA-accepted",
                                                    reason="Учтено условное заключение эксперта"))
                    assert accepted["status"]=="accepted"
                    assert accepted["due_at"]==a["due_at"] and accepted["challenge"]==a["challenge"]
                    assert accepted["latest_response"]["reviewer"]=="qa-reviewer-a"
                    assert reworked["history"][-1]["details"]["retained_evidence"]==["QA stable clinical source"]
                    assert not errors
                    page.locator("#end-session").click()
                    assert page.locator("input[name=credential]").input_value()==""
                    assert page.evaluate("localStorage.length + sessionStorage.length")==0
                    result["browser"]=dict(backend=browser.version,restriction_page=True,assigned_requests=1,
                        stale_http=stale.value.status,submit_disabled_until_refresh=True,preserved_draft=True,
                        fresh_response=submitted.value.status,response_events=1,idempotent_retry=True,
                        final_status="accepted",challenge_and_deadline_preserved=True,evidence_reference_retained=True,
                        logout_left_empty_browser_storage=True,page_errors=len(errors))
                    browser.close()
                revoke=[str(pilot/".venv/bin/python"),str(stage/"expertctl.py"),"--db",str(db),"revoke","--credential-id",one_id]
                subprocess.run(revoke,capture_output=True,check=True)
                result["revoked_http"]=call("/api/review/list",one,{})[0]
                assert result["revoked_http"]==401
            finally:
                proc.terminate();proc.wait(timeout=12)
        result["passed"]=True
    except Exception as exc:
        # Never serialize browser API diagnostics: a Playwright call log can contain the filled credential.
        result["error"]=type(exc).__name__+": "+(str(exc)[:240] if isinstance(exc,(ValueError,RuntimeError,AssertionError)) else "see failing line")
        import traceback
        result["failure_line"]=traceback.extract_tb(exc.__traceback__)[-1].lineno
        result["probe_line"]=next((f.lineno for f in reversed(traceback.extract_tb(exc.__traceback__)) if f.filename==__file__),None)
    result["elapsed_s"]=round(time.monotonic()-start,3)
    result["finished_utc"]=desk.serial(desk.utcnow())
    report_path.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps({k:result[k] for k in ("passed","elapsed_s","error","probe_line") if k in result}))
    return result["passed"]


if __name__=="__main__":
    if len(sys.argv)==5 and sys.argv[1]=="--real-qa":
        sys.exit(0 if real_reviewer_drill(Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4])) else 1)
    unittest.main()
