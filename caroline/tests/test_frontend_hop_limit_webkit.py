"""Settings › Assistants against a real isolated backend, and the held-notice row; synthetic data only."""
import json
import os
import urllib.request

import pytest
from test_model_services_webkit import provider_server  # noqa: F401
from frontend_context_webkit import CSS, function
from frontend_i18n_js import BROWSER_SCRIPT

pytestmark = pytest.mark.desktop
SHOTS = os.environ.get('CAROLINE_SHOTS')


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f'{SHOTS}/{name}.png')


def test_limit_is_located_saved_and_kept(provider_server):  # noqa: F811
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width': 1100, 'height': 760})
            page.set_default_timeout(15000)
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(provider_server + '/') else r.abort())

            def load():
                page.goto(provider_server, wait_until='domcontentloaded')
                page.wait_for_function('typeof openHopLimitSettings === "function"')
                # Read at once: a freshly loaded welcome page focuses its own input a moment later.
                return page.evaluate('openHopLimitSettings().then(() => document.activeElement.id)')
            assert load() == 'sm-hop-limit'
            assert page.locator('.sm-view-head h1').inner_text() == page.evaluate("DeskI18n.t('settings.assistants')")
            select, hint = page.locator('#sm-hop-limit'), page.locator('#sm-hop-hint')
            assert select.input_value() == '30'
            page.locator('.sm-archived-section').wait_for()
            shot(page, 'settings-wide')
            before = hint.inner_text()
            select.select_option('0')
            page.wait_for_function("!document.querySelector('#sm-hop-limit').disabled")
            assert '200' in hint.inner_text() != before
            local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with local.open(provider_server + '/workbench/settings', timeout=20) as res:
                assert json.load(res)['collaboration'] == {'hourly_hops': 0}
            load()
            assert select.input_value() == '0'
            page.route('**/workbench/settings', lambda r: r.fulfill(status=500, json={'error': 'x'})
                       if r.request.method == 'PUT' else r.continue_())
            select.select_option('10')
            page.locator('.sm-collab-row [role=status]').wait_for()
            assert select.input_value() == '0'      # a failed save never looks saved
            page.set_viewport_size({'width': 390, 'height': 760})
            assert page.evaluate("""[...document.querySelectorAll('.sm-collab-section, .sm-collab-row, .sm-archived-section')]
                .every(e => e.scrollWidth <= e.clientWidth + 1)""")
            shot(page, 'settings-phone')
        finally:
            browser.close()


@pytest.mark.parametrize('width,theme', [(900, 'dark'), (390, 'light')])
def test_held_notice_row_fits(width, theme):
    pw = pytest.importorskip('playwright.sync_api')
    body = '''<div class="overlay-content hs-page" style="position:absolute;inset:0;display:block"><div class="hs-box"
      style="position:absolute;left:20px;right:20px;bottom:20px"><div class="hs-queue"></div><div class="hs-inp"></div></div></div>'''
    names = ('hsNoticeRows', 'hsQPaint')
    script = BROWSER_SCRIPT + '\n'.join(function('app-chat-composer.js', n) for n in names) + '''
      const hsNoticeAction=()=>{}, opened=[], openHopLimitSettings=()=>opened.push(1);
      hsQPaint({el:document.querySelector('.hs-page'),queue:[],notices:[{id:'a',source:'adp_x',state:'confirm',
        head:'desktop · 测试助理:',held:{reason:'hour',count:30},preview:'第 1 批接口已改完，请跑一遍回归，把失败的用例发回来。第 2 批明天开始。'}]});'''
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width': width, 'height': 700})
            page.set_content(f'<!doctype html><html data-theme="{theme}"><meta charset="utf-8"><style>{CSS}</style><body>{body}<script>{script}</script>')
            text = page.locator('.hs-q-t').bounding_box()
            actions = page.locator('.hs-q-action')
            assert actions.all_text_contents() == ['确认投递', '调整上限']
            shot(page, f'notice-{width}')
            box = actions.first.bounding_box()
            assert (box['y'] >= text['y'] + text['height']) == (width < 560)
            assert text['width'] > 200
            area = page.locator('.hs-notices').bounding_box()     # scrolls when too tall; one row must fit
            assert box['y'] + box['height'] <= area['y'] + area['height'] + 1
            actions.nth(1).click()
            assert page.evaluate('opened.length') == 1
        finally:
            browser.close()
