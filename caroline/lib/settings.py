"""工作台设置：只返回引擎认证状态，凭证与网关不经此接口读写。"""
import os, json, re, shutil, subprocess, time, threading

import claude_auth
from credstore import _secrets_read, _mask_key, secrets_env
from workbench import _wb_state_patch, _wb_state_read
from pi_extensions import (
    prompt_isolation_args, provider_extension_args, without_legacy_web_secrets,
)


def _claude_subscription():
    """订阅登录态以独立 CLI 的结论为准；None 表示当前无法可靠探测。"""
    return claude_auth.subscription_status()


def _codex_logged_in():
    """codex 登录态:~/.codex/auth.json 存在且非空(codex login 写在那)。"""
    try:
        return os.path.getsize(os.path.expanduser("~/.codex/auth.json")) > 2
    except Exception:
        return False


# Pi 的模型目录由 provider、models.json、OAuth/API key 共同决定，不能从一份静态配置猜。
# RPC 只取公开的模型元数据与当前选择；不请求、不打印 credentials。设置页与会话菜单共用缓存，
# 避免每开一段会话都冷起一次 node 进程。
_PI_PROBE_LOCK = threading.Lock()
_PI_PROBE_CACHE = {"at": 0.0, "value": None}
_PI_CRED_CACHE = {"at": 0.0, "value": None}
# 冷探测要起 node 进程，实测 2–5 秒。缓存过期后先返回上一份目录，
# 由后台单飞刷新；探测本身串行，读缓存不被探测阻塞。
_PI_REFRESH_LOCK = threading.RLock()
_PI_BACKGROUND = {"probe": False, "credentials": False, "models": False}
_PI_CATALOG_FILE = "pi-model-catalog.json"
_PI_MODEL_REFRESH_INTERVAL = 300
_PI_MODEL_REFRESH_TIMEOUT = 45
_PI_MODEL_REFRESH = {"attempt_at": 0.0, "success_at": 0.0}
_PI_CACHE_GENERATION = {"value": 0}


def _pi_catalog_path():
    try:
        import deskcfg
        return os.path.join(deskcfg.DATA_HOME, "cache", _PI_CATALOG_FILE)
    except Exception:
        return ""


def _pi_catalog_load():
    """读上一份成功目录（只有公开模型元数据），供重启后首次切换立即可用。"""
    path = _pi_catalog_path()
    if not path or os.path.islink(path):
        return None
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
        at, value = float(data.get("at") or 0), data.get("value")
    except (OSError, TypeError, ValueError, AttributeError):
        return None
    if (not isinstance(value, dict) or value.get("unknown")
            or not isinstance(value.get("models"), list) or not value["models"]):
        return None
    return at, value


def _pi_catalog_save(at, value):
    if not isinstance(value, dict) or value.get("unknown") or not value.get("models"):
        return
    path = _pi_catalog_path()
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        temp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"at": at, "value": value}, stream, ensure_ascii=False)
        os.replace(temp, path)
    except OSError:
        try:
            os.unlink(temp)
        except (OSError, UnboundLocalError):
            pass


def _pi_catalog_forget():
    path = _pi_catalog_path()
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def _pi_background(kind, target):
    """同一类刷新同时只跑一个；失败只影响下次读取，不影响已返回的旧值。"""
    with _PI_PROBE_LOCK:
        if _PI_BACKGROUND[kind]:
            return
        _PI_BACKGROUND[kind] = True

    def run():
        try:
            target()
        except Exception as error:
            _pi_probe_log(f"后台刷新失败：{type(error).__name__}")
        finally:
            with _PI_PROBE_LOCK:
                _PI_BACKGROUND[kind] = False

    threading.Thread(target=run, name=f"pi-{kind}-refresh", daemon=True).start()


