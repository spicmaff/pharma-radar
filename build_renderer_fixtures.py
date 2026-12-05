"""Build reproducible offline HTML fixtures from repository gzip input files.

No inference, HTTP requests, production databases, or source cache reads.
Candidate fixtures use the real deterministic saved-calculation verifier;
its dependencies, including optional SciPy used by saved methods, are needed.
The fourth input is explicitly rendered as an archived demonstration.
"""
import argparse
import gzip
import hashlib
import json
import time
from pathlib import Path

from result_dossier_contract import build_result_dossier, build_archived_demonstration
from result_dossier_admission import verify_saved_clinical
from result_dossier_render import render_result_dossier, RENDERER_VERSION

INPUTS = [
    ('capivasertib-full', 'capivasertib-result-view'),
    ('olaparib-public-replay', 'olaparib-public-replay-result-view'),
    ('olaparib-ordinary-deep', 'olaparib-ordinary-deep-result-view'),
    ('archived-design-data', 'archived-demo-view'),
]


def build(inputs, out, *, force=False):
    destinations = [out / (name + '.html') for _, name in INPUTS] + [out / 'render-manifest.json']
    if not force and any(path.exists() for path in destinations):
        raise FileExistsError('Output exists; pass --force to replace generated fixtures')
    missing = [str(inputs / (name + '.json.gz')) for name, _ in INPUTS if not (inputs / (name + '.json.gz')).is_file()]
    if missing:
        raise FileNotFoundError('Required fixture input missing: ' + ', '.join(missing))
    out.mkdir(parents=True, exist_ok=True)
    manifest = {'renderer_version': RENDERER_VERSION, 'renderer_sha256': hashlib.sha256(Path(__file__).with_name('result_dossier_render.py').read_bytes()).hexdigest(), 'fixtures': {}}
    for source_name, name in INPUTS:
        compressed = (inputs / (source_name + '.json.gz')).read_bytes()
        raw = gzip.decompress(compressed)
        card = json.loads(raw)
        if source_name == 'archived-design-data':
            view = build_archived_demonstration(card, archive_id=source_name)
        else:
            admission = verify_saved_clinical(card)
            view = build_result_dossier(card, admission=admission)
        start = time.monotonic()
        rendered = render_result_dossier(view)
        elapsed = time.monotonic() - start
        (out / (name + '.html')).write_text(rendered, encoding='utf-8')
        manifest['fixtures'][name] = {
            'input_file': source_name + '.json.gz', 'input_sha256': hashlib.sha256(raw).hexdigest(),
            'compressed_input_sha256': hashlib.sha256(compressed).hexdigest(),
            'html_sha256': hashlib.sha256(rendered.encode()).hexdigest(),
            'records': len(view['results']), 'sources': len(view['source_inventory']),
            'bytes': len(rendered.encode()), 'render_seconds': elapsed,
            'clinical_admission': view.get('metadata', {}).get('clinical_admission'),
            'new_research_executed': False,
        }
    (out / 'render-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--inputs', type=Path, default=Path(__file__).parent / 'fixtures' / 'results_dossier' / 'inputs')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    result = build(args.inputs, args.out, force=args.force)
    print(json.dumps({name: {'records': value['records'], 'bytes': value['bytes']} for name, value in result['fixtures'].items()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
