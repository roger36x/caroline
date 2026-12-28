"""Real settings, model chooser, loopback API and isolated filesystem. No upstream calls."""
import json
import os
from pathlib import Path
import socket
import secrets
import subprocess
import sys
import time
import tempfile
import urllib.request

import pytest

from provision.install_check import isolated_env, _stop

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def provider_server(tmp_path, request):
    env = isolated_env(ROOT, tmp_path)
    # macOS limits Unix socket paths to 104 bytes, including the terminator.
    short = tempfile.TemporaryDirectory(dir='/tmp', prefix='pm-') if os.name == 'posix' else None
    if getattr(request, 'param', None) == 'upgrade':
        home = Path(short.name if short else tmp_path) / 'home'
        home.mkdir(exist_ok=True)
        env['HOME'] = env['USERPROFILE'] = str(home)
        env['CAROLINE_DATA_HOME'] = env['XDG_DATA_HOME'] = str(home/'.local/share/caroline/data')
        config = home / '.config/caroline'
        config.mkdir(parents=True, mode=0o700)
        legacy = config/'env'
        legacy.write_text('OPENAI_API_KEY=sk-proj-' + secrets.token_hex(20) + '\n'
                          'ANTHROPIC_API_KEY=' + secrets.token_hex(20) + '\n'
                          'ANTHROPIC_BASE_URL=https://previous.example/api\n')
        legacy.chmod(0o600)
    elif short:
        env['CAROLINE_DATA_HOME'] = env['XDG_DATA_HOME'] = str(Path(short.name) / 'data')
    # These are existing-installation tests. Keep both the startup flag and
    # the data directory under the same per-test root, never directly in /tmp.
    data = Path(env['CAROLINE_DATA_HOME'])
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    (data.parent / '.setup-seen').write_text('1\n')
    if getattr(request, 'param', None) == 'enterprise':
        import pi_extensions
        if not pi_extensions.ENTERPRISE_PROVIDERS or sys.platform not in ('darwin', 'linux'):
            pytest.skip('requires an enterprise extension')
        provider = next(iter(pi_extensions.ENTERPRISE_PROVIDERS))
        cache = Path(env['CAROLINE_DATA_HOME']) / 'cache'
        cache.mkdir(parents=True, exist_ok=True)
        item = dict(id=provider + '/sample', name='Example model', provider=provider, model='sample',
                    input=['text'], contextWindow=128000, context_window=128000)
        # Every bundled provider reports its own state; only the first one is signed in here.
        states = {key: 'ready' if key == provider else 'missing' for key in pi_extensions.enterprise_providers()}
        (cache/'pi-model-catalog.json').write_text(json.dumps({
            'at':time.time(), 'value':{'models':[item], 'unknown':False, 'enterprise':states}}))
        # No external service or credentials. The test CLI handles only catalog requests.
        binary = tmp_path / 'pi'
        reply = json.dumps({'type':'response','command':'get_available_models','success':True,
                            'data':{'models':[{**item,'id':'sample'}]}})
        binary.write_text('#!/bin/sh\n[ "$CAROLINE_CATALOG_PROBE" = 1 ] || exit 1\n'
                          + ''.join(f'echo "CAROLINE_CATALOG:{key}:{state}" >&2\n' for key, state in states.items()) +
                          f"echo '{reply}'\n")
        binary.chmod(0o700)
        env['PATH'] = str(tmp_path) + os.pathsep + env['PATH']
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    proc = subprocess.Popen([sys.executable, str(ROOT/'caroline/lib/ui_server.py'), str(ROOT/'frontend'),
                             str(port), '0', env['CAROLINE_WORKSPACE']], env=env, cwd=env['CAROLINE_WORKSPACE'],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                errors = proc.stderr.read().decode(errors='replace').splitlines()
                pytest.fail('backend exited: ' + (errors[-1].split(':')[0][:60] if errors else 'no diagnostic'))
            try:
                with local.open(base+'/caroline-probe', timeout=1) as res:
                    assert json.load(res)['pid'] == proc.pid
                break
            except OSError:
                time.sleep(.1)
        else:
            pytest.fail('isolated backend not ready')
        yield base
    finally:
        _stop(proc)
        proc.stderr.close()
        if short:
            short.cleanup()


@pytest.mark.desktop
@pytest.mark.parametrize('provider,label,engines', [
    ('openai','OpenAI',('codex','pi','freehand')),
    ('anthropic','Anthropic',('claude','pi','freehand')),
])
def test_create_shared_connection_and_choose_in_webkit(provider_server, provider, label, engines):
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width':1200,'height':850})
            page.set_default_timeout(9000)
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(provider_server + '/') else r.abort())
            page.goto(provider_server, wait_until='domcontentloaded')
            page.wait_for_function('typeof openSettings === "function"')
            page.evaluate('openSettings()')
            page.wait_for_selector(f'[data-service-id="{provider}"]', state='attached')
            page.evaluate("_activateSettingsView('api-services')")
            page.locator(f'[data-service-id="{provider}"] button').first.click()
            form = page.locator('.sm-pm-form')
            catalog_requests = []
            def catalog(route):
                catalog_requests.append(route.request.method)
                route.fulfill(json={'ok':True, 'models':['fixture-v1']})
            page.route('**/model-services/discover', catalog)
            form.locator('input[type=password]').wait_for()
            assert form.locator('input:visible').count() == 1
            assert form.locator('input[type=text]:visible').count() == 0
            form.locator('input[type=password]').fill(secrets.token_hex(20))
            assert not catalog_requests
            if provider == 'openai':
                form.locator('.sm-pm-advanced summary').click()
                assert form.get_by_text(page.evaluate("_smText('claudeProtocol')"),exact=True).is_visible()
                assert not form.locator('input[value=claude]').count()
            for engine in engines:
                assert form.locator(f'input[value={engine}]').is_checked()
            form.locator('button[type=submit]').click()
            page.locator('.sm-provider-dialog').wait_for(state='detached')
            page.locator(f'[data-service-id="{provider}"] [data-state="managed"]').wait_for()
            assert catalog_requests == ['POST']
            if provider == 'anthropic':
                configure = page.locator('[data-service-id="anthropic"] button').first
                configure.click()
                card = page.locator('.sm-pm-item').first
                edit = card.get_by_text(page.evaluate("_smText('manageEngines')"), exact=True)
                access = card.locator('.sm-pm-access')
                for enable in (False, True):
                    edit.click()
                    assert not access.locator('input[value=codex]').count()
                    access.locator('input[value=claude]').set_checked(enable)
                    with page.expect_response(lambda r: r.url.endswith('/model-services/connections')
                                              and r.request.method == 'PATCH') as response:
                        access.locator('button[type=submit]').click()
                    assert response.value.ok
                    access.wait_for(state='hidden')
                    routes = page.evaluate("(async () => (await api('/workbench/model-services/catalog')).routes.map(r => r.engine))()")
                    assert set(routes) == (set(engines) if enable else {'pi','freehand'})
                assert catalog_requests == ['POST']
                page.locator('.sm-pm-foot button[type=button]').click()
                page.locator('.sm-provider-dialog').wait_for(state='detached')
            page.evaluate('_leaveSettings()')
            for engine in engines:
                sid = page.evaluate("""async engine => {
                  const session = await api('/session', {method:'POST',headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({engine,shepherd_mode:true})});
                  const el = document.createElement('div'); el.id = 'acceptance-chat';
                  el.style.cssText = 'position:absolute;inset:0;background:white;z-index:20';
                  document.body.appendChild(el);
                  const view = hsBuild(el,session.id,'Acceptance');
                  await view.configReady;
                  if (!view.shepherdMode || view.engine !== engine) throw Error('incorrect engine: '+engine);
                  return session.id;
                }""", engine)
                button = page.locator('#acceptance-chat .hs-model')
                button.click()
                menu = page.locator('.rp-ctx.rp-model')
                menu.get_by_text(label, exact=True).first.wait_for()
                menu.get_by_text('fixture-v1', exact=True).click()
                button.filter(has_text=label+' · fixture-v1').wait_for()
                assert 'fixture-v1' in button.inner_text()
                conf = page.evaluate("sid => api('/config?session='+sid)", sid)
                saved = conf['model_selections'][engine]
                assert [saved['alias'],saved['model'],conf['selection_revision']] == [label,'fixture-v1',1]
                button.click()
                back = page.evaluate("DeskI18n.t('connections.backToNative')")
                menu.get_by_text(back, exact=True).click()
                button.filter(has_text=label+' · fixture-v1').wait_for(state='hidden')
                conf = page.evaluate("sid => api('/config?session='+sid)", sid)
                assert not conf['model_selections'] and conf['selection_revision'] == 2
                page.locator('#acceptance-chat').evaluate('el => el.remove()')
        finally:
            browser.close()


