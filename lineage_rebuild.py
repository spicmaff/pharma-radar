"""Read-only archival dependency assessment. Structural support never supplies a clinical or business decision."""
from __future__ import annotations

import hashlib
import heapq
import json
import re
from collections import defaultdict,deque

import evidence_chain as chain
from store import db,dump,now,sha

VERSION="evidence-dependencies/1"
SOURCE="SourceSnapshot"
TERMINAL={"stale","withdrawn","superseded","contested","conflict","rejected","insufficient"}
GOOD={"supported","conditional"}
RULES={
    ("ClaimVersion",SOURCE,"support"):"any_entailed_source",
    ("ClaimVersion",SOURCE,"refute"):"refuting_context",
    ("ClaimVersion",SOURCE,"cites_unverified"):"unverified_citation",
    ("ClaimVersion",SOURCE,"derived_from"):"required_provenance",
    ("ParameterBinding","ClaimVersion","derived_from"):"required_typed_input",
    ("ParameterBinding","ClinicalCohort","derived_from"):"required_typed_input",
    ("ParameterBinding","ClaimVersion","context_for_assumption"):"required_expert_context",
    ("Calculation","ParameterBinding","derived_from"):"required_typed_input",
    ("Calculation","ClaimVersion","context_only"):"required_expert_context",
    ("Decision","Calculation","informs"):"required_decision_context",
    ("ExpertReview","ClaimVersion","reviews"):"historical_review_record",
}
SKIP={"unverified_citation","historical_review_record"}


def _obj(text):
    try:v=json.loads(text)
    except (ValueError,TypeError):return {}
    return v if isinstance(v,dict) else {}


def _has(c,t):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(t,)).fetchone())


def _snapshot_bytes(c,row):
    if row["snapshot_id"] is None:return False,None
    if row["mime"]=="application/json":
        data=c.execute("SELECT body FROM snapshot WHERE rowid=?",(row["snapshot_id"],)).fetchone()[0]
        return sha(data)==row["hash"],data
    h=hashlib.sha256()
    if hasattr(c,"blobopen"):
        with c.blobopen("snapshot","body",row["snapshot_id"],readonly=True) as blob:
            for chunk in iter(lambda:blob.read(1024*1024),b""):h.update(chunk)
    else:
        h.update(c.execute("SELECT body FROM snapshot WHERE rowid=?",(row["snapshot_id"],)).fetchone()[0])
    return h.hexdigest()==row["hash"],None


