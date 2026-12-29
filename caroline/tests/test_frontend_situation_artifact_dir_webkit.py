"""制品列表里的目录就地展开；隔离 WebKit，只用合成数据。

2026-12-29 用户反馈：目录和自动归组用同一个文件夹图标，却点不开，也看不到里面的文件。
"""
import pytest
from frontend_context_webkit import ROOT, pytestmark, webkit  # noqa: F401

SOURCE = (ROOT / 'frontend/app-chat-situation.js').read_text(encoding='utf-8')


@pytest.mark.desktop
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_directory_expands_in_place(webkit, theme):
    webkit('<div class="hs-page hs-sit-open"></div>', r'''
const ICONS = {note: '<svg></svg>', image: '<svg data-image></svg>', code: '', browser: '', braces: '', link: '', file: ''};
const hsEsc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const calls = [], opened = [];
let fail = false, listing = {}, gate = null;
const openFileBrowser = (...a) => opened.push(a);
async function api(url) {
  const path = new URL(url, 'http://x.test').searchParams.get('path');
  calls.push(path);
  if (gate) await gate;
  if (fail) throw Error('synthetic failure');
  return {items: listing[path] || []};
}
''' + SOURCE + r'''
const assert = (ok, label) => { if (!ok) throw Error(label); };
const settle = () => new Promise(ok => setTimeout(ok, 30));
const file = name => ({name, type: 'file'}), base = 'domains/wf/artifacts/';
async function run() {
  DeskI18n.setLocale('zh');
  const page = document.querySelector('.hs-page');
  page.innerHTML = hsSituationMarkup();
  const dir = (name, at) => ({ref: name, title: name, kind: 'dir', path: 'artifacts/' + name, entry: '', at});
  const v = {el: page, situation: {domain: 'wf:branch'}, artifacts: [dir('审批<b>卡', 1),
    {...dir('demo', 1), kind: 'demo', entry: 'artifacts/demo/index.html'}]};
  listing[base + '审批<b>卡'] = [{name: 'sub', type: 'dir'}, file('a <i>.png'), file('b.md')];
  listing[base + '审批<b>卡/sub'] = [file('c.txt')];
  const list = page.querySelector('.hs-sit-artifact-list');
  const group = name => [...list.querySelectorAll('.hs-sit-artifact-group')].find(b => b.textContent.includes(name));
  const shown = () => [...list.querySelectorAll('[data-artifact-file]')].filter(b => b.offsetHeight > 0);
  hsSituationPaintArtifacts(v);
  assert(!calls.length && !shown().length && !list.querySelector('b,i'), 'nothing read before expanding; names stay text');
  group('审批').focus(); group('审批').click();
  assert(list.textContent.includes('加载中'), 'loading is visible');
  await settle();
  assert(calls.join() === base + '审批<b>卡', 'reads the workspace folder: ' + calls);
  assert(shown().length === 2 && shown()[0].querySelector('[data-image]'), 'files listed with their icon');
  assert(document.activeElement === group('审批') && group('审批').getAttribute('aria-expanded') === 'true', 'focus kept');
  assert(!opened.length, 'expanding does not leave the chat');
  shown()[0].click();
  assert(opened[0].join('|') === '_desktop|' + base + '审批<b>卡/a <i>.png||true|false', 'opens the file: ' + opened[0]);
  assert(!list.textContent.includes('c.txt'), 'nested folder stays closed');
  group('sub').click(); await settle();
  assert(shown().some(b => b.textContent === 'c.txt'), 'nested folder expands');
  const before = calls.length;
  hsSituationPaintArtifacts(v); await settle();
  assert(calls.length === before && shown().length === 3, 'periodic refresh keeps it open without reading again');
  listing[base + '审批<b>卡'].push(file('new.md')); v.artifacts[0] = dir('审批<b>卡', 2);
  hsSituationPaintArtifacts(v); await settle();
  assert(calls.length === before + 1 && shown().some(b => b.textContent === 'new.md'), 'follows changes');
  group('审批').click();
  assert(!shown().length, 'collapses');
  fail = true; group('审批').click(); await settle();
  assert(list.textContent.includes('目录暂不可用') && !shown().length, 'failure is stated');
  fail = false; group('审批').click(); group('审批').click(); await settle();
  assert(!list.textContent.includes('目录暂不可用') && shown().length, 'expanding again retries');
  listing[base + '审批<b>卡'] = Array.from({length: 130}, (_, i) => file(i + '.md'));
  group('审批').click(); group('审批').click(); await settle();
  assert(shown().length === 100 && list.textContent.includes('仅显示前 100 项，共 130 项'), 'limit is stated');
  assert(list.clientHeight <= 241 && list.scrollHeight > list.clientHeight, 'scrolls inside the list');
  listing[base + '审批<b>卡'] = [];
  group('审批').click(); group('审批').click(); await settle();
  assert(list.textContent.includes('空目录'), 'empty folder is stated');
  [...list.querySelectorAll('.hs-sit-artifact')].find(b => b.textContent === 'demo').click();
  assert(opened.at(-1)[1] === base + 'demo/index.html', 'a demo still opens its page');
  let release; gate = new Promise(ok => { release = ok; });
  group('审批').click(); group('审批').click();
  v.situation = {domain: 'other'}; v.artifacts = [dir('审批<b>卡', 1)]; hsSituationPaintArtifacts(v);
  release(); await settle();
  assert(group('审批').getAttribute('aria-expanded') === 'false' && !list.textContent.includes('空目录'), 'late result of another assistant is dropped');
}
''', 1200, 800, theme)