@pytest.mark.desktop
@pytest.mark.parametrize('provider_server', ['upgrade'], indirect=True)
def test_upgrade_in_webkit(provider_server):
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width':1200, 'height':850})
            page.set_default_timeout(7000)
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(provider_server + '/') else r.abort())
            page.goto(provider_server, wait_until='domcontentloaded')
            page.wait_for_function('typeof openSettings === "function"')
            page.evaluate('openSettings()')
            page.wait_for_selector('[data-service-id="openai"]', state='attached')
            page.evaluate("_activateSettingsView('api-services')")
            page.locator('[data-import-note="needsModel"]').wait_for()
            page.locator('[data-import-note="review"]').wait_for()
            page.locator('[data-service-id="openai"] button').first.click()
            card = page.locator('.sm-pm-item')
            card.locator('form .sm-pm-tools button').nth(1).click()
            card.locator('form input[type=text]').fill('gpt-5.4')
            card.locator('button[type=submit]').click()
            card.locator('.sm-pm-badge[data-status=active]').wait_for()
            assert 'gpt-5.4' in card.inner_text()
            page.once('dialog', lambda d: d.accept())
            card.locator('.sm-pm-actions button').last.click()
            card.wait_for(state='detached')
            page.locator('.sm-pm-foot button[type=button]').click()
            page.locator('.sm-provider-dialog').wait_for(state='detached')
            page.locator('[data-service-id="custom"] button').first.click()
            form = page.locator('.sm-pm-form')
            proto = form.locator('.sm-pm-advanced select')
            cx = form.locator('input[value=codex]')
            cc = form.locator('input[value=claude]')
            assert cx.is_checked() and not cc.is_checked()
            cc.check()
            assert proto.input_value() == 'anthropic_messages' and not cx.is_checked()
            cx.check()
            assert proto.input_value() == 'responses' and not cc.is_checked()
            proto.select_option('google_generative_ai')
            assert not cx.is_checked() and not cc.is_checked()
            form.locator('select').first.select_option('claude')
            assert cc.is_checked() and not cx.is_checked()
            assert not form.locator('input[type=password]').is_visible()
            form.locator('input[type=url]').fill('https://previous.example/api')
            form.locator('input[type=text]').last.fill('fixture-model')
            page.once('dialog', lambda d: d.dismiss())
            form.locator('button[type=submit]').click()
            assert not card.count()
            page.once('dialog', lambda d: d.accept())
            form.locator('button[type=submit]').click()
            page.locator('.sm-provider-dialog').wait_for(state='detached')
            page.locator('[data-service-id="custom"] [data-state="managed"]').wait_for()
            page.locator('[data-service-id="custom"] button').first.click()
            card.locator('.sm-pm-badge[data-status=active]').wait_for()
            assert card.locator('strong').inner_text() == 'previous.example'
            catalog = page.evaluate("api('/workbench/model-services/catalog')")
            assert {x['engine'] for x in catalog['routes']} == {'claude','pi','freehand'}
            assert all(x['model']=='fixture-model' and not x['remote_allowed'] for x in catalog['routes'])
        finally:
            browser.close()


