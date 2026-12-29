"""确认卡片的「查看页面」：入口时机、前后同高、右侧打开与提示条；隔离 WebKit，只用合成数据。

2026-12-24 用户反馈：确认卡片只写「节点 4:n54」，看不出在确认什么，也不知道去哪里看。
"""
import pytest
from frontend_context_webkit import ROOT, function, pytestmark, webkit  # noqa: F401

APPROVAL = (ROOT / 'frontend/app-approval.js').read_text(encoding='utf-8')
BROWSER = '\n'.join(function('app-browser.js', name) for name in (
    'browserNativeTab', 'browserTabShown', 'browserViewTab', 'browserRenderAgentTip'))
PLACE = function('app-chat-detail.js', 'hsProcPlace')
ASK = function('app-chat-overlays.js', 'hsAsk')
BODY = '''<main id="main" style="display:block;width:%dpx"><div class="hs-page"><div id="turn"><div class="hs-proc open has-steps">
<div class="hs-proc-bar">处理中</div><div class="hs-proc-body"></div></div></div></div></main>
<div id="browser"><div class="br-agent-tip" hidden><p><b></b><span></span></p><time></time>
<button type="button" class="hs-look">返回对话</button></div></div>'''
STUBS = r'''
const assert = (ok, label) => { if (!ok) throw Error(label); };
const $ = s => document.querySelector(s);
const HS_ICONS = {lock: '<svg></svg>', unlock: '<svg></svg>'};
let NATIVE_BROWSER = true, browserActiveId = '', visible = false, side = 0;
const browserTabs = [{id: 'tab-1', url: 'https://cloud.test/new', curUrl: '', title: 'Agent', agent: true}];
const browserControlState = new Map([['tab-1', {status: 'delegated'}]]);
const _browserHost = u => new URL(u).hostname;
const browserActiveTab = () => browserTabs.find(t => t.id === browserActiveId) || null;
const browserVisible = () => visible;
const browserPage = () => ({el: $('#browser')});
const browserEnsurePage = browserPage;
const browserActivateTab = id => { browserActiveId = id; };
const showAppSide = () => { side++; visible = true; };
const appPageInSide = () => visible;
const proc = $('.hs-proc'), holder = $('#turn');
const turn = {seq: 1, uat: Date.now() - 1000, parts: new Map(), procEl: proc, holder};
const view = {sid: 's1', busy: true, turns: [turn], el: $('.hs-page')};
const _hsViews = new Map([['s1', view]]);
const hsProcHost = () => proc.querySelector('.hs-proc-body');
const hsProcReveal = () => {}, hsProcBox = () => proc;
const now = () => Date.now() / 1000, calls = [];
const op = {id: 'op1', app_id: 'browser', resource_id: 'tab-1', session_id: 's1', turn_seq: 1, name: 'click',
  kind: 'act', intent: '选择 Create component 进入创建表单', input: {node_id: '4:n54'}, effect: 'external_write',
  page_title: '示例平台 · 选择组件类型', status: 'waiting_user', approval_state: 'pending',
  created_at: now(), approval_expires_at: now() + 180};
let ledger = {approvals: [op], browsing: [{session_id: 's1', resource_id: 'tab-1', at: now(), page_title: '示例平台'}]};
async function api(path, opts) {
  calls.push([path, opts && opts.body && JSON.parse(opts.body)]);
  if (path.endsWith('/viewed')) return {approval_expires_at: now() + 600};
  return JSON.parse(JSON.stringify(ledger));
}
const card = () => $('#turn .hs-approval'), height = el => el.getBoundingClientRect().height;
// 重画排在下一帧；窗口在屏幕外时帧会被推迟，只等固定时间会偶发读到旧内容。
const settle = () => new Promise(ok => requestAnimationFrame(() => setTimeout(ok, 60)));
''' + PLACE


