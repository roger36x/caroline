"""Monaco 文件应用深色参照 VS 2017 Dark，浅色保留 GitHub 语义，跟随宿主切换。

vendor/ 是由 src/entry.js 打出的本机产物，不进 git；契约钉在可重建的源码与 files.html。
"""
import os
import unittest


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ENTRY = open(os.path.join(ROOT, "frontend", "app-assets", "files", "src", "entry.js"),
             encoding="utf-8").read()
HTML = open(os.path.join(ROOT, "frontend", "pages", "files.html"), encoding="utf-8").read()


class GithubDefaultTheme(unittest.TestCase):
    def test_明暗两套主题都注册(self):
        self.assertIn('dark: "caroline-vs2017-dark"', ENTRY)
        self.assertIn('light: "github-light-default"', ENTRY)
        self.assertIn("monaco.editor.defineTheme(GITHUB_THEME_NAME[mode]", ENTRY)
        self.assertIn('base: "vs-dark"', ENTRY)
        self.assertIn('base: "vs"', ENTRY)

    def test_深色映射参考主题且保留浅色(self):
        for value in ('"editor.background": "#1e1e1e"', '"editor.foreground": "#d4d4d4"',
                      '"editorLineNumber.foreground": "#2b91af"', "CE9178", "569CD6", "#6d8fc8",
                      "#f9f9f9", "#393939", "777777", "CF222E", "#3968a8",
                      "#23863626", "#ffcecb4d"):
            self.assertIn(value, ENTRY)

    def test_普通与差异视图共用过程代码排版(self):
        self.assertIn('fontFamily: \'"Caroline Mono", "Caroline Mono CJK", Menlo, monospace\'', ENTRY)
        self.assertIn('fontFamily: monaco.editor.EditorOptions.fontFamily.defaultValue', ENTRY)
        self.assertIn("fontSize: 12", ENTRY)
        self.assertIn("lineHeight: 18", ENTRY)
        self.assertIn("const ideCodeMetrics = () => mobileIDE()", ENTRY)
        self.assertGreaterEqual(ENTRY.count("...ideCodeMetrics()"), 4)
        self.assertIn('font-family: "Caroline Mono"', HTML)
        self.assertIn('font-family: "Caroline Mono CJK"', HTML)

    def test_普通与差异编辑器不再写死_vs_dark(self):
        self.assertEqual(ENTRY.count("theme: ideThemeName()"), 2)
        self.assertNotIn('theme: "vs-dark"', ENTRY)

    def test_输入法合成层使用不透底的当前行颜色(self):
        # Monaco 会把当前行底色直接给可见 textarea；透明色会与下层文本叠成双影。
        self.assertIn('"editor.lineHighlightBackground": "#1e1e1e"', ENTRY)
        self.assertIn('"editor.lineHighlightBorder": "#282828"', ENTRY)
        self.assertIn('"editor.lineHighlightBackground": "#f1f1f1"', ENTRY)
        self.assertNotIn('"editor.lineHighlightBackground": "#ffffff0a"', ENTRY)
        self.assertNotIn('"editor.lineHighlightBackground": "#00000008"', ENTRY)


class FollowsDeskAppearance(unittest.TestCase):
    def test_切换只换主题不重载模型(self):
        self.assertIn("monaco.editor.setTheme(ideThemeName())", ENTRY)
        self.assertIn("new MutationObserver", ENTRY)
        self.assertIn('attributeFilter: ["data-theme"]', ENTRY)
        self.assertIn("parent.document.documentElement", ENTRY)

    def test_外壳也有同源的明暗变量(self):
        self.assertIn(":root {", HTML)
        self.assertIn(':root[data-theme="light"]', HTML)
        self.assertIn("--gh-canvas: #1e1e1e", HTML)
        self.assertIn("--gh-canvas: #ffffff", HTML)
        self.assertIn("background: var(--gh-canvas)", HTML)

    def test_目录树文字在深浅主题均比次级文字更清晰(self):
        self.assertIn("--gh-tree-fg: #c3c3c3", HTML)
        self.assertIn("--gh-tree-fg: #464646", HTML)
        self.assertIn("color: var(--gh-tree-fg)", HTML)

    def test_外壳灰阶不再带暖红色偏(self):
        for stale in ("#1b1a19", "#201f1e", "#171614", "#e7e3df", "#aaa49e",
                      "#7d7873", "#363330", "#2a2826", "#fcfcfb", "#f6f5f3",
                      "#f1f0ed", "#2f2d2b", "#706c68", "#97918c", "#d9d6d2",
                      "#e8e5e1", "#f4f3f1", "#ebe9e6"):
            self.assertNotIn(stale, HTML)

    def test_交互色统一为会话蓝且标签不再使用蓝色顶边(self):
        for value in ("--gh-accent: #6d8fc8", "--gh-accent: #3968a8"):
            self.assertIn(value, HTML)
        self.assertNotIn("inset 0 2px 0 var(--gh-accent)", HTML)

    def test_搜索焦点用半像素细线且拖拽线保留一像素(self):
        self.assertIn("#search-field:focus-within { border-color: transparent; }", HTML)
        focus = HTML.split("#search-field:focus-within::after {", 1)[1].split("}", 1)[0]
        self.assertIn("border: 0.5px solid var(--search-focus-border)", focus)
        self.assertIn("pointer-events: none", focus)
        self.assertIn("border-radius: inherit", focus)
        field = HTML.split("#search-field {", 1)[1].split("}", 1)[0]
        self.assertIn("--search-focus-border: #767676", field)
        self.assertIn("border: 1px solid var(--gh-border-muted)", field)
        self.assertIn("border-radius: 4px", field)
        input_style = HTML.split("#q {", 1)[1].split("}", 1)[0]
        self.assertIn("border: 0", input_style)
        self.assertIn("box-shadow: none", input_style)
        self.assertIn("left: -1px; width: 1px", HTML)
        self.assertNotIn("left: 50%; width: 1px", HTML)
        self.assertIn("#divider:hover::after, #divider.dragging::after", HTML)
        self.assertIn('div.classList.add("dragging")', ENTRY)
        self.assertIn('div.classList.remove("dragging")', ENTRY)

    def test_编辑操作保留而路径栏不显示差异(self):
        self.assertNotIn('id="btn-diff"', HTML)
        self.assertIn("#bar #btn-save, #bar #btn-cancel {", HTML)
        self.assertIn("height: 24px; padding: 0 8px; border: 0", HTML)
        self.assertIn("color: var(--gh-fg-muted); font-size: 11.5px", HTML)
        self.assertIn("#bar #btn-save:hover, #bar #btn-cancel:hover", HTML)
        self.assertIn("background: var(--gh-button-hover)", HTML)
        self.assertIn("#bar #btn-save:focus-visible, #bar #btn-cancel:focus-visible", HTML)

    def test_首帧先读取宿主避免闪色(self):
        self.assertIn("parent.document.documentElement.dataset.theme", HTML)
        self.assertLess(HTML.index("parent.document.documentElement.dataset.theme"),
                        HTML.index("app.bundle.css"))


class SublimeLikeMinimap(unittest.TestCase):
    def test_绘制微缩字符而不是粗色块(self):
        self.assertIn('renderCharacters: true', ENTRY)
        self.assertNotIn('renderCharacters: false', ENTRY)
        self.assertIn('size: "proportional"', ENTRY)
        self.assertIn('scale: 1', ENTRY)
        self.assertIn('maxColumn: 100', ENTRY)


if __name__ == "__main__":
    unittest.main()