@pytest.mark.desktop
@pytest.mark.parametrize('provider_server', ['enterprise'], indirect=True)
def test_enterprise_settings_and_chat_menu_in_webkit(provider_server):
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width':1100,'height':800})
            page.set_default_timeout(8000)
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(provider_server + '/') else r.abort())
            refreshes = []
            page.on('request', lambda req: refreshes.append(req.method) if req.url.endswith('/enterprise/refresh') else None)
            page.goto(provider_server, wait_until='domcontentloaded')
            page.wait_for_function('typeof openSettings === "function"')
            page.evaluate('openSettings()')
            page.locator('#sm-nav [data-settings-view="enterprise-services"]').click()
            section = page.locator('.sm-enterprise')
            section.locator('[data-state=enterprise_cached]').wait_for()
            assert not refreshes and section.locator('input').count() == 0
            # The local extension exposes models, not an authorization receipt.
            page.evaluate("""async () => {
              const original = api;
              const section = document.querySelector('.sm-enterprise');
              try {
                api = async () => ({enterprise:[{provider:'local',name:'Local',auth:'Example',
                  engines:['pi','freehand'],status:'on_request',models:['First','Second']}]});
                await _smEnterprise(section);
              } finally { api = original; }
            }""")
            status = section.locator('[data-state=enterprise_on_request]')
            assert status.inner_text() == page.evaluate("_smText('enterprise_on_request')")
            assert section.locator('li').all_text_contents() == ['First','Second']
            page.evaluate("_smEnterprise(document.querySelector('.sm-enterprise'))")
            section.locator('[data-state=enterprise_cached]').wait_for()
            import pi_extensions
            assert section.locator('[data-enterprise-provider]').count() == len(pi_extensions.enterprise_providers())
            assert all(name in section.inner_text() for name in ('Pi','Freehand','Claude Code','Codex'))
            section.locator('summary').click()
            assert section.locator('li').all_text_contents() == ['Example model']
            section.get_by_text(page.evaluate("_smText('enterpriseRefresh')"), exact=True).click()
            section.locator('[data-state=enterprise_ready]').wait_for()
            assert refreshes == ['POST']
            page.evaluate('_leaveSettings()')
            for engine in ('claude','codex','pi'):
                sid = page.evaluate("""async engine => {
                  const session = await api('/session', {method:'POST',headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({engine,shepherd_mode:true})});
                  const el = document.createElement('div'); el.id='enterprise-chat';
                  el.style.cssText='position:absolute;inset:0;background:white;z-index:20'; document.body.appendChild(el);
                  await hsBuild(el, session.id, 'Chat').configReady;
                  return session.id;
                }""",engine)
                button = page.locator('#enterprise-chat .hs-model')
                button.click()
                menu = page.locator('.rp-ctx.rp-model')
                item = menu.get_by_text('Example model', exact=True)
                item.wait_for()
                import pi_extensions
                name = next(iter(pi_extensions.ENTERPRISE_PROVIDERS.values()))[0]
                header = menu.locator('.rp-model-group-toggle').filter(has_text=name)
                assert header.locator('.rp-title').inner_text() == name
                assert header.locator('.rp-value').count() == 0
                if engine != 'pi':
                    item.click()
                    button.filter(has_text=name + ' · Example model').wait_for()
                    conf = page.evaluate("sid => api('/config?session='+sid)",sid)
                    assert conf['model_selections'][engine]['billing']=='enterprise'
                    button.click()
                    menu.get_by_text(page.evaluate("_smText('backToNative')"),exact=True).click()
                    button.filter(has_text=name + ' · Example model').wait_for(state='hidden')
                    assert not page.evaluate("sid => api('/config?session='+sid)",sid)['model_selections']
                    page.locator('#enterprise-chat').evaluate('e=>e.remove()')
        finally:
            browser.close()


