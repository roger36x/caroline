/** One Pi model runtime per Freehand turn. Never instantiate a Pi agent or execute tools. */
import {createInterface} from 'node:readline';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {configurePiHttp, loadPiFactory} from './pi_sdk.mjs';

const emit = obj => process.stdout.write(JSON.stringify(obj) + '\n');
const requireValid = value => { if (!value) throw new Error('protocol'); };
const zero = {input:0, output:0, cacheRead:0, cacheWrite:0, totalTokens:0,
  cost:{input:0, output:0, cacheRead:0, cacheWrite:0, total:0}};

function blocks(parts, model) {
  if (typeof parts === 'string') return [{type:'text', text:parts}];
  return parts.map(p => {
    if (['input_text','output_text','text'].includes(p.type) && typeof p.text === 'string')
      return {type:'text', text:p.text};
    requireValid(p.type === 'input_image' && model.input.includes('image'));
    const match = /^data:(image\/[\w.+-]+);base64,([A-Za-z0-9+/=]+)$/.exec(p.image_url);
    requireValid(match);
    return {type:'image', mimeType:match[1], data:match[2]};
  });
}

export function contextFor(req, model, originals = new Map()) {
  const messages = [], pending = new Map(), positions = new Map();
  const timestamp = Date.now();
  for (const [index, item] of req.items.entries()) {
    if (item.type === 'function_call_output') {
      const name = pending.get(item.call_id);
      requireValid(name);
      pending.delete(item.call_id);
      messages.push({role:'toolResult', toolCallId:item.call_id, toolName:name,
        content:blocks(item.output, model), isError:false, timestamp});
    } else if (item.type === 'function_call' || item.role === 'assistant') {
      let msg = messages.at(-1);
      if (msg?.role !== 'assistant') {
        msg = {role:'assistant', api:model.api, provider:model.provider, model:model.id,
          content:[], usage:zero, stopReason:'stop', timestamp};
        messages.push(msg);
        positions.set(msg, index);
      }
      if (item.type === 'function_call') {
        requireValid(item.call_id && item.name && !pending.has(item.call_id));
        pending.set(item.call_id, item.name);
        msg.stopReason = 'toolUse';
        msg.content.push({type:'toolCall', id:item.call_id, name:item.name, arguments:JSON.parse(item.arguments)});
      } else msg.content.push(...blocks(item.content, model));
    } else {
      requireValid(['user', 'developer'].includes(item.role));
      const content = blocks(item.content, model);
      if (item.role === 'developer') content.unshift({type:'text', text:'[Freehand note]\n'});
      messages.push({role:'user', content, timestamp});
    }
  }
  requireValid(!pending.size);
  // Reuse signed provider blocks only within this tool loop. They never enter public history.
  for (let i=0; i<messages.length; i++) {
    const m = messages[i];
    if (m.role !== 'assistant') continue;
    const call = m.content.find(b => b.type === 'toolCall');
    const original = originals.get(positions.get(m));
    if (call && original && original.content.some(b => b.type === 'toolCall' && b.id === call.id))
      messages[i] = original;
  }
  const tools = req.tools.map(t => {
    requireValid(['bash','edit','write'].includes(t.name) && t.parameters);
    return {name:t.name, description:t.description, parameters:t.parameters};
  });
  return {systemPrompt:req.system, messages, tools};
}

export function responseFor(msg, tools) {
  requireValid(['stop','toolUse'].includes(msg.stopReason));
  const output = [], calls = new Set();
  for (const block of msg.content) {
    if (block.type === 'thinking') continue;
    if (block.type === 'text') {
      requireValid(typeof block.text === 'string');
      output.push({type:'message', role:'assistant', content:[{type:'output_text', text:block.text}]});
    } else {
      requireValid(block.type === 'toolCall' && tools.some(t => t.name === block.name) &&
        typeof block.id === 'string' && block.id && !calls.has(block.id) &&
        typeof (block.name === 'bash' ? block.arguments?.command : block.arguments?.file_path) === 'string');
      calls.add(block.id);
      output.push({type:'function_call', name:block.name, call_id:block.id, arguments:JSON.stringify(block.arguments)});
    }
  }
  requireValid(output.length && (msg.stopReason !== 'toolUse' || calls.size));
  const u = msg.usage;
  const usage = {input_tokens:u.input + u.cacheRead + u.cacheWrite, output_tokens:u.output,
    input_tokens_details:{cached_tokens:u.cacheRead, cache_write_tokens:u.cacheWrite},
    output_tokens_details:{reasoning_tokens:u.reasoning || 0}, cost_usd:u.cost?.total};
  requireValid([usage.input_tokens,usage.output_tokens].every(n => Number.isSafeInteger(n) && n>=0));
  return {model:msg.model, status:'completed', output, usage};
}

