"""应用页：搜索和图标平铺，保留圆角毛玻璃以及点遮罩或 Esc 关闭。"""
import pytest

from frontend_context_webkit import ROOT, pytestmark as native_webkit, webkit  # noqa: F401


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('width,height,theme,panel_w,panel_h', [
    (390, 900, 'light', 318, 300), (900, 795, 'dark', 520, 300), (1100, 300, 'dark', 520, 228),
    (290, 760, 'light', 218, 300),
])
def test_apps_page_renders_icon_grid(webkit, width, height, theme, panel_w, panel_h):
    webkit('<button id="apps-entry" type="button">应用</button>',
           '\n'.join([
               'const escapeHtml = s => String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(\'"\',"&quot;");',
               'const DESKTOP = "_desktop";',
               f'const expectedWidth = {panel_w}, expectedHeight = {panel_h};',
               _slice(),
               r'''
const opened = [];
const desktopApps = [
  {id:'notes', label:'备忘录', desc:'三栏笔记', _source:'official'},
  {id:'shell', label:'终端', desc:'本机 shell', page:'shell', _source:'official'},
  {id:'x', label:'一个名字非常非常长的本地应用', desc:'本地', _source:'local'},
  {id:'browser', label:'浏览器', desc:'网页', page:'browser', _source:'official'},
  {id:'l1', label:'本地一', _source:'local'}, {id:'l2', label:'本地二', _source:'local'},
  {id:'l3', label:'本地三', _source:'local'}, {id:'l4', label:'本地四', _source:'local'},
];
const domains = [];
function _openDomainApp(a) { opened.push(a.id); }
async function run() {
  const entry = document.getElementById('apps-entry');
  entry.focus();
  openStore('apps');
  const modal = document.getElementById('resource-modal'), host = _resourceBody('apps');
  if (host.querySelector('.ap-row, .ap-act, .ap-chips, .ap-cat-title, .wf-h1'))
    throw Error('header or group markup remains');
  const search = host.querySelector('input.ap-q[type=search]');
  if (!search?.getClientRects().length || search !== document.activeElement ||
      search.getAttribute('aria-label') !== '搜索应用' || search.placeholder !== '搜索应用')
    throw Error('search is not visible, focused, and labelled');
  if (document.querySelector('.resource-nav').getClientRects().length) throw Error('left nav still shown');
  const panel = document.querySelector('.sm-panel').getBoundingClientRect(),
        content = document.querySelector('.resource-content').getBoundingClientRect();
  if (Math.abs(content.left - panel.left) > 9.5) throw Error('content not full width ' + (content.left - panel.left));
  if (document.querySelector('.resource-close').getClientRects().length) throw Error('close button still shown');
  if (host.querySelector('.ap-create, .ap-create-menu, .ap-top')) throw Error('create button remains');
  const tiles = [...host.querySelectorAll('.ap-tile')];
  const searchBox = search.closest('label').getBoundingClientRect();
  if (Math.abs((searchBox.left + searchBox.right - panel.left - panel.right) / 2) > .5 ||
      searchBox.top - panel.top > 30 || tiles[0].getBoundingClientRect().top < searchBox.bottom)
    throw Error('search is not centered directly above the grid');
  if (tiles.length !== 8) throw Error('tiles ' + tiles.length);
  if (host.querySelectorAll('.ap-grid').length !== 1) throw Error('apps not in one grid');
  const order = tiles.map(t => t.querySelector('.ap-tname').textContent).join();
  if (order !== '备忘录,终端,浏览器,一个名字非常非常长的本地应用,本地一,本地二,本地三,本地四') throw Error('order ' + order);
  const ic = tiles[0].querySelector('.ap-ic').getBoundingClientRect();
  const searchToIcon = ic.top - searchBox.bottom;
  if (Math.abs(searchToIcon - 34) > .5) throw Error('search-to-first-icon gap ' + searchToIcon);
  if (Math.abs(ic.width - 38) > .5 || Math.abs(ic.height - 38) > .5) throw Error('icon size ' + ic.width);
  for (const t of tiles) {
    const r = t.getBoundingClientRect(), i = t.querySelector('.ap-ic').getBoundingClientRect(),
          n = t.querySelector('.ap-tname').getBoundingClientRect();
    if (Math.abs((i.left + i.right) / 2 - (r.left + r.right) / 2) > .5) throw Error('icon not centered');
    if (n.top < i.bottom) throw Error('name not below icon');
    if (n.right > r.right + .5 || n.left < r.left - .5) throw Error('name overflows tile');
  }
  const first = tiles[0].getBoundingClientRect(), second = tiles[1].getBoundingClientRect();
  if (Math.abs(first.top - second.top) > .5) throw Error('tiles not in one row');
  if (!tiles[0].title.includes('三栏笔记')) throw Error('description not in tooltip');
  const ps = getComputedStyle(document.querySelector('.sm-panel'));
  if (ps.borderRadius !== '16px') throw Error('unexpected panel corner radius ' + ps.borderRadius);
  const alpha = (ps.backgroundColor.match(/rgba\([^)]*,\s*([\d.]+)\)/) || [])[1];
  if (!(Number(alpha) < 1)) throw Error('panel not translucent ' + ps.backgroundColor);
  if (!/blur\(26px\)/.test(ps.webkitBackdropFilter || ps.backdropFilter)) throw Error('panel no blur');
  if (Math.abs(panel.width - expectedWidth) > .5 || Math.abs(panel.height - expectedHeight) > .5)
    throw Error('unexpected panel size ' + panel.width + 'x' + panel.height);
  const scroll = document.querySelector('.resource-scroll'), lastTile = tiles[tiles.length - 1];
  if (expectedWidth === 520 && expectedHeight === 300 && scroll.scrollHeight > scroll.clientHeight + 1)
    throw Error('eight apps should fit at desktop size');
  if ((expectedWidth < 520 || expectedHeight < 300) && scroll.scrollHeight <= scroll.clientHeight)
    throw Error('compact grid should scroll');
  if (scroll.scrollHeight > scroll.clientHeight) scroll.scrollTop = scroll.scrollHeight;
  if (lastTile.getBoundingClientRect().bottom > scroll.getBoundingClientRect().bottom + 1)
    throw Error('last tile cannot be scrolled into view');
  const results = () => [...host.querySelectorAll('.ap-tname')].map(el => el.textContent).join();
  const type = (text, isComposing = false) => {
    search.value = text;
    search.dispatchEvent(new InputEvent('input', {bubbles: true, isComposing}));
  };
  type('终', true);
  if (results() !== order) throw Error('filtered before IME committed');
  search.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, isComposing:true}));
  if (modal.hidden) throw Error('Escape closed the launcher during IME composition');
  search.dispatchEvent(new CompositionEvent('compositionend'));
  if (results() !== '终端') throw Error('IME filter did not run');
  type(' SHELL ');
  if (results() !== '终端' || scroll.scrollTop !== 0) throw Error('description filter failed');
  refreshResourceApps();
  if (search !== host.querySelector('.ap-q') || search.value !== ' SHELL ' || results() !== '终端' ||
      document.activeElement !== search) throw Error('catalog refresh interrupted the search');
  host.querySelector('.ap-tile').click();
  if (opened.join() !== 'shell') throw Error('click did not open filtered app');
  type('不存在');
  const status = host.querySelector('[role=status]');
  if (results() || status.hidden || status.textContent !== '没有匹配的应用') throw Error('no-match state is missing');
  type('');
  if (results() !== order || !status.hidden) throw Error('clearing search did not restore all apps');
  search.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
  if (!modal.hidden || document.activeElement !== entry) throw Error('Escape did not close and restore focus');
  openStore('apps');
  modal.querySelector('.resource-backdrop').click();
  if (!modal.hidden) throw Error('outside click did not close');
}
'''
           ]), width=width, height=height, theme=theme)


def _slice():
    src = (ROOT / 'frontend/app-assets-apps.js').read_text()
    nav = (ROOT / 'frontend/app-rail-nav.js').read_text()
    start = src.index('function _appKey')
    end = src.index('function renderHeadRecent')
    tail = src[src.index('async function _renderAppsPage'):]
    resource = nav[nav.index('const _resourcePages'):nav.index('// 导航路由')]
    return resource + '\n' + src[start:end] + '\n' + tail