@pytest.mark.desktop
@pytest.mark.parametrize('provider_server', ['enterprise'], indirect=True)
def test_engine_menu_leaves_enterprise_connection_after_confirmation(provider_server):
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width':1100,'height':800})
            page.set_default_timeout(8000)
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(provider_server + '/') else r.abort())
            page.goto(provider_server, wait_until='domcontentloaded')
            page.wait_for_function('typeof hsBuild === "function"')
            sid = page.evaluate("""async () => {
              const session = await api('/session', {method:'POST',headers:{'Content-Type':'application/json'},
                body:JSON.stringify({engine:'claude',shepherd_mode:true})});
              const el = document.createElement('div'); el.id='enterprise-chat';
              el.style.cssText='position:absolute;inset:0;background:white;z-index:20'; document.body.appendChild(el);
              await hsBuild(el, session.id, 'Chat').configReady;
              return session.id;
            }""")
            button = page.locator('#enterprise-chat .hs-model')
            button.click()
            page.locator('.rp-ctx.rp-model').get_by_text('Example model', exact=True).click()
            button.filter(has_text='Example model').wait_for()
            # A new session has no history; make the server's consent request explicit once.
            asked = []
            def consent(route):
                body = route.request.post_data_json
                if body['model_source'] == 'native' and 'confirmation' not in body:
                    asked.append(body['engine'])
                    return route.fulfill(status=409, json={'state':'awaiting_consent', 'through_seq':3,
                        'expected_revision':body['expected_revision'], 'target':None, 'confirmation':'fixture',
                        'current':{'alias':'Plan', 'model':'Example model'}})
                body.pop('confirmation', None)
                route.continue_(post_data=body)
            page.route('**/selection', consent)
            config = lambda: page.evaluate("sid => api('/config?session='+sid)", sid)
            texts = []
            def choose(accept):
                page.once('dialog', lambda d: (texts.append(d.message), d.accept() if accept else d.dismiss()))
                button.click()
                page.locator('.rp-ctx.rp-model .rp-chevrow').first.click()
                page.locator('.rp-ctx').get_by_text('Pi Coding', exact=True).click()
            choose(False)
            page.wait_for_timeout(300)
            assert len(texts) == 1 and list(config()['model_selections']) == ['claude']
            choose(True)
            button.filter(has_text='Example model').wait_for(state='hidden')
            page.wait_for_function("async sid => (await api('/config?session='+sid)).engine === 'pi'", arg=sid)
            assert not config()['model_selections'] and asked == ['claude', 'claude']
            assert len(texts) == 2 and all('Pi Coding' in t and 'Plan' in t and '3' in t for t in texts)
        finally:
            browser.close()


