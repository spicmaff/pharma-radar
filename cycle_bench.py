"""Runtime view of the finite policy study and the blinded case admission replay.

Ship this file, packet_worker.py and cycle_public_data.json together. The original
archive, its annotations, planning outputs and evaluator fixtures belong elsewhere.
"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
DATA_PIN = '49e424bc27aba40a627bb08873d4049d61592880814219ecdeba37f1b94ab997'
WORKER_PIN = '48c60ff0a09838e97bce93d01be87975450cc05b97236a65add5d40a6f9317cb'


def load_checked(name, sha):
    blob=(ROOT/name).read_bytes()
    if hashlib.sha256(blob).hexdigest()!=sha:
        raise ValueError('Benchmark component digest mismatch: '+name)
    return blob


def run_public(packets):
    program=load_checked('packet_worker.py',WORKER_PIN).decode('utf-8')
    with tempfile.TemporaryDirectory() as workdir:
        proc=subprocess.run([sys.executable,'-I','-S','-c',program],input=json.dumps(packets),
                            capture_output=True,text=True,cwd=workdir,env={'LC_ALL':'C.UTF-8'},timeout=10)
    if proc.returncode:
        raise ValueError('Case worker rejected the supplied public schema or timestamp')
    return json.loads(proc.stdout)


def benchmark():
    data=json.loads(load_checked('cycle_public_data.json',DATA_PIN))
    packets=data['public_packets']
    case_outputs=run_public(packets)
    return {'version':1,'H':{'status':'verified_archived_synthetic_experiment', **data['policy_model'],
              'validation':{'archived_checks':13,'replicated_base_rows':24,'replicated_sensitivity_rows':240,
                            'independent_reference':'rational leaf masses and policy tree, absolute tolerance 1e-10',
                            'byte_identical_outputs':3}},
            'I':{'status':'curated_packet_admission_replay','run_kind':'deterministic_document_admission',
                 'historical_performance_evaluable':False,'public_packet_hash':DATA_PIN,
                 'isolated_worker_sha256':WORKER_PIN,'original_source_count':13,'archived_originals':0,
                 'historical_availability_verified':0,'events':case_outputs}}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary',action='store_true')
    args=parser.parse_args()
    report=benchmark()
    if args.summary:
        print(json.dumps({'base':len(report['H']['results']),'sensitivity':len(report['H']['sensitivity']),
            'case_statuses':[r['status'] for r in report['I']['events']]}))
    else:
        print(json.dumps(report,ensure_ascii=False))
