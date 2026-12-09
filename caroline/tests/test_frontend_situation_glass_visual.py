"""信息栏是按钮开合、浮在会话之上的侧栏；隔离 WebKit，不读取真实会话。"""
import pytest
from frontend_context_webkit import function, webkit, pytestmark as _webkit_mark  # noqa: F401

pytestmark = [_webkit_mark, pytest.mark.desktop]


@pytest.mark.parametrize('theme', ['dark', 'light'])
@pytest.mark.parametrize('width', [320, 390, 900, 1600])
def test_sidebar_overlays_chat_without_changing_layout(webkit, theme, width):
    production = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationCompact', 'hsSituationTouchFallback', 'hsSituationPrefOpen',
        'hsSituationSetPrefOpen', 'hsSituationCornerState', 'hsSituationToggleActive',
        'hsSituationAfterToggle'))
    script = production + r'''
const HS_SIT_OPEN_KEY='synthetic-sidebar-pref', DESK_SIDE_SPLIT_MIN=960;
const HS_SIT_COMPACT_MQ='(hover: none) and (pointer: coarse), (max-width: 820px)';
let v,syncs=0;const _hsViews=new Map();
// about:blank 不提供持久存储；用独立存储桩验证生产开关逻辑，不读取用户偏好。
const prefs=new Map(),localStorage={getItem:key=>prefs.get(key)||null,setItem:(key,value)=>prefs.set(key,value),removeItem:key=>prefs.delete(key)};
function hsSituationArtifactsFolded(){return false;}
function hsSituationMemoryFolded(){return false;}
function hsSituationCurrentView(){return v;}
function hsSituationSync(){syncs++;}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function run(){
 localStorage.removeItem(HS_SIT_OPEN_KEY);
 const page=document.querySelector('.hs-page');page.insertAdjacentHTML('beforeend',hsSituationMarkup());
 page.classList.toggle('hs-sit-compact',hsSituationCompact(page));
 v={el:page,situation:{domain:'fixture'}};_hsViews.set('fixture',v);
 const sit=page.querySelector('.hs-sit'),wrap=page.querySelector('.hs-wrap'),composer=page.querySelector('.hs-composer');
 assert(!hsSituationPrefOpen()&&getComputedStyle(sit).display==='none','no automatic sidebar');
 const before=wrap.getBoundingClientRect(),beforeC=composer.getBoundingClientRect();
 assert(hsSituationToggleActive(),'header button opens');
 assert(hsSituationPrefOpen()&&syncs===1,'opening preference and load');
 const r=sit.getBoundingClientRect(),p=page.getBoundingClientRect(),w=wrap.getBoundingClientRect(),c=composer.getBoundingClientRect();
 assert(Math.abs(r.top-p.top)<1&&Math.abs(r.bottom-p.bottom)<1,'full height sidebar');
 assert(Math.abs(r.width-Math.min(320,p.width*.82))<1&&Math.abs(p.right-r.right)<1,'drawer stays flush right without filling chat');
 assert(r.left>p.left+32&&getComputedStyle(composer).visibility==='visible','chat remains visible');
 assert(!sit.contains(document.elementFromPoint(p.left+4,p.top+10)),'left side remains outside the drawer');
 assert(Math.abs(w.width-before.width)<1&&Math.abs(w.right-before.right)<1,'chat layout unchanged');
 assert(Math.abs(c.width-beforeC.width)<1&&Math.abs(c.right-beforeC.right)<1,'input layout unchanged');
 assert(w.right>r.left&&c.right>r.left,'sidebar overlays conversation and input');
 const hit=document.elementFromPoint(r.left+20,c.top+c.height/2);
 assert(hit&&sit.contains(hit),'sidebar stacks above input');
 assert(getComputedStyle(sit).backgroundColor===getComputedStyle(document.querySelector('.br-view')).backgroundColor,'browser blank background');
 assert(getComputedStyle(sit).borderRadius==='0px'&&getComputedStyle(sit).boxShadow!=='none','edge shadow over chat');
 assert(hsSituationToggleActive()&&!hsSituationPrefOpen(),'button closes and remembers');
 assert(getComputedStyle(sit).display==='none'&&Math.abs(wrap.getBoundingClientRect().width-before.width)<1,'closing keeps chat width');
 assert(syncs===1,'closing does not reload');
}
'''
    webkit('<main class="hs-page overlay-content" style="width:100%;height:844px">'
           '<div class="hs-wrap"><div class="hs-body"><div class="hs-stream hs-col">Synthetic chat</div></div></div>'
           '<div class="hs-composer" style="height:80px;flex:0 0 80px">Synthetic input</div></main>'
           '<div class="br-view" style="position:absolute;visibility:hidden"></div>',
           script, width, 844, theme)


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_breakpoint_refresh_restores_open_preference(webkit, theme):
    production = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationCompact', 'hsSituationTouchFallback', 'hsSituationPrefOpen',
        'hsSituationSetPrefOpen', 'hsSituationCornerState', 'hsSituationToggleActive',
        'hsSituationAfterToggle'))
    script = production + r'''
const HS_SIT_OPEN_KEY='synthetic-sidebar-pref', DESK_SIDE_SPLIT_MIN=960;
const HS_SIT_COMPACT_MQ='(hover: none) and (pointer: coarse), (max-width: 820px)';
const prefs=new Map(),localStorage={getItem:key=>prefs.get(key)||null,setItem:(key,value)=>prefs.set(key,value)};
let v;const _hsViews=new Map();
function hsSituationArtifactsFolded(){return false;}
function hsSituationMemoryFolded(){return false;}
function hsSituationCurrentView(){return v;}
function hsSituationSync(){}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function run(){
 const page=document.querySelector('.hs-page');page.innerHTML=hsSituationMarkup();
 v={el:page,situation:{domain:'fixture'}};_hsViews.set('fixture',v);
 const pane=page.querySelector('.hs-sit');
 assert(!hsSituationCornerState().open,'starts closed');
 assert(hsSituationToggleActive()&&hsSituationPrefOpen(),'opens docked');
 page.style.width='900px'; // only the conversation changes width, not the window
 assert(hsSituationCornerState().open&&pane.clientWidth<321,'shrinking keeps the right drawer open and capped');
 page.style.width='350px';
 assert(hsSituationCornerState().open&&pane.clientWidth<290,'drawer fits without filling a narrow conversation');
 page.classList.add('rv-on');
 assert(!hsSituationCornerState().available&&getComputedStyle(pane).display==='none','review takes priority');
 page.classList.remove('rv-on');
 assert(hsSituationCornerState().open,'closing review restores drawer');
 assert(hsSituationToggleActive()&&!hsSituationPrefOpen(),'closing on a narrow window updates the same preference');
 page.style.width='1200px';
 assert(!hsSituationCornerState().open,'widening does not reopen the drawer just dismissed');
}
'''
    webkit('<main class="hs-page overlay-content" style="height:844px;width:1200px"></main>',
           script, 1400, 844, theme)


