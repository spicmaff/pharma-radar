"""Capture the ordinary FAST/FULL/DEEP pipeline with independent execution proof.

Use either --task FILE --out NEW_DIR for a bounded standalone capture, or --stdin
as a trusted Pro7 run-adapter command. The only task input is a participant packet;
this runner never opens the evaluator index, gold, or control files.
"""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import argparse
import contextlib
import importlib
import json
import os
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from checks.integration_validation.artifact_adapter import convert
from checks.integration_validation.runtime_audit import ExecutionObserver, audit_artifacts
from independent_validation.core import canonical, ContractError
from independent_validation.execute import _capture, _clean_environment, _resource_report, _usage, DEFAULT_MAX_OUTPUT_BYTES

def save(path,value):
    raw=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    tmp=path.with_suffix(".tmp");tmp.write_text(raw);tmp.replace(path)

RUNTIME_ENV_KEYS=("RADAR_DATA","RADAR_FACTORY","RADAR_PLAN","RADAR_LOCAL_DIR",
    "RADAR_LOCAL_RUNTIME","RADAR_MODEL_LOCK","RADAR_E5_MODEL","RADAR_E5_PYTHON",
    "RADAR_AUTO_RUN","HF_HUB_OFFLINE","TRANSFORMERS_OFFLINE","HF_HOME",
    "PYTHONDONTWRITEBYTECODE","TOKENIZERS_PARALLELISM")

