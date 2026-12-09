"""memory 技能脚本（mem_read / mem_add / mem_update / mem_lint / mem_verify）的端到端行为。

以子进程运行真实脚本，数据根指向临时目录。
"""
import os
import subprocess
import sys

import pytest

_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_SCRIPTS = os.path.join(_REPO, ".claude", "skills", "memory", "scripts")
sys.path.insert(0, os.path.join(_REPO, "caroline", "lib"))

from memory_engine.frontmatter import read_note, write_note  # noqa: E402


@pytest.fixture
def data_root(tmp_path):
    root = tmp_path / "workspace"
    (root / "domains" / "wf").mkdir(parents=True)
    write_note(str(root / ".memory" / "wf" / "notes" / "rollup-current.md"),
               {"id": "project-memory-wf", "summary": "wf 项目模型", "role": "rollup"},
               "## 项目概况\n\n负责 Alpha 线。")
    return root


def _run(data_root, script, *args, stdin=None):
    env = dict(os.environ, CAROLINE_REPO_ROOT=str(data_root), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, os.path.join(_SCRIPTS, script), *args],
                          capture_output=True, text=True, timeout=60, env=env, input=stdin,
                          cwd=str(data_root / "domains" / "wf"))


def _sealed(data_root, name=""):
    return os.path.join(str(data_root), ".memory", "_sealed", name)


def test_read_show_search_list(data_root):
    r = _run(data_root, "mem_read.py", "show", "--id", "project-memory-wf")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("# " + os.path.join("wf", "notes", "rollup-current.md"))
    assert "负责 Alpha 线。" in r.stdout
    r = _run(data_root, "mem_read.py", "search", "alpha", "项目概况")
    assert r.returncode == 0 and r.stdout.startswith("project-memory-wf  (body)  ")
    r = _run(data_root, "mem_read.py", "search", "alpha", "不存在的词")
    assert r.returncode == 0 and r.stdout.strip() == "(无匹配)"
    r = _run(data_root, "mem_read.py", "list", "--tier", "sealed")
    assert r.returncode == 0 and r.stdout.strip() == "(无匹配)"


def test_read_rejects_writes_and_retired_commands(data_root):
    r = _run(data_root, "mem_read.py", "show", "--id", "missing")
    assert r.returncode == 2 and "id 不存在" in r.stderr
    r = _run(data_root, "mem_read.py", "graph", "neighbors", "x")
    assert r.returncode == 2 and "已退役" in r.stderr
    r = _run(data_root, "mem_read.py", "add", "--id", "x")
    assert r.returncode == 2 and "不是读取命令" in r.stderr


@pytest.mark.parametrize("extra", [["--tier", "pinned", "--user-confirmed"],
                                   ["--tier", "fact", "--kind", "fact"],
                                   ["--tier", "sot"], ["--scope", "area"]])
def test_add_retired_tiers_print_notice_and_write_nothing(data_root, extra):
    r = _run(data_root, "mem_add.py", *extra, "--id", "old-tier", "--summary", "摘要", "--body", "正文")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "已退役" in r.stderr
    mem = os.path.join(str(data_root), ".memory")
    assert not os.path.exists(_sealed(data_root))
    assert not os.path.exists(os.path.join(mem, "wf", "sot"))
    for d, _dirs, names in os.walk(mem):
        assert "old-tier.md" not in names


def test_add_update_lint_roundtrip(data_root):
    r = _run(data_root, "mem_add.py", "--tier", "sealed", "--id", "red-line", "--type", "feedback",
             "--summary", "禁止事项", stdin="不得外发 Alpha 的明细。\n")
    assert r.returncode == 0, r.stderr
    fm, body = read_note(_sealed(data_root, "red-line.md"))
    assert fm["tier"] == "sealed" and fm["type"] == "feedback" and body.strip() == "不得外发 Alpha 的明细。"
    r = _run(data_root, "mem_add.py", "--tier", "sealed", "--id", "red-line-2",
             "--summary", "禁止事项", "--body", "重复")
    assert r.returncode == 1 and "疑似重复" in r.stderr
    r = _run(data_root, "mem_add.py", "--tier", "sealed", "--id", "bad", "--summary", "带表情", "--body", "🙂")
    assert r.returncode == 1 and "emoji" in r.stderr
    r = _run(data_root, "mem_update.py", "--id", "red-line", "--body-stdin", stdin="更新后的正文\n")
    assert r.returncode == 0, r.stderr
    assert read_note(_sealed(data_root, "red-line.md"))[1].strip() == "更新后的正文"
    r = _run(data_root, "mem_update.py", "--id", "project-memory-wf", "--body", "改写项目模型")
    assert r.returncode == 2 and "项目模型" in r.stderr
    r = _run(data_root, "mem_read.py", "search", "更新后的正文", "--tier", "sealed")
    assert r.returncode == 0 and r.stdout.startswith("red-line  (body)  ")
    r = _run(data_root, "mem_lint.py")
    assert r.returncode == 0 and "共 1 条" in r.stdout
    write_note(_sealed(data_root, "wrong.md"), {"id": "other"}, "正文")
    r = _run(data_root, "mem_lint.py")
    assert r.returncode == 1 and "与文件名不一致" in r.stderr


def test_verify_is_retired(data_root):
    r = _run(data_root, "mem_verify.py", "--id", "x")
    assert r.returncode == 2 and "已退役" in r.stderr
