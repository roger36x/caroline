"""Mobile chat gutter and two-thirds ticks share one layout; synthetic data only."""
from pathlib import Path

import pytest

from frontend_context_webkit import pytestmark as _native_webkit, webkit  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / 'frontend/style.css').read_text(encoding='utf-8')


def test_mobile_composer_uses_twenty_pixel_bottom_gap_without_changing_desktop():
    mobile = CSS[CSS.index('/* ---- 会话页的手机布局'):]
    assert '.hs-page .hs-composer { padding-bottom: calc(20px + env(safe-area-inset-bottom)); }' in mobile
    assert 'padding: 4px var(--hs-pad-r) 20px var(--hs-pad-l)' in CSS


def test_mobile_ticks_gain_two_pixels_of_edge_space_without_shrinking_hit_area():
    mobile = CSS[CSS.index('/* ---- 会话页的手机布局'):]
    assert '.hs-page .hs-toc { left: 2px; width: 18px; padding-left: 2px; max-height: 66%; }' in mobile
    assert '* { box-sizing: border-box; }' in CSS


def test_mobile_gutter_and_touch_restore_share_wider_right_margin():
    assert '.hs-page .hs-wrap, .hs-page .hs-composer { --hs-pad-l: 22px; --hs-pad-r: 20px; }' in CSS
    assert '.hs-page { --hs-mobile-pad-r: 20px; }' in CSS
    assert CSS.count('--hs-pad-r: var(--hs-mobile-pad-r, 18px)') == 2


def test_mobile_box_and_context_rail_share_rounder_corners():
    desktop, mobile = CSS.split('/* ---- 会话页的手机布局', 1)
    assert '.hs-page .hs-box { padding: 12px 13px 8px; }' in mobile
    assert '.frw-composer, .hs-page { --hs-box-radius: 26px; }' in mobile
    assert '.hs-page .hs-context-rail { border-radius: 26px 26px 0 0; }' in mobile
    assert '.frw-composer, .hs-page { --hs-box-radius: 28px; }' in desktop
    assert 'background: var(--hs-box-bg); border-radius: var(--hs-box-radius);' in desktop
    assert 'border-radius: 28px 28px 0 0;' in desktop


def test_mobile_phone_typography_is_scoped_to_coarse_pointer_non_windows():
    marker = '/* 手机触屏排版统一：'
    phone = CSS[CSS.index(marker):CSS.index('/* ---- 终端应用的手机布局')]
    assert '@media (pointer: coarse) and (max-width: 980px), (pointer: coarse) and (max-height: 520px)' in phone
    assert '--font-weight-regular: 400;' in phone
    assert 'html:not(.os-windows) #conv-head { font-size: 17px; }' in phone
    assert 'html:not(.os-windows) #panel .side-brand .brand { font-size: 21px; }' in phone
    assert 'html:not(.os-windows) #panel .side-fixed .side-fx {' in phone
    assert 'font-size: 16.5px; padding: 10px 12px; gap: 12px;' in phone
    assert 'html:not(.os-windows) #panel #asst-list .asst-item {' in phone
    assert 'width: 22px; height: 22px; flex: 0 0 22px; font-size: 13.5px;' in phone
    assert 'html:not(.os-windows) #panel .proj-fold .pf-name { font-size: 16.5px; }' in phone
    assert 'html:not(.os-windows) #panel .side-foot #engine-pick {' in phone
    assert 'html:not(.os-windows) #panel #settings-btn .settings-icon { width: 19px; height: 19px; }' in phone
    assert 'html:not(.os-windows) .hs-page .hs-u-body,' in phone
    assert 'html:not(.os-windows) .hs-page .hs-execution-body { font-size: 16.5px; line-height: 24px; }' in phone
    assert 'html:not(.os-windows) .hs-page .hs-status { font-size: 15.5px; }' in phone
    assert 'html:not(.os-windows) .hs-page .hs-step-h { --hs-step-font-size: 15px; }' in phone
    assert ':is(.hs-page .hs-turn, body) .md :is(th, td) {' in CSS
    assert 'overflow-wrap: normal; word-break: normal;' in CSS
    assert 'html:not(.os-windows) .md table { font-size: 14.5px; }' in phone
    assert 'html:not(.os-windows) .hs-page .hs-composer {' in phone
    assert 'padding-bottom: calc(32px + env(safe-area-inset-bottom));' in phone
    assert 'html.kb-open:not(.os-windows) .hs-page .hs-composer {' in phone
    assert 'padding-bottom: 8px;' in phone
    term_ui = (ROOT / 'frontend/app-assets-term-ui.js').read_text(encoding='utf-8')
    assert 'root.classList.toggle("kb-open", maxH - h > 120);' in term_ui
    assert 'html:not(.os-windows) .hs-page .hs-send { width: 32px; height: 32px; }' in phone
    assert 'html:not(.os-windows) .hs-page .hs-clip svg { width: 18px; height: 18px; }' in phone
    assert 'html:not(.os-windows) .hs-composer-icon { width: 14px; height: 14px; }' in phone
    assert 'html:not(.os-windows) .hs-page .hs-inp,' in phone
    assert 'html:not(.os-windows) .frw-input { font-size: 16.5px !important; line-height: 24px; }' in phone
    assert '.hs-page .hs-u-peer-head, .hs-page .hs-execution-head,\n}' not in CSS


