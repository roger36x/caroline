"""规划第三阶段验收第 1 条：禁止导入 curator 后，记忆的读写链路仍全部通过。

在子进程里重跑底图生成、界面记忆读取与编辑、memory 技能脚本和飞书上下文的测试，
子进程及其再启动的脚本都经 PYTHONPATH 上的 sitecustomize 禁止导入 curator。
"""
import os
import subprocess
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__))
_BLOCK = os.path.join(_TESTS, "support", "no_curator")
SUITES = [
    "memory_engine/test_frontmatter.py",
    "memory_engine/test_commands.py",
    "memory_engine/test_project_memory.py",
    "memory_engine/test_project_memory_events.py",
    "memory_engine/test_project_memory_style.py",
    "test_memory_edit.py",
    "test_memory_skill_scripts.py",
    "test_larkbot_chain.py",
]


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(x for x in (_BLOCK, env.get("PYTHONPATH", "")) if x)
    return env


def test_block_is_effective():
    r = subprocess.run([sys.executable, "-c", "import curator.note"],
                       capture_output=True, text=True, timeout=60, env=_env())
    assert r.returncode != 0 and "curator 已被测试禁止导入" in r.stderr
    lib = os.path.join(os.path.dirname(_TESTS), "lib")
    r = subprocess.run([sys.executable, "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); import curator.note", lib],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, "未禁止时 curator 应可导入，否则上面的断言没有意义：" + r.stderr


def test_memory_paths_pass_without_curator():
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        *[os.path.join(_TESTS, s) for s in SUITES]],
                       capture_output=True, text=True, timeout=900, env=_env(), cwd=_TESTS)
    tail = "\n".join((r.stdout + r.stderr).splitlines()[-40:])
    assert r.returncode == 0, tail
    assert " passed" in r.stdout and "skipped" not in r.stdout.splitlines()[-1], tail
