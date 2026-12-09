"""Google Antigravity is optional; login state stays in the official CLI."""
import importlib.util
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time

from .base import EngineSpec


_PROBE_ENV_KEYS = frozenset(
    'HOME PATH TMPDIR TMP TEMP USER LOGNAME LANG LC_ALL LC_CTYPE '
    'SYSTEMROOT WINDIR USERPROFILE LOCALAPPDATA APPDATA PROGRAMDATA '
    'PATHEXT COMSPEC'.split()
)
_AUTH_CACHE_TTL = 60
_AUTH_FAIL_TTL = 5
_PROBE_INIT_TIMEOUT = 4
_PROBE_SESSION_TIMEOUT = 7

_AUTH_LOCK = threading.Lock()
_AUTH_REFRESH_LOCK = threading.RLock()
_AUTH_CACHE = {'at': 0.0, 'value': None, 'generation': 0, 'refreshing': False}
_ACP_MODULE = None


def profile_dir(data_dir):
    return os.path.join(data_dir, 'adapter', 'antigravity', 'agy')


def _default_data_dir():
    try:
        import deskcfg
        return deskcfg.DATA_HOME
    except Exception:
        return os.environ.get('CAROLINE_DATA_HOME') or os.path.expanduser('~/.local/share/caroline/data')


def prepare_profile(profile):
    os.makedirs(profile, exist_ok=True, mode=0o700)
    import oscompat
    st = os.lstat(profile)
    if not stat.S_ISDIR(st.st_mode) or oscompat.loose_mode(st.st_mode):
        raise OSError('Antigravity 登录目录必须是本机私有目录')


