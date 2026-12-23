"""安排的最长执行时间：表单取值、提交与长任务等待；隔离 WebKit，只用合成数据。"""
import re

import pytest
from frontend_context_webkit import ROOT, function, pytestmark, webkit  # noqa: F401


SOURCE = (ROOT / "frontend/app-panel-arrangements.js").read_text(encoding="utf-8")
FILE = "app-panel-arrangements.js"


@pytest.mark.parametrize("width,theme", [(1200, "dark"), (390, "light")])
def test_form_saves_timeout_and_keeps_custom_value(webkit, width, theme):
    script = "\n".join(function(FILE, name) for name in ("_arrTimeoutOptions", "_arrEditSheet")) + r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const _ARR_ENVIRONMENTS={},_arrSection="local",_arrCache={backend:"desktop"},_ARR_DEFAULT_AGENT="_desk",_ARR_ICONS={who:""};
const sent=[];
function _arrEnvironmentAvailable(){return true;}
function _arrAgentOptions(value){return `<option value="${value}" selected>Caroline</option>`;}
function escapeHtml(s){return String(s).replace(/[&<>"]/g,c=>"&#"+c.charCodeAt(0)+";");}
function _arrToday(){return "2030-01-01";}
function _arrFormTrigger(form){return {kind:form.elements.kind.value};}
function _arrTrigger(){return "";}
function _arrAt(){return "";}
function _arrCloseSheet(){}
function _deskNotice(){}
function openArrangementsPage(){}
function _arrSheet(){return document.querySelector(".arr-sheet");}
async function api(url,opts){sent.push([url,opts.method,JSON.parse(opts.body)]);return {ok:true};}
const settle=()=>new Promise(ok=>setTimeout(ok,20));
async function run(){
 _arrEditSheet();
 let form=document.querySelector("form"),pick=form.elements.timeout;
 assert(pick.value==="300","default is five minutes");
 assert([...pick.options].map(x=>x.textContent).join()==="5 分钟,15 分钟,30 分钟,60 分钟","presets");
 const r=pick.getBoundingClientRect(),box=form.getBoundingClientRect();
 assert(r.width>0&&r.right<=box.right+1&&r.right<=innerWidth,"control fits");
 form.elements.instruction.value="发布";pick.value="3600";form.requestSubmit();await settle();
 assert(sent[0][1]==="POST"&&sent[0][2].timeout===3600,"new schedule sends timeout");
 _arrEditSheet({id:"arr_1",instruction:"发布",timeout:1200,enabled:true,trigger:{kind:"manual"}});
 form=document.querySelector("form");
 assert(form.elements.timeout.value==="1200","custom value shown");
 form.requestSubmit();await settle();
 assert(sent[1][1]==="PUT"&&sent[1][2].timeout===1200,"custom value kept");
}
'''
    webkit('<div class="arr-sheet"><div class="arr-sheet-body"></div></div>', script, width, 844, theme)


def test_waiting_follows_backend_limit_and_survives_brief_disconnect(webkit):
    wait = re.search(r"^async function _arrWaitRun\(.*?^}", SOURCE, re.S | re.M).group(0)
    script = wait + r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
function _arrAt(){return "";}
let clock=0,step;
Date.now=()=>clock;
const realTimeout=window.setTimeout;
async function api(){return step();}
async function run(){
 window.setTimeout=(fn,ms)=>{clock+=ms;return realTimeout(fn,0);};
 const at=(status,extra)=>({run:{status,timeout:3600,...extra}});
 // 排队 10 分钟、运行 50 分钟，中间断线两次，仍应等到结果
 let drops=0;
 step=()=>{
  if(clock<600e3)return at("queued");
  if(clock>1200e3&&drops<2){drops++;throw Error("offline");}
  return clock<3600e3?at("running"):at("succeeded",{output:"done"});
 };
 assert((await _arrWaitRun("r")).output==="done"&&drops===2,"waits for a long run");
 clock=0;let started=0;step=()=>{started=started||clock||1;return at("running",{timeout:300});};
 let message="";try{await _arrWaitRun("r");}catch(e){message=e.message;}
 assert(message.includes("可能仍在执行")&&clock>=360e3&&clock<400e3,"stops after the limit plus grace");
 step=()=>{throw Error("offline");};message="";
 try{await _arrWaitRun("r");}catch(e){message=e.message;}
 assert(message.includes("可能仍在执行"),"lost connection is not reported as a failed run");
}
'''
    webkit("<div></div>", script, 390, 844, "dark")
