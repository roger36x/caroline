"""@ 助理：在真实 WebKit 里打字、选择、删除、草稿往返；用产品自己的键盘与粘贴绑定，只用合成数据。"""
import re
import sys

import pytest
from frontend_context_webkit import CSS, ROOT, function
from frontend_i18n_js import BROWSER_SCRIPT

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

pytestmark = [pytest.mark.desktop,
              pytest.mark.skipif(sys.platform != 'darwin' or not sync_playwright, reason='需要 Playwright WebKit')]
PAGE = (ROOT / 'frontend/app-chat-page.js').read_text(encoding='utf-8')
INPUT = (ROOT / 'frontend/app-chat-input.js').read_text(encoding='utf-8')
KEYS = PAGE[PAGE.index('  v.inp.addEventListener("keydown"'):PAGE.index('  // Esc 是会话级动作')]
PASTE = PAGE[PAGE.index('  v.inp.addEventListener("copy"'):PAGE.index('  const fin = el.querySelector(".hs-file");')]
MODEL = (ROOT / 'frontend/app-chat-model.js').read_text(encoding='utf-8')
SCRIPT = '\n'.join([
    BROWSER_SCRIPT,
    re.search(r'^const HS_U_FENCE = .*$', MODEL, re.M).group(0), re.search(r'^const HS_U_TICK = .*$', MODEL, re.M).group(0),
    *(function('app-chat-model.js', n) for n in ('hsUserText', 'hsUserPlain', 'hsUserLiteral')),
    'const HS_INP_BLOCK = new Set(["DIV", "P", "LI", "PRE", "BLOCKQUOTE"]);',
    *(function('app-chat-composer.js', n) for n in ('hsInpText', 'hsFill', 'hsEscape')),
    'const HS_CMD_HL = "hs-cmd";',
    *(function('app-chat-input.js', n) for n in ('hsSendSync', 'hsCmdPaint', 'hsSlashSync', 'hsSlashHide', 'hsSlashRun', 'hsSlashKey')),
    *(function('app-assistants.js', n) for n in ('assistantNameForSession', 'assistantTemporaryHeader')),
    (ROOT / 'frontend/app-chat-mention.js').read_text(encoding='utf-8'),
    '''
const list = [{id: 'as-1', name: 'Main', session: 'adp_self'}, {id: 'as-2', name: 'Server 行为管控助手', session: 'adp_main2'},
  {id: 'as-3', name: 'Unopened', session: ''}];
const assistantList = () => list;
const _termsList = [{id: 'adp_kid1', assistant_parent: 'as-1', assistant_child_name: 'ServerCLI 变更能力补充', time: 3},
  {id: 'adp_kid2', assistant_parent: 'as-1', assistant_child_name: 'ServerCLI 开发助理', time: 2},
  {id: 'adp_orphan', assistant_parent: 'as-gone', assistant_child_name: 'Orphan', time: 9},
  {id: 'adp_plain', title: 'Plain chat', time: 9}, {id: 'adp_main2', time: 1}];
const termById = sid => _termsList.find(t => t.id === sid);
const hsPhoneInput = () => false, hsEditKey = () => false, hsDraftSave = () => {}, hsAttAdd = () => {};
const hsSlashAll = () => [{n: '/goal', d: 'Set a goal', eng: true}, {n: '/clear', d: 'Clear', eng: true}];
const sent = [], store = {};
Object.defineProperty(window, 'localStorage', {value: {getItem: k => store[k] ?? null, setItem: (k, x) => { store[k] = x; }}});
const el = document.querySelector('.hs-page');
const v = {sid: 'adp_self', el, inp: el.querySelector('.hs-inp'), atts: [], busy: true, interrupted: 0};
const hsInterrupt = () => { v.interrupted++; };
const hsSend = x => { sent.push(hsInpText(x.inp).trim()); x.inp.textContent = ''; };
''', KEYS, PASTE])
BODY = '''<div class="overlay-content hs-page" style="position:absolute;inset:0;display:block"><div class="bub hs-u-body"></div>
<div class="hs-box" style="position:absolute;left:20px;right:20px;bottom:20px"><div class="hs-inp" contenteditable="true"></div>
<div class="hs-row"><button class="hs-send"></button></div></div></div>'''
KID1 = '助理「ServerCLI 变更能力补充」（会话号 adp_kid1）'


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as p:
        b = p.webkit.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    pg = browser.new_page(viewport={'width': 900, 'height': 600})
    errors = []
    pg.on('pageerror', lambda e: errors.append(str(e)))
    pg.set_content('<!doctype html><html data-theme="dark"><meta charset="utf-8"><style>' + CSS + '</style><body>' + BODY
                   + '<script>' + SCRIPT + '</script>')
    pg.locator('.hs-inp').click()
    yield pg
    pg.close()
    assert not errors, errors


def names(page):
    return page.locator('.hs-slash .hs-sl-n').all_text_contents()


def text(page):
    return page.evaluate('hsInpText(v.inp)')


