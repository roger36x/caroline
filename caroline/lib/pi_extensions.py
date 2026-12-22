"""Single Caroline-owned provider entry for Pi runtime, probes, recap and control RPC.

The aggregate registers only release-controlled providers. Individual providers remain inert
until their own non-secret setup/configuration is ready. Pi's own user/project extension
discovery stays disabled; the only other provider source is the local provider directory
below, which the machine owner fills by hand and which never ships with Caroline.
"""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import oscompat  # noqa: F401  Windows 上补齐 POSIX 语义(os.getuid 等)
import pi_subagents


LOCAL_PROVIDER_DIR_NAME = "pi-providers"
_LOCAL_PROVIDER_REPORTED = set()


# Source classification is host-owned. A user extension cannot declare itself
# an enterprise service via a display name or an OpenAI-compatible endpoint.
ENTERPRISE_PROVIDERS = {
}

# Setup steps shown when a provider reports that it is missing or signed out.
ENTERPRISE_HELP = {
}


# Only the reviewed extension is classified. No extension code, endpoint or
# credentials are bundled; a changed local file stays a native provider.
LOCAL_ENTERPRISE_PROVIDERS = {
}


def _matches_local_extension(path, digest):
    import hashlib
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not _owner_only_writable(info) or info.st_size > 262144:
            return False
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                return False
            return hashlib.sha256(stream.read(262145)).hexdigest() == digest
    except OSError:
        return False


def enterprise_providers():
    """Allow only bundled providers without overrides and reviewed local extensions."""
    if sys.platform not in ('darwin', 'linux'):
        return {}
    loaded, _ = local_provider_extensions()
    paths = {Path(path).name: Path(path) for path in loaded}
    providers = {key: (name, auth) for key, (name, auth, flag, override) in ENTERPRISE_PROVIDERS.items()
                 if override not in paths and os.environ.get(flag) != '0'}
    for key, (filename, auth, digest) in LOCAL_ENTERPRISE_PROVIDERS.items():
        if filename in paths and _matches_local_extension(paths[filename], digest):
            providers[key] = (key, auth)
    return providers


def local_provider_dir():
    """本机私有 Provider 扩展目录；位于数据目录，不随发行包分发，也不进仓库。"""
    data = os.environ.get("CAROLINE_DATA_HOME") or os.path.expanduser("~/.local/share/caroline/data")
    return Path(data) / LOCAL_PROVIDER_DIR_NAME


def _owner_only_writable(info):
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return False
    return not (info.st_mode & (stat.S_IWGRP | stat.S_IWOTH))


def local_provider_extensions(directory=None):
    """返回 (可加载的扩展, 被拒绝的条目及原因)。

    只取目录顶层的 *.ts 普通文件；子目录留给扩展自己的配置与辅助脚本。
    目录和文件必须属于当前用户且不可被组或其他用户写入，符号链接一律拒绝，
    以免他人或其他程序借此向每个 Pi 进程注入代码。
    """
    root = Path(directory) if directory is not None else local_provider_dir()
    try:
        info = os.lstat(root)
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [(str(root), "无法读取：%s" % exc.__class__.__name__)]
    if not stat.S_ISDIR(info.st_mode):
        return [], [(str(root), "不是目录")]
    if not _owner_only_writable(info):
        return [], [(str(root), "目录不属于当前用户或可被他人写入")]
    loaded, rejected = [], []
    for path in sorted(root.glob("*.ts")):
        try:
            entry = os.lstat(path)
        except OSError as exc:
            rejected.append((str(path), "无法读取：%s" % exc.__class__.__name__))
            continue
        if not stat.S_ISREG(entry.st_mode):
            rejected.append((str(path), "不是普通文件（含符号链接）"))
        elif not _owner_only_writable(entry):
            rejected.append((str(path), "文件不属于当前用户或可被他人写入"))
        else:
            loaded.append(str(path))
    return loaded, rejected