def configure_runtime(args,out,env):
    """Only explicit local paths enter the cleaned child environment."""
    assets=[]
    def record(path,kind):
        if not path.exists():return
        stat=path.stat()
        row={"kind":kind,"path":str(path),"resolved_path":str(path.resolve()),
             "bytes":stat.st_size,"mtime_ns":stat.st_mtime_ns}
        # Existing product model manifests bind large weights. Stat alone is
        # deliberately not represented as a cryptographic model identity.
        if path.is_file() and stat.st_size<=2_000_000:
            row["sha256"]=sha256(path.read_bytes()).hexdigest()
        assets.append(row)
    model=getattr(args,"model_dir",None)
    e5_model=getattr(args,"e5_model",None);e5_python=getattr(args,"e5_python",None)
    lock=getattr(args,"model_lock",None)
    if bool(e5_model)!=bool(e5_python):
        raise ContractError("--e5-model and --e5-python must be supplied together")
    if model:
        model=Path(model).resolve()
        if not (model/"model.gguf").is_file():
            raise ContractError("explicit local model directory has no model.gguf")
        env["RADAR_LOCAL_DIR"]=env["RADAR_LOCAL_RUNTIME"]=str(model)
        record(model/"model.gguf","qwen_weights")
        record(model/"node_modules/node-llama-cpp/dist/index.js","qwen_runtime")
    if model or lock:
        lock=Path(lock).absolute() if lock else out/"local-model.lock"
        if lock.resolve().is_relative_to(ROOT):
            raise ContractError("model lease must be outside source tree")
        lock.parent.mkdir(parents=True,exist_ok=True)
        env["RADAR_MODEL_LOCK"]=str(lock)
    if e5_model:
        model_path=Path(e5_model).resolve()
        # Do not resolve the venv's executable symlink for execution: doing so
        # would bypass pyvenv.cfg and its isolated installed dependencies.
        python_path=Path(e5_python).absolute()
        if not model_path.is_dir() or not python_path.is_file() or not os.access(python_path,os.X_OK):
            raise ContractError("explicit E5 interpreter/model path is unavailable")
        env.update(RADAR_E5_MODEL=str(model_path),RADAR_E5_PYTHON=str(python_path),
            HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",TOKENIZERS_PARALLELISM="false")
        hf_cache=out/"huggingface-cache";hf_cache.mkdir()
        env["HF_HOME"]=str(hf_cache)
        record(python_path,"e5_interpreter")
        for name in ("config.json","tokenizer.json","sentence_bert_config.json",
                     "modules.json","model.safetensors","pytorch_model.bin"):
            record(model_path/name,"e5_asset")
    return {"schema":"integration-runtime-configuration/1",
        "environment":{key:env[key] for key in RUNTIME_ENV_KEYS if key in env},
        "model_lock_scope":"explicit_shared" if getattr(args,"model_lock",None) else "capture_private",
        "assets":assets,"configuration_is_execution_proof":False,
        "note":"Large weight stat metadata is not a SHA identity; inspect actual model invocation manifests."}

def qualification_flags(engineering_qualified,task):
    """A bounded engineering capture is not a matched-resource Pro7 study."""
    declared=task.get("budget",{}).get("max_tool_calls") is not None
    return {"engineering_qualified":bool(engineering_qualified),
        "qualified":bool(engineering_qualified) and not declared,
        "qualification_scope":"unscored_development_diagnostic" if declared else "ordinary_pipeline_engineering_only",
        "protocol_budget_status":"budget_unverified" if declared else "not_applicable_no_declared_tool_budget",
        "tool_calls":None,"tool_call_budget_enforced":False,
        "protocol_conformant":False,"scored":False}

def _worker(args):
    task_packet=json.loads(args.task.read_bytes())
    task=task_packet["task"]
    out=args.out.resolve()
    data=out/"data"
    if Path(os.environ.get("RADAR_DATA","/invalid")).resolve()!=data:
        raise ContractError("fresh worker RADAR_DATA mismatch")
    if os.environ.get("RADAR_AUTO_RUN")!="0":raise ContractError("automatic background work must be disabled")
    query={"question":task["question"],"state":"not_started"}
    report={"status":{"state":"not_started"},"cards":[]}
    states=[];failure=None
    started=time.perf_counter();before=_usage()
    deadline=started+min(args.timeout,float(task.get("budget",{}).get("wall_seconds",args.timeout)))-2
    observer=ExecutionObserver(ROOT)
    with contextlib.redirect_stdout(sys.stderr),observer:
        try:
            store=importlib.import_module("store")
            if Path(store.DATA).resolve()!=data:raise ContractError("product imported from wrong data environment")
            store.init()
            engine=importlib.import_module("query_engine")
            hub=importlib.import_module("decision_hub")
            submit_args={"question":task["question"],"speed":args.speed,"pages_full":args.pages_full}
            if task.get("as_of") is not None:submit_args["as_of"]=task["as_of"]
            submitted=engine.dispatch("submit",submit_args)
            save(out/"submitted.json",submitted)
            ident=submitted.get("id")
            if not ident:
                query=submitted
                query.setdefault("question",task["question"])
                report={"status":{"state":query.get("state",query.get("status","blocked"))},"cards":[]}
            else:
                while time.perf_counter()<deadline:
                    query=engine.dispatch("read",{"id":ident})
                    save(out/"query.json",query)
                    state=query.get("state")
                    if state in {"error","failed","cancelled","needs_clarification","unsupported"}:
                        report={"status":{"id":ident,"state":state},"cards":[]};break
                    if state in {"done","partial"}:
                        if not query.get("items"):
                            report={"status":{"id":ident,"state":"done","total":0,"done":0},"cards":[]};break
                        status=hub.dispatch("status",{"id":ident})
                        save(out/"status.json",status)
                        pair=(state,status.get("state"))
                        if not states or states[-1]["states"]!=list(pair):states.append({"states":list(pair),"seconds":time.perf_counter()-started})
                        if status.get("state") in {"done","partial"}:
                            report=hub.dispatch("report",{"id":ident});break
                        if status.get("state") in {"error","failed","cancelled"}:
                            report={"status":status,"cards":[]};break
                    time.sleep(.25)
                else:
                    failure={"type":"TimeoutError","message":"ordinary pipeline did not complete within the declared budget"}
                    try:save(out/"cancel.json",engine.dispatch("cancel",{"id":ident}))
                    except Exception as exc:save(out/"cancel-error.json",{"type":type(exc).__name__,"message":str(exc)})
                    report={"status":{"id":ident,"state":"timeout"},"cards":[]}
        except Exception as exc:
            failure={"type":type(exc).__name__,"message":str(exc)}
    required=args.require_family or (["compiler","semantic_scope","retrieval","normalization","decision"] if args.speed=="fast" else ["compiler","semantic_scope","retrieval","normalization","clinical","commercial","orchestra","decision"])
    usage=observer.report(required)
    usage["runtime_configuration"]=json.loads((out/"runtime-config.json").read_bytes())
    save(out/"query.json",query);save(out/"report.json",report);save(out/"usage.json",usage)
    audit=audit_artifacts(query,report,usage,expected_as_of=task.get("as_of"));save(out/"audit.json",audit)
    resources={"wall_seconds":time.perf_counter()-started,"cpu_seconds":None,
               "tokens_input":audit["tokens"]["input"],"tokens_output":audit["tokens"]["output"],
               "tool_calls":None,"cost":None,"max_rss_kib":None,
               "usage_note":"Python execution and persisted token observations; network tool calls and prices are not inferred."}
    answer=convert(task_packet,query,report,usage=usage,resources=resources)
    answer["execution_failure"]=failure
    save(out/"answer.json",answer)
    receipt={"schema":"integration-product-capture/1","query_id":query.get("id"),
       "speed":args.speed,"task_sha256":sha256(canonical(task_packet)).hexdigest(),
       "product_state":report.get("status",{}).get("state"),"failure":failure,
       "required_families":required,"usage_valid":usage["valid"],
       "valid":failure is None and report.get("status",{}).get("state")=="done" and bool(report.get("cards")) and audit["valid"],
       "state_transitions":states,"raw_artifacts":{p.name:sha256(p.read_bytes()).hexdigest()
          for p in (out/"query.json",out/"report.json",out/"usage.json",out/"answer.json",out/"runtime-config.json")},
       "deployment":False,"expert_quality":"not_reviewed","chatgpt_comparison":"not_run",
       "valid_scope":"ordinary_pipeline_engineering_only",
       "protocol_budget_status":qualification_flags(False,task)["protocol_budget_status"],
       "tool_calls":None,"tool_call_budget_enforced":False,"protocol_conformant":False,"scored":False}
    save(out/"receipt.json",receipt)
    print(json.dumps(answer,ensure_ascii=False,allow_nan=False))
    return 0 if failure is None else 1

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--task",type=Path)
    cli.add_argument("--out",type=Path)
    cli.add_argument("--stdin",action="store_true")
    cli.add_argument("--worker",action="store_true")
    cli.add_argument("--require-sealed",action="store_true")
    cli.add_argument("--python",type=Path,default=Path(sys.executable))
    cli.add_argument("--model-dir",type=Path)
    cli.add_argument("--model-lock",type=Path,help="Explicit shared lease path for captures using the same model")
    cli.add_argument("--e5-model",type=Path)
    cli.add_argument("--e5-python",type=Path,help="Keep the isolated venv executable path; do not resolve its symlink")
    cli.add_argument("--plan-dir",type=Path)
    cli.add_argument("--timeout",type=float,default=600)
    cli.add_argument("--speed",choices=["fast","full","deep"],default="full")
    cli.add_argument("--pages-full",action="store_true")
    cli.add_argument("--require-family",action="append",default=[])
    args=cli.parse_args(argv)
    if args.worker:return _worker(args)
    code_before=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
    dirty_before=bool(subprocess.check_output(["git","-C",str(ROOT),"status","--porcelain"],text=True).strip())
    if args.require_sealed and dirty_before:cli.error("final qualification requires a clean committed source tree")
    source_paths=sorted(ROOT.glob("*.py"))+sorted(ROOT.glob("*.mjs"))+sorted(Path(__file__).parent.rglob("*.py"))
    for folder in ("pharma_orchestra","retrieval_coverage","biomedical_normalization"):
        source_paths.extend((ROOT/folder).rglob("*.py"))
    hashes_before={str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in source_paths}
    if args.stdin:
        packet=json.load(sys.stdin)
        out=Path.cwd()/"product-capture"
    else:
        if not args.task or not args.out:cli.error("--task and --out are required outside --stdin")
        packet=json.loads(args.task.read_bytes());out=args.out.resolve()
    if not isinstance(packet,dict) or not isinstance(packet.get("task"),dict):cli.error("task-only packet required")
    if packet.get("task",{}).get("track")=="open_web" and packet.get("sources"):
        cli.error("open-web packet must not contain reference source texts")
    if out.is_relative_to(ROOT):cli.error("capture must be outside product sources")
    os.umask(0o077);out.mkdir(parents=True,exist_ok=False)
    save(out/"task.json",packet)
    save(out/"source-before.json",hashes_before)
    env=_clean_environment(out)
    for name,key in [("factory","RADAR_FACTORY"),("empty-model","RADAR_LOCAL_DIR"),
                     ("empty-plan","RADAR_PLAN")]:
        p=out/name;p.mkdir();env[key]=str(p)
    if args.plan_dir:env["RADAR_PLAN"]=str(args.plan_dir.resolve())
    try:runtime_config=configure_runtime(args,out,env)
    except ContractError as exc:cli.error(str(exc))
    save(out/"runtime-config.json",runtime_config)
    # No inherited API keys, proxy settings, HOME or PYTHONPATH. An explicitly
    # configured local model and read-only public planning tree are recorded.
    command=[str(args.python),"-B",str(Path(__file__).resolve()),"--worker",
             "--task",str(out/"task.json"),"--out",str(out),"--speed",args.speed,"--timeout",str(args.timeout)]
    if args.pages_full:command.append("--pages-full")
    for family in args.require_family:command.extend(["--require-family",family])
    before=_usage();started=time.monotonic()
    with (out/"stdout.json").open("xb") as stdout,(out/"stderr.log").open("xb") as stderr:
        proc=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            cwd=out,env=env,start_new_session=True,bufsize=0)
        captured=_capture(proc,stdout,stderr,started+args.timeout,DEFAULT_MAX_OUTPUT_BYTES*8)
    report={"schema":"integration-product-launch/1","command":command,"returncode":proc.returncode,
      "captured":captured,"resources":_resource_report(before,_usage(),time.monotonic()-started,reaped=proc.returncode is not None),
      "task_sha256":sha256(canonical(packet)).hexdigest(),
      "model_dir":str(args.model_dir) if args.model_dir else None,"plan_dir":str(args.plan_dir) if args.plan_dir else None,
      "runtime_configuration":runtime_config,
      "runtime_configuration_sha256":sha256((out/"runtime-config.json").read_bytes()).hexdigest(),
      "isolated_data":str(out/"data"),"network_profile":"ordinary product public-source configuration",
      "credential_environment_inherited":False,"os_sandbox":False,
      "candidate":subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip(),
      "dirty":bool(subprocess.check_output(["git","-C",str(ROOT),"status","--porcelain"],text=True).strip())}
    hashes_after={str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in source_paths}
    report.update(candidate_before=code_before,dirty_before=dirty_before,
        sources_unchanged=hashes_after==hashes_before,source_sha256=hashes_after)
    report["sealed"]=not dirty_before and not report["dirty"] and code_before==report["candidate"] and report["sources_unchanged"]
    receipt=json.loads((out/"receipt.json").read_bytes()) if (out/"receipt.json").exists() else {}
    engineering_qualified=report["sealed"] and receipt.get("valid") is True and proc.returncode==0 and not captured.get("stop_reason")
    report.update(qualification_flags(engineering_qualified,packet["task"]))
    save(out/"launch.json",report)
    if args.stdin:
        if (out/"answer.json").exists():print((out/"answer.json").read_text())
        else:return proc.returncode or 1
    else:print(json.dumps({"out":str(out),"returncode":proc.returncode,"stop_reason":captured.get("stop_reason")},ensure_ascii=False))
    return proc.returncode or (1 if captured.get("stop_reason") or (args.require_sealed and not report["qualified"]) else 0)

if __name__=="__main__":raise SystemExit(main())