@pytest.mark.desktop
def test_openrouter_model_selection_and_manual_fallback(provider_server):
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width':1050,'height':790})
            page.set_default_timeout(7000)
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(provider_server + '/') else r.abort())
            requests = []
            def catalog(route):
                body = route.request.post_data_json
                requests.append(sorted(body))
                if len(requests) == 2:
                    route.fulfill(json={'ok':False, 'status':401})
                else:
                    route.fulfill(json={'ok':True, 'models':['vendor/alpha','vendor/beta']})
            page.route('**/model-services/discover', catalog)
            page.goto(provider_server, wait_until='domcontentloaded')
            page.wait_for_function('typeof openSettings === "function"')
            page.evaluate('openSettings()')
            page.wait_for_selector('[data-service-id="openrouter"]', state='attached')
            page.evaluate("_activateSettingsView('api-services')")
            row = page.locator('[data-service-id="openrouter"]')
            assert not row.locator('..').locator('.sm-service-foot:not([data-import-note])').count()
            assert '0600' not in row.locator('..').inner_text()
            configure = row.locator('button').first
            configure.click()
            dialog = page.locator('.sm-provider-dialog')
            form = dialog.locator('.sm-pm-form')
            keys = form.locator('input[type=password]')
            keys.fill(secrets.token_hex(24))
            buttons = form.locator('.sm-pm-foot button')
            assert buttons.all_text_contents() == page.evaluate("[_smText('cancel'), _smText('save')]")
            assert buttons.first.get_attribute('type') == 'button'
            assert buttons.last.get_attribute('type') == 'submit'
            assert form.locator('.sm-pm-foot').evaluate('''foot => {
              const [cancel, save] = foot.children;
              const a = cancel.getBoundingClientRect(), b = save.getBoundingClientRect();
              return a.right < b.left && a.top === b.top && Math.abs(foot.getBoundingClientRect().right-b.right)<1
                && getComputedStyle(save).backgroundColor !== getComputedStyle(cancel).backgroundColor;
            }''')
            buttons.first.click()
            dialog.wait_for(state='detached')
            assert not requests
            assert not page.evaluate("(async()=> (await api('/workbench/model-services/connections?service_id=openrouter')).connections.length)()")
            configure.click()
            keys.fill(secrets.token_hex(24))
            assert not form.locator('input[value=codex]').is_checked()
            assert form.locator('input[value=pi]').is_checked()
            assert form.locator('input[value=freehand]').is_checked()
            assert not form.locator('.sm-pm-inline input').is_checked()
            assert form.locator('input:visible').count() == 1
            assert not page.locator('.sm-pm-head small').count()
            summary = form.locator('.sm-pm-advanced summary')
            arrow = summary.locator('.ui-arrow-icon')
            assert arrow.is_visible()
            assert arrow.get_attribute('aria-hidden') == 'true'
            assert arrow.evaluate("e => getComputedStyle(e).webkitMaskImage.includes('/icons/right-arrow.png')")
            assert summary.evaluate("e => getComputedStyle(e).listStyleType === 'none'")
            for width in (390, 1050):
                page.set_viewport_size({'width':width,'height':790})
                assert summary.evaluate('''e => {
                  const rect = e.getBoundingClientRect();
                  const [text, icon] = Array.from(e.children, child => child.getBoundingClientRect());
                  return icon.left > text.right && Math.abs(rect.right - icon.right) < 1;
                }''')
            summary.click()
            page.wait_for_function('''() => getComputedStyle(document.querySelector(
              '.sm-pm-advanced .ui-arrow-icon')).transform.startsWith('matrix(0, 1, -1, 0')''')
            proto = form.locator('.sm-pm-advanced select')
            cx = form.locator('input[value=codex]')
            assert cx.is_enabled() and proto.input_value() == 'chat_completions'
            assert form.get_by_text(page.evaluate("_smText('codexSwitch')"),exact=True).is_visible()
            cc = form.locator('input[value=claude]')
            assert cc.is_checked()
            cc.uncheck()
            assert proto.input_value() == 'chat_completions'
            cc.check()
            cx.check()
            assert proto.input_value() == 'responses' and 'Codex' in form.locator(':scope > .sm-pm-hint').inner_text()
            assert not form.get_by_text(page.evaluate("_smText('codexSwitch')"),exact=True).is_visible()
            cx.uncheck()
            proto.select_option('chat_completions')
            proto.select_option('responses')
            assert not cx.is_checked()
            cx.check()
            proto.select_option('chat_completions')
            assert not cx.is_checked() and cx.is_enabled()
            assert not requests
            form.locator('.sm-pm-tools button').first.click()
            form.locator('input[type=search]').fill('beta')
            assert form.locator('.sm-pm-results label').count()==1
            form.locator('.sm-pm-results input').uncheck()
            cx.check()
            assert proto.input_value() == 'responses'
            assert not form.locator('.sm-pm-results input').is_checked()
            submit = form.locator('button[type=submit]')
            submit.click()
            dialog.wait_for(state='detached')
            row.locator('[data-state="managed"]').wait_for()
            assert row.locator('.sm-service-status').inner_text() == page.evaluate("_smText('configured')")
            assert row.locator('.sm-service-copy small').inner_text() == 'API Key'
            assert 'Freehand' not in row.inner_text() and 'Pi' not in row.inner_text()
            configure.click()
            cards = page.locator('.sm-pm-item')
            cards.first.wait_for()
            assert cards.first.locator('strong').inner_text() == 'OpenRouter'
            assert 'Freehand' in cards.first.inner_text() and 'Pi' in cards.first.inner_text()
            data = page.evaluate("api('/workbench/model-services/connections?service_id=openrouter')")
            saved, = data['connections']
            assert saved['protocol']=='responses' and set(saved['engines'])=={'codex','claude','pi','freehand'}
            assert {r['protocol'] for r in saved['routes'] if r['engine']=='claude'} == {'anthropic_messages'}
            assert all(r['protocol']=='responses' for r in saved['routes'] if r['engine']!='claude')
            assert not saved['remote_allowed'] and saved['models']==['vendor/alpha']
            assert 'vendor/alpha' in cards.first.inner_text() and 'vendor/beta' not in cards.first.inner_text()
            assert len(requests)==1
            keys.fill(secrets.token_hex(24))
            submit.click()
            error = page.evaluate("_smText('catalogAuth')")
            form.get_by_text(error,exact=True).wait_for()
            assert cards.count()==1 and dialog.is_visible() and submit.is_enabled()
            assert keys.evaluate('el => el.value.length > 0')
            form.locator('.sm-pm-tools button').nth(1).click()
            form.locator('input[type=text]').fill('vendor/another')
            submit.click()
            dialog.wait_for(state='detached')
            row.get_by_text(page.evaluate("_smText('managedCount', {count:2})"), exact=True).wait_for()
            configure.click()
            cards.nth(1).wait_for()
            assert cards.locator('strong').all_text_contents()==['OpenRouter 1','OpenRouter 2']
            assert len(requests)==2
            cards.first.locator('.sm-pm-actions button').first.click()
            editor = cards.first.locator('.sm-pm-editor')
            editor.locator('.sm-pm-results label').last.wait_for()
            assert requests[-1]==['connection_id','expected_revision']
            assert editor.locator('.sm-pm-results input:checked').count()==1
            editor.locator('.sm-pm-results input').last.check()
            editor.locator('button[type=submit]').click()
            cards.first.locator('small').filter(has_text='vendor/beta').wait_for()
            page.once('dialog', lambda dialog: dialog.accept('Work'))
            cards.first.get_by_text(page.evaluate("_smText('rename')"), exact=True).click()
            cards.first.locator('strong').filter(has_text='Work').wait_for()
        finally:
            browser.close()


