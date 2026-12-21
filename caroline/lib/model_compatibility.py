"""Local, read-only model configuration preflight. No CLI login or HTTP route.

The native shell can request exactly one operation. No identifiers, URLs, file
contents, free-form text or account details are returned, including on errors.
This endpoint does not authorize changes, transfers, verification calls or use
of a credential. In particular it is not a generic model management transport.
"""
import json
import os
from pathlib import Path
import socket
import stat
import sys
import threading
import uuid

import credstore


# The upper bound is deliberately small: configurations that cannot be examined
# locally should produce an explicit unknown result, not an all-clear.
_LIMIT = 2 * 1024 * 1024


def _config(path, *, toml=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    if not stat.S_ISREG(info.st_mode) or info.st_size > _LIMIT:
        raise ValueError('configuration unavailable')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('unsupported configuration')
        data = f.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise ValueError('oversized configuration')
    if toml:
        import tomllib
        result = tomllib.loads(data.decode('utf-8'))
    else:
        result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError('invalid configuration')
    return result


def _providers(config, field):
    rows = config.get(field, {})
    if not isinstance(rows, dict) or not all(isinstance(v, dict) for v in rows.values()):
        raise ValueError('invalid provider configuration')
    return rows.values()


def _pi_uses_env(config):
    # Check references only. Never run Pi's command-based resolvers; a literal
    # of ambiguous shape is a review item rather than proof of a missing key.
    for provider in _providers(config, 'providers'):
        headers = provider.get('headers', {})
        if not isinstance(headers, dict):
            raise ValueError('invalid headers')
        for value in (provider.get('apiKey'), *headers.values()):
            if isinstance(value, str) and (value.startswith('!') or
                    (value.isupper() and credstore._ENV_KEY.fullmatch(value))):
                return True
    return False


def review(home, data_home, env):
    """Only names of predefined conditions leave this function. No auth-file reads."""
    flags = set()
    if env.get('CAROLINE_REVIEW_ENV_ONLY') == '1':
        flags.add('provider_env')
    try:
        location = Path(home) / '.config/caroline/env'
        if location.exists() and (not stat.S_ISREG(location.lstat().st_mode)
                                  or location.stat().st_size > _LIMIT):
            raise ValueError('unsupported configuration')
        stored = credstore._secrets_read(location)
        for engine in ('claude', 'codex'):
            if credstore.split_native_source(engine, stored):
                flags.add(engine + '_split')
        if any(stored.get(k) for k in ('OPENROUTER_API_KEY', 'DEEPSEEK_API_KEY', 'GROQ_API_KEY',
                                        'MISTRAL_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY',
                                        'CLAUDE_CODE_OAUTH_TOKEN', 'CODEX_API_KEY')):
            flags.add('provider_env')
        if any(stored.get(k) and stored[k] != env.get(k) for k in
               ('PI_CODING_AGENT_DIR', 'FREEHAND_HOME', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR')):
            flags.add('profile_override')
    except (OSError, ValueError):
        flags.add('unknown')
    try:
        pi_dir = Path(env.get('PI_CODING_AGENT_DIR') or Path(home) / '.pi/agent').expanduser()
        if _pi_uses_env(_config(pi_dir / 'models.json')):
            flags.add('pi_reference')
    except (OSError, ValueError, RecursionError, RuntimeError):
        flags.add('unknown')
    for directory in {Path(home) / '.codex', Path(data_home).parent / 'codex-home'}:
        try:
            providers = _providers(_config(directory / 'config.toml', toml=True), 'model_providers')
            for item in providers:
                name = item.get('env_key')
                if (name and name != 'OPENAI_API_KEY') or item.get('env_http_headers'):
                    flags.add('codex_reference')
        except (OSError, ValueError, RecursionError):
            flags.add('unknown')
    return sorted(flags)


class NativeReview:
    """Per-boot local status socket. Kernel peer PID must be the live parent."""
    def __init__(self, parent, generation, data_home, *, directory='/tmp'):
        if parent <= 1 or parent != os.getppid() or str(uuid.UUID(generation)) != generation:
            raise ValueError('invalid supervisor')
        # Resolve the kernel check before announcing readiness, not on the
        # first user request in a detached worker thread.
        from app_control import capability
        self._peer = capability
        self.parent = parent
        self.generation = generation
        self.data_home = data_home
        self.root = Path(directory) / ('caroline-review-' + generation)
        self.path = self.root / 'status'
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.set_inheritable(False)
        try:
            self.root.mkdir(mode=0o700)
            self.sock.bind(str(self.path))
            self.sock.listen(2)
            self.sock.settimeout(0.5)
        except BaseException:
            self.sock.close()
            raise

    def _answer(self, conn):
        if os.getppid() != self.parent or self._peer.peer_pid(conn) != self.parent:
            return
        conn.settimeout(2)
        expected = ('review-v1 ' + self.generation + '\n').encode('ascii')
        with conn.makefile('rb') as reader:
            if reader.readline(len(expected) + 1) != expected:
                return
        flags = review(Path.home(), self.data_home, os.environ)
        conn.sendall(json.dumps({'generation': self.generation, 'issues': flags}).encode() + b'\n')

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with conn:
                try:
                    self._answer(conn)
                except (OSError, ValueError):
                    # Never echo request bytes or errors that could contain configuration.
                    print('model review: local check failed', file=sys.stderr)

    def close(self):
        self.sock.close()
        try:
            self.path.unlink(missing_ok=True)
            self.root.rmdir()
        except OSError:
            print('model review: could not remove temporary socket', file=sys.stderr)


def start(data_home):
    if sys.platform != 'darwin' or os.environ.get('CAROLINE_MODEL_REVIEW') != '1':
        return None
    import runtime_identity as identity
    if (os.environ.get('CAROLINE_NATIVE_LAUNCH') != '1' or not identity.facts()['supervised']
            or os.environ.get('CAROLINE_INSTALL_CHECK') == '1'):
        raise ValueError('native supervisor required')
    channel = NativeReview(identity.HOST_PID, identity.LAUNCH_GENERATION, data_home)
    threading.Thread(target=channel.serve, daemon=True, name='model-status-only').start()
    return channel
