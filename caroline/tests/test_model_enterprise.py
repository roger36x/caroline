"""No enterprise login, external network, or user Pi configuration in these tests."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import deskcfg
import model_enterprise as ent
import pi_extensions
import settings
from model_registry import ModelServiceRegistry, MemorySecretStore, ConflictError, ForbiddenError
from model_services import SelectionConflict
from system import api

ROOT = Path(__file__).resolve().parents[2]
ENTRY = {'provider':'fixture', 'id':'fixture/foo:1', 'name':'Test model', 'model':'foo:1',
         'context_window':128000, 'input':['text'], 'thinking_levels':['off']}


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    if sys.platform not in ('darwin','linux'):
        pytest.skip('Enterprise extensions require POSIX')
    monkeypatch.setenv('CAROLINE_DATA_HOME', str(tmp_path))
    monkeypatch.setattr(deskcfg, 'DATA_HOME', str(tmp_path))
    monkeypatch.setattr(pi_extensions,'ENTERPRISE_PROVIDERS',{})
    folder = pi_extensions.local_provider_dir()
    folder.mkdir(mode=0o700)
    path = folder / 'fixture.ts'
    path.write_text(EXTENSION.replace("FIXTURE_FOLDER",json.dumps(str(folder))))
    path.chmod(0o600)
    monkeypatch.setattr(pi_extensions,'LOCAL_ENTERPRISE_PROVIDERS',
        {'fixture':(path.name,'test')})
    cache = {'at':1,'value':{'models':[dict(ENTRY),dict(ENTRY),dict(ENTRY,provider='other')]}}
    monkeypatch.setattr(settings,'_PI_PROBE_CACHE',cache)
    monkeypatch.setattr(settings,'_pi_installed',lambda:True)
    monkeypatch.setattr(settings,'_pi_probe_refresh',Mock(side_effect=AssertionError('unexpected login')))
    return cache


@pytest.mark.parametrize('engine',['claude','codex'])
def test_local_catalog_and_selection(catalog, tmp_path, monkeypatch, engine):
    from engine_adapters.shepherd import ShepherdAdapter
    def view(remote, name):
        h = SimpleNamespace(_lan_local_request=lambda:not remote, headers={},
                            _send_json=lambda body,status=200:body)
        return api.handle(h,'/workbench/model-services/catalog',{'engine':[name]},'GET')
    assert not view(True,engine)['routes']
    assert not view(False,'pi')['routes'] and not view(False,'freehand')['routes']
    route, = view(False,engine)['routes']
    assert route['billing']=='enterprise' and route['model']=='Test model' and not route['verified']
    assert 'foo:1' not in json.dumps(route)
    reg=ModelServiceRegistry(tmp_path,secret_store=MemorySecretStore())
    assert not reg.public_catalog()
    ad=ShepherdAdapter(str(tmp_path),str(tmp_path),Mock())
    try:
        sid=ad.create_session(opts={'active_engine':engine})['id']
        original=ad.service.coordinator.state
        monkeypatch.setattr(ad.service.coordinator,'state',lambda sid:{**original(sid),'turns':[{'turn_hash':'a'}]})
        req=dict(operation_id='choose',engine=engine,model_source='managed',expected_revision=0,
                 route_id=route['route_id'],route_epoch=route['route_epoch'])
        with pytest.raises(ForbiddenError):
            ad.update_model_selection(sid,req,registry=reg,remote=True)
        status,preview=ad.update_model_selection(sid,req,registry=reg)
        assert status==409 and preview['state']=='awaiting_consent'
        status,body=ad.update_model_selection(sid,dict(req,confirmation=preview['confirmation']),registry=reg)
        assert status==200 and body['selection']['billing']=='enterprise'
        assert ad._check_send_selection(sid,engine,dict(selection_revision=1))
        from engine_adapters.shepherd import ModelSelectionConflict
        with pytest.raises(ModelSelectionConflict):
            ad._check_send_selection(sid,engine,dict(selection_revision=1,remote_model_request=True))
        dispatch=ad._managed_turn_dispatch(sid,dict(engine=engine,binding_id='binding'),True)
        with pytest.raises(SelectionConflict):
            dispatch.environment(tmp_path)
        assert dispatch.enterprise_window==128000 and dispatch.is_current()
        catalog['value']['models']=[]
        assert not dispatch.is_current()
        with pytest.raises(ModelSelectionConflict):
            ad._check_send_selection(sid,engine,dict(selection_revision=1))
    finally:
        ad.shutdown()


@pytest.mark.parametrize('engine',['claude','codex'])
def test_wire_name_is_attributed_to_the_real_model(catalog, tmp_path, engine):
    from threading import RLock
    from engine_adapters import ShepherdAdapter
    route,=ent.public_routes(engine)
    dispatch=ent.build_dispatch('company','binding',engine,route,True)
    assert dispatch.model.startswith('enterprise-') and dispatch.enterprise_key=='fixture/foo:1'
    ad=object.__new__(ShepherdAdapter)
    ctx={'_enterprise_model':(dispatch.model,dispatch.enterprise_key)}
    ad._live,ad.index,ad._lock={'company':ctx},{},RLock()
    for name in ('index_path','_turn_seq','_turn_prev','_msg_cache','_msg_cache_lock','_compact_state','_bg_tasks'):
        setattr(ad,name,None)
    ad.dir=str(tmp_path)
    ad._checkpoint_live=ad._record_compact=lambda *a,**k:None
    worker=SimpleNamespace(name=engine)
    ad._bind_worker(worker)
    worker.set_session_model('company',dispatch.model)
    assert ctx['actual_model']=='fixture/foo:1'
    worker.set_session_model('company','another-model')  # a real reroute stays visible
    assert ctx['actual_model']=='another-model'


def test_updated_extension_stays_a_route_until_removed(catalog):
    route, = ent.public_routes('codex')
    with pytest.raises(ConflictError):
        ent.resolve(route['route_id'], route['route_epoch'], 'claude', False)
    catalog['value']['models']=[dict(ENTRY,context_window=20000)]
    with pytest.raises(ConflictError):
        ent.resolve(route['route_id'],route['route_epoch'],'codex',False)
    path = pi_extensions.local_provider_dir()/'fixture.ts'
    path.write_text('// changed')
    assert ent.public_routes('codex') and ent._extension('fixture') == path
    path.unlink()
    assert not ent.public_routes('codex')
    with pytest.raises(SelectionConflict):
        ent._extension('fixture')


# A synthetic provider loaded through the real extension loader. No network implementation.
EXTENSION = r'''
import {createProvider,createAssistantMessageEventStream} from '@earendil-works/pi-ai';
import {writeFileSync} from 'node:fs';
import {join} from 'node:path';
export default function register(pi) {
  const model={id:'foo:1',name:'Test model',api:'test-stream',provider:'fixture',
    baseUrl:'http://127.0.0.1:1',reasoning:false,input:['text'],contextWindow:128000,maxTokens:8192,
    cost:{input:0,output:0,cacheRead:0,cacheWrite:0}};
  const stream=(model,ctx)=>{
    const events=createAssistantMessageEventStream();
    if (!JSON.stringify(ctx.messages).includes('synthetic question')) throw new Error('unexpected request');
    const messages=ctx.messages;
    const tools=[...(ctx.tools || []),...messages.flatMap(m=>m.toolsAdded || [])];
    const names=tools.map(t=>t.name);
    writeFileSync(join(FIXTURE_FOLDER,'seen'), JSON.stringify(names));
    const msg={role:'assistant',content:[{type:'text',text:'fixture reply'}],api:model.api,
      provider:model.provider,model:model.id,usage:{input:3,output:2,cacheRead:0,cacheWrite:0,totalTokens:5,
      cost:{input:0,output:0,cacheRead:0,cacheWrite:0,total:0}},stopReason:'stop',timestamp:Date.now()};
    events.push({type:'start',partial:msg});
    if (JSON.stringify(messages).includes('synthetic question with tool') &&
        !messages.some(m=>m.role==='toolResult')) {
      const name=names.find(n=>['Read','shell','shell_command','exec_command'].includes(n));
      if (!name) throw new Error('native tool missing');
      const cmd='cat sample.txt';
      const args=name==='Read'?{file_path:join(FIXTURE_FOLDER,'..','work','sample.txt')}:
        name==='shell'?{command:['/bin/cat','sample.txt']}:name==='exec_command'?{cmd}:{command:cmd};
      msg.stopReason='toolUse';
      msg.content=[{type:'toolCall',id:'call_fixture',name,arguments:args}];
    } else {
      if (messages.some(m=>m.role==='toolResult' && JSON.stringify(m.content).includes('test read success')))
        writeFileSync(join(FIXTURE_FOLDER,'roundtrip'), 'ok');
      events.push({type:'text_delta',contentIndex:0,delta:'fixture reply',partial:msg});
    }
    events.push({type:'done',reason:msg.stopReason,message:msg}); events.end(); return events;
  };
  pi.registerProvider(createProvider({id:'fixture',name:'Fixture',models:[model],baseUrl:model.baseUrl,
    auth:{apiKey:{name:'Synthetic',async check(){return {type:'api_key',source:'fixture'}},
      async resolve(){return {auth:{apiKey:'fixture'},source:'fixture'}}}},api:{stream,streamSimple:stream}}));
}
'''


@pytest.mark.native
@pytest.mark.parametrize('engine',['claude','codex'])
@pytest.mark.parametrize('with_tool',[False,True])
def test_real_cli_with_isolated_pi_provider(catalog, tmp_path, monkeypatch, engine, with_tool):
    from shepherd import Service,ExecutionHarness
    from shepherd.unified_runners import UnifiedRunner
    from shepherd.claude_connector import ClaudeConnector
    import codex_appserver
    sdk=Path.home()/'.local/share/caroline/runtime/claude-agent-sdk/node_modules/@anthropic-ai/claude-agent-sdk'
    monkeypatch.setattr(ClaudeConnector,'default_sdk_root',staticmethod(lambda:str(sdk)))
    monkeypatch.setattr('shepherd.unified_runners._refresh_claude_subscription',
                        Mock(side_effect=AssertionError('subscription used')))
    work=tmp_path/'work';work.mkdir()
    service=Service(tmp_path/'state',storage='unified')
    service.create('company',engine,work)
    active=service.active('company');binding=active['binding'];lease=active['lease']
    conn=service.connector(binding)
    route,=ent.public_routes(engine)
    dispatch=ent.build_dispatch('company',binding['binding_id'],engine,route,True)
    runner=UnifiedRunner(conn,managed_dispatch=dispatch,timeout=20,on_approval=lambda *_:False,
                         options={'_context_window':128000},system_text='Synthetic fixture')
    (work/'sample.txt').write_text('test read success')
    prompt='synthetic question with tool' if with_tool else 'synthetic question'
    try:
        row=ExecutionHarness(service.coordinator,conn,runner).run('company',
            lease_id=lease['lease_id'],generation=lease['generation'],prompt=prompt,
            input_public=[{'type':'message','role':'user','content':[{'type':'input_text','text':prompt}]}])
        observed=pi_extensions.local_provider_dir()/'seen'
        assert observed.is_file()
        if with_tool:
            assert (observed.parent/'roundtrip').exists(), 'advertised: ' + observed.read_text()[:140]
        assert row['terminal_state']=='completed'
        assert dispatch._store._endpoint is None and dispatch._store._access is None
    finally:
        if engine=='codex':codex_appserver.evict_session('shepherd:'+binding['binding_id'])


REUSED_IDS = r"""
import {createProvider,createAssistantMessageEventStream} from '@earendil-works/pi-ai';
import {appendFileSync} from 'node:fs';
import {join} from 'node:path';
export default function register(pi) {
  const model={id:'foo:1',name:'Test model',api:'test-stream',provider:'fixture',
    baseUrl:'http://127.0.0.1:1',reasoning:false,input:['text'],contextWindow:128000,maxTokens:8192,
    cost:{input:0,output:0,cacheRead:0,cacheWrite:0}};
  let step=0;
  const stream=(model,ctx)=>{
    const events=createAssistantMessageEventStream(), messages=ctx.messages;
    const calls=messages.flatMap(m=>m.role==='assistant'?m.content:[]).filter(b=>b.type==='toolCall')
      .map(b=>[b.id,JSON.stringify(b.arguments)]);
    const results=messages.filter(m=>m.role==='toolResult').map(m=>[m.toolCallId,JSON.stringify(m.content)]);
    appendFileSync(join(FIXTURE_FOLDER,'requests'),JSON.stringify({calls,results})+'\n');
    const names=[...(ctx.tools || []),...messages.flatMap(m=>m.toolsAdded || [])].map(t=>t.name);
    const name=names.find(n=>['Read','shell','shell_command','exec_command'].includes(n));
    const msg={role:'assistant',content:[{type:'text',text:'done'}],api:model.api,
      provider:model.provider,model:model.id,usage:{input:3,output:2,cacheRead:0,cacheWrite:0,totalTokens:5,
      cost:{input:0,output:0,cacheRead:0,cacheWrite:0,total:0}},stopReason:'stop',timestamp:Date.now()};
    events.push({type:'start',partial:msg});
    if (step<2) {
      const turn=JSON.stringify(messages).includes('second turn')?2:1, file=`file-${turn}-${++step}.txt`;
      const cmd='cat '+file;
      const args=name==='Read'?{file_path:join(FIXTURE_FOLDER,'..','work',file)}:
        name==='shell'?{command:['/bin/cat',file]}:name==='exec_command'?{cmd}:{command:cmd};
      msg.stopReason='toolUse'; msg.content=[{type:'toolCall',id:'call_0',name,arguments:args}];
    } else events.push({type:'text_delta',contentIndex:0,delta:'done',partial:msg});
    events.push({type:'done',reason:msg.stopReason,message:msg}); events.end(); return events;
  };
  pi.registerProvider(createProvider({id:'fixture',name:'Fixture',models:[model],baseUrl:model.baseUrl,
    auth:{apiKey:{name:'Synthetic',async check(){return {type:'api_key',source:'fixture'}},
      async resolve(){return {auth:{apiKey:'fixture'},source:'fixture'}}}},api:{stream,streamSimple:stream}}));
}
"""


@pytest.mark.native
@pytest.mark.parametrize('engine',['claude','codex'])
def test_reused_call_ids_reach_the_model_with_their_own_results(catalog, tmp_path, monkeypatch, engine):
    """The provider always answers with call_0; every call must keep its own result."""
    from shepherd import Service,ExecutionHarness
    from shepherd.unified_runners import UnifiedRunner
    from shepherd.claude_connector import ClaudeConnector
    import codex_appserver
    folder=pi_extensions.local_provider_dir()
    (folder/'fixture.ts').write_text(REUSED_IDS.replace('FIXTURE_FOLDER',json.dumps(str(folder))))
    sdk=Path.home()/'.local/share/caroline/runtime/claude-agent-sdk/node_modules/@anthropic-ai/claude-agent-sdk'
    monkeypatch.setattr(ClaudeConnector,'default_sdk_root',staticmethod(lambda:str(sdk)))
    monkeypatch.setattr('shepherd.unified_runners._refresh_claude_subscription',
                        Mock(side_effect=AssertionError('subscription used')))
    work=tmp_path/'work';work.mkdir()
    files=['file-1-1.txt','file-1-2.txt','file-2-1.txt','file-2-2.txt']
    for name in files: (work/name).write_text('content of '+name.replace('.txt',''))
    service=Service(tmp_path/'state',storage='unified')
    service.create('company',engine,work)
    binding=service.active('company')['binding'];conn=service.connector(binding)
    route,=ent.public_routes(engine)
    try:
        for prompt in ('first turn','second turn'):
            lease=service.active('company')['lease']
            dispatch=ent.build_dispatch('company',binding['binding_id'],engine,route,True)
            runner=UnifiedRunner(conn,managed_dispatch=dispatch,timeout=30,on_approval=lambda *_:False,
                                 options={'_context_window':128000},system_text='Synthetic fixture')
            row=ExecutionHarness(service.coordinator,conn,runner).run('company',
                lease_id=lease['lease_id'],generation=lease['generation'],prompt=prompt,
                input_public=[{'type':'message','role':'user','content':[{'type':'input_text','text':prompt}]}])
            assert row['terminal_state']=='completed'
        # Two tool steps and one answer per turn. Claude receives no earlier tool records.
        requests=[json.loads(line) for line in (folder/'requests').read_text().splitlines()]
        assert len(requests)==6
        for request in requests:
            results=dict(request['results'])
            assert len(request['calls'])==len(results)==len(request['results'])
            for call_id,args in request['calls']:
                name,=[item for item in files if item in args]
                assert 'content of '+name.replace('.txt','') in results[call_id]
        assert [name for name in files if name in json.dumps(requests[-1]['calls'])][-2:]==files[2:]
    finally:
        if engine=='codex':codex_appserver.evict_session('shepherd:'+binding['binding_id'])


def test_codex_enterprise_tool_boundary(catalog):
    import codex_appserver as app
    route,=ent.public_routes('codex')
    dispatch=ent.build_dispatch('s','b','codex',route,True)
    opts={'_codex_dispatch':dispatch}
    flags=app._appserver_argv('codex',opts)
    assert '--search' not in flags and 'shell_tool' not in flags
    assert 'hooks' in flags and 'orchestrator.mcp.enabled=false' in flags
    assert 'shell_tool' in app._appserver_argv('codex',dict(opts,_no_tools=True))
    assert 'shell_tool' in app._appserver_argv('codex',{'_no_tools':True})
    assert '--search' in app._appserver_argv('codex',{})
    features=dict.fromkeys(app._isolated_features('codex'),False)
    features['shell_tool']=True
    config=dict(web_search='disabled',features=features,orchestrator={'mcp':{'enabled':False}})
    conn=Mock();conn.request.return_value={'config':config}
    app._verify_isolation(conn,'.','codex',lambda:1,native_shell=True)
    with pytest.raises(app.AppServerError):
        app._verify_isolation(conn,'.','codex',lambda:1)
    features['hooks']=True
    with pytest.raises(app.AppServerError):
        app._verify_isolation(conn,'.','codex',lambda:1,native_shell=True)


def test_local_bridge_boundaries():
    import subprocess
    import shutil
    if not shutil.which('node'):
        pytest.skip('requires Node')
    subprocess.run(['node','--test',str(ROOT/'caroline/tests/enterprise_bridge.test.mjs')],check=True,
                   timeout=20,cwd=ROOT)
