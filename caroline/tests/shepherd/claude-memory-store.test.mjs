import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {EventEmitter} from 'node:events';
import {ShepherdClaudeMemoryStore,claudeStoreTransitionRevision} from '../../lib/shepherd/claude_memory_store.mjs';

const input=new EventEmitter(),key={sessionId:'session',projectKey:'shepherd'};
const entries=[
  {type:'attachment',uuid:'snapshot',attachment:{type:'prompt_snapshot',systemPrompt:['system']}},
  {type:'user',uuid:'user',parentUuid:'snapshot',message:{role:'user',content:'hello'}},
  {type:'assistant',uuid:'assistant',parentUuid:'user',message:{role:'assistant',content:[{type:'text',text:'world'}]}},
];
const expected=createHash('sha256').update(JSON.stringify(entries)).digest('hex');
const store=new ShepherdClaudeMemoryStore(entries,'session',input);
assert.equal(store.size(),3);assert.equal(store.revision(),expected);
assert.equal(store.promptSnapshot().uuid,'snapshot');
const first=await store.load(key);first[0].attachment.systemPrompt[0]='mutated';
assert.equal((await store.load(key))[0].attachment.systemPrompt[0],'system');
await store.append(key,[entries[1]]);assert.equal(store.size(),3);
// Claude CLI decorates a loaded cross-engine user entry with a derived slug.
// That mirror replay is non-semantic and must not rewrite the archived bytes.
await store.append(key,[{...entries[1],slug:'derived-display-slug'}]);assert.equal(store.size(),3);
assert.equal(store.revision(),expected);
await assert.rejects(()=>store.append(key,[{...entries[1],slug:'derived-display-slug',
  message:{role:'user',content:'different'}}]),/UUID conflict/);
const boundary={type:'system',subtype:'compact_boundary',uuid:'boundary',parentUuid:'assistant'};
const summary={type:'user',uuid:'summary',parentUuid:'boundary',isCompactSummary:true,message:{role:'user',content:'short'}};
await store.append(key,[boundary,summary]);
assert.equal(store.revision(),createHash('sha256').update(JSON.stringify([...entries,boundary,summary])).digest('hex'));
assert.deepEqual(store.checkpointEntries().map(row=>row.uuid),['snapshot','boundary','summary']);
assert.equal(store.lastUuid(),'summary');

// The cross-language receipt hashes the exact JSON.stringify payloads emitted
// by the Bridge; it must not depend on another runtime recreating those bytes.
const receiptEntries=[{cost:1e-7,negativeZero:-0,'10':'ten','2':'two',text:'\ud800'},
                      {cost:1.0,text:'雪'}];
const receiptPayloads=receiptEntries.map(JSON.stringify);
const receiptHash=createHash('sha256').update(
  `claude-store-transition-v1\0${'a'.repeat(64)}\0[${receiptPayloads.join(',')}]`).digest('hex');
assert.equal(claudeStoreTransitionRevision('a'.repeat(64),receiptPayloads),receiptHash);
assert.equal(receiptPayloads[0],'{"2":"two","10":"ten","cost":1e-7,"negativeZero":0,"text":"\\ud800"}');

// A lost archive acknowledgement poisons this host. Retrying the same UUID may
// not be treated as an already-durable success.
const lostInput=new EventEmitter(),lost=new ShepherdClaudeMemoryStore([], 'session', lostInput,{ackTimeoutMs:5});
lost.recording=true;const frames=[],write=process.stdout.write;
process.stdout.write=value=>{frames.push(String(value));return true;};
await assert.rejects(()=>lost.append(key,[entries[1]]),/acknowledgement timeout/);
await assert.rejects(()=>lost.append(key,[entries[1]]),/acknowledgement timeout/);
process.stdout.write=write;
assert.equal(frames.length,1);

// Cancellation while an archive write awaits acknowledgement must not discard
// it: the host still acknowledges, and the interrupted turn settles normally.
const cancelInput=new EventEmitter(),cancelFrames=[];
const cancelled=new ShepherdClaudeMemoryStore([], 'session',cancelInput,{ackTimeoutMs:5000});
cancelled.recording=true;
process.stdout.write=value=>{cancelFrames.push(JSON.parse(value));return true;};
const ackLast=()=>cancelInput.emit('line',JSON.stringify({type:'archive_ack',id:cancelFrames.at(-1).id}));
let settled=false;
const waiting=cancelled.append(key,[entries[1]]).then(()=>{settled=true;});
cancelInput.emit('line',JSON.stringify({type:'cancel'}));
await new Promise(resolve=>setImmediate(resolve));
assert.equal(settled,false); // cancel is not an acknowledgement either
assert.throws(()=>cancelled.seal(),/unacknowledged writes/);
ackLast();await waiting;
const afterCancel=cancelled.append(key,[entries[2]]);ackLast();await afterCancel;
assert.equal(cancelFrames.length,2);cancelled.seal();
// Without an acknowledgement, a cancelled write still fails closed.
const silentInput=new EventEmitter();
const silent=new ShepherdClaudeMemoryStore([], 'session',silentInput,{ackTimeoutMs:5});
silent.recording=true;const unanswered=silent.append(key,[entries[1]]);
silentInput.emit('line',JSON.stringify({type:'cancel'}));
await assert.rejects(()=>unanswered,/acknowledgement timeout/);
assert.throws(()=>silent.seal(),/acknowledgement timeout/);
const closedInput=new EventEmitter();
const closed=new ShepherdClaudeMemoryStore([], 'session',closedInput,{ackTimeoutMs:5000});
closed.recording=true;const orphaned=closed.append(key,[entries[1]]);
closedInput.emit('line',JSON.stringify({type:'cancel'}));closedInput.emit('close');
await assert.rejects(()=>orphaned,/host disconnected/);
process.stdout.write=write;

