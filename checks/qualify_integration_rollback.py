"""Qualify actual main -> candidate -> main readers on disposable private copies.

No deployment, service control, checkout, archive resealing or model inference.
The strict CLI requires a sealed candidate and completed integration-cycle data.
"""
from __future__ import annotations
import argparse
import ast
from collections import Counter
from contextlib import closing, ExitStack
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[1]
CYCLE=ROOT.parent
BASELINE="2a92410"
EXTENSIONS=("quantitative_analysis","research_plan","clinical_intelligence","commercial","unified_decision",
            "science_runtime","scientific_tool_results","observation_inventory","orchestra","normalization",
            "semantic_scope","integration_research","semantic_candidate_scope","publication_evidence","regulatory_evidence",
            "lab_runtime","agent_research","publication_reading_context","decision_forecast","decision_forecast_inputs")
ARCHIVES=("questions","question-replays","decisions-v5","relay15","source-index","candidate-deepening-v1")
IMMUTABLE=set(("revision event run members study asset snapshot observation portfolio_version "
 "rk_run rk_branch rk_task rk_event rk_command science_receipt expert_request expert_event expert_receipt "
 "linked_portfolio_version screening_audit screening_judgment screening_assignment screening_verified "
 "ob_capture radar_work_notes ru_market_receipt dossier_export knowledge_node knowledge_edge "
 "knowledge_state knowledge_source_state").split())
TERMINAL={"done","partial","error","failed","cancelled","needs_clarification","unsupported"}

def require(ok,message):
    if not ok: raise RuntimeError(message)

def stamp():return datetime.now(timezone.utc).isoformat()
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
def read(path):return json.loads(Path(path).read_bytes())
def git(*args):
    return subprocess.check_output(["git","-C",str(ROOT),*args],text=True,stderr=subprocess.STDOUT).strip()

def checked_paths(data,out):
    runtime=(CYCLE/"runtime").resolve(); allowed=runtime/"rollback"
    source=Path(data).resolve(); target=Path(out).resolve()
    require(source.is_dir() and source.is_relative_to(runtime) and source!=runtime,
            "Input must be one private dataset under this integration cycle/runtime.")
    require(target.is_relative_to(allowed) and target!=allowed and not target.exists(),
            "Use a new private output below this cycle/runtime/rollback.")
    require(not source.is_relative_to(target) and not target.is_relative_to(source),
            "Input and output trees must not overlap.")
    for item in source.rglob("*"):
        require(not item.is_symlink(),"Input contains a symlink; materialize an explicitly reviewed private copy.")
    return source,target

def archive_manifest(data):
    return {str(p.relative_to(data)):digest(p) for name in ARCHIVES
            if (data/name).is_dir() for p in sorted((data/name).rglob("*"))
            if p.is_file() and p.suffix not in {".tmp",".lock"}}

def databases(data):
    return {str(p.relative_to(data)):p for p in sorted(data.rglob("*"))
            if p.is_file() and p.suffix in {".sqlite",".sqlite3",".db"}}

