"""凭证与提供方配置的本机存储(设置面板后端)。

旧引擎的密钥与网关只供本机执行读取，不经工作台回传或修改。
纯文件 I/O 叶子,不依赖运行态;上层 _settings_get/apply 组合调用本模块。
"""
import os
import re

SECRETS_PATH = os.path.expanduser("~/.config/caroline/env")

# Parse assignments as data, never as shell. Do not publish the file as an
# environment: different consumers own different keys (including non-model keys).
_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NETWORK = frozenset('HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY'.split())
_STARTUP = frozenset("""
    CAROLINE_REMOTE_BIND CAROLINE_SERVE_PORT CAROLINE_ROLE CAROLINE_DESK_ID
    CAROLINE_AUTHOR CAROLINE_LARK_DOC_BASE CAROLINE_IM CAROLINE_RECAP
    CAROLINE_WEB_TOOLS CAROLINE_PI_HARNESS_MODELS CAROLINE_SHEPHERD_PERSIST
    CAROLINE_SHEPHERD_PERSIST_MAX PI_KV_WARMUP PI_KV_WARM_PROVIDER PI_KV_WARM_MODEL
    CAROLINE_INTERNAL_DOMAINS
""".split())
# Host control, remote access and third-party credentials are never ambient
# engine settings. Turn-specific capabilities are added by the owning adapter.
_ENGINE_BASE = _NETWORK | frozenset("""
    HOME PATH PWD USER LOGNAME SHELL TMPDIR TMP TEMP LANG LANGUAGE TERM COLORTERM
    LC_ALL LC_CTYPE LC_MESSAGES TZ XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME
    XDG_STATE_HOME XDG_RUNTIME_DIR UV_TOOL_DIR UV_TOOL_BIN_DIR SYSTEMROOT WINDIR SYSTEMDRIVE PATHEXT COMSPEC
    USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMDATA PROGRAMFILES
    PROGRAMFILES(X86) PROGRAMW6432 USERNAME NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE
    SSL_CERT_FILE SSL_CERT_DIR REQUESTS_CA_BUNDLE NODE_EXTRA_CA_CERTS CURL_CA_BUNDLE
    GIT_SSL_CAINFO GOENV PYTHONPATH PYTHONIOENCODING PYTHONUTF8 PYTHONDONTWRITEBYTECODE
    CAROLINE_DATA_HOME CAROLINE_ENGINE_HOME CAROLINE_NETWORK_MODE CAROLINE_NETWORK_REVISION
    CAROLINE_NETWORK_RESOLUTION CAROLINE_RUNTIME_PATH CAROLINE_WORKSPACE CAROLINE_REPO_ROOT
    CAROLINE_WEB_TOOLS CAROLINE_PI_HARNESS_MODELS CAROLINE_UI_PORT CAROLINE_UI_URL
    CAROLINE_PROMPT_LOCALE CAROLINE_ROLE CAROLINE_MEMORY_ROOT CAROLINE_SESSION_ID
    CAROLINE_ENGINE CAROLINE_PUBLIC_ENGINE CAROLINE_RECAP_REQUEST_PATH
    CAROLINE_TEMPORARY_ASSISTANT CAROLINE_APP_CONTROL_SESSION_CAPABILITY
    CAROLINE_APP_CONTROL_SOCKET CAROLINE_APP_CONTROL_CLI
""".split())
_ENGINE_EXTRA = {
    'claude': {'CLAUDE_CODE_GIT_BASH_PATH', 'DESK_SHEPHERD_CLAUDE_BINARY',
               'DESK_SHEPHERD_CLAUDE_SDK_ROOT', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC'},
    'freehand': {'FREEHAND_HOME', 'PI_CODING_AGENT_DIR'},
    'codex': {'CODEX_HOME', 'CAROLINE_NATIVE_WRITER_SESSION_ID'},
    'pi': {'PI_CODING_AGENT_DIR', 'PI_CODING_AGENT_SESSION_DIR', 'PI_OFFLINE',
           'PI_SKIP_VERSION_CHECK', 'PI_KV_WARMUP', 'PI_KV_WARM_PROVIDER', 'PI_KV_WARM_MODEL',
           'CAROLINE_INTERNAL_DOMAINS'},
}
# The facade is not a process. Retain non-secret engine paths until it knows
# the actual producer (including manual compaction), then filter a second time.
_ENGINE_EXTRA['shepherd'] = set().union(*_ENGINE_EXTRA.values())
# Only existing native API channels are entitled to read their own legacy entries.
_NATIVE_KEYS = {
    'claude': ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL'),
    'codex': ('OPENAI_API_KEY', 'OPENAI_BASE_URL'),
}


# Launcher-only bootstrap. The parent may supply the same five native fields
# as the legacy file. They must not become ambient backend/tool credentials.
_LAUNCH_KEYS = tuple(key for group in _NATIVE_KEYS.values() for key in group)
_launch_values = {}


def capture_launch_credentials(environ):
    """Consume a one-shot anonymous pipe before importing engine adapters.

    The Windows launcher calls this once in-process, before preflight. The
    POSIX launcher has already unexported these variables before its first
    external command. Never execute a file or accept a caller-chosen FD/path.
    """
    values = {k: environ.pop(k) for k in _LAUNCH_KEYS if k in environ}
    pipe = environ.pop('CAROLINE_NATIVE_CREDENTIAL_PIPE', None)
    if pipe is not None:
        import stat
        try:
            if pipe != '1' or os.name != 'posix' or not stat.S_ISFIFO(os.fstat(9).st_mode):
                raise ValueError
            with os.fdopen(9, 'rb') as stream:
                raw = stream.read(512 * 1024 + 1)
            parts = raw.split(b'\0')
            if len(raw) > 512 * 1024 or len(parts) != len(_LAUNCH_KEYS) + 1 or parts[-1]:
                raise ValueError
            values = dict(zip(_LAUNCH_KEYS, (v.decode('utf-8') for v in parts[:-1])))
        except (OSError, ValueError):
            raise RuntimeError('启动时原生引擎配置交接失败，已停止启动') from None
    _launch_values.clear()
    _launch_values.update({k: v for k, v in values.items() if v})


def split_native_source(engine, stored):
    """A partial override could change the recipient or the identity at restart."""
    *keys, endpoint = _NATIVE_KEYS[engine]
    has_file_key = any(stored.get(key) for key in keys)
    return bool((has_file_key and endpoint not in stored and _launch_values.get(endpoint))
                or (stored.get(endpoint) and not has_file_key
                    and any(_launch_values.get(key) for key in keys)))


def native_config(engine, stored, base=None):
    """One source per engine. Never join a file key with a parent endpoint."""
    keys = _NATIVE_KEYS[engine]
    if any(k in stored for k in keys):
        origin = stored
    elif any(k in _launch_values for k in keys):
        origin = _launch_values
    else:
        origin = base if base is not None else {}
    return {k: origin[k] for k in keys if origin.get(k)}


def _secrets_read(path=None, *, duplicates=None):
    out = {}
    try:
        with open(path or SECRETS_PATH, encoding='utf-8') as f:
            for line in f:
                key, sep, value = line.strip().removeprefix('export ').partition('=')
                key, value = key.strip(), value.strip()
                if not sep or not _ENV_KEY.fullmatch(key):
                    continue
                if len(value) >= 2 and value[0] in "\"'" and value[0] == value[-1]:
                    value = value[1:-1]
                if duplicates is not None and key in out:
                    duplicates.add(key)
                out[key] = value
    except FileNotFoundError:
        pass
    return out


def load_startup_settings(environ, path=None):
    """Allow only legacy, non-credential startup options. Never execute values."""
    for key, value in _secrets_read(path).items():
        if key in _STARTUP or (key.upper() in _NETWORK and
                                environ.get('CAROLINE_NETWORK_MODE') not in ('system', 'direct', 'manual')):
            environ.setdefault(key, value)


def restrict_backend_environment(environ):
    """Discard ambient credentials before launching the UI or any helpers."""
    # Losing a channel selection or an opt-out could send project materials to
    # the wrong provider. Retain control settings in the host, not its tools.
    memory = {prefix + name for prefix in ('MEMORY_ENGINE_', 'CAROLINE_')
              for name in ('PROJECT_MEMORY', 'CMD', 'MODEL', 'PI_MODELS', 'DREAM', 'DREAM_INTERVAL')}
    system = _ENGINE_BASE | _STARTUP | memory | frozenset("""
        CAROLINE_CANONICAL_HOME CAROLINE_RUNTIME_PATH CAROLINE_HOST_BUILD
        CAROLINE_HOST_REV CAROLINE_HOST_STOP_EVENT CAROLINE_HOST_INSTANCE_ID
        CAROLINE_HOST_CONTROL_TOKEN CAROLINE_APP_CONTROL_HOST_TOKEN CAROLINE_NATIVE_LAUNCH
        CAROLINE_NATIVE_HOST_PID CAROLINE_LAUNCH_GENERATION CAROLINE_REMOTE_TOKEN
        CAROLINE_UPDATE_BASE CAROLINE_BROWSER_NETWORK_REVISION CAROLINE_BROWSER_NETWORK_RESOLUTION
        CAROLINE_CODEX_APP_SERVERS CAROLINE_SHEPHERD_HOST_RSS_MB CAROLINE_RESIDENT_BUDGET_MB
        CAROLINE_INSTALL_CHECK CAROLINE_MODEL_REVIEW CAROLINE_REVIEW_ENV_ONLY CAROLINE_SETUP_PROXY CAROLINE_PYTHON CAROLINE_PERSIST
        CAROLINE_PERSIST_MAX CAROLINE_RECAP_CACHE_TTL_S PYTHONPATH INVOCATION_ID
        CLAUDE_CODE_GIT_BASH_PATH CODEX_HOME FREEHAND_HOME PI_CODING_AGENT_DIR PI_CODING_AGENT_SESSION_DIR
        DESK_SHEPHERD_CLAUDE_BINARY DESK_SHEPHERD_CLAUDE_SDK_ROOT
    """.split())
    for key in list(environ):
        if key.upper() not in system:
            del environ[key]


def secrets_env(base=None, *, engine=None):
    """Build a fresh environment for a specific native engine, never all providers."""
    base = os.environ if base is None else base
    allowed = _ENGINE_BASE.union(_ENGINE_EXTRA.get(engine, ()))
    env = {k: v for k, v in base.items() if k.upper() in allowed}
    if engine in _NATIVE_KEYS:
        stored = _secrets_read()
        if split_native_source(engine, stored):
            raise ValueError('原生密钥和网关来自不同配置，未发送请求。请在同一来源配置后重试。')
        env.update(native_config(engine, stored, base))
    return env


def _secrets_write(updates):
    """合并写:更新/删除指定键(None=删),保留文件里其余行与注释。"""
    lines = []
    try:
        with open(SECRETS_PATH, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        pass
    done = set()
    out = []
    for ln in lines:
        st = ln.strip()
        if st and not st.startswith("#") and "=" in st:
            k = st.removeprefix("export ").partition("=")[0].strip()
            if k in updates:
                done.add(k)
                if updates[k] is not None:
                    out.append(f"{k}={updates[k]}")
                continue
        out.append(ln)
    for k, v in updates.items():
        if k not in done and v is not None:
            out.append(f"{k}={v}")
    os.makedirs(os.path.dirname(SECRETS_PATH), exist_ok=True)
    with open(SECRETS_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + ("\n" if out else ""))
    os.chmod(SECRETS_PATH, 0o600)


def _mask_key(k):
    """Only indicate presence. Never disclose a prefix, suffix or length."""
    return "•" * 12 if k else ""
