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
}
