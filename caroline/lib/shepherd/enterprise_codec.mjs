/** Messages / Responses <-> Pi. Only the calling CLI executes and approves tools. */
import {randomUUID} from 'node:crypto';

function check(ok) { if (!ok) throw new Error('unsupported enterprise message'); }
const object = x => x && typeof x === 'object' && !Array.isArray(x);
const text = x => { check(typeof x === 'string'); return {type:'text', text:x}; };
const uid = prefix => prefix + randomUUID().replaceAll('-', '');
const emptyUsage = {input:0, output:0, cacheRead:0, cacheWrite:0, totalTokens:0,
  cost:{input:0, output:0, cacheRead:0, cacheWrite:0, total:0}};

function block(b, model) {
  if (['text','input_text','output_text'].includes(b.type)) return text(b.text);
  check(model.input.includes('image'));
  let mimeType, data;
  if (b.type === 'image' && b.source.type === 'base64') {
    mimeType=b.source.media_type; data=b.source.data;
  } else if (b.type === 'input_image') {
    const match=/^data:(image\/[\w.+-]+);base64,([A-Za-z0-9+/=]+)$/.exec(b.image_url);
    check(match); [,mimeType,data]=match;
  }
  check(/^image\/(png|jpeg|gif|webp)$/.test(mimeType) && typeof data === 'string' && data);
  return {type:'image',mimeType,data};
}

function toolsFor(tools, claude) {
  const table = new Map();
  for (const t of tools) {
    // Server-hosted tools are never emulated or executed by this bridge.
    if (!claude && !['function','custom'].includes(t.type)) continue;
    const custom = !claude && t.type === 'custom';
    const parameters = custom ? {type:'object',properties:{input:{type:'string'}},required:['input']}
      : claude ? t.input_schema : t.parameters;
    check(t.name && !table.has(t.name) && object(parameters));
    table.set(t.name,{custom, tool:{name:t.name, description:t.description || '', parameters}});
  }
  return table;
}

// Some providers restart tool call ids on every reply. The CLIs pair results by id alone
// and would send the model the first call with another call's result, so a repeated id gets
// a suffix before the CLI sees it. Later requests carry the new id in both directions.
function separateReused(message, used) {
  const content=message.content.map(b=>{
    if (b.type!=='toolCall' || typeof b.id!=='string' || !b.id) return b;
    let id=b.id;
    // Pi may append a provider item id after "|"; results are paired by the part before it.
    for (let n=2; used.has(id); n++) id=b.id.replace(/^[^|]*/,part=>`${part}_r${n}`);
    used.add(id);
    return id===b.id ? b : {...b,id};
  });
  return content.some((b,i)=>b!==message.content[i]) ? {...message,content} : message;
}

export function requestFor(body, model, config, originals) {
  const claude = config.engine === 'claude';
  check(body.model === config.model && !body.previous_response_id);
  const choice=body.tool_choice?.type ?? body.tool_choice ?? 'auto';
  check(choice==='auto' || choice==='none');
  const table = toolsFor(config.allowTools && choice!=='none' ? body.tools || [] : [], claude);
  const system=[], messages=[], pending=new Map(), used=new Set(), timestamp=Date.now();
  const parts = value => typeof value === 'string' ? [text(value)] : value;
  const addSystem = value => {
    for (const b of parts(value)) {
      check(['text','input_text'].includes(b.type)); system.push(text(b.text).text);
    }
  };
  addSystem((claude ? body.system : body.instructions) || '');
  function assistant(b) {
    if (messages.at(-1)?.role !== 'assistant') messages.push({role:'assistant',api:model.api,
      provider:model.provider,model:model.id,content:[],usage:emptyUsage,stopReason:'stop',timestamp});
    messages.at(-1).content.push(b);
  }
  function call(id,name,args) {
    check(typeof id === 'string' && id && name && object(args) && !pending.has(id));
    pending.set(id,name); used.add(id);
    assistant({type:'toolCall', id, name, arguments:args});
    messages.at(-1).stopReason='toolUse';
  }
  function result(id,output,isError=false) {
    check(pending.has(id));
    messages.push({role:'toolResult', toolCallId:id, toolName:pending.get(id), timestamp,
      content:parts(output).map(b=>block(b,model)), isError});
    pending.delete(id);
  }
  const items=claude ? body.messages : body.input;
  for (const item of typeof items==='string' ? [{role:'user',content:items}] : items) {
    if (!claude && item.type==='reasoning') continue;
    if (!claude && item.type==='function_call') {
      call(item.call_id,item.name,JSON.parse(item.arguments)); continue;
    }
    if (!claude && item.type==='custom_tool_call') {
      call(item.call_id,item.name,{input:item.input}); continue;
    }
    if (!claude && ['function_call_output','custom_tool_call_output'].includes(item.type)) {
      result(item.call_id,item.output); continue;
    }
    if (['system','developer'].includes(item.role)) { addSystem(item.content); continue; }
    check(['user','assistant'].includes(item.role));
    const user=[];
    for (const b of parts(item.content)) {
      if (item.role === 'assistant') {
        if (claude && ['thinking','redacted_thinking'].includes(b.type)) continue;
        if (claude && b.type==='tool_use') call(b.id,b.name,b.input);
        else assistant(block(b,model));
      } else if (claude && b.type==='tool_result') result(b.tool_use_id,b.content ?? '',!!b.is_error);
      else user.push(block(b,model));
    }
    if (user.length) messages.push({role:'user', content:user, timestamp});
  }
  check(!pending.size && messages.length);
  // Signed reasoning is kept only in memory for the matching native tool loop.
  for (const [i,msg] of messages.entries()) {
    if (msg.role !== 'assistant') continue;
    const calls=msg.content.filter(b=>b.type==='toolCall');
    const original=originals.get(calls[0]?.id);
    if (original && calls.every(c=>originals.get(c.id)===original) &&
        original.content.filter(b=>b.type==='toolCall').length===calls.length) messages[i]=original;
  }
  return {context:{systemPrompt:system.join('\n\n'),messages,tools:[...table.values()].map(v=>v.tool)},table,used};
}

