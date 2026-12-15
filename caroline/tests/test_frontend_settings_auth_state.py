"""执行设置页实际渲染片段，区分查询失败、未配置与已配置。"""
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from frontend_i18n_js import NODE_PRELUDE

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / "frontend/app-settings-core.js").read_text(encoding="utf-8")
BLOCKS = {
    "claude": ("const cl = smSection", "const loginBtn =", "st"),
    "codex": ("const cx = smSection", "const cxLogin =", "cxst"),
    "pi": ("const pi = smSection", "const piLogin =", "pist"),
}


@unittest.skipUnless(shutil.which("node"), "需要 Node 执行真实前端片段")
class AuthState(unittest.TestCase):
    def render(self, engine, state):
        start, end, node = BLOCKS[engine]
        block = JS[JS.index(start):JS.index(end, JS.index(start))]
        i = JS.index("function _pvState(")
        paint = JS[i:JS.index("\n}", i) + 2]
        code = """
const document = {createElement: () => ({})};
const BRAND_ICONS = {};
const smSection = () => ({});
const escapeHtml = s => s;
const _PV_CHECK = '<check>';
let meta;
const _routeSettingsSection = (_section, _view, value) => { meta = value; };
""" + "const s = " + json.dumps({engine: state}) + ";\n" + paint + block
        code += f"\nconsole.log(JSON.stringify({{text:meta.state, ready:!!meta.ready, html:{node}.innerHTML}}));"
        r = subprocess.run(["node", "-e", NODE_PRELUDE + code], capture_output=True, text=True, timeout=10, encoding='utf-8')
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_未知状态不冒充未配置或已登录(self):
        for engine in BLOCKS:
            with self.subTest(engine=engine):
                got = self.render(engine, {"unknown": True})
                self.assertEqual(got["text"], "状态未知")
                self.assertFalse(got["ready"])
                self.assertIn("状态未知", got["html"])
                self.assertNotIn("<check>", got["html"])

    def test_明确无凭证仍显示未配置(self):
        for engine in ("claude", "codex"):
            with self.subTest(engine=engine):
                got = self.render(engine, {"unknown": False, "api_key_set": False})
                self.assertEqual(got["text"], "未配置")
                self.assertFalse(got["ready"])

    def test_订阅查询失败不遮盖已配置的_key(self):
        for engine in ("claude", "codex"):
            with self.subTest(engine=engine):
                got = self.render(engine, {"unknown": True, "api_key_set": True})
                self.assertEqual(got["text"], "使用 API key")
                self.assertTrue(got["ready"])

    def test_重新查询成功恢复已登录(self):
        for engine, field, label in (("claude", "subscription", "订阅已登录"),
                                     ("codex", "logged_in", "已登录")):
            with self.subTest(engine=engine):
                self.assertEqual(self.render(engine, {"unknown": True})["text"], "状态未知")
                got = self.render(engine, {field: True})
                self.assertEqual(got["text"], label)
                self.assertTrue(got["ready"])
                self.assertIn("<check>", got["html"])

    def _render_antigravity(self, state):
        start = "if (s.antigravity?.supported) {"
        end = "const network = smSection"
        block = JS[JS.index(start):JS.index(end, JS.index(start))]
        i = JS.index("function _pvState(")
        paint = JS[i:JS.index("\n}", i) + 2]
        code = """
const mk = () => ({ children: [], appendChild(c) { this.children.push(c); } });
const document = { createElement: (tag) => Object.assign(mk(), { tag }) };
const BRAND_ICONS = {};
const sections = [];
const smSection = () => { const n = mk(); sections.push(n); return n; };
const gEngine = mk();
const escapeHtml = s => s;
const _PV_CHECK = '<check>';
let meta;
const _routeSettingsSection = (_section, _view, value) => { meta = value; };
""" + "const s = " + json.dumps({"antigravity": state}) + ";\n" + paint + block + """
const sec = sections[0];
const row = sec?.children?.[0];
const btn = row?.children?.[0];
const detail = sec?.children?.[1];
console.log(JSON.stringify({
  text: meta?.state, ready: !!meta?.ready, html: row?.innerHTML || '',
  action: btn?.textContent || '', detail: detail?.innerHTML || ''
}));
"""
        r = subprocess.run(["node", "-e", NODE_PRELUDE + code], capture_output=True, text=True, timeout=10, encoding='utf-8')
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_antigravity_区分已登录未登录未核实与未安装(self):
        logged = self._render_antigravity({"supported": True, "installed": True, "logged_in": True,
                                           "unknown": False, "models": ["m1", "m2"]})
        self.assertEqual(logged["text"], "已登录")
        self.assertTrue(logged["ready"])
        self.assertIn("<check>", logged["html"])
        self.assertEqual(logged["action"], "重新登录")
        self.assertIn("2 个可用模型", logged["detail"])

        signed_out = self._render_antigravity({"supported": True, "installed": True, "logged_in": False, "unknown": False})
        self.assertEqual(signed_out["text"], "未登录")
        self.assertFalse(signed_out["ready"])
        self.assertEqual(signed_out["action"], "用 Google 账号登录")
        self.assertEqual(signed_out["detail"], "")

        unknown = self._render_antigravity({"supported": True, "installed": True, "logged_in": False, "unknown": True})
        self.assertEqual(unknown["text"], "已安装 · Google 登录状态未核实")
        self.assertFalse(unknown["ready"])
        self.assertEqual(unknown["action"], "用 Google 账号登录")

        missing = self._render_antigravity({"supported": True, "installed": False, "logged_in": False, "unknown": False})
        self.assertEqual(missing["text"], "尚未安装官方 agy CLI")
        self.assertFalse(missing["ready"])
        self.assertEqual(missing["action"], "安装 Antigravity CLI")