@pytest.mark.desktop
@_native_webkit
def test_native_webkit_phone_typography_without_affecting_desktop_or_windows(webkit):
    webkit('''
<div id="conv-head">设置</div>
<aside id="panel">
  <div class="side-brand"><span id="brand" class="brand">Caroline</span><button id="side-search-btn"><svg id="search-ic" viewBox="0 0 24 24"></svg></button></div>
  <div class="side-fixed"><button id="nav-item" class="side-fx"><span id="nav-ic" class="fx-ic fx-ic-chat"></span><span>助理</span></button></div>
  <div id="asst-list">
    <div class="asst-row"><button id="asst-item" class="side-fx asst-item"><span id="asst-av" class="asst-av">C</span><span class="asst-name">Caroline</span></button></div>
    <div class="asst-children"><div class="asst-child-row"><button id="asst-child" class="side-fx asst-child-item"><span class="asst-name">子助理</span></button></div></div>
  </div>
  <div id="panel-list">
    <div class="proj-fold"><span id="proj-name" class="pf-name">Caroline</span></div>
    <div id="sess-item" class="term-item"><span class="ti-label">UI</span></div>
  </div>
  <div class="side-foot"><div class="foot-row"><button id="engine-pick" class="side-fx"><span class="fx-ic"><svg id="eng-ic" viewBox="0 0 24 24"></svg><span id="shepherd-ic" class="brand-shepherd img-ic" style="display:none"></span></span><span>Shepherd</span></button><button id="settings-btn" class="foot-ic"><span id="set-ic" class="settings-icon"></span></button></div></div>
</aside>
<div id="engine-menu" class="float-menu">
  <div id="eng-group" class="fm-head">独立引擎</div>
  <div class="fm-row"><span class="fm-icon"><svg id="menu-eng-ic" viewBox="0 0 24 24"></svg></span><span class="fm-main"><span id="menu-eng-title" class="fm-title">Antigravity</span></span></div>
  <div class="fm-row fm-shepherd on"><span class="fm-icon"><span id="menu-shepherd-ic" class="brand-shepherd img-ic"></span></span><span class="fm-main"><span id="menu-shepherd-title" class="fm-title">Shepherd</span></span><span class="fm-check">●</span></div>
</div>
<main class="overlay-content hs-page">
  <div class="hs-stream">
    <div class="hs-u"><div id="user-bubble" class="hs-bubble"><div id="user-plain" class="hs-u-body">用户消息 <code id="user-code">cmd</code></div></div></div>
    <div class="hs-text md">
      <h2 id="h2">章节</h2><h3 id="h3">小节</h3><h4 id="h4">子节</h4>
      <p>正文 <code id="inline-code">sync-home</code></p>
      <table><thead><tr><th>区域</th><th id="tbl-th">手机端（非 Windows）</th><th>Mac 桌面端</th></tr></thead>
      <tbody><tr><td>基础字重（<code>--font-weight-regular</code>：用户气泡、输入框）</td><td><code>400</code></td><td id="tbl-td"><code id="tbl-code">350</code></td></tr></tbody></table>
      <div class="cd-code"><pre class="hljs"><code id="block-code">echo hi</code></pre></div>
    </div>
    <div id="proc-status" class="hs-status st-done"><span class="hs-st-t">已中断</span><span id="dur" class="hs-st-d">5.2s</span><span id="st-next" class="hs-st-next">查看步骤</span></div>
    <div class="hs-proc-body">
      <div id="step-head" class="hs-step-h"><span class="hs-step-n">已执行</span><span id="step-arg" class="hs-step-a">git status</span></div>
      <div id="think-body" class="hs-think-body">思考过程</div>
      <div id="lead" class="hs-text hs-lead">过程引子</div>
      <div id="activity" class="hs-activity">等待返回</div>
    </div>
    <div class="hs-foot"><span id="foot-time" class="hs-time">12月10日 00:50</span><span id="foot-gen" class="hs-gen">Gemini</span></div>
  </div>
  <div id="hs-comp" class="hs-composer"><div id="hs-box" class="hs-box"><div id="inp" class="hs-inp" contenteditable="true">草稿</div>
    <div class="hs-row"><button class="hs-clip"><svg id="clip-ic" viewBox="0 0 24 24"></svg></button><span id="mode-pill" class="hs-mode"><span id="mode-ic" class="hs-composer-icon is-lock"></span>全部自动放行</span><span class="hs-model"><span id="m1" class="hs-m1">Antigravity</span><span id="m2" class="hs-m2">high</span></span><button id="send-btn" class="hs-send"><svg id="send-ic" viewBox="0 0 24 24"></svg></button></div>
  </div></div>
</main>''', '''
async function run() {
  const css = document.querySelector('style').textContent;
  const markup = [...document.body.children].filter(el => el.tagName !== 'SCRIPT').map(el => el.outerHTML).join('');
  const ids = ['conv-head','brand','search-ic','nav-item','nav-ic','asst-item','asst-av','asst-child','proj-name','sess-item','engine-pick','eng-ic','set-ic','eng-group','menu-eng-ic','menu-eng-title','menu-shepherd-ic','menu-shepherd-title','user-bubble','user-plain','user-code','h2','h3','h4','inline-code','tbl-th','tbl-td','tbl-code','block-code','proc-status','dur','st-next','step-head','step-arg','think-body','lead','activity','foot-time','foot-gen','hs-comp','hs-box','inp','clip-ic','mode-pill','mode-ic','m1','m2','send-btn','send-ic'];
  const measure = async (platform, width, height, coarse, theme = 'cyan') => {
    const f = document.createElement('iframe');
    f.style.cssText = `position:fixed;left:0;top:0;width:${width}px;height:${height}px;border:0;`;
    document.body.appendChild(f);
    const d = f.contentDocument;
    d.open();
    d.write('<!doctype html><html class="' + platform + '" data-theme="' + theme + '"><head><style>'
      + (coarse ? css.replaceAll('(pointer: coarse)', '(min-width: 0px)') : css)
      + '</style></head><body>' + markup + '</body></html>');
    d.close();
    await new Promise(r => setTimeout(r, 20));
    const styles = id => {
      const el = d.getElementById(id);
      const s = f.contentWindow.getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return { size: s.fontSize, weight: s.fontWeight, line: s.lineHeight, width: s.width, height: s.height, rectH: Math.round(r.height), padTop: s.paddingTop, padBottom: s.paddingBottom, wrap: s.overflowWrap, color: s.color };
    };
    const out = Object.fromEntries(ids.map(id => [id, styles(id)]));
    // The engine picker shows either the SVG or the Shepherd image, never both.
    d.getElementById('eng-ic').style.display = 'none';
    d.getElementById('shepherd-ic').style.removeProperty('display');
    out['shepherd-ic'] = styles('shepherd-ic');
    out.navGlyph = f.contentWindow.getComputedStyle(d.getElementById('nav-ic'), '::before').width;
    out._vw = f.contentWindow.innerWidth;
    f.remove();
    return out;
  };
  const phone = await measure('', 390, 844, true);
  const foldablePhone = await measure('', 872, 672, true);
  const phoneKb = await measure('kb-open', 390, 460, true);
  const narrowMac = await measure('', 390, 844, false);
  const foldableDesktop = await measure('', 872, 672, false);
  const desktop = await measure('', 1280, 800, false);
  const winPhone = await measure('os-windows', 390, 844, true);
  const lightPhone = await measure('', 390, 844, true, 'light');
  const lightDesktop = await measure('', 1280, 800, false, 'light');

  if (foldablePhone['user-plain'].size !== '16.5px' || foldablePhone['inp'].size !== '16.5px' || foldablePhone['hs-comp'].padBottom !== '32px' || foldablePhone['brand'].size !== '21px')
    throw Error('unfolded foldable missed phone typography ' + JSON.stringify([foldablePhone['user-plain'], foldablePhone['inp'], foldablePhone['hs-comp'], foldablePhone['brand']]));
  if (foldableDesktop['user-plain'].size !== desktop['user-plain'].size || foldableDesktop['user-plain'].weight !== '350' || foldableDesktop['inp'].size !== '15px' || foldableDesktop['hs-comp'].padBottom !== '20px')
    throw Error('872x672 desktop affected ' + JSON.stringify([foldableDesktop['user-plain'], foldableDesktop['inp'], foldableDesktop['hs-comp']]));

  if (phone['conv-head'].size !== '17px') throw Error('phone conv-head ' + phone['conv-head'].size);
  if (phone['brand'].size !== '21px' || phone['search-ic'].width !== '19px') throw Error('phone brand ' + JSON.stringify(phone['brand']) + JSON.stringify(phone['search-ic']));
  if (phone['nav-item'].size !== '16.5px' || phone['nav-item'].weight !== '450' || phone['nav-item'].rectH < 40 || phone['nav-ic'].width !== '22px' || phone.navGlyph !== '19px') throw Error('phone nav ' + JSON.stringify([phone['nav-item'], phone['nav-ic'], phone.navGlyph]));
  if (phone['asst-item'].size !== '16.5px' || phone['asst-item'].rectH < 44 || phone['asst-av'].width !== '22px' || phone['asst-av'].size !== '13.5px' || phone['asst-child'].size !== '16px') throw Error('phone asst ' + JSON.stringify([phone['asst-item'], phone['asst-av'], phone['asst-child']]));
  if (phone['proj-name'].size !== '16.5px' || phone['proj-name'].weight !== '450') throw Error('phone proj ' + JSON.stringify(phone['proj-name']));
  if (phone['sess-item'].size !== '16px' || phone['sess-item'].weight !== '400') throw Error('phone sess ' + JSON.stringify(phone['sess-item']));
  if (phone['engine-pick'].size !== '16px' || phone['engine-pick'].weight !== '450' || phone['eng-ic'].height !== '16px' || phone['shepherd-ic'].width !== '20px' || phone['set-ic'].width !== '19px') throw Error('phone foot ' + JSON.stringify([phone['engine-pick'], phone['eng-ic'], phone['shepherd-ic'], phone['set-ic']]));
  for (const [layout, font, svg, shepherd] of [[phone, '16px', '18px', '20px'], [phoneKb, '16px', '18px', '20px'], [narrowMac, '13.5px', '16px', '18px'], [desktop, '13.5px', '16px', '18px'], [winPhone, '13.5px', '16px', '18px']]) {
    const metrics = [layout['menu-eng-title'].size, layout['menu-shepherd-title'].size, layout['menu-eng-ic'].height, layout['menu-shepherd-ic'].height, layout['eng-group'].size];
    if (metrics.join('/') !== [font, font, svg, shepherd, '14px'].join('/')) throw Error('engine menu ' + metrics.join('/'));
  }
  const menuColors = layout => [layout['menu-eng-title'].color, layout['menu-shepherd-title'].color].join('/');
  for (const layout of [phone, narrowMac, desktop]) {
    if (menuColors(layout) !== 'rgb(225, 225, 225)/rgb(237, 237, 237)') throw Error('dark menu ' + menuColors(layout));
  }
  for (const layout of [lightPhone, lightDesktop]) {
    if (menuColors(layout) !== 'rgb(13, 13, 13)/rgb(13, 13, 13)') throw Error('light menu ' + menuColors(layout));
  }
  if (menuColors(winPhone) !== 'rgb(251, 251, 251)/rgb(251, 251, 251)') throw Error('Windows menu ' + menuColors(winPhone));
  if (phone['user-plain'].size !== '16.5px' || phone['user-plain'].line !== '24px' || phone['user-plain'].weight !== '400') throw Error('phone user ' + JSON.stringify(phone['user-plain']));
  if (phone['user-bubble'].padTop !== '7.5px' || phone['user-bubble'].padBottom !== '8.5px') throw Error('phone bubble pad ' + JSON.stringify(phone['user-bubble']));
  if (phone['user-code'].size !== '14px' || phone['inline-code'].size !== '14px') throw Error('phone inline code ' + phone['user-code'].size + '/' + phone['inline-code'].size);
  if (phone['block-code'].size !== desktop['block-code'].size) throw Error('phone block code changed ' + phone['block-code'].size);
  if (phone['h2'].size !== '19.5px' || phone['h3'].size !== '17.5px' || phone['h4'].size !== '16.5px') throw Error('phone headings ' + phone['h2'].size + '/' + phone['h3'].size + '/' + phone['h4'].size);
  if (phone['proc-status'].size !== '15.5px' || phone['dur'].weight !== '400') throw Error('phone proc status ' + JSON.stringify(phone['proc-status']));
  if (phone['st-next'].size !== '15px' || phone['step-head'].size !== '15px' || phone['think-body'].size !== '15px') throw Error('phone proc detail ' + phone['st-next'].size + '/' + phone['step-head'].size + '/' + phone['think-body'].size);
  if (phone['step-arg'].size !== '14px' || phone['lead'].size !== '14px') throw Error('phone proc arg/lead ' + phone['step-arg'].size + '/' + phone['lead'].size);
  if (phone['activity'].size !== '13.5px' || phone['activity'].weight !== '400') throw Error('phone activity ' + JSON.stringify(phone['activity']));
  if (phone['foot-time'].size !== '13px' || phone['foot-gen'].size !== '13px') throw Error('phone foot ' + phone['foot-time'].size + '/' + phone['foot-gen'].size);
  if (phone['hs-comp'].padBottom !== '32px') throw Error('phone composer padBottom ' + phone['hs-comp'].padBottom);
  if (phoneKb['hs-comp'].padBottom !== '8px') throw Error('phone kb composer padBottom ' + phoneKb['hs-comp'].padBottom);
  if (phone['tbl-td'].wrap !== 'normal' || phone['tbl-code'].rectH > 26 || phone['tbl-th'].rectH > 40) throw Error('phone table wrapped ' + JSON.stringify([phone['tbl-th'], phone['tbl-td'], phone['tbl-code']]));
  if (phone['clip-ic'].width !== '18px' || phone['mode-pill'].size !== '13.5px' || phone['mode-ic'].width !== '14px' || phone['m1'].size !== '14px' || phone['send-btn'].width !== '32px' || phone['send-ic'].width !== '16px') throw Error('phone composer controls ' + JSON.stringify([phone['clip-ic'], phone['mode-pill'], phone['mode-ic'], phone['m1'], phone['send-btn'], phone['send-ic']]));
  if (phone['inp'].size !== '16.5px' || phone['inp'].line !== '24px' || phone['inp'].weight !== '400') throw Error('phone inp ' + JSON.stringify(phone['inp']));

  // Narrow Mac keeps 350 weight and desktop process/bubble sizes (not coarse phone rules),
  // while shared table anti-crush rules still keep short table cells/headers from splitting.
  if (narrowMac['tbl-td'].wrap !== 'normal' || narrowMac['tbl-code'].rectH > 26 || narrowMac['tbl-th'].rectH > 40) throw Error('narrow mac table wrapped ' + JSON.stringify([narrowMac['tbl-th'], narrowMac['tbl-td'], narrowMac['tbl-code']]));
  if (narrowMac['tbl-th'].size !== '12.5px') throw Error('narrow mac table font changed ' + narrowMac['tbl-th'].size);
  if (narrowMac['hs-comp'].padBottom !== '20px' || narrowMac['send-btn'].width !== '28px') throw Error('narrow mac composer changed ' + JSON.stringify([narrowMac['hs-comp'], narrowMac['send-btn']]));
  if (narrowMac['user-plain'].size !== '15px' || narrowMac['user-plain'].weight !== '350') throw Error('narrow mac changed ' + JSON.stringify(narrowMac['user-plain']));
  if (narrowMac['proc-status'].size !== '14.5px' || narrowMac['step-head'].size !== '14px') throw Error('narrow mac proc changed ' + narrowMac['proc-status'].size + '/' + narrowMac['step-head'].size);
  if (narrowMac['nav-item'].size !== '15px' || narrowMac['asst-item'].size !== '14.5px' || narrowMac['asst-av'].width !== '20px' || narrowMac['engine-pick'].size !== '14.5px') throw Error('narrow mac nav changed ' + JSON.stringify([narrowMac['nav-item'], narrowMac['asst-item'], narrowMac['asst-av'], narrowMac['engine-pick']]));
  if (desktop['user-plain'].weight !== '350' || desktop['inp'].size !== '15px' || desktop['asst-av'].width !== '20px' || desktop['hs-comp'].padBottom !== '20px') throw Error('desktop changed vw=' + desktop._vw + ' ' + JSON.stringify(desktop['inp']));
  for (const layout of [narrowMac, desktop, winPhone]) {
    if (layout.navGlyph !== '17px' || layout['search-ic'].height !== '17px' || layout['asst-av'].width !== '20px' || layout['eng-ic'].height !== '14px' || layout['shepherd-ic'].width !== '18px' || layout['set-ic'].width !== '17px') throw Error('non-phone icons changed ' + JSON.stringify([layout.navGlyph, layout['search-ic'], layout['asst-av'], layout['eng-ic'], layout['shepherd-ic'], layout['set-ic']]));
  }
  // Windows keeps its own typography rules untouched by phone coarse-pointer block
  if (winPhone['user-plain'].size === '16.5px' || winPhone['inp'].size === '16.5px' || winPhone['hs-comp'].padBottom === '32px') throw Error('windows changed ' + JSON.stringify(winPhone['user-plain']));
}
''', 1280, 800)


