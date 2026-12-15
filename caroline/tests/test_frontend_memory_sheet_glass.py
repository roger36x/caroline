"""项目记忆文档纸面：保留自绘滑块，不再复用右键菜单毛玻璃。"""
import re
from pathlib import Path

import pytest
from frontend_context_webkit import webkit, pytestmark as requires_webkit  # noqa: F401

CSS = (Path(__file__).resolve().parents[2] / "frontend" / "style.css").read_text(encoding="utf-8")


def _rule(selector):
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert m, selector
    return m.group(1)


def test_sheet_body_native_scrollbar_hidden_statically():
    # data-desk-scrollbar 是悬停后才打上的，WebKit 已画出的原生条不会因此重绘消失；
    # 必须在静态隐藏清单里，首帧就没有原生条。
    assert re.search(r"\.wf-sheet-body\s*\{\s*scrollbar-width:\s*none", CSS) or \
        re.search(r"\.hs-tasks-list, \.wf-sheet-body \{ scrollbar-width: none; \}", CSS)
    assert ".wf-sheet-body::-webkit-scrollbar { display: none; }" in CSS


def test_memory_sheet_does_not_reenable_native_scrollbar():
    assert "scrollbar-width" not in _rule(".wf-memory-sheet .wf-sheet-body")


def test_memory_sheet_uses_opaque_paper_without_changing_context_menu():
    body = _rule(".wf-sheet.wf-memory-sheet")
    assert "border: 0" in body and "border-radius: 0" in body
    assert "background: var(--surface-inset)" in body   # Carbon 改版(de5ad80)后纸面与页底同色
    shared = _rule(".frw-engine-menu, .rp-ctx, .resume-pop, #engine-menu")
    assert "background: rgba(var(--raise-rgb), .55)" in shared
    assert "-webkit-backdrop-filter: blur(26px) saturate(1.1)" in shared
    assert "backdrop-filter: blur(26px) saturate(1.1)" in shared


def test_memory_sheet_has_clean_surface_and_light_backdrop():
    body = _rule(".wf-sheet.wf-memory-sheet")
    assert "feTurbulence" not in body and "saturate(" not in body
    assert "inset 0 1px 0" not in body
    back = _rule(".wf-sheet-back.wf-memory-back")
    assert "background: var(--surface-inset)" in back
    assert "padding: 0" in back
    assert "backdrop-filter: none" in back


@pytest.mark.desktop
@requires_webkit
@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("width", [390, 1200])
def test_memory_surface_is_opaque_without_changing_context_menu(webkit, theme, width):
    webkit('''<main id="main"></main><div class="rp-ctx">Menu</div>
<div class="wf-sheet-back wf-memory-back"><section class="wf-sheet wf-memory-sheet">
<div class="wf-sheet-body"><article class="wf-memory-view">示例记忆</article></div>
</section></div><section id="regular" class="wf-sheet">Task</section>''', r'''
async function run() {
 const assert=(ok,label)=>{if(!ok)throw Error(label);};
 const menu=getComputedStyle(document.querySelector('.rp-ctx'));
 const sheet=getComputedStyle(document.querySelector('.wf-memory-sheet'));
 assert(menu.backgroundColor!==sheet.backgroundColor,'separate paper surface');
 assert(sheet.backgroundImage==='none','no grain image');
 assert((menu.backdropFilter||menu.webkitBackdropFilter).includes('26px'),'menu blur unchanged');
 assert(sheet.backdropFilter==='none'||sheet.webkitBackdropFilter==='none','opaque reader');
 assert(sheet.borderRadius==='0px','square reader');
 const regular=getComputedStyle(document.querySelector('#regular'));
 assert(regular.backdropFilter==='none'||regular.webkitBackdropFilter==='none','task unchanged');
 const body=getComputedStyle(document.querySelector('.wf-memory-sheet .wf-sheet-body'));
 assert(body.overflowY==='auto','body scrolls independently');
 assert(parseFloat(body.paddingLeft)>=12&&parseFloat(body.paddingLeft)<=32,'responsive paper margin');
}
''', width, 844, theme)
