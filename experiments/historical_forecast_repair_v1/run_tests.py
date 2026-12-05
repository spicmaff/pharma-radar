"""Isolated CPU-only regression gate; writes results without hiding failures."""
import argparse
from datetime import datetime,timezone
import json
import hashlib
import os
from pathlib import Path
import platform
import resource
import subprocess
import shutil
import sys
import time
import unittest

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--cycle',type=Path,required=True)
    p.add_argument('--label',required=True)
    p.add_argument('--targeted',action='store_true')
    p.add_argument('--module',action='append',default=[])
    p.add_argument('--shards',type=int,default=1)
    p.add_argument('--shard-index',type=int,default=0)
    a=p.parse_args();cycle=a.cycle.resolve();stage=cycle/'stage'
    if not 1<=a.shards<=4 or not 0<=a.shard_index<a.shards:raise ValueError('Invalid test shard')
    if a.shards>1 and (a.targeted or a.module):raise ValueError('Shards apply only to full discovery')
    if not a.label or any(x in a.label for x in ('/','..')):raise ValueError('Invalid test label')
    runtime=cycle/'runtime'/a.label;out=cycle/'qa'/a.label
    out.mkdir(parents=True,exist_ok=False)
    for name in ('data','tmp','cache','empty-model'):(runtime/name).mkdir(parents=True,exist_ok=True)
    shutil.copytree(cycle/'runtime/planning',runtime/'planning')
    os.environ.update(RADAR_DATA=str(runtime/'data'),RADAR_PLAN=str(runtime/'planning'),
        RADAR_AUTO_RUN='0',RADAR_RESEARCH_NETWORK='0',RADAR_SEMANTIC_MODELS='0',
        RADAR_LOCAL_DIR=str(runtime/'empty-model'),RADAR_LOCAL_RUNTIME=str(runtime/'empty-model'),
        RADAR_LOCAL_MODEL='',RADAR_E5_MODEL=str(runtime/'empty-model'),
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',
        XDG_CACHE_HOME=str(runtime/'cache'),TMPDIR=str(runtime/'tmp'),PYTHONDONTWRITEBYTECODE='1')
    os.environ.pop('RADAR_E5_PYTHON',None)
    sys.dont_write_bytecode=True;sys.path.insert(0,str(stage));os.chdir(stage)
    started=datetime.now(timezone.utc).isoformat();timer=time.perf_counter()
    if a.module:
        names=a.module
        suite=unittest.defaultTestLoader.loadTestsFromNames(names)
    elif a.targeted:
        names=['test_publication_evidence_runtime','test_publication_historical_observations',
            'test_publication_ordinary_hooks','test_historical_forecast_runtime',
            'test_forecast_ordinary_export','test_historical_forecast_extraction',
            'test_semantic_research_scope','test_semantic_operator_repair','test_semantic_composition',
            'test_semantic_historical_predicates','test_semantic_market_obligations',
            'test_publication_alias_spans','test_semantic_analytical_subject',
            'test_integration_semantic_pipeline','test_release_trace_v56',
            'test_integration_validation_trace','test_integration_rollback',
            'test_release_search_v56','test_agent_capability_registry']
        suite=unittest.defaultTestLoader.loadTestsFromNames(names)
    else:
        suite=unittest.TestLoader().discover(str(stage),pattern='test*.py')
    if not a.module:
        suite.addTests(unittest.TestLoader().discover(str(stage/'tests'),pattern='test_historical_forecast.py',top_level_dir=str(stage/'tests')))
    def flatten(node):
        for child in node:
            if isinstance(child,unittest.TestSuite):yield from flatten(child)
            else:yield child
    all_tests=list(flatten(suite));modules=sorted({t.__class__.__module__ for t in all_tests})
    chosen_modules={name for i,name in enumerate(modules) if i%a.shards==a.shard_index}
    selected=[t for t in all_tests if t.__class__.__module__ in chosen_modules]
    suite=unittest.TestSuite(selected)
    inventory={'all_count':len(all_tests),'all_ids_sha256':hashlib.sha256('\n'.join(t.id() for t in all_tests).encode()).hexdigest(),
        'selected_count':len(selected),'selected_ids':[t.id() for t in selected],
        'shards':a.shards,'shard_index':a.shard_index,'module_partition':sorted(chosen_modules)}
    (out/'test-inventory.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2)+'\n')
    with (out/'unittest.log').open('w') as log:
        result=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
    usage=resource.getrusage(resource.RUSAGE_SELF)
    receipt={'schema':'historical-repair-tests/1','started_at':started,'finished_at':datetime.now(timezone.utc).isoformat(),
        'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
        'skipped':len(result.skipped),'expected_failures':len(result.expectedFailures),
        'unexpected_successes':len(result.unexpectedSuccesses),'successful':result.wasSuccessful(),
        'wall_seconds':time.perf_counter()-timer,'user_cpu_seconds':usage.ru_utime,'system_cpu_seconds':usage.ru_stime,
        'max_rss_kib':usage.ru_maxrss,'python':sys.version,'platform':platform.platform(),
        'targeted':a.targeted,'modules':a.module,'product_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),
        'git_status':subprocess.check_output(['git','status','--porcelain'],text=True).strip(),
        'shards':a.shards,'shard_index':a.shard_index,'discovered_total':len(all_tests),
        'test_inventory_sha256':hashlib.sha256((out/'test-inventory.json').read_bytes()).hexdigest(),
        'isolated_data':os.environ['RADAR_DATA'],'source_policy':'unit fixtures and controlled transports; not historical accuracy',
        'failure_details':[{'test':str(t),'traceback':trace} for t,trace in result.failures+result.errors],
        'skipped_details':[{'test':str(t),'reason':reason} for t,reason in result.skipped]}
    (out/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in receipt.items() if not k.endswith('_details')},ensure_ascii=False),flush=True)
    return 0 if result.wasSuccessful() else 1

if __name__=='__main__':raise SystemExit(main())
