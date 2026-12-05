"""Read-only archival baseline and already-known CL-01/EV-01 probes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--handoff',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    baseline=json.loads((args.handoff/'10_PLAN/baseline.json').read_text())
    archive=args.handoff/'31_RUNS/runs0.tar.xz'
    prefix='var/decisions-v5/'+baseline['run']+'/'
    with tarfile.open(archive,'r:xz') as tar:
        cards=[json.load(tar.extractfile(m)) for m in tar
               if m.isfile() and m.name.startswith(prefix)
               and re.fullmatch('[a-f0-9]{18}.json',Path(m.name).name)]
    keys=sorted(baseline['criteria'])
    criteria={key:sum(c['metrics'].get(key) is not None for c in cards) for key in keys}
    paired=0;linked=0
    for card in cards:
        focus=card['triage']['study']
        clinical=next((c for c in card['clinical'] if c.get('nct')==focus),{})
        paired+=any(a.get('ciLowerLimit') is not None and a.get('ciUpperLimit') is not None
                    for o in clinical.get('primary',[]) for a in o.get('analyses',[]))
        linked+=any(focus in p.get('matched_ncts',[]) for p in card['papers'].get('papers',[]))
    observed=dict(saved=len(cards),buckets=dict(Counter(c['triage']['bucket'] for c in cards)),
                  criteria=criteria,paired=paired,linked=linked)
    checks={k:observed[k]==baseline[k] for k in observed}
    result=dict(run=baseline['run'],archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                observed=observed,expected={k:baseline[k] for k in observed},matches=checks,
                zero_criteria=[k for k,v in criteria.items() if not v],
                interpretation='Archived pre-fix score completeness; not current scientific validity or prediction performance.')
    (args.output/'saved_50_baseline.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    root=Path(__file__).resolve().parents[1]
    probes={}
    for label,source in [('archived_41a2f3d',args.handoff/'30_SERVER/Pharma_Radar_Pilot'),
                         ('clinical_branch',root)]:
        p=subprocess.run([sys.executable,'-B',str(args.handoff/'reproduce_p0.py'),str(source)],
                         capture_output=True,text=True,cwd=root)
        (args.output/(label+'_p0.stdout')).write_text(p.stdout)
        (args.output/(label+'_p0.stderr')).write_text(p.stderr)
        probes[label]=dict(exit_code=p.returncode,result=json.loads(p.stdout) if p.returncode==0 else None)
    (args.output/'p0_comparison.json').write_text(json.dumps(probes,ensure_ascii=False,indent=2))
    assert all(checks.values()),checks
    now=probes['clinical_branch']['result']
    assert now['CL-01']['reported_nominal_p_lt_005']==0
    assert now['EV-01']['faults'] and not now['EV-01']['condition_from_41a2f3d_with_empty_dangling_evidence']
    print(json.dumps(dict(baseline=result,p0=probes),ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
