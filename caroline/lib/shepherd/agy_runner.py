"""Unified Shepherd execution over Google's official `agy acp` process.

Caroline never reads agy's credentials or conversation database. One Shepherd
Binding owns one native agy session inside Caroline's dedicated agy profile; the
session id is the disposable Working Context. A lost or unloadable session is
only a cache miss: the turn is rebuilt from the verified archive.
"""
import json
import os
import shutil
import threading
import time
import uuid

from .agy_codec import (CONTENT_UPDATES, TERMINAL_TOOL_STATUS, history_resource,
                        reviewed_update)
from .host_env import child_env as _child_env
from .store import Conflict, InvalidState

PROFILE_ENV = 'CAROLINE_AGY_PROFILE'
# The agy process lives for one turn only, so nothing it leaves running survives.
FOREGROUND_PROMPT = ('命令须在前台执行，等它结束并拿到结果后再继续；不要把命令转入后台，'
                     '也不要用定时器或稍后唤醒来等待结果。本回合结束时进程随即关闭，'
                     '后台命令和定时器都不会继续运行。')


def turn_system_prompt(system_text):
    """System rules for a main turn: Caroline's text plus the one-turn process rule."""
    import prompt_locale
    rule = prompt_locale.text(FOREGROUND_PROMPT, prompt_locale.detect(system_text))
    return '\n\n'.join(part for part in (str(system_text or ''), rule) if part)
AUTH_REQUIRED = -32000
SETUP_TIMEOUT = 90
MODES = ('default', 'accept-edits', 'plan', 'auto')
EFFORT_ORDER = ('off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')
STOP = {'end_turn': 'completed', 'max_tokens': 'completed', 'max_turn_requests': 'completed',
        'refusal': 'completed', 'cancelled': 'interrupted_confirmed'}
_EXACT_KEYS = frozenset(('command', 'commandline', 'cwd', 'path', 'file_path'))
_NOOP = {'jsonrpc': '2.0', 'method': '$/desk/noop'}
# Streaming chunks are coalesced before the FULL-sync archive write; a crash can
# lose at most this much not-yet-flushed assistant text of an unfinished turn.
CHUNK_FLUSH_SECONDS = 2.0
CHUNK_FLUSH_CHARS = 8192


class AcpRemote(Conflict):
    def __init__(self, code, method):
        self.code = code if type(code) is int else None
        super().__init__('Antigravity 要求登录；请先在设置中完成 Google 登录'
                         if self.code == AUTH_REQUIRED
                         else f'Antigravity 拒绝了 {method} 请求')


class _Acp:
    """JSON-RPC over the runner's owned NativeProcess; one reader, one writer."""

    def __init__(self, process, *, serial=0):
        self.process = process
        self.frames = process.events()
        self.serial = int(serial or 0)

    def send(self, **frame):
        try:
            self.process.send({'jsonrpc': '2.0', **frame})
        except (OSError, ValueError):
            raise Conflict('Antigravity 的 ACP 连接已断开') from None

    def call(self, method, params, on_frame):
        self.serial += 1
        serial = self.serial
        self.send(id=serial, method=method, params=params)
        for frame in self.frames:
            if frame.get('jsonrpc') != '2.0':
                raise Conflict('Antigravity 返回了无效的 ACP 数据帧')
            if 'method' in frame:
                if not isinstance(frame['method'], str):
                    raise Conflict('Antigravity 返回了无效的 ACP 调用')
                on_frame(frame)
                continue
            if type(frame.get('id')) is not int or frame['id'] != serial:
                raise Conflict('Antigravity 返回了不匹配的 ACP 请求编号')
            if 'error' in frame:
                error = frame['error']
                raise AcpRemote(error.get('code') if isinstance(error, dict) else None, method)
            if not isinstance(frame.get('result'), dict):
                raise Conflict('Antigravity 返回了无效的 ACP 请求结果')
            return frame['result']
        raise Conflict('Antigravity 进程退出，未确认 ACP 请求结果')


