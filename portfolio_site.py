"""Isolated Expert Demo UI; the parent server's host/auth/CSRF guard applies."""
import asyncio, csv, io, json, os, re, secrets, threading, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from starlette.responses import FileResponse, JSONResponse, Response
from store import DATA, BASE
from retrieval_coverage.transport import atomic_json
from portfolio_scope import parse
from portfolio_engine import run, validate
from portfolio_market import scenario
from portfolio_registry import read_json

ROOT=Path(DATA)
ARCHIVE=ROOT.parent/"archive"
EXAMPLES={"demo-us":"США · полный клинический скрининг","demo-three":"США + Япония + Китай · проверка покрытия","demo-cell":"Клеточные продукты · США"}
POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix="portfolio")
LOCK=threading.Lock()
ACTIVE=set()
def getpath(ident):
    if not isinstance(ident,str) or not re.fullmatch(r"(?:demo-us|demo-three|demo-cell|live-[a-f0-9]{20})",ident):
        raise ValueError("Недопустимый идентификатор исследования")
    return ROOT/ident
def read_report(ident):
    p=getpath(ident)/"report.json"
    if not p.is_file():raise KeyError("Отчет не готов")
    return read_json(p)
def cardrow(g):
    return {k:g[k] for k in ("id","name","kind","identity_status","canonical_id","phases","segments","signals","stopped_all")}|{
      "targets":sorted({v["target"] for v in g.get("targets",[])}),
      "recommendation":g["market"]["recommendation"],
      "guideline_mentions":g["market"]["guideline_mentions"],
      "modality_bases":g.get("modality_bases",[]),
      "enrichment_status":g.get("enrichment",{}).get("papers",{}).get("status","not_run"),
      "archived_context_count":len(g.get("archived_context",[])),
      "fda_matches":g.get("fda_context",{}).get("count"),"readiness":g.get("market",{}).get("readiness",[])}
def reportview(r):
    rows=[cardrow(g) for g in r["cards"]]
    shortlist=set(r["shortlist"])
    bykind={}
    for row in rows:
        bykind[row["kind"]]=bykind.get(row["kind"],0)+1
    contrasts=[]
    for g in r["cards"]:
        if g["id"] not in shortlist:continue
        for c in g["clinical"]:
            for a in c["effects"]:
                contrasts.append(dict(a,nct=c["nct"],candidate=g["name"],candidate_id=g["id"]))
    out={k:r[k] for k in ("scope","summary","shortlist","source_coverage","status","limits","market_context","created_at","execution","validation")}
    out.update(rows=rows,contrasts=contrasts,bykind=bykind,fda_context=r.get("fda_context"),national_export_count=len(r.get("national_export_records",[])),
      clinical_issues_count=len(r.get("clinical_issues",[])))
    return out
def job(ident,scope):
    root=getpath(ident)
    try:
        atomic_json(root/"job.json",{"status":"running","message":"Получение источников, нормализация и клинический анализ"})
        manifest_path=ROOT/"national_manifest.json"
        manifest=read_json(manifest_path) if manifest_path.is_file() else None
        r=run(scope,root,archive=ARCHIVE,national_manifest=manifest,enrich_network=True)
        atomic_json(root/"job.json",{"status":"complete","report_status":r["status"],"message":"Отчет готов. Ограничения источников отражены в покрытии."})
    except Exception as e:
        atomic_json(root/"job.json",{"status":"failed","message":f"Исследование остановлено: {type(e).__name__}. Исходные данные сохранены."})
    finally:
        with LOCK: ACTIVE.discard(ident)
async def page(req):
    return FileResponse(BASE/"static"/"portfolio.html")
async def asset(req):
    f=req.path_params["filename"]
    if f not in ("portfolio.css","portfolio.js"):return Response(status_code=404)
    return FileResponse(BASE/"static"/f)
