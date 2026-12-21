"""Exercise the workbench adapter itself. No native model login, no online endpoint."""
import json
import os
from pathlib import Path
import shutil
import time
from unittest.mock import Mock

import pytest

import codex_appserver as app
import credstore
from engine_adapters.shepherd import ShepherdAdapter
from model_lab import Lab, SelectionConflict, managed
from shepherd.store import Conflict
from test_engine_adapters_gui import Recorder


@pytest.fixture
def product(tmp_path, monkeypatch):
    home, work = tmp_path/'home', tmp_path/'work'
    home.mkdir()
    work.mkdir()
    for k in ('HOME','CFFIXED_USER_HOME','CODEX_HOME'):
        monkeypatch.setenv(k, str(home))
    monkeypatch.setattr(credstore, 'SECRETS_PATH', str(home/'absent'))
    labs = []

    def start():
        ad = ShepherdAdapter(str(tmp_path/'data'), str(work), Recorder())
        ad._recovery.stop()
        lab = Lab(ad)
        labs.append(lab)
        return lab

    def stop():
        lab = labs.pop()
        for sid in lab.adapter.index:
            if managed(sid):
                app.drop_session('shepherd:' + lab.adapter.index[sid]['binding_id'])
        lab.adapter.shutdown()
        lab.close()

    yield start, stop
    while labs:
        stop()


def send(lab, row, rid, text):
    sid = row['sid']
    body = dict(action='send', sid=sid, revision=row['revision'], request=rid, text=text)
    assert lab.command(body)['accepted']
    deadline = time.monotonic()+25
    while time.monotonic() < deadline:
        status = lab.adapter.requests.get(sid, rid)['status']
        if status not in ('accepted','preparing','started'):
            break
        time.sleep(.05)
    turns = lab.adapter.service.coordinator.state(sid)['turns']
    if not turns or turns[-1]['outcome'] != 'completed':
        pytest.fail('unsettled turn: ' + status + ', count=' + str(len(turns)))
    return body


def test_tool_config_gates():
    conn = Mock()
    config = {'features':{}, 'web_search':'disabled','orchestrator':{'mcp':{'enabled':False}}}
    conn.request.return_value = {'config':config}
    with pytest.raises(app.AppServerError):
        app._verify_no_tools(conn, '/fixture', 'codex', lambda:8)
    argv = app._appserver_argv('codex', {'_no_tools':True})
    for i, word in enumerate(argv):
        if word == '--disable':
            config['features'][argv[i+1]] = False
    app._verify_no_tools(conn, '/fixture', 'codex', lambda:8)
    for name in ('hooks','plugins','browser_use','multi_agent','image_generation','shell_tool'):
        config['features'][name] = True
        with pytest.raises(app.AppServerError):
            app._verify_no_tools(conn, '/fixture', 'codex', lambda:8)
        config['features'][name] = False
    config['orchestrator']['mcp']['enabled'] = True
    with pytest.raises(app.AppServerError):
        app._verify_no_tools(conn, '/fixture', 'codex', lambda:8)


@pytest.mark.native
@pytest.mark.skipif(not shutil.which('codex'), reason='local Codex required')
def test_real_workbench(product, monkeypatch):
    start, stop = product
    lab = start()
    ad = lab.adapter
    db = lab.routes
    row = lab.command({'action':'create','account':'A'})
    sid = row['sid']
    assert managed(sid) and not ad.can_fork_session(sid) and not ad.compact_available(sid)
    with pytest.raises(Conflict):
        ad.prompt_async(sid, 'untrusted web request')
    with pytest.raises(Conflict):
        ad.switch_engine(sid, 'pi')
    with pytest.raises(Conflict):
        ad.update_session_options(sid, {'model':'other'})
    lab.command({'action':'default','account':'B'})
    assert lab.describe(sid)['account'] == 'A'
    assert lab.command({'action':'status'})['default'] == 'B'
    monkeypatch.setattr(app, 'catalog', Mock(side_effect=AssertionError('native catalog used')))
    body = send(lab, row, 'prompt_first', 'first synthetic text')
    assert db.servers['A'].requests == 1 and not db.servers['B'].requests
    lab.command(body)
    assert db.servers['A'].requests == 1
    preview = lab.command(dict(action='preview', sid=sid, account='B', revision=1))
    assert preview['through'] == 1 and preview['source'] == 'A'
    with pytest.raises(SelectionConflict):
        lab.command(dict(body, request='prompt_wait'))
    assert not db.servers['B'].requests
    updated = lab.command(dict(action='confirm', sid=sid, revision=1, operation=preview['operation']))
    assert updated['account'] == 'B'
    with pytest.raises(SelectionConflict):
        lab.command(dict(body, request='prompt_stale'))
    send(lab, dict(updated,sid=sid), 'prompt_second', 'second synthetic text')
    assert db.servers['B'].requests == 1
    assert '模拟连接 B' in json.dumps(ad.messages(sid),ensure_ascii=False)
    lab.command({'action':'pause','account':'B'})
    stop()
    reopened = start()
    assert reopened.describe(sid)['paused'] and reopened.describe(sid)['revision'] == 2
    with pytest.raises(SelectionConflict):
        reopened.command(dict(body, revision=2, request='prompt_paused'))
    reopened.command({'action':'resume','account':'B'})
    send(reopened,dict(updated,sid=sid),'prompt_restored','third synthetic text')
    assert len(reopened.adapter.service.coordinator.state(sid)['turns']) == 3
    assert reopened.routes.servers['B'].requests == 1 and not reopened.routes.servers['A'].requests


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_browser_reload_retains_original_revision_and_fences_stale_queue():
    import subprocess
    src = (Path(__file__).resolve().parents[2]/'frontend/app-chat-composer.js').read_text(encoding='utf-8')
    def part(name):
        start = src.index(name)
        return src[start:src.index('\n}', start)+2]
    script = '\n'.join(part(name) for name in ('function hsDraftWrite(', 'function hsDraftLoad(',
                                                   'async function hsQFlush(')) + '''
const assert = require('node:assert/strict');
let saved, sent=0;
const HS_DRAFT_KEY = sid => sid, hsDraftAtts = () => [], hsQPaint = () => {};
const localStorage = {setItem(k,value){saved=value},getItem(){return saved}};
const DeskI18n = {t:key=>key}, hsQIssue=(v,kind,msg)=>{v.issue=msg};
async function hsDispatch(){sent++;return true;}
(async()=>{
 const sid='adp_lab_1234567890abcd';
 assert.equal(hsDraftWrite({sid, queue:[{text:'synthetic',atts:[],labRevision:1}]},true),true);
 const v={sid,modelLab:{revision:3}};
 hsDraftLoad(v);
 assert.equal(v.queue[0].labRevision,1);
 v.turnReady=true;
 await hsQFlush(v);
 assert.equal(sent,0);
 assert.equal(v.issue,'lab.stale');
 assert.equal(v.queue.length,1);
})().catch(e=>{console.error(e.message);process.exitCode=1});
'''
    subprocess.run(['node','-e',script], timeout=10, check=True)