def _load(c,aid,at):
    if not c.execute("SELECT 1 FROM asset WHERE id=?",(aid,)).fetchone():raise KeyError("Досье отсутствует")
    nodes={};edges=[];flags=set()
    visits=_has(c,"discovery_visit")
    observed="COALESCE((SELECT MAX(v.at) FROM discovery_visit v WHERE v.observation_id=o.id AND v.at<=?),o.captured)" if visits else "o.captured"
    params=(at,aid,at) if visits else (aid,at)
    query=f"""SELECT o.id,o.asset,o.source,o.url,o.hash,o.captured,s.mime,s.rowid snapshot_id,{observed} seen
              FROM observation o LEFT JOIN snapshot s USING(hash) WHERE o.asset=? AND o.captured<=? ORDER BY seen,o.id"""
    rows=[dict(x) for x in c.execute(query,params)]
    latest={r["url"]:r["id"] for r in rows}
    states={}
    if _has(c,"knowledge_source_state"):
        for r in c.execute("""SELECT st.observation,st.status,st.at,st.reason FROM knowledge_source_state st
                 JOIN observation o ON o.id=st.observation WHERE o.asset=? AND st.at<=? ORDER BY st.at""",(aid,at)):
            states[r[0]]={"state":r[1],"at":r[2],"reason":r[3]}
    elif rows:
        flags.add(("source_state_history_unavailable",aid))
    for r in rows:
        key="s:"+r["id"];valid,data=_snapshot_bytes(c,r)
        own=states.get(r["id"],{"state":"archived","at":r["captured"],"reason":"captured"})
        active=latest[r["url"]]==r["id"] and own["state"]=="archived"
        atoms=[]
        if valid and active:
            # Hash-pinned curated PDFs and registry/article projections use the product's actual validators.
            try:atoms=chain.trusted_facts(dict(r,body=data,source_state=own["state"]))
            except (TypeError,ValueError,KeyError,AttributeError,RecursionError):flags.add(("source_admission_unreadable",key))
        nodes[key]=dict(id=key,kind=SOURCE,label=r["source"],recorded=own,data={},atoms=atoms,
                        valid=valid,active=active,source={k:r[k] for k in ("id","url","source","hash","captured","seen")})
    if not all(_has(c,t) for t in ("knowledge_node","knowledge_state","knowledge_edge")):
        flags.add(("knowledge_graph_unavailable",aid));return nodes,edges,flags
    states={}
    for st in c.execute("""SELECT s.node,s.status,s.at,s.reason FROM knowledge_state s JOIN knowledge_node n ON n.id=s.node
             WHERE n.asset=? AND n.recorded<=? AND s.at<=? ORDER BY s.at""",(aid,at,at)):
        states[st[0]]={"state":st[1],"at":st[2],"reason":st[3]}
    for n in c.execute("SELECT id,kind,label,body,recorded FROM knowledge_node WHERE asset=? AND recorded<=? ORDER BY recorded,id",(aid,at)):
        nodes[n["id"]]=dict(id=n["id"],kind=n["kind"],label=n["label"],data=_obj(n["body"]),recorded=states.get(n["id"],{"state":None,"at":None,"reason":None}))
    for e in c.execute("""SELECT e.parent,e.child,e.relation FROM knowledge_edge e JOIN knowledge_node n ON n.id=e.child
             WHERE n.asset=? AND n.recorded<=? AND e.created<=? ORDER BY e.child,e.parent,e.relation""",(aid,at,at)):
        pid,cid,rel=e
        rule=RULES.get((nodes[cid]["kind"],nodes.get(pid,{}).get("kind"),rel),"unverified_semantics")
        if rule=="refuting_context" and nodes[pid]["active"] and nodes[pid]["valid"]:
            # Earlier admissions kept the submitted 'refute' label even when its quote did not match.
            source=nodes[pid];claim=nodes[cid]["data"];oid=source["source"]["id"]
            declared=claim.get("links")
            links=[link for link in declared if isinstance(link,dict)
                   and link.get("observation_id")==oid and link.get("relation")=="refute"] if isinstance(declared,list) else []
            if links:
                try:
                    verified=chain.validate_claim(dict(claim,status="accepted",links=links),{oid:{"facts":source["atoms"]}})
                    if verified["status"]!="conflict":rule="unverified_citation"
                except (TypeError,ValueError,KeyError):
                    flags.add(("invalid_claim_declaration",cid))
        if pid not in nodes:flags.add(("parent_outside_dated_dossier",cid))
        if rule=="unverified_semantics":flags.add(("unknown_edge_semantics",cid))
        edges.append(dict(parent=pid,child=cid,relation=rel,semantics=rule))
    return nodes,edges,flags


def _order(nodes,edges):
    child=defaultdict(set);incoming=defaultdict(list);counts=dict.fromkeys(nodes,0)
    for e in edges:
        p,k=e["parent"],e["child"];incoming[k].append(e)
        if p in nodes and k not in child[p]:
            child[p].add(k);counts[k]+=1
    ready=[k for k in nodes if counts[k]==0];heapq.heapify(ready);seq=[]
    while ready:
        k=heapq.heappop(ready);seq.append(k)
        for v in child[k]:
            counts[v]-=1
            if counts[v]==0:heapq.heappush(ready,v)
    return seq,child,incoming,set(nodes)-set(seq)


def _declared(n,parents):
    d=n["data"];observed={(e["parent"],e["relation"]) for e in parents}
    if n["kind"] in {"Calculation","Decision"}:
        m=d.get("dependency_manifest")
        if not isinstance(m,dict) or m.get("version")!=1 or m.get("input_basis")!="operator_and_declared_parents" or not isinstance(m.get("parents"),list):
            return "missing_trusted_dependency_declaration"
        try:
            declared={(p["id"],p["relation"]) for p in m["parents"]}
        except (KeyError,TypeError):return "invalid_dependency_declaration"
        if declared!=observed or len(declared)!=len(m["parents"]):return "dependency_manifest_mismatch"
    if n["kind"]=="ClaimVersion":
        if d.get("source_id") and ("s:"+str(d["source_id"]),"support") not in observed:return "declared_claim_source_missing"
        for link in d.get("links",[]) if isinstance(d.get("links"),list) else []:
            if not isinstance(link,dict) or not isinstance(link.get("observation_id"),str):return "invalid_claim_declaration"
            p="s:"+link["observation_id"];rel=link.get("relation")
            if (p,rel) not in observed and not (rel in ("support","refute") and (p,"cites_unverified") in observed):
                return "declared_claim_link_missing"
    if n["kind"]=="ParameterBinding" and d.get("claim_version"):
        if not any(p==d["claim_version"] for p,_ in observed):return "declared_binding_claim_missing"
    return None