@pytest.mark.desktop
@pytest.mark.parametrize('width,theme', [(720, 'dark'), (400, 'light')])
def test_view_page_from_the_card_and_keep_its_height(webkit, width, theme):
    webkit(BODY % width, STUBS + APPROVAL + BROWSER + r'''
async function run() {
  await apprPoll(); await settle();
  const c = card(), line = s => c.querySelector(s);
  assert(line('.hs-t2').textContent === '示例平台 · 选择组件类型 · 这会写入外部系统', 'page named: ' + line('.hs-t2').textContent);
  assert(line('.hs-t2').title.includes('4:n54'), 'technical detail kept on hover');
  const look = line('.hs-t3 .hs-look'), blue = getComputedStyle(line('.hs-pill')).backgroundColor;
  assert(look && look.textContent === '查看页面', 'entry on the third line');
  assert(getComputedStyle(look).color !== blue, 'only the allow button is blue');
  const a = look.getBoundingClientRect(), b = line('.hs-lnk').getBoundingClientRect();
  assert(a.right < b.left, 'entry clears the buttons');
  assert(line('.hs-pill').getBoundingClientRect().right <= c.getBoundingClientRect().right, 'buttons inside');
  assert(!$('.hs-browsing'), 'no second entry while waiting');
  const before = height(c);
  look.click(); await settle();
  assert(side === 1 && browserActiveId === 'tab-1', 'opened beside the chat');
  assert(calls.some(([p, body]) => p.endsWith('/viewed') && body.operation_id === 'op1'), 'asked for more time');
  assert(line('.hs-t3').textContent === '页面已打开' && height(c) === before, 'same height once opened');
  const tip = $('.br-agent-tip');
  assert(!tip.hidden && tip.textContent.includes('助理在等你确认') && tip.textContent.includes('滚动'), 'tip explains');
  assert(/^剩余 (10:00|9:5\d)$/.test(tip.querySelector('time').textContent), 'time from the backend');
  assert(tip.querySelector('.hs-look').hidden, 'no way back needed side by side');
  $('#main').classList.add('app-side-full'); browserRenderAgentTip();
  assert(!tip.querySelector('.hs-look').hidden, 'way back when the page covers the chat');
  Object.assign(op, {status: 'queued', approval_state: 'approved:ui_user', updated_at: now()});
  await apprPoll(); await settle();
  assert(line('.hs-t3').textContent.startsWith('已允许 · ') && height(c) === before, 'same height after the decision');
  assert(line('.hs-t2').textContent === '示例平台 · 选择组件类型 · 这会写入外部系统', 'second line unchanged');
  assert(tip.textContent.includes('助理正在操作'), 'tip follows the run');
  assert(!line('.hs-t3 .hs-look'), 'no entry while the page is already open');
  visible = false; apprRehost(true);
  const again = line('.hs-t3 .hs-look');
  assert(again && line('.hs-t3').textContent.startsWith('已允许 · ') && height(c) === before, 'entry stays after the decision');
  assert(again.getBoundingClientRect().right <= c.getBoundingClientRect().right, 'entry fits');
  const asked = calls.filter(([p]) => p.endsWith('/viewed')).length;
  again.click(); await settle();
  assert(side === 2 && !line('.hs-t3 .hs-look'), 'opens again');
  assert(calls.filter(([p]) => p.endsWith('/viewed')).length === asked, 'nothing left to extend');
  view.busy = false; visible = false; apprRehost(true);
  assert(line('.hs-t3 .hs-look'), 'still there after the turn');
  browserTabs.length = 0; apprRehost(true);
  assert(!line('.hs-t3 .hs-look'), 'gone with the tab');
  browserTabs.push({id: 'tab-1', url: 'https://cloud.test/new', agent: true}); view.busy = visible = true; apprRehost(true);
  browserControlState.set('tab-1', {status: 'paused'}); browserRenderAgentTip();
  assert(tip.textContent.includes('助理已暂停'), 'pause explained');
}
''', width + 60, 800, theme)


