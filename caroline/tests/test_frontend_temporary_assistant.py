"""Temporary assistant sidebar workflow in an isolated native WebKit page."""
import pytest

from frontend_context_webkit import ROOT, function, pytestmark as native_webkit, webkit  # noqa: F401


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('width,theme', [(390, 'light'), (1100, 'dark')])
def test_create_fold_switch_and_clear_temporary_assistant(webkit, width, theme):
    core = (ROOT / 'frontend/app-core.js').read_text()
    close_icon = next(line for line in core.splitlines() if 'data-desk-icon=\\"ICONS.close\\"' in line)
    webkit('<aside id="asst-list" style="width:245px"></aside><span id="overlay-title"></span>',
           '\n'.join([
               'const ICONS = {' + close_icon + '};',
               (ROOT / 'frontend/app-assistants.js').read_text(),
               function('app-pages.js', 'setOverlayTitle'),
               function('app-panel-terms.js', '_applyTermsList'),
               function('app-chat-page.js', 'hsClearTemporaryView'),
               function('app-chat-page.js', 'hsReleaseDraftView'),
               r'''
const domains = [{id:'as-main', kind:'assistant', name:'Caroline', avatar:'C', session:'adp_main'}];
let _termsList = [{id:'adp_main', engine:'pi', domain:'as-main'}];
const wbState = {}, WF_MENU_ICONS = {};
let activeTermId = 'adp_main', pActive = {url:'chat:adp_main'}, overlayOpen = true;
const pages = [pActive], _hsViews = new Map();
const $ = s => document.querySelector(s);
const escapeHtml = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
const termById = sid => _termsList.find(r => r.id === sid);
const storage = new Map();
const localStorage = { setItem:(k,v)=>storage.set(k,v), getItem:k=>storage.get(k) ?? null, removeItem:k=>storage.delete(k) };
const HS_DRAFT_KEY = sid => 'desk-test-draft:' + sid;
const HS_PAGE = sid => 'chat:' + sid;
const invalidateSessionBuckets = () => {}, _syncOpenChatTitles = () => {};
let lastChatPage = pActive, items, confirmed = false, clears = 0, creates = 0, renames = 0, promptAnswer = null;
window.prompt = () => promptAnswer;
const childName = '界面 <检查> & "核对"';
const navPush = () => {}, setTermHead = () => {};
const _deskNotice = msg => { throw Error(msg); };
function attachTerminal(id) {
  activeTermId = id;
  pActive = pages.find(p => p.url === HS_PAGE(id));
  if (!pActive) { pActive = {url:HS_PAGE(id)}; pages.push(pActive); }
  lastChatPage = pActive;
  setOverlayTitle(pActive); paintAssistantSelection(id);
}
function closePage(p, opts) {
  if (opts.remember !== false || p.url !== 'chat:adp_child') throw Error('not scoped to child');
  pages.splice(pages.indexOf(p), 1); pActive = null;
}
function openCtxMenu(x, y, menu) { items = menu; return {isOpen:()=>true}; }
async function api(path, opts) {
  if (path.endsWith('/repos')) return {repos:[]};
  if (path === '/workbench/domains/as-main/assistant-children' && opts.method === 'POST') {
    creates++;
    const {name, source} = JSON.parse(opts.body);
    if (source === 'adp_child') {
      if (name !== '子分支') throw Error('forked child name mismatch: ' + name);
      return {id:'adp_child2', assistant_parent:'as-main', assistant_child_name:name, forked_from:source, domain:'as-main', engine:'pi', time:{created:2}};
    }
    if (source || name !== childName) throw Error('name not submitted or trimmed');
    return {id:'adp_child', assistant_parent:'as-main', assistant_child_name:name, domain:'as-main', engine:'pi', time:{created:1}};
  }
  if (path === '/workbench/domains/as-main/assistant-children/adp_child' && opts.method === 'PUT') {
    renames++;
    return {id:'adp_child', assistant_parent:'as-main', assistant_child_name:JSON.parse(opts.body).name};
  }
  if (path.endsWith('/adp_child?stop=1') && opts.method === 'DELETE') { clears++; return {ok:true}; }
  throw Error('unexpected request');
}
window.confirm = () => confirmed;
async function run() {
  renderAssistants();
  $('.asst-item').dispatchEvent(new MouseEvent('contextmenu', { bubbles:true, button:2 }));
  const newChild = items.find(i => i.label === DeskI18n.t('assistant.newChild')).fn;
  newChild();
  const openInput = $('.asst-child-modal[open] input');
  if (creates || !openInput) throw Error('name dialog did not open or sent too early');
  if (document.activeElement !== openInput) throw Error('name input was not focused');
  $('.asst-child-modal[open] .asst-cancel').click();
  if (creates || $('.asst-child-modal[open]')) throw Error('cancelling created a child');
  newChild();
  const dialog = $('.asst-child-modal[open]'), form = dialog.querySelector('form');
  const nameInput = form.elements.name;
  nameInput.value = '   ';
  await form.onsubmit(new Event('submit'));
  if (creates || form.querySelector('[role=alert]').hidden) throw Error('blank names must be rejected');
  nameInput.value = '  ' + childName + '  ';
  await form.onsubmit(new Event('submit'));
  const list = $('.asst-children');
  if (creates !== 1 || dialog.open || !list || list.hidden || !$('.asst-child-item.active')) throw Error('child did not open');
  if ($('.asst-child-item .asst-name').textContent !== childName) throw Error('name missing from sidebar');
  if ($('#overlay-title').textContent !== 'Caroline · ' + childName) throw Error('header must show parent · child, without the temporary label');
  if ($('#overlay-title').querySelector('检查')) throw Error('unescaped title');
  if ($('.asst-child-item').children.length !== 1 || !$('.asst-child-item > .asst-name')) throw Error('child should show only its name');
  if (getComputedStyle(list).borderInlineStartWidth !== '1px') throw Error('missing tree line');
  const parentName = $('.asst-item .asst-name').getBoundingClientRect(), childText = $('.asst-child-item .asst-name').getBoundingClientRect();
  const avatar = $('.asst-item .asst-av').getBoundingClientRect(), line = list.getBoundingClientRect().left + .5;
  if (Math.abs(parentName.left - childText.left) > .5) throw Error('child name must start in the parent name column');
  if (Math.abs(parentName.left - avatar.right - 8) > .5) throw Error('avatar-to-name gap should be 8px');
  if (Math.abs(line - (avatar.left + avatar.width / 2)) > 1) throw Error('tree line should sit under the avatar center');
  if ($('.asst-child-row').children.length !== 1 || $('.asst-child-row').firstElementChild !== $('.asst-child-item'))
    throw Error('child row must not have a separate close button');
  function checkFoldGlyph() {
    const button = $('.asst-child-fold'), shape = button.querySelector('svg path');
    const box = button.getBoundingClientRect(), ink = shape.getBBox();
    const center = new DOMPoint(ink.x + ink.width / 2, ink.y + ink.height / 2).matrixTransform(shape.getScreenCTM());
    if (box.width !== 24 || box.height !== 24 || Math.abs(center.x - (box.left + box.width / 2)) > .25
        || Math.abs(center.y - (box.top + box.height / 2 + 1)) > .25) throw Error('fold glyph optical offset changed');
    for (const part of ['.asst-av', '.asst-name']) {
      const r = $('.asst-item ' + part).getBoundingClientRect();
      const opticalOffset = part === '.asst-name' ? -1.5 : -1;
      if (Math.abs(r.top + r.height / 2 - center.y - opticalOffset) > .25) throw Error('fold glyph does not align with ' + part);
    }
  }
  checkFoldGlyph();
  $('.asst-child-fold').click();
  if (!list.hidden || activeTermId !== 'adp_child') throw Error('fold changed session');
  checkFoldGlyph();
  $('.asst-child-fold').click();
  $('.asst-item').click();
  if (activeTermId !== 'adp_main') throw Error('main did not open');
  $('.asst-child-item').click();
  if (activeTermId !== 'adp_child') throw Error('child did not reopen');
  const childMenu = (label, sid = 'adp_child') => {
    items = null;
    const btn = $(`.asst-child-item[data-sid="${sid}"]`);
    const nativeMenu = btn.dispatchEvent(new MouseEvent('contextmenu', {bubbles:true, cancelable:true, button:2}));
    if (nativeMenu || items?.map(i => i.label).join('|') !== [DeskI18n.t('assistant.newChild'), DeskI18n.t('menu.rename'), DeskI18n.t('assistant.clearChild')].join('|'))
      throw Error('child right-click menu must expose New sub-assistant, Rename and Close and clear');
    return items.find(i => i.label === label).fn();
  };
  const clearFromMenu = () => childMenu(DeskI18n.t('assistant.clearChild'));
  promptAnswer = '  ';
  await childMenu(DeskI18n.t('menu.rename'));
  if (renames) throw Error('blank rename was sent');
  promptAnswer = '  图标 <新>  ';
  await childMenu(DeskI18n.t('menu.rename'));
  if (renames !== 1 || termById('adp_child').assistant_child_name !== '图标 <新>') throw Error('rename not applied');
  if ($('.asst-child-item .asst-name').textContent !== '图标 <新>') throw Error('sidebar name not refreshed');
  if ($('#overlay-title').textContent !== 'Caroline · 图标 <新>') throw Error('header not refreshed after rename');
  // Fork a second sub-assistant from the renamed child.
  childMenu(DeskI18n.t('assistant.newChild'), 'adp_child');
  const forkDialog = $('.asst-child-modal[open]');
  if (!forkDialog || !forkDialog.querySelector('.asst-hint')?.textContent.includes('图标 <新>'))
    throw Error('fork dialog missing source child hint');
  const forkForm = forkDialog.querySelector('form');
  forkForm.elements.name.value = '  子分支  ';
  await forkForm.onsubmit(new Event('submit'));
  if (creates !== 2 || forkDialog.open || activeTermId !== 'adp_child2') throw Error('forked child did not open');
  if ($('#overlay-title').textContent !== 'Caroline · 子分支') throw Error('forked child header wrong');
  if (document.querySelectorAll('#asst-children-as-main .asst-child-row').length !== 2) throw Error('forked child must stay sibling under main');
  $('.asst-child-item[data-sid="adp_child"]').click();
  await clearFromMenu();
  if (clears || !$('.asst-child-row[data-sid="adp_child"]')) throw Error('cancel cleared the child');
  confirmed = true;
  localStorage.setItem(HS_DRAFT_KEY('adp_child'), 'temporary draft');
  localStorage.setItem(HS_DRAFT_KEY('adp_main'), 'main draft');
  await clearFromMenu();
  if (clears !== 1 || $('.asst-child-row[data-sid="adp_child"]') || termById('adp_child')) throw Error('child was not cleared');
  if (!$('.asst-child-row[data-sid="adp_child2"]')) throw Error('clearing source child must keep forked sibling');
  if (localStorage.getItem(HS_DRAFT_KEY('adp_child')) !== null || localStorage.getItem(HS_DRAFT_KEY('adp_main')) !== 'main draft') throw Error('draft cleanup escaped child');
  if (activeTermId !== 'adp_main' || $('#overlay-title').textContent !== 'Caroline') throw Error('did not return to main');
}
''']), width, 800, theme)


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_assistant_fields_keep_one_rounded_stroke_on_focus(webkit, theme):
    webkit('''<section class="asst-modal" style="position:relative">
        <label class="arr-field asst-field"><span>名称</span><input type="text" name="name"></label>
        <label class="arr-field asst-field"><span>Prompt</span><textarea name="role"></textarea></label>
      </section>
      <section class="asst-modal asst-child-modal" style="position:relative">
        <label class="arr-field asst-field"><span>名称</span><input type="text" name="child"></label>
      </section>
      <label class="arr-field"><input name="unrelated"></label>''', r'''
async function run() {
  // 隔离 WKWebView 不取得窗口键盘焦点；在夹具中显式套用原 :focus 规则测量呈现。
  const focusRule=[...document.styleSheets[0].cssRules]
    .find(rule=>rule.selectorText==='.asst-field :is(input, textarea):focus');
  const style=document.createElement('style');
  style.textContent=focusRule.cssText.replace(':focus','[data-test-focus]');
  document.head.append(style);
  function stroke(field) {
    const s=getComputedStyle(field);
    if(s.borderTopWidth!=='0px'||s.borderBottomLeftRadius!=='11px'||s.outlineStyle!=='none'||s.appearance!=='none')
      throw Error(field.name+' must use CSS rounded corners without a native outline');
    if(!/0px 0px 0px 1px$/.test(s.boxShadow)) throw Error(field.name+' must have a single outset 1px stroke: '+s.boxShadow);
    return s.boxShadow;
  }
  const fields=[...document.querySelectorAll('.asst-field :is(input, textarea)')];
  const calm=fields.map(stroke);
  for(const [i, field] of fields.entries()) {
    const bounds=field.getBoundingClientRect();
    field.focus();
    if(document.activeElement!==field) throw Error('field not focusable');
    field.setAttribute('data-test-focus','');
    if(stroke(field)===calm[i]) throw Error(field.name+' needs visible focus feedback');
    const after=field.getBoundingClientRect();
    if(after.width!==bounds.width||after.height!==bounds.height) throw Error('focus changed field geometry');
    field.blur();
    field.removeAttribute('data-test-focus');
    if(stroke(field)!==calm[i]) throw Error('unfocused stroke not restored');
  }
  const unrelated=getComputedStyle(document.querySelector('[name=unrelated]'));
  if(unrelated.borderRadius!=='9px'||unrelated.boxShadow!=='none') throw Error('non-assistant field changed');
}
''', 900, 796, theme)


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_assistant_avatar_glow_and_child_drag_reorder(webkit, theme):
    webkit('<aside id="asst-list" style="width:245px"></aside>',
           '\n'.join([
               (ROOT / 'frontend/app-assistants.js').read_text(),
               function('app-rail-nav.js', 'applyOrder'),
               function('app-rail-nav.js', 'mergeOrderedSubset'),
               function('app-rail-nav.js', 'makeReorderable'),
               r'''
const domains = [
  {id:'as-a', kind:'assistant', name:'Caroline', avatar:'C', session:'adp_a'},
  {id:'as-b', kind:'assistant', name:'GlaDos', avatar:'G', session:'adp_b'},
];
let _termsList = [
  {id:'adp_a', engine:'pi', domain:'as-a'},
  {id:'adp_c1', engine:'pi', domain:'as-a', assistant_parent:'as-a', assistant_child_name:'UI', created:1},
  {id:'adp_c2', engine:'pi', domain:'as-a', assistant_parent:'as-a', assistant_child_name:'Assistance Icon', created:2},
  {id:'adp_c3', engine:'pi', domain:'as-a', assistant_parent:'as-a', assistant_child_name:'Search', created:3},
  {id:'adp_b', engine:'pi', domain:'as-b'},
  {id:'adp_b1', engine:'pi', domain:'as-b', assistant_parent:'as-b', assistant_child_name:'AI Gateway', created:4},
];
const wbState = {};
const savedPatches = [];
function saveState(patch) { savedPatches.push(patch); }
let activeTermId = 'adp_c1';
const opened = [];
const escapeHtml = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
const termById = sid => _termsList.find(r => r.id === sid);
const attachTerminal = id => { activeTermId = id; opened.push(id); paintAssistantSelection(id); };
const navPush = () => {};
async function run() {
  renderAssistants();
  const av = document.querySelector('.asst-av');
  const avStyle = getComputedStyle(av);
  if (!avStyle.backgroundImage.includes('radial-gradient')) throw Error('avatar missing radial glow: ' + avStyle.backgroundImage);
  if (!avStyle.boxShadow || avStyle.boxShadow === 'none') throw Error('avatar missing box-shadow glow');
  const avRect = av.getBoundingClientRect();
  if (Math.abs(avRect.width - 20) > .5 || Math.abs(avRect.height - 20) > .5) throw Error('avatar size changed');

  const idsOf = parentId => [...document.querySelectorAll(`#asst-children-${parentId} .asst-child-row`)].map(el => el.dataset.sid);
  if (idsOf('as-a').join() !== 'adp_c1,adp_c2,adp_c3') throw Error('initial order ' + idsOf('as-a'));

  // Drag third child above first child inside as-a; dragging past bottom should stay within as-a.
  const firstBtn = document.querySelector('#asst-children-as-a .asst-child-item[data-sid="adp_c1"]');
  const thirdBtn = document.querySelector('#asst-children-as-a .asst-child-item[data-sid="adp_c3"]');
  const firstRect = firstBtn.getBoundingClientRect();
  const thirdRect = thirdBtn.getBoundingClientRect();
  thirdBtn.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true, button:0, buttons:1,
    clientX: thirdRect.left + 20, clientY: thirdRect.top + thirdRect.height / 2}));
  document.dispatchEvent(new MouseEvent('mousemove', {bubbles:true, cancelable:true, buttons:1,
    clientX: thirdRect.left + 20, clientY: thirdRect.top - 10}));
  if (!document.body.classList.contains('reorder-active')) throw Error('drag did not activate on mouse move');
  document.dispatchEvent(new MouseEvent('mousemove', {bubbles:true, cancelable:true, buttons:1,
    clientX: firstRect.left + 20, clientY: firstRect.top + 2}));
  document.dispatchEvent(new MouseEvent('mouseup', {bubbles:true, cancelable:true, button:0, buttons:0}));
  thirdBtn.click(); // Trailing click after drag must be suppressed.
  if (opened.length) throw Error('drag drop triggered click: ' + opened);
  if (idsOf('as-a').join() !== 'adp_c3,adp_c1,adp_c2') throw Error('reordered dom ' + idsOf('as-a'));
  if (idsOf('as-b').join() !== 'adp_b1') throw Error('other parent affected');
  const lastPatch = savedPatches[savedPatches.length - 1];
  if (lastPatch?.sessionOrder?.['asst-children:as-a']?.join() !== 'adp_c3,adp_c1,adp_c2')
    throw Error('saved order mismatch: ' + JSON.stringify(lastPatch));

  // Re-rendering preserves the saved order.
  renderAssistants();
  if (idsOf('as-a').join() !== 'adp_c3,adp_c1,adp_c2') throw Error('order lost after rerender: ' + idsOf('as-a'));

  // Regular click without drag still opens the sub-assistant.
  document.querySelector('#asst-children-as-a .asst-child-item[data-sid="adp_c2"]').click();
  if (opened.join() !== 'adp_c2') throw Error('normal click broken: ' + opened);
}
'''
           ]), 900, 760, theme)


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_assistant_and_child_names_shimmer_when_session_active(webkit, theme):
    webkit('<aside id="panel" style="width:240px"><div id="asst-list"></div></aside>',
           '\n'.join([
               'let _asstActive = ""; let activeTermId = "adp_c1";',
               'const hiddenDomains = []; const _asstChildFolded = new Set();',
               'const domains = ['
               '{id:"as-a", kind:"assistant", name:"Caroline", session:"adp_main_a"},'
               '{id:"as-b", kind:"assistant", name:"GLaDos", session:"adp_main_b"}];',
               'let _termsList = ['
               '{id:"adp_main_a", busy:true, alive:true},'
               '{id:"adp_main_b", busy:false, alive:true, agents:1},'
               '{id:"adp_c1", assistant_parent:"as-a", assistant_child_name:"Assistance Icon", created:1, busy:false, alive:true},'
               '{id:"adp_c2", assistant_parent:"as-a", assistant_child_name:"UI", created:2, busy:false, alive:false}];',
               'const _hsViews = new Map();',
               'const wbState = {sessionOrder:{}};',
               function('app-assistants.js', 'assistantList'),
               function('app-assistants.js', 'assistantAvatarHtml'),
               function('app-assistants.js', 'assistantChildOrderKey'),
               function('app-assistants.js', 'orderAssistantChildren'),
               function('app-assistants.js', 'bindAssistantChildReorder'),
               function('app-assistants.js', 'assistantChildRows'),
               function('app-assistants.js', 'assistantSessionWorking'),
               function('app-assistants.js', 'paintAssistantActivity'),
               function('app-assistants.js', 'paintAssistantSelection'),
               function('app-assistants.js', 'renderAssistants'),
               r'''
const escapeHtml = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
const termById = sid => _termsList.find(r => r.id === sid);
const termState = s => (s.busy ? 'working' : s.agents ? 'agents' : s.alive ? 'idle' : 'dormant');
async function run() {
  renderAssistants();
  const mainA = document.querySelector('#asst-list .asst-item[data-id="as-a"]');
  const mainB = document.querySelector('#asst-list .asst-item[data-id="as-b"]');
  const child1 = document.querySelector('#asst-list .asst-child-item[data-sid="adp_c1"]');
  const child2 = document.querySelector('#asst-list .asst-child-item[data-sid="adp_c2"]');
  if (!mainA.classList.contains('is-working')) throw Error('busy main assistant should shimmer');
  if (!mainB.classList.contains('is-working')) throw Error('assistant with active subagents should shimmer');
  if (child1.classList.contains('is-working') || child2.classList.contains('is-working')) {
    throw Error('idle children should not shimmer');
  }
  const nameA = mainA.querySelector('.asst-name');
  const csA = getComputedStyle(nameA);
  if (csA.animationName !== 'hs-shimmer-text') throw Error('expected hs-shimmer-text, got ' + csA.animationName);
  const clipA = csA.webkitBackgroundClip || csA.backgroundClip;
  if (clipA !== 'text') throw Error('expected background-clip:text, got ' + clipA);
  const period = parseFloat(csA.backgroundSize);
  // 并行门禁下离屏 WebKit 的动画首帧可能晚于 140ms 才推进；最多等十轮，等到位置变化为止。
  const x0 = parseFloat(getComputedStyle(nameA).backgroundPositionX);
  let x1 = x0, delta = 0;
  for (let i = 0; i < 10 && !(delta > 0.5); i++) {
    await new Promise(r => setTimeout(r, 140));
    x1 = parseFloat(getComputedStyle(nameA).backgroundPositionX);
    delta = x1 - x0;
    if (delta < -period / 2) delta += period;
  }
  if (!(delta > 0.5)) throw Error(`expected left-to-right shimmer on assistant name: x0=${x0}, x1=${x1}`);

  // Live view turning busy activates shimmer on selected child immediately; turning idle stops mainA immediately.
  // Hidden or cold views (stale after an SSE gap, or never loaded) must not override the list.
  const hiddenEl = document.createElement('div'); hiddenEl.style.display = 'none';
  document.body.appendChild(hiddenEl);
  _hsViews.set('adp_main_a', {busy: false, historyReady: true, el: hiddenEl});
  _hsViews.set('adp_c1', {busy: false, historyReady: false});
  paintAssistantActivity();
  if (!mainA.classList.contains('is-working')) throw Error('hidden stale view must not hide busy list row');
  const liveEl = document.createElement('div'); document.body.appendChild(liveEl);
  _hsViews.set('adp_c1', {busy: true, historyReady: true, el: liveEl});
  _hsViews.set('adp_main_a', {busy: false, historyReady: true, el: liveEl});
  paintAssistantActivity();
  if (!child1.classList.contains('is-working')) throw Error('live busy child should shimmer immediately');
  if (mainA.classList.contains('is-working')) throw Error('live idle main assistant should stop shimmer immediately');
  const nameC1 = child1.querySelector('.asst-name');
  if (getComputedStyle(nameC1).animationName !== 'hs-shimmer-text') {
    throw Error('selected active child should shimmer over .active style');
  }
  if (getComputedStyle(nameA).animationName !== 'none') {
    throw Error('stopped assistant should stop shimmer animation');
  }
}
'''
           ]), 900, 760, theme)


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('width,theme', [(390, 'light'), (1100, 'dark')])
def test_missing_main_session_is_relinked_only_after_the_user_picks_one(webkit, width, theme):
    webkit('<aside id="asst-list" style="width:245px"></aside>', '\n'.join([
        'const ICONS = {}, WF_MENU_ICONS = {};',
        (ROOT / 'frontend/app-assistants.js').read_text(),
        r"""
const domains = [{id:'as-main', kind:'assistant', name:'Caroline', session:''}];
let _termsList = [{id:'adp_old', engine:'pi', domain:'as-main'}], activeTermId = '', opened = '';
const wbState = {}, calls = [];
const $ = s => document.querySelector(s);
const escapeHtml = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
const termById = sid => _termsList.find(r => r.id === sid);
const _applyTermsList = rows => { _termsList = rows; };
const navPush = () => {}, attachTerminal = id => { opened = id; };
const _deskNotice = msg => { throw Error(msg); };
let failPatch = true, legacy = false, sessions = [{id:'adp_old', title:'<b>原对话</b>', updated:1}, {id:'adp_2', title:'', updated:2}];
async function api(path, opts) {
  const body = JSON.parse(opts.body);
  calls.push([path.split('/').pop(), body]);
  if (path === '/workbench/domains/as-main/assistant') {
    if (failPatch) throw Object.assign(Error('x'), {status:500, detail:'写入失败'});
    return {ok:true};
  }
  if (legacy) throw Object.assign(Error('x'), {status:409, detail:'后端说明', code:'assistant_session_legacy'});
  if (!domains[0].session) throw Object.assign(Error('x'), {status:409, detail:'后端说明',
    code:'assistant_session_missing', data:{sessions}});
  return {id:'adp_child', assistant_parent:'as-main', assistant_child_name:body.name, engine:'pi', time:{created:1}};
}
async function run() {
  openAssistantChildDialog(domains[0]);
  const dialog = $('.asst-child-modal[open]'), form = dialog.querySelector('form'), alert = form.querySelector('[role=alert]');
  const relink = form.querySelector('.asst-relink'), select = form.elements.session, button = form.querySelector('[type=submit]');
  const submit = () => form.onsubmit(new Event('submit'));
  const T = k => DeskI18n.t('assistant.' + k);
  if (relink.getClientRects().length) throw Error('picker must stay hidden until it is needed');
  form.elements.name.value = '检查';
  await submit();
  if (alert.textContent !== T('sessionMissing') || !relink.getClientRects().length) throw Error('missing session not explained');
  if (select.value || select.options.length !== 3 || button.textContent !== T('relinkAction')) throw Error('must not preselect');
  if (!select.options[1].text.startsWith('<b>原对话</b> · ') || !select.options[2].text.startsWith(T('relinkUntitled')))
    throw Error('wrong labels: ' + select.options[1].text);
  const box = select.getBoundingClientRect(), outer = dialog.getBoundingClientRect();
  if (box.left < outer.left || box.right > outer.right || button.disabled || select.disabled) throw Error('picker unusable');
  await submit();
  if (calls.length !== 1 || alert.textContent !== T('relinkRequired')) throw Error('sent without a choice');
  select.value = 'adp_old';
  await submit();
  if (calls.length !== 2 || domains[0].session || !alert.textContent.includes('写入失败') || button.disabled)
    throw Error('failed relink must stop and stay retryable');
  failPatch = false;
  await submit();
  if (JSON.stringify(calls.slice(2)) !== JSON.stringify([['assistant', {session:'adp_old'}], ['assistant-children', {name:'检查'}]]))
    throw Error('wrong requests: ' + JSON.stringify(calls));
  if (domains[0].session !== 'adp_old' || dialog.open || opened !== 'adp_child') throw Error('child did not open');
  domains[0].session = ''; sessions = [];
  openAssistantChildDialog(domains[0]);
  const again = $('.asst-child-modal[open] form');
  again.elements.name.value = '检查';
  await again.onsubmit(new Event('submit'));
  if (again.querySelector('[role=alert]').textContent !== T('sessionNone')
      || again.querySelector('.asst-relink').getClientRects().length) throw Error('empty list needs its own hint');
  legacy = true;
  await again.onsubmit(new Event('submit'));
  if (again.querySelector('[role=alert]').textContent !== T('sessionLegacy')
      || again.querySelector('.asst-relink').getClientRects().length) throw Error('older conversation needs its own reason');
}
"""]), width, 800, theme)
