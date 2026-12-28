"""模型目录按引擎共享并持久化：切到本视图未加载过的引擎时，菜单立即可用。"""
import os
import re
import subprocess
import unittest

from frontend_i18n_js import NODE_PRELUDE

FRONT = os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
OPTS = open(os.path.join(FRONT, "app-chat-opts.js"), encoding="utf-8").read()


def _fn(name):
    return re.search(r"function %s\(.*?\n}\n" % name, OPTS, re.S).group()


class ModelCatalogCache(unittest.TestCase):
    def run_node(self, body):
        store = re.search(r'const HS_CATALOG_STORE = .*?;\n', OPTS).group()
        script = "\n".join([
            "const assert=require('node:assert/strict');",
            "const mem={}; globalThis.localStorage={getItem:k=>k in mem?mem[k]:null,"
            "setItem:(k,v)=>{mem[k]=String(v);}};",
            NODE_PRELUDE,
            "function hsOptsPaint(){} function hsFlushShepherdEngine(){}",
            store, _fn("hsOptLabel"), _fn("hsCatalogRemember"), _fn("hsCatalogRecall"),
            _fn("hsEngineLabel"), _fn("hsSwitchShepherdEngine"), _fn("hsRefreshDynamicModels"),
            "async " + _fn("hsLoadManagedCatalog"), "async " + _fn("hsSetModelSource"),
            "async " + _fn("hsPickModel"),
            "function hsModels(v){return v.catalog?.models || [];}",
            "let menus=[]; function hsShowModelMenu(v,anchor,label){"
            "if(menus.length) menus.at(-1).open=false;"
            "const menu={ids:hsModels(v).map(m=>m.id),label,open:true,"
            "isOpen(){return this.open},setLabels(labels){this.labels=labels}};"
            "menus.push(menu);return menu;}",
            "let api; function hsHidden(){return false;}",
            "function hsQuotaLoad(){return Promise.resolve(null);}",
            "(async()=>{" + body + "})().catch(e=>{console.error(e);process.exitCode=1;});"])
        subprocess.run(["node", "-e", script], check=True)

    def test_switch_uses_catalog_remembered_by_another_session(self):
        self.run_node("""
hsCatalogRemember('pi',{models:[{id:'deepseek/v4',label:'DeepSeek'}]});
const v={shepherdMode:true,engine:'codex',opts:{},catalog:{models:[{id:'gpt'}]}};
hsSwitchShepherdEngine(v,'pi');
assert.equal(v.catalog.models[0].id,'deepseek/v4');
""")

    def test_pi_shared_empty_catalog_replaces_view_cache(self):
        self.run_node("""
hsCatalogRemember('pi',{models:[{id:'shared'}]});
hsCatalogRemember('pi',{models:[]});
assert.deepEqual(hsCatalogRecall('pi').models,[]);
const fresh={shepherdMode:true,engine:'codex',opts:{}};
hsSwitchShepherdEngine(fresh,'pi');
assert.deepEqual(fresh.catalog.models,[]);
const v={shepherdMode:true,engine:'pi',opts:{},catalog:{models:[{id:'own'}]}};
hsSwitchShepherdEngine(v,'codex'); hsSwitchShepherdEngine(v,'pi');
assert.deepEqual(v.catalog.models,[]);
assert.equal(hsCatalogRecall('unknown'),null);
""")

    def test_managed_menu_paints_before_network_and_ignores_old_engine(self):
        self.run_node("""
const v={sid:'one',engine:'codex',shepherdMode:true,catalog:{models:[{id:'cached'}]}};
let finish;
api=path=>path.endsWith('/settings') ? Promise.resolve({selection_revision:4,model_selections:{}})
  : new Promise(resolve=>{finish=resolve});
const pending=hsPickModel(v,{isConnected:true});
assert.deepEqual(menus[0].ids,['cached']);
hsSwitchShepherdEngine(v,'pi');
finish({routes:[{engine:'codex',route_id:'obsolete'}]});
await pending;
assert.deepEqual(v.managedRoutes,[]);assert.equal(v.selectionRevision,undefined);
assert.equal(menus.length,1);
""")

    def test_managed_switch_sends_revision_and_does_not_optimistically_change_account(self):
        self.run_node("""
const v={sid:'one',engine:'codex',shepherdMode:true,selectionRevision:4};
const route={engine:'codex',route_id:'example',route_epoch:2,model:'model-a'};
const alerts=[];globalThis.alert=text=>alerts.push(text);
let complete, sends=0;
api=(path,opts)=>{
  assert.equal(path,'/session/one/selection');sends++;
  const b=JSON.parse(opts.body);assert.equal(b.expected_revision,4);
  assert.equal(b.route_epoch,2); assert.equal(b.model_source,'managed');
  return new Promise(resolve=>{complete=resolve});
};
const pending=hsSetModelSource(v,route);
await hsSetModelSource(v,route);assert.equal(sends,1);assert.equal(v.managedSelections,undefined);
complete({state:'committed',selection_revision:5,selection:route});await pending;
assert.equal(v.selectionRevision,5);assert.deepEqual(v.managedSelections.codex,route);
api=async()=>{throw {status:409,data:{state:'awaiting_consent',through_seq:3}}};
await hsSetModelSource(v,null);assert.equal(alerts.length,1);assert.equal(v.selectionRevision,5);
assert.equal(v.managedSelections.codex,route);assert.equal(v.selectionSaving,false);
""")

    def test_history_dialog_cancel_and_confirm_are_separate_from_automatic_retry(self):
        self.run_node("""
const v={sid:'s',engine:'freehand',shepherdMode:true,selectionRevision:3};
const route={route_id:'dest',route_epoch:7,engine:'freehand',alias:'New',model:'Test'};
const ops=[];let decision=false,dialogs=0;
globalThis.confirm=message=>{dialogs++;assert(message.includes('New'));return decision};
api=async(path,req)=>{
  assert.equal(req.headers['X-Caroline-Settings'],'1');const op=JSON.parse(req.body);ops.push(op);
  if(!op.confirmation) throw {status:409,data:{state:'awaiting_consent',expected_revision:3,
     target:route,through_seq:12,confirmation:'test-only'}};
  assert.equal(op.operation_id,ops[1].operation_id);assert.equal(op.expected_revision,3);
  return {state:'committed',selection_revision:4,selection:route};
};
await hsSetModelSource(v,route);assert.equal(ops.length,1);assert.equal(v.selectionRevision,3);
decision=true;await hsSetModelSource(v,route);assert.equal(dialogs,2);assert.equal(ops.length,3);
assert.equal(v.selectionRevision,4);assert.equal(v.managedSelections.freehand.model,'Test');
""")

    def test_engine_switch_disconnects_the_service_only_after_confirmation(self):
        self.run_node("""
const saved={alias:'Plan',model:'Test'};
const v={sid:'s',engine:'claude',shepherdMode:true,selectionRevision:1,opts:{},
  engineSnap:{engines:{codex:{label:'Codex'}}},managedSelections:{claude:saved}};
let decision=false,seen='',ops=[];
globalThis.alert=text=>{throw new Error('unexpected alert '+text)};
globalThis.confirm=text=>{seen=text;return decision};
api=async(path,req)=>{
  assert.equal(path,'/session/s/selection');const op=JSON.parse(req.body);ops.push(op);
  assert.equal(op.engine,'claude');assert.equal(op.model_source,'native');
  if(!op.confirmation) throw {status:409,data:{state:'awaiting_consent',expected_revision:1,
    current:saved,target:null,through_seq:12,confirmation:'test-only'}};
  return {state:'committed',selection_revision:2,selection:null};
};
await hsSwitchShepherdEngine(v,'codex');
assert.equal(ops.length,1);assert.equal(v.engine,'claude');assert.equal(v.managedSelections.claude,saved);
for(const part of ['Codex','Plan','12']) assert(seen.includes(part));
decision=true;await hsSwitchShepherdEngine(v,'codex');
assert.equal(ops.length,3);assert.equal(v.engine,'codex');assert.equal(v.shepherdDesiredEngine,'codex');
assert.deepEqual(v.managedSelections,{});
""")

    def test_switch_back_uses_shared_empty_even_if_config_fails(self):
        self.run_node("""
const v={shepherdMode:true,engine:'pi',sid:'one',opts:{model:'openai/old'},
  catalog:{models:[{id:'openai/old',label:'Old'}]}};
hsSwitchShepherdEngine(v,'codex');
hsCatalogRemember('pi',{models:[]});
hsSwitchShepherdEngine(v,'pi');
api=async()=>{throw new Error('offline')};
await hsPickModel(v,{isConnected:true});
assert.deepEqual(v.catalog.models,[]);
assert(menus.every(m=>!m.ids.includes('openai/old')));
assert.equal(v.sessionOpts.model,'openai/old');
assert.equal(v.modelCatalogRequest,null);
""")

    def test_open_menu_uses_new_shared_result_without_switching_engine(self):
        self.run_node("""
const v={engine:'pi',sid:'one',catalog:{models:[{id:'openai/old'}]}};
hsCatalogRemember('pi',{models:[{id:'deepseek/v4',label:'DeepSeek'}]});
api=async()=>{throw new Error('offline')};
await hsPickModel(v,{isConnected:true});
assert(menus.every(m=>JSON.stringify(m.ids)==='["deepseek/v4"]'));
""")

    def test_partial_cold_catalog_recovers_openai_on_next_open(self):
        self.run_node("""
const partial={models:[{id:'deepseek/v4',label:'DeepSeek'}]};
const complete={models:[...partial.models,{id:'openai/visible',label:'Visible'}]};
const v={engine:'pi',sid:'one',catalog:partial};
const replies=[partial,complete];let calls=0;
api=async()=>({engine:'pi',options:replies[calls++]});
await hsPickModel(v,{isConnected:true});
assert.equal(calls,1);assert.deepEqual(menus.at(-1).ids,['deepseek/v4']);
await hsPickModel(v,{isConnected:true});
assert.equal(calls,2);
assert.deepEqual(menus.at(-1).ids,['deepseek/v4','openai/visible']);
assert.deepEqual(hsCatalogRecall('pi').models,complete.models);
""")

    def test_ephemeral_pi_refresh_names_engine_when_global_pref_is_different(self):
        self.run_node("""
const partial={models:[{id:'deepseek/v4',label:'DeepSeek'}]};
const complete={models:[...partial.models,{id:'openai/visible',label:'Visible'}]};
const v={engine:'pi',ephemeral:true,catalog:partial};
const paths=[]; let ready=false;
api=async path=>{
  paths.push(path);
  // The global preference is Codex: a bare /config must not be used.
  if(path==='/config') return {engine:'codex',options:{models:[{id:'codex/current'}]}};
  assert.equal(path,'/config?engine=pi&refresh_models=1');
  return {engine:'pi',options:ready ? complete : partial};
};
await hsPickModel(v,{isConnected:true});
assert.deepEqual(menus.at(-1).ids,['deepseek/v4']);
ready=true;
await hsPickModel(v,{isConnected:true});
assert.deepEqual(menus.at(-1).ids,['deepseek/v4','openai/visible']);
assert.deepEqual(paths,['/config?engine=pi&refresh_models=1','/config?engine=pi&refresh_models=1']);
assert.deepEqual(hsCatalogRecall('pi').models,complete.models);
""")

    def test_running_refresh_polls_without_retriggering_update(self):
        self.run_node("""
globalThis.setTimeout=(fn)=>{fn();return 0};
const old={models:[{id:'openai/old',label:'Old'}]};
const fresh={models:[{id:'openai/gpt-6.2',label:'GPT-6.2'}]};
const v={engine:'pi',sid:'one',catalog:old};
const paths=[];let calls=0;
api=async path=>{paths.push(path);calls++;
  return calls===1
    ? {engine:'pi',options:old,model_catalog_refresh:{running:true,fresh:false}}
    : {engine:'pi',options:fresh,model_catalog_refresh:{running:false,fresh:true}};
};
await hsPickModel(v,{isConnected:true});
assert.deepEqual(paths,['/config?session=one&refresh_models=1','/config?session=one']);
assert.deepEqual(menus.at(-1).ids,['openai/gpt-6.2']);
assert.deepEqual(hsCatalogRecall('pi').models,fresh.models);
""")

    def test_failed_refresh_keeps_catalog_but_marks_labels_stale(self):
        self.run_node("""
const v={engine:'pi',sid:'one',catalog:{models:[{id:'openai/old',label:'Old'}]}};
api=async()=>({engine:'pi',options:v.catalog,
  model_catalog_refresh:{running:false,fresh:false,last_success_at:0}});
await hsPickModel(v,{isConnected:true});
assert.equal(menus.length,1);
assert.match(menus[0].labels.get('openai/old'),/状态待刷新/);
""")

    def test_refreshed_removal_clears_open_menu(self):
        self.run_node("""
const v={engine:'pi',sid:'one',catalog:{models:[{id:'openai/old',label:'Old'}]}};
api=async()=>({engine:'pi',options:{models:[]}});
await hsPickModel(v,{isConnected:true});
assert.deepEqual(menus.at(-1).ids,[]);
assert.equal(menus[0].open,false);
assert.deepEqual(hsCatalogRecall('pi').models,[]);
""")

    def test_same_ids_update_labels_without_rebuilding(self):
        self.run_node("""
const v={engine:'pi',sid:'one',catalog:{models:[{id:'openai/visible',label:'Before'}]}};
api=async()=>({engine:'pi',options:{models:[{id:'openai/visible',label:'After'}]}});
await hsPickModel(v,{isConnected:true});
assert.equal(menus.length,1);
assert.equal(menus[0].labels.get('openai/visible'),'After');
""")

    def test_late_response_does_not_replace_closed_menu_or_submenu(self):
        self.run_node("""
const v={engine:'pi',sid:'one',catalog:{models:[{id:'openai/old',label:'Old'}]}};
let resolve;api=()=>new Promise(r=>resolve=r);
const pending=hsPickModel(v,{isConnected:true});
menus[0].open=false;
resolve({engine:'pi',options:{models:[{id:'openai/new',label:'New'}]}});
await pending;
assert.equal(menus.length,1);
assert.deepEqual(v.catalog.models.map(m=>m.id),['openai/new']);
""")

    def test_closing_menu_stops_running_refresh_poll(self):
        self.run_node("""
const v={engine:'pi',sid:'one',catalog:{models:[{id:'deepseek/v4',label:'DeepSeek'}]}};
let resolve,calls=0;api=()=>{calls++;return new Promise(r=>resolve=r)};
const pending=hsPickModel(v,{isConnected:true});
menus[0].open=false;
resolve({engine:'pi',options:v.catalog,
  model_catalog_refresh:{running:true,fresh:false,last_success_at:0}});
await pending;
assert.equal(calls,1);
assert.equal(v.modelCatalogRequest,null);
""")

    def test_overlapping_opens_share_one_request(self):
        self.run_node("""
const v={engine:'pi',sid:'one',catalog:{models:[{id:'deepseek/v4',label:'DeepSeek'}]}};
let resolve,calls=0;api=()=>{calls++;return new Promise(r=>resolve=r)};
const anchor={isConnected:true};
const first=hsPickModel(v,anchor),second=hsPickModel(v,anchor);
assert.equal(calls,1);
resolve({engine:'pi',options:{models:[{id:'deepseek/v4',label:'Fresh'}]}});
await Promise.all([first,second]);
assert.equal(menus.length,2);
assert.equal(menus.at(-1).labels.get('deepseek/v4'),'Fresh');
""")

    def test_second_open_keeps_shared_running_refresh_alive(self):
        self.run_node("""
globalThis.setTimeout=(fn)=>{fn();return 0};
const v={engine:'pi',sid:'one',catalog:{models:[{id:'deepseek/v4',label:'DeepSeek'}]}};
let resolve,calls=0;
api=()=>{calls++;if(calls===1)return new Promise(r=>resolve=r);
  return Promise.resolve({engine:'pi',options:{models:[{id:'openai/gpt-6.2',label:'GPT-6.2'}]},
    model_catalog_refresh:{running:false,fresh:true}})};
const anchor={isConnected:true};
const first=hsPickModel(v,anchor),second=hsPickModel(v,anchor);
assert.equal(calls,1);assert.equal(menus[0].open,false);assert.equal(menus[1].open,true);
resolve({engine:'pi',options:v.catalog,
  model_catalog_refresh:{running:true,fresh:false,last_success_at:0}});
await Promise.all([first,second]);
assert.equal(calls,2);
assert.deepEqual(menus.at(-1).ids,['openai/gpt-6.2']);
""")

    def test_response_for_previous_engine_does_not_change_catalog_or_shared_cache(self):
        self.run_node("""
const v={engine:'pi',sid:'one',shepherdPickEpoch:1,catalog:{models:[{id:'openai/old'}]}};
let resolve;api=()=>new Promise(r=>resolve=r);
const pending=hsPickModel(v,{isConnected:true});
v.engine='codex';v.shepherdPickEpoch=2;v.catalog={models:[{id:'codex/current'}]};
resolve({engine:'pi',options:{models:[{id:'openai/new'}]}});
await pending;
assert.deepEqual(v.catalog.models.map(m=>m.id),['codex/current']);
assert.equal(hsCatalogRecall('pi'),null);
assert.equal(menus.length,1);
""")

    def test_other_engines_do_not_refresh_on_menu_open(self):
        self.run_node("""
const v={engine:'codex',catalog:{models:[{id:'visible'}]}};
api=()=>{throw new Error('not needed')};
await hsPickModel(v,{isConnected:true});
assert.deepEqual(menus.at(-1).ids,['visible']);
""")

    def test_old_filtered_storage_is_not_reused(self):
        self.run_node("""
localStorage.setItem('desk.modelCatalog.v2',JSON.stringify({pi:{catalog:{models:[{id:'openai/gpt-6.1'}]}}}));
assert.equal(hsCatalogRecall('pi'),null);
hsCatalogRemember('pi',{models:[{id:'openai/gpt-6.2'}]});
assert.equal(hsCatalogRecall('pi').models[0].id,'openai/gpt-6.2');
""")

    def test_other_engines_still_keep_their_last_nonempty_catalog(self):
        self.run_node("""
hsCatalogRemember('codex',{models:[{id:'shared'}]});
hsCatalogRemember('codex',{models:[]});
assert.equal(hsCatalogRecall('codex').models[0].id,'shared');
""")

    def test_broken_storage_falls_back_to_empty_catalog(self):
        self.run_node("""
globalThis.localStorage={getItem(){throw new Error('denied')},setItem(){throw new Error('denied')}};
hsCatalogRemember('pi',{models:[{id:'x'}]});
const v={shepherdMode:true,engine:'codex',opts:{}};
hsSwitchShepherdEngine(v,'pi');
assert.deepEqual(v.catalog,{});
""")


if __name__ == "__main__":
    unittest.main()
