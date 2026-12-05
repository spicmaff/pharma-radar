"""Reproduce the commercial package without starting services or writing source archives."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True, help='own isolated RADAR_DATA; never production var')
    parser.add_argument('--plan', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--archive-var', help='read-only archived/production var; optional')
    parser.add_argument('--run-id', action='append', default=[])
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    data, output, plan = [Path(p).resolve() for p in (args.data, args.output, args.plan)]
    if data == repo/'var' or output == repo or repo in output.parents:
        parser.error('Use sibling data/results directories, outside the source worktree')
    if 'Pharma_Radar_Pilot' in data.parts or 'Pharma_Radar_Pilot' in output.parts:
        parser.error('Production directory is forbidden as data/output')
    if not plan.is_dir():
        parser.error('RADAR_PLAN directory does not exist')
    archive = Path(args.archive_var).resolve() if args.archive_var else None
    if archive and any(p == archive or archive in p.parents for p in (data, output)):
        parser.error('Outputs must not be inside the read-only source archive')
    if args.run_id and not archive:
        parser.error('--run-id requires --archive-var')
    data.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, RADAR_DATA=str(data), RADAR_PLAN=str(plan), RADAR_AUTO_RUN='0', PYTHONDONTWRITEBYTECODE='1')
    python = str(Path(sys.executable).absolute())
    commands = [
        ('unit', [python, '-B', '-m', 'unittest', 'discover', '-v']),
        ('pilot', [python, '-B', '-m', 'unittest', '-v', 'verify.PilotChecks']),
        ('methods', [python, '-B', '-m', 'commercial_methods', '--history', 'fixtures/commercial_history.json', '--output', str(output/'methods.json')]),
        ('scenarios', [python, '-B', '-m', 'commercial_cli', 'experiment', '--output', str(output/'scenarios')]),
        ('candidates', [python, '-B', '-m', 'commercial_cli', 'candidates', '--output', str(output/'candidate_dossiers')]),
        ('portfolio', [python, '-B', '-m', 'commercial_cli', 'portfolio', '--input', 'fixtures/commercial_portfolio_synthetic.json', '--output', str(output/'portfolio.json')]),
        ('portfolio_scenarios', [python, '-B', 'checks/commercial_portfolio_experiment.py', '--input', 'fixtures/commercial_portfolio_synthetic.json', '--output', str(output/'portfolio_experiment.json')]),
    ]
    for run_id in args.run_id:
        if not re.fullmatch('[a-f0-9]{32}', run_id):
            parser.error('Invalid run id')
        commands.append(('archive_'+run_id, [python, '-B', '-m', 'commercial_cli', 'archive', '--data-root', str(archive),
                                            '--run-id', run_id, '--output', str(output/('archive_'+run_id))]))
    files = sorted([*repo.glob('commercial_*.py'), *repo.glob('test_commercial_*.py'), *repo.glob('fixtures/commercial_*.json'), repo/'decision_hub.py', repo/'decision_export.py', repo/'review12.py', repo/'decision_audit.py', repo/'economics_ledger.py', repo/'price_bridge.py', repo/'checks/commercial_portfolio_experiment.py', Path(__file__).resolve()])
    receipt = {'schema': 'commercial-reproduction/1', 'started_at': datetime.now(timezone.utc).isoformat(),
               'python': sys.version, 'data': str(data), 'plan': str(plan), 'output': str(output),
               'code_sha256': {str(p.relative_to(repo)): sha(p) for p in files}, 'steps': [],
               'services_started': False, 'deployment_performed': False, 'paid_api_calls': 0}
    for label, command in commands:
        started = time.monotonic()
        log = output/(label+'.log')
        with log.open('w', encoding='utf-8') as stream:
            run = subprocess.run(command, cwd=repo, env=env, stdout=stream, stderr=subprocess.STDOUT)
        text = log.read_text(encoding='utf-8')
        counts = re.findall(r'Ran (\d+) tests? in ', text)
        step = {'label': label, 'command': command, 'exit_code': run.returncode, 'elapsed_seconds': time.monotonic()-started,
                'log_sha256': sha(log), 'tests': int(counts[-1]) if counts else None}
        receipt['steps'].append(step)
        receipt['passed'] = all(s['exit_code'] == 0 for s in receipt['steps'])
        receipt['completed_steps'] = len(receipt['steps'])
        receipt['planned_steps'] = len(commands)
        (output/'verification.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps(step, ensure_ascii=False), flush=True)
        if run.returncode:
            return run.returncode
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