def _load_acp_module():
    """Load engine_adapters.agy_acp without pulling in deskcfg during isolated tests."""
    global _ACP_MODULE
    existing = sys.modules.get('engine_adapters.agy_acp')
    if existing is not None:
        return existing
    if _ACP_MODULE is not None:
        return _ACP_MODULE
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'engine_adapters', 'agy_acp.py')
    spec = importlib.util.spec_from_file_location('_caroline_agy_acp', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _ACP_MODULE = module
    return module


def _extract_model_ids(options):
    models = []
    for option in options if isinstance(options, list) else ():
        if not isinstance(option, dict) or option.get('id') != 'model':
            continue
        for row in option.get('options') if isinstance(option.get('options'), list) else ():
            value = row.get('value') if isinstance(row, dict) else None
            if isinstance(value, str) and 0 < len(value) <= 120 and len(models) < 32:
                models.append(value)
    return models


def _remove_temp_session(profile, session):
    if not session:
        return
    try:
        from shepherd.agy_runner import remove_session_files
        remove_session_files(profile, session)
    except Exception:
        pass


def invalidate_auth_cache():
    """Drop cached Antigravity login probe state so the next Settings view re-probes."""
    with _AUTH_LOCK:
        _AUTH_CACHE['generation'] += 1
        _AUTH_CACHE['at'] = 0.0
        _AUTH_CACHE['value'] = None


def note_auth_state(logged_in, models=None):
    """Update cached login status from a real Antigravity ACP exchange."""
    if sys.platform != 'darwin':
        return
    installed = SPEC.available()
    with _AUTH_LOCK:
        prev = _AUTH_CACHE['value'] if isinstance(_AUTH_CACHE['value'], dict) else {}
        model_list = list(models) if isinstance(models, list) and models else (
            list(prev.get('models') or []) if logged_in else []
        )
        _AUTH_CACHE['at'] = time.time()
        _AUTH_CACHE['value'] = {
            'installed': installed,
            'logged_in': bool(logged_in) and installed,
            'unknown': False,
            'supported': True,
            'models': model_list,
        }


def _probe_login_once(profile, executable):
    """Verify Google login via local agy ACP initialize + session/new, never reading tokens."""
    acp = _load_acp_module()
    AcpConnection, AcpError, AcpRemoteError = acp.AcpConnection, acp.AcpError, acp.AcpRemoteError
    base = {'installed': True, 'logged_in': False, 'unknown': True, 'supported': True, 'models': []}
    session = ''
    try:
        prepare_profile(profile)
        child_env = {k: v for k, v in os.environ.items() if k.upper() in _PROBE_ENV_KEYS}
        with tempfile.TemporaryDirectory(prefix='caroline-agy-auth-') as cwd:
            proc = subprocess.Popen(
                [executable, 'acp', '--gemini-dir', profile],
                cwd=cwd,
                env=child_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            conn = AcpConnection(proc)
            try:
                def on_frame(frame):
                    if frame.get('method') == 'auth_required' and 'id' not in frame:
                        raise AcpRemoteError(-32000)
                    return False

                hello = conn.exchange(
                    'initialize',
                    {'protocolVersion': 1, 'clientCapabilities': {
                        'fs': {'readTextFile': False, 'writeTextFile': False},
                        'terminal': False,
                    }},
                    timeout=_PROBE_INIT_TIMEOUT,
                    on_frame=on_frame,
                )
                if type(hello.get('protocolVersion')) is not int or hello['protocolVersion'] != 1:
                    return base
                setup = conn.exchange(
                    'session/new',
                    {'cwd': os.path.realpath(cwd), 'mcpServers': []},
                    timeout=_PROBE_SESSION_TIMEOUT,
                    on_frame=on_frame,
                )
                session = setup.get('sessionId') if isinstance(setup.get('sessionId'), str) else ''
                models = _extract_model_ids(setup.get('configOptions'))
                return {
                    'installed': True,
                    'logged_in': True,
                    'unknown': False,
                    'supported': True,
                    'models': models,
                }
            finally:
                conn.close()
    except AcpRemoteError as exc:
        if exc.code == -32000:
            return {'installed': True, 'logged_in': False, 'unknown': False, 'supported': True, 'models': []}
        return base
    except (AcpError, OSError, ValueError):
        return base
    finally:
        _remove_temp_session(profile, session)


def _probe_login_refresh(data_dir, since, *, keep_previous=True):
    with _AUTH_REFRESH_LOCK:
        with _AUTH_LOCK:
            generation = _AUTH_CACHE['generation']
            cached = _AUTH_CACHE['value']
            if since is not None and cached is not None and _AUTH_CACHE['at'] > since:
                return dict(cached, models=list(cached.get('models') or []))
        executable = shutil.which(SPEC.bin)
        if not executable:
            return {'installed': False, 'logged_in': False, 'unknown': False, 'supported': True, 'models': []}
        result = _probe_login_once(profile_dir(data_dir), executable)
        at = time.time()
        with _AUTH_LOCK:
            if generation != _AUTH_CACHE['generation']:
                current = _AUTH_CACHE['value']
                if isinstance(current, dict):
                    return dict(current, models=list(current.get('models') or []))
                return {'installed': True, 'logged_in': False, 'unknown': True, 'supported': True, 'models': []}
            previous = _AUTH_CACHE['value']
            if (keep_previous and result.get('unknown')
                    and isinstance(previous, dict) and previous.get('logged_in')):
                return dict(previous, models=list(previous.get('models') or []))
            _AUTH_CACHE['at'] = at
            _AUTH_CACHE['value'] = result
        return dict(result, models=list(result.get('models') or []))


def _background_refresh(data_dir, since):
    with _AUTH_LOCK:
        if _AUTH_CACHE['refreshing']:
            return
        _AUTH_CACHE['refreshing'] = True

    def run():
        try:
            _probe_login_refresh(data_dir, since, keep_previous=True)
        finally:
            with _AUTH_LOCK:
                _AUTH_CACHE['refreshing'] = False

    threading.Thread(target=run, name='agy-auth-refresh', daemon=True).start()


def probe_credentials(data_dir=None, *, force=False):
    supported = sys.platform == 'darwin'
    if not supported:
        return {'installed': False, 'logged_in': False, 'unknown': False, 'supported': False, 'models': []}
    installed = SPEC.available()
    if not installed:
        return {'installed': False, 'logged_in': False, 'unknown': False, 'supported': True, 'models': []}
    root = data_dir or _default_data_dir()
    now = time.time()
    with _AUTH_LOCK:
        cached = _AUTH_CACHE['value']
        at = _AUTH_CACHE['at']
    if not force and isinstance(cached, dict):
        ttl = _AUTH_CACHE_TTL if cached.get('logged_in') else _AUTH_FAIL_TTL
        if now - at < ttl:
            return dict(cached, models=list(cached.get('models') or []))
        if cached.get('logged_in'):
            _background_refresh(root, now)
            return dict(cached, models=list(cached.get('models') or []))
    return _probe_login_refresh(root, None if force else now, keep_previous=False)


def open_login(data_dir):
    if not SPEC.available():
        raise OSError('请先在 macOS 安装 Google 官方 Antigravity CLI')
    executable = shutil.which(SPEC.bin)
    profile = profile_dir(data_dir)
    prepare_profile(profile)
    # Start outside the active project; this entry is for account login only.
    # agy >= 1.5 only accepts --gemini-dir after `acp`; `acp --login` signs in, then exits.
    cmd = 'cd ~ && ' + shlex.join([executable, 'acp', '--login', '--gemini-dir', profile])
    escaped = cmd.replace('\\', '\\\\').replace('"', '\\"').replace('\r', '\\r').replace('\n', '\\n')
    import oscompat
    oscompat.open_system_terminal(escaped)
    invalidate_auth_cache()


class AntigravitySpec(EngineSpec):
    key = 'antigravity'
    bin = 'agy'
    display = 'Antigravity'
    icon = 'terminal'
    accent = 'rgba(112, 154, 237, .75)'
    desc = 'Google 账号登录 · 官方 Antigravity CLI（预览）'

    def available(self):
        return sys.platform == 'darwin' and bool(shutil.which(self.bin))

    def credentials(self):
        return probe_credentials()


SPEC = AntigravitySpec()