export async function runtimeFor(root, extensions) {
  const load = p => import(pathToFileURL(join(root, 'dist', p)).href);
  const [{getAgentDir}, {SettingsManager}, sdk] = await Promise.all([
    load('config.js'), load('core/settings-manager.js'), loadPiFactory(root)]);
  const cwd = process.cwd(), agentDir = getAgentDir();
  const settingsManager = SettingsManager.inMemory(SettingsManager.create(cwd,agentDir).getGlobalSettings());
  await configurePiHttp(root, settingsManager);
  const services = await sdk.createAgentSessionServices({cwd, agentDir, settingsManager,
    modelRuntimeSignal:AbortSignal.timeout(15000), resourceLoaderOptions:{noExtensions:true,
      additionalExtensionPaths:extensions, noSkills:true, noPromptTemplates:true, noThemes:true, noContextFiles:true}});
  requireValid(!services.resourceLoader.getExtensions().errors.length);
  return services.modelRuntime;
}

async function main() {
  const [root, , provider, , key, ...args] = process.argv.slice(2);
  const input = createInterface({input:process.stdin, crlfDelay:Infinity});
  const lines = input[Symbol.asyncIterator]();
  const config = JSON.parse((await lines.next()).value);
  requireValid(typeof config.sessionId === 'string' && config.sessionId.length > 0);
  const runtime = await runtimeFor(root, args.filter((_, i) => i%2));
  const models = await runtime.getAvailable(provider, {signal:AbortSignal.timeout(15000)});
  const model = models.find(m => m.provider === provider && `${m.provider}/${m.id}` === key);
  requireValid(model && typeof runtime.streamSimple === 'function' &&
    (model.contextWindow || 0) === config.window && JSON.stringify(model.input || []) === JSON.stringify(config.input));
  const map = model.thinkingLevelMap || {};
  requireValid(model.reasoning ? map[config.effort] !== null &&
    (!['xhigh','max'].includes(config.effort) || typeof map[config.effort] === 'string') : config.effort === 'off');
  emit({type:'ready', model:key});
  const originals = new Map();
  for await (const line of lines) {
    const req = JSON.parse(line);
    const ctx = contextFor(req, model, originals);
    const options = {reasoning:config.effort, sessionId:config.sessionId};
    if (req.limit > 0) options.maxTokens = Math.min(req.limit, model.maxTokens || req.limit);
    const stream = runtime.streamSimple(model, ctx, options);
    let terminal, thought = false;
    for await (const e of stream) {
      requireValid(!terminal);
      if (e.type === 'text_delta') emit({type:'delta', text:e.delta});
      if (e.type === 'thinking_start') thought = false;
      if (e.type === 'thinking_delta' && typeof e.delta === 'string') {
        emit({type:'thinking', text:e.delta}); thought ||= !!e.delta.trim();
      }
      // Some providers return the readable text only when the block completes.
      if (e.type === 'thinking_end' && !thought && typeof e.content === 'string' && e.content.trim())
        emit({type:'thinking', text:e.content});
      if (e.type === 'thinking_end') emit({type:'thinking', text:'\n\n'});
      if (e.type === 'done' || e.type === 'error') terminal = e;
    }
    requireValid(terminal);
    if (terminal.type === 'error') {
      const overflow = /context_length_exceeded|context window exceeded|maximum context length/i.test(terminal.error?.errorMessage || '');
      emit({type:'error', reason:overflow ? 'context' : 'provider'});
    } else {
      const response = responseFor(terminal.message, ctx.tools);
      if (response.output.some(item => item.type === 'function_call'))
        originals.set(req.items.length, terminal.message);
      emit({type:'response', response});
    }
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(() => {
    emit({type:'error', reason:'bridge'});
    process.exitCode = 1;
    process.stdin.destroy();
  });
}
