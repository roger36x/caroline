"""手机切走再回来只见「已完成」、没有正文；以及运行中「立即发送」。

2026-12-30 用户实报。用真实的会话前端脚本渲染，只替换网络请求，不读取真实会话。
"""
import json
import subprocess

import pytest
from frontend_context_webkit import CSS, ROOT, pytestmark  # noqa: F401
from frontend_i18n_js import ASSET_BUNDLES

SCRIPTS = ['vendor/markdown-it.min.js', 'vendor/highlight.min.js', *(
    part for bundle in ('app-core', 'app-rail', 'app-pages', 'app-tasks', 'app-panel', 'app-assets', 'app-events', 'app-chat')
    for part in ASSET_BUNDLES.get(f'/{bundle}.js', [f'{bundle}.js']))]

SETUP = r'''
const assert = (ok, label) => { if (!ok) throw Error(label); };
const wait = ms => new Promise(ok => setTimeout(ok, ms));
const calls = []; let failMessage = 0, records = [], stateNow = {state: 'ready', generation: 9}, abortOk = true;
window.api = api = async (path, opts) => {
  calls.push(path);
  if (path.endsWith('/message')) { if (failMessage-- > 0) throw Error('network'); return structuredClone(records); }
  if (path.endsWith('/state')) return stateNow;
  if (path.endsWith('/pulse')) return {size: 900, mtime: 5};
  if (path.endsWith('/abort')) { if (!abortOk) throw Error('network'); return {generation: 9}; }
  return {};
};
const ask = (id, text) => ({info: {id, role: 'user', at: 1000}, parts: [{id: id + 'p', type: 'text', text}]});
const reply = (id, text) => ({info: {id, role: 'assistant', at: 2000, done_at: 3000}, parts: [{id: id + 'p', type: 'text', text}]});
function view() {
  document.body.innerHTML = '<div class="hs-page" style="height:600px"><div class="hs-body" style="height:500px;overflow:auto"><div class="hs-stream"></div></div>'
    + '<div class="hs-queue" hidden></div><div class="hs-inp" contenteditable></div></div>';
  const el = document.querySelector('.hs-page');
  return {sid: 's', el, body: el.querySelector('.hs-body'), stream: el.querySelector('.hs-stream'), inp: el.querySelector('.hs-inp'),
    turns: [], roles: new Map(), asideOf: new Map(), queue: [], atts: [], caps: {}, historyReady: true, busy: false, stick: true, pulse: ''};
}
const shown = v => v.stream.innerText;
hsEngineSid = async () => ''; hsSeen = () => {}; hsIndex = () => {}; hsDraftSave = () => {};
hsEnvironment = (v, p) => { v.envCurrent = p; }; hsEnvironmentHide = v => { v.envCurrent = null; };
apprRenderView = () => {};
'''


@pytest.fixture(scope='module')
def chat(tmp_path_factory):
    folder = tmp_path_factory.mktemp('missed-reply')
    binary = folder / 'webkit'
    subprocess.run(['swiftc', str(ROOT / 'caroline/tests/fixtures/terminal_chrome_webkit.swift'), '-o', str(binary)],
                   capture_output=True, text=True, check=True, timeout=120)

    def run(body):
        tags = ''.join('<script>' + (ROOT / 'frontend' / name).read_text(encoding='utf-8').replace('</script', '<\\/script')
                       + '</script>' for name in SCRIPTS)
        page = folder / 'fixture.html'
        page.write_text('<!doctype html><meta charset="utf-8"><style>' + CSS + '</style><body>' + tags + '<script>' + SETUP + body + r'''
window.collectTerminalChrome = async () => {
  try { await run(); window.webkit.messageHandlers.result.postMessage({ok: true}); }
  catch (error) { window.webkit.messageHandlers.result.postMessage({error: String(error), stack: error.stack}); }
};</script>''', encoding='utf-8')
        result = subprocess.run([str(binary), str(page), '390', '760'], capture_output=True, text=True, timeout=50)
        assert result.returncode == 0, result.stderr
        evidence = json.loads(result.stdout)
        assert evidence.get('ok'), evidence
    return run


@pytest.mark.desktop
def test_reply_is_fetched_again_after_a_failed_request(chat):
    chat(r'''
async function run() {
  const v = view();
  hsPour(v, [ask('u1', '问题'), reply('a1', '开头')]);
  records = [ask('u1', '问题'), reply('a1', '开头，以及切走期间生成的完整回复')];
  failMessage = 2;
  await hsReconcileNow(v);
  assert(v.envCurrent?.label.includes('正在重试'), 'says the reply is missing');
  await wait(3300);
  assert(calls.filter(p => p.endsWith('/message')).length === 2, 'one quick retry');
  await hsFollowTick(v); await wait(800);
  assert(shown(v).includes('切走期间生成的完整回复'), 'recovered: ' + shown(v));
  assert(!v.envCurrent, 'notice goes away');
  const before = calls.filter(p => p.endsWith('/message')).length;
  await hsFollowTick(v); await hsFollowTick(v); await wait(700);
  assert(calls.filter(p => p.endsWith('/message')).length === before, 'no polling of the full record afterwards');
}
''')