def db_backup(source,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as old, closing(sqlite3.connect(target)) as new:
        old.backup(new)
        require(new.execute("PRAGMA quick_check").fetchall()==[("ok",)],"SQLite backup integrity failed.")

def snapshot_data(source,target):
    before=archive_manifest(source)
    target.mkdir(parents=True,exist_ok=False)
    sql=databases(source)
    for path in sorted(source.rglob("*")):
        require(not path.is_symlink(),"Symlink appeared during snapshot.")
        rel=path.relative_to(source)
        if path.is_dir():(target/rel).mkdir(parents=True,exist_ok=True);continue
        if str(rel) in sql or path.name=="operator.token" or path.suffix in {".tmp",".lock",".pid"} or path.name.endswith(("-wal","-shm")):continue
        shutil.copy2(path,target/rel)
    for rel,path in sql.items():db_backup(path,target/rel)
    require(archive_manifest(target)==before and archive_manifest(source)==before,"Source archives changed during copying.")
    return before

def completed_inventory(data,candidate_version=None,require_cards=True):
    queries=[]; releases=[]; cards=[]; older=[]
    for path in sorted((data/"questions").glob("*.json")):
        require(re.fullmatch(r"[a-f0-9]{32}",path.stem),"Invalid saved query filename.")
        obj=read(path)
        require(obj.get("id")==path.stem and obj.get("state") in TERMINAL,"Source query is unfinished or inconsistent.")
        queries.append(path.stem)
    for path in sorted((data/"decisions-v5").glob("*/status.json")):
        obj=read(path);ident=path.parent.name
        require(re.fullmatch(r"[a-f0-9]{32}",ident),"Invalid release directory.")
        require(obj.get("state") in {"done","partial","error","cancelled","failed"},"Source dossier job is unfinished.")
        if obj.get("state") not in {"done","partial"}:continue
        rows=obj.get("rows") or [];keys=[row["key"] for row in rows]
        require(len(keys)==len(set(keys)) and obj.get("done")==len(keys),"Dossier count/key mismatch.")
        require(all(re.fullmatch(r"[a-f0-9]{18}",key) for key in keys),"Invalid dossier key.")
        files={p.stem for p in path.parent.glob("*.json") if re.fullmatch(r"[a-f0-9]{18}",p.stem)}
        require(files==set(keys),"Completed release contains missing or unindexed cards.")
        require(ident in queries,"Dossier release has no saved query.")
        chosen=candidate_version is None or obj.get("version")==candidate_version
        (releases if chosen else older).append(ident)
        if chosen:
            for key in keys:
                card=read(path.parent/(key+".json"))
                require(card.get("key")==key,"Dossier identity mismatch.")
                cards.append(str((path.parent/(key+".json")).relative_to(data)))
    jobs=data/"jobs.sqlite"
    if jobs.exists():
        with closing(sqlite3.connect(jobs.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            queue_tables=sorted(tables.intersection({'job','jobs'}))
            require(queue_tables,"Unknown private job database schema; terminal state cannot be established.")
            for table in queue_tables:
                # The current Scheduler uses job; a legacy jobs table may coexist.
                # Any unknown/NULL/nonterminal state in either blocks snapshotting.
                active=db.execute("SELECT COUNT(*) FROM "+table+
                    " WHERE status IS NULL OR status NOT IN ('done','cancelled','failed')").fetchone()[0]
                require(active==0,"Private job queue is not terminal; wait before qualification ("+table+").")
    if require_cards:require(cards,"No completed candidate dossiers; empty data cannot qualify rollback.")
    return dict(queries=queries,releases=releases,cards=cards,older_releases_not_claimed=older)

def extract_revision(revision,directory):
    directory.mkdir(parents=True,exist_ok=False)
    raw=subprocess.check_output(["git","-C",str(ROOT),"archive","--format=tar",revision])
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for member in archive.getmembers():
            target=(directory/member.name).resolve()
            require(target.is_relative_to(directory.resolve()) and not member.issym() and not member.islnk(),
                    "Git archive contains an unsafe path or link.")
            require(member.isfile() or member.isdir(),"Unsupported archive member.")
        archive.extractall(directory,filter="data")
    return {"revision":revision,"archive_sha256":hashlib.sha256(raw).hexdigest(),
            "files":sum(p.is_file() for p in directory.rglob("*"))}

def definition(path,name):
    tree=ast.parse(path.read_text())
    return next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==name)

def ast_compatibility(baseline,candidate):
    old=definition(baseline/"decision_hub.py","trace");new=definition(candidate/"decision_hub.py","trace")
    dump=lambda nodes:ast.dump(ast.Module(body=nodes,type_ignores=[]),include_attributes=False)
    prefix=dump(old.body[:-1])==dump(new.body[:len(old.body)-1])
    result=dict(baseline_trace_ast_sha256=hashlib.sha256(ast.dump(old,include_attributes=False).encode()).hexdigest(),
                baseline_core_prefix_preserved=prefix,
                return_contract_preserved=ast.dump(old.body[-1])==ast.dump(new.body[-1]),
                baseline_extension_names=sorted(set(EXTENSIONS)&{n.value for n in ast.walk(old) if isinstance(n,ast.Constant) and isinstance(n.value,str)}))
    require(prefix and result["return_contract_preserved"] and not result["baseline_extension_names"],"Baseline core AST compatibility failed.")
    return result

def version(repo):
    tree=ast.parse((repo/"decision_hub.py").read_text())
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="VERSION" for t in node.targets):
            return ast.literal_eval(node.value)
    raise RuntimeError("Missing decision_hub.VERSION.")

def quoted(value):return '"'+value.replace('"','""')+'"'
def row_token(row):
    values=[{"bytes":value.hex()} if isinstance(value,bytes) else value for value in row]
    return hashlib.sha256(json.dumps(values,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def sqlite_history(originals,current):
    result={};now_dbs=databases(current)
    for rel,old_path in databases(originals).items():
        target=now_dbs.get(rel);require(target is not None,"SQLite database disappeared: "+rel)
        with closing(sqlite3.connect(old_path.resolve().as_uri()+"?mode=ro",uri=True)) as old, closing(sqlite3.connect(target.resolve().as_uri()+"?mode=ro",uri=True)) as now:
            require(old.execute("PRAGMA quick_check").fetchall()==[("ok",)] and now.execute("PRAGMA quick_check").fetchall()==[("ok",)],"SQLite integrity failure.")
            old_tables={r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            now_tables={r[0] for r in now.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            tables={}
            for name in sorted(old_tables):
                require(name in now_tables,"SQLite table disappeared: "+rel+":"+name)
                cols=[r[1] for r in old.execute("PRAGMA table_info("+quoted(name)+")")]
                new_cols={r[1] for r in now.execute("PRAGMA table_info("+quoted(name)+")")}
                require(set(cols)<=new_cols,"SQLite history columns disappeared.")
                projection=",".join(map(quoted,cols))
                prior=list(old.execute("SELECT "+projection+" FROM "+quoted(name)))
                after=list(now.execute("SELECT "+projection+" FROM "+quoted(name)))
                protected=name in IMMUTABLE or rel!="radar.sqlite3"
                missing=sum((Counter(map(row_token,prior))-Counter(map(row_token,after))).values()) if protected else None
                tables[name]=dict(before=len(prior),after=len(after),protected=protected,missing_or_changed=missing)
                require(len(after)>=len(prior) and (missing in (None,0)),"SQLite history changed: "+rel+":"+name)
            result[rel]=dict(integrity=True,tables=tables)
    return dict(preserved=True,databases=result,new_databases=sorted(set(now_dbs)-set(databases(originals))))

def worker(code,data,inventory_path,output,strong):
    """Actual code entry points with networking, subprocesses and resealing denied."""
    from unittest.mock import patch
    code=Path(code).resolve();data=Path(data).resolve()
    sys.path.insert(0,str(code));os.chdir(code)
    os.environ.update(RADAR_DATA=str(data),RADAR_FACTORY=str(data/"private-factory"),
        RADAR_PLAN=str(data/"private-plan"),RADAR_AUTO_RUN="0",RADAR_LOCAL_DIR=str(data/"no-model"),
        RADAR_LOCAL_RUNTIME=str(data/"no-model"),RADAR_RESEARCH_NETWORK="0",RADAR_SEMANTIC_MODELS="0")
    denied=[]
    def no_network(*args,**kwargs):
        denied.append("network")
        raise AssertionError("Rollback replay attempted network I/O.")
    def no_process(*args,**kwargs):
        denied.append("subprocess")
        raise AssertionError("Rollback replay attempted a subprocess.")
    response=dict(valid=False,started=stamp(),strong_binding=strong,reads=[],network_attempts=0)
    try:
        with ExitStack() as stack:
            stack.enter_context(patch("socket.socket.connect",side_effect=no_network))
            stack.enter_context(patch("httpx.get",side_effect=no_network))
            stack.enter_context(patch("urllib.request.OpenerDirector.open",side_effect=no_network))
            stack.enter_context(patch("subprocess.Popen",side_effect=no_process))
            import server,store,decision_hub as hub,decision_audit,query_engine
            from quality_check import digest as content_digest
            require(Path(store.__file__).resolve().parent==code and Path(hub.__file__).resolve().parent==code,"Worker imported wrong source.")
            # Tailscale discovery is irrelevant to a private, non-listening reader.
            stack.enter_context(patch.object(server,"ts",side_effect=OSError("private rollback copy")))
            server.setup()
            response["startup"]={"entrypoint":"server.setup","catalog":server.public_state()["counts"],
                                 "network_identity":"disabled","background_workers":"not_started"}
            selected=read(inventory_path)
            for ident in selected["queries"]:
                query=query_engine.read(ident)
                require(query["id"]==ident,"Saved query cannot be read.")
            response["query_count"]=len(selected["queries"])
            if strong:
                require(tuple(hub.RESEARCH_TRACE_FIELDS)==EXTENSIONS,"Unexpected extension binding contract.")
                stack.enter_context(patch.object(hub,"seal_research_trace",
                    side_effect=AssertionError("Rollback may not reseal archived cards.")))
            for rel in selected["cards"]:
                path=data/rel;raw=path.read_bytes();card=json.loads(raw);before=deepcopy(card)
                require(hub.trace(card)==card["trace"],"Actual baseline/candidate core trace differs.")
                view=decision_audit.replay(card)
                require(card==before and path.read_bytes()==raw,"Replay mutated source card.")
                extensions=[key for key in EXTENSIONS if key in card]
                rejected=[]
                if strong:
                    nodes=[dict(id=key,hash=content_digest(card[key])) for key in extensions]
                    schema=card["research_trace"]["schema"]
                    require(schema in {"decision-research-trace/1","decision-research-trace/2"},"Unknown research trace schema.")
                    binding={"schema":schema,"nodes":nodes}
                    require(extensions and card["evidence"].get("research_trace_binding")==binding,"Missing strong research binding.")
                    require(card["research_trace"]["nodes"]==nodes and card["research_trace"]["core_hash"]==card["trace"]["hash"],"Supplement binding differs.")
                    require(card["policy"].get("evidence_hash")==content_digest(card["evidence"]),"Policy evidence binding differs.")
                    for key in extensions:
                        bad=deepcopy(card);bad[key]={"rollback_tamper_control":True}
                        try:decision_audit.replay(bad)
                        except ValueError:rejected.append(key)
                        else:raise RuntimeError("Changed extension was accepted: "+key)
                served=hub.readpath(path)
                require(path.read_bytes()==raw,"Readpath changed archived card.")
                require(served["key"]==card["key"],"Readpath lost dossier identity.")
                response["reads"].append(dict(path=rel,source_sha256=hashlib.sha256(raw).hexdigest(),
                    core_hash=card["trace"]["hash"],view_hash=content_digest(view),extensions=extensions,
                    tamper_rejected=rejected))
            for ident in selected["releases"]:
                report=hub.dispatch("report",{"id":ident})
                require(len(report["cards"])==report["status"]["done"],"Actual report reader lost cards.")
            response["code_version"]=hub.VERSION
            response["valid"]=not denied
    except BaseException as exc:
        response["error"]={"type":type(exc).__name__,"message":str(exc)}
    response.update(finished=stamp(),network_attempts=denied.count("network"),subprocess_attempts=denied.count("subprocess"))
    save(output,response)
    return response

def run_phase(code,data,inventory,out,label,strong,python=None,timeout=180):
    result=out/(label+".json");log=out/(label+".log")
    env={k:v for k,v in os.environ.items() if k in {"PATH","LANG","HOME","LD_LIBRARY_PATH"}}
    env.update(PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",TMPDIR=str(out/"tmp"))
    cmd=[str(python or sys.executable),"-B",str(Path(__file__).resolve()),"--worker","--code",str(code),
         "--copy-data",str(data),"--inventory",str(inventory),"--worker-output",str(result)]
    if strong:cmd.append("--strong")
    with log.open("xb") as stream:
        completed=subprocess.run(cmd,cwd=code,env=env,stdout=stream,stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL,timeout=timeout,check=False)
    require(result.exists(),"Rollback worker produced no receipt; inspect "+str(log))
    receipt=read(result);receipt["exit_code"]=completed.returncode
    require(completed.returncode==0 and receipt["valid"],"Rollback phase failed: "+label+"; "+str(receipt.get("error")))
    return receipt

def qualify(args):
    source,out=checked_paths(args.data,args.out)
    candidate=args.candidate_sha
    require(re.fullmatch(r"[a-f0-9]{40}",candidate),"Pass the full candidate SHA.")
    require(git("rev-parse","HEAD")==candidate and not git("status","--porcelain"),"Candidate is not sealed at the supplied SHA.")
    baseline=git("rev-parse",BASELINE+"^{commit}")
    require(candidate!=baseline,"Candidate and baseline must differ.")
    git("merge-base","--is-ancestor",baseline,candidate)
    os.umask(0o077);out.mkdir(parents=True,exist_ok=False);(out/"tmp").mkdir()
    receipt=dict(schema="integration-rollback/1",candidate=candidate,baseline=baseline,valid=False,
                 started=stamp(),deployment=False,systemd_used=False,git_checkout_used=False,phases={})
    save(out/"receipt.json",receipt)
    before=archive_manifest(source)
    try:
        baseline_code=out/"code-baseline";candidate_code=out/"code-candidate"
        receipt["source_archives"]={"baseline":extract_revision(baseline,baseline_code),"candidate":extract_revision(candidate,candidate_code)}
        receipt["ast"]=ast_compatibility(baseline_code,candidate_code)
        inventory=completed_inventory(source,version(candidate_code))
        save(out/"inventory.json",inventory)
        data=out/"data";snapshot_data(source,data)
        originals=out/"sqlite-original";originals.mkdir()
        for rel,path in databases(data).items():db_backup(path,originals/rel)
        save(out/"immutable-manifest.json",before)
        receipt["input"]=dict(path=str(source),queries=len(inventory["queries"]),new_cards=len(inventory["cards"]),
                              releases=len(inventory["releases"]),older_releases_not_claimed=inventory["older_releases_not_claimed"])
        def phase(label,code,strong):
            value=run_phase(code,data,out/"inventory.json",out,label,strong,args.python,args.timeout)
            receipt["phases"][label]=value
            value["sqlite_history"]=sqlite_history(originals,data)
            require(archive_manifest(data)==before,"Copied query/card archives changed during "+label)
            save(out/"receipt.json",receipt)
        phase("baseline_before",baseline_code,False)
        try:
            phase("candidate",candidate_code,True)
        finally:
            # Even a failed candidate reader must be followed by the actual old
            # startup/reader on the same private data. No service is switched.
            phase("baseline_after",baseline_code,False)
        first=receipt["phases"]["baseline_before"]["reads"];last=receipt["phases"]["baseline_after"]["reads"]
        receipt["baseline_replay_restored"]=(first==last)
        require(receipt["baseline_replay_restored"],"Baseline replay changed after the candidate startup.")
        require(archive_manifest(source)==before,"Input archives changed; qualification is not reproducible.")
        receipt["input_sqlite_history"]=sqlite_history(originals,source)
        require(git("rev-parse","HEAD")==candidate and not git("status","--porcelain"),"Candidate source changed during qualification.")
        receipt["immutable_files_preserved"]=len(before)
        receipt["valid"]=True
    except BaseException as exc:
        receipt["error"]=dict(type=type(exc).__name__,message=str(exc))
    receipt["finished"]=stamp();save(out/"receipt.json",receipt)
    print(json.dumps({k:receipt.get(k) for k in ("candidate","baseline","valid","immutable_files_preserved","error")},ensure_ascii=False),flush=True)
    return 0 if receipt["valid"] else 1

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data",type=Path);cli.add_argument("--out",type=Path);cli.add_argument("--candidate-sha")
    cli.add_argument("--python",type=Path,default=Path(sys.executable));cli.add_argument("--timeout",type=int,default=180)
    cli.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    cli.add_argument("--code",type=Path,help=argparse.SUPPRESS);cli.add_argument("--copy-data",type=Path,help=argparse.SUPPRESS)
    cli.add_argument("--inventory",type=Path,help=argparse.SUPPRESS);cli.add_argument("--worker-output",type=Path,help=argparse.SUPPRESS)
    cli.add_argument("--strong",action="store_true",help=argparse.SUPPRESS)
    args=cli.parse_args(argv)
    if args.worker:
        require(all(v is not None and v.resolve().is_relative_to((CYCLE/"runtime"/"rollback").resolve())
                    for v in (args.copy_data,args.inventory,args.worker_output)),"Worker paths must belong to this cycle/runtime/rollback.")
        require(args.code is not None and (args.code.resolve()==ROOT or args.code.resolve().is_relative_to((CYCLE/"runtime"/"rollback").resolve())),"Worker code must be a private archive or the integration fixture source.")
        result=worker(args.code,args.copy_data,args.inventory,args.worker_output,args.strong)
        return 0 if result["valid"] else 1
    if not all((args.data,args.out,args.candidate_sha)):cli.error("--data, --out and --candidate-sha are required")
    require(10<=args.timeout<=600,"Worker timeout must be 10..600 seconds.")
    return qualify(args)

if __name__=="__main__":sys.exit(main())
