"""Execute settings and picker code without native sign-in, credentials or model access."""
from pathlib import Path
import shutil
import subprocess
import unittest
from frontend_i18n_js import NODE_PRELUDE

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / 'frontend/app-settings-core.js').read_text(encoding='utf-8')
CHAT = (ROOT / 'frontend/app-chat-opts.js').read_text(encoding='utf-8')


@unittest.skipUnless(shutil.which('node'), 'needs node')
class AuthState(unittest.TestCase):
    def run_js(self, program):
        code = (NODE_PRELUDE + "\nconst assert=require('node:assert/strict');\n" +
                JS[JS.index('const _smText'):JS.index('function openSettings')] +
                JS[JS.index('function _smLab()'):JS.index('function _smServiceLine(')] +
                '\n(async()=>{\n' + program + '\n})().catch(e=>{console.error(e);process.exit(1)})')
        run = subprocess.run(['node'], input=code, text=True, encoding='utf-8',
                             capture_output=True, timeout=12)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_subscription_is_not_inferred_from_api(self):
        self.run_js('''
for (const [engine, flag] of [['claude','subscription'],['codex','logged_in']]) {
  for (const [cfg, expected] of [ [{unknown:true},'uncertain'], [{[flag]:false},'signedOut'],
      [{[flag]:true,unknown:true}, engine==='claude'?'signedIn':'record'] ]) {
    const s = {[engine]:{...cfg,api_key_set:true,api_key:'hidden-value'}};
    const row = _smSubscriptionRows(s).find(a=>a.engine===engine);
    assert.equal(row.state,expected);
    assert.equal(row.present,cfg[flag]===true);
    assert.equal(_smApiRows(s).find(a=>a.engine===engine).state,'hasKey');
    assert.ok(!JSON.stringify([row,_smApiRows(s)]).includes('hidden-value'));
  }
}
''')

    def test_official_and_gateway_have_distinct_sources(self):
        self.run_js('''
const s = {codex:{logged_in:true,api_key_set:true,base_url_set:true,source_conflict:true,
            base_url:'private-address'},pi:{logged_in:true,providers:['private-account']}};
const rows = _smApiRows(s);
assert.equal(rows.length,6);
assert.deepEqual(rows.slice(0,5).map(r=>r.name),['OpenAI','Anthropic','Google Gemini','DeepSeek','OpenRouter']);
assert.equal(rows[0].state,'notManaged');
assert.equal(rows[5].state,'conflict');
assert.ok(!JSON.stringify(rows).includes('private-'));
s.codex.source_conflict=false; s.codex.api_key_set=false;
assert.equal(_smApiRows(s)[5].state,'hasGateway');
assert.ok(_smApiRows({pi:{logged_in:true}}).every(r=>!r.configured));
''')

    def test_provider_icons_are_local_distinct_and_independent_of_auth(self):
        self.run_js('''
const rows = _smApiRows({codex:{base_url_set:true},claude:{source_conflict:true}});
assert.deepEqual(rows.map(r=>r.id),['openai','anthropic','gemini','deepseek','openrouter','custom']);
assert.deepEqual(rows.map(r=>r.id),_smApiRows({}).map(r=>r.id));
assert.equal((_SM_PROVIDER_RING.match(/M/g)||[]).length,24);
const drawings = rows.map(({id}) => {
  const svg = _smProviderIcon(id);
  assert.match(svg, /^<svg .*viewBox="0 0 32 32" fill="none" aria-hidden="true"/);
  assert.doesNotMatch(svg, /<text|<image|href=|undefined|var\\(--gemini-tip\\)/);
  assert.ok(svg.includes(_SM_PROVIDER_RING));
  return svg.match(/<svg[^>]*>(.+)<\\/svg>/s)[1];
});
assert.equal(new Set(drawings).size,rows.length);
''')

    def test_google_native_and_uninstalled_are_distinct(self):
        self.run_js('''
for (const [cfg,state] of [[{supported:false},'unsupported'],[{installed:false},'absent'],
  [{installed:true,unknown:true},'uncertain'],[{installed:true,logged_in:true},'signedIn'],
  [{installed:true,logged_in:false},'signedOut']]) {
 const row = _smSubscriptionRows({antigravity:{supported:true,...cfg}})[2];
 assert.equal(row.name,'Google'); assert.equal(row.state,state);
}
''')

    def test_lab_snapshot_checked_before_asking_native_owner(self):
        self.run_js(CHAT[CHAT.index('async function hsLabSwitch'):CHAT.index('async function hsPickModel')] + '''
const calls=[], notices=[];
const alert=msg=>notices.push(msg), hsEngineSync=async()=>{}, hsOptsPaint=()=>{};
const hsMenuAnchor=()=>{}, openCtxMenu=(x,y,items)=>items;
globalThis.webkit={messageHandlers:{modelLab:{postMessage:async msg=>{calls.push(msg);return {cancelled:true}}}}};
const v={sid:'adp_lab_fixture',modelLab:{revision:2,account:'A'}};
const anchor={isConnected:true,getBoundingClientRect:()=>({left:40,top:200})};
const items=await hsLabPicker(v,anchor);
assert.equal(calls.length,0); assert.equal(items.length,3); assert.ok(items[1].disabled&&items[1].checked);
v.modelLab.revision++; await items[2].fn(); assert.equal(calls.length,0);
const menu=await hsLabPicker(v,anchor); await menu[2].fn();
assert.deepEqual(calls,[{action:'switch',sid:v.sid,revision:3,account:'B'}]);
assert.equal(v.modelLab.account,'A'); assert.equal(v.labChanging,false);
v.busy=true; await menu[2].fn(); assert.equal(calls.length,1);
''')

    def test_installation_not_derived_from_signin(self):
        self.run_js(JS[JS.index('async function _smInventory'):JS.index('function _smInstalledCount')] + '''
const _smActiveView='subscriptions'; const api=async()=>({groups:{engines:{detail:[
 {key:'claude',installed:true,logged_in:false}, {key:'codex',installed:false,logged_in:true}]}}});
globalThis.isLocalView=()=>false; document.documentElement.dataset={}; document.createElement=()=>({});
const node=()=>({dataset:{}, isConnected:true, querySelector:node, appendChild(){}, replaceChildren(){}, classList:{toggle(){}}});
const entries=['claude','codex','pi'].map(engine=>({engine,row:node(),section:node(),modal:node()}));
await _smInventory({isConnected:true,querySelector:()=>null},entries);
assert.deepEqual(entries.map(e=>e.row.dataset.settingsReady),['true','false','unknown']);
''')

    def test_no_real_credential_editor_or_lab_auth_call(self):
        block = JS[JS.index('function _smPreviewLogin'):JS.index('const _smUpdateState')]
        self.assertNotIn('api(', block)
        self.assertNotIn('input', block)
        self.assertNotIn('localStorage', block)
        self.assertIn('if (!_smLab()) return;', block)
        self.assertIn("lab.postMessage({action:'open'})", JS)
        self.assertIn('await openHtmlSession(result.sid', JS)
