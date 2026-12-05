"""Independent national registry coverage with immutable source receipts.

CTIS metadata is kept in its native identity space. EU authorisation decisions,
updates and CT.gov postings are not interchangeable. No clinical effect is
inferred from a trial title, a results flag or an unverified cross-registry link.
"""
from pathlib import Path
from datetime import datetime
import csv,json,re,hashlib
from collections import Counter
import query_indications as qi
from universal_scope import REGISTRIES,digest
from universal_index import labels_for
from universal_warehouse import ROOT,receipt,sha_file

URLS={
 "ctis":"https://euclinicaltrials.eu/ctis-public/search?lang=en",
 "jrct":"https://jrct.niph.go.jp/","cde":"https://www.chinadrugtrials.org.cn/",
 "grls":"https://grls.rosminzdrav.ru/","canada":"https://clinical-trials-search.canada.ca/en/search",
 "isrctn":"https://www.isrctn.com/","cris":"https://cris.nih.go.kr/","anzctr":"https://www.anzctr.org.au/",
 "ctri":"https://ctri.nic.in/","rebec":"https://ensaiosclinicos.gov.br/","drks":"https://drks.de/"
}
BLOCK={
 "jrct":"Public registry access returned HTTP 503/403; no validated commercial-use bulk export.",
 "cde":"Public search did not return verifiable bulk records. No validated local clinical export.",
 "canada":"No validated public protocol API snapshot.",
 "grls":"Drug and price exports captured separately; Russian clinical-permission registry bulk history not captured.",
}
def ctis_receipt():
 p=ROOT/"ctis"/"receipt-partitioned.json"
 if p.exists():
  r=json.loads(p.read_text())
  if r.get("status")=="captured" and r["rows"]==r["unique"]==r["expected_rows"]:return r
 return receipt("ctis")

def ctis_rows():
 r=ctis_receipt()
 if r.get("status") not in ("captured","partial") or not r.get("rows"):raise ValueError("CTIS trial metadata not captured")
 files=r.get("partitions") or [r]
 seen=set()
 for f in files:
  p=ROOT/"ctis"/f["filename"]
  if p.stat().st_size!=f["bytes"] or sha_file(p)!=f["sha256"]:raise ValueError("CTIS integrity mismatch")
  with p.open(encoding="utf-8-sig",newline="") as src:
   for row in csv.DictReader(src):
    id=row["Trial number"]
    if not re.fullmatch(r"\d{4}-\d{6}-\d{2}-\d{2}",id) or id in seen:raise ValueError("CTIS native identity mismatch")
    seen.add(id)
    yield row,f["sha256"]
 if len(seen)!=r["rows"]:raise ValueError("CTIS row accounting mismatch")

def parse_date(s):
 if not s:return None
 try:return datetime.strptime(s.strip(),"%d/%m/%Y").date().isoformat()
 except ValueError:return None