@pytest.mark.desktop
@_native_webkit
@pytest.mark.parametrize('width, radius, padding', [
    (320, 26, 13), (390, 26, 13), (820, 26, 13), (900, 28, 18), (1100, 28, 18),
])
def test_native_webkit_composer_corners_and_notice_alignment(webkit, width, radius, padding):
    webkit('''<main class="overlay-content hs-page"><div class="hs-composer">
      <div class="hs-env hs-col warning has-detail blocking review on"><div class="hs-env-bar">
        <span class="hs-env-t">上一轮内容无法验证。</span>
        <button class="hs-env-chev"><span class="hs-env-review-label">查看处理方式</span></button>
        <button class="hs-env-a">隔离并继续</button>
      </div></div>
      <div class="hs-box hs-col"><div class="hs-inp">草稿</div><div class="hs-row"></div></div>
    </div></main><div class="frw-composer">草稿</div>''', f'''
function run() {{
  const box = document.querySelector('.hs-box');
  const notice = document.querySelector('.hs-env');
  const chat = getComputedStyle(box);
  const home = getComputedStyle(document.querySelector('.frw-composer'));
  if (chat.borderRadius !== '{radius}px' || home.borderRadius !== '{radius}px') throw Error('composer radius');
  if (chat.paddingInlineStart !== '{padding}px') throw Error('composer padding changed');
  for (const open of [false, true]) {{
    notice.classList.toggle('open', open);
    const b = box.getBoundingClientRect(), n = notice.getBoundingClientRect();
    const left = n.left - b.left, right = b.right - n.right;
    if (Math.abs(left - {radius}) > .5 || Math.abs(right - {radius}) > .5)
      throw Error(`notice inset ${{left}} / ${{right}}`);
    if (Math.abs(b.top - n.bottom - 5) > .5) throw Error('notice vertical gap changed');
    for (const button of notice.querySelectorAll('button')) {{
      const r = button.getBoundingClientRect();
      if (button.matches('.hs-env-a') && !open) {{
        if (r.width) throw Error('confirmation action visible before review');
      }} else if (!r.width || r.left < n.left || r.right > n.right) {{
        throw Error('notice button outside: ' + button.className);
      }}
    }}
  }}
}}
''', width, 800)


