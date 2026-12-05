"""Refresh source provenance after a reviewed implementation commit.

No tool is added or declared executed. New modules are source inventory only.
Run only in the owned clean integration worktree; commit its JSON diff next.
"""
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import agent_capability_registry as registry

def main():
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    if subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=ROOT,text=True).strip():
        raise ValueError('Commit reviewed tracked code before refreshing source provenance')
    value=registry.registry()
    owners={'publication_context.py':'evidence_integrity','publication_observations.py':'biostatistics',
        'semantic_dates.py':'evidence_integrity','historical_forecast.py':'strategy',
        'historical_forecast_runtime.py':'strategy','historical_forecast_extraction.py':'strategy'}
    known={m['module'] for m in value['modules']}
    for name,owner in owners.items():
        if name not in known and (ROOT/name).is_file():
            value['modules'].append(dict(module=name,owner=owner,classification='runtime_or_support',
                sha256='',public_callables=[],dependencies=[],description='',tool_ids=[],
                coverage='source_inventory_not_execution_evidence'))
    before={t['tool_id']:t['availability'] for t in value['tools']}
    value=registry.refresh_source_manifest(value)
    if before!={t['tool_id']:t['availability'] for t in value['tools']}:
        raise ValueError('Availability changed; review tool contracts independently')
    value['source_revision']=head
    for tool in value['tools']:
        if tool['source']['included']:tool['source']['commit']=head
    verdict=registry.validate_registry(value,check_sources=True)
    if not verdict['valid']:raise ValueError(verdict)
    (ROOT/'planning/agent_capability_registry.json').write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'source_revision':head,'valid':True,'tools':len(value['tools']),'modules':len(value['modules']),
        'scientific_execution_claimed':False}))

if __name__=='__main__':main()
