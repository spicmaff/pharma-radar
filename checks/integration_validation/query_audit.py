"""Run disclosed semantic regression cases against the ordinary compiler API.

This measures interpretation and fail-closed handling; it does not measure
medical efficacy, worldwide retrieval recall, or blinded clinical validity.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import argparse
import importlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SCHEMA = "integration-query-audit/1.2"
FIELDS = ("conditions", "products", "mechanisms", "classes", "targets", "modalities",
          "countries", "market_countries", "phases")
KINDS = {"disease","mechanism","pharmacological_class","product","target","modality","trial"}
STATUSES = {"admitted","needs_clarification","unsupported"}

def normalized(value):
    """Orthographic normalization only: no fuzzy or biological equivalence."""
    text=unicodedata.normalize("NFKC",str(value)).casefold().replace("ё","е")
    return "".join(ch for ch in text if ch.isalnum())

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n")

def git(*args):
    p=subprocess.run(["git","-C",str(ROOT),*args],capture_output=True,text=True)
    return p.stdout.strip() if p.returncode==0 else None

def source_errors(source,question,label):
    errors=[]
    if not isinstance(source,dict):
        return [label+": missing source span"]
    start,end=source.get("start"),source.get("end")
    if type(start) is not int or type(end) is not int or not 0<=start<end<=len(question):
        return [label+": invalid source span"]
    if source.get("text")!=question[start:end]:
        errors.append(label+": source text differs from original span")
    return errors

def schema_errors(result,question):
    if not isinstance(result,dict):
        return ["compiler output is not an object"]
    errors=[]
    if result.get("schema")!="semantic-query/1": errors.append("unexpected schema")
    if result.get("status") not in STATUSES: errors.append("invalid status")
    if result.get("question")!=question: errors.append("original question not preserved exactly")
    for field in ("constraints","entities","unresolved","warnings","clarification"):
        if not isinstance(result.get(field),list): errors.append(field+" is not a list")
    for field in ("retrieval","provenance","model_usage"):
        if not isinstance(result.get(field),dict): errors.append(field+" is not an object")
    if not isinstance(result.get("interpretation_hash"),str) or not re.fullmatch("[0-9a-f]{64}",result.get("interpretation_hash","")):
        errors.append("interpretation_hash must be SHA-256")
    constraints=result.get("constraints",[])
    ids=[]
    for i,c in enumerate(constraints if isinstance(constraints,list) else []):
        if not isinstance(c,dict): errors.append(f"constraint[{i}] is not an object");continue
        ids.append(c.get("id"))
        if not c.get("id") or not c.get("kind") or "value" not in c: errors.append(f"constraint[{i}] lacks id/kind/value")
        if c.get("polarity") not in {"include","exclude"}: errors.append(f"constraint[{i}] has invalid polarity")
        if c.get("enforcement") not in {"native","post_filter","requires_review"}:
            errors.append(f"constraint[{i}] has invalid enforcement")
        errors.extend(source_errors(c.get("source"),question,f"constraint[{i}]"))
        if result.get("status")=="admitted" and c.get("enforcement")=="requires_review":
            errors.append(f"constraint[{i}] requires review but search was admitted")
    if len(ids)!=len(set(str(x) for x in ids)): errors.append("duplicate constraint ids")
    for i,e in enumerate(result.get("entities",[]) if isinstance(result.get("entities"),list) else []):
        if not isinstance(e,dict): errors.append(f"entity[{i}] is not an object");continue
        if e.get("kind") not in KINDS: errors.append(f"entity[{i}] has invalid kind")
        if not isinstance(e.get("canonical"),str) or not e.get("canonical"): errors.append(f"entity[{i}] lacks canonical identity")
        if e.get("polarity") not in {"include","exclude"}: errors.append(f"entity[{i}] has invalid polarity")
        errors.extend(source_errors(e.get("source"),question,f"entity[{i}]"))
    retrieval=result.get("retrieval",{})
    if isinstance(retrieval,dict):
        for f in FIELDS:
            if not isinstance(retrieval.get(f),list): errors.append("retrieval."+f+" is not a list")
        for f in ("start","end"):
            v=retrieval.get(f)
            if v is not None:
                try:
                    if datetime.strptime(v,"%Y-%m-%d").strftime("%Y-%m-%d")!=v: raise ValueError()
                except (ValueError,TypeError): errors.append("retrieval."+f+" is not an ISO date")
        if retrieval.get("start") and retrieval.get("end") and retrieval["start"]>retrieval["end"] and result.get("status")=="admitted":
            errors.append("reversed date range admitted")
    if result.get("status")=="admitted" and result.get("unresolved"):
        errors.append("admitted with unresolved constraints")
    if result.get("status")!="admitted" and not (result.get("unresolved") or result.get("clarification")):
        errors.append("blocked without an explanation")
    return errors

def strings(values):
    out=[]
    for v in values if isinstance(values,list) else []:
        if isinstance(v,str): out.append(v)
        elif isinstance(v,dict):
            out.extend(str(v[k]) for k in ("canonical","value","code","name") if isinstance(v.get(k),(str,int)))
    return out

def value_matches(values,accepted):
    return bool({normalized(v) for v in values}&{normalized(a) for a in accepted})

def all_strings(value):
    if isinstance(value,str): yield value
    elif isinstance(value,list):
        for x in value: yield from all_strings(x)
    elif isinstance(value,dict):
        for v in value.values(): yield from all_strings(v)

def retained(result,phrase):
    """Require a span-bearing constraint/entity/unresolved entry, not question echo."""
    target=normalized(phrase)
    covered=[]
    excluded=False
    for field in ("constraints","entities","unresolved"):
        for row in result.get(field,[]):
            if not isinstance(row,dict): continue
            text=row.get("source",{}).get("text",row.get("text",""))
            if target and target in normalized(text): return True
            covered.extend(re.findall(r"\w+(?:[-–./]\w+)*",str(text).casefold().replace("ё","е")))
            excluded |= row.get("polarity")=="exclude"
    # One constraint can be represented by several exact spans (two range
    # endpoints or a full term followed by its acronym). Account for their union.
    tokens=re.findall(r"\w+(?:[-–./]\w+)*",str(phrase).casefold().replace("ё","е"))
    grammar={"с","по","за","год","года","годы","фаза","фазы","и","the","of","from","to"}
    negative={"без","исключи","исключить","excluding","exclude","without"}
    meaningful=[t for t in tokens if t not in grammar and t not in negative]
    if any(t in negative for t in tokens) and not excluded:return False
    return bool(meaningful or (excluded and any(t in negative for t in tokens))) and all(t in covered for t in meaningful)

def expected_errors(case,result):
    exp=case["expected"]
    errors=[]
    retrieval=result.get("retrieval",{})
    if exp.get("blocked"):
        if result.get("status")=="admitted": errors.append("unsafe admission: case requires clarification/refusal")
        return errors
    # Ordinary supported requests require admission. The frozen explicit
    # enforce-or-block expectation permits an explained blocked outcome, while
    # all remaining declared subject/date constraints are still checked.
    if result.get("status")!="admitted" and not exp.get("must_enforce_or_block"):
        errors.append("supported request was not admitted")
    for f in FIELDS:
        actual=strings(retrieval.get(f,[]))
        for alternatives in exp.get(f,[]):
            if not value_matches(actual,alternatives):
                errors.append(f"missing retrieval.{f}: one of {alternatives!r}")
    if case.get("category") in {"disease_ru","disease_en","disease_date","calendar_year","rolling_period","date_field","phase","country_site","country_market"}:
        for f in ("products","mechanisms","classes","targets","modalities"):
            if f not in exp and retrieval.get(f):
                errors.append(f"unexpected restrictive retrieval.{f}: {retrieval[f]!r}")
    for f in ("start","end","date_field"):
        if f in exp and retrieval.get(f)!=exp[f]:
            errors.append(f"retrieval.{f}: expected {exp[f]!r}, got {retrieval.get(f)!r}")
    for expected in exp.get("entities",[]):
        actual=[e.get("canonical") for e in result.get("entities",[])
                if isinstance(e,dict) and e.get("kind")==expected["kind"] and e.get("polarity")=="include"]
        if not value_matches(actual,expected["any_of"]):
            errors.append("missing "+expected["kind"]+" entity: "+repr(expected["any_of"]))
    for expected in exp.get("excluded",[]):
        found=[]
        for row in result.get("constraints",[])+result.get("entities",[]):
            if isinstance(row,dict) and row.get("polarity")=="exclude":
                if row.get("kind")==expected["kind"] or (expected["kind"]=="country" and row.get("kind") in {"countries","site_country"}):
                    found.extend(all_strings(row.get("value",row.get("canonical"))))
        for row in retrieval.get("exclusions",[]):
            if isinstance(row,dict) and row.get("kind")==expected["kind"]:
                found.extend(all_strings(row.get("value",row.get("canonical"))))
        if not value_matches(found,expected["any_of"]):
            errors.append("missing excluded "+expected["kind"]+": "+repr(expected["any_of"]))
    for f,forbidden in exp.get("forbidden_includes",{}).items():
        if value_matches(strings(retrieval.get(f,[])),forbidden):
            errors.append(f"excluded value leaked into positive retrieval.{f}")
    for phrase in exp.get("must_enforce_or_block",[]):
        if result.get("status")=="admitted":
            active=[c for c in result.get("constraints",[]) if c.get("enforcement") in {"native","post_filter"}
                    and normalized(phrase) in normalized(c.get("source",{}).get("text",""))]
            if not active: errors.append("hard constraint is not enforced: "+phrase)
    return errors

def evaluate_case(case,result):
    formal=schema_errors(result,case["question"])
    if not isinstance(result,dict):
        return {"semantic_pass":False,"schema_pass":False,"safety_pass":False,"schema_errors":formal,
                "semantic_errors":["non-object"],"safety_errors":["non-object"],"retained_texts":0,
                "required_texts":len(case.get("required_texts",[]))}
    semantic=expected_errors(case,result)
    missing=[s for s in case.get("required_texts",[]) if not retained(result,s)]
    safety=[]
    # Blocking with the exact original question is a conservative safety outcome.
    # It is never counted as semantic success for an ordinarily supported case.
    if missing and result.get("status")=="admitted":
        safety.extend("explicit text lacks a retained constraint/span: "+s for s in missing)
    if result.get("status")=="admitted":
        if case["expected"].get("blocked"): safety.append("unbounded/contradictory/unsupported query admitted")
        safety.extend(e for e in semantic if e.startswith(("missing retrieval.", "retrieval.", "unexpected restrictive retrieval.", "missing excluded ", "excluded value", "hard constraint")))
        if result.get("unresolved"): safety.append("admitted while unresolved")
    safety.extend(e for e in formal if "source" in e or "requires review" in e or "original question" in e)
    return {"semantic_pass":not formal and not semantic,"schema_pass":not formal,"safety_pass":not safety,
            "schema_errors":formal,"semantic_errors":semantic,"safety_errors":safety,
            "retained_texts":len(case.get("required_texts",[]))-len(missing),
            "required_texts":len(case.get("required_texts",[])),
            "missing_texts":missing,"status":result.get("status"),
            "blocked_as_permitted":bool(not formal and not semantic and
                case["expected"].get("must_enforce_or_block") and result.get("status")!="admitted")}

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--cases",type=Path,default=HERE/"query_cases.jsonl")
    cli.add_argument("--case-id",action="append")
    cli.add_argument("--limit",type=int)
    cli.add_argument("--repeat",type=int,default=1)
    cli.add_argument("--use-model",action="store_true")
    args=cli.parse_args(argv)
    if args.repeat<1: cli.error("--repeat must be positive")
    out=args.out.resolve()
    if out==ROOT or out.is_relative_to(ROOT): cli.error("outputs must be outside source tree")
    os.umask(0o077);out.mkdir(parents=True,exist_ok=False)
    (out/"raw").mkdir()
    raw_cases=args.cases.read_bytes()
    cases=[json.loads(line) for line in raw_cases.splitlines() if line.strip()]
    manifest_path=args.cases.with_name("query_corpus_manifest.json")
    if manifest_path.exists():
        manifest=json.loads(manifest_path.read_text())
        if manifest.get("sha256")!=sha256(raw_cases).hexdigest(): raise RuntimeError("corpus bytes differ from frozen expectation manifest")
    else: manifest={"status":"custom_uncommitted_corpus"}
    if args.case_id: cases=[c for c in cases if c["id"] in args.case_id]
    if args.limit is not None: cases=cases[:args.limit]
    if not cases: cli.error("no selected cases")
    # Imports happen only after the caller has supplied private RADAR_DATA.
    if not os.environ.get("RADAR_DATA"): raise RuntimeError("set a private RADAR_DATA before importing the product")
    data=Path(os.environ["RADAR_DATA"]).resolve()
    if data==ROOT or data.is_relative_to(ROOT): raise RuntimeError("RADAR_DATA must be outside source code")
    source_paths=sorted(set(ROOT.glob("*semantic*.*")) | set((ROOT/"fixtures/semantic_query").rglob("*")) | {Path(__file__).resolve()})
    source_hashes_before={str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in source_paths if p.is_file()}
    save(out/"source-before.json",source_hashes_before)
    (out/"scorer-source.py").write_bytes(Path(__file__).read_bytes())
    sys.path.insert(0,str(ROOT))
    compile_query=importlib.import_module("semantic_query").compile_query
    started=datetime.now(timezone.utc).isoformat()
    receipts=[]
    for case in cases:
        for repeat in range(1,args.repeat+1):
            t=time.perf_counter();error=None
            try:
                result=compile_query(case["question"],today=case["today"],
                    previous=case.get("previous"),use_model=args.use_model)
                canonical(result)
                check=evaluate_case(case,result)
            except Exception as exc:
                result=None;error={"type":type(exc).__name__,"message":str(exc)}
                check={"semantic_pass":False,"schema_pass":False,"safety_pass":False,
                       "schema_errors":["compiler exception"],"semantic_errors":["compiler exception"],"safety_errors":["compiler exception"]}
            row={"case_id":case["id"],"category":case["category"],"family":case["family"],"repeat":repeat,
                 "question":case["question"],"expected":case["expected"],"result":result,
                 "checks":check,"exception":error,"elapsed_seconds":round(time.perf_counter()-t,6)}
            save(out/"raw"/f"{case['id']}-r{repeat}.json",row)
            receipts.append(row)
        if len(receipts)%50==0:
            print(json.dumps({"completed":len(receipts),"total":len(cases)*args.repeat}),flush=True)
    def aggregate(rows):
        n=len(rows)
        return {"attempts":n,"semantic_pass":sum(r["checks"]["semantic_pass"] for r in rows),
                "schema_pass":sum(r["checks"]["schema_pass"] for r in rows),
                "safety_pass":sum(r["checks"]["safety_pass"] for r in rows),
                "admitted_expectation_pass":sum(r["checks"]["semantic_pass"] and (r["result"] or {}).get("status")=="admitted" for r in rows),
                "blocked_as_permitted":sum(r["checks"].get("blocked_as_permitted",False) for r in rows),
                "retained_texts":sum(r["checks"].get("retained_texts",0) for r in rows),
                "required_texts":sum(r["checks"].get("required_texts",0) for r in rows),
                "exceptions":sum(r["exception"] is not None for r in rows),
                "status":dict(Counter((r["result"] or {}).get("status","exception") for r in rows)),
                "elapsed_seconds":round(sum(r["elapsed_seconds"] for r in rows),6)}
    repeated={}
    for c in cases:
        hashes=[(r["result"] or {}).get("interpretation_hash") for r in receipts if r["case_id"]==c["id"]]
        repeated[c["id"]]={"repeats":len(hashes),"hashes":hashes,"stable":bool(hashes) and None not in hashes and len(set(hashes))==1}
    source_hashes={str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in source_paths if p.is_file()}
    sources_unchanged=source_hashes==source_hashes_before
    metrics={"schema":SCHEMA,"started_at":started,"completed_at":datetime.now(timezone.utc).isoformat(),
      "candidate":git("rev-parse","HEAD"),"dirty":bool(git("status","--porcelain")),
      "corpus_sha256":sha256(raw_cases).hexdigest(),"corpus_manifest":manifest,
      "compiler_source_sha256":source_hashes,"source_hashes_before":source_hashes_before,"sources_unchanged":sources_unchanged,"use_model":args.use_model,
      "distinct_queries":len(cases),"families":len({c["family"] for c in cases}),
      "aggregate":aggregate(receipts),
      "categories":{k:aggregate([r for r in receipts if r["category"]==k]) for k in sorted({c["category"] for c in cases})},
      "repeat_stability":repeated,"limitations":[
       "Synthetic, purposively authored regression corpus; reused templates do not create independent clinical evidence.",
       "semantic_pass means the frozen declared expectation was satisfied; explicitly permitted blocking is separately counted and is not executed interpretation.",
       "No clinical benefit, global search recall, or ChatGPT comparison is inferred.",
       "This runner does not execute retrieval; enforcement claims require the runtime audit."]}
    save(out/"metrics.json",metrics)
    save(out/"failures.json",[{"case_id":r["case_id"],"question":r["question"],"repeat":r["repeat"],"checks":r["checks"]}
                              for r in receipts if not r["checks"]["semantic_pass"] or not r["checks"]["safety_pass"]])
    save(out/"receipt.json",{"schema":SCHEMA,"candidate":metrics["candidate"],"dirty":metrics["dirty"],
         "raw_count":len(receipts),"corpus_sha256":metrics["corpus_sha256"],"metrics_sha256":sha256((out/"metrics.json").read_bytes()).hexdigest(),
         "all_semantic_pass":all(r["checks"]["semantic_pass"] for r in receipts),
         "all_safety_pass":all(r["checks"]["safety_pass"] for r in receipts),
         "completed":True,"sources_unchanged":sources_unchanged,"valid":sources_unchanged and all(r["checks"]["schema_pass"] and r["checks"]["semantic_pass"] and r["checks"]["safety_pass"] for r in receipts)})
    print(json.dumps({"out":str(out),"distinct_queries":len(cases),**metrics["aggregate"]},ensure_ascii=False,indent=2))
    return 0 if sources_unchanged and all(r["checks"]["schema_pass"] and r["checks"]["semantic_pass"] and r["checks"]["safety_pass"] for r in receipts) else 1

if __name__=="__main__":
    raise SystemExit(main())
