"""记忆阅读与任务详情共用同一套浮层壳。

旧的记忆卡片(借 `.doc` 节点进浮层)已无入口,2026-12-11 随设置页清理移除,
这里只保留共用壳与浮层正文样式的约束。
"""
import os
import re
import unittest
import _srcmap

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PANEL = _srcmap.panel_src()
SETTINGS = _srcmap.settings_src()
CSS = open(os.path.join(ROOT, "frontend", "style.css"), encoding="utf-8").read()


def fn(src, name):
    m = re.search(r"\n(?:async )?function %s\(.*?\n}" % re.escape(name), src, re.S)
    assert m, "%s 不见了" % name
    return m.group(0)


class SharedShell(unittest.TestCase):
    def test_浮层壳是共用的(self):
        # 两处各写一个壳,改一处必漏另一处(定位、关闭、层级都要一样)
        self.assertIn("function openFloatSheet(opts)", PANEL)
        self.assertIn("openFloatSheet({", fn(PANEL, "wfOpenTaskSheet"))
        self.assertIn("openFloatSheet({", fn(SETTINGS, "openWorkflowMemory"))

    def test_标题旁操作与靠右操作分槽(self):
        seg = fn(PANEL, "openFloatSheet")
        self.assertIn("opts.titleAct", seg)
        self.assertIn('class="wf-sheet-title-group"', seg)
        self.assertLess(seg.index("opts.titleAct"), seg.index("opts.act"))
        self.assertIn(".wf-sheet-title-group { flex: 1 1 auto", CSS)

    def test_壳负责定位与两条关闭路径(self):
        seg = fn(PANEL, "openFloatSheet")
        self.assertIn("_wfSheetFit(back)", seg)
        self.assertIn("!sheet.contains(ev.target)", seg)
        self.assertIn('ev.key === "Escape"', seg)

    def test_长内容与任务详情共用同一高度上限(self):
        self.assertIn("--wf-sheet-max-h: min(66vh, 980px)", CSS)
        self.assertEqual(CSS.count("--wf-sheet-max-h:"), 1)


class SheetBody(unittest.TestCase):
    def test_浮层里撤掉折叠高度并使用独立正文容器(self):
        # 卡片里那套是给「藏在行下面」用的:浮层不继承 640px 折叠高度与实线分隔；
        # 浮层壳已经提供完整边界，正文直接落在壳内，不再套第二圈虚线卡。
        self.assertIn(".wf-sheet .doc { max-height: none; overflow: visible; }", CSS)
        start = CSS.index(".wf-sheet .doc-in {")
        block = CSS[start:CSS.index("}", start)]
        self.assertIn("padding: 12px 0", block)
        self.assertIn("background: transparent", block)
        self.assertIn("border: none", block)
        self.assertNotIn("padding: 6px 14px 14px", block)
        self.assertNotIn("border-top: 1px solid", block)


if __name__ == "__main__":
    unittest.main()
