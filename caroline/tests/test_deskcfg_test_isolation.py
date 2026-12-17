"""`python3 -m unittest` 不加载 conftest,deskcfg 自己也要把数据目录挪到临时目录。

2026-12-15 有人这样跑测试,把 e1/eng-1/esid-1/pi-session 等夹具会话写进了本机
term-meta.json,侧栏多出 10 个假条目。子进程用临时 HOME,失败也碰不到真实数据。
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LIB = os.path.join(ROOT, "caroline", "lib")

PROBE = textwrap.dedent("""
    import os, sys, unittest
    sys.path.insert(0, {lib!r})

    class Probe(unittest.TestCase):
        def test_probe(self):
            sys.argv = ["ui_server.py", {frontend!r}, "7999", "7998", {root!r}]
            import deskcfg
            with open({out!r}, "w") as f:
                f.write(deskcfg.DATA_HOME + "\\n" + os.environ.get("CAROLINE_DATA_HOME", ""))
""")


class UnittestEntryIsolation(unittest.TestCase):
    def _run(self, inherited):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            real = os.path.join(home, ".local", "share", "caroline", "data")
            os.makedirs(real)
            out = os.path.join(tmp, "out.txt")
            probe_dir = os.path.join(tmp, "probe")
            os.makedirs(probe_dir)
            with open(os.path.join(probe_dir, "probe_case.py"), "w") as f:
                f.write(PROBE.format(lib=LIB, frontend=os.path.join(ROOT, "frontend"),
                                     root=ROOT, out=out))
            env = {k: v for k, v in os.environ.items() if k != "CAROLINE_DATA_HOME"}
            env["HOME"] = home
            if inherited:
                env["CAROLINE_DATA_HOME"] = real
            proc = subprocess.run([sys.executable, "-m", "unittest", "probe_case"],
                                  cwd=probe_dir, env=env, capture_output=True, text=True,
                                  timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out) as f:
                data_home, env_value = f.read().split("\n")
            self.assertNotEqual(os.path.realpath(data_home), os.path.realpath(real))
            self.assertIn("caroline-tests-", data_home)
            self.assertEqual(env_value, data_home)

    def test_unset_env_uses_temp_dir(self):
        self._run(inherited=False)

    def test_inherited_real_dir_is_replaced(self):
        self._run(inherited=True)


if __name__ == "__main__":
    unittest.main()
