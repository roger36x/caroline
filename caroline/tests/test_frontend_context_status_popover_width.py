"""状态浮层在窄聊天栏中不应被拉成整条上下文栏宽。"""
from pathlib import Path

CSS = (Path(__file__).resolve().parents[2] / "frontend" / "style.css").read_text(encoding="utf-8")


def _narrow_block():
    start = CSS.index("@container hs-chat (max-width: 900px)")
    return CSS[start:CSS.index("\n}\n", start)]


def test_status_popover_keeps_capped_width_in_narrow_chat():
    block = _narrow_block()
    assert ".hs-context-status-popover { left: auto; right: 0; width: min(306px, 100%); }" in block
    assert ".hs-context-status-popover { left: 0; right: 0; width: auto; }" not in block
