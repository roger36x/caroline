"""输入提示箭头首行对齐：只用合成提示与生产 CSS/图标。"""
import json
from pathlib import Path
import re
import sys

import pytest
from frontend_context_webkit import webkit as native_webkit

ROOT = Path(__file__).resolve().parents[2]


def test_env_arrow_inherits_text_metrics():
    css = (ROOT / 'frontend/style.css').read_text(encoding='utf-8')
    rule = re.search(r'\.hs-page \.hs-env-chev \{([^}]+)\}', css).group(1)
    assert 'font: inherit;' in rule
    assert 'height: 1lh;' in rule
    assert 'align-self: flex-start;' in rule


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != 'darwin', reason='原生 WebKit 仅限 macOS')
@pytest.mark.parametrize('theme', ['dark', 'light'])
@pytest.mark.parametrize('width', [390, 1200])
@pytest.mark.parametrize('font_size', [13, 15.5])
def test_native_env_arrow_centered_on_first_line(native_webkit, theme, width, font_size):
    tools = (ROOT / 'frontend/app-chat-tools.js').read_text(encoding='utf-8')
    icon = json.loads(re.search(r'  chev: (".*"),', tools).group(1))
    body = '<section class="hs-page"><div class="hs-composer">' \
           '<div class="hs-env on warning has-detail" style="width:100%;max-width:100%;margin:0;font-size:' \
           + str(font_size) + 'px"><div class="hs-env-bar">' \
           '<span class="hs-env-t">部分运行信息暂不可用</span>' \
           '<button type="button" class="hs-env-chev">' + icon + '</button>' \
           '<button type="button" class="hs-env-x"><svg viewBox="0 0 16 16"><path d="m4.5 4.5 7 7m0-7-7 7"/></svg></button>' \
           '</div></div></div></section>'
    script = r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
async function run(){
 const env=document.querySelector('.hs-env'),text=env.querySelector('.hs-env-t');
 const arrow=env.querySelector('.hs-env-chev'),close=env.querySelector('.hs-env-x');
 const check=()=>{
  const ts=getComputedStyle(text),as=getComputedStyle(arrow);
  const t=text.getBoundingClientRect(),a=arrow.getBoundingClientRect(),x=close.getBoundingClientRect();
  const line=parseFloat(ts.lineHeight),center=t.top+line/2;
  assert(ts.fontSize===as.fontSize,'arrow inherits font size');
  assert(ts.lineHeight===as.lineHeight,'arrow inherits line height');
  assert(Math.abs(a.height-line)<.1,'arrow box uses text line height');
  assert(Math.abs(a.top+a.height/2-center)<.6,'arrow centered on first line');
  assert(Math.abs(x.top+x.height/2-center)<.6,'dismiss stays centered');
 };
 await frame();check();
 env.classList.add('open');text.textContent='部分运行信息暂不可用。'+('这是一段用于多行首行对齐验收的说明。'.repeat(20));
 await frame();check();
 assert(text.getBoundingClientRect().height>parseFloat(getComputedStyle(text).lineHeight)*2,'multiline fixture');
 const matrix=getComputedStyle(arrow.querySelector('svg')).transform;
 assert(matrix.startsWith('matrix(0, 1, -1, 0,'),'expanded arrow rotates');
 env.classList.remove('open');text.textContent='部分运行信息暂不可用';await frame();check();
}
'''
    native_webkit(body, script, width, 900, theme)


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != 'darwin', reason='原生 WebKit 仅限 macOS')
@pytest.mark.parametrize('width', [390, 1200])
def test_native_env_aligns_with_composer_straight_edge(native_webkit, width):
    body = '<section class="overlay-content hs-page"><div class="hs-composer">' \
           '<div class="hs-env hs-col on warning has-detail"><div class="hs-env-bar">' \
           '<span class="hs-env-t">部分运行信息暂不可用</span>' \
           '<button type="button" class="hs-env-x"><svg viewBox="0 0 16 16"><path d="m4.5 4.5 7 7m0-7-7 7"/></svg></button>' \
           '</div></div>' \
           '<div class="hs-box hs-col"><div class="hs-inp"></div></div>' \
           '</div></section>'
    script = r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
async function run(){
 await frame();
 const env=document.querySelector('.hs-env'),text=env.querySelector('.hs-env-t');
 const close=env.querySelector('.hs-env-x'),box=document.querySelector('.hs-box');
 const radius=parseFloat(getComputedStyle(box).borderTopLeftRadius);
 const b=box.getBoundingClientRect(),t=text.getBoundingClientRect(),x=close.getBoundingClientRect();
 assert(Math.abs(t.left-(b.left+radius))<.5,`text left ${t.left} != ${b.left+radius}`);
 assert(Math.abs(x.right-(b.right-radius))<.5,`close right ${x.right} != ${b.right-radius}`);
 env.classList.add('blocking');
 await frame();
 const eb=env.getBoundingClientRect();
 assert(Math.abs(eb.left-(b.left+radius))<.5,'blocking box left aligns with straight edge');
 assert(Math.abs(eb.right-(b.right-radius))<.5,'blocking box right aligns with straight edge');
 assert(getComputedStyle(env).paddingLeft==='9px','blocking notice retains inner padding');
}
'''
    native_webkit(body, script, width, 900, 'dark')
