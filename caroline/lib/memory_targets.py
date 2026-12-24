"""项目记忆整理用哪个引擎：默认跟随助理当前的引擎与模型，用户可在设置里改选。

记忆引擎不认识会话和引擎适配器，由 ``memory_host`` 把本模块的 ``resolve`` 与 ``generate`` 注入。
每次调用都是独立的一次性文本生成：不续接会话、不写会话归档、不允许工具；材料已内联在提示里。
失败时返回原因，不改用其他引擎或模型——材料发给谁由用户决定。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid

ENGINES = ("claude", "codex", "pi", "antigravity", "freehand")
LABELS = {"claude": "Claude Code", "codex": "Codex", "pi": "Pi",
          "antigravity": "Antigravity", "freehand": "Freehand"}
ERR_KEEP = 500


class TargetError(RuntimeError):
    """无法确定或使用整理引擎；说明会直接显示给用户。"""


class _Run:
    """各引擎支线共用的进程登记接口，这里只用来收尾。"""

    def __init__(self):
        self.cancelled = threading.Event()
        self.proc = None
        self.reason = ""

    def bind(self, proc):
        self.proc = proc

    def unbind(self, _proc):
        self.proc = None

    def cancel(self):
        self.cancelled.set()

    def expired(self, reason):
        self.reason = reason


def adapter():
    """后端进程里已加载的正式会话适配器；命令行等独立进程中没有。

    试用存储的适配器同样叫 shepherd，但没有助理的会话，取到它会误判助理的引擎。
    """
    mod = sys.modules.get("engine_adapters.persist")
    for ad in list(getattr(mod, "_ADAPTERS", ()) or ()):
        if (getattr(ad, "name", "") == "shepherd" and not getattr(ad, "trial", False)
                and callable(getattr(ad, "selected_engine", None))):
            return ad
    return None


def _native_session(sid):
    """统一使用 Shepherd 之前建的主会话仍由原引擎持有；返回 ``(引擎, 模型)``，没有则为 None。"""
    import engine as host
    from workbench import _wb_state_read
    for name in host.GUI_ENGINES:
        try:
            native = host._adapter(name)
        except Exception:
            continue   # 某个引擎不可用时继续找；都找不到由调用方报错
        if sid in native.index:
            saved = (_wb_state_read().get("engine_opts") or {}).get(name) or {}
            return name, str((native.session_options(sid, saved) or {}).get("model") or "")
    return None


def _main_session(ad, ws):
    """助理的主会话；普通工作区没有登记主会话时，取其中最近活动的一段。"""
    import domains
    entry = domains._domain_entry(ws) or {}
    sid = str(entry.get("session") or "")
    if sid:
        return sid, entry
    rows = [(int(((row.get("time") or {}).get("updated")) or 0), key)
            for key, row in list(ad.index.items())
            if isinstance(row, dict) and str(row.get("domain") or "").split(":")[0] == ws
            and not row.get("assistant_parent") and not ad.agent_run_child(key)]
    return (max(rows)[1] if rows else ""), entry


def split(target):
    engine, sep, model = str(target or "").partition(":")
    if not sep or engine not in ENGINES or not model or len(model) > 200 or not model.isprintable():
        raise TargetError("整理引擎的设置无效，请在设置里重新选择")
    return engine, model


def resolve(ws, choice="follow"):
    """返回 ``{engine, model, label}``。``choice`` 为 ``follow`` 或 ``引擎:模型``。"""
    if choice and choice != "follow":
        engine, model = split(choice)
    else:
        ad = adapter()
        if ad is None:
            raise TargetError("Caroline 后端未运行，无法得知助理当前的引擎")
        sid, entry = _main_session(ad, ws)
        if sid and sid not in ad.index:
            native = _native_session(sid)
            if native is None:
                # 不能退回登记的默认引擎：主会话可能正用着另一条连接。
                raise TargetError("找不到助理的主会话，无法得知当前的引擎")
            engine, model = native
        elif sid:
            import managed_text
            engine = ad.selected_engine(sid)
            binding, saved = managed_text.current(ad, sid)
            if saved:
                # 用助理正在用的同一条连接整理，不换成个人账号代发。
                if binding["engine"] != engine:
                    raise TargetError("助理正在切换引擎，请完成一轮对话后再整理")
                return {"engine": engine, "model": saved["model"], "managed": sid,
                        "label": " · ".join((LABELS[engine], saved["alias"], saved["model"]))}
            model = str((ad.session_options(sid, engine=engine) or {}).get("model") or "")
        else:
            engine, model = str(entry.get("engine") or ""), str(entry.get("model") or "")
        if engine not in ENGINES:
            raise TargetError("助理还没有可用的引擎，请先在对话里选择引擎")
        model = model or "default"
    return {"engine": engine, "model": model,
            "label": LABELS[engine] + ("" if model == "default" else " · " + model)}


def choices():
    """设置页可改选的目标：本机已安装的各引擎及其模型。"""
    ad = adapter()
    if ad is None:
        return []
    import cli_path
    installed = [e for e in ENGINES if cli_path.which("agy" if e == "antigravity" else e)]
    out = []
    for engine in installed:
        rows = {row["id"]: row["label"] for row in ad._agent_target_rows((engine,))}
        # 有的引擎不列模型（Claude Code），有的目录稍后才读到（Codex）；默认模型始终可选。
        aliases = {"claude:opus": "Opus", "claude:sonnet": "Sonnet", "claude:haiku": "Haiku"}
        rows = {engine + ":default": "默认模型", **(aliases if engine == "claude" else {}), **rows}
        out += [{"id": key, "engine": engine, "engineLabel": LABELS[engine], "label": label}
                for key, label in rows.items()]
    return out


def generate(target, prompt, system, _state_dir, timeout):
    """一次文本生成。返回 ``(正文或 None, 失败类别, 说明, 用量)``，与记忆引擎的 Pi 通道一致。"""
    try:
        if target.get("managed"):
            text, usage = _managed(target, prompt, system, timeout)
            return (text, "", "", usage) if str(text or "").strip() else (
                None, "engine", f"{target['label']} 没有返回正文", usage)
        # 空的临时目录：即使某个引擎仍会读取当前目录，也碰不到助理资料与本机敏感条目。
        with tempfile.TemporaryDirectory(prefix="caroline-memory-") as scratch:
            text, usage = _RUNNERS[target["engine"]](
                target["model"], prompt, system, os.path.realpath(scratch), timeout)
    except subprocess.TimeoutExpired:
        return None, "timeout", f"{target['label']} 超过 {timeout} 秒未结束", {}
    except Exception as exc:
        return None, "engine", f"{target['label']}：{str(exc) or type(exc).__name__}"[:ERR_KEEP], {}
    if not str(text or "").strip():
        return None, "engine", f"{target['label']} 没有返回正文", usage
    return text, "", "", usage


def _managed(target, prompt, system, timeout):
    import managed_text
    ad = adapter()
    if ad is None:
        raise TargetError("Caroline 后端未运行")
    binding, saved = managed_text.current(ad, target["managed"])
    if not saved or (binding["engine"], saved["model"]) != (target["engine"], target["model"]):
        raise TargetError("助理的模型连接已变化，下次整理时会使用新的连接")
    return managed_text.generate(ad.data_home, target["managed"], binding, saved, prompt, system, timeout, _Run())


def _worker(engine):
    ad = adapter()
    if ad is None:
        raise TargetError("Caroline 后端未运行")
    return ad._worker(engine)


def _binary(name):
    import cli_path
    found = cli_path.which(name)
    if not found:
        raise TargetError(f"未安装 {name}")
    return found


def _env(worker, opts):
    """与该引擎正常回合同源的登录环境，但不带会话身份、应用操控能力和记录请求。"""
    from engine_adapters.recap import _engine_env
    from shepherd.host_env import TURN_CONTEXT_KEYS
    return {key: value for key, value in _engine_env(worker, opts).items()
            if key.upper() not in TURN_CONTEXT_KEYS}


def _claude(model, prompt, system, cwd, timeout):
    import claude_token
    env = claude_token.apply(_env(_worker("claude"), {}), log=claude_token.desk_log)
    return claude_text(_binary("claude"), model, prompt, system, cwd, timeout, env, subprocess.run)


def claude_text(binary, model, prompt, system, cwd, timeout, env, execute):
    cmd = [binary, "-p", "--output-format", "json", "--no-session-persistence",
           "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--system-prompt", system]
    if model != "default":
        cmd += ["--model", model]
    result = execute(cmd, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout, cwd=cwd, env=env)
    try:
        body = json.loads(result.stdout.decode("utf-8"))
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    if result.returncode != 0 or body.get("is_error") or body.get("subtype") != "success":
        detail = str(body.get("result") or "").strip() or result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(detail[-300:] or f"退出码 {result.returncode}")
    raw = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    return body.get("result"), {"input": raw.get("input_tokens"), "output": raw.get("output_tokens"),
                                "cached": raw.get("cache_read_input_tokens"),
                                "cache_write": raw.get("cache_creation_input_tokens")}


def _codex(model, prompt, system, cwd, timeout):
    from codex_appserver import recap_fork
    text = recap_fork("", prompt, cwd=cwd, env=_env(_worker("codex"), {}), binary="codex",
                      timeout=timeout, cancel_run=_Run(), read_only=True, require_ephemeral=True,
                      no_tools=True,
                      fresh={"model": "" if model == "default" else model, "instructions": system})
    return text, {}


def _pi(model, prompt, system, cwd, timeout):
    from memory_engine import project_memory
    from memory_store import _memory_root
    if model == "default":
        rows = (_worker("pi").options_catalog() or {}).get("models") or []
        model = next((str(row.get("id") or "") for row in rows
                      if isinstance(row, dict) and row.get("default")), "")
        if not model or model == "default":
            raise TargetError("Pi 没有默认模型，请在设置里选择一个模型")
    text, reason, detail, usage = project_memory._run_pi(
        _binary("pi"), model, prompt, cwd, system, timeout, project_memory.pi_thinking(_memory_root()))
    if text is None:
        raise RuntimeError(detail or reason)
    return text, usage


def _antigravity(model, prompt, system, cwd, timeout):
    from shepherd import agy_runner
    worker = _worker("antigravity")
    env = _env(worker, {})
    profile = str(env.get(agy_runner.PROFILE_ENV) or "")
    if not profile:
        raise TargetError("找不到 Antigravity 的登录目录")
    run = _Run()
    text = agy_runner.run_sidecar(
        binary=_binary("agy"), profile=profile, cwd=cwd, env=env, system=system, session="",
        history=[], prompt=prompt, timeout=timeout, run=run,
        model="" if model == "default" else model,
        on_timeout=lambda: run.expired(f"超过 {timeout} 秒未结束"))
    if run.reason:
        raise RuntimeError(run.reason)
    return text, {}


def _freehand(model, prompt, system, cwd, timeout):
    from engines.freehand import host_command, host_env
    from shepherd.freehand_pi import bridge_env
    from shepherd.freehand_runner import check_ready
    from shepherd.runner_process import NativeProcess
    worker = _worker("freehand")
    opts = worker.execution_options(worker.normalize_options(
        {"model": "" if model == "default" else model}))
    env = _env(worker, opts)
    pi = opts.get("_freehand_pi")
    data = {"model": opts["model"], "effort": opts.get("effort") or "", "pi": pi,
            "pi_session_id": str(uuid.uuid4()) if pi else None,
            "route": opts["_freehand_route"], "system": system, "text": prompt, "images": [],
            "prefix": [], "suffix": [], "summary": None, "fallback": None, "compact": False,
            "readonly": True, "threshold": int(opts.get("autocompact") or 0)}
    path = os.path.join(cwd, "context.json")
    with open(path, "x", encoding="utf-8") as stream:
        os.chmod(path, 0o600)
        json.dump(data, stream, ensure_ascii=False)
    run = _Run()
    proc = NativeProcess(host_command(shutil.which("freehand")) + [path], cwd=cwd,
                         env=bridge_env(host_env(env), env, data), timeout=timeout,
                         hard_timeout=timeout, cancel_frame={"type": "cancel"}, on_process=run.bind,
                         on_timeout=lambda: run.expired(f"超过 {timeout} 秒未结束"))
    terminal = None
    try:
        stream = proc.events()
        check_ready(next(stream, {}), data, None)
        proc.send({"type": "dispatch"})
        for event in stream:
            if event.get("type") == "terminal":
                terminal = event
    finally:
        proc.close()
    if run.reason:
        raise RuntimeError(run.reason)
    if not terminal or terminal.get("status") != "replied":
        raise RuntimeError("模型请求未完成：" + str((terminal or {}).get("status") or "无结果"))
    return terminal.get("text"), {}


_RUNNERS = {"claude": _claude, "codex": _codex, "pi": _pi,
            "antigravity": _antigravity, "freehand": _freehand}
