"""Engine notices in the composer, without installing an engine or calling the network."""
import json
from pathlib import Path
import subprocess

import pytest
from frontend_context_webkit import function, webkit
from frontend_i18n_js import NODE_PRELUDE
from test_frontend_recall import RecallUI

ROOT = Path(__file__).resolve().parents[2]

FUNCTIONS = [('app-chat-core.js', name) for name in (
    'hsEnvFull', 'hsUpdateNotice', 'hsEngineUpdate', 'hsEnvironment',
    'hsEnvironmentBegin', 'hsEnvironmentRelevant', 'hsEnvironmentHide',
    'hsModelStatusPaint', 'hsModelStatusToggle', 'hsModelStatusClose',
)] + [('app-chat-opts.js', 'hsEngineLabel')]
HARNESS = NODE_PRELUDE + r'''
const assert = require('node:assert/strict');
const _hsUpdateMuted = new Set();
const HS_MODEL_PROGRESS = new Set(['process','initialize','config','thread','mcp']);
function hsContextStatusSync() {} // The retired rail is hidden.
function requestAnimationFrame(f) { f(); }
function hsEnvironmentReadyDuration() { return 1; }
let pointerdown;
document.addEventListener = (_type, fn) => {pointerdown=fn;};
document.removeEventListener = (_type, fn) => { if (pointerdown===fn) pointerdown=null; };
function node() {
 const children={};
 return {attrs:{},dataset:{},textContent:'',hidden:true,disabled:false,
  querySelector:s=>s==='.hs-recall-actions'?null:children[s]||(children[s]=node()),
  classList:{add(){},remove(){}},getAttribute(k){return this.attrs[k]??null;},setAttribute(k,v){this.attrs[k]=v;},
  removeAttribute(k){delete this.attrs[k];},contains(x){return this===x;},focus(){document.activeElement=this;}};
}
const host=node(), chip=node(), panel=node();
const version=panel.querySelector('.hs-model-version'), progress=panel.querySelector('.hs-model-progress');
const button=version.querySelector('.hs-model-notice-action');
const v={engine:'pi',envEl:host,modelStatusButton:chip,modelStatusPanel:panel};
const update={engine:'pi',hasUpdate:true,have:'1.0.0',latest:'2.0.0',how:'npm install example'};
const title=()=>version.querySelector('.hs-model-notice-title').textContent;
const detail=()=>version.querySelector('.hs-model-notice-detail').textContent;
const top=()=>host.querySelector('.hs-env-t').textContent;
const click=()=>button.onclick();
function run(task){ task().catch(e=>{console.error(e);process.exitCode=1;}); }
'''


def test_update_shows_progress_blocks_duplicates_and_keeps_success():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
let release,calls=0;
function api(path,options){calls++;assert.equal(path,'/workbench/engine-update');
 assert.deepEqual(JSON.parse(options.body),{engine:'pi'});
 return new Promise(resolve=>release=resolve);}
run(async()=>{
 hsUpdateNotice(v,update);assert.match(title(),/有新版本/);
 assert.equal(host.hidden,true);assert.equal(chip.hidden,false);assert.equal(panel.hidden,true);
 hsModelStatusToggle(v);assert.equal(panel.hidden,false);assert.equal(chip.attrs['aria-expanded'],'true');
 const pending=click();
 assert.equal(calls,1);
 assert.equal(title(),'正在更新 pi');assert.equal(button.hidden,true);
 assert.equal(chip.querySelector('.hs-model-status-text').textContent,'更新中');
 assert.equal(chip.attrs['aria-busy'],'true');
 assert.equal(button.disabled,true);assert.equal(button.attrs['aria-busy'],'true');
 assert.equal(detail(),'下载和安装可能需要几分钟。');
 await click();assert.equal(calls,1);
 hsUpdateNotice(v,update);
 hsEnvironment(v,{stage:'mcp',state:'working',label:'正在准备'});
 assert.equal(title(),'正在更新 pi');
 assert.equal(progress.hidden,false);assert.equal(host.hidden,true);
 release({ok:true,out:'installed'});await pending;
 assert.equal(title(),'pi 已更新');assert.match(detail(),/下次启动引擎/);
 assert.match(detail(),/installed/);assert.equal(button.disabled,false);assert.equal(button.hidden,true);
 assert.equal(button.attrs['aria-busy'],'false');assert.equal(chip.attrs['aria-busy'],'false');
 assert.ok(_hsUpdateMuted.has(v.modelVersion.updateKey));
 hsUpdateNotice(v,update);assert.equal(title(),'pi 已更新');assert.equal(host.hidden,true);
});
''')


def test_unknown_install_explains_why_there_is_no_button():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
hsUpdateNotice(v,{...update,how:undefined});
assert.match(title(),/有新版本/);assert.equal(button.hidden,true);
assert.equal(detail(),'无法确认安装方式，请在终端更新');
hsUpdateNotice(v,update);assert.equal(detail(),'npm install example');assert.equal(button.hidden,false);
''')