def test_pick_shows_the_name_and_sends_the_session_id(page):
    page.keyboard.type('问下 @')
    # 自己、没有会话的助理、主助理已删除的子助理和普通会话都不列；没 @ 过时按最近活动排。
    assert names(page) == ['ServerCLI 变更能力补充', 'ServerCLI 开发助理', 'Server 行为管控助手']
    assert page.locator('.hs-slash .hs-sl-d').all_text_contents() == ['Main', 'Main', '主助理']
    page.keyboard.press('Enter')
    assert not page.evaluate('sent.length') and page.locator('.hs-slash').count() == 0
    assert page.locator('.hs-inp .hs-at').all_text_contents() == ['@ServerCLI 变更能力补充']
    assert page.locator('.hs-inp .hs-at').get_attribute('title') == 'Main · ServerCLI 变更能力补充'
    page.keyboard.type('到哪了')
    assert '@' not in text(page)     # 原生引擎会把 @词 当成文件
    page.keyboard.press('Enter')
    assert page.evaluate('sent') == ['问下 ' + KID1 + ' 到哪了']


def test_filter_arrows_mouse_and_recent_first(page):
    page.keyboard.type('@cli')
    assert names(page) == ['ServerCLI 变更能力补充', 'ServerCLI 开发助理']
    page.keyboard.press('ArrowDown')
    page.keyboard.press('Tab')
    assert 'adp_kid2' in text(page)
    page.keyboard.type('和 @server')
    assert names(page)[0] == 'ServerCLI 开发助理'      # 刚 @ 过的排前面
    page.locator('.hs-slash .hs-sl').nth(2).click()
    assert 'adp_main2' in text(page) and page.locator('.hs-inp .hs-at').count() == 2


def test_backspace_removes_the_whole_name(page):
    page.keyboard.type('请 @')
    page.keyboard.press('Enter')
    page.keyboard.press('Backspace')
    assert text(page) == '请 '
    page.keyboard.type('@')
    page.keyboard.press('Enter')
    page.keyboard.type('好')
    page.keyboard.press('Backspace')
    assert page.locator('.hs-inp .hs-at').count() == 1   # 先删普通字
    page.keyboard.press('Backspace')
    for _ in '请 ':
        page.keyboard.press('Backspace')
    page.keyboard.type('@')
    page.keyboard.press('Enter')
    page.keyboard.press('Backspace')
    assert page.evaluate('v.inp.matches(":empty")')      # 占位文字能重新出现


def test_not_opened_by_email_and_escape_does_not_stop_the_turn(page):
    page.keyboard.type('me@')
    assert names(page) == []
    page.keyboard.type(' @')
    assert names(page)
    page.keyboard.press('Escape')
    page.keyboard.type('s')
    assert names(page) == [] and page.evaluate('v.interrupted') == 0   # 关掉后接着打字不再弹
    page.keyboard.type(' x\u3000@')
    assert names(page)
    page.keyboard.type('没有这个人')
    assert names(page) == []
    page.keyboard.press('Enter')
    assert page.evaluate('sent.length') == 1


def test_draft_history_paste_and_copy_keep_the_reference(page):
    raw = '先问 ' + KID1
    page.evaluate('t => hsFill(v, t)', raw)              # 草稿、撤回、取回排队都走这里
    assert page.locator('.hs-inp .hs-at').count() == 1 and text(page).strip() == raw
    page.keyboard.type('再说')
    assert text(page) == raw + ' 再说'
    copied = page.evaluate('''() => { const s = getSelection(); s.selectAllChildren(v.inp);
      const data = new DataTransfer(); hsRefClip(v, {type: 'copy', preventDefault() {}, clipboardData: data}); return data.getData('text/plain'); }''')
    assert copied == raw + ' 再说'
    page.evaluate('hsFill(v, "头尾"); getSelection().collapse(v.inp.firstChild, 1)')
    page.evaluate('''t => { const data = new DataTransfer(); data.setData('text/plain', t);
      const ev = new Event('paste', {cancelable: true}); Object.defineProperty(ev, 'clipboardData', {value: data}); v.inp.dispatchEvent(ev); }''', KID1)
    page.keyboard.type('X')
    assert text(page) == '头' + KID1 + 'X尾' and page.locator('.hs-inp .hs-at').count() == 1


def test_english_text_one_colour_and_phone_width(page):
    page.evaluate("DeskI18n.setLocale('en')")
    page.keyboard.type('Ask @')
    page.keyboard.press('Enter')
    raw = text(page).strip()
    assert raw == 'Ask assistant “ServerCLI 变更能力补充” (session adp_kid1)'
    page.evaluate("t => hsUserText(document.querySelector('.bub'), '/goal ' + t)", raw)
    assert page.locator('.bub .hs-at').inner_text() == '@ServerCLI 变更能力补充'
    colour = "s => getComputedStyle(document.querySelector(s)).color"
    for theme, want in (('dark', 'rgb(109, 143, 200)'), ('light', 'rgb(57, 104, 168)')):
        page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
        assert {page.evaluate(colour, s) for s in ('.hs-inp .hs-at', '.bub .hs-at', '.bub .hs-u-cmd')} == {want}
        assert page.evaluate("getComputedStyle(v.inp, '::highlight(hs-cmd)').color") == want
    page.set_viewport_size({'width': 320, 'height': 600})
    page.keyboard.type('@')
    box, pop = page.locator('.hs-box').bounding_box(), page.locator('.hs-slash').bounding_box()
    assert pop['x'] >= box['x'] and pop['x'] + pop['width'] <= box['x'] + box['width'] + 1
