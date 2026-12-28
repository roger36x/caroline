"""设置面板 UI 外观配置回归。

跑:python3 -m unittest caroline/tests/test_settings_ui_theme.py
"""
import importlib
import os
import sys
import tempfile
import types
import unittest
from unittest import mock


class SettingsUiTheme(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="settings-ui-theme-")
        self.addCleanup(tmp.cleanup)
        lib = os.path.join(os.path.dirname(__file__), "..", "lib")
        # Keep the same module objects as other tests collected in this process.
        # Use an isolated state file instead of reloading deskcfg and credstore.
        with mock.patch.object(sys, "path", [lib, *sys.path]), \
             mock.patch.object(sys, "argv", ["test", tmp.name, "0", "0", tmp.name]), \
             mock.patch.dict(os.environ, CAROLINE_DATA_HOME=tmp.name):
            self.settings = importlib.import_module("settings")
        engines = types.ModuleType("engines")
        engines.ENGINES = {}
        engine_patch = mock.patch.dict(sys.modules, {"engines": engines})
        engine_patch.start()
        self.addCleanup(engine_patch.stop)
        import workbench
        state = mock.patch.object(workbench, "WB_STATE", os.path.join(tmp.name, "state.json"))
        state.start()
        self.addCleanup(state.stop)

    def test_ui_theme_defaults_and_persists_selected_preset(self):
        ui = self.settings._settings_get()["ui"]
        self.assertEqual(ui["theme"], "cyan")
        self.assertFalse(ui["log_overlay"])

        # 现在只有默认深色与翻面的浅色两档(2026-08-16 清掉五套无入口的换色)
        self.settings._settings_apply({"ui": {"theme": "light"}})
        self.assertEqual(self.settings._settings_get()["ui"]["theme"], "light")

    def test_hop_limit_defaults_persists_and_rejects_other_values(self):
        read = lambda: self.settings._settings_get()["collaboration"]["hourly_hops"]
        self.assertEqual(read(), 30)
        for value in (100, 0, 10):
            self.assertTrue(self.settings._settings_apply({"collaboration": {"hourly_hops": value}})["ok"])
            self.assertEqual(read(), value)
        for bad in (True, 5, "30", None):
            self.assertFalse(self.settings._settings_apply({"collaboration": {"hourly_hops": bad}})["ok"])
        self.assertFalse(self.settings._settings_apply({"collaboration": {"hourly_hops": 30, "x": 1}})["ok"])
        self.assertEqual(read(), 10)

    def test_名单外的主题写不进去(self):
        """白名单挡住的值要静默丢弃并保持原样,不能把 state 写成一个前端认不出的主题。"""
        self.settings._settings_apply({"ui": {"theme": "light"}})
        self.settings._settings_apply({"ui": {"theme": "violet"}})   # 已退场的那五套之一
        self.assertEqual(self.settings._settings_get()["ui"]["theme"], "light")


if __name__ == "__main__":
    unittest.main()