@pytest.mark.desktop
def test_a_page_already_open_also_gets_more_time(webkit):
    """2026-12-24 实测：页面先开着、确认后到时没有「查看页面」可点，等待时间就没有延长。"""
    webkit(BODY % 720, STUBS + APPROVAL + BROWSER + r'''
const asked = () => calls.filter(([p]) => p.endsWith('/viewed')).length;
async function run() {
  browserActiveId = 'other'; visible = true;
  await apprPoll(); await settle();
  assert(asked() === 0, 'another tab is not this page');
  browserActiveId = 'tab-1'; apprRehost(true); await settle();
  assert(asked() === 1, 'extended without a click');
  assert(/^剩余 (10:00|9:5\d)$/.test($('.br-agent-tip time').textContent), 'time from the backend');
  apprRehost(true); await apprPoll(); await settle();
  assert(asked() === 1, 'only once');
}
''', 900, 800, 'dark')


@pytest.mark.desktop
def test_running_line_only_while_the_assistant_uses_a_page(webkit):
    webkit(BODY % 720, STUBS + APPROVAL + BROWSER + r'''
async function run() {
  Object.assign(op, {status: 'succeeded', approval_state: 'approved:ui_user'});
  await apprPoll(); await settle();
  const row = $('.hs-proc > .hs-browsing');
  assert(row && row.textContent === '正在操作示例平台查看页面', 'shown: ' + (row && row.textContent));
  // 与「已执行 …」步骤行同款：同一左缘、字号、字重、颜色和行高。
  const step = document.createElement('div'); step.className = 'hs-step';
  step.innerHTML = '<div class="hs-step-h"><span class="hs-step-n">已执行</span><span class="hs-step-a txt">读取页面</span></div>';
  hsProcHost().appendChild(step);
  const look = (el, q) => { const n = el.querySelector(q), c = getComputedStyle(n);
    return [Math.round(n.getBoundingClientRect().left), c.fontSize, c.fontWeight, c.color, c.fontFamily].join('|'); };
  assert(look(row, '.hs-step-n') === look(step, '.hs-step-n'), 'label matches: ' + look(row, '.hs-step-n') + ' / ' + look(step, '.hs-step-n'));
  assert(look(row, '.hs-step-a').split('|').slice(1).join() === look(step, '.hs-step-a').split('|').slice(1).join(), 'detail matches');
  assert(Math.abs(height(row) - height(step)) < 1, 'height ' + height(row) + ' / ' + height(step));
  step.remove();
  apprRehost(true);
  assert($('.hs-browsing') === row, 'unchanged state does not touch the DOM');
  row.querySelector('button').click(); await settle();
  assert(side === 1 && !$('.hs-browsing button'), 'entry goes away once the page is open');
  assert(!calls.some(([p]) => p.endsWith('/viewed')), 'nothing to extend without a pending confirmation');
  view.busy = false; apprBrowsingPaint();
  assert(!$('.hs-browsing'), 'gone when the turn ends');
  view.busy = true; turn.uat = Date.now() + 5000; apprBrowsingPaint();
  assert(!$('.hs-browsing'), 'a page used by an earlier turn does not count');
}
''', 900, 800, 'dark')


