"""Caroline 通用 UI 回迁：隔离 WebKit，只用合成内容，不读取真实会话或调用模型。"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest
from frontend_i18n_js import BROWSER_SCRIPT

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / 'frontend/style.css').read_text()
pytestmark = pytest.mark.skipif(
    sys.platform != 'darwin' or not shutil.which('swiftc') or os.environ.get('DESK_WEBKIT_TESTS') != '1',
    reason='需显式启用原生 WebKit 验收')


def function(file, name):
    source = (ROOT / 'frontend' / file).read_text()
    return re.search(r'(?:async )?function ' + re.escape(name) + r'\(.*?\n}', source, re.S).group(0)


@pytest.fixture(scope='module')
def webkit(tmp_path_factory):
    folder = tmp_path_factory.mktemp('ui-backport-webkit')
    binary = folder / 'webkit'
    fixture = ROOT / 'caroline/tests/fixtures/terminal_chrome_webkit.swift'
    subprocess.run(['swiftc', str(fixture), '-o', str(binary)], capture_output=True,
                   text=True, check=True, timeout=120)

    def run(body, script, width=1200, height=900, theme='dark'):
        page = folder / 'fixture.html'
        script = BROWSER_SCRIPT + '\n' + function('app-chat-opts.js', 'hsOptLabel') + '\n' + script
        page.write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                        + '<style>' + CSS + '*,*::before,*::after{transition:none!important}</style><body>' + body + '<script>'
                        + "document.documentElement.dataset.theme=" + json.dumps(theme) + ';'
                        + script + '''
window.collectTerminalChrome=async()=>{
  try {await run(); window.webkit.messageHandlers.result.postMessage({ok:true});}
  catch(error){window.webkit.messageHandlers.result.postMessage({error:String(error),stack:error.stack});}
};
</script>''')
        result = subprocess.run([str(binary), str(page), str(width), str(height)],
                                capture_output=True, text=True, timeout=50)
        assert result.returncode == 0, result.stderr
        evidence = json.loads(result.stdout)
        assert evidence.get('ok'), evidence
    return run