// Convert a stream once. Only emit complete, validated calls for advertised tools.
export async function reply(stream, config, table, originals, send, used=new Set()) {
  const claude=config.engine==='claude', model=config.model;
  const id=uid(claude?'msg_':'resp_'), output=[];
  const base={id,model, ...(claude?{type:'message',role:'assistant',content:[],stop_reason:null,
    stop_sequence:null,usage:{input_tokens:0,output_tokens:0}}:{object:'response',status:'in_progress',output:[]})};
  const event=(type,fields)=>send({type,...fields});
  const item_id=uid('msg_');
  const index={output_index:0,content_index:0,item_id};
  const message={type:'message',id:item_id,role:'assistant',status:'in_progress',content:[]};
  const part={type:'output_text',text:'',annotations:[]};
  let started=false, emitted='', final;
  function start() {
    if (started) return;
    started=true;
    if (claude) event('message_start',{message:base});
    else event('response.created',{response:base});
  }
  function delta(value) {
    if (!value) return;
    start();
    if (!emitted) {
      if (claude) event('content_block_start',{index:0,content_block:text('')});
      else {
        event('response.output_item.added',{output_index:0,item:message});
        event('response.content_part.added',{...index,part});
      }
    }
    emitted+=value;
    if (claude) event('content_block_delta',{index:0,delta:{type:'text_delta',text:value}});
    else event('response.output_text.delta',{...index,delta:value});
  }
  for await (const e of stream) {
    check(!final);
    if (e.type==='text_delta') delta(e.delta);
    if (e.type==='error') throw new Error('enterprise provider failed');
    if (e.type==='done') final=separateReused(e.message,new Set([...used,...originals.keys()]));
  }
  check(final && ['stop','toolUse','length'].includes(final.stopReason));
  const calls=final.content.filter(b=>b.type==='toolCall');
  const answer=final.content.filter(b=>b.type==='text').map(b=>b.text).join('');
  check((answer || calls.length) && answer.startsWith(emitted));
  check(final.stopReason!=='toolUse' || calls.length);
  check(!calls.length || final.stopReason!=='length');
  const seen=new Set();
  for (const c of calls) {
    check(table.has(c.name) && object(c.arguments) && typeof c.id==='string' && c.id && !seen.has(c.id));
    if (table.get(c.name).custom) check(typeof c.arguments.input==='string');
    seen.add(c.id);
  }
  start(); delta(answer.slice(emitted.length));
  if (answer) {
    if (claude) event('content_block_stop',{index:0});
    else {
      const done={...part,text:answer};
      event('response.output_text.done',{...index,text:answer});
      event('response.content_part.done',{...index,part:done});
      output.push({...message,status:'completed',content:[done]});
      event('response.output_item.done',{output_index:0,item:output[0]});
    }
  }
  for (const [i,c] of calls.entries()) {
    originals.set(c.id,final);
    const args=JSON.stringify(c.arguments);
    if (claude) {
      const index=i+Number(!!answer);
      event('content_block_start',{index,content_block:{type:'tool_use',id:c.id,name:c.name,input:{}}});
      event('content_block_delta',{index,delta:{type:'input_json_delta',partial_json:args}});
      event('content_block_stop',{index});
    } else {
      const custom=table.get(c.name).custom;
      const item={id:uid('fc_'),name:c.name,call_id:c.id,status:'completed',
        ...(custom?{type:'custom_tool_call',input:c.arguments.input}:{type:'function_call',arguments:args})};
      const output_index=output.length;
      event('response.output_item.added',{output_index,item:{...item,status:'in_progress',[custom?'input':'arguments']:''}});
      event('response.output_item.done',{output_index,item});
      output.push(item);
    }
  }
  const u=final.usage || emptyUsage;
  const input=u.input+u.cacheRead+u.cacheWrite;
  check([u.input,u.output,u.cacheRead,u.cacheWrite,input].every(n=>Number.isSafeInteger(n) && n>=0));
  const length=final.stopReason==='length';
  if (claude) {
    event('message_delta',{delta:{stop_reason:calls.length?'tool_use':length?'max_tokens':'end_turn',stop_sequence:null},
      usage:{input_tokens:u.input,cache_read_input_tokens:u.cacheRead,cache_creation_input_tokens:u.cacheWrite,output_tokens:u.output}});
    event('message_stop',{});
  } else {
    const status=length?'incomplete':'completed';
    event('response.'+status,{response:{...base,status,output,
      ...(length?{incomplete_details:{reason:'max_output_tokens'}}:{}),usage:{input_tokens:input,
        input_tokens_details:{cached_tokens:u.cacheRead},output_tokens:u.output,total_tokens:input+u.output}}});
  }
}
