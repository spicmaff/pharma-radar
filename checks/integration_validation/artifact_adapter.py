"""Lossless, gold-free bridge from actual product artifacts to Pro7 answers.

The adapter NEVER invents evidence spans, benchmark field IDs, canonical drug
identity, dates, numeric answers or a clinical expert review. Missing mappings
are explicit. An optional predeclared mapping can bind public answer-field IDs
to exact artifact pointers without altering values.
"""
from __future__ import annotations
from hashlib import sha256
from pathlib import Path
import argparse
import copy
import json
import re
import sys
import unicodedata

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from independent_validation.core import SCHEMA, DOSSIER_FIELDS, ContractError, canonical, validate_source

def pointer(value,path):
    if path=="":return value
    if not isinstance(path,str) or not path.startswith("/"):raise ContractError("JSON pointer must begin with /")
    for item in path[1:].split("/"):
        item=item.replace("~1","/").replace("~0","~")
        if isinstance(value,list):
            if not re.fullmatch("0|[1-9][0-9]*",item):raise ContractError("invalid array pointer")
            value=value[int(item)]
        elif isinstance(value,dict):value=value[item]
        else:raise ContractError("JSON pointer crosses scalar")
    return value

def slug(name):
    value=unicodedata.normalize("NFKC",name).casefold().strip()
    return re.sub(r"[^\w]+","-",value).strip("-")

def verified_candidate_id(card):
    cid=card.get("canonical_id")
    if isinstance(cid,str) and cid and card.get("identity_status") in {"resolved","exact","confirmed","normalized","verified"}:
        # Preserve the product's actual ID namespace, including non-drug concepts.
        return cid,"canonical_id"
    inn=card.get("inn")
    if isinstance(inn,str) and inn.strip():
        return "drug:"+slug(inn),"inn"
    # Preserve the name as a provisional identity; do not pretend its INN is proved.
    return "unresolved-product:"+str(card.get("key") or sha256(canonical(card.get("name"))).hexdigest()[:18]),"provisional"

def source_references(value,path=""):
    if isinstance(value,dict):
        if isinstance(value.get("url"),str) and value["url"].startswith(("https://","http://")):
            yield {"pointer":path,"source":copy.deepcopy(value)}
        for key,row in value.items():
            yield from source_references(row,path+"/"+str(key).replace("~","~0").replace("/","~1"))
    elif isinstance(value,list):
        for i,row in enumerate(value):yield from source_references(row,path+"/"+str(i))

