"""项目记忆整理默认跟随助理当前引擎，可在设置里改选；失败按助理隔离，不自动换引擎。"""
import json
import os
import sys
import types

import pytest

import memory_targets
from memory_engine import project_memory as pm
from memory_engine.providers import Host

GOOD = "## 项目概况\n\n合成内容。\n\n## 待你处理\n\n## 当前进展与风险\n\n合成内容。\n\n## 已定方案与长期约束\n\n- 合成约束。\n"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for prefix in ("MEMORY_ENGINE_", "CAROLINE_"):
        for key in ("CMD", "PI_MODELS", "PI_THINKING"):
            monkeypatch.delenv(prefix + key, raising=False)


def _channel(mem_root, value):
    path = os.path.join(pm._state_dir(mem_root), pm.CHANNEL_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f)
    return path


def _host(tmp_path, mem_root, broken=(), calls=None):
    calls = calls if calls is not None else []

    def target(ws, choice):
        calls.append((ws, choice))
        return {"engine": "antigravity", "model": "m", "label": "Antigravity · m", "ws": ws}

    def generate(tgt, _prompt, _system, _dir, _timeout):
        if tgt["ws"] in broken:
            return None, "engine", "Antigravity：未登录", {}
        return "ok", "", "", {}

    return Host(repo_root=str(tmp_path), mem_root=mem_root, text_target=target, text_generate=generate)


def _item(fingerprint="f1", staging=""):
    return {"fingerprint": fingerprint, "staging": staging}


def test_choice_order(tmp_path, mem_root, monkeypatch):
    host = _host(tmp_path, mem_root)
    assert pm.host_choice(host) == "follow"                       # 新装：跟随助理
    _channel(mem_root, {"pi_models": ["a/b"], "thinking": "low"})
    assert pm.host_choice(host) == ""                             # 已有自定义列表的用户不受影响
    pm.set_target(mem_root, "codex:gpt-x")
    assert pm.host_choice(host) == "codex:gpt-x"
    assert pm.pi_models(mem_root) == (["a/b"], "")                # 不改动用户自己写的列表
    pm.set_target(mem_root, "custom")
    assert pm.host_choice(host) == ""
    pm.set_target(mem_root, "follow")
    assert pm.host_choice(host) == "follow"
    monkeypatch.setenv("MEMORY_ENGINE_CMD", "x")
    assert pm.host_choice(host) == ""


def test_plain_host_keeps_the_local_claude_command(tmp_path, mem_root):
    assert pm.host_choice(Host(repo_root=str(tmp_path), mem_root=mem_root)) == ""


def test_broken_channel_file_is_reported_not_bypassed(tmp_path, mem_root):
    path = _channel(mem_root, {})
    with open(path, "w", encoding="utf-8") as f:
        f.write("{")
    ok, reason, detail = pm.run_engine(_host(tmp_path, mem_root), [("demo", _item())])
    assert (ok, reason) == (False, "config") and "无法解析" in detail


def test_one_broken_engine_does_not_stop_other_assistants(tmp_path, mem_root, monkeypatch):
    host = _host(tmp_path, mem_root, broken=("bad",))
    monkeypatch.setattr(pm, "candidates", lambda *_a, **_k: [("bad", _item()), ("good", _item())])
    monkeypatch.setattr(pm, "source_fingerprint", lambda *_a, **_k: "done")

    def run(h, items):
        ws, item = items[0]
        out = h.text_generate(h.text_target(ws, "follow"), "", "", "", 1)
        item["target"] = "Antigravity · m"
        return (True, "", "") if out[0] else (False, out[1], out[2])

    monkeypatch.setattr(pm, "run_engine", run)
    line = pm.refresh(host)
    assert "已更新 1 个工作区（good）" in line and "bad（engine）" in line
    state = pm.load_state(pm.state_path(mem_root))
    assert state["fails"] == 0 and "good" in state["last_run_ws"]
    assert set(state["workspace_errors"]) == {"bad"}
    shown = pm.failure(mem_root, "bad")
    assert shown["detail"] == "Antigravity：未登录" and shown["target"] == "Antigravity · m"
    assert pm.failure(mem_root, "good") is None


