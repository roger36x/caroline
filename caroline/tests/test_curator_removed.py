"""规划第四阶段验收第 1 条：全仓运行代码中没有对 curator 模块或 kbkit 的引用。

允许保留的只有三类：
- 状态目录路径 `.curator`（目录不改名，底图游标与调度状态都在里面）；
- 清理旧入口的两处（`caroline prepare` 与 Windows 启动器删除旧版本装下的同名命令）；
- 注释与提示文案里说明“已随 curator 下线”的历史说明。

所以这里按“会被执行的引用”判定：导入语句、模块路径、命令调用、入口文件和安装条目。

Run: python3 -m pytest caroline/tests/test_curator_removed.py
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "caroline" / "lib"
# 运行代码的范围：产品程序、命令入口、随产品分发的技能脚本、发布与检查脚本。
CODE_DIRS = ("caroline/lib", "caroline/bin", ".claude", "scripts", "frontend")
CODE_SUFFIXES = {".py", ".ts", ".mjs", ".js", ".sh", ".cmd", ".json", ".yaml", ".yml", ""}
SKIP_PARTS = {"__pycache__", "node_modules", "vendor", "worktrees"}

# 会被执行的引用。`.curator` 状态目录不在其中。
EXECUTED = [
    re.compile(r"^\s*(from|import)\s+curator\b", re.M),
    re.compile(r"\bcurator\.(cli|state|note|config|index|check|gate|commands)\b"),
    re.compile(r"\brun_curator\b"),
    re.compile(r"\bcurator_main\b"),
    re.compile(r"\bcurator\s+(--root|show|search|list|reindex|gc|journal|graph|add|update|lint)\b"),
    re.compile(r"caroline/(bin|lib)/(curator|kbkit)\b"),
    re.compile(r"-m[\"',\s]+curator\b"),
    re.compile(r"(?<![.\w/-])\.kbkit\b"),
]
# 清理旧入口的两处：只列出要删除的旧命令名。
CLEANUP = {
    "caroline/bin/caroline": re.compile(r"^\s*for _old in curator kbkit; do$", re.M),
    "caroline/lib/desk_launcher.py": re.compile(r'^_RETIRED_TOOLS = \("curator", "kbkit"\)$', re.M),
}


def _code_files():
    for rel in CODE_DIRS:
        base = ROOT / rel
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or SKIP_PARTS & set(path.parts):
                continue
            if path.suffix not in CODE_SUFFIXES or path.stat().st_size > 2_000_000:
                continue
            yield path


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""


def test_no_executed_reference_to_curator_or_kbkit():
    hits = []
    for path in _code_files():
        text = _read(path)
        if "curator" not in text and "kbkit" not in text:
            continue
        for pattern in EXECUTED:
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                hits.append(f"{path.relative_to(ROOT)}:{line}: {match.group(0).strip()}")
    assert hits == [], "\n".join(hits)


def test_kbkit_is_named_only_where_old_entries_are_removed():
    named = []
    for path in _code_files():
        text = _read(path)
        if "kbkit" not in text:
            continue
        rel = str(path.relative_to(ROOT))
        rest = CLEANUP[rel].sub("", text) if rel in CLEANUP else text
        if "kbkit" in rest:
            named.append(rel)
    assert named == []
    for rel, pattern in CLEANUP.items():
        assert pattern.search(_read(ROOT / rel)), rel


def test_curator_sources_entries_and_seeds_are_gone():
    for rel in ("caroline/lib/curator", "caroline/bin/curator", "caroline/bin/kbkit",
                "caroline/lib/memory_engine/seeds", "scripts/graph_candidates.py",
                "common/sot-schema.md", ".claude/skills/knowledge",
                "caroline/tests/test_curator_cli.py"):
        assert not (ROOT / rel).exists(), rel


def test_curator_cannot_be_imported_and_memory_engine_still_loads():
    """模块已不存在；记忆引擎及其宿主侧调用方在没有它的情况下照常导入。"""
    code = (
        "import importlib.util, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "assert importlib.util.find_spec('curator') is None, 'curator 仍可导入'\n"
        "import memory_engine\n"
        "from memory_engine import (commands, frontmatter, gate, journal, layout,\n"
        "                           project_memory, scheduler, store)\n"
        "from memory_engine import cli\n"
        "import agents_status, memory_inputs\n"
        "assert not [m for m in sys.modules if m == 'curator' or m.startswith('curator.')]\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = subprocess.run([sys.executable, "-c", code, str(LIB)], capture_output=True, text=True,
                       timeout=120, env=env, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr[-1500:]


def test_tool_lists_no_longer_install_the_retired_commands():
    launcher = _read(LIB / "desk_launcher.py")
    tools = re.search(r"^TOOLS = \((.*?)\)$", launcher, re.M | re.S).group(1)
    assert "curator" not in tools and "kbkit" not in tools
    assert '_PYTHON_MODULE_TOOLS = {"shepherd": "shepherd.cli"}' in launcher
    script = _read(ROOT / "caroline" / "bin" / "caroline")
    loop = re.search(r"^\s*for _tool in (.*?); do$", script, re.M).group(1).split()
    assert "caroline-events" in loop
    assert "curator" not in loop and "kbkit" not in loop


def test_state_directory_keeps_its_name():
    sys.path.insert(0, str(LIB))
    from memory_engine import layout
    assert layout.state_dir("/x/.memory", "project-memory") == os.path.join(
        "/x/.memory", ".curator", "project-memory")


def test_prepare_removes_only_old_links_that_point_into_the_product(tmp_path):
    """`caroline prepare` 的清理段：只删指向 caroline/bin 的旧软链，同名的其他文件不动。"""
    script = _read(ROOT / "caroline" / "bin" / "caroline")
    start = script.index("    _stale=0\n")
    end = script.index('    [ "$_stale" = 1 ] || echo "  ok"\n', start)
    block = script[start:end]
    assert "rm -f" in block and "curator kbkit" in block
    home = tmp_path / "home"
    local_bin = home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    product = tmp_path / "product" / "caroline" / "bin"
    product.mkdir(parents=True)
    other = tmp_path / "other" / "bin"
    other.mkdir(parents=True)
    (other / "kbkit").write_text("#!/bin/sh\n", encoding="utf-8")
    os.symlink(product / "curator", local_bin / "curator")      # 旧版本装的，目标已不存在
    os.symlink(other / "kbkit", local_bin / "kbkit")            # 用户自己的同名命令
    (local_bin / "shepherd").write_text("keep\n", encoding="utf-8")
    env = dict(os.environ, HOME=str(home))
    r = subprocess.run(["bash", "-c", block], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert not os.path.lexists(local_bin / "curator")
    assert os.path.islink(local_bin / "kbkit")
    assert (local_bin / "shepherd").read_text(encoding="utf-8") == "keep\n"
    # 重复执行不报错
    assert subprocess.run(["bash", "-c", block], env=env, timeout=30).returncode == 0


def test_windows_launcher_removes_only_generated_entries(tmp_path, monkeypatch):
    sys.path.insert(0, str(LIB))
    import desk_launcher
    monkeypatch.setattr(desk_launcher, "LOCAL_BIN", str(tmp_path))
    generated_sh = "#!/bin/sh\n# Caroline 生成的入口；重新运行 caroline prepare 会覆盖。\nexec x\n"
    generated_cmd = '@echo off\r\nrem Generated by Caroline; rerun "caroline prepare" to refresh.\r\n'
    (tmp_path / "curator").write_text(generated_sh, encoding="utf-8")
    (tmp_path / "curator.cmd").write_text(generated_cmd, encoding="utf-8")
    (tmp_path / "kbkit").write_text("#!/bin/sh\n# 用户自己的脚本\n", encoding="utf-8")
    (tmp_path / "kbkit.cmd").write_text(generated_cmd, encoding="utf-8")
    (tmp_path / "shepherd").write_text(generated_sh, encoding="utf-8")
    desk_launcher._remove_retired_shims()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["kbkit", "shepherd"]
