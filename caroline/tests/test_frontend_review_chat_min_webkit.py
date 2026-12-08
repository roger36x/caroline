"""变更审阅复用应用侧栏的正文宽度保护；只使用合成会话。"""
import os
import shutil
import sys

import pytest
from frontend_context_webkit import function, webkit  # noqa: F401

pytestmark = pytest.mark.skipif(
    sys.platform != 'darwin' or not shutil.which('swiftc') or os.environ.get('DESK_WEBKIT_TESTS') != '1',
    reason='需显式启用原生 WebKit 验证')
pytestmark = [pytestmark, pytest.mark.desktop]


@pytest.mark.parametrize('theme', ['dark', 'light'])
@pytest.mark.parametrize('viewport', [1280, 390])
def test_review_saved_width_drag_resize_and_reopen(webkit, theme, viewport):
    production = '\n'.join(function('app-chat-panels.js', name)
                           for name in ('hsRvWire', 'hsRvOpen', 'hsRvClose'))
    body = '''<div id="host" style="width:100%;height:844px">
<div class="overlay-content hs-page hs-sit-open" style="width:100%;height:100%">
<div class="hs-wrap"><div class="hs-body"><div class="hs-col hs-stream">
<div class="hs-text md">合成正文</div></div></div></div>
<div class="hs-composer"><div class="hs-col"><div class="hs-box">合成输入框</div></div></div>
<div class="hs-rv-dv" hidden></div><aside class="hs-rv" hidden>
<div class="hs-rv-h"><button class="hs-rv-back">返回会话</button>
<span class="hs-rv-t"></span><span class="hs-rv-s"></span><button class="hs-rv-undo"></button>
<button class="hs-rv-ide"></button><span class="hs-rv-sp"></span><button class="hs-rv-x">×</button></div>
<div class="hs-rv-files"><input class="hs-rv-filter"></div><div class="hs-rv-body"></div>
</aside></div></div>'''
    script = r'''
const HS_RV_MINW=340,HS_RV_MAXW=900,HS_RV_DEFW=520;
const saved=new Map([['cd_rv_w','900']]);
const localStorage={getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,String(v))};
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const near=(a,b)=>Math.abs(a-b)<1;
function hsRvCollect(){return [{path:'/synthetic/example.md',add:12,del:2}];}
function hsRvPaintFiles(){} function hsRvPaintBody(){} function hsRvMark(){}
''' + production + r'''
async function frame(){await new Promise(requestAnimationFrame);}
async function run(){
 const host=document.querySelector('#host'),page=host.firstElementChild;
 const v={el:page},pane=page.querySelector('.hs-rv'),dv=page.querySelector('.hs-rv-dv');
 const wrap=page.querySelector('.hs-wrap'),composer=page.querySelector('.hs-composer');
 page.querySelector('.hs-text').textContent='long/path/segment/'.repeat(100);
 hsRvWire(v);hsRvOpen(v,{_rvOpts:{session:true,title:'会话变更'}});
 assert(!pane.hidden&&page.classList.contains('rv-on'),'session changes opens');
 if(innerWidth<=820){
  assert(near(pane.getBoundingClientRect().width,innerWidth),'phone remains full width');
  assert(getComputedStyle(page).paddingRight==='0px','phone has no reservation');
  assert(getComputedStyle(dv).display==='none','phone has no divider');
  page.querySelector('.hs-rv-back').click();
  assert(pane.hidden&&!page.classList.contains('rv-on'),'phone return closes');
  return;
 }
 function check(total){
  const expected=Math.max(Math.min(320,total/2),total-640);
  const p=pane.getBoundingClientRect(),r=wrap.getBoundingClientRect(),c=composer.getBoundingClientRect();
  assert(r.width>=total-expected-1,'chat width protected '+total+' got '+r.width);
  assert(near(r.right,p.left)&&near(c.right,p.left),'prose/composer meet sidebar '+total);
  assert(near(dv.getBoundingClientRect().right,p.left),'divider meets sidebar '+total);
  assert(page.querySelector('.hs-body').scrollWidth<=page.querySelector('.hs-body').clientWidth+1,'long path contained');
 }
 for(const total of [1200,960,900,640,600,1200]){
  host.style.width=total+'px';await frame();check(total);
  assert(page.style.getPropertyValue('--rv-w')==='900px','resize preserves preference');
 }
 host.style.width='960px';await frame();
 const start=dv.getBoundingClientRect().left;
 dv.onmousedown({preventDefault(){},clientX:start});
 document.dispatchEvent(new MouseEvent('mousemove',{clientX:start-1}));
 assert(near(parseFloat(page.style.getPropertyValue('--rv-w')),320),'drag starts from visible width, not stale preference');
 document.dispatchEvent(new MouseEvent('mousemove',{clientX:-5000}));check(960);
 document.dispatchEvent(new MouseEvent('mouseup'));
 assert(saved.get('cd_rv_w')==='320','drag stores bounded width');
 hsRvClose(v);hsRvWire(v);hsRvOpen(v,{});
 assert(page.style.getPropertyValue('--rv-w')==='320px','narrow saved width survives reopen');check(960);
 page.querySelector('.hs-rv-x').click();
 assert(pane.hidden&&!page.classList.contains('rv-on'),'desktop close restores chat');
 assert(getComputedStyle(page).paddingRight==='0px','close releases review reservation');
 assert(page.classList.contains('hs-sit-open'),'existing information sidebar preference retained');
 page.classList.remove('hs-sit-open');
 assert(near(wrap.getBoundingClientRect().width,960),'no sidebars restores whole page');
}
'''
    webkit(body, script, viewport, 844, theme)