def _report_local_providers(loaded, rejected):
    key = (tuple(loaded), tuple(rejected))
    if key in _LOCAL_PROVIDER_REPORTED:
        return
    _LOCAL_PROVIDER_REPORTED.add(key)
    for path in loaded:
        print("[pi] 加载本机 Provider 扩展：%s" % path, file=sys.stderr, flush=True)
    for path, reason in rejected:
        print("[pi] 拒绝本机 Provider 扩展：%s（%s）" % (path, reason), file=sys.stderr, flush=True)


def provider_extension_args():
    args = ["--extension", str(Path(__file__).resolve().parent / "engine_adapters" / "pi_providers.ts")]
    loaded, rejected = local_provider_extensions()
    _report_local_providers(loaded, rejected)
    for path in loaded:
        args += ["--extension", path]
    return args


def prompt_isolation_args():
    """只让 Caroline 管理项目规则和技能发现，不采用 Pi 自动发现的同类内容。"""
    return ["--no-skills", "--no-context-files"]


def enforce_prompt_isolation(args):
    """移除显式技能路径，并确保所有 Pi 启动方式关闭自动提示来源。"""
    source = list(args or [])
    out = []
    index = 0
    while index < len(source):
        arg = source[index]
        if arg == "--skill":
            index += 2
            continue
        if str(arg).startswith("--skill="):
            index += 1
            continue
        out.append(arg)
        index += 1
    insert_at = out.index("--") if "--" in out else len(out)
    for flag in prompt_isolation_args():
        if flag not in out:
            out.insert(insert_at, flag)
            insert_at += 1
    return out


def appended_system_prompts(args):
    """返回最终 argv 中按出现顺序追加的系统提示正文。"""
    source = list(args or [])
    values = []
    index = 0
    while index < len(source):
        arg = str(source[index])
        if arg == "--append-system-prompt" and index + 1 < len(source):
            values.append(str(source[index + 1]))
            index += 2
            continue
        if arg.startswith("--append-system-prompt="):
            values.append(arg.split("=", 1)[1])
        index += 1
    return values


def append_system_prompt_if_missing(args, text):
    """追加缺失的系统正文；已有正文包含该段时不重复。"""
    out = list(args or [])
    text = str(text or "").strip()
    if not text or any(text in value for value in appended_system_prompts(out)):
        return out
    insert_at = out.index("--") if "--" in out else len(out)
    out[insert_at:insert_at] = ["--append-system-prompt", text]
    return out


def enforce_session_path(args, path):
    """移除冲突的会话选择参数，并固定到指定 Pi 会话文件。"""
    source = list(args or [])
    with_value = {"--session", "--session-id", "--fork"}
    standalone = {"--continue", "-c", "--resume", "-r", "--no-session"}
    out = []
    index = 0
    while index < len(source):
        arg = str(source[index])
        if arg in with_value:
            index += 2
            continue
        if any(arg.startswith(flag + "=") for flag in with_value) or arg in standalone:
            index += 1
            continue
        out.append(source[index])
        index += 1
    insert_at = out.index("--") if "--" in out else len(out)
    out[insert_at:insert_at] = ["--session", str(path)]
    return out


def subagent_extension_args():
    if not pi_subagents.available():
        return []
    return ["--extension", str(Path(__file__).resolve().parent / "engine_adapters/pi_children.ts")]


LEGACY_WEB_SECRET_ENV = "VOLCENGINE_WEB_SEARCH_API_KEY"


def without_legacy_web_secrets(env=None):
    cleaned = dict(env or {})
    cleaned.pop(LEGACY_WEB_SECRET_ENV, None)
    return cleaned


def web_extension_args(env=None):
    env = env or {}
    enabled = str(env.get("CAROLINE_WEB_TOOLS") or "").strip().lower()
    if enabled in {"0", "false", "off", "no"}:
        return []
    return ["--extension", str(Path(__file__).resolve().parent / "engine_adapters/pi_web.ts")]


def subagent_env(adapter=None):
    if adapter is None or not pi_subagents.available():
        return {}
    from pi_children import environment
    return environment(adapter)