def _entails(n,source):
    d=n["data"];src=source["source"];oid=src["id"]
    for atom in source["atoms"]:
        if not isinstance(d.get("fact"),dict) or dump(atom.get("fact"))!=dump(d["fact"]) or d.get("scope")!=atom["fact"].get("scope") or d.get("text")!=atom.get("text"):
            continue
        if d.get("source_id")==oid and d.get("source_hash")==src["hash"] and d.get("quote")==atom.get("quote") and d.get("locator")==atom.get("locator"):
            return True
        for link in d.get("links",[]) if isinstance(d.get("links"),list) else ():
            if isinstance(link,dict) and link.get("observation_id")==oid and link.get("relation")=="support" and link.get("quote")==atom.get("quote") and link.get("locator")==atom.get("locator"):
                if not d.get("valid_from") or chain.iso(src["captured"])<=chain.iso(d["valid_from"]):return True
    return False


def _out(state,reason,support=()):
    return dict(dependency_state=state,effective_state=state,reasons=[reason],admissible_supports=sorted(support))


def _required(edges,states):
    values=[states.get(e["parent"],{}).get("effective_state","unresolved") for e in edges]
    if "unavailable" in values:return _out("unavailable","required_parent_unavailable")
    if any(v not in GOOD for v in values):return _out("unresolved","required_parent_unresolved")
    return None


def _cohort(d):
    x=d.get("counts")
    if not isinstance(x,dict) or x.get("perfect_test") is not True:return None
    vals=[x.get(k) for k in ("total","tested","positive")]
    if not all(type(v) is int for v in vals) or not 0<=vals[2]<=vals[1]<=vals[0]:return None
    if type(d.get("year")) is not int or not 1900<=d["year"]<=2200:return None
    return [vals[2],vals[2]+vals[0]-vals[1]]


