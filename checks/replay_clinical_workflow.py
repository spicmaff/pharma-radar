"""Trace the actual ordinary dispatcher with explicit synthetic source-adapter fixtures.

This tests execution and propagation, not live retrieval or clinical effect truth.
Run with own RADAR_DATA and RADAR_AUTO_RUN=0. No production service is started.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    if os.environ.get('RADAR_AUTO_RUN')!='0' or not os.environ.get('RADAR_DATA'):
        raise SystemExit('Explicit isolated RADAR_DATA and RADAR_AUTO_RUN=0 required')
    import decision_clinic as dc
    import decision_export
    import decision_hub as hub
    import query_engine
    import clinical_intelligence as ci
    from test_research_context import example,registry,literature,industry,NCT,TARGET
    from test_clinical_intelligence import secondary_raw
    from quality_check import digest
    calls=Counter()
    def trace(frame,event,arg):
        if event=='call':
            filename=Path(frame.f_code.co_filename)
            if filename.parent==ROOT:
                calls[(filename.name,frame.f_code.co_name)]+=1
    def source(nct,end,hint=None):
        if nct!=NCT[0]:
            return registry(nct,end,hint)
        raw=secondary_raw()
        raw['protocolSection']['identificationModule']['nctId']=nct
        raw['protocolSection']['conditionsModule']={'conditions':[TARGET]}
        raw['resultsSection']['adverseEventsModule']['eventGroups']=[
            dict(id='AE1',title='Candidate',seriousNumAffected=2,seriousNumAtRisk=20),
            dict(id='AE2',title='Placebo',seriousNumAffected=6,seriousNumAtRisk=20)]
        result=dc._parse(raw,nct,end)
        result['source_sha256']=digest(raw)
        return result
    modes=[]
    previous_sys=sys.getprofile()
    previous_thread=threading.getprofile()
    sys.setprofile(trace);threading.setprofile(trace)
    try:
        for index,mode in enumerate(('fast','full')):
            run_id=hashlib.sha256(('clinical-intelligence-workflow-'+mode).encode()).hexdigest()[:32]
            x=dict(example(),id=run_id,speed=mode)
            query_engine.save(x)
            with patch.object(hub,'getstudy',side_effect=source),\
                 patch('decision_papers.analyze',side_effect=literature),\
                 patch('decision_industry.analyze',side_effect=industry):
                # Remove only this script's own prior result directory so each run executes.
                directory=hub.ledger(run_id)
                if directory.exists():
                    import shutil
                    shutil.rmtree(directory)
                hub.dispatch('status',dict(id=run_id))
                hub.JOBS[run_id].result(timeout=60)
                report=hub.dispatch('report',dict(id=run_id))
                assert report['status']['state']=='done',report['status']
                assert len(report['cards'])==1
                card=report['cards'][0]
                contract=card['clinical_intelligence']
                assert ci.validate_contract(contract,recompute=True)['valid']
                assert card['policy']['scientific_evidence']['contract_hash']==contract['contract_hash']
                assert len(contract['criterion_research']['criteria'])==12
                assert all(x is None for x in card['metrics'].values())
                assert {c['study'] for c in contract['claims']}=={NCT[0]}
                assert any(c['kind']=='endpoint_proportion' for c in contract['claims'])
                assert any(c['operation']=='binary_single' and c['status']=='calculated' for c in contract['calculations'])
                html=decision_export.card(card)
                assert 'Научный и количественный разбор' in html
                (args.output/(mode+'_card.json')).write_text(json.dumps(card,ensure_ascii=False,indent=2,allow_nan=False))
                (args.output/(mode+'_card.html')).write_text('<meta charset="utf-8">'+html)
                modes.append(dict(mode=mode,run_id=run_id,cards=1,contract_hash=contract['contract_hash'],
                    claims=len(contract['claims']),calculations=len(contract['calculations']),
                    calculated=sum(c['status']=='calculated' for c in contract['calculations']),
                    criterion_count=12,model_calls=report['status']['runtime']['model_calls'],
                    exported_scientific_evidence=True))
    finally:
        sys.setprofile(previous_sys);threading.setprofile(previous_thread)
    critical=['clinical_intelligence.py','clinical_registry_results.py','clinical_statistics.py',
              'clinical_criterion_requirements.py','decision_clinic.py','decision_hub.py',
              'clinical_arm_scope.py','dossier_evidence.py','decision_policy_v2.py','decision_export.py']
    reached={name:sum(v for (file,fn),v in calls.items() if file==name) for name in critical}
    assert all(v>0 for v in reached.values()),reached
    result=dict(scope='execution_trace_on_synthetic_public_format_adapters',
                live_retrieval=False,clinical_validation=False,modes=modes,
                observed_calls=[dict(module=f,function=fn,calls=n) for (f,fn),n in sorted(calls.items())],
                critical_modules=reached,
                source_sha256={f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in critical})
    (args.output/'workflow_trace.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(dict(modes=modes,critical_modules=reached),ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
