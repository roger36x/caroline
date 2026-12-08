"""Actual element bounds for review, Lark and application right-side panels."""
import pytest
from frontend_context_webkit import function, webkit, pytestmark as native_webkit  # noqa: F401

pytestmark = [pytest.mark.desktop, native_webkit]


@pytest.mark.parametrize('width', [390, 1440])
def test_right_panels_use_actual_available_space(webkit, width):
    script = '\n'.join([
        *[function('app-chat-situation.js', name) for name in ('hsSituationCompact', 'hsSituationTouchFallback')],
        *[function('app-pages.js', name) for name in ('_appSideNarrow', '_syncAppSideLayout', 'appPageVisible')],
        r'''
const $=s=>document.querySelector(s);
const DESK_SIDE_SPLIT_MIN=960, HS_SIT_COMPACT_MQ='(max-width:820px)';
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const page=$('.hs-page'), main=$('#main');
const pActive={el:page}; let overlayOpen=true;
const first={el:$('#app-side')}, second={el:$('#app-side-2')}; let sideAppPage=null;
const _appSideSlot=p=>p===first?1:p===second?2:0;
const _appSideParts=slot=>({side:slot===1?first.el:second.el});
function fill(pane, host) {
  const a=pane.getBoundingClientRect(), b=host.getBoundingClientRect();
  for (const edge of ['top','right','bottom','left']) assert(Math.abs(a[edge]-b[edge])<1, pane.className+' does not fill '+edge);
}
async function run(){
  // Real window width can be ample while its chat container is narrower.
  main.style.width=innerWidth>960?'900px':'100%';
  page.classList.toggle('hs-sit-compact',hsSituationCompact(page));
  for (const [token, prefix] of [['rv-on','rv'],['lr-on','lr']]) {
    const pane=$('.hs-'+prefix), grip=$('.hs-'+prefix+'-dv'), back=$('.hs-'+prefix+'-back');
    function close(){page.classList.remove(token); pane.hidden=grip.hidden=true;}
    back.onclick=close;
    page.classList.add(token); pane.hidden=grip.hidden=false;
    fill(pane,page);
    assert(getComputedStyle(grip).display==='none','resize hidden');
    assert(back.getBoundingClientRect().width>0,'back visible');
    assert(getComputedStyle($('.hs-composer')).visibility==='hidden','covered composer hidden');
    if (innerWidth>960) {
      main.style.width='1200px'; page.classList.toggle('hs-sit-compact',hsSituationCompact(page));
      const b=pane.getBoundingClientRect(), a=page.getBoundingClientRect();
      assert(b.width>=320&&b.width<=a.width-639&&Math.abs(b.right-a.right)<1,'docked panel preserves chat width');
      assert(getComputedStyle(grip).display!=='none','wide resize visible');
      main.style.width='900px'; page.classList.toggle('hs-sit-compact',hsSituationCompact(page));
      fill(pane,page);
    }
    back.click();
    assert(getComputedStyle(pane).display==='none'&&getComputedStyle($('.hs-composer')).visibility==='visible','returned to chat');
  }
  sideAppPage=first; first.el.hidden=false;
  document.body.classList.add('app-side-open'); _syncAppSideLayout();
  fill(first.el,main);
  assert(!appPageVisible(pActive)&&appPageVisible(first),'only the first application is visible');
  second.el.hidden=false; document.body.classList.add('app-side-double');
  fill(second.el,main);
  assert(!appPageVisible(first)&&appPageVisible(second),'latest sidebar receives the whole area');
  if(innerWidth>960){
    main.style.width='1200px'; _syncAppSideLayout();
    assert(first.el.getBoundingClientRect().width===600&&appPageVisible(first)&&appPageVisible(second),'both apps fit again on wide layout');
    main.style.width='900px'; _syncAppSideLayout();
  }
  second.el.hidden=true; document.body.classList.remove('app-side-double');
  fill(first.el,main);
  assert(appPageVisible(first),'closing latest reveals the previous application');
  first.el.hidden=true; sideAppPage=null;
  document.body.classList.remove('app-side-open');
  assert(appPageVisible(pActive)&&getComputedStyle($('#main-stage')).visibility==='visible','closing apps returns to chat');
}
'''])
    webkit('''<div id="main" style="height:650px">
      <div id="main-stage"><div id="overlay" class="open"><div id="overlay-body">
        <div class="hs-page overlay-content"><div class="hs-wrap"></div><div class="hs-composer"></div>
          <div class="hs-rv-dv" hidden></div><div class="hs-rv" hidden>
            <div class="hs-rv-h"><button class="hs-rv-back">返回会话</button></div></div>
          <div class="hs-lr-dv" hidden></div><aside class="hs-lr" hidden>
            <div class="hs-lr-h"><button class="hs-lr-back">返回会话</button></div></aside>
        </div></div></div></div>
      <aside id="app-side" hidden><div id="app-side-resizer"></div></aside>
      <aside id="app-side-2" hidden></aside>
    </div>''', script, width, 800)


