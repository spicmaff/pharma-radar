"""Convert measured local Qwen receipts to the shared, first-repetition comparison fixture."""
import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path


def load(path):
    return json.loads(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def seconds(ms):
    return round(ms / 1000, 6)


def make_fixture(session, packet):
    config = load(session/'config.json')
    manifest_path = packet/'input-manifest.json'
    manifest = load(manifest_path)
    if digest(manifest_path.read_bytes()) != config['input_manifest_sha256']:
        raise ValueError('Input manifest does not match local run')
    m = load(session/'measurements.json')
    task_ids = sorted(config['prompt_sha256'])
    rows, repeats, first_hashes = [], [], {}
    for rep in range(1,config['repetitions']+1):
        block = sorted((r for r in m if r['repetition']==rep),key=lambda r:r['order'])
        if sorted(r['task_id'] for r in block)!=task_ids or [r['order'] for r in block]!=list(range(1,len(task_ids)+1)):
            raise ValueError('Task membership or request order changed')
        agreement = 0
        for r in block:
            k = r['task_id']
            prompt = (packet/'prompts'/(k+'.txt')).read_bytes()
            raw = (session/('rep-'+str(rep))/(k+'.txt')).read_bytes()
            if digest(prompt)!=r['prompt_sha256'] or manifest['prompts'][k+'.txt']!=r['prompt_sha256']:
                raise ValueError('Different prompt '+k)
            if digest(raw)!=r['visible_sha256']:
                raise ValueError('Different answer '+k)
            if rep==1:
                captured = datetime.fromisoformat(r['started_utc'].replace('Z','+00:00')) + timedelta(milliseconds=r['prompt_wall_ms'])
                rows.append(dict(task_id=k, prompt_sha256=r['prompt_sha256'], raw_answer=raw.decode(),
                                 answer_sha256=r['visible_sha256'], captured_at=captured.isoformat(timespec='milliseconds'),
                                 seconds=seconds(r['request_wall_ms']), model_input=r['tokens_input'],model_output=r['tokens_output'],
                                 ttft_chunk_seconds=seconds(r['ttft_chunk_ms']) if r['ttft_chunk_ms'] is not None else None,
                                 ttft_visible_seconds=seconds(r['ttft_visible_ms']) if r['ttft_visible_ms'] is not None else None,
                                 received_token_segments=r['emitted_tokens'], unstreamed_meter_delta=r['meter_output_minus_emitted'],
                                 stop_reason=r['stop_reason'],error=r['error']))
                first_hashes[k] = r['visible_sha256']
            agreement += r['visible_sha256']==first_hashes[k]
        estimated_start = datetime.fromisoformat(block[0]['started_utc'].replace('Z','+00:00')) - timedelta(milliseconds=block[0]['context_setup_ms'])
        last = block[-1]
        estimated_end = datetime.fromisoformat(last['started_utc'].replace('Z','+00:00')) + timedelta(milliseconds=last['request_wall_ms']-last['context_setup_ms'])
        repeats.append(dict(repetition=rep, order=[r['task_id'] for r in block],
                            completed=sum(r['error'] is None and r['stop_reason']=='eogToken' for r in block),
                            same_visible_hash_as_first=agreement,
                            sum_request_seconds=seconds(sum(r['request_wall_ms'] for r in block)),
                            approximate_utc_batch_seconds=round((estimated_end-estimated_start).total_seconds(),3),
                            model_input=sum(r['tokens_input'] for r in block),model_output=sum(r['tokens_output'] for r in block)))
    if len(m) != len(task_ids)*config['repetitions']:
        raise ValueError('Unexpected extra measurements')
    profile = f"{config['model_name']} · локальная GGUF, {config['backend']}, {', '.join(config['gpu'])}"
    return dict(schema='quality-pair-capture/1', profile=profile,
                records=rows, selected_repetition=1, batch_seconds=None, batch_scope='Отдельный монотонный таймер всего первого блока не установлен.',
                sum_request_seconds=repeats[0]['sum_request_seconds'], repetitions=repeats,
                seconds_scope='На задачу от создания нового контекста и сессии до возврата ответа и освобождения контекста. Веса уже в памяти.',
                usage_scope='Разность sequence.tokenMeter на новый запрос. Включает работу модели сверх выданных видимых токенов.',
                captured_at_scope='Начало запроса по UTC плюс монотонная длительность promptWithMeta, с точностью системной метки в миллисекундах.',
                replicate_protocol='Одна разминка без задачи. Три прохода, менялся порядок задач. Веса общие, KV и история отдельны для каждого запроса.',
                source_manifest_sha256=config['input_manifest_sha256'],task_pack_sha256=config['public_task_pack_sha256'],
                runtime={k:config[k] for k in ('model_name','gguf_sha256','architecture','gguf_file_type','node','node_llama_cpp',
                    'llama_cpp','backend','build','gpu','gpu_layers','context_size','max_tokens','temperature','seed','thought_token_budget',
                    'wrapper','driver_sha256','library_import_ms','backend_init_ms','model_load_ms','model_hash_read_ms')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('session',type=Path)
    parser.add_argument('packet',type=Path)
    parser.add_argument('fixture',type=Path)
    args = parser.parse_args()
    result = make_fixture(args.session,args.packet)
    output = (json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()
    if args.fixture.exists():
        if args.fixture.read_bytes()!=output:
            parser.error('Existing fixture differs from measured data')
    else:
        with args.fixture.open('xb') as f:
            f.write(output)
    print(json.dumps(dict(records=len(result['records']),sha256=digest(output),
                          repeats=result['repetitions']),ensure_ascii=False))


if __name__=='__main__':
    main()