def _typed_node(n,parents,nodes,states,at):
    kind=n["kind"];d=n["data"]
    if kind==SOURCE:
        if not n["valid"]:return _out("unresolved","snapshot_hash_mismatch_or_missing")
        return _out("supported","verified_current_archive") if n["active"] else _out("unavailable","source_inactive_at_cutoff")
    if kind=="ExpertReview":return _out("historical_record","attributed_review_event")
    if kind not in {"ClaimVersion","ParameterBinding","ClinicalCohort","Calculation","Decision"}:
        return _out("unresolved","unknown_node_kind")
    problem=_declared(n,parents)
    if problem:return _out("unresolved",problem)
    if any(e["semantics"]=="unverified_semantics" for e in parents):return _out("unresolved","unknown_edge_semantics")
    required=[e for e in parents if e["semantics"].startswith("required_")]
    issue=_required(required,states)
    if issue:return issue
    if kind=="ClaimVersion":
        if (d.get("valid_from") and at<chain.iso(d["valid_from"])) or (d.get("valid_to") and at>=chain.iso(d["valid_to"])):
            return _out("unavailable","outside_claim_validity")
        if any(e["semantics"]=="refuting_context" and states.get(e["parent"],{}).get("effective_state") in GOOD for e in parents):
            return _out("unresolved","active_refutation_requires_review")
        support=[e["parent"] for e in parents if e["relation"]=="support"]
        qualified=[p for p in support if p in nodes and states[p]["effective_state"] in GOOD and _entails(n,nodes[p])]
        if qualified:return _out("conditional" if n["recorded"]["state"]=="conditional" else "supported","entailed_by_active_alternative",qualified)
        if not support:return _out("unresolved","support_not_declared")
        if all(states.get(p,{}).get("effective_state")=="unavailable" for p in support):
            return _out("unavailable","all_supports_unavailable")
        return _out("unresolved","no_entailed_scoped_support")
    if kind=="ClinicalCohort":
        if d.get("interpretation")=="operator_assumption" and _cohort(d) is not None:return _out("conditional","declared_operator_cohort")
        return _out("unresolved","cohort_assumptions_incomplete")
    if kind=="ParameterBinding":
        target=d.get("target");bk=d.get("kind");unit=d.get("unit");value=d.get("value")
        if target not in chain.PARAM_UNITS or unit!=chain.PARAM_UNITS[target]:return _out("unresolved","binding_unit_or_target_unknown")
        if bk=="derived_interval":
            if len(required)!=1:return _out("unresolved","cohort_input_missing")
            parent=nodes[required[0]["parent"]]
            if parent["kind"]!="ClinicalCohort" or _cohort(parent["data"])!=value or parent["data"].get("counts")!=d.get("counts") or parent["data"].get("year")!=d.get("year") or target!="eligible":
                return _out("unresolved","cohort_binding_mismatch")
            return _out("conditional","conditional_identification_interval")
        if type(value) not in (int,float) or not 0<=value<float("inf") or (target in {"access","share"} and value>1):
            return _out("unresolved","invalid_binding_value")
        if bk=="assumption" and all(e["relation"]=="context_for_assumption" for e in required):
            return _out("conditional","attributed_parameter_assumption")
        if bk=="exact" and len(required)==1 and required[0]["relation"]=="derived_from":
            parent=nodes[required[0]["parent"]];f=parent["data"].get("fact",{})
            if parent["kind"]=="ClaimVersion" and f==dict(metric=target,unit=unit,value=value,scope=d.get("scope")):
                return _out("supported","exact_binding_matches_admitted_claim")
        return _out("unresolved","binding_semantics_incomplete")
    if kind=="Calculation":
        inputs=d.get("inputs");pin=d.get("method_pin")
        if not isinstance(inputs,dict) or sha(dump(inputs).encode())!=d.get("input_hash") or not isinstance(pin,dict) or pin!=chain.method_pin():
            return _out("unresolved","calculation_input_or_method_pin_unverified")
        if not isinstance(d.get("result_hash"),str) or not re.fullmatch(r"[a-f0-9]{64}",d["result_hash"]):
            return _out("unresolved","calculation_result_version_missing")
        bound=set()
        for e in required:
            if e["relation"]!="derived_from":continue
            b=nodes[e["parent"]]["data"];target=b.get("target")
            if target in bound:return _out("unresolved","duplicate_binding_target")
            bound.add(target)
            if b.get("assessment_scope") and b["assessment_scope"]!=d.get("assessment_scope"):return _out("unresolved","binding_scope_mismatch")
            if b.get("kind")=="derived_interval":
                ct=b["counts"]
                expected={"case_id":"C","population":ct["total"],"tested":ct["tested"],"positive":ct["positive"],"start_year":b["year"]}
            else:expected={target:b.get("value")}
            if any(k not in inputs or inputs[k]!=v for k,v in expected.items()):return _out("unresolved","bound_input_mismatch")
        # Replay the installed, pinned operator scenario, never substitute new scientific inputs.
        from economics_ext import economic_case
        replay=economic_case(inputs)
        digest=sha(dump(replay).encode())
        if digest!=d["result_hash"] or dump(replay.get("summary"))!=dump(d.get("summary")):
            return _out("unresolved","stored_calculation_does_not_match_pinned_replay")
        out=_out("conditional","pinned_conditional_calculation_replayed")
        out["replayed_result_hash"]=digest
        return out
    if len(required)!=1 or required[0]["relation"]!="informs":return _out("unresolved","decision_calculation_missing")
    calc=nodes[required[0]["parent"]]["data"]
    if calc.get("assessment_scope") and calc["assessment_scope"]!=d.get("assessment_scope"):
        return _out("unresolved","decision_scope_mismatch")
    if d.get("expert_status")!="operator_review_recorded":return _out("unresolved","decision_attribution_missing")
    return _out("conditional","stored_operator_decision_dependencies_available")


