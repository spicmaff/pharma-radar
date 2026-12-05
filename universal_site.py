"""Universal Research UI and bounded authenticated API, isolated from old routes."""
import asyncio,csv,io,json,os,re,secrets,threading,traceback,shutil
from functools import lru_cache
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from starlette.responses import FileResponse,JSONResponse,Response
from store import DATA,BASE
from retrieval_coverage.transport import atomic_json
from universal_scope import compile_plan,validate_plan,digest
from universal_engine import run,VERSION
from universal_national import sources
from universal_index import index_status
from universal_warehouse import ROOT as WAREHOUSE,RESERVE,stamp
from universal_molecular import calculate as molecule
import universal_economics as econ
import decision_policy_v2 as policy

POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix="universal")
LOCK=threading.Lock()
ACTIVE=set()
EXAMPLES={"ur-demo-prostate-v3":"Рак предстательной железы · полный обзор V3","ur-demo-select-v3":"SELECT · восполнение и интервальная оценка V3","ur-demo-olaparib-v3":"Олапариб · точный протокол и физический расход","ur-demo-prostate":"Рак предстательной железы · 4 реестра","ur-demo-bladder":"Рак мочевого пузыря · клеточная терапия","ur-demo-select":"SELECT · NCT03574597","ur-demo-diabetes":"Диабет 2 типа · портфель исследований","ur-demo-prostate-ru":"Рак предстательной железы · ГРЛС и Канада","ur-demo-select-primary":"SELECT · первичная публикация и расчеты","ur-demo-select-v2":"SELECT · расширенная проверка 12 критериев","ur-demo-prostate-v2":"Рак предстательной железы · обновленная нормализация","ur-demo-select-replay":"SELECT · повторный расчет из локальных источников","ur-demo-select-ru":"SELECT · расчеты и ГРЛС","ur-demo-activity":"Диабет 2 типа · активность 24 месяцев","ur-demo-asia":"Рак предстательной железы · Азия / США / ЕС","ur-demo-asia-only":"Китай и Япония · связанные исследования"}
def path(id):
 if not isinstance(id,str) or not re.fullmatch(r"ur-(?:demo-(?:prostate|bladder|select|diabetes|prostate-ru|select-ru|select-primary|select-replay|select-v2|prostate-v2|select-v3|prostate-v3|olaparib-v3|activity|asia|asia-only)|[a-f0-9]{20})",id):raise ValueError("Недопустимый ID")
 return Path(DATA)/id
@lru_cache(maxsize=2)
def _load(p,mtime,size):
 if size>512*1024**2:raise ValueError("Отчет превышает лимит UI")
 r=json.loads(Path(p).read_text())
 if r.get("schema")!=VERSION or not r.get("validation",{}).get("valid"):raise ValueError("Отчет не прошел проверку")
 return r
def report(id):
 p=path(id)/"report.json"
 if not p.is_file():raise KeyError("Отчет еще не готов")
 s=p.stat()
 return _load(str(p),s.st_mtime_ns,s.st_size)
def getcard(r,cid):
 if not isinstance(cid,str) or len(cid)>120:raise ValueError("Недопустимый ID досье")
 return next((g for g in r["cards"] if g["id"]==cid),None) or (_ for _ in ()).throw(KeyError("Досье не найдено"))
def row(g):
 return {"id":g["id"],"name":g["name"],"kind":g["kind"],"identity_status":g["identity_status"],"canonical_id":g["canonical_id"],
    "phases":g["phases"],"targets":sorted(set(t["target"] for t in g["targets"])),"signals":g["signals"],
    "coverage":g["metrics_v1"]["evidence_coverage"],"score":None,
    "status":g["market"]["decision_status"],"action":g["market"]["recommendation"],
    "calc_count":len(g["recovery"]["calculations"]),"deep":"enrichment" in g,"stopped":g["stopped_all"]}
