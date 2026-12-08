"""Engine notices in the composer, without installing an engine or calling the network."""
from frontend_i18n_js import NODE_PRELUDE
from test_frontend_recall import RecallUI

FUNCTIONS = [('app-chat-core.js', name) for name in (
    'hsEnvFull', 'hsUpdateNotice', 'hsEngineUpdate', 'hsEnvironment',
    'hsEnvironmentBegin', 'hsEnvironmentRelevant', 'hsEnvironmentHide',
    'hsModelStatusPaint', 'hsModelStatusToggle', 'hsModelStatusClose',
)]
HARNESS = NODE_PRELUDE + r'''
const assert = require('node:assert/strict');
const _hsUpdateMuted = new Set();
const HS_MODEL_PROGRESS = new Set(['process','initialize','config','thread','mcp']);
function hsContextStatusSync() {} // The retired rail is hidden.
function hsEnvironmentKind(p, state) { return state; }
function requestAnimationFrame(f) { f(); }
function hsEnvironmentReadyDuration() { return 1; }
let pointerdown;
document.addEventListener = (_type, fn) => {pointerdown=fn;};
document.removeEventListener = (_type, fn) => { if (pointerdown===fn) pointerdown=null; };
function node() {
 const children={};
 return {attrs:{},dataset:{},textContent:'',hidden:true,disabled:false,
  querySelector:s=>s==='.hs-recall-actions'?null:children[s]||(children[s]=node()),
  classList:{add(){},remove(){}},setAttribute(k,v){this.attrs[k]=v;},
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
 assert.equal(title(),'正在更新 pi');assert.equal(button.textContent,'更新中…');
 assert.equal(button.disabled,true);assert.equal(button.attrs['aria-busy'],'true');
 assert.match(detail(),/下载并安装/);
 await click();assert.equal(calls,1);
 hsUpdateNotice(v,update);
 hsEnvironment(v,{stage:'mcp',state:'working',label:'正在准备'});
 assert.equal(title(),'正在更新 pi');
 assert.equal(progress.hidden,false);assert.equal(host.hidden,true);
 release({ok:true,out:'installed'});await pending;
 assert.equal(title(),'pi 已更新');assert.match(detail(),/下次启动引擎/);
 assert.match(detail(),/installed/);assert.equal(button.disabled,false);assert.equal(button.hidden,true);
 assert.equal(button.attrs['aria-busy'],'false');assert.ok(_hsUpdateMuted.has(v.modelVersion.updateKey));
 hsUpdateNotice(v,update);assert.equal(title(),'pi 已更新');assert.equal(host.hidden,true);
});
''')


def test_failure_is_visible_with_output_and_does_not_claim_ready():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
async function api(){return {ok:false,out:'npm EACCES'};}
run(async()=>{
 hsUpdateNotice(v,update);await click();
 assert.equal(title(),'pi 更新失败');assert.match(detail(),/npm EACCES/);
 assert.equal(host.hidden,true);assert.equal(chip.dataset.kind,'error');assert.equal(button.hidden,true);
 assert.equal(_hsUpdateMuted.size,0);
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
 assert.equal(top(),'需要登录');assert.equal(title(),'pi 已更新');assert.equal(chip.hidden,false);
 const topAction=host.querySelector('.hs-env-a');
 assert.equal(topAction.textContent,'登录');assert.equal(topAction.disabled,false);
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


def test_update_feedback_uses_english_interface_copy():
    RecallUI().run_js(FUNCTIONS, HARNESS + r'''
DeskI18n.setLocale('en');
async function api(){return {ok:true};}
run(async()=>{
 hsUpdateNotice(v,update);await click();assert.equal(title(),'pi updated');
 assert.match(detail(),/will not restart automatically/);
});
''')