def test_failure_is_visible_with_output_and_does_not_claim_ready():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
async function api(){return {ok:false,out:'npm EACCES'};}
run(async()=>{
 hsUpdateNotice(v,update);await click();
 assert.equal(title(),'pi 更新失败');assert.match(detail(),/npm EACCES/);
 assert.equal(host.hidden,true);assert.equal(chip.dataset.kind,'error');assert.equal(button.hidden,true);
 assert.equal(_hsUpdateMuted.size,0);assert.equal(panel.hidden,false);
 assert.equal(chip.querySelector('.hs-model-status-text').textContent,'更新失败');
});
''')


def test_lost_or_invalid_receipt_stays_unknown_without_automatic_retry():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
let calls=0;
async function api(){calls++;throw new Error('network interrupted');}
run(async()=>{
 hsUpdateNotice(v,update);await click();
 assert.equal(title(),'pi 更新结果未确认');assert.match(detail(),/安装可能仍在执行/);
 assert.match(detail(),/network interrupted/);assert.equal(button.hidden,true);
 hsUpdateNotice(v,update);assert.equal(button.hidden,true);
 await hsEngineUpdate(v,'pi',button);assert.equal(calls,1);
 v.engineUpdateNotice=null;
 api=async()=>{calls++;return '<html>unexpected response</html>';};
 hsUpdateNotice(v,update);await click();
 assert.equal(title(),'pi 更新结果未确认');assert.equal(calls,2);
 v.engineUpdateNotice=null;
 api=async()=>{calls++;return {ok:false,unknown:true,out:'timeout'};};
 hsUpdateNotice(v,update);await click();
 assert.equal(title(),'pi 更新结果未确认');assert.match(detail(),/timeout/);
 await hsEngineUpdate(v,'pi',button);assert.equal(calls,3);
});
''')


def test_old_endpoint_and_other_engine_issues_remain_visible():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
let logins=0, release;
function hsLoginShell(){logins++;}
async function api(){throw Object.assign(new Error('HTTP 404'),{status:404});}
run(async()=>{
 hsUpdateNotice(v,update);await click();assert.equal(title(),'pi 更新失败');
 assert.match(detail(),/后端还在跑旧代码/);
 api=()=>new Promise(resolve=>release=resolve);
 hsUpdateNotice(v,{...update,latest:'3.0.0'}); const pending=click();
 hsEnvironment(v,{stage:'auth',state:'warning',label:'需要登录',action:{kind:'terminal',label:'登录'}});
 release({ok:true}); await pending;
 assert.equal(top(),'登录后才能继续。');assert.equal(title(),'pi 已更新');assert.equal(chip.hidden,false);
 const topAction=host.querySelector('.hs-env-a');
 assert.equal(topAction.textContent,'重新登录');assert.equal(topAction.disabled,false);
 await topAction.onclick({stopPropagation(){}});assert.equal(logins,1);
 hsEnvironment(v,{stage:'mcp',state:'error',label:'MCP failed'});
 assert.equal(top(),'MCP failed');assert.equal(topAction.hidden,true);
});
''')


def test_model_progress_and_normal_ready_do_not_create_a_banner():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
assert.equal(chip.hidden,true);
hsEnvironment(v,{stage:'mcp',state:'working',label:'正在加载 MCP',mcp:{total:4,ready:1,failed:1}});
assert.equal(host.hidden,true);assert.equal(chip.dataset.kind,'progress');
hsModelStatusToggle(v);assert.equal(panel.hidden,false);
assert.match(progress.querySelector('.hs-model-notice-title').textContent,/2／4/);
pointerdown({target:{}});assert.equal(panel.hidden,true);assert.equal(pointerdown,null);
hsEnvironment(v,{stage:'ready',state:'ready',label:'Codex 已就绪'});
assert.equal(chip.hidden,true);assert.equal(host.hidden,true);
hsEnvironment(v,{stage:'reconnect',state:'working',label:'正在恢复连接'});
assert.equal(top(),'正在恢复连接');assert.equal(chip.hidden,true);
''')


