"""窄聊天栏中的文件名与路径不能被推到栏外。"""
import re
from pathlib import Path

CSS = (Path(__file__).resolve().parents[2] / "frontend" / "style.css").read_text(encoding="utf-8")

NOWRAP = ".hs-page .hs-text.md code.hs-path { background: none;"
RELEASE = re.compile(
    r"@container hs-chat \(max-width: 900px\) \{\s*"
    r"\.hs-page \.hs-file,\s*\.hs-page \.hs-text\.md code\.hs-path "
    r"\{ white-space: normal; overflow-wrap: anywhere; \}\s*\}"
)


def test_narrow_chat_releases_path_nowrap():
    m = RELEASE.search(CSS)
    assert m, "窄聊天栏需按容器宽度放开路径不断行"
    # 同特异度，靠先后顺序覆盖桌面的不断行规则。
    assert m.start() > CSS.index(NOWRAP)
    assert m.start() > CSS.index(".hs-page .hs-file { text-decoration: none; white-space: nowrap; }")