@pytest.mark.desktop
def test_key_save_rejection_and_unknown_result(provider_server):
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.webkit.launch()
        try:
            page = browser.new_page(viewport={'width':1000, 'height':780})
            page.set_default_timeout(7000)
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(provider_server + '/') else r.abort())
            page.route('**/model-services/discover', lambda r: r.fulfill(json={'ok':True, 'models':['fixture']}))
            writes = []
            def reject(route):
                writes.append(route.request.method)
                if len(writes)==1:
                    route.fulfill(status=400, json={'error':'Test rejection'})
                else:
                    route.abort()
            page.route('**/model-services/connections', reject)
            page.goto(provider_server, wait_until='domcontentloaded')
            page.wait_for_function('typeof openSettings === "function"')
            page.evaluate('openSettings()')
            page.wait_for_selector('[data-service-id="openai"]', state='attached')
            page.evaluate("_activateSettingsView('api-services')")
            page.locator('[data-service-id="openai"] button').first.click()
            dialog = page.locator('.sm-provider-dialog')
            key = dialog.locator('input[type=password]')
            key.fill(secrets.token_hex(20))
            save = dialog.locator('.sm-pm-submit')
            key.press('Enter')
            dialog.get_by_text('Test rejection',exact=True).wait_for()
            assert key.evaluate('el => el.value.length > 0') and save.is_enabled()
            save.click()
            dialog.get_by_text(page.evaluate("_smText('unknownOutcome')"),exact=True).wait_for()
            assert save.is_disabled() and dialog.is_visible()
            dialog.locator('.sm-pm-foot button[type=button]').click()
            dialog.wait_for(state='detached')
            assert writes==['POST','POST']
        finally:
            browser.close()