def invalidate_auth_probe_caches():
    """让首次设置页在用户完成登录后读取新状态；只清探测结果，不清凭证。"""
    from engine_adapters.claude import ClaudeAdapter
    with ClaudeAdapter._ENV_LOCK:
        ClaudeAdapter._ENV_CACHE.clear()
    with _PI_PROBE_LOCK:
        _PI_CACHE_GENERATION["value"] += 1
        _PI_PROBE_CACHE.update(at=0.0, value=None)
        _PI_CRED_CACHE.update(at=0.0, value=None)
        _PI_MODEL_REFRESH.update(attempt_at=0.0, success_at=0.0)
        # 与内存清空保持原子，避免其他线程在删除前把旧磁盘目录重新装回内存。
        _pi_catalog_forget()
    try:
        from engines.antigravity import invalidate_auth_cache
        invalidate_auth_cache()
    except Exception:
        pass


def _pi_env():
    return without_legacy_web_secrets(secrets_env(os.environ, engine='pi'))


def _pi_installed():
    return shutil.which('pi', path=_pi_env().get('PATH')) is not None


def _pi_binary(env):
    return shutil.which("pi", path=(env or {}).get("PATH")) or "pi"


_PI_MODEL_UPDATE_ENV_KEYS = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    "PROGRAMDATA", "SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
    "LANG", "LC_ALL", "LC_CTYPE", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "NODE_EXTRA_CA_CERTS", "PI_CODING_AGENT_DIR", "PI_PACKAGE_DIR", "PI_SKIP_VERSION_CHECK",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
})


def _pi_model_update_env(env):
    # 目录更新只访问 Pi 的元数据源；不把 Caroline 中其他服务的凭证交给联网子进程。
    clean = {key: value for key, value in dict(env or {}).items()
             if key in _PI_MODEL_UPDATE_ENV_KEYS}
    clean["PI_TELEMETRY"] = "0"
    return clean


