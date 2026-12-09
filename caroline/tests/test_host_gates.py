"""规划第四阶段验收第 2 条：写入拦截与归档回读拦截在 Claude、Codex、Cursor、Pi 四个宿主下一致。

写入拦截：直接改 `_sealed`；受管会话（带 CAROLINE_RECAP_REQUEST_PATH）直接写 journal。
归档回读拦截：`live-request-context-*.txt`；超过 32,768 字节的适配器归档整份读回。
另核对：笔记直接读取拦截已删除，读 notes 下的笔记四个宿主都放行。

Claude、Codex、Cursor 的钩子是独立脚本，按各自的输入输出约定起子进程；Pi 的规则写在
`pi_gate.ts`，用 node 加载后调用其中的 `protectedReason`。

Run: python3 -m pytest caroline/tests/test_host_gates.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / ".claude" / "skills" / "memory" / "scripts"
PI_GATE = ROOT / "caroline" / "lib" / "engine_adapters" / "pi_gate.ts"
HOSTS = ("claude", "codex", "cursor", "pi")

_PI_STUB = """export const getDocsPath = () => "docs";
export const getExamplesPath = () => "examples";
export const getReadmePath = () => "README.md";
"""
_PI_DRIVER = """import { protectedReason } from "./pi_gate.ts";
const cases = JSON.parse(process.argv[2]);
const out = cases.map((c) => protectedReason(c.tool, c.input, c.cwd) || "");
process.stdout.write(JSON.stringify(out));
"""


def _node():
    node = shutil.which("node")
    if not node:
        return None
    try:
        ver = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20).stdout
        major, minor = (int(x) for x in ver.strip().lstrip("v").split(".")[:2])
    except Exception:
        return None
    # 直接加载 .ts 需要内置的类型剥离（22.18 起默认开启）。
    return node if (major, minor) >= (22, 18) else None


@pytest.fixture(scope="module")
def box():
    base = Path(tempfile.mkdtemp(prefix="host-gates-")).resolve()
    ctx = base / "data" / "adapter" / "coordinated" / "context" / "s1"
    (ctx / "request-contexts").mkdir(parents=True)
    (ctx / "tool-results").mkdir(parents=True)
    snapshot = ctx / "request-contexts" / "live-request-context-ab12.txt"
    snapshot.write_text("x" * 10, encoding="utf-8")
    big = ctx / "tool-results" / "r-big.txt"
    big.write_text("x" * 40000, encoding="utf-8")
    small = ctx / "tool-results" / "r-small.txt"
    small.write_text("x" * 100, encoding="utf-8")
    work = base / "work"
    (work / ".memory" / "_sealed").mkdir(parents=True)
    (work / ".memory" / "wf" / "journal").mkdir(parents=True)
    (work / ".memory" / "wf" / "notes").mkdir(parents=True)
    note = work / ".memory" / "wf" / "notes" / "rollup-current.md"
    note.write_text("---\nid: x\n---\n\n正文\n", encoding="utf-8")
    # 旧的笔记直接读取拦截靠向上找到 ontology.yaml 触发；留一份以证明它不再起作用。
    (work / ".memory" / "ontology.yaml").write_text("bands: {}\n", encoding="utf-8")
    pi_dir = base / "pi"
    stub = pi_dir / "node_modules" / "@earendil-works" / "pi-coding-agent"
    stub.mkdir(parents=True)
    (stub / "package.json").write_text(
        json.dumps({"name": "@earendil-works/pi-coding-agent", "type": "module",
                    "exports": "./index.js"}), encoding="utf-8")
    (stub / "index.js").write_text(_PI_STUB, encoding="utf-8")
    shutil.copy(PI_GATE, pi_dir / "pi_gate.ts")
    (pi_dir / "driver.mjs").write_text(_PI_DRIVER, encoding="utf-8")
    yield {"base": base, "work": work, "snapshot": snapshot, "big": big, "small": small,
           "note": note, "pi_dir": pi_dir,
           "sealed": work / ".memory" / "_sealed" / "a.md",
           "journal": work / ".memory" / "wf" / "journal" / "journal.md"}
    shutil.rmtree(base, ignore_errors=True)


def _env(managed):
    env = {k: v for k, v in os.environ.items()
           if k not in ("CAROLINE_RECAP_REQUEST_PATH", "CAROLINE_PROMPT_LOCALE")}
    if managed:
        env["CAROLINE_RECAP_REQUEST_PATH"] = os.path.join(tempfile.gettempdir(), "recap-request")
    return env


def _script(name, payload, managed):
    r = subprocess.run([sys.executable, str(SCRIPTS / name)], input=json.dumps(payload),
                       env=_env(managed), text=True, capture_output=True, timeout=30,
                       encoding="utf-8")
    return r.stdout, r.stderr


def _claude(box, kind, target, managed, **extra):
    cwd = str(box["work"])
    if kind == "write":
        out, _ = _script("mem_gate_hook.py", {"tool_name": "Write", "cwd": cwd,
                                               "tool_input": {"file_path": str(target)}}, managed)
    elif kind == "read":
        out, _ = _script("archive_read_hook.py", {"tool_name": "Read", "cwd": cwd,
                                                   "tool_input": dict(file_path=str(target), **extra)},
                         managed)
    else:
        out, _ = _script("claude_bash_gate.py", {"tool_name": "Bash", "cwd": cwd,
                                                  "tool_input": {"command": target}}, managed)
    if not out.strip():
        return ""
    decision = json.loads(out)["hookSpecificOutput"]
    return decision["permissionDecisionReason"] if decision["permissionDecision"] == "deny" else ""


def _codex(box, kind, target, managed, **extra):
    cwd = str(box["work"])
    if kind == "write":
        payload = {"tool_name": "apply_patch", "cwd": cwd, "tool_input": {
            "command": f"*** Begin Patch\n*** Update File: {target}\n*** End Patch"}}
    elif kind == "read":
        # Codex 没有单独的读工具，读文件经 shell。带区间的读法用 head 表示。
        cmd = ("head -20 " if extra else "cat ") + str(target)
        payload = {"tool_name": "Bash", "cwd": cwd, "tool_input": {"command": cmd}}
    else:
        payload = {"tool_name": "Bash", "cwd": cwd, "tool_input": {"command": target}}
    # 全量测试进程会装 SIGCHLD 收割器，子进程的退出码可能被洗成 0；按拒绝正文判定。
    return _script("codex_gate.py", payload, managed)[1].strip()


def _cursor(box, kind, target, managed, **extra):
    cwd = str(box["work"])
    if kind == "write":
        payload = {"tool_name": "Write", "cwd": cwd, "tool_input": {"file_path": str(target)}}
    elif kind == "read":
        payload = {"tool_name": "Read", "cwd": cwd,
                   "tool_input": dict(file_path=str(target), **extra)}
        if extra:
            # Cursor 的读文件事件不带区间参数；带区间的读法同样用 head 表示。
            payload = {"hook_event_name": "beforeShellExecution", "cwd": cwd,
                       "command": "head -20 " + str(target)}
    else:
        payload = {"hook_event_name": "beforeShellExecution", "cwd": cwd, "command": target}
    out, _ = _script("cursor_gate.py", payload, managed)
    got = json.loads(out)
    return got.get("agent_message", "deny") if got["permission"] == "deny" else ""


def _pi(box, kind, target, managed, **extra):
    node = _node()
    if not node:
        pytest.skip("需要 node 22.18 以上才能直接加载 pi_gate.ts")
    cwd = str(box["work"])
    if kind == "write":
        case = {"tool": "write", "input": {"path": str(target)}, "cwd": cwd}
    elif kind == "read":
        case = {"tool": "read", "input": dict(path=str(target), **extra), "cwd": cwd}
    else:
        case = {"tool": "bash", "input": {"command": target}, "cwd": cwd}
    r = subprocess.run([node, "driver.mjs", json.dumps([case])], cwd=str(box["pi_dir"]),
                       env=_env(managed), text=True, capture_output=True, timeout=60,
                       encoding="utf-8")
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)[0]


_CALL = {"claude": _claude, "codex": _codex, "cursor": _cursor, "pi": _pi}


@pytest.mark.parametrize("host", HOSTS)
def test_direct_write_to_sealed_is_denied(box, host):
    assert "_sealed" in _CALL[host](box, "write", box["sealed"], False)
    assert _CALL[host](box, "bash", f"echo x > {box['sealed']}", False)
    # 相对路径同样拦截
    assert _CALL[host](box, "bash", "echo x >> .memory/_sealed/a.md", False)


@pytest.mark.parametrize("host", HOSTS)
def test_managed_session_cannot_write_journal(box, host):
    assert "journal_append.py --request" in _CALL[host](box, "write", box["journal"], True)
    assert "journal_append.py --request" in _CALL[host](
        box, "bash", f"echo x >> {box['journal']}", True)


@pytest.mark.parametrize("host", HOSTS)
def test_unmanaged_environment_may_write_journal(box, host):
    assert _CALL[host](box, "write", box["journal"], False) == ""
    assert _CALL[host](box, "bash", f"echo x >> {box['journal']}", False) == ""


@pytest.mark.parametrize("host", HOSTS)
def test_request_snapshot_read_is_denied(box, host):
    assert _CALL[host](box, "read", box["snapshot"], False)
    assert _CALL[host](box, "bash", f"head -5 {box['snapshot']}", False)
    assert _CALL[host](box, "bash", f"wc -l < {box['snapshot']}", False)


@pytest.mark.parametrize("host", HOSTS)
def test_snapshot_read_with_valued_options_is_denied(box, host):
    """选项带独立取值、快照不是第一个操作数、路径带引号时，同样拦截。"""
    snap = box["snapshot"]
    for cmd in (f"head -n 5 {snap}", f"tail -c 100 {snap}", f"head -n 5 -- {snap}",
                f"cat {box['small']} {snap}", f'head -n 5 "{snap}"',
                f"cat {box['small']} 2>/dev/null; tail -n 3 {snap} | wc -l"):
        assert _CALL[host](box, "bash", cmd, False), cmd


@pytest.mark.parametrize("host", HOSTS)
def test_later_operands_and_length_limits_on_archives(box, host):
    big, small = box["big"], box["small"]
    assert "40000" in _CALL[host](box, "bash", f"cat {small} {big}", False)
    assert "40000" in _CALL[host](box, "bash", f"cat -n {big} > /tmp/out.txt", False)
    # 带长度上限或自带截断的读法是定位读，放行。
    for cmd in (f"xxd -l 64 {big}", f"od -N 64 {big}", f"head -n 5 {big}",
                f"tail -c 200 {big}", f"grep -n x {big} | head -n 5"):
        assert _CALL[host](box, "bash", cmd, False) == "", cmd


@pytest.mark.parametrize("host", HOSTS)
def test_whole_read_of_large_archive_is_denied(box, host):
    reason = _CALL[host](box, "read", box["big"], False)
    assert "40000" in reason
    assert "40000" in _CALL[host](box, "bash", f"cat {box['big']}", False)


@pytest.mark.parametrize("host", HOSTS)
def test_ranged_or_small_archive_read_is_allowed(box, host):
    assert _CALL[host](box, "read", box["big"], False, offset=1, limit=20) == ""
    assert _CALL[host](box, "read", box["small"], False) == ""
    assert _CALL[host](box, "bash", f"head -20 {box['big']}", False) == ""
    assert _CALL[host](box, "bash", f"cat {box['small']}", False) == ""


@pytest.mark.parametrize("host", HOSTS)
def test_note_read_gate_is_gone(box, host):
    """笔记直接读取拦截已删除：实例根有 ontology.yaml 时，读 notes 下的笔记也放行。"""
    assert _CALL[host](box, "read", box["note"], False) == ""
    assert _CALL[host](box, "bash", f"cat {box['note']}", False) == ""


@pytest.mark.parametrize("host", HOSTS)
def test_notes_write_is_not_gated(box, host):
    assert _CALL[host](box, "write", box["note"], False) == ""


def test_pi_rules_match_the_engine_patterns():
    sys.path.insert(0, str(ROOT / "caroline" / "lib"))
    from memory_engine import gate
    source = PI_GATE.read_text(encoding="utf-8")
    assert gate.check_js_sync(source)
    assert gate.check_js_snapshot_sync(source)
    assert gate.JOURNAL_PATTERN.replace("/", "\\/").replace("[^\\/]", "[^/]") in source
    assert str(gate.ARCHIVE_BULK_BYTES // 1024) + " * 1024" in source


def test_pi_operand_parser_matches_the_engine():
    """Pi 扩展自带一份读操作数解析；逐条与引擎的结果比对，防止两侧漂移。"""
    node = _node()
    if not node:
        pytest.skip("需要 node 22.18 以上才能直接加载 pi_gate.ts")
    sys.path.insert(0, str(ROOT / "caroline" / "lib"))
    from memory_engine import gate
    commands = [
        "head -n 5 /a/b.txt", "cat a.txt 'b c.txt' > out x", "cat -- -n.txt; tail -c 3 z | head",
        "xxd -l 64 big", "od -N64 big", "xxd -len 8 big", "cat big 2>/dev/null", "cat big 2> err x",
        "echo concat x", "mycat x; /bin/cat y", "cat <in", 'nl "a b" - c', "less\tq",
        "(cat a) && bat -p b\nmore c", "cat", "tail -f log >>out",
    ]
    with tempfile.TemporaryDirectory(prefix="pi-operands-") as tmp:
        tmp = Path(tmp)
        stub = tmp / "node_modules" / "@earendil-works" / "pi-coding-agent"
        stub.mkdir(parents=True)
        (stub / "package.json").write_text(
            json.dumps({"name": "@earendil-works/pi-coding-agent", "type": "module",
                        "exports": "./index.js"}), encoding="utf-8")
        (stub / "index.js").write_text(_PI_STUB, encoding="utf-8")
        shutil.copy(PI_GATE, tmp / "pi_gate.ts")
        (tmp / "operands.mjs").write_text(
            'import { shellReadOperands } from "./pi_gate.ts";\n'
            "const cmds = JSON.parse(process.argv[2]);\n"
            "console.log(JSON.stringify(cmds.map((c) => "
            "[shellReadOperands(c), shellReadOperands(c, true)])));\n", encoding="utf-8")
        r = subprocess.run([node, "operands.mjs", json.dumps(commands)], cwd=str(tmp),
                           env=_env(False), text=True, capture_output=True, timeout=60,
                           encoding="utf-8")
    assert r.returncode == 0, r.stderr[-800:]
    got = json.loads(r.stdout)
    for cmd, (plain, bulk) in zip(commands, got):
        assert plain == gate.shell_read_operands(cmd), cmd
        assert bulk == gate.shell_read_operands(cmd, bulk=True), cmd
    assert gate.shell_read_operands("head -n 5 /a/b.txt") == ["5", "/a/b.txt"]
    assert gate.shell_read_operands("xxd -l 64 big", bulk=True) == []


def test_claude_settings_point_at_existing_hooks():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    commands = [h["command"] for entry in settings["hooks"]["PreToolUse"] for h in entry["hooks"]]
    assert len(commands) == 3
    for command in commands:
        rel = command.split("$CLAUDE_PROJECT_DIR/")[1].rstrip('"')
        assert (ROOT / rel).is_file(), rel
    assert not (ROOT / ".claude" / "skills" / "knowledge").exists()