def test_update_coexists_with_delivery_and_is_scoped_to_current_engine():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
hsEnvironment(v,{stage:'delivery',state:'warning',label:'正在核对发送结果'});
hsUpdateNotice(v,update);
assert.equal(top(),'正在核对发送结果');assert.equal(chip.hidden,false);
hsModelStatusToggle(v);assert.equal(panel.hidden,false);
v.engine='codex';hsModelStatusPaint(v);
assert.equal(chip.hidden,true);assert.equal(panel.hidden,true);
hsUpdateNotice(v,update);assert.equal(chip.hidden,true);
v.engine='pi';hsModelStatusPaint(v);
assert.equal(chip.hidden,false);assert.equal(panel.hidden,true);
hsModelStatusToggle(v);version.querySelector('.hs-model-notice-dismiss').onclick();
assert.equal(chip.hidden,true);assert.equal(panel.hidden,true);assert.equal(top(),'正在核对发送结果');
hsUpdateNotice(v,update);assert.equal(chip.hidden,true);
''')


def test_failure_reopens_details_but_success_keeps_them_collapsed():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
let release;
function api(){return new Promise(resolve=>release=resolve);}
run(async()=>{
 hsUpdateNotice(v,update);hsModelStatusToggle(v);
 let pending=click();hsModelStatusClose(v);
 release({ok:true});await pending;assert.equal(panel.hidden,true);
 hsUpdateNotice(v,{...update,latest:'3.0.0'});
 pending=click();v.inp=node();v.inp.focus();
 release({ok:false,out:'fixture failure'});await pending;
 assert.equal(panel.hidden,false);assert.match(detail(),/fixture failure/);
 assert.equal(document.activeElement,v.inp);
});
''')


def test_update_feedback_uses_english_interface_copy():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
DeskI18n.setLocale('en');
async function api(){return {ok:true};}
run(async()=>{
 hsUpdateNotice(v,update);await click();assert.equal(title(),'pi updated');
 assert.match(detail(),/will not restart automatically/);
});
''')


def test_spinner_respects_reduced_motion_and_keeps_rounded_strokes():
    css = (ROOT / 'frontend/style.css').read_text(encoding='utf-8')
    motion = css.split('@media (prefers-reduced-motion: no-preference) {', 1)[1].split('}', 1)[0]
    assert '.hs-model-update-wheel' in motion
    assert 'hs-engine-update-spin 1s steps(8,end) infinite' in motion
    icon = css.split('.hs-page .hs-model-status svg {', 1)[1].split('}', 1)[0]
    assert 'stroke-linecap: round' in icon and 'stroke-linejoin: round' in icon


@pytest.mark.desktop
@pytest.mark.parametrize('theme,width,locale', [('dark', 320, 'zh'), ('light', 320, 'en'),
                                               ('dark', 1100, 'en'), ('light', 1100, 'zh')])
def test_update_card_native_webkit(webkit, theme, width, locale):
    page = (ROOT / 'frontend/app-chat-page.js').read_text(encoding='utf-8')
    start = page.index("'<div class=\"hs-box hs-col\">'")
    closing = '    "</div>" +\n    "</div>" +'
    end = page.index(closing, start) + len('    "</div>"')
    markup = subprocess.check_output(['node', '-e', 'const HS_ICONS={clip:"",chev2:""};'
                                      + 'console.log(' + page[start:end] + ')'], text=True)
    production = '\n'.join(function(file, name) for file, name in FUNCTIONS)
    script = 'DeskI18n.setLocale(' + json.dumps(locale) + ');\n' + production + r'''
