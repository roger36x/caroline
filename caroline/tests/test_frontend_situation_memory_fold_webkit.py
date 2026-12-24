"""侧栏记忆折叠：真实标记、绑定和CSS；不读取实际记忆或会话。"""
import pytest
from frontend_context_webkit import function, webkit, pytestmark as _webkit_mark  # noqa: F401


pytestmark = [_webkit_mark, pytest.mark.desktop]


@pytest.mark.parametrize('theme,width', [('dark', 1200), ('light', 1200), ('dark', 900), ('light', 900)])
def test_memory_fold_persists_across_views_without_interfering_with_reader(webkit, theme, width):
    script = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationMemoryFolded', 'hsSituationApplyMemoryFold',
        'hsSituationFoldMemory', 'hsSituationVisible', 'hsSituationSyncMemory', 'hsSituationWire')) + r'''
const HS_SIT_MEMORY_FOLD_KEY='synthetic-memory-fold';
const prefs=new Map(),localStorage={getItem:key=>prefs.get(key)||null,setItem:(key,value)=>prefs.set(key,value)};
const _hsViews=new Map(),calls=[],readers=[];
function hsSituationArtifactsFolded(){return false;}
function hsSituationPrefOpen(){return true;}
function hsSituationI18n(){} function hsSituationTipBind(){} function hsSituationPaintChanges(){} function hsTasksWire(){} function hsSituationArrangementsWire(){}
function hsHidden(){return true;}
function projectMemoryBodyHtml(){return '<h2>项目概况</h2><p>Synthetic overview.</p>';}
function openWorkflowMemory(p){readers.push(p);}
async function api(url){calls.push(url);return url.startsWith('/workbench/project-memory')?{items:[{path:'fixture.md'}]}:'Synthetic memory';}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function settle(){await new Promise(r=>setTimeout(r,10));}
function view(parent,hidden=false){
 const el=document.createElement('main');el.className='hs-page overlay-content';
 el.style.cssText='height:844px;width:100%;'+(hidden?'display:none':'');
 el.innerHTML='<div class="hs-stream"></div>'+hsSituationMarkup();parent.appendChild(el);
 const v={el,stream:el.querySelector('.hs-stream'),situation:{domain:'fixture'}};
 _hsViews.set(String(_hsViews.size),v);hsSituationWire(v);return v;
}
async function run(){
 const a=view(document.body),b=view(document.body,true);
 const sec=a.el.querySelector('.hs-sit-memory'),head=sec.querySelector('.hs-sit-memory-head');
 const body=sec.querySelector('.hs-sit-memory-body'),open=sec.querySelector('.hs-sit-memory-open');
 assert(hsSituationMemoryFolded()&&head.getAttribute('aria-expanded')==='false','collapsed by default');
 assert(head.tagName==='BUTTON'&&!head.querySelector('button'),'native keyboard-accessible toggle, no nested buttons');
 await hsSituationSyncMemory(a,true);
 assert(calls.length===0,'collapsed memory does not request data, including forced refresh');
 assert(sec.classList.contains('collapsed')&&head.getAttribute('aria-expanded')==='false','click collapses');
 assert(getComputedStyle(body).display==='none','overview hidden');
 assert(b.el.querySelector('.hs-sit-memory').classList.contains('collapsed'),'other cached view follows');
 const c=view(document.body);
 assert(c.el.querySelector('.hs-sit-memory-head').getAttribute('aria-expanded')==='false','new view restores collapsed preference');
 await hsSituationSyncMemory(c);
 const freshOpen=c.el.querySelector('.hs-sit-memory-open');
 assert(!freshOpen.hidden&&calls.length===0,'fresh folded page has full reader without overview request');
 freshOpen.click();
 assert(readers.length===1&&readers[0].id==='fixture','fresh folded page directly opens full memory');
 readers.length=0;c.el.style.display='none';
 head.click();await settle();
 assert(calls.length===2&&body.textContent.includes('Synthetic overview.'),'expanding reads overview once, hidden pages stay lazy');
 assert(!sec.classList.contains('collapsed')&&head.getAttribute('aria-expanded')==='true','click opens');
 assert(prefs.get(HS_SIT_MEMORY_FOLD_KEY)==='0','explicit expansion preference saved');
 const expanded=view(document.body,true);
 assert(expanded.el.querySelector('.hs-sit-memory-head').getAttribute('aria-expanded')==='true','new view honors explicit expansion');
 assert(!b.el.querySelector('.hs-sit-memory').classList.contains('collapsed'),'all views reopen');
 const n=calls.length;head.click();
 assert(getComputedStyle(body).display==='none'&&!open.hidden,'fold keeps full-reader action available');
 const rect=open.getBoundingClientRect(),h=head.getBoundingClientRect();
 assert(rect.left>h.left+35&&rect.right<h.right,'read action does not overlap title or arrow');
 open.click();
 assert(readers.length===1&&readers[0].id==='fixture'&&sec.classList.contains('collapsed'),'full reader independent of fold');
 head.click();await settle();
 assert(calls.length===n,'reopening uses cache without duplicate requests');
 // Storage failure must not break the control or prevent local folding.
 localStorage.getItem=()=>{throw Error('blocked');};localStorage.setItem=()=>{throw Error('blocked');};
 assert(hsSituationMemoryFolded(),'blocked storage defaults collapsed');
 head.click();assert(sec.classList.contains('collapsed'),'control still works without storage');
 assert(getComputedStyle(body).overflowY==='visible','no nested memory scrollbar introduced');
 for(const v of _hsViews.values())v.situationObserver.disconnect();
}
'''
    webkit('', script, width, 844, theme)