def national(plan):
 coverage=[];records=[];events=[]
 for cc in plan["registries"]:
  if cc=="US":continue
  name=REGISTRIES[cc];url=URLS.get(name,"")
  if cc in ("JP","CN"):
   from universal_native import select
   for src in (("jrct","umin") if cc=="JP" else ("cde","chictr")):
    try:v=select(src,plan)
    except (ValueError,OSError,KeyError) as e:
     coverage.append({"source":src,"event":"national_clinical_records","status":"invalid_snapshot","found":None,"processed":None,"unique":None,"remaining":None,"source_url":url,"reasons":[type(e).__name__+": "+str(e)[:200]]});continue
    coverage+=v["coverage"];records+=v["records"];events+=v["events"]
   continue
  if name=="canada" and receipt("ca_protocol").get("status")=="captured" and receipt("ca_drugproduct").get("status")=="captured":
   from universal_canada import select
   ca=select(plan);coverage+=ca["coverage"];records+=ca["records"];events+=ca["events"];continue
  if name!="ctis":
   coverage.append({"source":name,"event":"national_clinical_records","status":"unavailable","found":None,
       "processed":None,"unique":None,"remaining":None,"source_url":url,
       "reasons":[BLOCK.get(name,"No authorised, validated local clinical export. Coverage is unknown, not zero.")]})
   continue
  r=ctis_receipt()
  if not r.get("rows"):
   coverage.append({"source":"ctis","event":"national_metadata","status":"unavailable","found":None,"processed":None,"unique":None,"remaining":None,"source_url":url,"reasons":["No validated trial data."]});continue
  labels=labels_for(plan.get("products",[]),plan["as_of"])
  advanced=bool(plan.get("mechanisms") or plan.get("classes") or plan.get("targets") or plan.get("specific_modalities") or plan.get("phases") or plan.get("identifiers") or plan.get("sites"))
  before=0;later=0;scope_unknown=0;rows_examined=0
  # The source supplies last updated and decision date; no first-posted/result-posted timestamps.
  accepted_fields={"updated":"Last updated"}
  if set(plan["events"])=={"first_posted","updated","results_posted"}:
   accepted_fields["decision"]="Decision date"
  for row,raw_sha in ctis_rows():
   rows_examined+=1
   last=parse_date(row["Last updated"])
   if not last or last>plan["as_of"]:later+=1;continue
   if plan["condition"] and not qi.record_basis(plan["condition"],[row["Medical conditions"]],row["Title of the trial"]):continue
   # Only explicit product name(s); no inferred effect, synonym chain or class.
   product_names=[x.strip() for x in row["Product"].split(",") if x.strip() and x.strip()!="N/A"]
   if labels and not any(qi.norm(p) in vals for p in product_names for vals in labels.values()):continue
   ed=[]
   for event,col in accepted_fields.items():
    if event=="updated" and "updated" not in plan["events"]:continue
    day=parse_date(row[col])
    if day and plan["start"]<=day<=plan["end"]:ed.append((event,day,col))
   if not ed:continue
   before+=1
   id=row["Trial number"]
   # Advanced constraints are not all observable in the national metadata.
   status="scope_unverified" if advanced else "metadata_match"
   if advanced:scope_unknown+=1
   ref={"id":id,"source":"ctis","url":url,"source_sha256":raw_sha,"row_sha256":digest(row),"scope_status":status}
   records.append(dict(ref,title=row["Title of the trial"],conditions=row["Medical conditions"],products=product_names,
      phase=row["Trial phase"],status=row["Overall trial status"],locations=row["Location(s) and recruitment status"],
      sponsor=row["Sponsor/Co-Sponsors"],updated=last,results_flag=row["Trial results"],events=[{"type":e,"date":day,"field":col} for e,day,col in ed]))
   for event,day,col in ed:events.append(dict(ref,type=event,date=day,date_field=col))
  reasons=["Только метаданные CTIS, не численные результаты. Дата решения ЕС не равна первичной публикации CT.gov.",
       "Экспорты не являются архивом версий. Не выполняется объединение EU trial number с NCT без прямого доказательства.",
       "Отдельные национальные записи не суммируются с CT.gov как уникальные препараты."]
  if r["status"]!="captured":reasons.append("Официальная выгрузка неполная: получено "+str(r["rows"])+" из "+str(r.get("expected_rows","?"))+".")
  if later:reasons.append(f"{later} строк пропущено из-за даты версии после среза либо неизвестной даты.")
  if scope_unknown:reasons.append(f"{scope_unknown} записей только контекст: дополнительные условия не подтверждены.")
  status="complete_metadata_selection" if r["status"]=="captured" and not later and not advanced and plan["as_of"]>=r["captured_at"][:10] else "partial_metadata_selection"
  for event in accepted_fields:
   if event=="updated" and "updated" not in plan["events"]:continue
   n=sum(e["type"]==event and e["source"]=="ctis" for e in events)
   coverage.append({"source":"ctis","event":event,"status":status,"found":n,"processed":n,"unique":n,"remaining":None,
       "source_url":url,"snapshot_rows":r["rows"],"examined":rows_examined,"reasons":reasons})
  for event in ("first_posted","results_posted"):
   if event in plan["events"]:
    coverage.append({"source":"ctis","event":event,"status":"unavailable_date_field","found":None,"processed":None,"unique":None,"remaining":None,
      "source_url":url,"reasons":["CSV does not contain an equivalent dated posting event."]})
 return {"coverage":coverage,"records":records,"events":events,"limits":["Independent national metadata lane; no cross-registry clinical-effect attribution."]}

def sources():
 from universal_warehouse import catalogue_status
 items=catalogue_status()
 items.append(ctis_receipt())
 from universal_native import status as native_status
 for src in ("jrct","umin","cde","chictr"):
  items.append(native_status(src))
 items.extend(receipt(x) for x in ("grls_drugs","grls_prices"))
 if receipt("ca_protocol").get("status")=="captured":
  r=receipt("ca_protocol");items=[x for x in items if x["source"]!="canada"];items.append(dict(r,source="canada",scope="Health Canada legacy public protocol API snapshot; no posting/result history"))
 captured={x["source"] for x in items}
 for name,url in URLS.items():
  if name not in captured:items.append({"source":name,"status":"unavailable","url":url,"reason":BLOCK.get(name,"No qualified local export.")})
 return items