@pytest.mark.desktop
def test_running_line_sits_at_the_step_that_used_the_page(webkit):
    """2026-12-24 用户反馈：「正在操作」应按顺序排在对应步骤后，不应一直置顶。"""
    webkit(BODY % 720, STUBS + APPROVAL + BROWSER + r'''
const step = id => { const el = document.createElement('div'); el.id = id; el.textContent = id;
  turn.parts.set(id, {id, el}); hsProcHost().appendChild(el); };
const order = () => [...hsProcHost().children].map(el => el.id || 'row').join();
async function run() {
  Object.assign(op, {status: 'succeeded', approval_state: 'not_required'});
  ledger.approvals = []; step('p1'); step('p2');
  Object.assign(ledger.browsing[0], {after_part_id: 'p1', after_part_index: 1});
  await apprPoll(); await settle();
  assert(order() === 'p1,row,p2', 'after its step: ' + order());
  const row = $('.hs-browsing');
  step('p3'); apprRehost(true);
  assert(order() === 'p1,row,p2,p3' && $('.hs-browsing') === row, 'later steps follow it: ' + order());
  ledger.browsing[0].after_part_id = 'p3'; await apprPoll(); await settle();
  assert(order() === 'p1,p2,p3,row' && document.querySelectorAll('.hs-browsing').length === 1, 'moves with the page: ' + order());
  proc.classList.remove('open'); apprBrowsingPaint();
  assert($('.hs-proc > .hs-browsing') && order() === 'p1,p2,p3', 'reachable while steps are folded');
  proc.classList.add('open'); apprBrowsingPaint();
  assert(order() === 'p1,p2,p3,row', 'back in place: ' + order());
}
''', 900, 800, 'dark')


@pytest.mark.desktop
def test_cards_without_a_page_keep_their_height_too(webkit):
    webkit(BODY % 720, STUBS + APPROVAL + BROWSER + r'''
const hsToolLabel = x => x, hsToolArg = p => p.state.input.command || '', hsScroll = () => {};
const hsStatus = () => {}, hsNewTurn = () => turn;
''' + ASK + r'''
async function run() {
  NATIVE_BROWSER = false;                      // 手机：页面不在这台设备上
  await apprPoll(); await settle();
  const c = card(), before = height(c);
  assert(!$('.hs-look:not(.br-agent-tip *)') && c.querySelector('.hs-t3').textContent === '需要你的确认', 'state instead of entry');
  Object.assign(op, {status: 'rejected', approval_state: 'rejected:ui_user'});
  await apprPoll(); await settle();
  assert(height(c) === before && c.querySelector('.hs-t3').textContent.startsWith('已拒绝'), 'phone card height');
  hsAsk(view, {id: 'q', tool: 'Bash', input: {command: 'npm test'}});
  const ask = [...document.querySelectorAll('#turn .hs-ask')].pop(), high = height(ask);
  assert(ask.querySelector('.hs-t3').textContent === '需要你的确认', 'engine permission card');
  ask.querySelector('.hs-pill').click(); await settle();
  assert(ask.querySelector('.hs-t3').textContent === '已允许' && ask.querySelector('.hs-t2').textContent === 'npm test', 'command stays');
  assert(height(ask) === high, 'engine card height');
  // 要写进页面的内容和要去的地址必须留在明面上。
  assert(_apprCardText({...op, name: 'fill', input: {node_id: 'n1', value: 'demo'}}).includes('值 demo'), 'typed value visible');
  assert(_apprCardText({...op, name: 'navigate', input: {url: 'https://x.test/'}}).includes('https://x.test/'), 'address visible');
}
''', 900, 800, 'dark')


