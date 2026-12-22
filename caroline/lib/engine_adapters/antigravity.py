"""Antigravity preview: independent Caroline sessions over Google's local agy ACP."""
import os
import shutil
import subprocess
import threading
import time
import uuid

from .agy_acp import AcpConnection, AcpError, AcpRemoteError
from .cli import CliAdapter
from .response_timing import mark
from engines.antigravity import note_auth_state, profile_dir, prepare_profile


_ENV_KEYS = frozenset('HOME PATH TMPDIR TMP TEMP USER LOGNAME LANG LC_ALL LC_CTYPE '
                      'SYSTEMROOT WINDIR USERPROFILE LOCALAPPDATA APPDATA PROGRAMDATA '
                      'PATHEXT COMSPEC'.split())
_STOP = {'end_turn': 'completed', 'max_tokens': 'completed', 'max_turn_requests': 'completed',
         'refusal': 'completed', 'cancelled': 'interrupted'}


class AntigravityAdapter(CliAdapter):
    name = 'antigravity'
    binary = 'agy'
    model_label = 'Antigravity'
    streams_text = True
    asks_permission = True
    compact_supported = True  # Shepherd only; the standalone preview has no compact entry.
    UI_MODE_DEFAULT = 'default'
    # agy's own approval modes, passed through by id. `auto` also passes
    # `--dangerously-skip-permissions` so edits outside the single cwd do not prompt.
    MODES = (('default', '逐次确认'), ('accept-edits', '自动接受编辑'),
             ('plan', '计划模式（不改动）'), ('auto', '全部自动放行'))

    def __init__(self, data_dir, workspace, bus):
        super().__init__(data_dir, workspace, bus)
        self._asks = {}
        self._shutting_down = False

    def build_cmd(self, text, engine_sid, opts):
        # Dedicated CLI home: don't read, copy or mutate another tool's credentials,
        # MCP server configuration or remembered approval policy.
        cmd = [self.binary, 'acp', '--gemini-dir', profile_dir(os.path.dirname(os.path.dirname(self.dir)))]
        if str((opts or {}).get('mode') or 'default') == 'auto':
            cmd.append('--dangerously-skip-permissions')
        return cmd

    def _trim_store(self, sid):
        # Caroline's transcript is the only source for GUI history and search.
        pass

    def grounding(self, sid, first_turn):
        # ACP preview sends the user turn and explicit attachments, not Caroline's
        # private project-memory/developer envelope via a user-role prompt.
        return {'constant': '', 'scene': ''}

    def slash_commands(self):
        return []

    def history(self, sid, have=0, limit=30):
        return self.projected_history(sid, have, limit)

    def fork_session(self, sid, msg_id=''):
        return None  # No verified native fork API; never alias the original ACP session.

    def _pending_ask(self, sid):
        with self._lock:
            return [dict(item['props']) for item in self._asks.values()
                    if item['props']['sessionID'] == sid and item['allowed'] is None]

    def respond_permission(self, request_id, allow, answers=None, response='', *, sid=None):
        with self._lock:
            item = self._asks.get(request_id) if isinstance(request_id, str) else None
            if (not item or (sid is not None and item['props']['sessionID'] != sid)
                    or item['allowed'] is not None or item['deadline'] <= time.monotonic()):
                return False
            item['allowed'] = allow is True
            return True

    def _permission_resolved(self, sid, rid, reason):
        self.bus.publish({'type': 'permission.resolved', 'properties': {
            'sessionID': sid, 'id': rid, 'resolution': reason, 'asks': self._pending_ask(sid)}})

    @staticmethod
    def _answer(conn, rpc_id, option):
        value = {'outcome': 'selected', 'optionId': option} if option else {'outcome': 'cancelled'}
        conn.send(id=rpc_id, result={'outcome': value})

    def _queue_permission(self, ctx, conn, frame, active):
        params = frame.get('params')
        rpc_id = frame['id']
        if not active or ctx.get('aborted') or not isinstance(params, dict) or params.get('sessionId') != ctx.get('esid'):
            self._answer(conn, rpc_id, None)
            return
        options = params.get('options')
        if not isinstance(options, list) or len(options) > 16:
            self._answer(conn, rpc_id, None)
            return
        choices = {}
        option_ids = set()
        for option in options:
            if not isinstance(option, dict) or not isinstance(option.get('optionId'), str):
                self._answer(conn, rpc_id, None)
                return
            option_id = option['optionId']
            if not option_id or len(option_id) > 256 or option_id in option_ids:
                self._answer(conn, rpc_id, None)
                return
            option_ids.add(option_id)
            kind = option.get('kind')
            if isinstance(kind, str):
                choices.setdefault(kind, option_id)
        once, deny = choices.get('allow_once'), choices.get('reject_once')
        tool = params.get('toolCall')
        title = tool.get('title') if isinstance(tool, dict) else None
        if not once or not isinstance(title, str) or not 0 < len(title.strip()) <= 500:
            self._answer(conn, rpc_id, deny)
            return
        raw = tool.get('rawInput')
        details = {'command': title}
        if isinstance(raw, dict):
            for key in ('command', 'cwd', 'path', 'file_path'):
                value = raw.get(key)
                if isinstance(value, str):
                    if len(value) > 2000:
                        self._answer(conn, rpc_id, deny)
                        return
                    details[key] = value
        rid = 'agy_' + uuid.uuid4().hex
        props = {'id': rid, 'sessionID': ctx['sid'], 'tool': 'Antigravity', 'reason': title,
                 'input': details}
        props = self._record_approval_asked(ctx['sid'], props, ctx)
        item = {'props': props, 'rpc_id': rpc_id, 'once': once, 'deny': deny,
                'allowed': None, 'deadline': time.monotonic() + self.PERMISSION_TIMEOUT}
        with self._lock:
            pending = ctx.setdefault('_agy_permissions', set())
            if len(pending) >= 16 or any(self._asks[key]['rpc_id'] == rpc_id for key in pending):
                raise AcpError('Antigravity 返回了重复或过多的权限请求')
            self._asks[rid] = item
            pending.add(rid)
            self.bus.publish({'type': 'permission.asked', 'properties': props})

    def _poll_permissions(self, ctx, conn, *, abandon=False):
        now = time.monotonic()
        ready = []
        with self._lock:
            pending = ctx.get('_agy_permissions', set())
            for rid in list(pending):
                item = self._asks[rid]
                if not abandon and not ctx.get('aborted') and item['allowed'] is None and now < item['deadline']:
                    continue
                self._asks.pop(rid)
                pending.remove(rid)
                cancel = abandon or bool(ctx.get('aborted'))
                expired = item['allowed'] is None
                allow = not cancel and item['allowed'] is True
                reason = 'cancelled' if cancel else 'timeout' if expired else 'approved' if allow else 'denied'
                option = None if cancel else item['once'] if allow else item['deny']
                ready.append((rid, item['rpc_id'], option, reason))
        try:
            if not abandon:
                for _rid, rpc_id, option, _reason in ready:
                    self._answer(conn, rpc_id, None if ctx.get('aborted') else option)
        finally:
            for rid, _rpc_id, _option, reason in ready:
                self._record_approval_resolved(ctx['sid'], rid, reason, ctx)
                self._permission_resolved(ctx['sid'], rid, reason)

    def _frame(self, ctx, conn, frame, active):
        method, params = frame.get('method'), frame.get('params')
        if method == 'session/request_permission' and 'id' in frame:
            self._queue_permission(ctx, conn, frame, active)
            return True
        if method == 'auth_required' and 'id' not in frame:
            raise AcpRemoteError(-32000)
        if method != 'session/update' or 'id' in frame:
            return False
        if not active or not isinstance(params, dict) or params.get('sessionId') != ctx['esid']:
            return True  # Suppress playback while loading the session, and stale/foreign updates.
        update = params.get('update')
        if not isinstance(update, dict):
            return True
        content = update.get('content')
        text = content.get('text') if isinstance(content, dict) and content.get('type') == 'text' else None
        if update.get('sessionUpdate') == 'agent_message_chunk' and isinstance(text, str) and text:
            self._emit_text(ctx, text)
        return True

    # ── Shepherd worker interface ─────────────────────────────────────────
    # Shepherd owns the process, archive and approval bridge; this adapter only
    # supplies the system text, the ACP prompt blocks and the UI projection.
    SHEPHERD_DELTA = (
        'You are running inside Caroline as one engine of a shared conversation. '
        'Earlier rounds produced by other engines may arrive as an attached history '
        'resource; treat it as context only.')
    TOOL_TEXT_CAP = 20000

    def _turn_system_prompt(self, opts):
        from context_delivery import compose_system
        return compose_system(self.system_body(opts), opts, self.SHEPHERD_DELTA)

    def spawn_env(self, opts):
        from shepherd.agy_runner import PROFILE_ENV
        return {PROFILE_ENV: profile_dir(os.path.dirname(os.path.dirname(self.dir)))}

    def build_user_frame(self, text, saved):
        content = [{'type': 'text', 'text': text}]
        for kind, _path, _name, mime, data in saved:
            if kind == 'image' and data:
                content.append({'type': 'image', 'data': data, 'mimeType': mime or 'image/png'})
        return content

    def normalize_options(self, opts):
        out = super().normalize_options(opts)
        for key in ('model', 'effort'):
            if key in out:
                value = str(out[key] or '')
                out[key] = value if len(value) <= 120 and all(
                    c.isascii() and (c.isalnum() or c in '-_.') for c in value) else ''
        if 'mode' in out and out['mode'] not in dict(self.MODES):
            out.pop('mode')  # Unknown values fall back to asking for every edit and command.
        return out

    def _catalog_path(self):
        return os.path.join(os.path.dirname(os.path.dirname(self.dir)),
                            'adapter', 'antigravity', 'catalog.json')

    @staticmethod
    def _catalog_rows(options, name):
        rows = []
        for option in options if isinstance(options, list) else ():
            if not isinstance(option, dict) or option.get('id') != name:
                continue
            for row in option.get('options') if isinstance(option.get('options'), list) else ():
                value = row.get('value') if isinstance(row, dict) else None
                if isinstance(value, str) and 0 < len(value) <= 120 and len(rows) < 32:
                    label = row.get('name') if isinstance(row.get('name'), str) else value
                    rows.append({'id': value, 'label': label[:80]})
        return rows

    def _remember_catalog(self, options=None, *, window=None):
        """agy reports its own model list and window per session; Caroline never hard-codes one."""
        self.options_catalog()
        value = dict(self._agy_catalog)
        if options is not None:
            models = self._catalog_rows(options, 'model')
            if not models:
                return
            value.pop('efforts', None)  # Older caches applied one model's levels to every model.
            value['models'] = models
            known = value.get('modelEfforts') if isinstance(value.get('modelEfforts'), dict) else {}
            ids = {row['id'] for row in models}
            known = {key: rows for key, rows in known.items() if key in ids}
            current = next((row.get('currentValue') for row in options
                            if isinstance(row, dict) and row.get('id') == 'model'), None)
            if current in ids:
                # agy reports levels for the selected model only; some models have none.
                known[current] = self._catalog_rows(options, 'thought_level')
            value['modelEfforts'] = known
            note_auth_state(True, [row['id'] for row in models])
        if window is not None:
            model, size = window
            if not model or type(size) is not int or not 0 < size < 10 ** 9:
                return
            value['windows'] = {**(value.get('windows') if isinstance(value.get('windows'), dict) else {}),
                                model: size}
        if value == self._agy_catalog:
            return
        self._agy_catalog = value
        import json
        path = self._catalog_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True, mode=0o700)
            with open(path + '.tmp', 'w', encoding='utf-8') as stream:
                json.dump(value, stream, ensure_ascii=False)
            os.replace(path + '.tmp', path)
        except OSError:
            pass  # The catalog is a display cache only.

    def options_catalog(self):
        out = super().options_catalog()
        value = getattr(self, '_agy_catalog', None)
        if value is None:
            import json
            try:
                with open(self._catalog_path(), encoding='utf-8') as stream:
                    value = json.load(stream)
            except (OSError, ValueError):
                value = {}
            self._agy_catalog = value if isinstance(value, dict) else {}
            value = self._agy_catalog
        known = value.get('modelEfforts') if isinstance(value.get('modelEfforts'), dict) else {}
        windows = value.get('windows') if isinstance(value.get('windows'), dict) else {}
        models = [{'id': row.get('id'), 'label': row.get('label') or row.get('id'),
                   'description': '', 'default': index == 0, 'defaultEffort': '',
                   # Unknown until agy reports this model; never borrowed from another.
                   'efforts': [item for item in known.get(row.get('id')) or []
                               if isinstance(item, dict)],
                   # Observed from agy's own usage report for this model, never assumed.
                   **({'contextWindow': windows[row.get('id')]}
                      if type(windows.get(row.get('id'))) is int else {})}
                  for index, row in enumerate(value.get('models') or []) if isinstance(row, dict)]
        if not models:
            # agy only lists its models inside a session; nothing is guessed before that.
            models = [{'id': 'default', 'label': 'Antigravity 默认模型', 'default': True,
                       'description': '首次对话后可选择其他模型', 'defaultEffort': '', 'efforts': []}]
        if not value.get('models') or any(row['id'] not in known for row in models):
            self._prefetch_catalog()
        return {**out, 'models': models,
                'modes': [{'id': key, 'label': label} for key, label in self.MODES]}

    def _prefetch_catalog(self):
        """Ask agy once for its models and each model's levels, so the menu is usable early.

        An empty session is opened and deleted; no prompt is sent. Not being
        logged in simply leaves the placeholder model in place.
        """
        if getattr(self, '_agy_prefetch', False) or self._shutting_down:
            return
        executable = shutil.which(self.binary)
        if not executable:
            return

        profile = profile_dir(os.path.dirname(os.path.dirname(self.dir)))
        if not os.path.isdir(os.path.join(profile, 'antigravity-cli')):
            return  # agy has never run with this profile, so nobody is logged in.
        self._agy_prefetch = True  # Only a real attempt counts; a later login may still probe.

        def work():
            import tempfile
            from shepherd.agy_runner import remove_session_files
            session = ''
            try:
                prepare_profile(profile)
                with tempfile.TemporaryDirectory(prefix='caroline-agy-catalog-') as cwd:
                    conn = AcpConnection(subprocess.Popen(
                        [executable, 'acp', '--gemini-dir', profile], cwd=cwd,
                        env={key: value for key, value in os.environ.items() if key.upper() in _ENV_KEYS},
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
                    try:
                        hello = conn.exchange('initialize', {'protocolVersion': 1, 'clientCapabilities': {
                            'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False}},
                            timeout=30)
                        if hello.get('protocolVersion') != 1:
                            return
                        setup = conn.exchange('session/new', {'cwd': os.path.realpath(cwd), 'mcpServers': []},
                                              timeout=60)
                        session = setup.get('sessionId') if isinstance(setup.get('sessionId'), str) else ''
                        self._remember_catalog(setup.get('configOptions'))
                        note_auth_state(True)
                        known = self._agy_catalog.get('modelEfforts') or {}
                        for row in self._agy_catalog.get('models') or []:
                            if session and row['id'] not in known:
                                try:
                                    chosen = conn.exchange('session/set_config_option', {
                                        'sessionId': session, 'configId': 'model',
                                        'value': row['id']}, timeout=15)
                                except AcpRemoteError:
                                    continue  # One refused model must not hide the others.
                                self._remember_catalog(chosen.get('configOptions'))
                    finally:
                        conn.close()
            except AcpRemoteError as exc:
                if exc.code == -32000:
                    note_auth_state(False)
            except (AcpError, OSError, ValueError):
                pass
            finally:
                remove_session_files(profile, session)

        import threading
        threading.Thread(target=work, daemon=True, name='agy-catalog').start()

    def _agy_segment(self, ctx, kind):
        """Text after a tool step is a new block; keep transcript order native."""
        if ctx.get('_agy_kind') != kind:
            ctx['_agy_kind'] = kind
            ctx['_agy_seq'] = ctx.get('_agy_seq', 0) + 1
        return ctx['msg_id'] + '_agy%d' % ctx['_agy_seq']

    def _agy_commit_answer(self, ctx):
        """Move message text after the last tool step from the process area to the answer."""
        for pid in ctx.pop('_agy_text_parts', None) or []:
            part = ctx.get('parts', {}).get(pid)
            if part is None or part.get('type') != 'reasoning':
                continue
            part['type'] = 'text'
            self._part_replaced(ctx, part)

    def _agy_stats(self, ctx):
        started = ctx.get('t0') or 0
        elapsed = max(0, int(time.time() * 1000) - int(started)) if started else 0
        ctx['ms'] = elapsed
        usage = ctx.get('_token_usage') if isinstance(ctx.get('_token_usage'), dict) else {}
        self.bus.publish({'type': 'session.stats', 'properties': {
            'sessionID': ctx['sid'], 'tokens': int(usage.get('total') or 0),
            'ms': elapsed, 'cost': 0}})

    def _agy_effort_adjusted(self, ctx, obj):
        """Say which level really ran, and stop offering the unsupported one again."""
        requested, applied = str(obj.get('requested') or '')[:40], str(obj.get('applied') or '')[:40]
        model = str(obj.get('model') or '')[:120]
        outcome = f'本轮改用 {applied}' if applied else '本轮按模型默认方式执行'
        details = ['消息照常发送，没有更换模型。']
        store = getattr(self, 'owner', None)
        # A choice made while this turn was starting wins over the adjustment, and
        # one-shot child runs never accept setting changes.
        if (store is not None and not store.agent_run_child(ctx['sid'])
                and store.saved_engine_options(ctx['sid'], self.name).get('effort') == requested):
            store.update_session_options(ctx['sid'], {'effort': applied}, engine=self.name)
            details.append('会话的推理强度设置已同步调整。')
        self._ctx_env_publish(ctx, {'state': 'warning', 'stage': 'model_options', 'scope': 'turn',
            'label': f'{model} 不支持推理强度 {requested}，{outcome}', 'details': details})

    def _agy_tool(self, ctx, update):
        call_id = update.get('toolCallId')
        if not isinstance(call_id, str) or not call_id:
            return
        ctx['_agy_kind'] = 'tool'
        ctx['_agy_text_parts'] = []  # Text before a tool step is commentary.
        pid = ctx['msg_id'] + '_tool_' + call_id[:120]
        part = ctx['parts'].get(pid)
        if part is None:
            part = self._ensure_part(ctx, pid, 'tool', tool='tool', call_id=call_id,
                                     state={'status': 'running', 'input': {}})
        state = part['state']
        # agy repeats name/kind/rawInput unevenly across updates of one call;
        # remember the latest of each, then re-derive the shared card from them.
        # Kept on the turn context, not the part: parts are published and stored.
        native = ctx.setdefault('_agy_tools', {}).setdefault(pid, {})
        for key in ('name', 'kind', 'title'):
            if isinstance(update.get(key), str) and update[key].strip():
                native[key] = update[key][:500]
        if isinstance(update.get('rawInput'), dict):
            native['raw'] = update['rawInput']
        from .agy_tool_view import tool_view
        part['tool'], state['input'], described = tool_view(
            native.get('name'), native.get('kind'), native.get('raw'), self.TOOL_TEXT_CAP)
        # agy titles ("File x", "Run schedule", a whole command line) only stand
        # in when the card has nothing better to say about the step.
        if described or not native.get('title'):
            state.pop('title', None)
        else:
            state['title'] = native['title']
        status = update.get('status')
        if status in ('completed', 'failed'):
            from shepherd.agy_codec import _tool_output
            output = _tool_output({**update, 'status': 'completed'})
            if output:
                state['output'] = output[:self.TOOL_TEXT_CAP]
            state['status'] = 'done' if status == 'completed' else 'error'
            if ctx.get('last_tool') == pid:
                ctx['last_tool'] = None
        else:
            state['status'] = 'running'
            ctx['last_tool'] = pid
        self._part_updated(ctx, part)

    def handle_event(self, obj, ctx):
        kind = obj.get('type')
        if kind == 'agy_update':
            update = obj.get('update') if isinstance(obj.get('update'), dict) else {}
            native = update.get('sessionUpdate')
            if native in ('agent_message_chunk', 'agent_thought_chunk'):
                content = update.get('content')
                text = content.get('text') if isinstance(content, dict) and content.get('type') == 'text' else None
                if not isinstance(text, str) or not text:
                    return
                # ACP has no commentary/final channel. Like Pi, message text starts
                # in the process area; only text after the last tool step moves into
                # the answer once the prompt reaches a native terminal state.
                field = 'text' if native == 'agent_message_chunk' else 'reasoning'
                pid = self._agy_segment(ctx, field)
                part = self._ensure_part(ctx, pid, 'reasoning', text='')
                if field == 'text' and pid not in ctx.setdefault('_agy_text_parts', []):
                    ctx['_agy_text_parts'].append(pid)
                part['text'] += text
                self._delta(ctx, part['id'], 'reasoning', text)
            elif native in ('tool_call', 'tool_call_update'):
                self._agy_tool(ctx, update)
            elif native == 'usage_update':
                self._remember_catalog(window=(ctx.get('actual_model'), update.get('size')))
        elif kind == 'agy_terminal':
            self._agy_commit_answer(ctx)
            self._agy_stats(ctx)
        elif kind == 'agy_config':
            self._remember_catalog(obj.get('options'))
        elif kind == 'agy_effort':
            self._agy_effort_adjusted(ctx, obj)
        elif kind == 'agy_model':
            model = obj.get('model')
            if isinstance(model, str) and model:
                ctx['actual_model'] = model[:120]
                self.set_session_model(ctx.get('sid'), ctx['actual_model'], since=ctx.get('t0'))
        elif kind == 'agy_usage':
            usage = obj.get('usage') if isinstance(obj.get('usage'), dict) else {}
            number = lambda key: usage[key] if type(usage.get(key)) is int and usage[key] >= 0 else 0
            ctx['_token_usage'] = {'total': number('totalTokens'), 'input': number('inputTokens'),
                                   'output': number('outputTokens'), 'cached': number('cachedReadTokens'),
                                   'cache_write': number('cachedWriteTokens')}
        elif kind == 'agy_error':
            message = str(obj.get('message') or 'Antigravity 回合失败')[:300]
            ctx['engine_error'] = message
            if obj.get('auth'):
                note_auth_state(False)
            ctx['engine_failure'] = {'source': 'provider' if obj.get('auth') else 'engine',
                                     'code': 'AUTH' if obj.get('auth') else 'ENGINE',
                                     'message': message}

    def _soft_interrupt(self, sid, proc):
        # The dispatch thread owns all ACP writes, including cancellation. It polls
        # the base abort flag; never block an HTTP request on the child's stdin.
        return bool(proc and self._live.get(sid))

    def _turn_dispatch(self, ctx, cmd, env, uframe):
        sid = ctx['sid']
        if ctx.get('aborted') or self._shutting_down:
            return None
        from shepherd.host_env import TURN_CONTEXT_KEYS
        allowed_env = _ENV_KEYS | TURN_CONTEXT_KEYS
        child_env = {key: value for key, value in env.items() if key.upper() in allowed_env}
        executable = shutil.which(self.binary)
        if not executable:
            return '未找到官方 agy CLI；请先安装 Google Antigravity CLI'
        prepare_profile(cmd[3])
        proc = self._spawn_process(sid, [executable, *cmd[1:]], cwd=self.session_cwd(sid), env=child_env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ctx['proc'] = proc
        self._note_proc(sid, proc)
        conn = AcpConnection(proc)
        active = False
        cancelled_at = None

        def frame(value):
            ctx['_line_at'] = time.time()
            return self._frame(ctx, conn, value, active)

        def tick():
            nonlocal cancelled_at
            if not active and ctx.get('aborted'):
                raise AcpError('Antigravity 已中断，消息未发送')
            if ctx.get('aborted') and cancelled_at is None:
                cancelled_at = time.monotonic()
                conn.send(method='session/cancel', params={'sessionId': ctx['esid']})
            if cancelled_at is not None and time.monotonic() - cancelled_at >= 3:
                raise AcpError('Antigravity 未确认取消；请求未重发')
            self._poll_permissions(ctx, conn)

        def call(method, params, **options):
            return conn.exchange(method, params, on_frame=frame, tick=tick, **options)

        try:
            hello = call('initialize', {'protocolVersion': 1, 'clientCapabilities': {
                'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False}})
            if type(hello.get('protocolVersion')) is not int or hello['protocolVersion'] != 1:
                raise AcpError('Antigravity 未协商 ACP v1 协议')
            caps = hello.get('agentCapabilities')
            caps = caps if isinstance(caps, dict) else {}
            params = {'cwd': os.path.realpath(self.session_cwd(sid)), 'mcpServers': []}
            esid = self._esid_of(sid)
            if esid:
                if caps.get('loadSession') is not True:
                    raise AcpError('Antigravity 不支持加载原会话；没有另开会话重发')
                setup = call('session/load', {**params, 'sessionId': esid})
            else:
                setup = call('session/new', params)
                esid = setup.get('sessionId')
                if not isinstance(esid, str) or not 0 < len(esid) <= 200 or not all(c.isascii() and (c.isalnum() or c in '-_') for c in esid):
                    raise AcpError('Antigravity 未返回有效会话标识')
                self._set_engine_sid(sid, esid)
            ctx['esid'] = esid
            # An unsupported mode is not a signal to proceed under unknown defaults.
            wanted = str((ctx.get('opts') or self.session_options(sid) or {}).get('mode') or 'default')
            wanted = wanted if wanted in dict(self.MODES) else 'default'
            mode = call('session/set_config_option', {'sessionId': esid, 'configId': 'mode', 'value': wanted})
            options = mode.get('configOptions')
            if not isinstance(options, list) or not any(isinstance(row, dict) and row.get('id') == 'mode'
                       and row.get('currentValue') == wanted for row in options):
                raise AcpError('Antigravity 未确认审批模式，消息未发送')
            startup = setup.get('configOptions')
            self._remember_catalog(startup)
            note_auth_state(True)
            for option in startup if isinstance(startup, list) else ():
                if isinstance(option, dict) and option.get('id') == 'model' and isinstance(option.get('currentValue'), str):
                    ctx['actual_model'] = option['currentValue'][:120]
                    self.set_session_model(sid, ctx['actual_model'])
                    break
            text = '\n\n'.join(value for value in (ctx['text'], ctx.get('_attached_context')) if value)
            content = [{'type': 'text', 'text': text}]
            for kind, _path, _name, mime, data in ctx.get('saved', ()):
                if kind == 'image' and data:
                    prompt_caps = caps.get('promptCapabilities')
                    if not isinstance(prompt_caps, dict) or prompt_caps.get('image') is not True:
                        raise AcpError('当前 Antigravity 模型未声明支持图片，消息未发送')
                    content.append({'type': 'image', 'data': data, 'mimeType': mime or 'image/png'})

            def dispatch():
                if ctx.get('aborted') or self._shutting_down:
                    raise AcpError('Antigravity 已中断，消息未发送')
                self._delivery_dispatched(ctx, engine_session_id=esid)
                mark(ctx, 'submitted_ms')

            active = True
            result = call('session/prompt', {'sessionId': esid, 'prompt': content},
                          timeout=self.TURN_TIMEOUT, before_send=dispatch)
            reason = result.get('stopReason')
            if not isinstance(reason, str) or reason not in _STOP:
                raise AcpError('Antigravity 未返回已知的回合终态；请求未重发')
            ctx['native_terminal'] = {'source': 'session/prompt', 'status': _STOP[reason]}
            self._agy_commit_answer(ctx)
            self._agy_stats(ctx)
            return None
        except AcpRemoteError as exc:
            if exc.code == -32000:
                note_auth_state(False)
                ctx['engine_failure'] = {'source': 'provider', 'code': 'AUTH', 'message': str(exc)}
            return str(exc)
        except AcpError as exc:
            return str(exc)
        finally:
            try:
                self._poll_permissions(ctx, conn, abandon=True)
            finally:
                conn.close()

    def shutdown(self, timeout=4):
        self._shutting_down = True
        for ctx in list(self._live.values()):
            ctx['aborted'] = 'interrupt'
            proc = ctx.get('proc')
            if proc:
                try:
                    proc.kill()
                except OSError:
                    pass
