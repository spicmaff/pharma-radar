"""Import genuine public-text web receipts and precompute visible tokens for a reproducible build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from checks.quality_pair_benchmark import prompt
from quality_head_to_head import ENCODING, SYSTEMS, VOCAB_SHA, compact_visible_json, dataset_paths, fingerprint, validated_records


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        handle.write(text)
        name = handle.name
    os.replace(name, path)


def task_prompts(folder, group='baseline'):
    packet = read(dataset_paths(folder, group)['tasks'])
    return {t['task_id']: prompt(packet['instructions'], t) for t in packet['tasks']}


def import_web(args):
    paths = dataset_paths(args.fixtures, args.group)
    if args.group == 'retest':
        raise ValueError('Повтор известных заданий ссылается на ранее зафиксированные веб-ответы.')
    prompts = task_prompts(args.fixtures, args.group)
    records = []
    for key in prompts:
        path = args.source / (key+'.json')
        if not path.is_file():
            continue
        r = read(path)
        # Corrections belong in the source receipt. Do not repair hashes or invent capture times.
        if r.get('task_id') != key:
            raise ValueError(f'ID квитанции отличается от имени {path.name}.')
        for field in ('task_id','raw_answer','prompt_sha256','answer_sha256','captured_at'):
            if field not in r:
                raise ValueError(f'{path.name}: отсутствует {field}')
        records.append({k: r[k] for k in ('task_id','raw_answer','prompt_sha256','answer_sha256',
                                         'captured_at','seconds','notes','timing_repeat') if k in r})
    doc = dict(schema='quality-pair-web/1', profile=args.profile, timing_scope=args.timing_scope,
               batch_seconds=args.batch_seconds, batch_scope=args.batch_scope, records=records)
    if args.batch_seconds is not None and (len(records) != len(prompts) or not args.batch_scope):
        raise ValueError('Общее время требует полного набора и описания границ измерения.')
    checked, errors = validated_records(doc, prompts)
    if errors or not checked:
        raise ValueError('; '.join(errors) or 'Нет проверяемых квитанций.')
    save(args.output or paths['chatgpt'], doc)
    print(f'Импортировано веб-ответов: {len(checked)} / {len(prompts)}')


def count_visible(args):
    import tiktoken
    if tiktoken.__version__ != '0.12.0':
        raise ValueError('Протокол использует tiktoken 0.12.0.')
    enc = tiktoken.get_encoding(ENCODING)  # tiktoken verifies the downloaded vocabulary SHA-256.
    paths = dataset_paths(args.fixtures, args.group)
    prompts = task_prompts(args.fixtures, args.group)
    formatting = args.operation == 'compact'
    if formatting and args.group == 'baseline':
        raise ValueError('Квитанции компактного JSON создаются отдельно для повторной и контрольной серии.')
    result = []
    for system in SYSTEMS:
        path = paths[system]
        if not path.is_file():
            continue
        rows, errors = validated_records(read(path), prompts)
        if errors:
            raise ValueError(system + ': ' + '; '.join(errors))
        for key in prompts:
            if key not in rows:
                continue
            row = rows[key]
            if formatting:
                compact = compact_visible_json(row['raw_answer'])
                if compact is None:
                    continue
                result.append(dict(task_id=key, system=system, raw_sha256=row['answer_sha256'],
                    compact_sha256=fingerprint(compact), supplied_tokens=len(enc.encode_ordinary(row['raw_answer'])),
                    compact_tokens=len(enc.encode_ordinary(compact))))
                continue
            result.append(dict(task_id=key, system=system, prompt_sha256=row['prompt_sha256'],
                answer_sha256=row['answer_sha256'], visible_input=len(enc.encode_ordinary(prompts[key])),
                input_without_final_lf=len(enc.encode_ordinary(prompts[key].removesuffix('\n'))),
                visible_output=len(enc.encode_ordinary(row['raw_answer']))))
    if not result:
        raise ValueError('Нет подлинных текстов для подсчёта.')
    packet_sha = hashlib.sha256(paths['tasks'].read_bytes()).hexdigest()
    target = 'compact' if formatting else 'tokens'
    schema = 'paired-visible-compacted-json/1' if formatting else 'paired-visible-tokens/1'
    save(args.output or paths[target], dict(schema=schema,
        encoding=ENCODING, vocab_sha256=VOCAB_SHA, tiktoken_version=tiktoken.__version__,
        task_pack_sha256=packet_sha, records=result))
    print(f'{len(result)} публичных ответов подсчитаны с {ENCODING}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures', type=Path, default=ROOT/'fixtures')
    parser.add_argument('--group', choices=('baseline', 'retest', 'holdout'), default='baseline')
    modes = parser.add_subparsers(dest='operation', required=True)
    web = modes.add_parser('web')
    web.add_argument('source', type=Path)
    web.add_argument('--profile', required=True)
    web.add_argument('--timing-scope', required=True)
    web.add_argument('--batch-seconds', type=float)
    web.add_argument('--batch-scope')
    web.add_argument('--output', type=Path)
    for mode in ('tokens', 'compact'):
        modes.add_parser(mode).add_argument('--output', type=Path)
    args = parser.parse_args()
    (import_web if args.operation == 'web' else count_visible)(args)


if __name__ == '__main__':
    main()