def convert(task_packet,question,report,*,usage=None,bindings=None,resources=None):
    task=task_packet.get("task")
    if not isinstance(task,dict) or not task.get("task_id") or not task.get("question"):
        raise ContractError("one participant task-only packet is required")
    if question.get("question")!=task["question"]:
        raise ContractError("raw question differs from task-only question")
    if report.get("status",{}).get("id") not in {None,question.get("id")}:
        raise ContractError("query/report IDs differ")
    cards=report.get("cards",[])
    if not isinstance(cards,list):raise ContractError("report.cards must be a list")
    artifacts={"query":question,"report":report,"usage":usage}
    mappings=[];candidate_ids=[];study_ids=[];identities=[]
    for i,card in enumerate(cards):
        if not isinstance(card,dict):raise ContractError("card must be an object")
        cid,method=verified_candidate_id(card)
        if cid not in candidate_ids: candidate_ids.append(cid)
        identities.append({"candidate_id":cid,"name":card.get("name"),"identity_status":card.get("identity_status"),
                           "method":method,"pointer":f"/report/cards/{i}"})
        mappings.append({"output":f"/candidate_ids/{candidate_ids.index(cid)}",
                         "input":f"/report/cards/{i}/"+("canonical_id" if method=="canonical_id" else "inn" if method=="inn" else "key" if card.get("key") else "name"),
                         "transformation":method})
        for nct in card.get("ncts",[]):
            if not isinstance(nct,str) or not re.fullmatch(r"NCT\d{8}",nct):continue
            if nct not in study_ids:study_ids.append(nct)
    # Records discovered by ordinary retrieval may exist before a dossier completes.
    for i,item in enumerate(question.get("items",[])):
        nct=item.get("nct")
        if isinstance(nct,str) and re.fullmatch(r"NCT\d{8}",nct) and nct not in study_ids:
            study_ids.append(nct)
            mappings.append({"output":"/study_ids/"+str(len(study_ids)-1),"input":f"/query/items/{i}/nct","transformation":"identity"})
    refs=list(source_references(artifacts))
    discovered=[]
    # Only already captured sources with the complete independent contract are
    # admitted. A normalized registry object or a URL alone is not a full text.
    for where in (question.get("discovered_sources",[]),report.get("discovered_sources",[])):
        for source in where:
            try:validate_source(source)
            except (ContractError,TypeError,KeyError):continue
            if source["source_id"] not in {s["source_id"] for s in discovered}:discovered.append(copy.deepcopy(source))
    query_state=question.get("state")
    report_state=report.get("status",{}).get("state")
    semantic_status=(question.get("semantic_query") or {}).get("status")
    unfinished={"not_started","queued","running","paused","pausing","cancelling",
                "cancelled","stopped","error","failed","timeout","needs_clarification","unsupported"}
    stopped=[{"scope":scope,"state":state} for scope,state in
        (("query",query_state),("report",report_state),("semantic",semantic_status)) if state in unfinished]
    # Real partial discoveries remain visible, but a cancelled/failed task must
    # not inflate Pro7's completed-answer coverage merely because it found an ID.
    reported_resources=copy.deepcopy(resources or {"tokens_input":None,"tokens_output":None,"cost":None})
    unverified_tool_calls=reported_resources.get("tool_calls")
    reported_resources["tool_calls"]=None
    answer={"task_id":task["task_id"],"abstained":bool(stopped) or (not cards and not study_ids),
        "protocol_budget_status":"budget_unverified" if task.get("budget",{}).get("max_tool_calls") is not None else "not_applicable_no_declared_tool_budget",
        "protocol_conformant":False,
        "qualified":False,"scored":False,
        "candidate_ids":list(dict.fromkeys(candidate_ids)),"study_ids":study_ids,
        "retrieved_sources":[s["source_id"] for s in discovered],"discovered_sources":discovered,
        "numbers":[],"facts":[],"identity_pairs":[],
        "dossier":{},"resources":reported_resources,
        "operational":{"answer_scope":"incomplete_operation" if stopped else
            "dossier" if cards else "retrieval_only" if study_ids else "abstained_no_answer",
            "query_state":query_state,"report_state":report_state,"semantic_status":semantic_status,
            "incomplete_reasons":stopped,"partial_retrieval_preserved":bool(stopped and study_ids),
            "declared_budget":copy.deepcopy(task.get("budget",{})),
            "tool_call_budget_enforced":False,"tool_calls_measurement":"unverified_not_zero",
            "adapter_reported_tool_calls_unverified":unverified_tool_calls,
            "dossiers_count":len(cards),"study_ids_count":len(study_ids),
            "scientific_quality":"not established by operational completion"},

        "raw_candidate_identities":identities,"raw_source_references":refs,
        "raw_card_summaries":[{"key":c.get("key"),"name":c.get("name"),"ncts":c.get("ncts"),
            "policy":c.get("policy"),"unified_decision":c.get("unified_decision"),
            "scientific_tool_results":c.get("scientific_tool_results")} for c in cards],
        "raw_publication_documents":[
            {"card_pointer":f"/report/cards/{ci}","document_id":"PMID:"+str(article.get("pmid")),
             "independent_trial_identity":"not established","article":copy.deepcopy(article),
             "claims":[copy.deepcopy(claim) for claim in (card.get("clinical_intelligence") or {}).get("claims",[])
                       if (claim.get("publication_binding") or {}).get("pmid")==article.get("pmid")]}
            for ci,card in enumerate(cards) for article in (card.get("publication_evidence") or {}).get("accepted",[])],
        "raw_regulatory_evidence":[{"card_pointer":f"/report/cards/{ci}","evidence":copy.deepcopy(card["regulatory_evidence"])}
                                  for ci,card in enumerate(cards) if card.get("regulatory_evidence")],
        "unmapped_constraints":{"interpretation":copy.deepcopy(question.get("semantic_query") or {}),
             "analysis_obligations":copy.deepcopy(((question.get("semantic_query") or {}).get("analysis") or {}).get("obligations",[])),
             "reason":"No automatic scientific-fulfilment or benchmark-field mapping is inferred from interpretation or model prose."},
        "normalization":{"schema":"product-artifact-to-pro7/1","gold_accessed":False,
            "artifact_sha256":sha256(canonical(artifacts)).hexdigest(),"mapping":mappings,
            "task_sha256":sha256(canonical(task_packet)).hexdigest(),
            "question_state":question.get("state"),"report_state":report.get("status",{}).get("state"),
            "missing":["Primary-source character spans are not invented from registry JSON locators.",
                       "Unverified product names remain provisional IDs.",
                       "Unmapped public numeric/fact IDs remain unanswered.",
                       "Clinical/commercial expert reviews remain pending."]}}
    # Do not reward adapter-authored unknown text. Copy only product-provided
    # dossier fields already using the required supported/unknown contract.
    supplied=report.get("validation_dossier")
    if isinstance(supplied,dict):
        answer["dossier"]={k:copy.deepcopy(v) for k,v in supplied.items() if k in DOSSIER_FIELDS}
    for binding in bindings or []:
        kind=binding.get("kind")
        if kind not in {"numbers","facts"}:raise ContractError("binding kind must be numbers or facts")
        allowed={row["id"] for row in task.get("answer_fields",{}).get(kind,[])}
        field_id=binding.get("id")
        if field_id not in allowed:raise ContractError("binding ID not declared in public task")
        if "value" in binding:raise ContractError("literal injected values are forbidden")
        value=pointer(artifacts,binding["value_pointer"])
        if kind=="numbers" and (isinstance(value,bool) or not isinstance(value,(int,float))):
            raise ContractError("numeric binding must select an actual JSON number")
        row={"id":field_id,"value":copy.deepcopy(value)}
        for name in ("unit","context","citations"):
            if name+"_pointer" in binding:row[name]=copy.deepcopy(pointer(artifacts,binding[name+"_pointer"]))
        if kind=="numbers" and not row.get("unit"):raise ContractError("numeric unit must be bound to actual product output")
        if not isinstance(row.get("context",{}),dict):raise ContractError("bound context must be an object")
        answer[kind].append(row)
        mappings.append({"output":f"/{kind}/{len(answer[kind])-1}","input":copy.deepcopy(binding),"transformation":"exact JSON pointers only"})
    mapped={(b.get("kind"),b.get("id")) for b in bindings or []}
    answer["normalization"]["unmapped_public_answer_fields"]=[
        {"kind":kind,"id":row["id"],"reason":"no predeclared exact artifact binding"}
        for kind in ("numbers","facts") for row in task.get("answer_fields",{}).get(kind,[])
        if (kind,row["id"]) not in mapped]
    return answer

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--task",type=Path,required=True)
    cli.add_argument("--query",type=Path,required=True)
    cli.add_argument("--report",type=Path,required=True)
    cli.add_argument("--usage",type=Path)
    cli.add_argument("--bindings",type=Path)
    cli.add_argument("--out",type=Path,required=True)
    args=cli.parse_args(argv)
    read=lambda p:json.loads(p.read_bytes()) if p else None
    answer=convert(read(args.task),read(args.query),read(args.report),usage=read(args.usage),bindings=read(args.bindings))
    with args.out.open("x",encoding="utf-8") as f:json.dump(answer,f,ensure_ascii=False,indent=2,allow_nan=False);f.write("\n")
    print(json.dumps({"written":str(args.out),"candidate_ids":len(answer["candidate_ids"]),
                     "study_ids":len(answer["study_ids"]),"primary_sources":len(answer["discovered_sources"])}))

if __name__=="__main__":main()
