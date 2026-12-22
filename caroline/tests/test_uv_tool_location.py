"""uv 工具必须装到 Caroline 会去找的目录。

2026-12-22 实见：启动器把 XDG_DATA_HOME 指向数据目录，uv 据此把 freehand 装进
~/.local/share/caroline/bin。该目录不在 PATH 上，设置页一直显示未安装，重装又只回「已安装」。
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))
import credstore  # noqa: E402
import desk_launcher  # noqa: E402

NAMES = ('UV_TOOL_DIR', 'UV_TOOL_BIN_DIR')


@pytest.mark.skipif(os.name == 'nt', reason='POSIX bash launcher')
def test_bash_launcher_pins_uv_dirs():
    source = (ROOT / 'caroline/bin/caroline').read_text(encoding='utf-8')
    body = re.search(r'^engine_env\(\) \{.*?^\}', source, re.S | re.M).group(0)
    script = 'setup_workspace() { :; }\n' + body + '\nengine_env; echo "$UV_TOOL_DIR|$UV_TOOL_BIN_DIR"'

    def run(**extra):
        env = {'HOME': '/h', 'PATH': '/usr/bin:/bin', 'DATA_HOME': '/d', 'ENGINE_HOME': '/e', **extra}
        return subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True,
                              check=True, timeout=10).stdout.strip()
    assert run() == '/h/.local/share/uv/tools|/h/.local/bin'
    assert run(UV_TOOL_BIN_DIR='/mine') == '/h/.local/share/uv/tools|/mine'


def test_python_launcher_pins_uv_bin(monkeypatch):
    for name in (*NAMES, 'XDG_CONFIG_HOME', 'XDG_DATA_HOME'):
        monkeypatch.setenv(name, '')
    monkeypatch.setattr(desk_launcher, 'setup_workspace', lambda: None)
    desk_launcher.engine_env()
    assert os.environ['UV_TOOL_BIN_DIR'] == desk_launcher.LOCAL_BIN


def test_backend_and_engines_keep_uv_dirs():
    env = {name: '/x' for name in NAMES}
    credstore.restrict_backend_environment(env)
    assert set(env) == set(NAMES)
    assert set(NAMES) <= set(credstore.secrets_env(env, engine='pi'))
