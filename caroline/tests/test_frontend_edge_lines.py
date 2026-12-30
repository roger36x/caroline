"""界面分界线与聊天输入框描边必须同源，不能各自写颜色和粗细。"""
from pathlib import Path
import re

import pytest

CSS = (Path(__file__).resolve().parents[2] / 'frontend/style.css').read_text(encoding='utf-8')
EDGE = 'var(--edge-w) solid var(--edge-line)'


@pytest.mark.parametrize('selector,side', [
    ('#panel', 'right'), ('.side-foot', 'top'), ('#asst-list', 'top'), ('#overlay-head', 'bottom'),
    ('#app-side, #app-side-2', 'left'), ('#app-side-2', 'left'),
    ('#app-side-head, #app-side-head-2', 'bottom'),
    ('#app-side-2:has(.terminal-host) #app-side-head-2', 'bottom'),
    ('.hs-rv', 'left'), ('.hs-rv-h', 'bottom'), ('.hs-lr', 'left'), ('.hs-lr-h', 'bottom'),
])
def test_layout_edges_share_one_line(selector, side):
    rules = re.findall(r'(?m)^' + re.escape(selector) + r' \{([^}]*)\}', CSS)
    borders = [m for rule in rules for m in re.findall(r'border-' + side + r': ([^;]+);', rule)]
    assert borders == [EDGE], (selector, borders)


def test_situation_card_outline_uses_the_same_line():
    rule = re.search(r'(?m)^\.hs-sit \{([^}]*)\}', CSS).group(1)
    assert f'border: {EDGE};' in rule and 'border-left' not in rule


def test_composer_outline_uses_the_same_line_in_both_themes():
    assert re.findall(r'--hs-box-line: ([^;]+);', CSS) == ['var(--edge-line)']
    assert 'border: var(--edge-w) solid var(--hs-box-line);' in CSS
    assert re.findall(r'--edge-line: ([^;]+);', CSS) == ['rgba(255,255,255,.16)', 'rgba(0,0,0,.15)']
