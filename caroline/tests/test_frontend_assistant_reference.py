"""Copying an assistant reference: name plus the address other assistants can write to."""
import json
import shutil
import subprocess

import pytest

from frontend_context_webkit import ROOT
from frontend_i18n_js import NODE_PRELUDE

pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='needs node')

HARNESS = r'''
globalThis.window = globalThis; globalThis.isSecureContext = true;
const copied = [], notices = [], fallback = [];
let fail = false, menu;
Object.defineProperty(globalThis, 'navigator', {value: {clipboard: {writeText: async t => {
  if (fail) throw Error('denied'); copied.push(t); }}}, configurable: true});
globalThis.hsCopy = t => fallback.push(t);
globalThis._deskNotice = t => notices.push(t);
globalThis.ICONS = {}; globalThis.WF_MENU_ICONS = {}; globalThis.wbState = {};
globalThis.domains = [{id: 'as-1', kind: 'assistant', name: 'Main', session: 'adp_main'},
                      {id: 'as-2', kind: 'assistant', name: 'Unopened'}];
globalThis.termById = sid => sid === 'adp_child'
  ? {id: sid, assistant_parent: 'as-1', assistant_child_name: 'Helper'} : null;
globalThis.openCtxMenu = (x, y, items) => { menu = items; return {isOpen: () => false}; };
globalThis.api = async () => ({repos: []});
const entry = () => menu.find(x => x.label === DeskI18n.t('assistant.copyRef'));
'''


def run(body):
    source = (ROOT / 'frontend/app-assistants.js').read_text(encoding='utf-8')
    out = subprocess.run(['node', '-e', NODE_PRELUDE + HARNESS + source + '\n(async()=>{' + body + '})()'],
                         capture_output=True, text=True, encoding='utf-8')
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_menu_copies_the_name_and_session_id():
    got = run("await openAssistantMenu('as-1', 0, 0); await entry().fn(); await copyAssistantRef('adp_child');"
              "console.log(JSON.stringify([copied, notices.length]));")
    assert got == [['助理「Main」（会话号 adp_main）', '助理「Main · Helper」（会话号 adp_child）'], 2]


def test_assistant_without_a_conversation_has_nothing_to_copy():
    assert run("await openAssistantMenu('as-2', 0, 0); console.log(JSON.stringify(entry().disabled));") is True


def test_failure_shows_the_text_instead_of_claiming_success():
    copied, notice = run("fail = true; await copyAssistantRef('adp_main');"
                         "console.log(JSON.stringify([copied, notices[0]]));")
    assert not copied and '复制失败' in notice and 'adp_main' in notice
