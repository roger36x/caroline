"""手机经远程中继时，半截的样式表可能带着正确长度和一年缓存到达；页面须自己恢复。隔离后端，只用合成数据。"""
import http.client
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from test_model_services_webkit import provider_server  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


def test_complete_marker_is_the_last_rule():
    css = (ROOT / 'frontend/style.css').read_text(encoding='utf-8')
    assert css.count('--css-complete') == 1
    assert re.search(r':root \{ --css-complete: 1; \}\s*$', css), '新样式要加在完整标记之前'
    html = (ROOT / 'frontend/index.html').read_text(encoding='utf-8')
    # 自检排在全部样式表之后、任何外部脚本之前。
    assert html.rindex('<link rel="stylesheet"') < html.index('--css-complete') < html.index('<script src=')


@pytest.fixture
def cutting_proxy(provider_server):  # noqa: F811
    """像旧中继一样转发：cut 里的文件只给前一段，长度却写成一致的。"""
    host, port = provider_server.removeprefix('http://').split(':')
    state = {'cut': {}, 'hits': []}

    class Proxy(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_):
            pass

        def forward(self):
            path = self.path.split('?')[0]
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            upstream = http.client.HTTPConnection(host, int(port), timeout=30)
            try:
                upstream.request(self.command, self.path, body, {
                    **{k: v for k, v in self.headers.items() if k.lower() not in ('host', 'origin', 'connection')},
                    'Host': f'{host}:{port}', 'Origin': provider_server})
                res = upstream.getresponse()
                stream = 'event-stream' in (res.getheader('Content-Type') or '')
                data = b'' if stream else res.read()
                if path.endswith(('.css', '.js')):
                    state['hits'].append(path)
                if state['cut'].get(path, 0) > 0 and res.status == 200:
                    state['cut'][path] -= 1
                    assert res.getheader('Content-Encoding') == 'gzip' and 'immutable' in res.getheader('Cache-Control')
                    data = data[:len(data) * 55 // 100]
                self.send_response(res.status)
                for k, v in res.getheaders():
                    if k.lower() not in ('content-length', 'connection', 'transfer-encoding', 'date', 'server'):
                        self.send_header(k, v)
                self.send_header('Connection', 'close')
                if not stream:
                    self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                while stream and (chunk := res.read1(4096)):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException):
                pass
            finally:
                self.close_connection = True
                upstream.close()

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = forward

    server = ThreadingHTTPServer(('127.0.0.1', 0), Proxy)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', state
    finally:
        server.shutdown()
        server.server_close()


WHOLE = "getComputedStyle(document.documentElement).getPropertyValue('--css-complete').trim() === '1'"


@pytest.fixture
def context(tmp_path):
    pw = pytest.importorskip('playwright.sync_api')
    if sys.platform != 'darwin':
        pytest.skip('需要 macOS WebKit')
    with pw.sync_playwright() as runtime:
        # 持久目录才有真实的磁盘缓存。
        ctx = runtime.webkit.launch_persistent_context(str(tmp_path / 'profile'), headless=True,
                                                       viewport={'width': 390, 'height': 800})
        try:
            yield ctx
        finally:
            ctx.close()


@pytest.mark.desktop
def test_truncated_style_is_replaced_and_the_cache_repaired(cutting_proxy, context):
    url, state = cutting_proxy
    state['cut']['/style.css'] = 2          # 首次加载和第一次重取都断
    page = context.new_page()
    logs = []
    page.on('console', lambda m: logs.append(m.text))
    page.goto(url, wait_until='domcontentloaded')
    page.wait_for_function(WHOLE, timeout=20000)
    assert state['hits'].count('/style.css') == 3
    assert any('不完整' in line for line in logs) and any('已恢复' in line for line in logs)
    # 原位替换：后面的样式表仍排在它之后。
    first = page.evaluate("[...document.head.querySelectorAll('style, link[rel=stylesheet]')].map(n => n.tagName + (n.getAttribute('href') || ''))")
    assert first[0] == 'STYLE' and first[1].startswith('LINK/window-chrome.css')
    page.reload(wait_until='domcontentloaded')
    page.wait_for_function(WHOLE, timeout=20000)
    page.close()
    again = context.new_page()
    again.goto(url, wait_until='domcontentloaded')
    assert again.evaluate(WHOLE) and not again.evaluate("!!document.querySelector('head > style')")


@pytest.mark.desktop
def test_healthy_page_downloads_each_asset_once(cutting_proxy, context):
    url, state = cutting_proxy
    page = context.new_page()
    page.goto(url, wait_until='load')
    assert page.evaluate(WHOLE) and state['hits'].count('/style.css') == 1
