"""信息栏「安排」分区：入口常驻、只列相关项、待确认优先；隔离 WebKit，只用合成数据。"""
import pytest
from frontend_context_webkit import function, webkit, pytestmark as _webkit_mark  # noqa: F401

pytestmark = [_webkit_mark, pytest.mark.desktop]
TASKS = ("hsTasksStatus", "hsTasksWire", "hsSituationArrangementItems", "hsSituationArrangementState",
         "hsSituationArrangementsOpen", "hsSituationArrangementsPaint", "hsSituationArrangementsSync",
         "hsSituationArrangementsWire")

SETUP = "\n".join([function("app-chat-situation.js", "hsSituationMarkup")]
                  + [function("app-chat-tasksbar.js", name) for name in TASKS]) + r'''
const DESKTOP="_desktop",_arrOpen=new Set(),opened=[],sheets=[];let _arrFilter="paused",_arrQuery="x",offline=false;
function hsSituationArtifactsFolded(){return false;} function hsSituationMemoryFolded(){return true;}
function hsSituationVisible(){return true;} function hsOpenTaskCreateDialog(){sheets.push("task");}
async function hsSessionDomain(){return "as-1";}
function _arrNext(){return "3 分钟后";}
function openArrangementsPage(){opened.push([_arrFilter,_arrQuery,[..._arrOpen]]);}
function _arrEditSheet(item,opts){sheets.push([item,opts.sessionID]);}
const at=(id,target,more={})=>({id,name:"安排 "+id,confirmed:true,enabled:true,next_at:9,target,trigger:{kind:"daily"},...more});
let items=[at("a",{mode:"session",session_id:"adp_me"}),at("b",{mode:"session",session_id:"adp_other"}),
 at("c",{mode:"new",domain:"as-1"},{last_run:{status:"failed"}}),at("d",{mode:"new",domain:"as-2"}),
 at("e",{mode:"session",session_id:"adp_other"},{confirmed:false,name:"一条由助理创建、名称相当长的待确认安排"})];
async function api(){if(offline)throw Error("offline");return {items};}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
function view(){
 const el=document.createElement("main");el.className="hs-page overlay-content hs-sit-open";el.style.cssText="height:844px;width:100%";
 el.innerHTML='<div class="hs-stream"></div>'+hsSituationMarkup();document.body.appendChild(el);
 const v={el,sid:"adp_me"};hsTasksWire(v);hsSituationArrangementsWire(v);return v;
}
'''


@pytest.mark.parametrize("theme,width", [("dark", 1200), ("light", 390)])
def test_entry_lists_related_schedules_and_puts_pending_first(webkit, theme, width):
    webkit("", SETUP + r'''
async function run(){
 const v=view(),box=v.el.querySelector(".hs-sit-arrangements"),q=s=>box.querySelector(s);
 await hsSituationArrangementsSync(v);
 const rows=()=>[...box.querySelectorAll(".hs-sit-task-row")];
 assert(rows().map(r=>r.lastChild.textContent).join()==="待你确认,3 分钟后,需处理","related only, pending first");
 assert(q(".hs-sit-tasks-count").textContent==="1 项待确认","pending is visible while collapsed");
 assert(getComputedStyle(q(".hs-sit-tasks-body")).display==="none","collapsed like tasks");
 q(".hs-sit-tasks-head").click();
 assert(getComputedStyle(q(".hs-sit-tasks-body")).display!=="none"&&q(".hs-sit-tasks-head").getAttribute("aria-expanded")==="true","opens");
 assert(v.el.querySelector(".hs-sit-tasks:not(.hs-sit-arrangements) .hs-sit-tasks-body").hidden,"tasks section is independent");
 for(const node of [q(".hs-sit-task-add"),q(".hs-sit-arrangements-all"),...rows()]){
  const r=node.getBoundingClientRect(),b=box.getBoundingClientRect();
  assert(r.width>0&&r.height>0&&r.left>=b.left-6&&r.right<=b.right+6,"control visible and inside panel");}
 rows()[0].click();
 assert(JSON.stringify(opened[0])==='["all","",["arr:desktop:e"]]',"row opens expanded without stale filters");
 q(".hs-sit-task-add").click();assert(sheets[0][0]===null&&sheets[0][1]==="adp_me","new schedule targets this conversation");
 offline=true;await hsSituationArrangementsSync(v);
 assert(rows().length===3&&!q(".hs-sit-task-status").hidden,"failed refresh keeps the list and says so");
 offline=false;items=[];await hsSituationArrangementsSync(v);
 assert(getComputedStyle(box).display!=="none"&&q(".hs-sit-task-status").textContent==="暂无相关安排","entry stays when empty");
}''', width, 844, theme)
