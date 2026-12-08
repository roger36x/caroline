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
let lastChatPage = pActive, items, confirmed = false, clears = 0, creates = 0;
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
    const {name} = JSON.parse(opts.body);
    if (name !== childName) throw Error('name not submitted or trimmed');
    return {id:'adp_child', assistant_parent:'as-main', assistant_child_name:name, domain:'as-main', engine:'pi', time:{created:1}};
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
  function glyph(action, item) {
    const button = $(action), shape = button.querySelector('svg path');
    const box = button.getBoundingClientRect(), ink = shape.getBBox();
    const center = new DOMPoint(ink.x + ink.width / 2, ink.y + ink.height / 2).matrixTransform(shape.getScreenCTM());
    if (box.width !== 24 || box.height !== 24 || Math.abs(center.x - (box.left + box.width / 2)) > .25
        || Math.abs(center.y - (box.top + box.height / 2)) > .25) throw Error(action + ' glyph off-center');
    for (const part of (item === '.asst-item' ? ['.asst-av', '.asst-name'] : ['.asst-name'])) {
      const r = $(item + ' ' + part).getBoundingClientRect();
      const optical = item === '.asst-child-item' ? 1 : 0;  // 叉号对齐文字视觉中线,比行框中心低 1px
      if (Math.abs(center.y - (r.top + r.height / 2) - optical) > .25) throw Error(action + ' does not align with ' + part);
    }
    const scale = Math.abs(shape.getScreenCTM().a);
    return {x:center.x, width:scale * ink.width, stroke:scale * parseFloat(getComputedStyle(shape).strokeWidth)};
  }
  const close = glyph('.asst-child-x', '.asst-child-item');
  const fold = glyph('.asst-child-fold', '.asst-item');
  // 叉号比箭头窄约 1px,视觉大小才相当;渲染线宽保持一致。
  if (Math.abs(close.x - fold.x) > .25 || Math.abs(fold.width - close.width - 1.125) > .25 || Math.abs(close.stroke - fold.stroke) > .05)
    throw Error('close glyph should be slightly narrower than fold, with the same stroke and column');
  $('.asst-child-fold').click();
  if (!list.hidden || activeTermId !== 'adp_child') throw Error('fold changed session');
  glyph('.asst-child-fold', '.asst-item');
  $('.asst-child-fold').click();
  $('.asst-item').click();
  if (activeTermId !== 'adp_main') throw Error('main did not open');
  $('.asst-child-item').click();
  if (activeTermId !== 'adp_child') throw Error('child did not reopen');
  await clearAssistantChild('adp_child');
  if (clears || !$('.asst-child-row')) throw Error('cancel cleared the child');
  confirmed = true;
  localStorage.setItem(HS_DRAFT_KEY('adp_child'), 'temporary draft');
  localStorage.setItem(HS_DRAFT_KEY('adp_main'), 'main draft');
  await clearAssistantChild('adp_child');
  if (clears !== 1 || $('.asst-child-row') || termById('adp_child')) throw Error('child was not cleared');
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
function run() {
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
    if(!/0px 0px 0px 1px inset$/.test(s.boxShadow)) throw Error(field.name+' must have a single inset stroke: '+s.boxShadow);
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