def _evaluate(k,nodes,incoming,states,withdrawn,at):
    n=nodes[k]
    if k in withdrawn:return _out("unavailable","counterfactual_withdrawal")
    try:
        out=_typed_node(n,incoming[k],nodes,states,at)
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
        out=_out("unresolved","invalid_archived_contract")
    actual=n["recorded"]["state"]
    if n["kind"]!=SOURCE and n["kind"]!="ExpertReview":
        if actual in TERMINAL:
            out["effective_state"]="unavailable";out["reasons"].append("stored_state_blocks_reuse")
        elif actual not in {"accepted","conditional"}:
            out["effective_state"]="unresolved";out["reasons"].append("unadmitted_record")
        elif actual=="conditional" and out["effective_state"]=="supported":
            out["effective_state"]="conditional"
    return out


def _reach(ids,children):
    result=set(ids);q=deque(ids)
    while q:
        for child in children[q.popleft()]:
            if child not in result:result.add(child);q.append(child)
    return result


def _evaluate_all(seq,cycles,nodes,incoming,at,withdrawn=(),cache=None,selected=None):
    out={} if cache is None else dict(cache)
    for k in seq:
        if selected is None or k in selected:out[k]=_evaluate(k,nodes,incoming,out,withdrawn,at)
    for k in cycles:out[k]=_out("unresolved","cyclic_or_dependent_graph")
    return out


def _competitor(c,aid,event,at):
    if not isinstance(event,dict) or set(event)!={"type","asset_id","source_id","baseline"} or event.get("type")!="new_competitor":
        raise ValueError("Нарушена схема события конкурента")
    other,source=event["asset_id"],event["source_id"]
    if not isinstance(other,str) or not other or other==aid or not isinstance(source,str) or not source.startswith("s:"):
        raise ValueError("Требуется независимый архивный источник другого досье")
    start=chain.iso(event["baseline"])
    if start>=at:raise ValueError("Исходный срез должен предшествовать событию")
    row=c.execute("SELECT id,url,captured FROM observation WHERE id=? AND asset=? AND source='ClinicalTrials.gov' AND captured<=?",
                  (source[2:],other,at)).fetchone()
    if not row:raise KeyError("Версия публичной записи отсутствует")
    url=row["url"];m=re.fullmatch(r"https://clinicaltrials\.gov/study/(NCT[0-9]{8})",url)
    if not m:raise ValueError("Неподтверждённый адрес источника")
    from protocol_space import protocol_profile
    pub=protocol_profile(c,other,dict(as_of=at,study_id=m[1]))
    if pub["status"]!="protocol_documented" or pub["provenance"][0]["id"]!=row["id"]:
        raise ValueError("Неподтверждённая или снятая версия исследования")
    prior=c.execute("SELECT MIN(captured) FROM observation WHERE url=? AND source='ClinicalTrials.gov'",(url,)).fetchone()[0]
    if not prior or chain.iso(prior)<=start:raise ValueError("Исследование уже присутствовало в базовом срезе")
    return dict(type="new_competitor",basis="newly_archived_protocol_operator_hypothesis",source_id=source,asset_id=other,
                study_id=m[1],url=url,hash=pub["provenance"][0]["hash"],baseline=start,first_captured=prior,
                clinical_overlap="unverified",economic_effect=None)


