"""用会话已选的受管连接（API 服务或企业模型）做一次独立的文本生成。

供后台流水与项目记忆整理使用。材料只发给会话当前使用的同一条连接，不读取原生账号、
不允许工具、不续接会话，也不写会话归档。连接变化或停用时直接报错，不改用其他账号。
"""
import os
from pathlib import Path
import subprocess
import tempfile

# 只带最近的对话正文：流水主要记录刚结束的进展，过长的历史只会增加该连接的用量。
HISTORY_CHARS = 60_000
TURN_CHARS = 12_000
BATCH_TURNS = 8
PI_MAX_TOKENS = 8192


class ManagedTextError(RuntimeError):
    """受管连接无法用于后台生成；说明不含凭证与地址。"""


def current(adapter, sid):
    """返回 ``(绑定, 选择记录)``；会话没有受管连接时选择记录为 None。"""
    selections = (adapter.index.get(sid) or {}).get("model_selections") or {}
    if not selections:
        return None, None
    binding = adapter.service.active(sid)["binding"]
    saved = selections.get((binding or {}).get("engine"))
    if not isinstance(saved, dict) or saved.get("model_source") != "managed":
        raise ManagedTextError("当前引擎没有对应的模型连接，请在模型菜单里重新选择模型")
    return binding, saved


def transcript(adapter, sid, cancelled=None, limit=HISTORY_CHARS):
    """最近若干回合的用户与助手正文；不含工具记录、附件和思考内容。"""
    from shepherd.coordinator import context_floor
    from shepherd.projector import ReadProjector
    from shepherd.source_resolver import SourceResolver
    from shepherd.unified_connector import _managed_history
    service = adapter.service
    state = service.store.load_raw(sid)
    if not state or not state["turns"]:
        return ""
    view = ReadProjector(service.store, SourceResolver([
        service.connector(binding) for binding in state["bindings"].values()])).snapshot(sid)
    blocks, used, end = [], 0, len(state["turns"])
    floor = context_floor(state, settled_view=True)
    while end > floor and used < limit:
        start = max(floor + 1, end - BATCH_TURNS + 1)
        for row in reversed(_managed_history(view.project(sid, start, end, cancelled=cancelled))):
            lines = []
            for item in row["public"]:
                text = item["content"]
                if len(text) > TURN_CHARS:
                    text = text[:TURN_CHARS // 2] + "\n…（中间略）…\n" + text[-TURN_CHARS // 2:]
                lines.append(("用户：" if item["role"] == "user" else "助手：") + text)
            block = "\n\n".join(lines)
            if blocks and used + len(block) > limit:
                return "\n\n".join(reversed(blocks))
            if block:
                blocks.append(block)
                used += len(block)
        end = start - 1
    return "\n\n".join(reversed(blocks))


def generate(data_home, sid, binding, saved, prompt, system, timeout, run):
    """返回 ``(正文, 用量)``。``run`` 提供 ``cancelled``、``bind`` 与 ``unbind``。"""
    from model_registry import default_registry
    dispatch = default_registry(data_home).build_dispatch(
        sid, binding["binding_id"], binding["engine"], saved, allow_tools=False)
    dispatch.verify(binding)
    with tempfile.TemporaryDirectory(prefix="caroline-managed-") as folder:
        root = Path(os.path.realpath(folder))
        home, work = root / "home", root / "work"
        home.mkdir(mode=0o700)
        work.mkdir()
        runner = {"claude": _claude, "codex": _codex, "pi": _pi, "freehand": _pi}[binding["engine"]]
        if dispatch.selection.route.billing == "enterprise":
            with dispatch.open_bridge(root, "", run.cancelled):
                return runner(dispatch, prompt, system, home, work, timeout, run)
        return runner(dispatch, prompt, system, home, work, timeout, run)


def _binary(name):
    import cli_path
    found = cli_path.which(name)
    if not found:
        raise ManagedTextError(f"未安装 {name}")
    return found


def execute(run):
    """与 ``subprocess.run`` 用法相同，但把进程交给 ``run``，新回合到来时可以立即停止。"""
    def call(cmd, *, input, capture_output, timeout, cwd, env):
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              cwd=cwd, env=env, start_new_session=True) as proc:
            run.bind(proc)
            try:
                stdout, stderr = proc.communicate(input, timeout=timeout)
            except BaseException:
                proc.kill()
                proc.wait()
                raise
            finally:
                run.unbind(proc)
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
    return call


def _claude(dispatch, prompt, system, home, work, timeout, run):
    from memory_targets import claude_text
    return claude_text(_binary("claude"), dispatch.model, prompt, system, str(work), timeout,
                       dispatch.environment(home), execute(run))


def _codex(dispatch, prompt, system, home, work, timeout, run):
    from codex_appserver import recap_fork
    dispatch.configure(home)
    text = recap_fork("", prompt, cwd=str(work), env=dispatch.environment(home), binary="codex",
                      timeout=timeout, cancel_run=run, read_only=True, require_ephemeral=True, no_tools=True,
                      fresh={"model": dispatch.model, "provider": dispatch.provider, "instructions": system})
    return text, {}


def _pi(dispatch, prompt, system, home, work, timeout, run):
    from memory_engine import project_memory
    dispatch.configure(home, max_tokens=PI_MAX_TOKENS)
    text, reason, detail, usage = project_memory._run_pi(
        _binary("pi"), dispatch.model_ref, prompt, str(work), system, timeout, clean=False,
        env=dispatch.environment(home), providers=(), execute=execute(run))
    if text is None:
        raise ManagedTextError(detail or reason)
    return text, usage
