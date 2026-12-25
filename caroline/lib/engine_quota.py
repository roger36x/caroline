"""Remaining subscription quota, asked from each official CLI.

Only local control requests are used: no model call, and no credential is read out,
stored or returned. An engine that cannot answer yields None, so the menu shows
nothing instead of a guess.
"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

WEEK_MINUTES, SHORT_MINUTES = 10080, 300
_TTL, _FAIL_TTL = 300, 60
_TIMEOUT = 20
_CACHE = {}
_LOCKS = {name: threading.Lock() for name in ('codex', 'claude', 'antigravity')}


def _window(used, resets_at):
    if isinstance(used, bool) or not isinstance(used, (int, float)) or not 0 <= used <= 1000:
        return None
    if isinstance(resets_at, str):
        try:
            resets_at = datetime.fromisoformat(resets_at.replace('Z', '+00:00')).timestamp()
        except ValueError:
            resets_at = None
    valid = isinstance(resets_at, (int, float)) and not isinstance(resets_at, bool)
    return {'used': min(100, round(used)), 'resets_at': int(resets_at) if valid else None}


def parse_codex(result):
    limits = (result or {}).get('rateLimits') or {}
    found = {}
    for name in ('primary', 'secondary'):
        row = limits.get(name) or {}
        window = _window(row.get('usedPercent'), row.get('resetsAt'))
        if window:
            found[row.get('windowDurationMins')] = window
    if WEEK_MINUTES not in found:
        return None
    return {'': {'week': found[WEEK_MINUTES], 'short': found.get(SHORT_MINUTES), 'models': []}}


def parse_claude(result):
    limits = (result or {}).get('rate_limits') or {}

    def read(row):
        return _window(row.get('utilization'), row.get('resets_at')) if isinstance(row, dict) else None

    week = read(limits.get('seven_day'))
    if not week:
        return None
    models = [{'name': str(row['display_name'])[:40], **read(row)}
              for row in limits.get('model_scoped') or []
              if isinstance(row, dict) and row.get('display_name') and read(row)]
    return {'': {'week': week, 'short': read(limits.get('five_hour')), 'models': models[:8]}}


_AGY_LIMIT = re.compile(r'\s+- (Weekly|Five Hour) Limit Remaining: (\d+(?:\.\d+)?)%'
                        r'(?: \(resets (\d{4}-\d\d-\d\d \d\d:\d\d) ([+-])(\d\d):?(\d\d)?\))?\s*')


def parse_antigravity(text):
    groups, current = {}, None
    for line in str(text or '').splitlines():
        head = re.fullmatch(r'- \*\*(.+)\*\*\s*', line)
        if head:
            name = head[1].lower()
            key = 'gemini' if 'gemini' in name else 'claude-gpt' if 'claude' in name else None
            current = groups.setdefault(key, {'week': None, 'short': None, 'models': []}) if key else None
            continue
        row = _AGY_LIMIT.fullmatch(line)
        if not row or current is None:
            continue
        resets = None
        if row[3]:
            offset = timedelta(hours=int(row[5]), minutes=int(row[6] or 0)) * (-1 if row[4] == '-' else 1)
            resets = datetime.strptime(row[3], '%Y-%m-%d %H:%M').replace(tzinfo=timezone(offset)).timestamp()
        current['week' if row[1] == 'Weekly' else 'short'] = _window(100 - float(row[2]), resets)
    return {key: value for key, value in groups.items() if value['week']} or None


def _read_codex():
    from codex_appserver import _Connection
    if not shutil.which('codex'):
        return None
    conn = _Connection()
    try:
        conn.initialize(overall=_TIMEOUT)
        return parse_codex(conn.request('account/rateLimits/read', {'excludeResetCreditDetails': True},
                                        overall=_TIMEOUT))
    finally:
        conn.close()


def _read_claude():
    import claude_token
    from credstore import secrets_env
    # The same identity as a conversation, including a long-lived token when configured.
    env = claude_token.apply(secrets_env(os.environ, engine='claude'))
    binary = shutil.which('claude', path=env.get('PATH'))
    if not binary:
        return None
    requests = [{'subtype': 'initialize'}, {'subtype': 'get_usage', 'skip_behaviors': True}]
    with tempfile.TemporaryDirectory(prefix='caroline-quota-') as cwd:
        proc = subprocess.Popen([binary, '-p', '--input-format', 'stream-json', '--output-format',
                                 'stream-json', '--verbose', '--no-session-persistence',
                                 '--strict-mcp-config', '--setting-sources', ''],
                                cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
        timer = threading.Timer(_TIMEOUT, proc.kill)
        timer.daemon = True
        timer.start()
        try:
            for index, request in enumerate(requests):
                proc.stdin.write(json.dumps({'type': 'control_request', 'request_id': 'quota-%d' % index,
                                             'request': request}).encode() + b'\n')
            proc.stdin.flush()
            for line in proc.stdout:
                frame = json.loads(line)
                reply = frame.get('response') if isinstance(frame, dict) else None
                if isinstance(reply, dict) and reply.get('request_id') == 'quota-1':
                    return parse_claude(reply.get('response'))
            return None
        finally:
            timer.cancel()
            proc.kill()
            proc.wait(timeout=5)
            proc.stdout.close()
            try:
                proc.stdin.close()
            except OSError:
                pass


def _read_antigravity():
    from engines import antigravity as agy
    executable = shutil.which(agy.SPEC.bin)
    if sys.platform != 'darwin' or not executable:
        return None
    # `agy usage` reads the account of the default profile; Caroline signs in to its own.
    profile = agy.profile_dir(agy._default_data_dir())
    agy.prepare_profile(profile)
    env = {k: v for k, v in os.environ.items() if k.upper() in agy._PROBE_ENV_KEYS}
    session, commands, text = '', set(), []

    def on_frame(frame):
        update = (frame.get('params') or {}).get('update') or {}
        if update.get('sessionUpdate') == 'available_commands_update':
            commands.update(row.get('name') for row in update.get('availableCommands') or [])
        elif update.get('sessionUpdate') == 'agent_message_chunk':
            text.append(str((update.get('content') or {}).get('text') or ''))
        return 'id' not in frame

    with tempfile.TemporaryDirectory(prefix='caroline-quota-') as cwd:
        conn = agy._load_acp_module().AcpConnection(subprocess.Popen(
            [executable, 'acp', '--gemini-dir', profile], cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
        try:
            conn.exchange('initialize', {'protocolVersion': 1, 'clientCapabilities': {
                'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False}},
                timeout=5, on_frame=on_frame)
            setup = conn.exchange('session/new', {'cwd': os.path.realpath(cwd), 'mcpServers': []},
                                  timeout=8, on_frame=on_frame)
            session = str(setup.get('sessionId') or '')
            deadline = time.monotonic() + 3
            while not commands and time.monotonic() < deadline:
                try:
                    frame = conn.frames.get(timeout=.2)
                except queue.Empty:
                    continue
                if not isinstance(frame, dict):
                    return None
                on_frame(frame)
            # Without the built-in command, the text would reach a model and cost quota.
            if not session or 'usage' not in commands:
                return None
            text.clear()
            conn.exchange('session/prompt', {'sessionId': session,
                          'prompt': [{'type': 'text', 'text': '/usage'}]}, timeout=10, on_frame=on_frame)
            return parse_antigravity(''.join(text))
        finally:
            conn.close()
            agy._remove_temp_session(profile, session)


_READERS = {'codex': _read_codex, 'claude': _read_claude, 'antigravity': _read_antigravity}


def _log(engine, exc):
    try:
        import deskcfg
        deskcfg.log('engine-quota', '%s 剩余额度读取失败：%s' % (engine, type(exc).__name__))
    except Exception:
        pass


def _quota(engine):
    # Concurrent menus share one read; an old number is never served as current.
    with _LOCKS[engine]:
        at, value = _CACHE.get(engine, (None, None))
        if at is not None and time.monotonic() - at < (_TTL if value else _FAIL_TTL):
            return value
        try:
            value = _READERS[engine]()
        except Exception as exc:
            _log(engine, exc)
            value = None
        _CACHE[engine] = (time.monotonic(), value)
        return value


def _same_openai_account():
    """Pi keeps its own OpenAI login; Codex numbers apply only to the same account."""
    def read(path):
        try:
            value = json.loads(Path(path).expanduser().read_text(encoding='utf-8'))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    codex = read(Path(os.environ.get('CODEX_HOME') or '~/.codex') / 'auth.json')
    pi = read(Path(os.environ.get('PI_CODING_AGENT_DIR') or '~/.pi/agent') / 'auth.json')
    account = (codex.get('tokens') or {}).get('account_id')
    return bool(account) and account == (pi.get('openai-codex') or {}).get('accountId')


def for_menu(engine):
    """Quota by model-menu group for one engine; groups without a reading are absent."""
    if engine in _READERS:
        value = _quota(engine) or {}
    elif engine in ('pi', 'freehand') and _same_openai_account():
        quota = (_quota('codex') or {}).get('')
        value = {'openai-codex': quota} if quota else {}
    else:
        value = {}
    now = time.time()
    # Past its reset the percentage describes the previous window.
    return {key: row for key, row in value.items()
            if not row['week']['resets_at'] or row['week']['resets_at'] > now}