const _hsUpdateMuted=new Set(), HS_MODEL_PROGRESS=new Set();
function hsContextStatusSync(){}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
let release, calls=0;
function api(path){calls++;assert(path==='/workbench/engine-update','original endpoint');
 return new Promise(resolve=>release=resolve);}
async function run(){
 const q=s=>document.querySelector(s), chip=q('.hs-model-status'), panel=q('.hs-model-status-panel');
 const v={engine:'claude',engineSnap:{engines:{claude:{label:'Claude Code'}}},
  modelStatusButton:chip,modelStatusPanel:panel};
 hsUpdateNotice(v,{engine:'claude',hasUpdate:true,have:'1',latest:'2',how:'fixture'});
 hsModelStatusToggle(v);const pending=hsEngineUpdate(v,'claude',q('.hs-model-notice-action'));
 const wheel=q('.hs-model-update-wheel'), shown=el=>getComputedStyle(el).display!=='none';
 assert(chip.dataset.kind==='working'&&shown(wheel),'only updating wheel shown');
 assert(wheel.querySelectorAll('path').length===8,'eight rounded rays');
 assert(!shown(q('.hs-model-status-progress-icon'))&&!shown(q('.hs-model-notice-action')),
  'no old progress glyph or duplicate action');
 const title=q('.hs-model-notice-title'), detail=q('.hs-model-notice-detail');
 assert(title.textContent.includes('Claude Code'),'display name');
 const css=getComputedStyle(panel), p=panel.getBoundingClientRect(), b=q('.hs-box').getBoundingClientRect();
 assert(css.borderRadius==='17px','rounded card');
 assert(css.backgroundColor===(document.documentElement.dataset.theme==='dark'
  ?'rgb(34, 35, 37)':'rgb(250, 250, 250)'),'neutral theme surfaces');
 assert(getComputedStyle(title).fontSize==='14px'&&getComputedStyle(detail).fontSize==='12.5px','type sizes');
 assert(p.left>=b.left&&p.right<=b.right&&p.bottom<b.top,'card fits above composer');
 assert(Math.abs(p.right-chip.getBoundingClientRect().right)<=6,'card aligns to update chip');
 assert(shown(q('.hs-model-status-text')),'updating label remains in narrow view');
 // 此原生夹具不激活应用，WebKit 可能暂停帧时钟；这里只核对动画绑定，不冒充实际旋转验收。
 const animation=getComputedStyle(wheel);
 assert(animation.animationName==='hs-engine-update-spin'&&animation.animationDuration==='1s',
  'spinner animation bound');
 assert(animation.animationTimingFunction==='steps(8)'&&animation.animationIterationCount==='infinite',
  'eight-step repeating animation');
 await hsEngineUpdate(v,'claude');assert(calls===1,'no duplicate submission');
 hsModelStatusClose(v);release({ok:true});await pending;
 assert(panel.hidden&&shown(q('.hs-model-update-ok'))&&!shown(wheel),'static success does not reopen');
 assert(wheel.getAnimations().length===0,'success stops animation');
 hsUpdateNotice(v,{engine:'claude',hasUpdate:true,have:'2',latest:'3',how:'fixture'});
 const failure=hsEngineUpdate(v,'claude');
 q('.hs-inp').focus();const active=document.activeElement;
 release({ok:false,out:'fixture download failure'});await failure;
 assert(document.activeElement===active,'automatic failure details keep input focus');
 assert(!panel.hidden&&shown(q('.hs-model-update-issue')),'failure opens reason with static glyph');
 assert(detail.textContent.includes('fixture download failure'),'failure evidence remains visible');
}
'''
    webkit('<main class="hs-page" style="position:relative;height:844px;container-type:inline-size;container-name:hs-chat">'
           + '<div class="hs-composer">' + markup + '</div></main>', script, width, 844, theme)
