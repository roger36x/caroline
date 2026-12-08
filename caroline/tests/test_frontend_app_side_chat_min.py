"""应用侧栏拉宽时必须给左侧会话区保留最小宽度，不能只按主区比例限制。"""
import re
import unittest
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
STYLE = (FRONTEND / "style.css").read_text(encoding="utf-8")
PAGES = (FRONTEND / "app-pages.js").read_text(encoding="utf-8")


def _side_max(total: float) -> float:
    """按 style.css 的 max-width 公式计算侧栏上限。"""
    return max(min(320, total / 2), total - 640)


class AppSideChatMinTest(unittest.TestCase):
    def test_css_reserves_chat_width(self):
        self.assertIn("max-width: max(min(320px, 50%), calc(100% - 640px));", STYLE)
        self.assertNotIn("max-width: 72%;", STYLE)

    def test_js_drag_bound_matches_css(self):
        self.assertIn("CHAT_MIN = 640", PAGES)
        self.assertNotIn("MAX_RATIO", PAGES)
        self.assertRegex(PAGES, r"Math\.min\(MAX, Math\.floor\(total - CHAT_MIN\)\)")

    def test_formula_keeps_chat_readable(self):
        # 主区约 1675px 时，会话区至少保留 640px。
        self.assertEqual(1675 - _side_max(1675), 640)
        # 主区不足 960px 时侧栏保持 320px，会话区得到其余宽度。
        self.assertEqual(900 - _side_max(900), 580)
        # 主区过窄时两边各半。
        self.assertEqual(_side_max(600), 300)

if __name__ == "__main__":
    unittest.main()