@pytest.mark.desktop
@_native_webkit
def test_native_webkit_unfolded_foldable_drawer_and_track_alignment(webkit):
    css_json = __import__('json').dumps(CSS)
    webkit('', f'''
async function run() {{
  const BASE = {css_json};
  const TOUCH_CSS = BASE.replaceAll('(pointer: coarse)', '(min-width: 0px)');
  const probe = async (touch) => {{
    const f = document.createElement('iframe');
    f.style.cssText = 'width:872px;height:672px;border:0';
    document.body.appendChild(f);
    const d = f.contentDocument;
    d.open();
    d.write('<!doctype html><html lang="zh"><head><style>' + (touch ? TOUCH_CSS : BASE) + '</style></head>'
      + '<body><div id="app"><aside id="panel"><div class="side-brand"><span class="brand">Caroline</span></div></aside>'
      + '<div id="main"><div id="main-stage"><div id="overlay" class="open hs-head"><div id="overlay-head">'
      + '<span id="overlay-title">GLaDOS</span><div class="head-actions"><div id="ov-recent" style="display:flex">R</div></div></div>'
      + '<div id="overlay-body"><main class="overlay-content hs-page"><div class="hs-wrap"><div class="hs-body">'
      + '<div class="hs-stream hs-col"><p class="hs-text md">折叠屏展开态正文</p></div></div></div>'
      + '<div class="hs-composer"><div class="hs-box hs-col"><div class="hs-inp">草稿</div></div></div>'
      + '</main></div></div></div></div></div></body></html>');
    d.close();
    await new Promise(r => setTimeout(r, 20));
    const cs = el => f.contentWindow.getComputedStyle(el);
    const panel = d.getElementById('panel'), main = d.getElementById('main'), recent = d.getElementById('ov-recent');
    const stream = d.querySelector('.hs-stream').getBoundingClientRect();
    const box = d.querySelector('.hs-box').getBoundingClientRect();
    const out = {{
      panelPos: cs(panel).position,
      panelRight: panel.getBoundingClientRect().right,
      mainWidth: Math.round(main.getBoundingClientRect().width),
      recentDisplay: cs(recent).display,
      bodyPadL: cs(d.querySelector('.hs-body')).paddingLeft,
      bodyPadR: cs(d.querySelector('.hs-body')).paddingRight,
      streamLeft: Math.round(stream.left),
      streamRight: Math.round(stream.right),
      boxLeft: Math.round(box.left),
      boxRight: Math.round(box.right),
    }};
    f.remove();
    return out;
  }};
  const touch = await probe(true);
  const desk = await probe(false);
  if (touch.panelPos !== 'fixed' || touch.panelRight > 0 || touch.mainWidth !== 872 || touch.recentDisplay !== 'none')
    throw Error('unfolded foldable did not enter drawer mode: ' + JSON.stringify(touch));
  if (touch.bodyPadL !== '22px' || touch.bodyPadR !== '20px' || touch.streamLeft !== 22 || touch.boxLeft !== 22 || touch.streamRight !== 852 || touch.boxRight !== 852)
    throw Error('unfolded foldable track misaligned: ' + JSON.stringify(touch));
  if (desk.panelPos !== 'relative' || desk.panelRight <= 200 || desk.recentDisplay === 'none')
    throw Error('desktop 872x672 unexpectedly entered mobile mode: ' + JSON.stringify(desk));
}}
''', 1000, 800)