@pytest.mark.parametrize('window_width, chat_width, touch, left, right', [
    (900, 688, False, 84, 84), (800, 588, False, 22, 22),
    (800, 800, True, 22, 20), (1200, 688, True, 84, 18),
    (1200, 960, False, 100, 100),
])
def test_chat_gutters_independent_of_right_panel(webkit, window_width, chat_width, touch, left, right):
    script = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationTouchFallback', 'hsSituationCompact', 'hsSituationCornerState'))
    script += f'\nconst touch={str(touch).lower()}, left={left}, right={right};\n' + r'''
const DESK_SIDE_SPLIT_MIN=960, HS_SIT_COMPACT_MQ='(hover: none) and (pointer: coarse), (max-width: 820px)';
const el=document.querySelector('.hs-page'), v={el};
function hsSituationCurrentView(){return v;}
function hsSituationSync(){}
function run(){
  Object.defineProperty(navigator,'maxTouchPoints',{value:touch?5:0});
  Object.defineProperty(screen,'width',{value:touch?400:1200});
  hsSituationCornerState();
  if(el.classList.contains('hs-touch-gutters')!==touch) throw Error('wrong touch gutter state');
  if(el.classList.contains('hs-sit-compact')!==(el.clientWidth<960||touch)) throw Error('wrong right panel mode');
  const host=el.getBoundingClientRect();
  for(const selector of ['.hs-stream','.hs-box']){
    const r=el.querySelector(selector).getBoundingClientRect();
    const edges=[r.left-host.left,host.right-r.right];
    if(Math.abs(edges[0]-left)>.25||Math.abs(edges[1]-right)>.25) throw Error(selector+': '+edges);
  }
}
'''
    webkit(f'<main class="hs-page overlay-content" style="width:{chat_width}px;height:700px">'
           '<div class="hs-wrap"><div class="hs-body"><div class="hs-stream hs-col">合成正文</div></div></div>'
           '<div class="hs-composer"><div class="hs-box hs-col">合成输入框</div></div><aside class="hs-sit"></aside></main>',
           script, window_width, 800)


@pytest.mark.parametrize('width, chat_width, regular, expanded', [
    (900, 664, 44, 84), (1160, 924, 44, 84), (800, 564, 22, 22),
])
def test_chat_and_composer_follow_desktop_window_mode(webkit, width, chat_width, regular, expanded):
    script = function('app-pages.js', 'syncChatWindowSpacing') + f'\nconst regular={regular}, expanded={expanded};\n' + r'''
function run(){
  const host=document.querySelector('.hs-page');
  const frame=host.getBoundingClientRect();
  const root=document.documentElement;
  const expect=(regularWindow, margin)=>{
    syncChatWindowSpacing();
    if(root.classList.contains('hs-regular-window')!==regularWindow) throw Error('wrong window mode');
    for(const selector of ['.hs-stream','.hs-box']){
      const r=host.querySelector(selector).getBoundingClientRect();
      if(Math.abs(r.left-frame.left-margin)>.25||Math.abs(frame.right-r.right-margin)>.25)
        throw Error(selector+' expected '+margin+'px margins, got '+(r.left-frame.left)+' / '+(frame.right-r.right));
    }
  };
  const size=(w,h)=>{
    Object.defineProperty(screen,'availWidth',{value:w, configurable:true});
    Object.defineProperty(screen,'availHeight',{value:h, configurable:true});
  };
  Object.defineProperty(window,'outerWidth',{value:0, configurable:true});
  Object.defineProperty(window,'outerHeight',{value:0, configurable:true});
  size(innerWidth+400,innerHeight+200); expect(true,regular);
  size(innerWidth,innerHeight+120); expect(true,regular); // Full-width alone is not maximized.
  size(innerWidth,innerHeight+32); expect(false,expanded); // WKWebView only reports its content area.
  Object.defineProperty(window,'outerWidth',{value:innerWidth, configurable:true});
  Object.defineProperty(window,'outerHeight',{value:innerHeight+32, configurable:true});
  expect(false,expanded);
  size(innerWidth+400,innerHeight+200); expect(true,regular);
}
'''
    webkit(f'<main class="hs-page overlay-content" style="width:{chat_width}px;height:700px">'
           '<div class="hs-wrap"><div class="hs-body"><div class="hs-stream hs-col">合成正文</div></div></div>'
           '<div class="hs-composer"><div class="hs-box hs-col">合成输入框</div></div></main>',
           script, width, 800)