def _inspect(c,body):
    if not isinstance(body,dict) or set(body)-{"asset_id","as_of","node_id","intervention","withdraw_ids","event"}:
        raise ValueError("Неизвестный параметр проверки зависимостей")
    aid=body.get("asset_id")
    if not isinstance(aid,str) or not aid or len(aid)>240:raise ValueError("Укажите досье")
    at=chain.iso(body["as_of"]) if body.get("as_of") else now()
    mode=body.get("intervention","none");focus=body.get("node_id")
    ids=body.get("withdraw_ids",[])
    if mode not in ("none","withdraw") or not isinstance(ids,list) or len(ids)>32 or any(not isinstance(i,str) for i in ids):
        raise ValueError("Недопустимое вмешательство")
    if mode=="none" and ids:raise ValueError("Отзыв требуется указать явно")
    if mode=="withdraw" and body.get("event") is not None:raise ValueError("Проверяйте типы вмешательства раздельно")
    if mode=="withdraw" and not ids and not focus:raise ValueError("Укажите узел отзыва")
    if focus is not None and (not isinstance(focus,str) or len(focus)>240):raise ValueError("Недопустимый узел")
    withdrawn=set(ids or ([focus] if mode=="withdraw" else []))
    nodes,edges,flags=_load(c,aid,at)
    if any(x not in nodes for x in withdrawn) or (focus and focus not in nodes):raise KeyError("Узел отсутствует в срезе выбранного досье")
    event=_competitor(c,aid,body["event"],at) if "event" in body else None
    if event:flags.add(("new_competitor_relation_not_declared",event["source_id"]))
    seq,children,incoming,cycles=_order(nodes,edges)
    for k in cycles:flags.add(("cyclic_or_dependent_graph",k))
    actual=_evaluate_all(seq,cycles,nodes,incoming,at)
    surfaced=[];decisions=set()
    for k,n in nodes.items():
        state=actual[k]
        if state["dependency_state"]=="unresolved":flags.add((state["reasons"][0],k))
        if n["kind"]=="Decision":decisions.add(k)
        row=dict(id=k,kind=n["kind"],label=n["label"],recorded=n["recorded"],**state)
        if n["kind"]==SOURCE:row["source"]=n["source"]
        surfaced.append(row)
    retained=[];changed=[];counter=None
    targeted_count=full_count=0;agreement=None
    if mode=="withdraw":
        same_bytes={nodes[k]["source"]["hash"] for k in withdrawn if nodes[k]["kind"]==SOURCE}
        duplicates={k for k,n in nodes.items() if n["kind"]==SOURCE and n["source"]["hash"] in same_bytes}-withdrawn
        requested_withdrawals=sorted(withdrawn)
        withdrawn=withdrawn|duplicates
        dependents=defaultdict(set)
        for e in edges:
            if e["semantics"] not in SKIP:dependents[e["parent"]].add(e["child"])
        visited=_reach(withdrawn,dependents)
        for k in withdrawn:
            if nodes[k]["kind"]==SOURCE and not children[k]:flags.add(("source_without_declared_consumers",k))
        trial=_evaluate_all(seq,cycles,nodes,incoming,at,withdrawn,actual,visited)
        full=_evaluate_all(seq,cycles,nodes,incoming,at,withdrawn)
        targeted_count=len(visited);full_count=len(nodes)
        for k,r in full.items():
            previous=actual[k]
            if r["dependency_state"]=="unresolved":flags.add((r["reasons"][0],k))
            if previous["effective_state"]!=r["effective_state"] or previous["dependency_state"]!=r["dependency_state"]:
                changed.append(dict(id=k,kind=nodes[k]["kind"],actual=previous["effective_state"],counterfactual=r["effective_state"],
                                    actual_dependency=previous["dependency_state"],counterfactual_dependency=r["dependency_state"],reasons=r["reasons"]))
            if r["admissible_supports"] and set(previous["admissible_supports"])-set(r["admissible_supports"]):
                retained.append(dict(id=k,remaining=r["admissible_supports"]))
        if trial!=full:flags.add(("incremental_full_divergence",aid))
        agreement=trial==full if not flags else None
        counter=dict(withdrawn=requested_withdrawals,co_withdrawn_duplicate_sources=sorted(duplicates),affected=changed,decisions=[r for r in changed if r["id"] in decisions],
                     reachable=sorted(visited),retained_alternatives=retained,stored_graph_mutated=False)
    status="full_recheck_required" if flags else "matched_full_dependencies" if mode=="withdraw" else "observed_only"
    reasons=[dict(code=code,node=k) for code,k in sorted(flags)]
    return dict(schema=VERSION,asset_id=aid,as_of=at,selected_id=focus,event=event,
                mode="new_competitor_review" if event else "counterfactual_withdraw" if mode=="withdraw" else "observed",
                nodes=surfaced,edges=edges,counterfactual=counter,comparison=dict(status=status,matching_states=agreement,
                scope="declared_dependencies_of_one_dated_dossier",full_recheck_reasons=reasons,targeted_evaluations=targeted_count,
                full_evaluations=full_count,decisions_requiring_full_recheck=sorted(decisions) if flags else []),
                summary=dict(node_count=len(nodes),edge_count=len(edges),observed_decisions=len(decisions),
                    empirical_effect="not_evaluated",verified_conditional_calculations=sum("replayed_result_hash" in s for s in actual.values()),
                    stored_graph_mutated=False))


def inspect(c,body):
    started=not c.in_transaction
    if started:c.execute("BEGIN")
    try:return _inspect(c,body)
    finally:
        if started:c.rollback()


def impact(body):
    with db() as c:return inspect(c,body)
