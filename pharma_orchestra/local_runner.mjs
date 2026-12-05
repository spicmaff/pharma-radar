// Isolated one-shot local inference. No downloading, compiling, or service setup.
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {access} from 'node:fs/promises';

class RunnerError extends Error {
  constructor(code, diagnostics = null) { super(code); this.code = code; this.diagnostics = diagnostics; }
}

// node-llama-cpp 3.22.4 requires every declared object property.
// Numeric bounds/uniqueItems are enforced again by Python after generation.
function grammarSchema(schema) {
  if (typeof schema !== 'object' || schema === null || Array.isArray(schema))
    throw new RunnerError('unsupported_grammar_schema');
  if (schema.allOf) throw new RunnerError('unsupported_grammar_schema');
  const out = {};
  for (const key of ['type', 'const', 'enum', '$ref', 'minLength', 'maxLength',
                     'minItems', 'maxItems', 'minProperties', 'maxProperties']) {
    if (Object.hasOwn(schema, key)) out[key] = schema[key];
  }
  if (schema.anyOf || schema.oneOf)
    out.oneOf = (schema.anyOf || schema.oneOf).map(grammarSchema);
  if (schema.$defs)
    out.$defs = Object.fromEntries(Object.entries(schema.$defs).map(([k, v]) => [k, grammarSchema(v)]));
  if (schema.properties) {
    const required = new Set(schema.required || []);
    if (Object.keys(schema.properties).some(k => !required.has(k)))
      throw new RunnerError('optional_properties_unsupported');
    out.properties = Object.fromEntries(Object.entries(schema.properties).map(([k, v]) => [k, grammarSchema(v)]));
  }
  if (schema.items !== undefined) out.items = grammarSchema(schema.items);
  if (schema.type === 'object') {
    const extra = schema.additionalProperties ?? true;
    out.additionalProperties = typeof extra === 'boolean' ? extra : grammarSchema(extra);
  }
  return out;
}

const phaseStart=performance.now();
const timings={runtime_import_ms:null,llama_init_ms:null,load_ms:null,grammar_ms:null,
  context_ms:null,inference_ms:null,dispose_ms:null,total_ms:null};
function measured(phase,started){
  timings[phase+'_ms']=Math.max(0,performance.now()-started);
  process.stdout.write('ORCHESTRA_METRICS:'+JSON.stringify({
    schema:'local-model-phase-timing/1',phase,cache_mode:'cold_per_call',...timings})+'\n');
}
async function main() {
  let input = '';
  process.stdin.setEncoding('utf8');
  for await (const chunk of process.stdin) {
    input += chunk;
    if (Buffer.byteLength(input, 'utf8') > 300000)
      throw new RunnerError('request_limit');
  }
  let body;
  try { body = JSON.parse(input); }
  catch { throw new RunnerError('invalid_request'); }
  const {system, prompt, schema, max_output_tokens: maxTokens, context_limit: limit, gpu} = body;
  if (typeof system !== 'string' || typeof prompt !== 'string' || !prompt.trim() ||
      !Number.isInteger(maxTokens) || maxTokens < 1 || maxTokens > 8192 ||
      !Number.isInteger(limit) || limit < 2048 || limit > 40960 ||
      !['vulkan', 'cuda', false].includes(gpu))
    throw new RunnerError('invalid_request');
  const projected = grammarSchema(schema);
  const modelPath = resolve('model.gguf');
  await access(modelPath);
  let stamp=performance.now();
  const {getLlama, LlamaChatSession, QwenChatWrapper, LlamaLogLevel} =
    await import(pathToFileURL(resolve('node_modules/node-llama-cpp/dist/index.js')).href);
  measured('runtime_import',stamp);stamp=performance.now();
  const llama = await getLlama({
    gpu, build: 'never', skipDownload: true, maxThreads: 4, progressLogs: false,
    logLevel: LlamaLogLevel.error, logger: () => {}
  });
  measured('llama_init',stamp);
  let result;
  try {
    stamp=performance.now();
    const model = await llama.loadModel({modelPath, gpuLayers: gpu === false ? 0 : 'max'});
    measured('load',stamp);
    const required = model.tokenize(system).length + model.tokenize(prompt).length + maxTokens + 512;
    const contextSize = Math.max(2048, Math.ceil(required / 1024) * 1024);
    if (contextSize > Math.min(limit, model.trainContextSize))
      throw new RunnerError('context_limit');
    stamp=performance.now();
    const grammar = await llama.createGrammarForJsonSchema(projected);
    measured('grammar',stamp);stamp=performance.now();
    const ctx = await model.createContext({contextSize, sequences: 1});
    const sequence = ctx.getSequence();
    const before = sequence.tokenMeter.getState();
    const session = new LlamaChatSession({
      contextSequence: sequence, systemPrompt: system,
      chatWrapper: new QwenChatWrapper({variation: '3', thoughts: 'modelInitiated'})
    });
    measured('context',stamp);stamp=performance.now();
    const answer = await session.promptWithMeta(prompt, {
      maxTokens, temperature: 0, seed: 0, budgets: {thoughtTokens: 0},
      grammar, trimWhitespaceSuffix: true
    });
    measured('inference',stamp);
    const usage = sequence.tokenMeter.diff(before);
    if (answer.stopReason === 'maxTokens' || answer.stopReason === 'abort') {
      // Numeric meter only. An incomplete generation never becomes a reply;
      // partial model/source prose is neither emitted nor admitted.
      const diagnostics = {stop_reason: answer.stopReason,
        input_tokens: usage.usedInputTokens, output_tokens: usage.usedOutputTokens};
      process.stdout.write('ORCHESTRA_FAILED_USAGE:'+JSON.stringify({
        schema:'local-model-failed-usage/1',code:'incomplete_generation',...diagnostics
      })+'\n');
      // Preserve the bounded legacy diagnostic stream for compatible consumers.
      throw new RunnerError('incomplete_generation', diagnostics);
    }
    const raw = answer.responseText.trim();
    let parsed;
    try { parsed = grammar.parse(raw); }
    catch { throw new RunnerError('invalid_json'); }
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed))
      throw new RunnerError('schema_mismatch');
    result = {
      text: raw,
      model: model.fileInfo?.metadata?.general?.name || 'unknown_local_gguf',
      input_tokens: usage.usedInputTokens,
      output_tokens: usage.usedOutputTokens,
      stop_reason: answer.stopReason
    };
  } finally {
    stamp=performance.now();
    await llama.dispose();
    measured('dispose',stamp);
  }
  timings.total_ms=Math.max(0,performance.now()-phaseStart);
  measured('total',phaseStart);
  process.stdout.write('ORCHESTRA_REPLY:' + JSON.stringify(result) + '\n');
}

main().catch(error => {
  const code = error instanceof RunnerError ? error.code : 'model_failed';
  // Never emit prompts, private source text, or arbitrary runtime diagnostics.
  if (error instanceof RunnerError && error.diagnostics)
    process.stderr.write('ORCHESTRA_FAILURE:' + JSON.stringify(error.diagnostics) + '\n');
  process.stderr.write('ORCHESTRA_ERROR:' + code + '\n');
  process.exitCode = 1;
});
