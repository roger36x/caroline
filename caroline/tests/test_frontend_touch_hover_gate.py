"""触屏点按不得被悬停显现吞掉。

iOS Safari 点按时先补发 mouseover/mouseenter；这期间只要有内容从隐藏变为可见，
就不再派发 click，表现为要点两次。约定：
1. app-core.js 在 window 捕获阶段拦下触摸后的悬停类鼠标事件；
2. style.css 里「悬停才显现」的规则只在 (hover: hover) and (pointer: fine) 下用 :hover，
   触屏改用 click 之后才挂的 .tap-hov。
"""
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def _css_rules_outside_hover_media(css: str):
    """返回不在 hover 媒体查询内的 (selector, body)。"""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    stack, out = [], []
    for m in re.finditer(r"([^{}]*)\{|\}", css):
        if m.group(0) == "}":
            if stack:
                stack.pop()
            continue
        sel = m.group(1).strip()
        stack.append(sel)
        if sel.startswith("@"):
            continue
        if any("hover: hover" in s for s in stack[:-1]):
            continue
        body = css[m.end():css.find("}", m.end())]
        out.append((sel, body))
    return out


def test_core_gates_touch_compat_mouse_events():
    src = (FRONTEND / "app-core.js").read_text(encoding="utf-8")
    assert "const deskTouchRecent" in src
    for ev in ("mouseover", "mouseenter", "mousemove"):
        assert f'"{ev}"' in src
    assert "stopImmediatePropagation" in src
    # click 本身不能被拦
    gate_list = re.search(r'for \(const t of \[([^\]]*)\]\) window\.addEventListener\(t, gate', src).group(1)
    assert "click" not in gate_list and "mousedown" not in gate_list


def test_hover_reveal_rules_are_mouse_only():
    css = (FRONTEND / "style.css").read_text(encoding="utf-8")
    watched = [".hs-turn:hover", ".hs-step-h:hover", ".hs-qp-r:hover", ".kb-row:hover",
               "summary:hover .kr-del", ".ws-row:hover .ws-enter", ".ws-glyph:hover",
               ".ps-item:hover .ps-x", "#terminal:hover"]
    for sel, body in _css_rules_outside_hover_media(css):
        if not re.search(r"\b(display|visibility|opacity)\s*:", body):
            continue
        for w in watched:
            assert w not in sel, f"悬停显现规则须放进 hover 媒体查询: {sel}"
    for tap in (".hs-turn.tap-hov .hs-foot", ".hs-step-h.tap-hov .hs-step-r", ".ps-item.tap-hov .ps-x"):
        assert tap in css
