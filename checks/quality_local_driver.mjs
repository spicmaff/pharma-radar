// Run the four frozen public prompts against one installed model, without tools or network access.
import {createHash} from 'node:crypto';
import {createReadStream} from 'node:fs';
import {mkdir, readFile, stat, writeFile} from 'node:fs/promises';
import {join, resolve} from 'node:path';
import {performance} from 'node:perf_hooks';
import {pathToFileURL} from 'node:url';

const [runtimeArg, packetArg, outputArg, repeatsArg = '3'] = process.argv.slice(2);
if (!runtimeArg || !packetArg || !outputArg || !/^[1-9]$/.test(repeatsArg)) {
  throw Error('Usage: node quality_local_driver.mjs RUNTIME FROZEN_PACKET NEW_OUTPUT [REPETITIONS_1_TO_9]');
}
const runtime = resolve(runtimeArg);
const packet = resolve(packetArg);
const output = resolve(outputArg);
const repetitions = Number(repeatsArg);
const maxTokens = 1024;
const hash = data => createHash('sha256').update(data).digest('hex');
const now = () => performance.now();
const elapsed = start => +(now() - start).toFixed(3);
const json = value => JSON.stringify(value, null, 2) + '\n';

async function fileDigest(file) {
  const meter = createHash('sha256');
  for await (const chunk of createReadStream(file)) meter.update(chunk);
  return meter.digest('hex');
}

async function newFile(file, data) {
  await writeFile(file, data, {flag: 'wx', mode: 0o600});
}

async function inputs() {
  const bytes = await readFile(join(packet, 'input-manifest.json'));
  const manifest = JSON.parse(bytes);
  const items = [];
  for (const [file, digest] of Object.entries(manifest.prompts).sort()) {
    if (!/^T[1-9][0-9]?\.txt$/.test(file)) throw Error('Unexpected public prompt filename');
    const data = await readFile(join(packet, 'prompts', file));
    const text = data.toString('utf8');
    if (!text.trim() || data.length > 150000 || hash(data) !== digest || !Buffer.from(text).equals(data)) {
      throw Error('Prompt bytes or hash differ from frozen manifest: ' + file);
    }
    items.push({id:file.slice(0,-4), text, digest, bytes:data.length});
  }
  if (items.length !== 4) throw Error('This benchmark requires four frozen inputs');
  return {items, hash:hash(bytes), packHash:manifest.task_pack_sha256};
}

async function evaluate(model, api, size, item, tokenLimit) {
  const requestStart = now();
  const context = await model.createContext({contextSize:size, sequences:1, threads:4, batchSize:256});
  let session;
  let record;
  try {
    const sequence = context.getSequence();
    const before = sequence.tokenMeter.getState();
    session = new api.LlamaChatSession({
      contextSequence:sequence, systemPrompt:'',
      chatWrapper:new api.QwenChatWrapper({variation:'3', thoughts:'modelInitiated'})
    });
    let firstChunk = null;
    let firstVisible = null;
    const tokensBySegment = {visible:0, thought:0, other:0};
    const promptStart = now();
    const startUtc = new Date().toISOString();
    let result;
    let error = null;
    try {
      result = await session.promptWithMeta(item.text, {
        maxTokens:tokenLimit, temperature:0, seed:42, budgets:{thoughtTokens:0},
        signal:AbortSignal.timeout(120000), stopOnAbortSignal:true,
        onResponseChunk(chunk) {
          if (!chunk.tokens.length) return;
          const time = now();
          firstChunk ??= time;
          if (!chunk.type && chunk.text.trim().length) firstVisible ??= time;
          const segment = !chunk.type ? 'visible' : chunk.segmentType === 'thought' ? 'thought' : 'other';
          tokensBySegment[segment] += chunk.tokens.length;
        }
      });
    } catch (e) {
      error = String(e.message || e);
    }
    const promptMs = elapsed(promptStart);
    const tok = sequence.tokenMeter.diff(before);
    const visible = result?.responseText ?? '';
    // responseText is the library's main reply. Never retain the content of segmented/internal responses.
    record = {
      task_id:item.id, prompt_sha256:item.digest, prompt_bytes:item.bytes, started_utc:startUtc,
      max_output_tokens:tokenLimit, context_size:context.contextSize, batch_size:context.batchSize,
      context_setup_ms:+(promptStart-requestStart).toFixed(3), prompt_wall_ms:promptMs,
      ttft_chunk_ms:firstChunk === null ? null : +(firstChunk-promptStart).toFixed(3),
      ttft_visible_ms:firstVisible === null ? null : +(firstVisible-promptStart).toFixed(3),
      tokens_input:tok.usedInputTokens, tokens_output:tok.usedOutputTokens, emitted_tokens:tokensBySegment,
      meter_output_minus_emitted:tok.usedOutputTokens - Object.values(tokensBySegment).reduce((a,b)=>a+b,0),
      stop_reason:result?.stopReason ?? 'error', error, visible_sha256:hash(visible), visible
    };
  } finally {
    session?.dispose({disposeSequence:false});
    await context.dispose();
  }
  record.request_wall_ms = elapsed(requestStart);
  return record;
}

