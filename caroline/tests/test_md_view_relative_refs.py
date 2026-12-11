"""Markdown 预览里的相对链接和图片都按 md 文件所在目录解析。

此前只改写了 a[href],img[src] 按 iframe URL 解析,`![](./chart.png)` 一律 404。
这里用 Node 执行生产里的 _MD_VIEW_JS,替身只提供 markdown-it 的接口和 DOM 查询。
跑:python3 -m pytest caroline/tests/test_md_view_relative_refs.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.argv = sys.argv if len(sys.argv) >= 4 else ["test", tempfile.mkdtemp(), "0", "0"]
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import assets  # noqa: E402

_HARNESS = r'''
const vm = require('node:vm');
const [js, refs] = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const els = refs.map(([tag, attr, val]) => {
  const a = {[attr]: val};
  return {tag, attr, getAttribute: k => (k in a ? a[k] : null), setAttribute: (k, v) => { a[k] = v; }};
});
const md = {render: () => '', utils: {escapeHtml: s => s}, linkify: {set() {}}};
const ctx = {
  window: {markdownit: () => md},
  hljs: {},
  document: {
    getElementById: () => ({set innerHTML(v) {}}),
    querySelectorAll: sel => els.filter(e => sel === `#md ${e.tag}[${e.attr}]`),
  },
};
vm.createContext(ctx);
vm.runInContext(js, ctx);
process.stdout.write(JSON.stringify(els.map(e => e.getAttribute(e.attr))));
'''


@unittest.skipUnless(shutil.which("node"), "需要 Node 执行预览脚本")
class MdViewRelativeRefs(unittest.TestCase):
    def rewrite(self, base_dir, refs):
        js = assets._MD_VIEW_JS.replace("__BASEDIR__", json.dumps(base_dir)).replace("SRC", '""')
        out = subprocess.run(["node", "-e", _HARNESS], input=json.dumps([js, refs]),
                             capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_relative_image_resolves_against_md_dir_as_raw_bytes(self):
        got = self.rewrite("reports/w50", [["img", "src", "./chart.png"], ["img", "src", "../img/a.png"]])
        self.assertEqual(got, ["/workbench/view?raw=1&path=reports%2Fw50%2Fchart.png",
                               "/workbench/view?raw=1&path=reports%2Fimg%2Fa.png"])

    def test_markdown_it_percent_encoding_is_not_doubled(self):
        # markdown-it 把 `![](图 1.png)` 规范成 %E5%9B%BE%201.png
        got = self.rewrite("r", [["img", "src", "%E5%9B%BE%201.png"]])
        self.assertEqual(got, ["/workbench/view?raw=1&path=" + "r%2F%E5%9B%BE%201.png"])

    def test_absolute_base_keeps_leading_slash(self):
        # 工作区外项目里的 md:rd 是绝对路径,拼出的路径不能丢前导 /
        got = self.rewrite("/proj/docs", [["img", "src", "a.png"], ["a", "href", "b.md#x"]])
        self.assertEqual(got, ["/workbench/view?raw=1&path=%2Fproj%2Fdocs%2Fa.png",
                               "/workbench/view?path=%2Fproj%2Fdocs%2Fb.md#x"])

    def test_external_and_anchor_refs_untouched(self):
        refs = [["img", "src", "https://x.test/a.png"], ["img", "src", "data:image/png;base64,AA"],
                ["img", "src", "//cdn.test/a.png"], ["a", "href", "#sec"], ["a", "href", "mailto:a@b.test"]]
        self.assertEqual(self.rewrite("r", refs), [v for _, _, v in refs])

    def test_link_rewrite_unchanged(self):
        self.assertEqual(self.rewrite("docs", [["a", "href", "sub/x.md"]]),
                         ["/workbench/view?path=docs%2Fsub%2Fx.md"])


class MdViewServesImageRaw(unittest.TestCase):
    """改写后的地址确实能取到图片字节(与 md 同目录)。"""

    def test_raw_image_next_to_md(self):
        root = tempfile.mkdtemp(prefix="mdimg-")
        orig = assets.REPO_ROOT
        try:
            assets.REPO_ROOT = root
            os.makedirs(os.path.join(root, "reports"))
            with open(os.path.join(root, "reports", "chart.png"), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n")
            res = assets._wb_view("reports/chart.png", raw=True)
            self.assertEqual(res, ("image/png", b"\x89PNG\r\n\x1a\n"))
        finally:
            assets.REPO_ROOT = orig
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
