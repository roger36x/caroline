"""Compare responsive app actions to the real main header in isolated WebKit."""
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != 'darwin', reason='native WebKit')
def test_side_toolbar_tracks_page_and_available_space(tmp_path):
    front = ROOT / 'frontend'
    index = (front / 'index.html').read_text()
    pages = (front / 'app-pages.js').read_text()
    funcs = '\n'.join(re.search(r'^function ' + name + r'\(.*?^}', pages, re.M | re.S)[0]
                      for name in ('renderSideFullActions', '_syncAppSideLayout', 'appPageInSide'))
    script = '''
const $=s=>document.querySelector(s), main=$('#main'), side=$('#app-side-2');
const p={browser:true}, sideAppPage={}, sideAppPage2=p, calls=[];
let manuallyDockedApp=null, narrow=true, url='https://example.org/';
const _appSideNarrow=()=>narrow, isMobileView=()=>false, browserExternalUrl=()=>url;
const hideAppSide=x=>calls.push(x===p?'min':'wrong'), closePage=x=>calls.push(x===p?'close':'wrong'),openExternal=u=>calls.push(u);
main.classList.add('app-side-full'); side.hidden=false;
renderSideFullActions(side,p);
const btn=a=>side.querySelector('[data-action="'+a+'"]');
const visible=()=>Array.from(side.querySelectorAll('.app-side-full-actions button')).filter(b=>b.getClientRects().length).map(b=>b.dataset.action);
const full=visible();url+='changed';btn('external').click();btn('min').click();btn('close').click();btn('toside').click();
const docked=visible();narrow=false;_syncAppSideLayout();narrow=true;_syncAppSideLayout();const back=visible();
renderSideFullActions(side,{browser:false});const other=visible();
window.webkit.messageHandlers.result.postMessage({full,calls,docked,back,other});'''
    html = re.sub(r'<script\b[^>]*>.*?</script>', '', index, flags=re.S)
    css = (front / 'style.css').read_text()
    page = tmp_path / 'toolbar.html'
    page.write_text(html.replace('</head>', '<style>'+css+'</style></head>').replace('</body>', '<script>'+funcs+script+'</script></body>'))
    binary = tmp_path / 'fixture'
    subprocess.run(['swiftc', str(ROOT / 'caroline/tests/fixtures/chat_latency_webkit.swift'), '-o', str(binary)], check=True)
    result = json.loads(subprocess.check_output([str(binary), str(page)], timeout=55))
    actions = ['external', 'toside', 'min', 'close']
    assert result == dict(full=actions, back=actions, docked=[], other=actions[1:], calls=['https://example.org/changed', 'min', 'close'])