def view(r):
 return {k:r.get(k) for k in ("schema","status","scope","summary","selection","source_coverage","shortlist","limits","market_context","execution","validation","neural_recovery","created_at","activity_forecast","gap_cycle")}|{
    "rows":[row(g) for g in r["cards"]],"national_count":len(r["national"]["records"]),
    "protocol_count":len(r["protocols"]),"raw_event_count":len(r["raw_events"]),
    "clinical_issue_count":len(r["clinical_issues"]),"source_index":index_status(),"asia_context":{k:v for k,v in r.get("asia_context",{}).items() if k!="records"}}
def page_rows(rows,b):
 offset=b.get("offset",0);limit=b.get("limit",50)
 if type(offset)is not int or type(limit)is not int or offset<0 or not 1<=limit<=100:raise ValueError("Некорректная пагинация")
 return {"rows":rows[offset:offset+limit],"total":len(rows),"offset":offset,"limit":limit}
def examples():
 out=[]
 for p in Path(DATA).glob("ur-*/report.json"):
  try:
   id=p.parent.name;path(id);st=p.stat();cache=p.parent/"catalogue.json";cached={}
   if cache.is_file():
    try:cached=json.loads(cache.read_text())
    except (OSError,ValueError):pass
   if cached.get("report_mtime_ns")==st.st_mtime_ns and cached.get("report_bytes")==st.st_size and cached.get("entry",{}).get("id")==id:
    entry=cached["entry"]
   else:
    r=report(id)
    entry={"id":id,"created_at":r["created_at"],"condition":r["scope"]["condition"],
      "question":r["plan"]["question"][:110],"summary":{k:r["summary"].get(k) for k in ("raw_protocols","candidate_label_groups","national_metadata_records")}}
    atomic_json(cache,{"report_mtime_ns":st.st_mtime_ns,"report_bytes":st.st_size,"entry":entry})
   entry=dict(entry,label=EXAMPLES.get(id,entry.get("question","Исследование")))
   out.append(entry)
  except (ValueError,OSError,KeyError,json.JSONDecodeError):continue
 return sorted(out,key=lambda r:(r["id"] not in EXAMPLES,list(EXAMPLES).index(r["id"]) if r["id"] in EXAMPLES else 99,r["id"]))[:50]
def worker(id,plan,network,neural,frozen_selection=None,offset=0):
 root=path(id)
 try:
  run(plan,root,network=network,neural=neural,frozen_selection=frozen_selection,offset=offset)
 except Exception as e:
  (root/"failure.log").write_text(traceback.format_exc(),encoding="utf-8")
  atomic_json(root/"progress.json",{"status":"failed","stage":"error","detail":str(e)[:500],"time":stamp()})
 finally:
  with LOCK:ACTIVE.discard(id)
def subject(b):
 if b.get("id") and b.get("card"):
  r=report(b["id"]);g=getcard(r,b["card"])
  default=r["scope"]["condition"]
  co=b.get("condition") or default
  if not co:raise ValueError("Укажите конкретную когорту / показание")
  return {"id":g["id"],"name":g["name"],"condition":str(co)[:500],"kind":g["kind"],"as_of":r["scope"]["as_of"]}
 name=b.get("name");co=b.get("condition");kind=b.get("kind","molecule")
 if not isinstance(name,str) or not name.strip() or len(name)>200 or not isinstance(co,str) or not co.strip() or len(co)>500 or kind not in ("molecule","cell","antibody","adc","unknown"):
  raise ValueError("Задайте объект, показание и тип")
 return {"id":"operator-scenario","name":name,"condition":co,"kind":kind,"as_of":stamp()[:10]}
def safe_cell(v):
 s="" if v is None else str(v)
 return "'"+s if s.startswith(("=","+","-","@","\t","\r")) else s