const broken=new ShepherdClaudeMemoryStore([], 'session',new EventEmitter());broken.recording=true;
let attempts=0;process.stdout.write=()=>{attempts++;throw Object.assign(new Error('broken pipe'),{code:'EPIPE'});};
await assert.rejects(()=>broken.append(key,[entries[2]]),/broken pipe/);
await assert.rejects(()=>broken.append(key,[entries[2]]),/broken pipe/);
process.stdout.write=write;assert.equal(attempts,1);
// A committed resident prefix must never acquire unarchived idle writes.
for (const added of [[{type:'queue-operation',operation:'enqueue'}],
    [{...entries[1],message:{role:'user',content:'changed'}}],
    [entries[1],{type:'assistant',uuid:'late'}]]) {
  const idle=new ShepherdClaudeMemoryStore(entries,'session',new EventEmitter());
  idle.seal();
  await idle.append(key,[entries[1]]); // identical replay is harmless
  await idle.append(key,[{...entries[1],slug:'derived-display-slug'}]);
  await assert.rejects(()=>idle.append(key,added),/outside an active turn/);
  assert.equal(idle.size(),3);assert.equal(idle.revision(),expected);
  assert.throws(()=>idle.beginTurn(),/outside an active turn/);
}
const resumedInput=new EventEmitter();
const resumed=new ShepherdClaudeMemoryStore(entries,'session',resumedInput);
resumed.seal();resumed.beginPredispatch();
process.stdout.write=value=>{
  const frame=JSON.parse(value);
  assert.deepEqual(frame.entryPayloads,frame.entries.map(JSON.stringify));
  queueMicrotask(()=>resumedInput.emit('line',JSON.stringify({type:'archive_ack',id:frame.id})));
  return true;
};
try {
  await resumed.append(key,[boundary]);
  assert.equal(resumed.size(),3); // pre-dispatch writes remain outside the trusted prefix
  const begin=resumed.beginTurn();
  assert.throws(()=>resumed.seal(),/unacknowledged/);
  await begin;resumed.seal();
} finally {process.stdout.write=write;}
assert.equal(resumed.size(),4);
// Foreground Agent children mirror under their own subpath. They are archived
// with the active turn but never join the parent prefix or its revision.
{
  const childInput=new EventEmitter(),frames=[];
  const parent=new ShepherdClaudeMemoryStore(entries,'session',childInput);
  const before=parent.revision();
  const childKey={...key,subpath:'subagents/agent-a55e7e6727762b7b2'};
  const meta={type:'agent_metadata',agentType:'general-purpose',toolUseId:'toolu_1'};
  const childUser={type:'user',uuid:'child-user',isSidechain:true,message:{role:'user',content:'go'}};
  process.stdout.write=value=>{
    const frame=JSON.parse(value);frames.push(frame);
    queueMicrotask(()=>childInput.emit('line',JSON.stringify({type:'archive_ack',id:frame.id})));
    return true;
  };
  try {
    parent.recording=true;
    await parent.append(childKey,[meta]);
    await parent.append(childKey,[childUser,childUser]);
    await assert.rejects(()=>parent.append(childKey,[{...childUser,message:{role:'user',content:'x'}}]),/UUID conflict/);
    parent.recording=false;parent.sealed=true;
    await parent.append(childKey,[meta,childUser]); // late identical mirror flush is harmless
  } finally {process.stdout.write=write;}
  assert.deepEqual(frames.map(frame=>[frame.type,frame.subpath,frame.entries.length]),
    [['archive_child','subagents/agent-a55e7e6727762b7b2',1],
     ['archive_child','subagents/agent-a55e7e6727762b7b2',1]]);
  assert.equal(parent.size(),3);assert.equal(parent.revision(),before);
  assert.deepEqual(await parent.listSubkeys(key),['subagents/agent-a55e7e6727762b7b2']);
  assert.deepEqual((await parent.load(childKey)).map(row=>row.type),['agent_metadata','user']);
  assert.equal(await parent.load({...key,subpath:'subagents/agent-unknown'}),null);
  // New child work after the turn result has no owner.
  await assert.rejects(()=>parent.append(childKey,[{type:'assistant',uuid:'late-child'}]),
    /child write outside an active turn/);
  // Background Workflow children (and any other subpath) stay unsupported.
  for (const subpath of ['subagents/workflows/wf_1/agent-a1','subagents/agent-a/../x','',7]) {
    const other=new ShepherdClaudeMemoryStore(entries,'session',new EventEmitter());other.recording=true;
    await assert.rejects(()=>other.append({...key,subpath},[meta]),/subpath unsupported/);
    await assert.rejects(()=>other.load({...key,subpath}),/subpath unsupported/);
  }
  await assert.rejects(()=>parent.append({...childKey,sessionId:'other'},[meta]),/identity mismatch/);
}
console.log(JSON.stringify({ok:true,size:store.size()}));
