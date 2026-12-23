"""整理引擎的设置入口与右侧栏失败提示；隔离 WebKit，只用合成数据。"""
import pytest
from frontend_context_webkit import function, pytestmark, webkit  # noqa: F401


@pytest.mark.parametrize('width,theme', [(1200, 'dark'), (390, 'light')])
def test_picker_saves_choice_and_keeps_unavailable_target(webkit, width, theme):
    script = function('app-settings-memory.js', 'renderMemoryEnginePicker') + r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const sent=[];let fail=false;
let state={target:'follow',custom:[],forced:false,choices:[
 {id:'antigravity:g1',engine:'antigravity',engineLabel:'Antigravity',label:'<b>G1</b>'},
 {id:'pi:default',engine:'pi',engineLabel:'Pi',label:'默认模型'},
 {id:'pi:a/b',engine:'pi',engineLabel:'Pi',label:'A · B'}]};
async function api(url,opts={}){
 if(opts.method==='POST'){
  const body=JSON.parse(opts.body);sent.push([url,body]);
  if(fail)throw Error('synthetic failure');
  if(url==='/workbench/memory-engine')state={...state,target:body.target};
 }
 return state;
}
async function run(){
 DeskI18n.setLocale('zh');
 const box=document.querySelector('.sm-memory-engine');let saved=0;
 await renderMemoryEnginePicker(box,()=>{saved++;});
 const select=box.querySelector('select'),note=box.querySelector('.sm-prov-line');
 assert(select.value==='follow'&&select.options[0].textContent==='跟随助理当前引擎','default follows assistant');
 assert(select.options.length===4&&!select.querySelector('b'),'labels stay inert text');
 assert(box.querySelector('label').htmlFor===select.id,'labelled control');
 const box_=box.getBoundingClientRect(),r=select.getBoundingClientRect();
 assert(r.width>0&&r.right<=box_.right+1&&r.right<=innerWidth,'control fits');
 select.value='pi:a/b';await select.onchange();
 assert(JSON.stringify(sent)===JSON.stringify([['/workbench/memory-engine',{target:'pi:a/b'}],
  ['/workbench/agents/run-once',{agent:'memory'}]])&&saved===1,'saves then runs once');
 fail=true;await renderMemoryEnginePicker(box);
 const again=box.querySelector('select');again.value='follow';await again.onchange();
 assert(again.value==='pi:a/b'&&!again.disabled&&box.textContent.includes('synthetic failure'),'failed save restores choice and shows reason');
 state={...state,target:'codex:gone'};await renderMemoryEnginePicker(box);
 assert(box.querySelector('select').value==='codex:gone'&&box.textContent.includes('当前不可用'),'unavailable target stays visible');
 state={...state,forced:true};await renderMemoryEnginePicker(box);
 assert(box.querySelector('select').disabled,'environment override is read-only');
 DeskI18n.setLocale('en');await renderMemoryEnginePicker(box);
 assert(!/[\u4e00-\u9fff]/.test(box.textContent),'english copy complete');
}
'''
    webkit('<div class="settings-center-live"><div class="sm-card"><div class="sm-field sm-memory-engine"></div></div></div>',
           script, width, 844, theme)


def test_sidebar_explains_failure_and_opens_the_setting(webkit):
    script = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationVisible', 'hsSituationSyncMemory')) + r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
function hsSituationArtifactsFolded(){return false;}
function hsSituationMemoryFolded(){return false;}
function openWorkflowMemory(){}
let _smActiveView='engines',opened=0,failure={reason:'engine',detail:'Claude Code：<i>未登录</i>'};
function openSettings(){opened++;}
async function api(){return {items:[],failure};}
async function run(){
 DeskI18n.setLocale('zh');
 const page=document.querySelector('.hs-page');page.innerHTML=hsSituationMarkup();page.classList.add('hs-sit-open');
 const v={el:page,situation:{domain:'fixture'}},host=page.querySelector('.hs-sit-memory-body');
 await hsSituationSyncMemory(v);
 assert(host.textContent.includes('整理失败：Claude Code：<i>未登录</i>')&&!host.querySelector('i'),'reason shown as text');
 assert(!host.textContent.includes('尚无项目记忆'),'failure is not shown as empty');
 host.querySelector('button').click();
 assert(opened===1&&_smActiveView==='system-arrangements','opens the engine setting');
 failure=null;await hsSituationSyncMemory(v,true);
 assert(host.textContent.includes('尚无项目记忆')&&!host.querySelector('button'),'plain empty state unchanged');
}
'''
    webkit('<main class="hs-page overlay-content" style="width:100%;height:844px"></main>', script, 1200, 844)