@pytest.mark.desktop
@pytest.mark.parametrize('allow,agent,width', [(True, False, 1000), (False, False, 390), (True, True, 1000)])
def test_corner_notice_shows_the_result_without_changing_size(webkit, allow, agent, width):
    """2026-12-24 用户反馈：右上角卡片点击后尺寸会变。结果应写在原卡片里，不换成另一个盒子。"""
    webkit(BODY % (width - 60), STUBS + APPROVAL + BROWSER + r'''
async function run() {
  const allow = %s;
  if (%s) Object.assign(op, {kind: 'agent_tool', app_id: '', resource_id: ''});
  await apprPoll(); await settle();
  const notice = $('#appr-notice'), box = notice.querySelector('.appr-notice');
  const size = () => [box.offsetWidth, box.offsetHeight].join();   // 不受入场动画的缩放影响
  const before = size(), title = notice.querySelector('.hs-t1').textContent;
  assert(!notice.hidden && box.getBoundingClientRect().height > 40, 'shown');
  const state = allow ? 'approved:ui_user' : 'rejected:ui_user';
  Object.assign(op, {status: allow ? 'queued' : 'rejected', approval_state: state, updated_at: now()});
  await apprPoll(); await settle();
  assert(!notice.hidden && size() === before, 'size ' + before + ' -> ' + size());
  assert(notice.querySelector('.hs-t1').textContent === title, 'same card');
  assert(notice.innerText.includes(allow ? '已允许' : '已拒绝'), 'result: ' + notice.innerText);
  assert(!notice.innerText.includes('可以继续'), 'a rejection must not claim it can continue');
  apprRehost(true);
  assert(!notice.hidden, 'a later refresh does not cut the result short');
  await new Promise(ok => setTimeout(ok, 1700));
  assert(notice.hidden, 'leaves on its own');
}
''' % ('true' if allow else 'false', 'true' if agent else 'false'), width, 800, 'dark')


@pytest.mark.desktop
@pytest.mark.parametrize('width,theme', [(720, 'dark'), (360, 'light')])
def test_group_card_lists_every_step_in_full(webkit, width, theme):
    """2026-12-29 连续执行：确认一次就做完整组，没显示出来的步骤和内容不能算同意过。"""
    webkit(BODY % width, STUBS + APPROVAL + BROWSER + r'''
async function run() {
  const long = '说明'.repeat(400) + '结尾';
  Object.assign(op, {name: 'plan', intent: '把实例名称改为 demo', input: {steps: [
    {action: 'click', target: {role: 'button', name: '编辑'}, expect: {text: 'x'}},
    {action: 'fill', target: {role: 'textbox', name: '<b>名称</b>'}, value: long},
    {action: 'fill', target: {role: 'textbox', name: '备注'}, value: ''},
    {action: 'press', target: {role: 'textbox', name: '名称'}, key: 'Enter', confirm: true},
    {action: 'click', target: {role: 'button', name: '提交'}, confirm: true}]}});
  await apprPoll(); await settle();
  const c = card(), list = c.querySelector('.hs-plan'), rows = [...list.children];
  assert(c.querySelector('.hs-t2').textContent.includes('连续执行 5 步'), 'count: ' + c.querySelector('.hs-t2').textContent);
  for (const line of [c, $('#appr-notice')].map(x => x.querySelector('.hs-t2')))
    assert(line.textContent.endsWith('这会写入外部系统') && line.scrollWidth <= line.clientWidth && line.scrollHeight <= line.clientHeight + 1,
      'the risk is never cut off');
  assert(rows.length === 5 && rows[0].textContent === '点击「编辑」', 'all steps');
  assert(rows[1].textContent === '填写「<b>名称</b>」：' + long && !list.querySelector('b'), 'value in full, as text');
  assert(rows[2].textContent === '填写「备注」：清空', 'clearing is spelled out');
  assert(rows.filter(r => r.querySelector('span')).length === 2 && rows[4].textContent === '点击「提交」执行前再问你', 'marks');
  const box = c.getBoundingClientRect(), pill = c.querySelector('.hs-pill').getBoundingClientRect();
  assert(list.scrollHeight > list.clientHeight && list.clientHeight <= innerHeight * .4 + 1, 'long content scrolls');
  assert(pill.right <= box.right && pill.bottom <= box.bottom && pill.bottom <= innerHeight, 'buttons reachable');
  list.scrollTop = 30; apprRehost(true);
  assert(c.querySelector('.hs-plan') === list && list.scrollTop === 30, 'polling keeps the reading position');
  const item = _apprNode(op);
  $('#main').append(item);
  assert(item.querySelectorAll('.hs-plan > li').length === 5 && item.querySelector('.hs-plan').offsetHeight > 0,
    'the info card shows the steps next to its allow button');
}
''', width + 60, 800, theme)