def _native_session(checkpoint):
    native = (checkpoint or {}).get('payload', {}).get('native')
    if (isinstance(native, list) and len(native) == 1 and isinstance(native[0], dict)
            and native[0].get('type') == 'agy_session'):
        session = native[0].get('session_id')
        if _valid_session(session):
            return session
    return ''


def _valid_session(value):
    return (isinstance(value, str) and 0 < len(value) <= 200
            and all(c.isascii() and (c.isalnum() or c in '-_') for c in value))


def _fallback_items(checkpoint):
    native = (checkpoint or {}).get('payload', {}).get('native')
    if isinstance(native, dict) and native.get('degraded_checkpoint_id'):
        return list(native.get('items') or [])
    return []


def _option(result, name):
    for row in result.get('configOptions') or []:
        if isinstance(row, dict) and row.get('id') == name:
            return row
    return {}


def _current_config(options_list):
    out = {}
    for row in options_list if isinstance(options_list, list) else ():
        if isinstance(row, dict) and isinstance(row.get('id'), str):
            value = row.get('currentValue')
            if isinstance(value, str):
                out[row['id']] = value
    return out


def _choices(options_list, name):
    """Values agy offers now; None when it does not enumerate them."""
    for row in options_list if isinstance(options_list, list) else ():
        if isinstance(row, dict) and row.get('id') == name:
            rows = row.get('options')
            return ([item['value'] for item in rows
                     if isinstance(item, dict) and isinstance(item.get('value'), str)]
                    if isinstance(rows, list) else None)
    return []


def supported_effort(requested, offered):
    """The highest offered level not above the request; '' keeps the native level."""
    if offered is None or requested in offered:
        return requested
    if requested not in EFFORT_ORDER:
        return ''
    limit = EFFORT_ORDER.index(requested)
    lower = [value for value in EFFORT_ORDER[:limit] if value in offered]
    return lower[-1] if lower else ''


def own_rounds(store_root, binding):
    """Sequence numbers this Binding produced; its native session already holds them."""
    from .service import Service
    state = Service(store_root).coordinator.state(binding['conversation_id'])
    return {row.get('seq') for row in (state.get('rounds') or [])
            if row.get('producer_binding_id') == binding['binding_id']}


def _own_rounds(runner):
    return own_rounds(runner.connector.store_root, runner.binding)


def _index_path(store_root, binding_id):
    if not _valid_session(binding_id):
        raise InvalidState('Antigravity Binding 标识无效')
    return os.path.join(os.path.abspath(store_root), 'native', 'antigravity', binding_id + '.json')


