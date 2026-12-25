"""System notifications: only sessions that really stopped, and only in a shell that supports them."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='needs node')

HARNESS = r'''
const posted = [], store = {}, clicked = [], attached = [];
const post = m => posted.push(m);
globalThis.window = globalThis;
globalThis.__carolineTurnNotify = 1;
globalThis.webkit = {messageHandlers: {desktopNotification: {postMessage: post}}};
globalThis.localStorage = {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }};
globalThis.DeskI18n = {locale: 'zh', tx: x => x};
globalThis._hsViews = new Map();
globalThis.stripTitleGlyph = x => x;
let list = [];
globalThis.assistantList = () => list;
globalThis.setTimeout = fn => { queueMicrotask(fn); };
let rows = [{id: 'adp_1', title: 'Report', engine: 'claude', completion_generation: 7}], fetched = 0;
globalThis.refreshTerms = async () => { fetched++; return rows; };
globalThis.termById = sid => rows.find(x => x.id === sid);
globalThis.termRowMatchesId = (x, sid) => x.sid === sid;
globalThis.clearTermCompletion = () => {};
globalThis.attachTerminal = (...a) => attached.push(a);
let items = [];
globalThis.document = {querySelectorAll: () => items};
const idle = async extra => { turnNotifyEvent('session.idle', {sessionID: 'adp_1', generation: 7, ...extra});
  await new Promise(r => setImmediate(r)); };
'''


def run(body):
    source = (ROOT / 'frontend/app-turn-notify.js').read_text(encoding='utf-8')
    naming = (ROOT / 'frontend/app-assistants.js').read_text(encoding='utf-8')
    source = ''.join(re.search(r'function ' + name + r'\(.*?\n}\n', naming, re.S).group()
                     for name in ('assistantNameForSession', 'assistantTemporaryHeader')) + source
    out = subprocess.run(['node', '-e', HARNESS + source + '\n(async()=>{' + body + '})()'],
                         capture_output=True, text=True, encoding='utf-8')
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_assistants_are_named_as_in_the_page_header():
    titles = run("""
      rows = [{id: 'adp_1', title: 'Auto title'},
              {id: 'adp_2', title: 'Auto title', assistant_parent: 'as-1', assistant_child_name: 'Helper'},
              {id: 'adp_3', title: 'Plain chat'}];
      list = [{id: 'as-1', name: 'Main', session: 'adp_1'}];
      for (const row of rows) turnNotifyEvent('permission.asked', {sessionID: row.id, id: row.id});
      console.log(JSON.stringify(posted.map(x => x.title)));""")
    assert titles == ['Main', 'Main · Helper', 'Plain chat']


def test_finished_and_failed_turns_notify_with_the_session_name():
    done, failed = run("await idle(); await idle({failed: true}); console.log(JSON.stringify(posted));")
    assert done == {'kind': 'turn_completed', 'eventId': 'turn:adp_1:7', 'sessionId': 'adp_1',
                    'title': 'Report', 'locale': 'zh'}
    assert failed['kind'] == 'turn_failed'


@pytest.mark.parametrize('setup', [
    "await idle({interrupted: true});",                                      # stopped by the user
    "rows[0].completion_generation = 8; await idle();",                      # the next turn already runs
    "rows[0].agents = 1; await idle();",                                     # background agents still work
    "rows = []; await idle();",                                              # internal session
    "_hsViews.set('adp_1', {manualCompact: true}); await idle();",
    "store.cd_turn_notify = '0'; await idle();",                             # switched off
    "delete globalThis.__carolineTurnNotify; await idle();",                 # older shell or Windows
    "delete globalThis.webkit; await idle();",                               # browser or phone
])
def test_nothing_is_sent(setup):
    assert run(setup + "console.log(JSON.stringify(posted));") == []


def test_confirmation_notifies_at_once_with_a_safe_id():
    got, = run("turnNotifyEvent('permission.asked', {sessionID: 'adp_1', id: 'cx_1/é'});"
               "turnNotifyAsk('unknown', 'op'); console.log(JSON.stringify(posted));")
    assert got['kind'] == 'needs_confirmation' and got['eventId'] == 'ask:cx_1__'


def test_clicking_opens_the_session():
    assert run("await __openNotifiedSession('adp_1'); items = [{sid: 'adp_1', click(){clicked.push(1)}}];"
               "await __openNotifiedSession('adp_1'); await __openNotifiedSession('gone');"
               "console.log(JSON.stringify([attached.map(x => x[0]), clicked.length]));") == [['adp_1'], 1]


def test_events_and_background_approvals_are_wired():
    read = lambda name: (ROOT / 'frontend' / name).read_text(encoding='utf-8')
    assert 'window.turnNotifyEvent?.(ev.type, p);' in read('app-chat-core.js')
    assert '!document.hidden || window.turnNotifyEnabled?.()' in read('app-init.js')
    assert 'globalThis.turnNotifyAsk?.(op.parent_session_id || op.session_id, op.id);' in read('app-approval.js')