async function main() {
  const frozen = await inputs(); // No answer key, reference labels or orchestrator output are read.
  await mkdir(output, {mode:0o700}); // Reserve a new direction for this invocation; never overwrite a comparison.
  const pkg = join(runtime,'node_modules','node-llama-cpp');
  const modelPath = join(runtime,'model.gguf');
  const verifyStart = now();
  const modelHash = await fileDigest(modelPath);
  const verifyMs = elapsed(verifyStart);
  const importStart = now();
  const api = await import(pathToFileURL(join(pkg,'dist','index.js')).href);
  const importMs = elapsed(importStart);
  const backendStart = now();
  const llama = await api.getLlama({gpu:'vulkan', build:'never', skipDownload:true, maxThreads:4,
    progressLogs:false, logLevel:api.LlamaLogLevel.error});
  const backendMs = elapsed(backendStart);
  try {
    const loadStart = now();
    const model = await llama.loadModel({modelPath, gpuLayers:'max'});
    const loadMs = elapsed(loadStart);
    const longestRaw = Math.max(...frozen.items.map(item => model.tokenize(item.text).length));
    const size = Math.max(2048, Math.ceil((longestRaw+maxTokens+256)/1024)*1024);
    if (size>Math.min(16384,model.trainContextSize)) throw Error('Inputs exceed configured benchmark context');
    const meta = model.fileInfo.metadata.general;
    const packageData = JSON.parse(await readFile(join(pkg,'package.json'),'utf8'));
    const config = {
      version:1, runtime:'single local LLM', model_name:meta.name, architecture:meta.architecture,
      gguf_file_type:meta.file_type, gguf_sha256:modelHash, gguf_bytes:(await stat(modelPath)).size,
      node:process.version, node_llama_cpp:packageData.version, llama_cpp:llama.llamaCppRelease,
      backend:llama.gpu, build:llama.buildType, gpu:await llama.getGpuDeviceNames(), gpu_layers:model.gpuLayers,
      context_size:size, max_tokens:maxTokens, temperature:0, seed:42, thought_token_budget:0,
      wrapper:'QwenChatWrapper variation=3, thoughts=modelInitiated', additional_system_prompt:'',
      network:false, tools:false, max_threads:4, batch_size:256, repetitions,
      input_manifest_sha256:frozen.hash, public_task_pack_sha256:frozen.packHash,
      prompt_sha256:Object.fromEntries(frozen.items.map(i=>[i.id,i.digest])),
      driver_sha256:hash(await readFile(new URL(import.meta.url))), started_utc:new Date().toISOString(),
      model_hash_read_ms:verifyMs, library_import_ms:importMs, backend_init_ms:backendMs, model_load_ms:loadMs
    };
    await newFile(join(output,'config.json'),json(config));
    const warmText = 'Reply with the number 7.';
    const warm = await evaluate(model,api,size,{id:'warmup',text:warmText,digest:hash(warmText),bytes:Buffer.byteLength(warmText)},32);
    await newFile(join(output,'warmup.json'),json(warm));
    if (warm.error) throw Error('Warm-up failed: ' + warm.error);
    const rows = [];
    for (let rep=0; rep<repetitions; rep++) {
      const folder = join(output,'rep-'+(rep+1));
      await mkdir(folder,{mode:0o700});
      // Rotate the order while keeping each request in a newly created context and session.
      const offset = rep % frozen.items.length;
      const ordered = [...frozen.items.slice(offset), ...frozen.items.slice(0,offset)];
      for (let j=0; j<ordered.length; j++) {
        const item = ordered[j];
        const full = await evaluate(model,api,size,item,maxTokens);
        const {visible,...row} = full;
        Object.assign(row,{repetition:rep+1, order:j+1});
        await newFile(join(folder,item.id+'.txt'),visible);
        await newFile(join(folder,item.id+'.json'),json(row));
        rows.push(row);
      }
    }
    await newFile(join(output,'measurements.json'),json(rows));
    console.log(JSON.stringify({tasks:frozen.items.length, requests:rows.length, errors:rows.filter(r=>r.error).length,
      model:meta.name, completed_utc:new Date().toISOString()}));
  } finally {
    await llama.dispose();
  }
}

main().catch(e=>{ console.error(String(e.message || e)); process.exitCode=1; });