def dispatch(op,b):
    if op=="examples":
        examples=[{"id":k,"label":label,"scope":read_report(k)["scope"],"status":read_report(k)["status"]} for k,label in EXAMPLES.items() if (getpath(k)/"report.json").is_file()]
        for path in sorted(ROOT.glob("live-*/report.json"),key=lambda p:p.stat().st_mtime,reverse=True)[:5]:
            if not re.fullmatch(r"live-[a-f0-9]{20}",path.parent.name):continue
            r=read_json(path)
            if r.get("screening_version")!="1.1":continue
            examples.append({"id":path.parent.name,"label":"Живой запуск · "+r["scope"]["end"]+" · "+"/".join(r["scope"]["registries"]),"scope":r["scope"],"status":r["status"]})
        return examples
    if op=="parse":return parse(b.get("question"))
    if op=="view":return reportview(read_report(b.get("id")))
    if op=="card":
        r=read_report(b.get("id")); key=b.get("card")
        return next((g for g in r["cards"] if g["id"]==key),None) or (_ for _ in ()).throw(KeyError("Досье не найдено"))
    if op=="ledger":
        r=read_report(b.get("id")); kind=b.get("kind")
        if kind not in ("occurrences","excluded_protocols","raw_events"):raise ValueError("Недопустимый журнал")
        rows=r.get(kind,[]);offset=int(b.get("offset",0))
        if offset<0:raise ValueError("Недопустимое смещение")
        return {"rows":rows[offset:offset+100],"total":len(rows),"offset":offset}
    if op=="submit":
        scope=parse(b.get("question"))
        with LOCK:
            if ACTIVE:raise ValueError("Уже выполняется живое исследование; используйте сохраненные отчеты.")
            ident="live-"+secrets.token_hex(10);root=getpath(ident);root.mkdir(mode=0o700,parents=False)
            atomic_json(root/"job.json",{"status":"queued","message":"В очереди"})
            ACTIVE.add(ident);POOL.submit(job,ident,scope)
        return {"id":ident}
    if op=="status":
        ident=b.get("id"); root=getpath(ident)
        if not (root/"job.json").is_file():raise KeyError("Запуск не найден")
        v=read_json(root/"job.json")
        with LOCK:
            if ident not in ACTIVE and v["status"] in ("queued","running"):
                v={"status":"interrupted","message":"Запуск прерван перезапуском сервиса. Снимки не удалены."}
        return v
    if op=="scenario":
        return scenario(*(b.get(k) for k in ("eligible","access","share","net_course_price")))
    if op=="export":
        r=read_report(b.get("id"))
        if b.get("format")=="json":
            # Never include imported restricted raw records in a browser export.
            r=dict(r);r.pop("national_export_records",None)
            return Response(json.dumps(r,ensure_ascii=False,allow_nan=False),media_type="application/json",
               headers={"Content-Disposition":"attachment; filename=portfolio-evidence.json"})
        if b.get("format")=="csv":
            out=io.StringIO(); w=csv.writer(out)
            w.writerow(["Название (гипотеза)","Модальность","Статус идентичности","Протоколы","Новые исследования","Результаты","CI схем","Сегмент","Мишени","Рекомендация"])
            def safe(v):
                s=str(v)
                return "'"+s if s[:1] in ("=","+","-","@","\t","\r") else s
            for g in r["cards"]:
                x=cardrow(g);s=x["signals"]
                w.writerow([safe(v) for v in (x["name"],x["kind"],x["identity_status"],s["trials"],s["first_posted"],s["results_posted"],s["regimen_ci"],"; ".join(x["segments"]),"; ".join(x["targets"]),x["recommendation"])])
            return Response("\ufeff"+out.getvalue(),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=portfolio-matrix.csv"})
        raise ValueError("Формат экспорта не поддерживается")
    raise KeyError("Маршрут не найден")
async def api(req):
    try:
        raw=await req.body()
        if len(raw)>10000:raise ValueError("Запрос слишком велик")
        b=json.loads(raw)
        if not isinstance(b,dict):raise ValueError("Ожидается объект JSON")
        v=await asyncio.to_thread(dispatch,req.path_params["op"],b)
        return v if isinstance(v,Response) else JSONResponse(v)
    except KeyError as e:return JSONResponse({"error":str(e)},status_code=404)
    except (ValueError,TypeError) as e:return JSONResponse({"error":str(e)[:800]},status_code=400)
