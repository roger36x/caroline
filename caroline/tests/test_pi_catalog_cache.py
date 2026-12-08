"""Pi 模型目录：过期先答旧值、后台单飞刷新、跨重启复用、登录变化后强制重探。"""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "caroline" / "lib"))
_argv = sys.argv
sys.argv = ["ui_server.py", str(ROOT / "frontend"), "7999", "7998", str(ROOT)]
try:
    import settings  # noqa: E402
finally:
    sys.argv = _argv

MODEL = {"id": "deepseek/deepseek-v4", "provider": "deepseek", "model": "deepseek-v4",
         "name": "DeepSeek", "reasoning": False, "thinking_levels": ["off"],
         "input": ["text"], "context_window": 100000}
FRESH = {"models": [MODEL], "current_model": MODEL["id"], "thinking": "medium", "unknown": False}


class PiCatalogCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "cache", "pi-model-catalog.json")
        patches = [
            mock.patch.object(settings, "_pi_catalog_path", return_value=self.path),
            mock.patch.object(settings, "_pi_env", return_value={"PATH": "fixture"}),
            mock.patch.dict(settings._PI_PROBE_CACHE, {"at": 0.0, "value": None}, clear=True),
            mock.patch.dict(settings._PI_CRED_CACHE, {"at": 0.0, "value": None}, clear=True),
            mock.patch.dict(settings._PI_BACKGROUND,
                            {"probe": False, "credentials": False, "models": False}, clear=True),
            mock.patch.dict(settings._PI_MODEL_REFRESH,
                            {"attempt_at": settings.time.time(), "success_at": 0.0}, clear=True),
            mock.patch.dict(settings._PI_CACHE_GENERATION, {"value": 0}, clear=True),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_stale_catalog_returns_immediately_and_refreshes_once_in_background(self):
        old = dict(FRESH, current_model="old/x")
        settings._PI_PROBE_CACHE.update(at=1.0, value=old)
        gate, calls = threading.Event(), []

        def slow_probe(*_args):
            calls.append(1)
            gate.wait(5)
            return FRESH

        with mock.patch.object(settings, "_pi_probe_once", side_effect=slow_probe):
            first = settings._pi_probe()
            second = settings._pi_probe()
            self.assertEqual(first["current_model"], "old/x")
            self.assertEqual(second["current_model"], "old/x")
            gate.set()
            for thread in threading.enumerate():
                if thread.name == "pi-probe-refresh":
                    thread.join(5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(settings._PI_PROBE_CACHE["value"]["current_model"], MODEL["id"])
        self.assertTrue(os.path.exists(self.path))

    def test_saved_catalog_serves_first_read_after_restart(self):
        settings._pi_catalog_save(1.0, FRESH)
        with mock.patch.object(settings, "_pi_background") as background, \
                mock.patch.object(settings, "_pi_probe_once",
                                  side_effect=AssertionError("首次读取不应冷探测")):
            result = settings._pi_probe()
        self.assertEqual(result["models"][0]["id"], MODEL["id"])
        background.assert_called_once()
        import oscompat
        if oscompat.IS_WINDOWS:
            self.assertFalse(oscompat.loose_mode(os.stat(self.path)))
        else:
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_unknown_or_empty_catalog_is_never_saved(self):
        settings._pi_catalog_save(1.0, dict(FRESH, unknown=True))
        settings._pi_catalog_save(1.0, dict(FRESH, models=[]))
        self.assertFalse(os.path.exists(self.path))

    def test_auth_change_forgets_saved_catalog_and_probes_synchronously(self):
        settings._pi_catalog_save(1.0, FRESH)
        settings.invalidate_auth_probe_caches()
        self.assertEqual(settings._PI_CACHE_GENERATION["value"], 1)
        self.assertFalse(os.path.exists(self.path))
        with mock.patch.object(settings, "_pi_probe_once", return_value=FRESH) as once:
            settings._pi_probe()
        once.assert_called_once()

    def test_auth_change_removes_disk_before_another_probe_can_reload_it(self):
        settings._pi_catalog_save(settings.time.time(), dict(FRESH, current_model="old/x"))
        entered, release, reader_started, reader_done = (threading.Event() for _ in range(4))
        original_forget = settings._pi_catalog_forget
        fresh = dict(FRESH, current_model="new/x")
        result = {}

        def slow_forget():
            entered.set()
            release.wait(5)
            original_forget()

        def read_probe():
            reader_started.set()
            result.update(settings._pi_probe())
            reader_done.set()

        with mock.patch.object(settings, "_pi_catalog_forget", side_effect=slow_forget), \
                mock.patch.object(settings, "_pi_probe_refresh", return_value=fresh):
            invalidator = threading.Thread(target=settings.invalidate_auth_probe_caches)
            invalidator.start()
            self.assertTrue(entered.wait(5))
            reader = threading.Thread(target=read_probe)
            reader.start()
            self.assertTrue(reader_started.wait(5))
            self.assertFalse(reader_done.wait(.05))
            release.set()
            invalidator.join(5)
            reader.join(5)
        self.assertEqual(result["current_model"], "new/x")
        self.assertFalse(os.path.exists(self.path))

    def test_probe_started_before_auth_change_cannot_republish_old_catalog(self):
        def stale_probe(*_args):
            settings._PI_CACHE_GENERATION["value"] += 1
            settings._PI_PROBE_CACHE.update(at=0.0, value=None)
            return FRESH

        with mock.patch.object(settings, "_pi_probe_once", side_effect=stale_probe):
            result = settings._pi_probe_refresh({"PATH": "fixture"}, None)
        self.assertTrue(result["unknown"])
        self.assertEqual(result["models"], [])
        self.assertIsNone(settings._PI_PROBE_CACHE["value"])
        self.assertFalse(os.path.exists(self.path))

    def test_auth_change_between_probe_check_and_publish_cannot_republish_old_catalog(self):
        def change_generation():
            settings._PI_CACHE_GENERATION["value"] += 1
            return 2.0

        with mock.patch.object(settings, "_pi_probe_once", return_value=FRESH), \
                mock.patch.object(settings.time, "time", side_effect=change_generation):
            result = settings._pi_probe_refresh({"PATH": "fixture"}, None)
        self.assertTrue(result["unknown"])
        self.assertEqual(result["models"], [])
        self.assertIsNone(settings._PI_PROBE_CACHE["value"])
        self.assertFalse(os.path.exists(self.path))

    def test_credentials_started_before_auth_change_cannot_republish_old_state(self):
        with mock.patch.object(settings, "_pi_probe", return_value=FRESH), \
                mock.patch.object(settings, "_pi_auth_ready", side_effect=lambda *_: (
                    settings._PI_CACHE_GENERATION.__setitem__("value", 1), True)[1]):
            result = settings._pi_credentials_refresh(settings.time.time())
        self.assertTrue(result["unknown"])
        self.assertFalse(result["logged_in"])
        self.assertIsNone(settings._PI_CRED_CACHE["value"])

    def test_stale_credentials_answer_immediately(self):
        settings._PI_CRED_CACHE.update(at=1.0, value={"logged_in": True, "unknown": False})
        with mock.patch.object(settings, "_pi_background") as background:
            state = settings._pi_credentials()
        self.assertTrue(state["logged_in"])
        background.assert_called_once()


class PiOnlineCatalogRefreshTest(unittest.TestCase):
    setUp = PiCatalogCacheTest.setUp

    @staticmethod
    def model(provider, model):
        return dict(MODEL, id=f"{provider}/{model}", provider=provider, model=model,
                    name=model, thinking_levels=["off", "high"], reasoning=True)

    def test_explicit_menu_request_starts_one_nonblocking_refresh_per_interval(self):
        settings._PI_MODEL_REFRESH["attempt_at"] = 0.0
        with mock.patch.object(settings, "_pi_background") as background:
            first = settings.request_pi_model_refresh()
            second = settings.request_pi_model_refresh()
        background.assert_called_once()
        self.assertEqual(background.call_args.args[0], "models")
        self.assertTrue(first["requested"])
        self.assertFalse(second["requested"])
        self.assertFalse(first["fresh"])

    def test_ordinary_probe_never_starts_online_catalog_refresh(self):
        settings._PI_MODEL_REFRESH["attempt_at"] = 0.0
        settings._PI_PROBE_CACHE.update(at=settings.time.time(), value=FRESH)
        with mock.patch.object(settings, "_pi_background") as background:
            self.assertEqual(settings._pi_probe(), FRESH)
        background.assert_not_called()

    def test_online_refresh_uses_minimal_environment_then_reloads_offline_probe(self):
        env = {"PATH": "fixture", "HOME": "/fixture/home", "HTTPS_PROXY": "http://proxy",
               "PI_CODING_AGENT_DIR": "/fixture/pi", "PI_OFFLINE": "1",
               "OPENAI_API_KEY": "must-not-leak", "LARK_APP_SECRET": "must-not-leak"}
        settings._PI_CRED_CACHE.update(at=1.0, value={"models": ["old/model"]})
        completed = mock.Mock(returncode=0, stdout="refreshed", stderr="")
        with mock.patch.object(settings.shutil, "which", return_value="/fixture/pi") as which, \
                mock.patch.object(settings.subprocess, "run", return_value=completed) as run, \
                mock.patch.object(settings, "_pi_probe_refresh", return_value=FRESH) as reload_probe, \
                mock.patch.object(settings, "_pi_probe_log") as log:
            settings._pi_refresh_model_catalog(env)
        command = run.call_args.args[0]
        self.assertEqual(command, ["/fixture/pi", "update", "--models", "--no-approve"])
        which.assert_called_once_with("pi", path="fixture")
        online_env = run.call_args.kwargs["env"]
        self.assertEqual(online_env["PATH"], "fixture")
        self.assertEqual(online_env["HOME"], "/fixture/home")
        self.assertEqual(online_env["HTTPS_PROXY"], "http://proxy")
        self.assertEqual(online_env["PI_CODING_AGENT_DIR"], "/fixture/pi")
        self.assertEqual(online_env["PI_TELEMETRY"], "0")
        self.assertNotIn("PI_OFFLINE", online_env)
        self.assertNotIn("OPENAI_API_KEY", online_env)
        self.assertNotIn("LARK_APP_SECRET", online_env)
        self.assertIs(run.call_args.kwargs["stdout"], settings.subprocess.DEVNULL)
        self.assertIs(run.call_args.kwargs["stderr"], settings.subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs["timeout"], settings._PI_MODEL_REFRESH_TIMEOUT)
        reload_probe.assert_called_once_with(env, None, keep_previous=False)
        self.assertIsNone(settings._PI_CRED_CACHE["value"])
        self.assertGreater(settings._PI_MODEL_REFRESH["success_at"], 0)
        self.assertIn("models", log.call_args.args[0])

    def test_failed_online_refresh_keeps_existing_probe_and_credentials(self):
        probe_before = dict(FRESH, current_model="old/model")
        credentials_before = {"models": ["old/model"], "logged_in": True}
        settings._PI_PROBE_CACHE.update(at=1.0, value=probe_before)
        settings._PI_CRED_CACHE.update(at=1.0, value=credentials_before)
        with mock.patch.object(settings.subprocess, "run", return_value=mock.Mock(returncode=7)), \
                mock.patch.object(settings, "_pi_probe_refresh") as reload_probe, \
                mock.patch.object(settings, "_pi_probe_log") as log:
            settings._pi_refresh_model_catalog({"PI_OFFLINE": "1"})
        reload_probe.assert_not_called()
        self.assertEqual(settings._PI_PROBE_CACHE["value"], probe_before)
        self.assertEqual(settings._PI_CRED_CACHE["value"], credentials_before)
        self.assertEqual(log.call_args.args[0], "模型目录在线刷新失败：nonzero_exit")

    def test_failed_reload_does_not_publish_or_mark_refresh_successful(self):
        probe_before = dict(FRESH, current_model="old/model")
        credentials_before = {"models": ["old/model"], "logged_in": True}
        settings._PI_PROBE_CACHE.update(at=1.0, value=probe_before)
        settings._PI_CRED_CACHE.update(at=1.0, value=credentials_before)
        unavailable = {"models": [], "current_model": "", "thinking": "medium", "unknown": True}
        with mock.patch.object(settings.subprocess, "run", return_value=mock.Mock(returncode=0)), \
                mock.patch.object(settings, "_pi_probe_refresh", return_value=unavailable), \
                mock.patch.object(settings, "_pi_probe_log") as log:
            settings._pi_refresh_model_catalog({"PI_OFFLINE": "1"})
        self.assertEqual(settings._PI_PROBE_CACHE["value"], probe_before)
        self.assertEqual(settings._PI_CRED_CACHE["value"], credentials_before)
        self.assertEqual(settings._PI_MODEL_REFRESH["success_at"], 0.0)
        self.assertEqual(log.call_args.args[0], "模型目录在线刷新失败：reload_unavailable")

    def test_pi_catalog_and_credentials_are_independent_of_codex_catalog(self):
        rows = [self.model("openai", "gpt-6.2"), self.model("openai-codex", "legacy"), MODEL]
        with mock.patch.object(settings, "_pi_probe", return_value=dict(FRESH, models=rows)), \
                mock.patch("codex_appserver.catalog", side_effect=AssertionError("not needed")):
            self.assertEqual(settings._pi_model_catalog(), rows)
            self.assertEqual(settings._pi_models(), [row["id"] for row in rows])
        settings._PI_CRED_CACHE.update(at=settings.time.time(), value={
            "logged_in": True, "providers": ["openai"],
            "models": [row["id"] for row in rows], "current_model": rows[0]["id"]})
        with mock.patch("codex_appserver.catalog", side_effect=AssertionError("not needed")):
            self.assertEqual(settings._pi_credentials()["models"], [row["id"] for row in rows])

    def test_gui_options_show_every_model_reported_by_pi(self):
        from engine_adapters.pi import PiAdapter
        rows = [self.model("openai", "gpt-6.2"), self.model("openai", "gpt-6.1"), MODEL]
        adapter = PiAdapter(self.tmp.name, self.tmp.name, mock.Mock())
        with mock.patch.object(settings, "_pi_probe", return_value=dict(
                FRESH, models=rows, current_model="openai/gpt-6.2")), \
                mock.patch("codex_appserver.catalog", side_effect=AssertionError("not needed")):
            result = adapter.options_catalog()
        self.assertEqual({row["id"] for row in result["models"]}, {row["id"] for row in rows})
        selected = next(row for row in result["models"] if row["id"] == "openai/gpt-6.2")
        self.assertTrue(selected["default"])
        self.assertEqual(selected["defaultEffort"], "high")


if __name__ == "__main__":
    unittest.main()
