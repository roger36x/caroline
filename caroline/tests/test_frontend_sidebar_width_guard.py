"""Desktop sidebar drag protection and mobile drawer handoff in isolated WebKit."""
import re

import pytest

from frontend_context_webkit import ROOT, pytestmark as native_webkit, webkit  # noqa: F401


def section(source, start, end):
    return source[source.index(start):source.index(end, source.index(start)) + len(end)]


def mount(webkit, width, persisted, checks):
    frontend = ROOT / 'frontend'
    nav = (frontend / 'app-rail-topnav.js').read_text()
    init = (frontend / 'app-init.js').read_text()
    body = '''<div id="app"><div id="top-nav"><button id="tn-side">Sidebar</button><button id="tn-back">Back</button><button id="tn-fwd">Forward</button></div>
    <aside id="panel"><div id="panel-resizer"></div></aside><main id="main"><div id="main-stage">
    <header id="conv-head"><span id="conv-title">Assets</span></header>
    <div id="term-head">Terminal</div><div id="overlay" class="hs-head"><header id="overlay-head">Session</header></div>
    </div></main></div>'''
    assert re.search(r'const DESKTOP_SIDEBAR', nav)
    script = '''
const $ = s => document.querySelector(s);
const store = new Map([['cd_panel_w','180'], ['cd_side_collapsed', PERSISTED]]);
const localStorage = {getItem:k=>store.get(k), setItem:(k,v)=>store.set(k,v), removeItem:k=>store.delete(k)};
const sessionStorage = {getItem:()=>null};
const nativeWidth = window.innerWidth;
const resizeTo = w => {Object.defineProperty(window,'innerWidth',{configurable:true,value:w});window.dispatchEvent(new Event('resize'));};
const isMobileView = () => window.innerWidth <= 820;
let historyMoves = [];
function navGo(d) {historyMoves.push(d);}
document.documentElement.classList.add('fullsize-shell');
'''.replace('PERSISTED', repr(persisted))
    script += section(nav, 'const DESKTOP_SIDEBAR', '\n})();')
    script += section(init, '(function panelResize()', '\n})();')
    script += '''
const side=$('#tn-side'), panel=$('#panel'), bar=$('#panel-resizer');
const eq=(value,expected,why)=>{if(value!==expected)throw Error(`${why}: ${value} != ${expected}`);};
const widthOfPanel=()=>panel.getBoundingClientRect().width;
const drawer=()=>document.body.classList.contains('mo-drawer');
const collapsed=()=>document.body.classList.contains('side-collapsed');
'''
    webkit(body, script+'\nfunction run() {\n'+checks+'\n}', width, 720)


@pytest.mark.desktop
@native_webkit
def test_drag_guard_preserves_last_width_and_migrates_the_navigation(webkit):
    mount(webkit, 1100, '0', r'''
eq(widthOfPanel(),200,'legacy widths clamp to visible minimum');
const nav = $('#top-nav');
if (nav.getBoundingClientRect().right >= panel.getBoundingClientRect().right) throw Error('navigation needs clearance');
bar.setPointerCapture=()=>{};
const begin=()=>bar.onpointerdown({button:0,pointerId:1,clientX:400,preventDefault(){}});
const move=clientX=>bar.onpointermove({clientX,pointerId:1});
const end=clientX=>bar.onpointerup({clientX,pointerId:1});
begin();move(460);end(460);eq(widthOfPanel(),260,'set width');
begin();move(330);eq(widthOfPanel(),200,'pause at min');end(330);eq(collapsed(),false,'small overshoot does not close');
begin();move(460);end(460);
begin();move(305);bar.onpointercancel({pointerId:1});eq(widthOfPanel(),260,'cancel restores width');eq(collapsed(),false,'cancel not collapse');
begin();move(305);end(305);
eq(collapsed(),true,'past threshold closes');eq(widthOfPanel(),0,'no left rail takes space');
eq(store.get('cd_panel_w'),'260','restoration width preserved');eq(side.getAttribute('aria-expanded'),'false','closed state');
for (const id of ['conv-head','term-head','overlay-head']) {
  if (parseFloat(getComputedStyle($('#'+id)).paddingLeft) <= nav.getBoundingClientRect().right) throw Error('nav intersects '+id);
}
eq($('#top-nav'),nav,'same navigation nodes');$('#tn-back').click();$('#tn-fwd').click();eq(historyMoves.join(),'-1,1','history preserved');
side.click();eq(widthOfPanel(),260,'reopens at last usable width');eq(side.getAttribute('aria-expanded'),'true','open state');
''')


@pytest.mark.desktop
@native_webkit
def test_resize_preserves_manual_intent_and_mobile_drawer(webkit):
    mount(webkit, 1100, '0', r'''
store.set('cd_panel_w','248');
resizeTo(887);eq(collapsed(),true,'less than 640px available');eq(store.get('cd_side_collapsed'),'0','auto hide is not persisted');
resizeTo(893);eq(collapsed(),true,'no flicker near threshold');
resizeTo(904);eq(collapsed(),false,'widen restores');
resizeTo(887);side.click();eq(collapsed(),false,'explicit reopen in narrow desktop');
window.dispatchEvent(new Event('resize'));eq(collapsed(),false,'synthetic resize does not undo choice');
resizeTo(886);eq(collapsed(),true,'actual resize can auto hide again');
resizeTo(1100);side.click();resizeTo(850);resizeTo(1100);eq(collapsed(),true,'manual close survives widening');
resizeTo(390);side.click();eq(drawer(),true,'mobile drawer independent of manual state');eq(collapsed(),false,'desktop class removed on mobile');
resizeTo(1100);eq(drawer(),false,'no stale drawer overlay on desktop');eq(collapsed(),true,'manual close remains');
''')


@pytest.mark.desktop
@native_webkit
def test_mobile_can_open_drawer_with_a_saved_desktop_collapse(webkit):
    mount(webkit, 390, '1', r'''
eq(collapsed(),false,'desktop preference cannot hide mobile drawer');
side.click();eq(drawer(),true,'open mobile drawer');eq(getComputedStyle(panel).display,'flex','drawer stays rendered');
eq(getComputedStyle(panel).transform,'none','drawer onscreen');
eq(getComputedStyle(bar).display,'none','drag resizer unavailable on mobile');
side.click();eq(drawer(),false,'close mobile drawer');eq(store.get('cd_side_collapsed'),'1','mobile toggle does not change desktop preference');
''')
