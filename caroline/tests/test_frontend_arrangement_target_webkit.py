"""安排表单：选择接收会话、等待时限与提交；隔离 WebKit，只用合成数据。"""
import pytest
from frontend_context_webkit import function, pytestmark, webkit  # noqa: F401

FILE = "app-panel-arrangements.js"


@pytest.mark.parametrize("width,theme", [(1200, "dark"), (390, "light")])
def test_form_picks_conversation_and_sends_as_page(webkit, width, theme):
    script = "\n".join(function(FILE, name) for name in (
        "_arrSessionName", "_arrTargetOptions", "_arrExpireOptions", "_arrEditSheet")) + r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const DESKTOP="_desktop",domains=[{id:"_desktop",name:"桌面"},{id:"as-1",name:"Caroline"}];
const _ARR_ENVIRONMENTS={},_arrSection="local",_ARR_ICONS={who:""},_ARR_HEADERS={"X-Caroline-Settings":"1"};
const _arrCache={backend:"desktop",sessionsReady:true,sessions:[
 {id:"adp_1",title:"Freehand 接入与优化，一个相当长的会话标题",domain:"as-1",assistant_child_name:"Monica",time:{updated:2}},
 {id:"adp_2",title:"主线",domain:"as-1",time:{updated:3}}]};
const sent=[],notices=[];
function _arrEnvironmentAvailable(){return true;}
function escapeHtml(s){return String(s).replace(/[&<>"]/g,c=>"&#"+c.charCodeAt(0)+";");}
function _arrToday(){return "2030-01-01";}
function _arrFormTrigger(form){return {kind:form.elements.kind.value};}
function _arrTrigger(){return "";}
function _arrAt(){return "";}
function _arrCloseSheet(){}
function _deskNotice(x){notices.push(x);}
function openArrangementsPage(){}
function _arrSheet(){return document.querySelector(".arr-sheet");}
async function api(url,opts){sent.push([opts.method,JSON.parse(opts.body),opts.headers]);return {ok:true};}
const settle=()=>new Promise(ok=>setTimeout(ok,20));
async function run(){
 _arrEditSheet();
 let form=document.querySelector("form"),pick=form.elements.target;
 assert(pick.value===""&&!form.checkValidity(),"target must be chosen");
 const labels=[...pick.options].map(x=>x.textContent);
 assert(labels[1]==="Caroline · 主线"&&labels[2].startsWith("Monica · "),"assistant names, newest first");
 const r=pick.getBoundingClientRect(),box=form.getBoundingClientRect();
 assert(r.width>0&&r.right<=box.right+1&&r.right<=innerWidth,"control fits");
 form.elements.instruction.value="看反馈群";pick.value="session::adp_1";form.elements.expire.value="60";
 form.requestSubmit();await settle();
 assert(sent[0][0]==="POST"&&sent[0][2]["X-Caroline-Settings"]==="1","page request");
 assert(sent[0][1].target.session_id==="adp_1"&&sent[0][1].expire_minutes===60,"target and expiry");
 _arrEditSheet({id:"arr_1",instruction:"日报",expire_minutes:45,enabled:true,target:{mode:"new",domain:"as-1"},trigger:{kind:"manual"}});
 form=document.querySelector("form");
 assert(form.elements.target.value==="new::as-1"&&form.elements.expire.value==="45","saved values shown");
 form.requestSubmit();await settle();
 assert(sent[1][0]==="PUT"&&sent[1][1].target.mode==="new"&&sent[1][1].expire_minutes===45,"values kept");
 _arrEditSheet({id:"arr_2",instruction:"x",enabled:true,target:{mode:"session",session_id:"adp_gone"},trigger:{kind:"manual"}});
 form=document.querySelector("form");
 assert(form.elements.target.selectedOptions[0].textContent==="原会话不可用","deleted conversation is visible");
}
'''
    webkit('<div class="arr-sheet"><div class="arr-sheet-body"></div></div>', script, width, 844, theme)