@pytest.mark.desktop
def test_paged_view_only_refreshes_the_last_question(chat):
    chat(r'''
async function run() {
  const v = view();
  hsPour(v, [ask('old', '更早的问题'), reply('olda', '更早的回复'), ask('u1', '继续'), reply('a1', '第一次'), ask('live', '继续'), reply('b1', '开头')]);
  v.paged = true;
  const kept = v.turns.slice(0, 2).map(t => t.el);
  // 存储只有最近一段，且对账后消息 id 换过一套。
  records = [ask('x1', '继续'), reply('y1', '第一次'), ask('x2', '继续'), reply('y2', '开头，完整回复'), ask('x3', '别处又问'), reply('y3', '别处的回复，内容比较长的一段')];
  // 最后一问在记录里已不是最末一条，靠 id 认。
  v.turns[2].uid = 'x2';
  await hsReconcileNow(v);
  assert(shown(v).includes('更早的回复'), 'older history stays');
  assert(v.turns.length === 4 && v.turns[0].el === kept[0] && v.turns[1].el === kept[1], 'earlier turns untouched');
  assert(shown(v).includes('开头，完整回复') && shown(v).includes('别处的回复'), 'latest is complete');
  assert(shown(v).split('第一次').length === 2, 'nothing duplicated');
  assert([...v.stream.children].filter(e => e.classList.contains('hs-turn')).length === 4, 'dom matches');
  const node = v.turns[3].el;
  await hsReconcileNow(v);
  assert(v.turns[3].el === node, 'same content is not rebuilt');
  records = [ask('x3', '别处又问'), reply('y3', '短')];
  assert(!(await hsReconcileNow(v)) && shown(v).includes('别处的回复'), 'a poorer record does not overwrite');
  records = [ask('z', '不认识的提问'), reply('zz', '不该出现')];
  assert(!(await hsReconcileNow(v)) && !shown(v).includes('不该出现'), 'unknown question is left alone');
  v.historyNewer = 3; const n = calls.length;
  await hsReconcileNow(v); await hsFollowTick(v);
  assert(!calls.slice(n).some(p => /message|pulse/.test(p)), 'a window in the middle of history is not followed');
}
''')


@pytest.mark.desktop
def test_a_reply_missed_while_covered_is_fetched_when_shown(chat):
    chat(r'''
async function run() {
  const v = view();
  hsPour(v, [ask('u1', '问题'), reply('a1', '开头')]);
  records = [ask('u1', '问题'), reply('a1', '开头和完整回复')];
  v.el.style.display = 'none';
  await hsReconcileNow(v);
  assert(v.followLater, 'owed while covered');
  v.el.style.display = '';
  await hsFollowTick(v); await wait(800);
  assert(shown(v).includes('完整回复'), 'fetched once shown');
}
''')


@pytest.mark.desktop
def test_send_now_interrupts_then_sends_once(chat):
    chat(r'''
async function run() {
  const v = view(), sent = [];
  hsDispatch = async (view, text) => { sent.push(text); return true; };
  hsPour(v, [ask('u1', '问题'), reply('a1', '进行中')]);
  hsQPaint(v);
  v.queue = [{text: '先看日志', atts: []}, {text: '别改代码', atts: []}];
  hsBusy(v, true); v.turnReady = false;
  const buttons = () => [...v.el.querySelectorAll('.hs-q-action')];
  assert(buttons().length === 1 && buttons()[0].textContent === '全部立即发送', 'one entry on the last row');
  const row = buttons()[0].closest('.hs-q').getBoundingClientRect(), b = buttons()[0].getBoundingClientRect();
  assert(b.right <= row.right && b.height >= 28, 'reachable on a phone ' + b.height);
  buttons()[0].click(); await wait(20);
  assert(calls.filter(p => p.endsWith('/abort')).length === 1, 'interrupts');
  assert(!sent.length && v.queue.length === 2, 'waits until the turn has really stopped');
  assert(buttons()[0].disabled && buttons()[0].textContent === '正在中断', 'shows progress');
  buttons()[0].click(); await hsQNow(v);
  assert(calls.filter(p => p.endsWith('/abort')).length === 1, 'no second interrupt');
  v.interrupted = v.interruptDrop = false;   // 收尾时由 hsTurnSettled 清掉
  hsBusy(v, false); v.turnReady = true; await hsQFlush(v);
  assert(sent.length === 1 && sent[0] === '先看日志\n\n别改代码', 'sent once, in order');
  assert(!v.queue.length && !v.sendNow, 'clean');

  v.queue = [{text: '再来一条', atts: []}]; abortOk = false; hsBusy(v, true); v.turnReady = false;
  assert(buttons()[0].textContent === '立即发送', 'single message');
  buttons()[0].click(); await wait(20);
  assert(sent.length === 1 && v.queue.length === 1 && !v.sendNow, 'an unconfirmed interrupt keeps the message queued');
  v.queuePaused = true; hsQPaint(v);
  assert(!buttons().some(x => x.textContent === '立即发送'), 'not offered while the queue is paused');
}
''')
