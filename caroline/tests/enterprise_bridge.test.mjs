import {test} from 'node:test';
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {once} from 'node:events';
import {serverFor} from '../lib/shepherd/enterprise_bridge.mjs';
import {reply,requestFor} from '../lib/shepherd/enterprise_codec.mjs';

const model={id:'demo',api:'fixture',provider:'local',input:['text']};
for (const engine of ['claude','codex']) {
  const claude=engine==='claude';
  const config={engine,model:'test',levels:['off'],access:randomUUID(),allowTools:true};
  const body={model:'test',stream:true,[claude?'messages':'input']:[{role:'user',content:'question'}]};
  test(`${engine}: loopback, authorization, exact destination, failure without replay`,async t=>{
    let count=0;
    const runtime={async *streamSimple(){count++;yield {type:'error',error:{errorMessage:'private diagnostic'}};}};
    const server=serverFor(config,runtime,model);
    server.listen(0,'127.0.0.1'); await once(server,'listening');
    t.after(()=>server.close());
    const url=`http://127.0.0.1:${server.address().port}/v1/`+(claude?'messages':'responses');
    const auth=claude?{'x-api-key':config.access}:{authorization:`Bearer ${config.access}`};
    const post=(data,headers=auth,endpoint=url)=>fetch(endpoint,{method:'POST',headers,body:JSON.stringify(data)});
    assert.equal((await post(body,{})).status,403);
    assert.equal((await post(body,{...auth,origin:'http://localhost'})).status,403);
    assert.equal((await post(body,auth,url+'/other')).status,404);
    assert.equal((await post({...body,model:'wrong'})).status,400);
    assert.equal(count,0);
    const failed=await post(body);
    assert.equal(failed.status,400);
    assert.ok(!(await failed.text()).includes('private diagnostic'));
    assert.equal((await post(body)).status,400);
    assert.equal(count,1);
  });
  test(`${engine}: unsupported input, unauthorized tools and unpaired results fail closed`,async ()=>{
    const req=content=>({...body,[claude?'messages':'input']:[{role:'user',content:[content]}]});
    const image=claude?{type:'image',source:{type:'base64',media_type:'image/png',data:'AA=='}}
                      :{type:'input_image',image_url:'data:image/png;base64,AA=='};
    assert.throws(()=>requestFor(req(image),model,config,new Map()));
    const {context}=requestFor(req(image),{...model,input:['image']},config,new Map());
    assert.equal(context.messages[0].content[0].type,'image');
    const orphan=claude?req({type:'tool_result',tool_use_id:'bad',content:'x'})
                       :{...body,input:[{type:'function_call_output',call_id:'bad',output:'x'}]};
    assert.throws(()=>requestFor(orphan,model,config,new Map()));
    const content=[{type:'toolCall',id:'call',name:'not_advertised',arguments:{}}];
    const sent=[];
    await assert.rejects(reply([{type:'done',message:{content,stopReason:'toolUse'}}],config,
      new Map(),new Map(),frame=>sent.push(frame)));
    assert.equal(sent.length,0);
  });
  test(`${engine}: a repeated tool call id is renamed and its result returns to the same call`,async ()=>{
    const tools=[claude?{name:'t',input_schema:{type:'object'}}:{type:'function',name:'t',parameters:{type:'object'}}];
    const originals=new Map(), history=[{role:'user',content:'question'}];
    const send=async (...calls)=>{
      const {context,table,used}=requestFor({...body,tools,[claude?'messages':'input']:history},model,config,originals);
      const sent=[], content=[{type:'thinking',thinking:'',thinkingSignature:'KEEP'},
        ...calls.map(([id,n])=>({type:'toolCall',id,name:'t',arguments:{n}}))];
      await reply([{type:'done',message:{role:'assistant',stopReason:'toolUse',content}}],config,table,originals,
        frame=>sent.push(frame),used);
      const ids=claude?sent.filter(f=>f.content_block?.type==='tool_use').map(f=>f.content_block.id)
        :sent.at(-1).response.output.filter(o=>o.type==='function_call').map(o=>o.call_id);
      calls.forEach(([,n],i)=>history.push(claude
        ?{role:'assistant',content:[{type:'tool_use',id:ids[i],name:'t',input:{n}}]}
        :{type:'function_call',call_id:ids[i],name:'t',arguments:JSON.stringify({n})}));
      // Parallel results may arrive in any order.
      calls.map(([,n],i)=>[n,i]).reverse().forEach(([n,i])=>history.push(claude
        ?{role:'user',content:[{type:'tool_result',tool_use_id:ids[i],content:`r${n}`}]}
        :{type:'function_call_output',call_id:ids[i],output:`r${n}`}));
      return {ids,context};
    };
    assert.deepEqual((await send(['call_0',1])).ids,['call_0']);
    assert.deepEqual((await send(['call_0',2],['call_0',3])).ids,['call_0_r2','call_0_r3']);
    assert.deepEqual((await send(['call_0|item',4])).ids,['call_0|item']);
    assert.deepEqual((await send(['call_0|item',5],['other',6])).ids,['call_0_r2|item','other']);
    const {messages}=requestFor({...body,tools,[claude?'messages':'input']:history},model,config,originals).context;
    const args=new Map(messages.flatMap(m=>m.role==='assistant'?m.content:[])
      .filter(b=>b.type==='toolCall').map(b=>[b.id,b.arguments.n]));
    const results=messages.filter(m=>m.role==='toolResult');
    assert.equal(args.size,6);
    assert.deepEqual(results.map(m=>m.content[0].text),results.map(m=>`r${args.get(m.toolCallId)}`));
    assert.equal(JSON.stringify(messages).split('KEEP').length-1,4);
  });
  test(`${engine}: hidden thinking creates no block, and replayed thinking is not sent upstream`,async ()=>{
    const message={stopReason:'stop',content:[{type:'thinking',thinking:''},{type:'text',text:'ok'}]};
    const sent=[];
    await reply([{type:'thinking_start'},{type:'thinking_delta',delta:'\n\n'},{type:'thinking_end',content:''},
      {type:'done',message}],config,new Map(),new Map(),frame=>sent.push(frame));
    assert.ok(!/"type":"(thinking|reasoning)"/.test(JSON.stringify(sent)));
    const old=claude?[{role:'assistant',content:[{type:'thinking',thinking:'OLD',signature:''},{type:'text',text:'a'}]}]
      :[{type:'reasoning',summary:[{type:'summary_text',text:'OLD'}]},{role:'assistant',content:'a'}];
    const {context}=requestFor({...body,[claude?'messages':'input']:[...old,{role:'user',content:'q'}]},model,config,new Map());
    assert.ok(!JSON.stringify(context).includes('OLD'));
  });
}
