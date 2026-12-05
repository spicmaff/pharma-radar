import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {access} from 'node:fs/promises';

async function main() {
  let input = '';
  process.stdin.setEncoding('utf8');
  for await (const chunk of process.stdin) {
    input += chunk;
    if (input.length > 150000) throw Error('input too large');
  }
  const {system = '', prompt, tokens = 700} = JSON.parse(input);
  if (typeof system !== 'string' || typeof prompt !== 'string' || !prompt.trim())
    throw Error('expected system and prompt strings');
  const maxTokens = Math.max(1, Math.min(3072, Math.floor(Number(tokens) || 700)));
  const modelPath = resolve('model.gguf');
  await access(modelPath);
  const {getLlama, LlamaChatSession, QwenChatWrapper, LlamaLogLevel} =
    await import(pathToFileURL(resolve('node_modules/node-llama-cpp/dist/index.js')).href);
  const llama = await getLlama({gpu:'vulkan', build:'never', progressLogs:false,
    logLevel:LlamaLogLevel.error, logger:(_level,msg) => console.error(msg)});
  try {
    const model = await llama.loadModel({modelPath, gpuLayers:'max'});
    const required = model.tokenize(system).length + model.tokenize(prompt).length + maxTokens + 128;
    const contextSize = Math.max(2048, Math.ceil(required / 1024) * 1024);
    if (contextSize > 16384)
      throw Error('prompt and answer exceed context');
    const ctx = await model.createContext({contextSize, sequences:1});
    const sequence = ctx.getSequence();
    const before = sequence.tokenMeter.getState();
    const session = new LlamaChatSession({
      contextSequence:sequence, systemPrompt:system,
      chatWrapper:new QwenChatWrapper({variation:'3',thoughts:'modelInitiated'})
    });
    const inputs=JSON.parse(prompt);
    const grammar=await llama.createGrammarForJsonSchema({
      type:'object',properties:{tasks:{type:'array',minItems:1,maxItems:3,items:{
      type:'object',properties:{metric:{enum:inputs.gaps},method:{enum:inputs.methods}},
      required:['metric','method'],additionalProperties:false}}},
      required:['tasks'],additionalProperties:false
    });
    const raw = await session.prompt(prompt, {
      maxTokens, grammar, temperature:0, budgets:{thoughtTokens:0}, trimWhitespaceSuffix:true
    });
    const reply = raw.replace(/<think>[\s\S]*?(?:<\/think>|$)/gi,'').split(/<\/think>/i).pop().trim();
    const usage = sequence.tokenMeter.diff(before);
    console.log('RADAR_USAGE:' + JSON.stringify({input_tokens:usage.usedInputTokens, output_tokens:usage.usedOutputTokens, loaded_model:model.fileInfo?.metadata?.general?.name}));
    if (!reply) throw Error('empty response');
    return reply;
  } finally {
    await llama.dispose();
  }
}
main().then(reply => console.log('RADAR:' + JSON.stringify(reply))).catch(e => {
  console.error('RADAR_ERROR',e?.message || e?.name || 'unknown');
  process.exitCode = 1;
});
