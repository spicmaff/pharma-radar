"""Exact-protocol publication recovery. Reuse guarded primary-source parser.
A published observation is not automatically an independent trial or a utility score.
"""
import os,re,time,json
from pathlib import Path
from collections import defaultdict
import semantic_query as sq
import publication_evidence_runtime as pr
import clinical_intelligence as ci
from universal_warehouse import ROOT
from retrieval_coverage.transport import atomic_json

def cached(nct,cutoff):
    root=ROOT/"universal_publications"
    locator=root/(nct+".json")
    if not locator.is_file():return None
    try:
        index=json.loads(locator.read_text())
        for sha in index.get("snapshots",[])[:8]:
            if not isinstance(sha,str) or not re.fullmatch(r"[a-f0-9]{64}",sha):continue
            f=root/(sha+".json")
            if not f.is_file() or f.stat().st_size>2*pr.MAX_BYTES:continue
            envelope=json.loads(f.read_text())
            if envelope.get("sha256")!=sha or envelope.get("captured_at","9999")[:10]>cutoff:continue
            pr._load(envelope)
            return envelope
    except (OSError,ValueError,TypeError,KeyError):pass
    return None

def remember(nct,envelope):
    root=ROOT/"universal_publications"
    locator=root/(nct+".json")
    previous=json.loads(locator.read_text()).get("snapshots",[]) if locator.is_file() else []
    atomic_json(locator,{"nct":nct,"snapshots":list(dict.fromkeys([envelope["sha256"],*previous]))[:8]})

def recover(g,scope,*,network=False):
    result={"status":"not_applicable","attempts":[],"contracts":[],"accepted_articles":0,"calculations":0,
            "limit":"Exact NCT and exact product; primary source observations remain separate from registry calculations. No pooling or utility assignment."}
    if g["kind"]!="molecule":return result
    name=g["name"]
    # Do not let a literal drug label become an unbounded query.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .()+/-]{1,80}",name):return result
    protocols={x["nct"] for x in g["protocols"]}
    candidates=defaultdict(list)
    for p in g.get("enrichment",{}).get("papers",{}).get("papers",[]):
        pmid=str(p.get("pmid",""))
        if re.fullmatch(r"[1-9][0-9]{0,8}",pmid):
            for nct in p.get("matched_ncts",[]):
                if nct in protocols and pmid not in candidates[nct]:candidates[nct].append(pmid)
    # Extra locators from exact-NCT bibliographic lane and native registry citations.
    # A locator never authorizes an effect; the existing parser checks product/NCT.
    for block in g.get("enrichment",{}).get("nct_bibliography",[]):
        nct=block.get("nct")
        if nct not in protocols:continue
        for p in block.get("papers",[]):
            pmid=str(p.get("pmid",""))
            if re.fullmatch(r"[1-9][0-9]{0,8}",pmid) and pmid not in candidates[nct]:candidates[nct].append(pmid)
    for p in g.get("publications",[]):
        nct=p.get("nct");pmid=str(p.get("pmid",""))
        if nct in protocols and re.fullmatch(r"[1-9][0-9]{0,8}",pmid) and pmid not in candidates[nct]:candidates[nct].append(pmid)
    # Archived original responses are also searchable by exact registry ID.
    for nct in sorted(protocols)[:2]:candidates.setdefault(nct,[])
    for nct,pmids in list(candidates.items())[:2]:
        if not re.fullmatch(r"NCT[0-9]{8}",nct):continue
        attempt={"nct":nct,"selected_pmids":pmids[:3]}
        result["attempts"].append(attempt)
        try:
            q=sq.compile_query(nct+" "+name,today=scope["as_of"],use_model=False)
            r=q.get("retrieval",{})
            if q.get("status")!="admitted" or r.get("identifiers")!=[nct] or [x.casefold() for x in r.get("products",[])]!=[name.casefold()]:
                attempt["status"]="exact_compiler_scope_unavailable";continue
            envelope=cached(nct,scope["as_of"])
            attempt["cache_hit"]=bool(envelope)
            if not envelope:envelope=pr._archived_publication(pmids[:3],nct,set(),limit=3)
            if envelope and envelope.get("captured_at","9999")[:10]>scope["as_of"]:envelope=None
            if not envelope and network and pmids:
                envelope=pr._fetch(str(ROOT),tuple(pmids[:3]),int(time.time()//3600))
            if not envelope or envelope.get("captured_at","9999")[:10]>scope["as_of"]:
                attempt["status"]="primary_source_unavailable";continue
            parsed=pr.extract_publications([envelope],q)
            chosen=[a for a in parsed["accepted"] if a["record"].get("source_ncts")==[nct] and a["record"].get("name","").casefold().strip()==name.casefold().strip()]
            if not chosen and network and pmids:
                new=[x for x in pmids if x not in envelope.get("requested_pmids",[])][:3]
                if new:
                    attempt["fallback_pmids"]=new
                    envelope=pr._fetch(str(ROOT),tuple(new),int(time.time()//3600))
                    parsed=pr.extract_publications([envelope],q)
                    chosen=[a for a in parsed["accepted"] if a["record"].get("source_ncts")==[nct] and a["record"].get("name","").casefold().strip()==name.casefold().strip()]
            attempt.update(status="source_parsed",held=[{"pmid":x.get("pmid"),"reason":x.get("reason")} for x in parsed["held"]],accepted=[a["pmid"] for a in chosen],snapshot_sha256=envelope["sha256"])
            # Preserve the original source for replay. Archive hash is computed by legacy parser.
            out=ROOT/"universal_publications"/(envelope["sha256"]+".json")
            out.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            if not out.exists():atomic_json(out,envelope)
            if not chosen:continue
            contract=ci._base(g["id"],scope["as_of"],{"studies":[]})
            for a in chosen:
                contract["claims"].extend(pr._claims(a,g["id"]))
                contract["assessments"]["studies"].append({"study":"PMID:"+a["pmid"],"source_type":"primary_publication","snapshot_sha256":a["snapshot_sha256"],"population":a["population"],"independence":"not_established","risk_of_bias":"not_independently_assessed"})
            ci._compute_observations(contract)
            contract=ci._finish(contract)
            check=ci.validate_contract(contract)
            if not check.get("valid"):
                attempt.update(status="contract_rejected",errors=check.get("errors",[]));continue
            remember(nct,envelope)
            result["contracts"].append({"nct":nct,"pmids":[a["pmid"] for a in chosen],"snapshot_sha256":envelope["sha256"],"contract":contract})
            result["accepted_articles"]+=len(chosen)
            result["calculations"]+=sum(x.get("status")=="calculated" for x in contract["calculations"])
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as e:
            attempt.update(status="source_or_method_unavailable",reason=type(e).__name__+": "+str(e)[:150])
    result["status"]="source_observations_recovered" if result["contracts"] else "attempted_no_admissible_source"
    return result