@pytest.mark.desktop
@pytest.mark.parametrize('sit_disabled', [False, True])
@pytest.mark.parametrize('theme', ['dark', 'light'])
@pytest.mark.parametrize('viewport', [{'width':320, 'height':800}, {'width':390, 'height':844},
                                     {'width':900, 'height':390}])
def test_mobile_body_composer_and_preview_gutter(theme, viewport, sit_disabled):
    pw_module = pytest.importorskip('playwright.sync_api')
    with pw_module.sync_playwright() as pw:
        browser = pw.webkit.launch()
        try:
            page = browser.new_page(viewport=viewport, has_touch=True)
            page.set_content('<main class="overlay-content hs-page' + (' hs-sit-compact' if sit_disabled else '') + '" style="position:fixed;inset:0">'
                             '<div class="hs-toc"><div class="hs-tk"></div><div class="hs-tk on"></div></div>'
                             '<div class="hs-peek">合成预览</div>'
                             '<div class="hs-wrap"><div class="hs-body"><div class="hs-stream hs-col">'
                             '<p class="hs-text md">合成正文，不读取真实会话</p></div></div></div>'
                             '<div class="hs-composer"><div class="hs-context hs-col"><div class="hs-context-rail">合成任务</div></div>'
                             '<div class="hs-box hs-col"><div class="hs-inp" contenteditable="true">合成草稿</div>'
                             '<div class="hs-row"><button class="hs-send">↑</button></div></div></div></main>')
            page.add_style_tag(content=CSS)
            page.evaluate('(theme)=>document.documentElement.dataset.theme=theme', theme)
            for height in [viewport['height'], min(viewport['height'], 400)]:
                page.set_viewport_size({'width':viewport['width'], 'height':height})
                page.locator('.hs-inp').focus()
                metrics = page.evaluate('''() => {
                  const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();
                    return {left:r.left,right:r.right,width:r.width};};
                  return {body:rect('.hs-body'),stream:rect('.hs-stream'),box:rect('.hs-box'),
                    context:rect('.hs-context'),toc:rect('.hs-toc'),peek:rect('.hs-peek'),
                    normal:rect('.hs-tk'),active:rect('.hs-tk.on'),
                    bodyLeft:getComputedStyle(document.querySelector('.hs-body')).paddingLeft,
                    composerLeft:getComputedStyle(document.querySelector('.hs-composer')).paddingLeft,
                    bodyRight:getComputedStyle(document.querySelector('.hs-body')).paddingRight,
                    composerRight:getComputedStyle(document.querySelector('.hs-composer')).paddingRight,
                    composerBottom:getComputedStyle(document.querySelector('.hs-composer')).paddingBottom,
                    boxRadius:getComputedStyle(document.querySelector('.hs-box')).borderTopLeftRadius,
                    railTopRadius:getComputedStyle(document.querySelector('.hs-context-rail')).borderTopLeftRadius,
                    railBottomRadius:getComputedStyle(document.querySelector('.hs-context-rail')).borderBottomLeftRadius,
                    overflow:document.documentElement.scrollWidth>innerWidth};
                }''')
                assert metrics['bodyLeft'] == metrics['composerLeft'] == '22px'
                assert metrics['bodyRight'] == metrics['composerRight'] == '20px'
                # Coarse pointers reserve more space until the keyboard opens.
                assert metrics['composerBottom'] == '32px'
                gaps = page.evaluate("""() => {
                    const root = document.documentElement;
                    const gap = () => getComputedStyle(document.querySelector('.hs-composer')).paddingBottom;
                    root.classList.add('kb-open');
                    const keyboard = gap();
                    root.classList.remove('kb-open');
                    root.classList.add('os-windows');
                    const base = gap();
                    root.classList.remove('os-windows');
                    return [keyboard, base, gap()];
                }""")
                assert gaps == ['8px', '20px', '32px']
                assert metrics['boxRadius'] == metrics['railTopRadius'] == '26px'
                assert metrics['railBottomRadius'] == '0px'
                assert abs(metrics['normal']['width'] - 10 * 2 / 3) < .02
                assert metrics['active']['width'] == 12
                assert metrics['toc']['left'] == 2 and metrics['toc']['right'] == 20
                assert metrics['normal']['left'] == metrics['active']['left'] == 4
                assert metrics['peek']['left'] == 22
                assert metrics['stream']['left'] == metrics['box']['left'] == metrics['context']['left']
                assert metrics['stream']['right'] == metrics['box']['right'] == metrics['context']['right']
                assert metrics['toc']['right'] <= metrics['stream']['left']
                assert metrics['box']['right'] <= viewport['width'] - 20
                assert not metrics['overflow']
                assert page.locator('.hs-inp').inner_text() == '合成草稿'
        finally:
            browser.close()