@pytest.mark.parametrize('width', [390, 1200])
@pytest.mark.parametrize('theme', ['', 'light'])
def test_sidebar_tasks_load_and_use_the_shared_ledger(webkit, width, theme):
    script = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationI18n', 'hsSituationVisible'))
    script += '\n' + '\n'.join(function('app-chat-tasksbar.js', name) for name in (
        'hsTasksSync', 'hsTasksWire', 'hsOpenTaskCreateDialog', 'hsTasksStatus',
        'hsTasksBail', 'hsTasksHide', 'hsSituationTaskRow'))
    script += r'''
function hsSituationArtifactsFolded(){return false;}
function hsSituationMemoryFolded(){return false;}
const calls=[], reads=[], opened=[];
let domain='fixture', failed=false, addOK=false;
const linked={id:'test-session'};
const items=[{title:'Other task',state:'todo',ledger:{sessions:[{id:'another-session'}]}},
 {title:'Current todo',state:'todo',t:'a111',ledger:{sessions:[linked]}},
 {title:'Unlinked task',state:'doing'},{title:'Done task',state:'done',ledger:{sessions:[linked]}},
 {title:'Current doing',state:'doing',ledger:{sessions:[linked]}}];
async function hsSessionDomain(){reads.push('domain');return domain;}
async function _fetchTasks(d){reads.push(d);if(failed)throw Error('synthetic outage');return {items};}
function deskLog(){}
function wfOpenTaskSheet(t,d){opened.push([t.title,d]);}
async function taskAdd(d,title){calls.push([d,title]);if(addOK)items.push({title,state:'todo'});return {ok:addOK};}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function run(){
 const el=document.querySelector('.hs-page'); const v={el,sid:'test-session'};
 el.innerHTML=hsSituationMarkup(); hsSituationI18n(el); hsTasksWire(v);
 await hsTasksSync(v);
 assert(!reads.length,'closed sidebar makes no task requests');
 el.classList.add('hs-sit-open');
 await hsTasksSync(v);
 const box=el.querySelector('.hs-sit-tasks'), head=box.querySelector('.hs-sit-tasks-head');
 const body=box.querySelector('.hs-sit-tasks-body'), add=box.querySelector('.hs-sit-task-add');
 const list=box.querySelector('.hs-sit-task-list');
 const rows=()=>Array.from(list.querySelectorAll('.hs-task-t'),e=>e.textContent);
 assert(!box.hidden&&box.querySelector('.hs-sit-tasks-count').textContent===DeskI18n.t('sit.tasksOpen',{count:4}),'summary counts open items, not just in-progress tasks');
 assert(head.getAttribute('aria-expanded')==='false'&&getComputedStyle(body).display==='none','tasks start collapsed');
 head.click();assert(head.getAttribute('aria-expanded')==='true'&&getComputedStyle(body).display!=='none','can expand');
 assert(rows().join()==='Other task,Current todo,Unlinked task,Current doing','all open tasks share the same list in ledger order');
 assert(!list.hidden&&!box.querySelector('h3')&&getComputedStyle(list).overflowY==='visible','no group headers or nested scrolling');
 assert(box.scrollWidth<=box.clientWidth,'task section does not overflow');
 box.querySelector('.hs-sit-task-row').click();
 assert(opened[0].join()==='Other task,fixture','opens shared task details');
 assert(!box.querySelector('input')&&!add.disabled,'no inline input, plus available');
 const plus=add.querySelector('svg'), chevron=head.querySelector('svg');
 const projectAdd=el.querySelector('.hs-sit-project-add'), projectPlus=projectAdd.querySelector('svg');
 assert(plus.isEqualNode(projectPlus),'both add buttons use the same SVG');
 for (const disabled of [true, false]) {
   add.disabled=projectAdd.disabled=disabled;
   for (const prop of ['width','height','stroke','strokeWidth','strokeLinecap']) {
     assert(getComputedStyle(plus)[prop]===getComputedStyle(projectPlus)[prop],'matching add icon '+prop);
   }
   for (const prop of ['width','height','borderRadius','backgroundColor','color']) {
     assert(getComputedStyle(add)[prop]===getComputedStyle(projectAdd)[prop],'matching add button '+prop);
   }
 }
 const plusRect=plus.getBoundingClientRect(), chevRect=chevron.getBoundingClientRect();
 assert(add.getBoundingClientRect().right<=chevRect.left,'plus sits left of chevron');
 assert(plusRect.width===chevRect.width&&plusRect.height===chevRect.height,'same icon dimensions');
 assert(Math.abs((plusRect.top+plusRect.bottom)-(chevRect.top+chevRect.bottom))<.25,'same vertical midpoint');
 const [plusPath,chevPath]=[plus,chevron].map(svg=>svg.querySelector('path').getBBox());
 assert(plusPath.width===chevPath.width&&plusPath.y+plusPath.height/2===chevPath.y+chevPath.height/2,'path widths and optical centers match');
 for (const prop of ['stroke','strokeWidth','strokeLinecap']) {
   assert(getComputedStyle(plus)[prop]===getComputedStyle(chevron)[prop],'matching '+prop);
 }
 head.click();assert(head.getAttribute('aria-expanded')==='false'&&getComputedStyle(body).display==='none','can collapse');
 add.click();
 let dialog=document.querySelector('.hs-task-create[open]');
 assert(dialog&&document.activeElement===dialog.querySelector('input'),'plus opens dialog and focuses title');
 assert(dialog.getBoundingClientRect().width<innerWidth,'dialog fits viewport');
 dialog.querySelector('button[type=button]').click();
 assert(!dialog.open&&!calls.length,'cancel makes no writes');
 assert(body.hidden,'plus does not toggle list');
 head.click();assert(head.getAttribute('aria-expanded')==='true','can expand');
 add.click();
 dialog=document.querySelector('.hs-task-create[open]');
 const form=dialog.querySelector('form'), input=form.elements.title;
 const submit={preventDefault(){}};
 input.value='   '; await form.onsubmit(submit);
 assert(!calls.length,'blank title makes no writes');
 input.value=' New task ';
 await Promise.all([form.onsubmit(submit),form.onsubmit(submit)]);
 assert(calls.length===1&&calls[0].join()==='fixture,New task'&&input.value===' New task ','failed write keeps draft without duplicate request');
 assert(!dialog.querySelector('[role=alert]').hidden,'failed write visible');
 addOK=true;await form.onsubmit(submit);
 assert(!dialog.open&&rows().includes('New task'),'confirmed write closes dialog and refreshes');
 failed=true;await hsTasksSync(v);
 assert(!box.querySelector('.hs-sit-task-status').hidden&&rows().length===5,'read failure retains data');
 failed=false;domain='';await hsTasksSync(v);
 assert(box.hidden&&!v.taskDom&&list.hidden&&!rows().length,'no workstream clears and hides task section');
 domain='empty-fixture'; items.splice(0,items.length,{title:'Completed',state:'done'});
 await hsTasksSync(v);
 assert(!box.hidden&&list.hidden&&!add.disabled&&!box.querySelector('.hs-sit-task-status').hidden,'empty workstream keeps add and empty state');
 items.push({title:'Only in progress',state:'doing'});
 await hsTasksSync(v);
 assert(box.querySelector('.hs-sit-tasks-count').textContent===DeskI18n.t('sit.tasksDoing',{count:1}),'summarizes running tasks when all open items are in progress');
}
'''
    webkit('<main class="hs-page overlay-content" style="width:100%;height:700px"></main>',
           script, width, 700, theme)
