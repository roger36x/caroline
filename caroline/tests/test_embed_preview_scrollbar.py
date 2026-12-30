"""内嵌网页预览的滚动条：网页在隔离源里自己画滑块，外层不再多出一根不动的滑块。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "caroline/lib"))
import assets  # noqa: E402


def test_only_embedded_html_gets_the_scrollbar(tmp_path, monkeypatch):
    page = tmp_path / "a.html"
    page.write_bytes("<h1>正文</h1>".encode("gbk"))
    note = tmp_path / "a.txt"
    note.write_text("正文", encoding="utf-8")
    monkeypatch.setattr(assets, "_wb_view_resolve", lambda rel, *_: (str(tmp_path / rel), rel))
    raw = page.read_bytes()
    assert assets._wb_view("a.html")[1] == raw
    assert assets._wb_view("a.html", download=True, embed=True)[1] == raw
    assert assets._wb_view("a.html", embed=True)[1] == raw + assets._EMBED_SCROLLBAR
    assert assets._EMBED_SCROLLBAR not in assets._wb_view("a.txt", embed=True)[1]
    assets._EMBED_SCROLLBAR.decode("ascii")   # 不受网页自身编码影响


def test_previews_request_it_and_leave_no_inline_gap():
    browser = (ROOT / "frontend/pages/file-browser.html").read_text(encoding="utf-8")
    assert "&embed=1\"></iframe>" in browser
    assert ".web { display: block;" in browser   # 行内 iframe 会让外层多出几像素可滚
    refs = (ROOT / "frontend/app-chat-refs.js").read_text(encoding="utf-8")
    assert 'url.search + "&embed=1" + url.hash' in refs
    for source in (browser, refs):
        assert "allow-same-origin" not in source


CHECK = r"""
<script>addEventListener('load',async()=>{
 const wait=ms=>new Promise(r=>setTimeout(r,ms)),e=document.scrollingElement,out={};
 await wait(100);
 const host=[...document.documentElement.children].find(x=>x.shadowRoot),bar=host&&host.shadowRoot.querySelector('i');
 out.drawn=!!bar;out.hidden=getComputedStyle(document.documentElement).scrollbarWidth==='none';
 if(bar){
  const at=()=>bar.getBoundingClientRect(),near=(a,b)=>Math.abs(a-b)<1.5;
  scrollTo(0,e.scrollHeight);await wait(150);out.end=near(at().bottom,innerHeight);out.shown=bar.classList.contains('on');
  scrollTo(0,0);await wait(150);out.start=near(at().top,0);
  out.size=[at().width,Math.round(innerWidth-at().right)];
  bar.setPointerCapture=()=>{};
  const go=(t,y)=>bar.dispatchEvent(new PointerEvent(t,{clientY:y,pointerId:1,bubbles:true,cancelable:true}));
  go('pointerdown',5);go('pointermove',5+(innerHeight-at().height)/2);await wait(100);
  out.drag=Math.abs(e.scrollTop/(e.scrollHeight-innerHeight)-.5)<.02;go('pointerup',5);
  await wait(1200);out.faded=!bar.classList.contains('on');
  document.querySelector('main').style.height='10px';scrollTo(0,0);dispatchEvent(new Event('scroll'));await wait(100);
  out.short=!bar.classList.contains('on');
 }
 parent.postMessage(out,'*');
})</script>"""


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("swiftc"), reason="Requires native WebKit")
def test_native_webkit_sandboxed_page_draws_moving_thumb(tmp_path):
    bar = assets._EMBED_SCROLLBAR.decode().replace('mode:"closed"', 'mode:"open"')
    body = "<!doctype html><style>body{margin:0}</style><main style='height:5000px'></main>"
    csp = "<meta http-equiv=Content-Security-Policy content=\"script-src 'nonce-t'\">"
    pages = [body + CHECK + bar,
             "<!doctype html>" + csp + body[15:] + CHECK.replace("<script>", "<script nonce=t>") + bar]
    outer = """<!doctype html><body><script>
const pages=PAGES,results=[];let frame;
function next(){if(!pages.length){webkit.messageHandlers.result.postMessage(results);return}
 frame=document.createElement('iframe');frame.setAttribute('sandbox','allow-scripts');
 frame.style.cssText='width:600px;height:300px;border:0;display:block';frame.srcdoc=pages.shift();document.body.append(frame)}
onmessage=e=>{if(e.source!==frame.contentWindow)return;results.push(e.data);frame.remove();next()};next();
</script>""".replace("PAGES", json.dumps(pages).replace("</", "<\\/"))
    html = tmp_path / "embed.html"
    html.write_text(outer, encoding="utf-8")
    binary = tmp_path / "webkit"
    subprocess.run(["swiftc", str(ROOT / "caroline/tests/fixtures/chat_latency_webkit.swift"), "-o", str(binary)],
                   check=True, capture_output=True, text=True, timeout=90)
    result = subprocess.run([str(binary), str(html)], capture_output=True, text=True, timeout=50)
    assert result.returncode == 0, result.stderr
    drawn, blocked = json.loads(result.stdout)
    assert drawn == {"drawn": True, "hidden": True, "end": True, "shown": True, "start": True,
                     "size": [8, 2], "drag": True, "faded": True, "short": True}
    assert blocked == {"drawn": False, "hidden": False}   # 被网页的 CSP 拦下时保留系统滚动条
