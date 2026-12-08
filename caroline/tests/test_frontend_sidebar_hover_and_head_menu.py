"""Sidebar row hover manager and the workflow header context menu.

The hover manager used to live in app-rail-lark.js and was deleted with the
Timeline retirement, which left every `.hov`-gated sidebar button invisible.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / 'frontend'
NAV = (FRONT / 'app-rail-nav.js').read_text(encoding='utf-8')
INIT = (FRONT / 'app-init.js').read_text(encoding='utf-8')
CSS = (FRONT / 'style.css').read_text(encoding='utf-8')


def _bundled_scripts():
    src = (ROOT / 'caroline' / 'lib' / 'frontend_bundle.py').read_text(encoding='utf-8')
    return set(re.findall(r'"(app-[\w-]+\.js)"', src))


def test_hover_manager_is_loaded_with_sidebar():
    assert 'app-rail-nav.js' in _bundled_scripts()
    sel = re.search(r'const _HOV_SEL = "([^"]+)"', NAV)
    assert sel, 'hover manager missing from app-rail-nav.js'
    for part in ('.side-sec', '.session-item', 'details.proj-fold > summary'):
        assert part in sel.group(1)
    assert 'document.addEventListener("mouseover"' in NAV
    assert 'row.classList.add("hov")' in NAV


def test_css_hover_gates_have_a_driver():
    # The CSS only reveals these buttons under .hov; without the manager they stay hidden.
    assert '.side-sec.hov #proj-add' in CSS
    assert '.session-item.hov .si-del' in CSS


def test_workflow_head_context_menu_creates_workflow():
    block = INIT[INIT.index('(function stickyProjHead()'):]
    block = block[:block.index('\n})();')]
    menu = block[block.index('head.addEventListener("contextmenu"'):]
    assert 'ev.preventDefault()' in menu
    assert 'openNewWorkspace()' in menu
    assert 'nav.newWorkflow' in menu
    assert 'mode === "chat"' in menu and '_openLooseChatMenu' in menu