@pytest.mark.native
@pytest.mark.skipif(__import__('sys').platform != 'darwin' or not shutil.which('swiftc'), reason='macOS Swift')
def test_native_lab_channel_end_to_end(tmp_path):
    """Swift process to Python child over the actual dedicated Unix socket."""
    import sys
    import subprocess
    root = Path(__file__).resolve().parents[2]
    child = tmp_path/'child.py'
    child.write_text('''import sys,os
sys.path.insert(0,sys.argv[1]);sys.argv=['test',os.environ['HOME'],'0','0',os.environ['HOME']]
import runtime_identity, engine
from model_lab import LabChannel
from types import SimpleNamespace
engine._shepherd = lambda: SimpleNamespace(data_home=os.environ['HOME'])
server = LabChannel(runtime_identity)
try:
    print('ready',flush=True)
    sys.stdin.readline()
finally:
    server.close()
''',encoding='utf-8')
    driver = tmp_path/'main.swift'
    driver.write_text('''import Foundation
import Darwin
let p = Process(), input = Pipe(), output = Pipe()
let generation = UUID().uuidString.lowercased()
p.environment = ["HOME":CommandLine.arguments[1], "CFFIXED_USER_HOME":CommandLine.arguments[1],
    "CAROLINE_DATA_HOME":CommandLine.arguments[1], "CAROLINE_NATIVE_HOST_PID":String(getpid()),
    "CAROLINE_HOST_INSTANCE_ID":UUID().uuidString.lowercased(), "CAROLINE_LAUNCH_GENERATION":generation]
p.executableURL=URL(fileURLWithPath:CommandLine.arguments[2]);p.arguments=["-I","-B",CommandLine.arguments[3],CommandLine.arguments[4]]
p.standardInput=input;p.standardOutput=output
try p.run()
let ready = output.fileHandleForReading.readData(ofLength:6)
let peer = ModelReviewTarget(pid:p.processIdentifier,generation:generation)
let wrong = modelLabExchange(ModelReviewTarget(pid:getpid(),generation:generation),["action":"status"])
let initial = modelLabExchange(peer,["action":"status"])
let changed = modelLabExchange(peer,["action":"default","account":"B"])
let bad = modelLabExchange(peer,["action":"create","account":"external"])
let paused = modelLabExchange(peer,["action":"pause","account":"A"])
input.fileHandleForWriting.closeFile();p.waitUntilExit()
guard ready==Data("ready\\n".utf8), p.terminationStatus==0 else {exit(11)}
guard wrong==nil, initial?["default"] as? String=="A" else {exit(12)}
guard changed?["default"] as? String=="B",bad?["conflict"] as? Bool==true else {exit(13)}
guard paused?["paused"] as? [String]==["A"] else {exit(14)}
''', encoding='utf-8')
    binary = tmp_path/'driver'
    subprocess.run(['swiftc',str(root/'desktop/native/backend_supervisor.swift'),str(driver),'-o',str(binary)],
                   timeout=80,check=True)
    done = subprocess.run([str(binary),str(tmp_path),sys.executable,str(child),str(root/'caroline/lib')],
                          capture_output=True, timeout=25)
    if done.returncode:
        kinds=[x for x in ('ImportError','ValueError','AttributeError','FileNotFoundError','PermissionError')
               if x.encode() in done.stderr]
        pytest.fail(f'bridge stage {done.returncode}: {kinds}')