def remember_session(store_root, binding_id, profile, session):
    """Caroline-owned list of the native sessions a Binding created, used only to delete them."""
    path = _index_path(store_root, binding_id)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    try:
        with open(path, encoding='utf-8') as stream:
            value = json.load(stream)
    except (OSError, ValueError):
        value = {}
    sessions = [row for row in value.get('sessions') or [] if _valid_session(row)]
    if session not in sessions:
        sessions.append(session)
    with open(path + '.tmp', 'w', encoding='utf-8') as stream:
        os.chmod(path + '.tmp', 0o600)
        json.dump({'profile': os.path.realpath(profile), 'sessions': sessions[-64:]}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(path + '.tmp', path)


def remove_session_files(profile, session):
    """Delete one native session by exact id. agy has no ACP delete; contents are never read."""
    if not _valid_session(session) or not profile or os.path.islink(profile):
        return
    root = os.path.join(profile, 'antigravity-cli')
    for name in ('conversations/%s.db', 'conversations/%s.db-wal', 'conversations/%s.db-shm',
                 'annotations/%s.pbtxt'):
        try:
            os.unlink(os.path.join(root, name % session))
        except OSError:
            pass
    brain = os.path.join(root, 'brain', session)
    if os.path.isdir(brain) and not os.path.islink(brain):
        shutil.rmtree(brain, ignore_errors=True)


def forget_binding(store_root, binding_id):
    """Physical delete: remove every native session this Binding created, then the list."""
    try:
        path = _index_path(store_root, binding_id)
        with open(path, encoding='utf-8') as stream:
            value = json.load(stream)
    except (OSError, ValueError, InvalidState):
        return
    profile = value.get('profile')
    if isinstance(profile, str) and os.path.isabs(profile) and os.path.realpath(profile) == profile:
        for session in value.get('sessions') or []:
            remove_session_files(profile, session)
    for name in (path, path + '.tmp'):
        try:
            os.unlink(name)
        except OSError:
            pass


def _open_session(call, caps, session, params):
    """Resume without replay when agy offers it; `session/load` replays the whole history."""
    sessions = caps.get('sessionCapabilities')
    if isinstance(sessions, dict) and isinstance(sessions.get('resume'), dict):
        return call('session/resume', {**params, 'sessionId': session})
    if caps.get('loadSession') is True:
        return call('session/load', {**params, 'sessionId': session})
    return None


def run_sidecar(*, binary, profile, cwd, env, system, session, history, prompt, timeout, run,
                on_timeout=None, on_forked=None, model=''):
    """One read-only side question (recap, title, peer) that never touches the Binding.

    A fork of the native session answers with the real context; without one, the
    verified history travels as an inert resource. The side session runs in agy's
    plan mode, every permission request is refused, and its files are removed.
    """
    from .runner_process import NativeProcess
    process = NativeProcess([binary, 'acp', '--gemini-dir', profile], cwd=cwd, env=_child_env(env),
                            timeout=timeout, hard_timeout=timeout, cancel_frame=_NOOP,
                            on_process=run.bind, on_timeout=on_timeout)
    acp = _Acp(process)
    state = {'session': '', 'text': []}

    def on_frame(frame):
        method, params = frame['method'], frame.get('params')
        if method == 'auth_required' and 'id' not in frame:
            raise AcpRemote(AUTH_REQUIRED, method)
        if method == 'session/request_permission' and 'id' in frame:
            return acp.send(id=frame['id'], result={'outcome': {'outcome': 'cancelled'}})
        if method == 'session/update' and 'id' not in frame:
            value = params.get('update') if isinstance(params, dict) else None
            if (state['session'] and isinstance(value, dict)
                    and params.get('sessionId') == state['session']
                    and value.get('sessionUpdate') == 'agent_message_chunk'):
                content = value.get('content')
                if (isinstance(content, dict) and content.get('type') == 'text'
                        and isinstance(content.get('text'), str)):
                    state['text'].append(content['text'])
            return
        if 'id' in frame:
            acp.send(id=frame['id'], error={'code': -32601, 'message': 'Client capability not enabled'})

    def call(method, params):
        return acp.call(method, params, on_frame)

    side = ''
    try:
        hello = call('initialize', {'protocolVersion': 1, 'clientCapabilities': {
            'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False}})
        if type(hello.get('protocolVersion')) is not int or hello['protocolVersion'] != 1:
            raise Conflict('Antigravity 未协商 ACP v1 协议')
        caps = hello.get('agentCapabilities') if isinstance(hello.get('agentCapabilities'), dict) else {}
        params = {'cwd': os.path.realpath(cwd), 'mcpServers': [],
                  **({'_meta': {'antigravity': {'systemPrompt': {'append': system}}}} if system else {})}
        sessions = caps.get('sessionCapabilities')
        forked = False
        if session and isinstance(sessions, dict) and isinstance(sessions.get('fork'), dict):
            try:
                side = call('session/fork', {**params, 'sessionId': session}).get('sessionId')
                forked = True
                if on_forked:
                    on_forked()  # The fork is a frozen copy; the source may move on.
            except AcpRemote as error:
                if error.code == AUTH_REQUIRED:
                    raise
        if not forked:
            if session:
                return None  # Caller rebuilds the request from verified history.
            side = call('session/new', params).get('sessionId')
        if not _valid_session(side) or side == session:
            side = ''
            raise Conflict('Antigravity 未返回有效的支线会话标识')
        confirmed = call('session/set_config_option',
                         {'sessionId': side, 'configId': 'mode', 'value': 'plan'})
        if _option(confirmed, 'mode').get('currentValue') != 'plan':
            raise Conflict('Antigravity 未确认只读模式，支线未发送')
        if model:
            confirmed = call('session/set_config_option',
                             {'sessionId': side, 'configId': 'model', 'value': model})
            if _option(confirmed, 'model').get('currentValue') != model:
                raise Conflict('Antigravity 未确认所选模型，支线未发送')
        if history and (not isinstance(caps.get('promptCapabilities'), dict)
                        or caps['promptCapabilities'].get('embeddedContext') is not True):
            raise Conflict('Antigravity 未声明支持附带历史，支线未发送')
        if run.cancelled.is_set():
            return ''
        state['session'] = side
        prompt_blocks = [{'type': 'text', 'text': prompt}]
        if history:
            prompt_blocks.append(history_resource(history))
        result = call('session/prompt', {'sessionId': side, 'prompt': prompt_blocks})
        if result.get('stopReason') != 'end_turn':
            return ''
        return ''.join(state['text'])
    finally:
        try:
            if side and process.proc.poll() is None:
                acp.send(id=acp.serial + 1, method='session/close', params={'sessionId': side})
        except Conflict:
            pass
        process.close()
        run.unbind(process.proc)
        if side:
            remove_session_files(profile, side)


def run_agy(runner, prompt, rounds, checkpoint, dispatch, locate):
    binary = shutil.which('agy')
    if not binary:
        raise Conflict('未找到官方 agy CLI；请先安装 Google Antigravity CLI')
    profile = str(runner.env.get(PROFILE_ENV) or '')
    if not profile:
        raise InvalidState('Antigravity 登录目录未配置')
    from engines.antigravity import prepare_profile
    prepare_profile(profile)
    from .coordinator import digest
    from .execution_budget import runner_timeouts
    from .resident_process import ResidentProcess, acquire, drop, enabled
    from .unified_runners import _resident_writer_lock

    connector, options = runner.connector, runner.options
    cwd = os.path.realpath(connector.native_cwd)
    child_env = _child_env(runner.env, turn=True)
    compact = runner.operation == 'compact'
    mode = str(options.get('mode') or 'default')
    mode = mode if mode in MODES else 'default'
    skip_permissions = (mode == 'auto') and not compact
    system_prompt = turn_system_prompt(runner.system_text)
    command = [binary, 'acp', '--gemini-dir', profile]
    if skip_permissions:
        command.append('--dangerously-skip-permissions')
    resident = False
    resident_created = False
    if not compact and enabled() and hasattr(runner, 'execution') and hasattr(runner, 'expected_offset'):
        budget = runner_timeouts(options, idle_timeout=runner.timeout)
        host_key = digest({
            'binary': os.path.abspath(binary),
            'profile': os.path.realpath(profile),
            'cwd': cwd,
            'system': system_prompt,
            'env': digest(child_env),
            'skip_permissions': skip_permissions,
            **({'context_floor': runner._context_floor}
               if getattr(runner, '_context_floor', 0) else {}),
        })

        def create():
            runner.execution.spawning()
            return ResidentProcess(
                command, cwd=cwd, env=child_env, cancel_frame=_NOOP,
                lock_path=_resident_writer_lock(connector))

        acquire_kwargs = ({'timing': runner.phase_timing}
                          if getattr(runner, 'phase_timing', None) else {})
        process, resident_created = acquire(
            runner.binding['binding_id'], host_key, runner.expected_offset - 1, create,
            **acquire_kwargs)
        host = getattr(process, '_agy_host', None)
        expected_session = _native_session(checkpoint)
        if not resident_created and (not isinstance(host, dict) or not host.get('session')
                or (expected_session and host.get('session') != expected_session)):
            drop(runner.binding['binding_id'], process)
            process, resident_created = acquire(
                runner.binding['binding_id'], host_key, runner.expected_offset - 1, create,
                **acquire_kwargs)
        runner._resident_candidate = process
        runner.execution.register(process.proc)
        runner.process = process
        if runner.on_process:
            runner.on_process(process.proc)
        process.begin(timeout=budget['idle_timeout'], hard_timeout=budget['hard_timeout'],
                      on_stall=runner.on_stall)
        resident = True
    else:
        drop(runner.binding['binding_id'])
        process = runner._native_process(command, _NOOP, env=child_env)
    timing = getattr(runner, 'phase_timing', None)
    if timing is not None:
        timing.resident(resident, resident and not resident_created)
    if runner.on_runtime:
        try:
            runner.on_runtime({'resident': resident,
                               'resident_reused': bool(resident and not resident_created)})
        except Exception:
            pass  # Diagnostic metadata cannot alter native dispatch.
    reused_host = getattr(process, '_agy_host', None) if (resident and not resident_created) else None
    acp = _Acp(process, serial=(reused_host.get('serial', 0) if isinstance(reused_host, dict) else 0))
    state = {'active': False, 'session': '', 'pending': None, 'pending_at': 0.0,
             'unreviewed': set(), 'open_tools': set()}

    def flush():
        pending = state['pending']
        if pending is not None:
            state['pending'] = None
            runner._capture('agy_update', [pending])

    def update(value):
        kind = value.get('sessionUpdate')
        if not reviewed_update(value):
            # Name only: an unreviewed native body never enters the archive.
            label = str(kind)[:80]
            if label not in state['unreviewed'] and len(state['unreviewed']) < 16:
                state['unreviewed'].add(label)
                flush()
                connector.archive.append(runner.binding, runner.round_id,
                                         {'type': 'runtime', 'agy_unreviewed_update': label})
            return
        if kind in ('tool_call', 'tool_call_update') and isinstance(value.get('toolCallId'), str):
            if value.get('status') in TERMINAL_TOOL_STATUS:
                state['open_tools'].discard(value['toolCallId'])
            else:
                state['open_tools'].add(value['toolCallId'])
        if kind in CONTENT_UPDATES:
            runner.context_tracker.progress = True
            process._touch({'type': 'progress'})
            if compact:
                return  # The native summary is agy's working context, never public history.
        content = value.get('content')
        chunk = (kind in ('agent_message_chunk', 'agent_thought_chunk')
                 and isinstance(content, dict) and content.get('type') == 'text'
                 and isinstance(content.get('text'), str))
        pending = state['pending']
        if chunk:
            if pending is not None and pending['sessionUpdate'] == kind:
                pending['content']['text'] += content['text']
            else:
                flush()
                state['pending'] = {'sessionUpdate': kind,
                                    'content': {'type': 'text', 'text': content['text']}}
                state['pending_at'] = time.monotonic()
            pending = state['pending']
            if (len(pending['content']['text']) >= CHUNK_FLUSH_CHARS
                    or time.monotonic() - state['pending_at'] >= CHUNK_FLUSH_SECONDS):
                flush()
        else:
            flush()
            runner._capture('agy_update', [value])
        if runner.on_event:
            runner.on_event({'type': 'agy_update', 'update': value})

    def permission(frame):
        params = frame.get('params')
        rpc_id = frame['id']

        def answer(option):
            value = {'outcome': 'selected', 'optionId': option} if option else {'outcome': 'cancelled'}
            acp.send(id=rpc_id, result={'outcome': value})

        if (not state['active'] or runner.cancelled.is_set() or not isinstance(params, dict)
                or params.get('sessionId') != state['session']):
            return answer(None)
        rows = params.get('options')
        choices, seen = {}, set()
        if not isinstance(rows, list) or len(rows) > 16:
            return answer(None)
        for row in rows:
            option_id = row.get('optionId') if isinstance(row, dict) else None
            if (not isinstance(option_id, str) or not option_id or len(option_id) > 256
                    or option_id in seen):
                return answer(None)
            seen.add(option_id)
            if isinstance(row.get('kind'), str):
                choices.setdefault(row['kind'], option_id)
        once, deny = choices.get('allow_once'), choices.get('reject_once')
        tool = params.get('toolCall') if isinstance(params.get('toolCall'), dict) else {}
        title = tool.get('title')
        if not once or not isinstance(title, str) or not 0 < len(title.strip()) <= 500:
            return answer(deny)
        details = {'command': title}
        raw = tool.get('rawInput')
        if isinstance(raw, dict):
            for key, value in raw.items():
                if isinstance(key, str) and isinstance(value, str) and len(details) < 8:
                    if len(value) > 2000 and key.lower() in _EXACT_KEYS:
                        # Never ask the user to approve a command or path they cannot see whole.
                        return answer(deny)
                    details[key[:40]] = (value if len(value) <= 20000 else
                                         value[:20000] + '\n…[另有 %d 字未显示]' % (len(value) - 20000))
        flush()
        call_id = str(tool.get('toolCallId') or '')[:200]
        connector.archive.append(runner.binding, runner.round_id, {
            'type': 'runtime', 'agy_permission': {'tool_call_id': call_id,
                                                  'kind': str(tool.get('kind') or '')[:40]}})
        decision = {'allow': False}
        if runner.on_permission:
            decision = runner.on_permission({
                'id': 'agy_' + uuid.uuid4().hex, 'tool': 'Antigravity',
                'title': title, 'input': details})
            if not isinstance(decision, dict):
                decision = {'allow': bool(decision)}
        allowed = decision.get('allow') is True and not runner.cancelled.is_set()
        connector.archive.append(runner.binding, runner.round_id, {
            'type': 'runtime', 'agy_permission_result': {
                'tool_call_id': call_id, 'allowed': allowed}})
        if runner.cancelled.is_set():
            return answer(None)
        answer(once if allowed else deny)

    def on_frame(frame):
        method, params = frame['method'], frame.get('params')
        if 'id' in frame and type(frame['id']) not in (int, str):
            raise Conflict('Antigravity 返回了无效的 ACP 调用')
        if method == 'session/request_permission' and 'id' in frame:
            return permission(frame)
        if method == 'auth_required' and 'id' not in frame:
            raise AcpRemote(AUTH_REQUIRED, method)
        if method == 'session/update' and 'id' not in frame:
            # Load-time replay and foreign sessions are never this turn's source.
            if (state['active'] and isinstance(params, dict)
                    and params.get('sessionId') == state['session']
                    and isinstance(params.get('update'), dict)):
                update(params['update'])
            return
        if 'id' in frame:
            # Caroline declares no ACP file or terminal capability.
            acp.send(id=frame['id'], error={'code': -32601, 'message': 'Client capability not enabled'})

    def call(method, params):
        return acp.call(method, params, on_frame)

    system = {'_meta': {'antigravity': {'systemPrompt': {
        'append': system_prompt}}}}
    session_params = {'cwd': cwd, 'mcpServers': [], **system}
    terminal = ''
    setup_guard = threading.Timer(SETUP_TIMEOUT, process._kill)
    setup_guard.daemon = True
    setup_guard.start()
    try:
        if runner.cancelled.is_set():
            if resident:
                process.cancel()
            raise Conflict('Unified turn cancelled before dispatch')
        try:
            if isinstance(reused_host, dict):
                caps = reused_host['caps']
                session = reused_host['session']
                config_options = list(reused_host.get('config_options') or [])
                config_dirty = False
                history = _fallback_items(checkpoint)
                own = _own_rounds(runner)
            else:
                hello = call('initialize', {'protocolVersion': 1, 'clientCapabilities': {
                    'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False}})
                if type(hello.get('protocolVersion')) is not int or hello['protocolVersion'] != 1:
                    raise Conflict('Antigravity 未协商 ACP v1 协议')
                caps = hello.get('agentCapabilities') if isinstance(hello.get('agentCapabilities'), dict) else {}
                session = _native_session(checkpoint)
                setup = None
                if session:
                    try:
                        setup = _open_session(call, caps, session, session_params)
                    except AcpRemote as error:
                        if error.code == AUTH_REQUIRED:
                            raise
                        setup = None
                history = _fallback_items(checkpoint)
                if setup is None:
                    if session:
                        # The cached native session is gone: rebuild from verified history.
                        _key, checkpoint, rounds = connector.context(
                            {**runner._context_options, '_skip_native_checkpoint': True})
                        history = _fallback_items(checkpoint)
                    setup = call('session/new', session_params)
                    session = setup.get('sessionId')
                    if not _valid_session(session):
                        raise Conflict('Antigravity 未返回有效会话标识')
                    remember_session(connector.store_root, runner.binding['binding_id'], profile, session)
                    own = set()
                else:
                    own = _own_rounds(runner)
                config_options = (setup.get('configOptions')
                                  if isinstance(setup.get('configOptions'), list) else [])
                config_dirty = True
            state['session'] = session
            for row in rounds:
                if row.get('seq') not in own:
                    history.extend(connector.encode(row))
            current = _current_config(config_options)
            if current.get('mode') != mode:
                confirmed = call('session/set_config_option',
                                 {'sessionId': session, 'configId': 'mode', 'value': mode})
                if _option(confirmed, 'mode').get('currentValue') != mode:
                    raise Conflict('Antigravity 未确认审批模式，消息未发送')
                if isinstance(confirmed.get('configOptions'), list):
                    config_options = confirmed['configOptions']
                    current = _current_config(config_options)
                else:
                    current['mode'] = mode
                config_dirty = True
            # One Binding keeps one native session across model changes, as agy's
            # own UI does; the selection is therefore not part of the context key.
            model = str(options.get('_agy_model') or '')
            if model and model != 'default' and current.get('model') != model:
                offered = _choices(config_options, 'model')
                if offered and model not in offered:
                    # Never substitute another model: cost and behavior are the user's choice.
                    raise Conflict(f'Antigravity 当前不提供所选模型 {model[:120]}，'
                                   '消息未发送；请在模型菜单中改选')
                confirmed = call('session/set_config_option',
                                 {'sessionId': session, 'configId': 'model', 'value': model})
                if _option(confirmed, 'model').get('currentValue') != model:
                    raise Conflict('Antigravity 未确认所选模型，消息未发送')
                if isinstance(confirmed.get('configOptions'), list):
                    config_options = confirmed['configOptions']
                    current = _current_config(config_options)
                else:
                    current['model'] = model
                config_dirty = True
            # Levels differ per model and some models have none. A saved level the
            # model lacks must not make every message in the session unsendable.
            requested = str(options.get('effort') or '')
            effort = supported_effort(requested, _choices(config_options, 'thought_level'))
            confirmed = None
            if effort and current.get('thought_level') != effort:
                try:
                    confirmed = call('session/set_config_option',
                                     {'sessionId': session, 'configId': 'thought_level', 'value': effort})
                except AcpRemote as error:
                    if error.code == AUTH_REQUIRED:
                        raise
                    effort = ''  # Rejected although offered: keep the native level.
            if confirmed is not None:
                if _option(confirmed, 'thought_level').get('currentValue') != effort:
                    raise Conflict('Antigravity 未确认推理强度，消息未发送')
                if isinstance(confirmed.get('configOptions'), list):
                    config_options = confirmed['configOptions']
                    current = _current_config(config_options)
                else:
                    current['thought_level'] = effort
                config_dirty = True
            actual = current.get('model', '')
            actual = actual[:120] if isinstance(actual, str) else ''
            if runner.on_event and config_dirty and config_options:
                runner.on_event({'type': 'agy_config', 'options': config_options})
            if runner.on_event and requested and effort != requested:
                runner.on_event({'type': 'agy_effort', 'model': actual, 'requested': requested,
                                 'applied': str(current.get('thought_level') or '')})
            frame = runner.user_frame if isinstance(runner.user_frame, list) else None
            blocks = list(frame) if frame is not None else [{'type': 'text', 'text': prompt}]
            if compact:
                # agy's own slash command; verified to keep earlier facts answerable.
                blocks = [{'type': 'text', 'text': '/compact'}]
            if any(block.get('type') == 'image' for block in blocks):
                prompt_caps = caps.get('promptCapabilities')
                if not isinstance(prompt_caps, dict) or prompt_caps.get('image') is not True:
                    raise Conflict('当前 Antigravity 模型未声明支持图片，消息未发送')
            if history and (not isinstance(caps.get('promptCapabilities'), dict)
                            or caps['promptCapabilities'].get('embeddedContext') is not True):
                raise Conflict('Antigravity 未声明支持附带历史，消息未发送')
            # Place the user's current turn before attached history so agy's tail
            # truncation can never amputate the user request itself.
            content = blocks + ([history_resource(history)] if history else [])
        finally:
            setup_guard.cancel()
        if runner.cancelled.is_set():
            raise Conflict('Unified turn cancelled before dispatch')
        dispatch(process=process.proc)
        if locate:
            locate({'turn_id': runner.round_id})
        connector.archive.append(runner.binding, runner.round_id, {
            'type': 'runtime', 'agy_session': {'model': actual, 'mode': mode,
                                               'history_rows': len(history)}})
        if runner.on_event and actual:
            runner.on_event({'type': 'agy_model', 'model': actual})
        process.cancel_frame = {'jsonrpc': '2.0', 'method': 'session/cancel',
                                'params': {'sessionId': session}}
        state['active'] = True
        if runner.cancelled.is_set():
            process.cancel()
        try:
            result = call('session/prompt', {'sessionId': session, 'prompt': content})
        except AcpRemote as error:
            # A dispatched request that the native side rejects is durable
            # failure evidence, not an unknown outcome.
            flush()
            connector.archive.append(runner.binding, runner.round_id, {
                'type': 'runtime', 'agy_error': {'code': error.code}})
            if runner.on_event:
                runner.on_event({'type': 'agy_error', 'message': str(error),
                                 'auth': error.code == AUTH_REQUIRED})
            terminal = 'failed_recoverable'
            return terminal
        flush()
        reason = result.get('stopReason')
        if not isinstance(reason, str) or reason not in STOP:
            raise Conflict('Antigravity 未返回已知的回合终态；请求未重发')
        usage = result.get('usage') if isinstance(result.get('usage'), dict) else {}
        usage = {key: value for key, value in usage.items()
                 if isinstance(key, str) and type(value) is int}
        connector.archive.append(runner.binding, runner.round_id, {
            'type': 'runtime', 'agy_terminal': {'stop_reason': reason, 'usage': usage}})
        if runner.on_event and usage:
            runner.on_event({'type': 'agy_usage', 'usage': usage})
        if runner.on_event:
            # Presentation: text after the last tool step becomes the answer.
            runner.on_event({'type': 'agy_terminal'})
        terminal = 'interrupted_confirmed' if runner.cancelled.is_set() else STOP[reason]
        if terminal == 'completed' and state['open_tools'] and not compact:
            # agy may end its prompt while a command it moved to the background is
            # still running, expecting its own timer to wake it later. This process
            # is closed with the turn, so that work stops here. Say so instead of
            # sealing a "completed" turn whose tool calls never returned.
            count = len(state['open_tools'])
            connector.archive.append(runner.binding, runner.round_id, {
                'type': 'runtime', 'agy_unfinished_tools': {'count': count}})
            if runner.on_event:
                runner.on_event({'type': 'agy_error', 'auth': False, 'message': (
                    'Antigravity 结束回合时仍有 %d 个工具调用没有返回结果（通常是转入后台的命令）。'
                    'Caroline 在回合结束时关闭 agy 进程，后台命令不会继续运行；请求未重发。' % count)})
            terminal = 'failed_recoverable'
        if compact:
            if terminal == 'completed' and reason != 'end_turn':
                terminal = 'failed_recoverable'
            connector.archive.append(runner.binding, runner.round_id, {
                'type': 'runtime', 'operation': 'compact',
                'terminal_evidence': {'status': terminal, 'stop_reason': reason}})
        if terminal == 'completed':
            runner.checkpoint = [{'type': 'agy_session', 'session_id': session, 'model': actual}]
            if resident:
                process._agy_host = {
                    'session': session,
                    'caps': caps,
                    'config_options': config_options,
                    'serial': acp.serial,
                }
        return terminal
    finally:
        setup_guard.cancel()
        process.cancel_frame = dict(_NOOP)
        if resident:
            process.finish()
            if terminal != 'completed':
                drop(runner.binding['binding_id'], process)
                runner._resident_candidate = None
                runner.process = None
        else:
            process.close()