def test_old_global_stop_does_not_block_the_new_channel(tmp_path, mem_root, monkeypatch):
    """旧版本已因 Claude 未登录停机的机器，更新后应自动恢复。"""
    pm.save_state(pm.state_path(mem_root), {"fails": 3, "last_error": {"ts": 1, "reason": "no-sentinel"}})
    monkeypatch.setattr(pm, "candidates", lambda *_a, **_k: [("demo", _item())])
    monkeypatch.setattr(pm, "source_fingerprint", lambda *_a, **_k: "done")
    monkeypatch.setattr(pm, "run_engine", lambda *_a: (True, "", ""))
    assert "已更新 1 个工作区" in pm.refresh(_host(tmp_path, mem_root))


def test_engine_failures_pause_then_retry_later_and_on_request(mem_root):
    now = 1_000_000
    row = {"fails": 3, "fingerprint": "f1", "reason": "engine", "ts": now - 60}
    assert pm._paused(row, _item(), now)
    assert not pm._paused(row, _item("f2"), now)
    assert not pm._paused({**row, "ts": now - pm.ENGINE_RETRY_S}, _item(), now)
    assert pm._paused({**row, "reason": "invalid-output", "ts": 0}, _item(), now)
    pm.save_state(pm.state_path(mem_root), {"fails": 3, "workspace_errors": {"demo": row}})
    pm.clear_failures(mem_root)
    state = pm.load_state(pm.state_path(mem_root))
    assert state["fails"] == 0 and not state.get("workspace_errors")


def test_generated_text_is_validated_and_installed(tmp_path, mem_root, monkeypatch):
    host = _host(tmp_path, mem_root)
    seen = {}

    def generate(tgt, prompt, _system, _dir, _timeout):
        seen["prompt"] = prompt
        return f"---\nid: project-memory-{tgt['ws']}\nsummary: 合成\npending_decisions: 0\npending_actions: 0\n---\n\n" + GOOD, "", "", {}

    host.text_generate = generate
    monkeypatch.setattr(pm, "build_inline_prompt", lambda *_a, **_k: "合成材料")
    monkeypatch.setattr(pm, "_validate", lambda *_a: (True, ""))
    monkeypatch.setattr(pm, "_stamp", lambda *_a: None)
    staging = str(tmp_path / "staging" / "x.md")
    ok, reason, detail = pm.run_engine(host, [("demo", _item(staging=staging))])
    assert ok, (reason, detail)
    assert seen["prompt"] == "合成材料"
    with open(pm.model_path(mem_root, "demo"), encoding="utf-8") as f:
        assert "合成约束" in f.read()
    assert not os.path.exists(staging)


class _Adapter:
    name = "shepherd"

    def __init__(self, **row):
        self.index = {"s1": {"domain": "demo", **row}}

    def agent_run_child(self, _sid):
        return False

    def selected_engine(self, _sid):
        return "antigravity"

    def session_options(self, _sid, engine=None):
        return {"model": "gemini-x"}


def _resolve_with(monkeypatch, ad):
    monkeypatch.setattr(memory_targets, "adapter", lambda: ad)
    monkeypatch.setitem(sys.modules, "domains",
                        types.SimpleNamespace(_domain_entry=lambda _ws: {"session": "s1"}))


def test_follow_uses_the_assistants_selected_engine(monkeypatch):
    _resolve_with(monkeypatch, _Adapter())
    assert memory_targets.resolve("demo") == {
        "engine": "antigravity", "model": "gemini-x", "label": "Antigravity · gemini-x"}
    assert memory_targets.resolve("demo", "pi:a/b:c")["model"] == "a/b:c"


def test_managed_connection_is_refused_instead_of_rerouted(monkeypatch):
    _resolve_with(monkeypatch, _Adapter(model_selections={"antigravity": {"model": "m"}}))
    with pytest.raises(memory_targets.TargetError, match="受管连接"):
        memory_targets.resolve("demo")


@pytest.mark.parametrize("bad", ["", "claude", "claude:", "other:m", "pi:a\nb"])
def test_invalid_target_is_rejected(bad):
    with pytest.raises(memory_targets.TargetError):
        memory_targets.split(bad)


def test_engine_error_is_returned_with_its_label(monkeypatch):
    def boom(*_a):
        raise RuntimeError("未登录")
    monkeypatch.setitem(memory_targets._RUNNERS, "codex", boom)
    out = memory_targets.generate({"engine": "codex", "model": "default", "label": "Codex"}, "p", "s", "", 1)
    assert out == (None, "engine", "Codex：未登录", {})