def dispatch(op,b):
 if op=="examples":return examples()
 if op=="warehouse":
  rows=sources()
  from universal_asia_links import status as asia_status
  from universal_regulatory_context import source_summary
  regulatory=source_summary()
  rows=[dict(x,rows=regulatory[x["source"]]) if x["source"] in ("pmda","pmda_drugs") and x["source"] in regulatory else x for x in rows]
  # No local file names, task URLs or credentials are required by the browser.
  return {"clinical_index":index_status(),"asia_links":asia_status(),"regulatory_catalogues":regulatory,"sources":[{k:x[k] for k in ("source","status","rows","expected_rows","unique","members","bytes","captured_at","sha256","url","terms","reason","error","scope") if k in x} for x in rows],
   "rx_brand_index":json.loads((WAREHOUSE/"rxnorm-brands.json").read_text()) if (WAREHOUSE/"rxnorm-brands.json").exists() else {},
   "identity":json.loads((WAREHOUSE/"identity.json").read_text()) if (WAREHOUSE/"identity.json").exists() else {},
   "grls_index":json.loads((WAREHOUSE/"grls-index.json").read_text()) if (WAREHOUSE/"grls-index.json").exists() else {},
   "structure_index":json.loads((WAREHOUSE/"structure-index.json").read_text()) if (WAREHOUSE/"structure-index.json").exists() else {},
   "disk_free_bytes":shutil.disk_usage(WAREHOUSE).free,"reserve_bytes":RESERVE}
 if op=="parse":return compile_plan(b.get("question"),use_model=b.get("use_model") is True)
 if op=="submit":
  plan=compile_plan(b.get("question"),use_model=False)
  validate_plan(plan)
  if b.get("plan_sha256")!=plan["plan_sha256"]:raise ValueError("План изменился. Проверьте его повторно перед запуском.")
  with LOCK:
   if ACTIVE:raise ValueError("Уже выполняется исследование. Откройте готовое досье или дождитесь завершения.")
   if shutil.disk_usage(DATA).free<RESERVE:raise ValueError("Недостаточно места для безопасного исследования")
   id="ur-"+secrets.token_hex(10);root=path(id);root.mkdir(mode=0o700)
   atomic_json(root/"plan.json",plan)
   atomic_json(root/"progress.json",{"status":"queued","stage":"queued","detail":"Исследование принято"})
   ACTIVE.add(id);POOL.submit(worker,id,plan,b.get("network") is not False,b.get("neural") is not False)
  return {"id":id}
 if op=="continue_selection":
  parent=b.get("id");r=report(parent);p=r["plan"];f=path(parent)/"retrieval"/"selection.json"
  from universal_index import selection_receipt
  selected=selection_receipt(p,f)
  offset=r["selection"].get("next_offset")
  if offset is None:
   offset=r["selection"].get("offset",0)+r["selection"]["projected"]
  if offset>=len(selected["all_selected"]):raise ValueError("Все части выборки обработаны до конца")
  with LOCK:
   if ACTIVE:raise ValueError("Другое исследование уже выполняется")
   if shutil.disk_usage(DATA).free<RESERVE:raise ValueError("Недостаточно места")
   id="ur-"+secrets.token_hex(10);root=path(id);root.mkdir(mode=0o700)
   atomic_json(root/"plan.json",p);atomic_json(root/"progress.json",{"status":"queued","stage":"queued","detail":"Следующая часть сохраненной выборки"})
   ACTIVE.add(id);POOL.submit(worker,id,p,b.get("network") is not False,b.get("neural") is not False,f,offset)
  return {"id":id}
 if op=="interval_strategy":
  r=report(b.get("id"));g=getcard(r,b.get("card"))
  if b.get("accepted_assumptions") is not True:raise ValueError("Подтвердите условные интервалы предпочтений")
  from universal_review import calibrated
  return calibrated(g,b.get("bounds",{}),b.get("curves",{}))
 if op=="status":
  p=path(b.get("id"))/"progress.json"
  if not p.is_file():raise KeyError("Исследование не найдено")
  x=json.loads(p.read_text())
  if x["status"] in ("running","queued") and b["id"] not in ACTIVE and b["id"] not in EXAMPLES:
   return dict(x,status="interrupted",detail="Процесс больше не активен; промежуточные артефакты сохранены.")
  return x
 if op=="view":return view(report(b.get("id")))
 if op=="card":return getcard(report(b.get("id")),b.get("card"))
 if op=="ledger":
  r=report(b.get("id"));k=b.get("kind")
  if k=="national":return page_rows(r["national"]["records"],b)
  if k=="selection":
   from universal_index import selection_receipt
   x=selection_receipt(r["plan"],path(b.get("id"))/"retrieval"/"selection.json");projected=set(x["projected_ids"])
   return page_rows([{"id":n,"url":"https://clinicaltrials.gov/study/"+n,"status":"projected_in_this_report" if n in projected else "selected_not_projected_in_this_report","source_sha256":v["sha"]} for n,v in sorted(x["all_selected"].items())],b)
  if k=="asia":return page_rows(r.get("asia_context",{}).get("records",[]),b)
  if k not in ("protocols","excluded_protocols","occurrences","raw_events","clinical_issues"):raise ValueError("Неизвестный журнал")
  return page_rows(r[k],b)
 if op=="molecular":
  request=b.get("request")
  if isinstance(request,dict) and request.get("op")=="lookup_structure":
   from universal_structure_index import lookup
   out=lookup(request.get("value"))
   if out["records"]:
    calc=molecule({"op":"describe","smiles":out["records"][0]["smiles"]});out["calculation"]=calc
   return out
  return molecule(request)
 if op=="economics_schema":return econ.schema()
 if op=="economics":
  if b.get("accepted_premises") is not True:raise ValueError("Подтвердите условия расчетного сценария")
  return econ.calculate(subject(b),b.get("values",{}),b.get("route"),b.get("start_month"))
 if op=="strategy":
  r=report(b.get("id"));g=getcard(r,b.get("card"))
  if b.get("accepted_assumptions") is not True:raise ValueError("Подтвердите условные баллы")
  vals=b.get("metrics")
  if not isinstance(vals,dict) or set(vals)!=set(policy.KEYS):raise ValueError("Нужны все 12 ключей (null для неизвестных)")
  out=policy.evaluate(vals,g["metrics_v1"]["strategic_policy"]["context"])
  return {"status":"operator_assumption_only","candidate":g["name"],"result":out,"approval":False}
 if op=="export":
  id=b.get("id");r=report(id)
  if b.get("format")=="json":return FileResponse(path(id)/"report.json",media_type="application/json",filename=id+".json")
  if b.get("format")=="csv":
   f=io.StringIO();w=csv.writer(f)
   w.writerow(["candidate","canonical_id","kind","protocols","first_posted","results_posted","candidate_ci","scientific_calculations","observed_criteria","derived_criteria","context_criteria","unknown_criteria","strategy_score","recommendation"])
   for g in r["cards"]:
    s=g["signals"];c=g["metrics_v1"]["evidence_coverage"]
    w.writerow([safe_cell(v) for v in [g["name"],g["canonical_id"],g["kind"],s["trials"],s["first_posted"],s["results_posted"],s["candidate_ci"],len(g["recovery"]["calculations"]),c.get("observed",0),c.get("derived",0),c.get("context",0),c.get("unknown",0),"",g["market"]["recommendation"]]])
   return Response("\ufeff"+f.getvalue(),media_type="text/csv",headers={"Content-Disposition":"attachment; filename="+id+".csv"})
  raise ValueError("Формат экспорта")
 raise KeyError("Неизвестный маршрут")
async def page(req):return FileResponse(BASE/"static"/"universal.html")
async def asset(req):
 f=req.path_params["filename"]
 if f not in ("universal.css","universal.js"):return Response(status_code=404)
 return FileResponse(BASE/"static"/f)
async def api(req):
 try:
  raw=await req.body()
  if len(raw)>60000:raise ValueError("Слишком большой запрос")
  b=json.loads(raw or b"{}")
  if not isinstance(b,dict):raise ValueError("JSON object required")
  result=await asyncio.to_thread(dispatch,req.path_params["op"],b)
  return result if isinstance(result,Response) else JSONResponse(result)
 except KeyError as e:return JSONResponse({"error":str(e)},404)
 except (ValueError,TypeError,json.JSONDecodeError) as e:return JSONResponse({"error":str(e)[:800]},400)