def _pi_refresh_model_catalog(env):
    """只联网刷新公开模型元数据；真实会话与目录探测仍使用离线模式。"""
    online_env = _pi_model_update_env(env)
    try:
        # 与离线 RPC 探测共用锁，避免一边改 models-store.json、一边冷启动读取。
        with _PI_REFRESH_LOCK:
            proc = subprocess.run([_pi_binary(online_env), "update", "--models", "--no-approve"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  env=online_env, timeout=_PI_MODEL_REFRESH_TIMEOUT)
            if proc.returncode not in (0, None):
                _pi_probe_log("模型目录在线刷新失败：nonzero_exit")
                return
            result = _pi_probe_refresh(env, None, keep_previous=False)
    except Exception as error:
        _pi_probe_log(f"模型目录在线刷新失败：{type(error).__name__}")
        return
    if result.get("unknown") or not result.get("models"):
        # 新目录无法可靠回读时保留旧的内存与磁盘目录，不把临时空结果发布出去。
        _pi_probe_log("模型目录在线刷新失败：reload_unavailable")
        return
    with _PI_PROBE_LOCK:
        _PI_MODEL_REFRESH["success_at"] = time.time()
        # 登录状态本身不变，但其中保存的模型 ID 已过期，下一次按新目录重建。
        _PI_CRED_CACHE.update(at=0.0, value=None)
    _pi_probe_log(f"模型目录在线刷新完成：{len(result.get('models') or [])} models")


def _pi_maybe_refresh_models(env, now):
    """模型菜单最多每五分钟触发一次后台目录更新，不阻塞旧目录展示。"""
    with _PI_PROBE_LOCK:
        if (_PI_BACKGROUND["models"]
                or now - _PI_MODEL_REFRESH["attempt_at"] < _PI_MODEL_REFRESH_INTERVAL):
            return False
        _PI_MODEL_REFRESH["attempt_at"] = now
    _pi_background("models", lambda: _pi_refresh_model_catalog(env))
    return True


def request_pi_model_refresh():
    """由显式 Pi 模型菜单请求调度刷新，并返回可公开的进度状态。"""
    started = _pi_maybe_refresh_models(_pi_env(), time.time())
    return {**pi_model_refresh_status(), "requested": started}


def pi_model_refresh_status():
    with _PI_PROBE_LOCK:
        running = bool(_PI_BACKGROUND["models"])
        attempt_at = float(_PI_MODEL_REFRESH["attempt_at"] or 0.0)
        success_at = float(_PI_MODEL_REFRESH["success_at"] or 0.0)
        return {"running": running, "fresh": bool(not running and success_at >= attempt_at > 0),
                "last_success_at": success_at}


_PI_PROBE_TOTAL_TIMEOUT = 12
_PI_PROBE_FIRST_TIMEOUT = 9


def _pi_probe_log(message):
    try:
        import deskcfg
        deskcfg.log("pi-models", message)
    except Exception:
        pass


def _pi_probe_once(cmd, frames, env, timeout):
    result = {"models": [], "current_model": "", "thinking": "medium", "unknown": False}
    try:
        proc = subprocess.run(cmd, input=frames, text=True, encoding="utf-8",
                              errors="strict", capture_output=True, env=env,
                              timeout=max(.1, timeout))
        # Only a fixed vocabulary is allowed across the subprocess boundary.
        from pi_extensions import ENTERPRISE_PROVIDERS
        for line in (getattr(proc, 'stderr', '') or '').splitlines():
            match = re.fullmatch(r'CAROLINE_CATALOG:([A-Za-z0-9_-]{1,64}):(ready|empty|missing|login|denied|unavailable)', line)
            if match and match[1] in ENTERPRISE_PROVIDERS:
                result.setdefault('enterprise', {})[match[1]] = match[2]
        for line in (proc.stdout or "").splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("type") != "response" or not obj.get("success"):
                continue
            data = obj.get("data") or {}
            if obj.get("command") == "get_state":
                model = data.get("model") or {}
                if model.get("provider") and model.get("id"):
                    result["current_model"] = f'{model["provider"]}/{model["id"]}'
                result["thinking"] = str(data.get("thinkingLevel") or "medium")
            elif obj.get("command") == "get_available_models":
                clean = []
                for model in data.get("models") or []:
                    if not isinstance(model, dict) or not model.get("provider") or not model.get("id"):
                        continue
                    # Match Pi getSupportedThinkingLevels: omitted standard
                    # levels inherit defaults; extended levels need an entry;
                    # explicit null disables any level, including off.
                    level_map = model.get("thinkingLevelMap") or {}
                    if model.get("reasoning"):
                        levels = [level for level in
                                  ("off", "minimal", "low", "medium", "high", "xhigh", "max")
                                  if (level not in level_map or level_map[level] is not None)
                                  and (level not in ("xhigh", "max") or level in level_map)]
                    else:
                        levels = ["off"]
                    clean.append({"id": f'{model["provider"]}/{model["id"]}',
                                  "provider": str(model["provider"]),
                                  "model": str(model["id"]),
                                  "name": str(model.get("name") or model["id"]),
                                  "reasoning": bool(model.get("reasoning")),
                                  "thinking_levels": levels,
                                  "input": [str(x) for x in (model.get("input") or [])],
                                  "context_window": int(model.get("contextWindow") or 0)})
                result["models"] = clean
        if proc.returncode not in (0, None) and not result["models"]:
            result["unknown"] = True
    except Exception:
        result["unknown"] = True
    return result


def _pi_probe(force=False):
    now = time.time()
    env = _pi_env()
    with _PI_PROBE_LOCK:
        cached = _PI_PROBE_CACHE.get("value")
        if cached is None and not force:
            # 进程重启后内存为空：用磁盘上的上一份成功目录，过期判定照常进行。
            disk = _pi_catalog_load()
            if disk:
                _PI_PROBE_CACHE.update(at=disk[0], value=disk[1])
                cached = disk[1]
        cached_at = _PI_PROBE_CACHE.get("at", 0)
    cache_ttl = 5 if isinstance(cached, dict) and cached.get("unknown") else 60
    cache_fresh = cached is not None and now - cached_at < cache_ttl
    if not force and cached is not None:
        if not cache_fresh:
            # 过期但可用：立即返回旧目录，后台刷新；已下线模型由发送时的真实错误暴露。
            _pi_background("probe", lambda: _pi_probe_refresh(env, now))
        return json.loads(json.dumps(cached))
    return _pi_probe_refresh(env, None if force else now)


def _pi_probe_refresh(env, since, keep_previous=True):
    """真实探测。since 非空时复用更新结果；失败时可选择只返回旧目录。"""
    with _PI_REFRESH_LOCK:
        with _PI_PROBE_LOCK:
            generation = int(_PI_CACHE_GENERATION["value"])
            cached = _PI_PROBE_CACHE.get("value")
            if since is not None and cached is not None and _PI_PROBE_CACHE.get("at", 0) > since:
                return json.loads(json.dumps(cached))
        cmd = [_pi_binary(env), "--mode", "rpc", "--no-session", "--offline", "--no-extensions",
               "--no-prompt-templates", "--no-themes", "--no-approve"]
        cmd += prompt_isolation_args()
        cmd += provider_extension_args()
        frames = "\n".join(json.dumps(x) for x in (
            {"type": "get_state"}, {"type": "get_available_models"})) + "\n"
        deadline = time.monotonic() + _PI_PROBE_TOTAL_TIMEOUT
        probe_env = dict(env, CAROLINE_CATALOG_PROBE='1')
        result = _pi_probe_once(cmd, frames, probe_env, min(
            _PI_PROBE_FIRST_TIMEOUT, max(.1, deadline - time.monotonic())))
        listed = {model['provider'] for model in result['models']}
        lost = [name for name, state in (result.get('enterprise') or {}).items()
                if state == 'ready' and name not in listed]
        # 机器繁忙时 Pi 会在模型就绪前选默认模型：清单正常，当前模型却是 unknown/unknown。
        undecided = bool(result['models']) and result.get('current_model') == 'unknown/unknown'
        if (lost or undecided) and deadline - time.monotonic() > 2:
            # Pi 偶尔(并发实测约百分之一)在扩展已报告可用时仍列出空清单；同一次启动内不会恢复。
            _pi_probe_log('扩展已就绪但 Pi 未列出其模型，重查一次：' + ', '.join(sorted(lost)) if lost
                          else 'Pi 已列出模型但没有选出当前模型，重查一次')
            again = _pi_probe_once(cmd, frames, probe_env, deadline - time.monotonic())
            # 重查也可能撞上同样的问题，不能用空清单换掉已有的清单。
            if not again.get('unknown') and (again.get('models') or not result['models']):
                result = again
        with _PI_PROBE_LOCK:
            if generation != _PI_CACHE_GENERATION["value"]:
                previous = _PI_PROBE_CACHE.get("value")
                if keep_previous and isinstance(previous, dict) and previous.get("models"):
                    return json.loads(json.dumps(previous))
                return {"models": [], "current_model": "", "thinking": "medium", "unknown": True}
        if result.get("unknown") or not result.get("models"):
            with _PI_PROBE_LOCK:
                previous = _PI_PROBE_CACHE.get("value")
            if keep_previous and isinstance(previous, dict) and previous.get("models"):
                return json.loads(json.dumps(previous))
            if not keep_previous:
                return result
        at = time.time()
        with _PI_PROBE_LOCK:
            # generation 复核、内存发布和磁盘发布必须原子；登录变化随后取得同一把锁，
            # 会在旧结果完整发布后同时清掉两者，不能留下重新出现的旧目录。
            if generation != _PI_CACHE_GENERATION["value"]:
                previous = _PI_PROBE_CACHE.get("value")
                if keep_previous and isinstance(previous, dict) and previous.get("models"):
                    return json.loads(json.dumps(previous))
                return {"models": [], "current_model": "", "thinking": "medium", "unknown": True}
            _PI_PROBE_CACHE.update(at=at, value=result)
            _pi_catalog_save(at, result)
        return json.loads(json.dumps(result))


def enterprise_catalog(engine=None, *, refresh=False, _include_entries=False):
    """Project the native model catalog, without minting API routes or starting login.

    Plain reads never run the CLI. Only a successful probe with an explicit
    provider receipt can establish that the directory was reachable now.
    """
    from pi_extensions import ENTERPRISE_HELP, LOCAL_ENTERPRISE_PROVIDERS, enterprise_providers
    providers = enterprise_providers()
    engines = ('pi', 'freehand', 'claude', 'codex')
    if not providers or (engine and engine not in engines):
        return []
    with _PI_PROBE_LOCK:
        cached_at, cached = _PI_PROBE_CACHE['at'], _PI_PROBE_CACHE['value']
        if cached is None:
            cached_at, cached = _pi_catalog_load() or (0, {})
    probe = cached
    # Every engine reaches enterprise models through Pi; say so instead of blaming the login.
    no_pi = not _pi_installed()
    if refresh and not no_pi:
        if not _PI_REFRESH_LOCK.acquire(blocking=False):
            raise BlockingIOError('model catalog refresh in progress')
        try:
            probe = _pi_probe_refresh(_pi_env(), None, keep_previous=False)
        finally:
            _PI_REFRESH_LOCK.release()
    failed = bool(probe.get('unknown'))
    if failed and not no_pi:
        _pi_probe_log('企业模型目录探测失败，未确认授权状态')
    rows = []
    for provider, (name, auth) in providers.items():
        checks = probe.get('enterprise')
        status = checks.get(provider) if isinstance(checks, dict) else None
        if failed or status not in (None, 'ready', 'empty', 'missing', 'login', 'denied', 'unavailable'):
            status = 'unavailable'
        entries = {}
        models = {}
        for m in (cached if failed else probe).get('models', []):
            if not isinstance(m, dict) or m.get('provider') != provider:
                continue
            mid = m.get('id')
            if isinstance(mid, str) and mid.startswith(provider + '/') and mid != provider + '/':
                entries[mid] = m
                models[mid] = str(m.get('name') or mid.split('/', 1)[1])[:200]
        if status in ('missing', 'login', 'denied', 'empty'):
            models.clear()
        if status == 'ready' and not models:
            status = 'unavailable'
        # Local catalogs enumerate models offline. Their login is only checked
        # on inference, never by a catalog receipt (even after manual refresh).
        if provider in LOCAL_ENTERPRISE_PROVIDERS and not failed:
            status = 'on_request' if models else 'empty'
        elif not refresh and (status == 'ready' or not status):
            status = 'cached' if models else 'unchecked'
        if no_pi:
            status = 'no_pi'
            models.clear()
        rows.append({'provider': provider, 'name': name, 'auth': auth, 'engines': list(engines),
                     'status': status or 'unavailable', 'models': list(models.values()),
                     'checked_at': int(time.time() if refresh else cached_at)})
        if status in ('missing', 'login') and provider in ENTERPRISE_HELP:
            rows[-1]['help'] = ENTERPRISE_HELP[provider]
        if _include_entries:
            rows[-1]['entries'] = [entries[mid] for mid in models]
    return rows


def _pi_auth_ready(provider, env):
    try:
        proc = subprocess.run(["pi", "auth", "check", "--provider", provider,
                               "--json", "--no-refresh"], capture_output=True, text=True,
                              encoding="utf-8", errors="strict", env=env, timeout=8)
        obj = json.loads((proc.stdout or "").strip() or "{}")
        return obj.get("status") == "ready"
    except Exception:
        return None


def _pi_credentials():
    now = time.time()
    with _PI_PROBE_LOCK:
        cached = _PI_CRED_CACHE.get("value")
        at = _PI_CRED_CACHE.get("at", 0)
    if cached is not None:
        if now - at >= 60:
            # 各 provider 的 auth check 最长 8 秒；过期时先答旧状态，后台复核。
            _pi_background("credentials", lambda: _pi_credentials_refresh(now))
        return json.loads(json.dumps(cached))
    return _pi_credentials_refresh(now)


def _pi_credentials_refresh(now):
    with _PI_PROBE_LOCK:
        generation = int(_PI_CACHE_GENERATION["value"])
    probe = _pi_probe()
    providers = []
    current_provider = (probe.get("current_model") or "").split("/", 1)[0]
    if current_provider:
        providers.append(current_provider)
    for model in probe.get("models") or []:
        provider = model.get("provider")
        if provider and provider not in providers:
            providers.append(provider)
    providers = providers[:8]
    ready, unknown = [], bool(probe.get("unknown"))
    if providers:
        from concurrent.futures import ThreadPoolExecutor
        env = _pi_env()
        with ThreadPoolExecutor(max_workers=min(4, len(providers))) as pool:
            # `pi auth check` does not load Caroline's providers; use their own receipt.
            receipts = probe.get('enterprise') or {}
            checks = list(pool.map(lambda p: receipts[p] == 'ready' if p in receipts
                                   else _pi_auth_ready(p, env), providers))
        ready = [provider for provider, ok in zip(providers, checks) if ok is True]
        unknown = unknown or all(ok is None for ok in checks)
    value = {"logged_in": bool(ready), "unknown": unknown,
             "providers": ready,
             "models": [model.get("id") for model in (probe.get("models") or [])],
             "current_model": probe.get("current_model") or "",
             "thinking": probe.get("thinking") or "medium"}
    with _PI_PROBE_LOCK:
        if generation != _PI_CACHE_GENERATION["value"]:
            current = _PI_CRED_CACHE.get("value")
            if isinstance(current, dict):
                return json.loads(json.dumps(current))
            return {"logged_in": False, "unknown": True, "providers": [], "models": [],
                    "current_model": "", "thinking": "medium"}
        _PI_CRED_CACHE.update(at=now, value=value)
    return json.loads(json.dumps(value))


def _pi_model_catalog():
    # Pi 引擎只以 Pi 自己注册并自报的目录为准；Codex 的账户目录不再决定 Pi 可见项。
    return list(_pi_probe().get("models") or [])


def _pi_models():
    return [model.get("id") for model in _pi_model_catalog()]


def _pi_current_model():
    return _pi_probe().get("current_model") or ""


def _pi_thinking_level():
    return _pi_probe().get("thinking") or "medium"


def _pi_logged_in():
    return bool(_pi_credentials().get("logged_in"))


# 与前端 app-core.js 的 THEME_PRESET_IDS 一一对应。不在表里的值写入被丢弃、读取回落到默认,
# 所以新增主题必须两边同时加——"light" 只加了前端那一份时,开关点得动、界面也当场变了,
# 但写不进 state,一刷新或一打开设置页就掉回深色(2026-08-15)。
# 现在只有两个:默认深色与翻面的浅色。紫、绿、橙、玫红、灰那五套换色随配色选择器一起
# 退场——选择器早已不在界面上,常量与 CSS 却都留着(2026-08-16 清理)。
UI_THEME_PRESETS = {"cyan", "light"}
UI_THEME_DEFAULT = "cyan"


def _gateway_section(login_probe, key_name, base_name):
    """claude/codex 共形设置段:仅返回登录态和配置状态。"""
    from credstore import native_config, split_native_source
    engine = 'claude' if key_name == 'ANTHROPIC_API_KEY' else 'codex'
    stored = _secrets_read()
    sec = native_config(engine, stored, os.environ)
    k = sec.get(key_name) or sec.get('ANTHROPIC_AUTH_TOKEN', '')
    login_state = login_probe[1]()
    out = {login_probe[0]: login_state is True,
           "api_key_set": bool(k), "api_key_mask": _mask_key(k),
           "base_url_set": bool(sec.get(base_name))}
    if split_native_source(engine, stored):
        out["source_conflict"] = True
    if login_state is None:
        out["unknown"] = True
    return out


def _ui_settings_section():
    """UI 外观设置:只存本机运行态,不改发行版 workbench.json。"""
    ui = _wb_state_read().get("ui") or {}
    theme = ui.get("theme") if isinstance(ui, dict) else None
    if theme not in UI_THEME_PRESETS:
        theme = UI_THEME_DEFAULT
    return {"theme": theme,
            "log_overlay": bool(isinstance(ui, dict) and ui.get("log_overlay"))}


def _settings_get():
    """各引擎设置段 = spec.credentials()(逐引擎探测在 engines/<key>.py,委托本模块的 helper)。
    并行探测:各引擎的登录探测里有子进程,串行首访 2s+;线程池并行后取最慢一家。"""
    from engines import ENGINES
    from concurrent.futures import ThreadPoolExecutor
    from peer_message import hourly_hops
    out = {"ui": _ui_settings_section(),
           "collaboration": {"hourly_hops": hourly_hops(_wb_state_read())}}
    items = list(ENGINES.items())
    ex = ThreadPoolExecutor(max_workers=max(1, len(items)))
    try:
        futs = {k: ex.submit(sp.credentials) for k, sp in items}
        # 12 秒是整趟的期限,不是每家的。逐个写 result(timeout=12) 时四家串起来最坏 48 秒,
        # 而前端 15 秒就超时了——界面报"读取失败",后端还在跑。这里换成共享截止时间。
        deadline = time.monotonic() + 12
        for k, f in futs.items():
            try:
                out[k] = f.result(timeout=max(0.1, deadline - time.monotonic()))
            except Exception:
                # 探测没跑完 ≠ 没登录。调用方(provision/setup.py)按 unknown 区分这两档,
                # 空段会被读成"未登录"并配一颗去登录的钮,比不报更坏。
                out[k] = {"unknown": True}
    finally:
        # 不能用 with:它退出时 shutdown(wait=True),会一直等到最慢的探测跑完,上面那个
        # 期限等于白设——某家 CLI 卡住时整个接口跟着挂着,新装的机器上尤其容易撞上。
        # wait=False 只是不等,已经起来的探测线程仍会自己跑完并退出。
        ex.shutdown(wait=False)
    return out


def _settings_apply(body):
    # Validate the entire patch before any UI write or terminal launch. Even a
    # local HTTP request cannot authorize secret updates or a new destination.
    if not isinstance(body, dict) or ("ui" in body and not isinstance(body["ui"], dict)):
        return {"ok": False, "error": "bad body"}
    if (body.keys() - {"ui", "login", "collaboration"} or body.get("ui", {}).keys() - {"theme", "log_overlay"}):
        raise PermissionError("credential and gateway changes are unavailable here")
    if ("login" in body and body["login"] not in ("claude", "codex", "antigravity")) or (
            "theme" in body.get("ui", {}) and not isinstance(body["ui"]["theme"], str)):
        return {"ok": False, "error": "bad body"}
    if "collaboration" in body:
        from peer_message import HOURLY_CHOICES
        value = body["collaboration"]
        hops = value.get("hourly_hops") if isinstance(value, dict) and value.keys() == {"hourly_hops"} else None
        if type(hops) is not int or hops not in HOURLY_CHOICES:
            return {"ok": False, "error": "bad body"}
        _wb_state_patch({"collaboration": {"hourly_hops": hops}})
    # UI 外观:预设主题色 / 日志悬浮窗开关 → workbench state,立即供前端下次启动/设置页读取。
    if isinstance(body.get("ui"), dict):
        theme = body["ui"].get("theme")
        up = {}
        if theme in UI_THEME_PRESETS:
            up["theme"] = theme
        if "log_overlay" in body["ui"]:
            up["log_overlay"] = bool(body["ui"]["log_overlay"])
        if up:
            _wb_state_patch({"ui": up})
    # Antigravity OAuth stays in its official CLI and dedicated native profile.
    if body.get('login') == 'antigravity':
        from deskcfg import DATA_HOME
        from engines.antigravity import open_login
        try:
            open_login(DATA_HOME)
        except OSError:
            return {'ok': False, 'error': '无法打开 Antigravity 登录；请检查官方 CLI 和登录目录'}
        return {'ok': True}  # Terminal launch, not account verification.
    # 交互式登录:claude/codex 是 OAuth,代开 Terminal 走浏览器
    if body.get("login") in ("claude", "codex"):
        cmd = {"claude": "claude auth login", "codex": "codex login"}[body["login"]]
        try:
            import oscompat
            oscompat.open_system_terminal(cmd)
        except Exception:
            pass
    return {"ok": True}
