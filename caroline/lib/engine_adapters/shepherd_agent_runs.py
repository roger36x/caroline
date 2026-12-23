"""One-shot agent runs dispatched by Shepherd on behalf of a running turn.

A run is a hidden Shepherd Conversation that receives exactly one message (the
task) and is never addressable again. It does not inherit the parent's history,
temporary grants or extra writable roots; only the parent's permission mode is
mapped onto the child engine, never raised. The parent turn owns the run: when
that turn settles or is interrupted the run is cancelled.

The run record under ``<data>/agent-runs/<parent>/<run>.json`` is body-free: the
task text lives only in the child's archive.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid

from shepherd.store import Conflict

# Engines a run may target. Only Freehand is opened in the first version.
AGENT_RUN_ENGINES = ('freehand',)
AGENT_RUN_ENV = 'CAROLINE_AGENT_RUNS'
AGENT_RUN_TIMEOUT_S = 30 * 60
AGENT_RUN_WAIT_MAX_S = 300
# A cancelled run that has not confirmed its terminal by then is settled anyway,
# so one stuck child cannot hold the parent's single slot forever.
AGENT_RUN_CANCEL_GRACE_S = 20
AGENT_RUN_TASK_MAX_BYTES = 64 * 1024
AGENT_RUN_DIR = 'agent-runs'
AGENT_APPROVAL_PREFIX = 'agentask_'
# Native child IDs are 'shepherd:<engine>:<binding>:<native>'; 'agent' is not an engine.
AGENT_ROW_PREFIX = 'shepherd:agent:'
AGENT_RUN_TERMINAL = ('completed', 'failed', 'stopped', 'gone')
# Parent permission modes that mean the same thing in the child engine. Anything
# else (Codex sandboxes, Antigravity 'auto', Claude 'plan'...) asks every time.
AGENT_RUN_MODE_INHERIT = {
    'claude': ('default', 'acceptEdits', 'bypassPermissions'),
    'pi': ('default', 'acceptEdits', 'bypassPermissions'),
    'freehand': ('default', 'acceptEdits', 'bypassPermissions'),
}

_RUN_ID = re.compile(r'^run_[0-9a-f]{20}$')
_SID = re.compile(r'^adp_[A-Za-z0-9_-]{1,150}$')
_CLIENT_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_STATE_GUARD = threading.Lock()


class AgentRunError(Conflict):
    """An expected refusal; ``status``/``code`` let the HTTP layer answer precisely."""

    def __init__(self, message, status=409, code='agent_run_refused'):
        super().__init__(message)
        self.status = status
        self.code = code


def agent_runs_enabled():
    return os.environ.get(AGENT_RUN_ENV, '1').strip() != '0'


def _first_line(text, limit=120):
    return next((line.strip() for line in str(text or '').splitlines() if line.strip()), '')[:limit]


class _State:
    def __init__(self):
        self.lock = threading.RLock()
        self.live = {}       # run_id -> entry of a run that has not settled
        self.active = {}     # parent sid -> run_id (reserved before the child exists)
        self.children = {}   # child sid -> run_id


class ShepherdAgentRunsMixin:
    # ---- shared helpers -------------------------------------------------
    def _agent_state(self):
        state = self.__dict__.get('_agent_run_state')
        if state is None:
            with _STATE_GUARD:
                state = self.__dict__.setdefault('_agent_run_state', _State())
        return state

    def agent_run_child(self, sid):
        """The ``agent_parent`` marker of a child Conversation, else None."""
        marker = (self.index.get(sid) or {}).get('agent_parent')
        return marker if isinstance(marker, dict) else None

    def _agent_hidden_ids(self):
        with self._lock:
            return [sid for sid, row in self.index.items()
                    if isinstance(row, dict) and isinstance(row.get('agent_parent'), dict)]

    @staticmethod
    def _agent_require_enabled():
        if not agent_runs_enabled():
            raise AgentRunError('子运行未启用（%s=0）' % AGENT_RUN_ENV, 403, 'agent_runs_disabled')

    def _agent_caller(self, parent_sid):
        """Only a Conversation with a running, uninterrupted turn may drive runs."""
        if not isinstance(parent_sid, str) or not _SID.fullmatch(parent_sid) or parent_sid not in self.index:
            raise AgentRunError('调用方会话不存在', 404, 'agent_run_parent_missing')
        self._check_namespace(parent_sid)
        row = self.index.get(parent_sid) or {}
        if row.get('agent_parent'):
            raise AgentRunError('子运行不能再派出子运行', 409, 'agent_run_depth')
        if row.get('shepherd_fork_pending'):
            raise AgentRunError('调用方会话尚未就绪', 409, 'agent_run_parent_missing')
        ctx = self._live.get(parent_sid)
        if not ctx or ctx.get('aborted') or ctx.get('_agent_turn_closed'):
            raise AgentRunError('调用方没有正在执行的回合', 409, 'agent_run_no_turn')
        return ctx

    # ---- durable records ------------------------------------------------
    def _agent_root(self):
        home = getattr(self, 'data_home', None)
        return os.path.join(home, AGENT_RUN_DIR) if home else ''

    def _agent_record_path(self, parent_sid, run_id):
        root = self._agent_root()
        if (not root or not isinstance(parent_sid, str) or not _SID.fullmatch(parent_sid)
                or not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id)):
            return ''
        return os.path.join(root, parent_sid, run_id + '.json')

    def _agent_write(self, record):
        path = self._agent_record_path(record['parent'], record['run_id'])
        if not path:
            raise AgentRunError('子运行记录位置无效', 500, 'agent_run_record')
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '-',
                                         dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(record, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _agent_read(self, parent_sid, run_id):
        path = self._agent_record_path(parent_sid, run_id)
        if not path:
            return None
        try:
            with open(path, encoding='utf-8') as stream:
                record = json.load(stream)
        except (OSError, ValueError):
            return None
        if (not isinstance(record, dict) or record.get('run_id') != run_id
                or record.get('parent') != parent_sid):
            return None
        return record

    def _agent_records(self, parent_sid):
        root = self._agent_root()
        if not root or not isinstance(parent_sid, str) or not _SID.fullmatch(parent_sid):
            return []
        try:
            names = os.listdir(os.path.join(root, parent_sid))
        except OSError:
            return []
        rows = [self._agent_read(parent_sid, name[:-5]) for name in names if name.endswith('.json')]
        return sorted((row for row in rows if row), key=lambda row: row.get('started') or 0)

    def _agent_log(self, message):
        try:
            from deskcfg import log
            log('agent-runs', message)
        except Exception:
            pass

    # ---- targets --------------------------------------------------------
    def _agent_validate_target(self, engine, worker, model, mode='default'):
        """Run the engine's own option checks; an unusable model raises Conflict."""
        opts = self._engine_options(engine, worker, {'model': model, 'mode': mode, 'effort': ''})
        check = getattr(worker, 'execution_options', None)
        return check(opts) if callable(check) else opts

    def _agent_target_rows(self, engines=AGENT_RUN_ENGINES):
        rows = []
        for engine in engines:
            try:
                worker = self._worker(engine)
                catalog = worker.options_catalog() or {}
            except Exception:
                continue
            native_ready = True
            if engine == 'freehand':
                # Native Freehand models need its own credentials; Pi-routed models
                # are listed by Pi only when their provider is configured.
                from . import freehand as freehand_adapter
                native_ready = (freehand_adapter.catalog() or {}).get('ready') is True
            for model in catalog.get('models') or []:
                mid = model.get('id') if isinstance(model, dict) else None
                if not isinstance(mid, str) or not mid:
                    continue
                if engine == 'freehand' and not mid.startswith('pi/') and not native_ready:
                    continue
                try:
                    self._agent_validate_target(engine, worker, mid)
                except Exception:
                    continue
                name = str(model.get('label') or model.get('name') or mid)
                provider = str(model.get('providerLabel') or model.get('provider') or '')
                rows.append({'id': engine + ':' + mid, 'engine': engine, 'model': mid,
                             'label': (provider + ' · ' + name) if provider else name,
                             'default': bool(model.get('default'))})
        return rows

    def agent_targets(self, parent_sid):
        self._agent_require_enabled()
        self._agent_caller(parent_sid)
        return self._agent_target_rows()

    def _agent_child_mode(self, parent_sid, ctx, engine):
        """Map the running turn's permission mode; unknown values ask every time."""
        parent_engine = str(ctx.get('producer_engine') or self.session_engine(parent_sid) or '')
        mode = str((ctx.get('opts') or {}).get('mode') or '')
        if not mode:
            try:
                mode = str(self.session_options(parent_sid, engine=parent_engine).get('mode') or '')
            except Exception:
                mode = ''
        known = getattr(self._worker(engine), 'MODES', None) or ()
        if mode in AGENT_RUN_MODE_INHERIT.get(parent_engine, ()) and mode in known:
            return mode
        return 'default'

    # ---- public result shape -------------------------------------------
    def _agent_reply(self, record):
        """Trailing assistant text of the child's only turn: (text, problem)."""
        child = record.get('child') or ''
        if child not in self.index:
            return None, '子会话已不存在，无法读取最终回复'
        try:
            messages = self.messages(child)
        except Exception:
            return None, '子会话归档无法读取'
        last = next((m for m in reversed(messages)
                     if (m.get('info') or {}).get('role') == 'assistant'), None)
        if last is None:
            return None, '子运行没有留下助手回复'
        texts = []
        for part in reversed(last.get('parts') or []):
            kind = part.get('type')
            if kind == 'tool':
                break
            if kind == 'text' and str(part.get('text') or '').strip():
                texts.append(str(part['text']))
        if not texts:
            return None, '子运行结束时没有最终回复正文'
        return '\n\n'.join(reversed(texts)), ''

    def _agent_public(self, record, *, reply=False):
        out = {'run_id': record['run_id'], 'status': record.get('status') or 'gone',
               'reason': record.get('reason') or '',
               'target': '%s:%s' % (record.get('engine'), record.get('model')),
               'engine': record.get('engine'), 'model': record.get('model'),
               'label': record.get('label') or '', 'task': record.get('task_head') or '',
               'mode': record.get('mode') or 'default',
               'started': record.get('started') or 0, 'ended': record.get('ended') or 0}
        if record.get('error'):
            out['error'] = record['error']
        if record.get('cancel_requested') and out['status'] == 'running':
            out['cancel_requested'] = True
        if reply and out['status'] in AGENT_RUN_TERMINAL:
            text, problem = self._agent_reply(record)
            out['reply'] = text
            if text is None:
                out['reply_missing'] = True
                out['reply_error'] = problem
        return out

    def _agent_lookup(self, parent_sid, run_id):
        if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
            raise AgentRunError('运行号无效', 400, 'agent_run_bad_id')
        state = self._agent_state()
        with state.lock:
            entry = state.live.get(run_id)
            if entry is not None and entry['record']['parent'] != parent_sid:
                entry = None
        if entry is not None:
            return dict(entry['record']), entry
        record = self._agent_read(parent_sid, run_id)
        if record is None:
            raise AgentRunError('找不到这个子运行', 404, 'agent_run_not_found')
        return record, None

    # ---- start ----------------------------------------------------------
    @staticmethod
    def _agent_task_text(task_text):
        if not isinstance(task_text, str) or not task_text.strip():
            raise AgentRunError('任务说明不能为空', 400, 'agent_run_task_empty')
        if '\x00' in task_text:
            raise AgentRunError('任务说明含无效字符', 400, 'agent_run_task_invalid')
        if len(task_text.encode('utf-8')) > AGENT_RUN_TASK_MAX_BYTES:
            raise AgentRunError('任务说明超过 %d KiB 上限' % (AGENT_RUN_TASK_MAX_BYTES // 1024),
                                413, 'agent_run_task_too_large')
        return task_text

    def _agent_resolve_target(self, target_id):
        engine, sep, model = str(target_id or '').partition(':')
        if not sep or engine not in AGENT_RUN_ENGINES or not model:
            raise AgentRunError('目标不在可选清单内；先用 caroline-agent list 查看',
                                400, 'agent_run_target')
        target = next((row for row in self._agent_target_rows() if row['id'] == target_id), None)
        if target is None:
            raise AgentRunError('目标不在可选清单内或当前不可用；先用 caroline-agent list 查看',
                                409, 'agent_run_target')
        return target

    def _agent_parent_turn(self, ctx):
        return {'client_request_id': str(ctx.get('client_request_id') or ''),
                'seq': int(ctx.get('seq') or 0), 'msg_id': str(ctx.get('msg_id') or '')}

    def agent_run_start(self, parent_sid, target_id, task_text, client_request_id=''):
        self._agent_require_enabled()
        ctx = self._agent_caller(parent_sid)
        if (self.index.get(parent_sid) or {}).get('model_selections'):
            # Same boundary as fork and peer asks: managed history never moves to a native account.
            raise AgentRunError('已绑定受管连接的会话不能把任务派给原生账号', 409, 'agent_run_managed')
        text = self._agent_task_text(task_text)
        client_request_id = str(client_request_id or '')
        if client_request_id and not _CLIENT_ID.fullmatch(client_request_id):
            raise AgentRunError('请求号无效', 400, 'agent_run_bad_id')
        if getattr(self, '_shutting_down', False):
            raise AgentRunError('Caroline 正在退出，子运行未启动', 409, 'agent_run_shutdown')
        state = self._agent_state()
        run_id = 'run_' + uuid.uuid4().hex[:20]
        with state.lock:
            if client_request_id:
                # A transport retry returns the run it already started.
                seen = [entry['record'] for entry in state.live.values()
                        if entry['record']['parent'] == parent_sid] + self._agent_records(parent_sid)
                old = next((row for row in seen
                            if row.get('client_request_id') == client_request_id), None)
                if old is not None:
                    return self._agent_public(old)
            if state.active.get(parent_sid):
                raise AgentRunError('当前会话已有一个子运行在执行；等它结束或先取消',
                                    409, 'agent_run_busy')
            state.active[parent_sid] = run_id
        child = ''
        entry = None
        try:
            target = self._agent_resolve_target(target_id)
            engine, model = target['engine'], target['model']
            mode = self._agent_child_mode(parent_sid, ctx, engine)
            # Fails here, before any child exists, when the model stopped being usable.
            self._agent_validate_target(engine, self._worker(engine), model, mode)
            head = _first_line(text)
            parent_row = self.index.get(parent_sid) or {}
            # Born hidden and non-executable; an interrupted start is purged at next launch.
            child = self.create_session(
                domain=parent_row.get('domain') or '', opts={
                    'active_engine': engine, 'model': model, 'mode': mode, 'effort': '',
                    'prompt_locale': parent_row.get('prompt_locale') or 'zh'},
                _shepherd_fork_pending=True)['id']
            with self._lock:
                row = self.index[child]
                row['agent_parent'] = {'session': parent_sid, 'run': run_id}
                row['title'] = head[:60]
                self._save_index()
            record = {'run_id': run_id, 'parent': parent_sid,
                      'parent_turn': self._agent_parent_turn(ctx), 'child': child,
                      'engine': engine, 'model': model, 'label': target['label'], 'mode': mode,
                      'task_head': head,
                      'task_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                      'status': 'running', 'reason': '', 'started': int(time.time() * 1000),
                      'ended': 0, 'request_id': 'agentrun_' + run_id[4:],
                      'client_request_id': client_request_id}
            self._agent_write(record)
            entry = {'record': record, 'done': threading.Event(), 'token': object(),
                     'dispatched': False, 'timer': None, 'grace': None}
            with state.lock:
                if ctx.get('_agent_turn_closed') or ctx.get('aborted') or self._live.get(parent_sid) is not ctx:
                    raise AgentRunError('调用方回合已结束，子运行未启动', 409, 'agent_run_no_turn')
                state.live[run_id] = entry
                state.children[child] = run_id
            with self._lock:
                self.index[child].pop('shepherd_fork_pending', None)
                self._save_index()
            self._agent_dispatch(entry, text)
        except Exception as exc:
            self._agent_discard(parent_sid, run_id, child, entry)
            if isinstance(exc, AgentRunError):
                raise
            if isinstance(exc, Conflict):
                raise AgentRunError(str(exc) or '子运行未启动', getattr(exc, 'status', 409),
                                    getattr(exc, 'code', None) or 'agent_run_refused') from exc
            raise AgentRunError('子运行未启动：' + (str(exc)[:200] or type(exc).__name__),
                                409, 'agent_run_start_failed') from exc
        timer = threading.Timer(AGENT_RUN_TIMEOUT_S, self._agent_timeout, args=(run_id,))
        timer.daemon = True
        with state.lock:
            if state.live.get(run_id) is entry:
                entry['timer'] = timer
                timer.start()
        return self._agent_public(dict(entry['record']))

    def _agent_dispatch(self, entry, text):
        record = entry['record']
        child, mode, model = record['child'], record['mode'], record['model']

        def options():
            from workbench import _wb_state_read
            legacy = (_wb_state_read().get('engine_opts') or {}).get(self.session_engine(child), {})
            # Pinned at start: neither a global default nor a later settings write may
            # raise the child's permissions or move it to another model.
            return {**self.execution_options(child, legacy), 'mode': mode, 'model': model}

        self.prompt_async(child, text, options(), [], refresh_opts=options,
                          client_request_id=record['request_id'],
                          _agent_run_token=entry['token'])

    def _agent_discard(self, parent_sid, run_id, child, entry):
        """A refused start leaves no child, record or reservation behind."""
        state = self._agent_state()
        with state.lock:
            state.live.pop(run_id, None)
            if state.active.get(parent_sid) == run_id:
                state.active.pop(parent_sid, None)
            if child:
                state.children.pop(child, None)
        if entry is not None:
            entry['done'].set()
        path = self._agent_record_path(parent_sid, run_id)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
        if child and child in self.index:
            try:
                if (self.index.get(child) or {}).get('shepherd_fork_pending'):
                    # Never executable: mirror the unfinished-fork cleanup.
                    self._tombstone_and_purge(child)
                    self._delete_session_peer_fenced_base(child)
                else:
                    self.delete_session(child)
            except Exception as exc:
                self._agent_log('未启动的子会话清理失败 %s: %s' % (child, type(exc).__name__))

    # ---- one-shot enforcement ------------------------------------------
    def _agent_admit_prompt(self, sid, token):
        """Only the dispatch made by agent_run_start may reach a child, once."""
        if not self.agent_run_child(sid):
            return
        state = self._agent_state()
        with state.lock:
            entry = state.live.get(state.children.get(sid))
            if entry is None or token is None or entry['token'] is not token or entry['dispatched']:
                raise AgentRunError('子运行是一次性的，不再接受消息', 409, 'agent_run_one_shot')
            entry['dispatched'] = True

    def _agent_refuse_child(self, sid, action):
        if self.agent_run_child(sid):
            raise AgentRunError('子运行是一次性的，不支持' + action, 409, 'agent_run_one_shot')

    # ---- settlement -----------------------------------------------------
    def _agent_settle(self, run_id, status, reason='', error='', forced=False):
        state = self._agent_state()
        with state.lock:
            entry = state.live.get(run_id)
            if entry is None:
                return False
            record = entry['record']
            record.update(status=status, reason=reason, ended=int(time.time() * 1000))
            record.pop('cancel_requested', None)
            if error:
                record['error'] = error
            if forced:
                record['forced'] = True
            state.live.pop(run_id, None)
            if state.active.get(record['parent']) == run_id:
                state.active.pop(record['parent'], None)
            state.children.pop(record['child'], None)
            timers = [entry.get('timer'), entry.get('grace')]
            try:
                self._agent_write(record)
            except Exception as exc:
                self._agent_log('子运行记录写入失败 %s: %s' % (run_id, type(exc).__name__))
        for timer in timers:
            if timer is not None and timer is not threading.current_thread():
                timer.cancel()
        entry['done'].set()
        return True

    @staticmethod
    def _agent_cancelled_outcome(reason):
        # The deadline is a failure of the run; every other cancellation is a stop.
        return ('failed', 'timeout') if reason == 'timeout' else ('stopped', reason or 'cancelled')

    def _agent_child_finished(self, sid, ctx, abnormal):
        """Called after the child's turn is persisted and its ready boundary published."""
        state = self._agent_state()
        with state.lock:
            run_id = state.children.get(sid)
            entry = state.live.get(run_id)
            cancel = (entry or {}).get('cancel_reason')
        if entry is None:
            return
        from error_notice import safe_text
        failure = abnormal or ctx.get('engine_error')
        native = (ctx.get('native_terminal') or {}).get('status')
        if cancel:
            status, reason = self._agent_cancelled_outcome(cancel)
            self._agent_settle(run_id, status, reason)
        elif ctx.get('aborted') == 'recall' and failure:
            self._agent_settle(run_id, 'failed', 'not_started', safe_text(failure, 500))
        elif ctx.get('aborted') or native == 'interrupted':
            self._agent_settle(run_id, 'stopped',
                               'shutdown' if getattr(self, '_shutting_down', False) else 'interrupted')
        elif failure:
            self._agent_settle(run_id, 'failed', 'engine_error', safe_text(failure, 500))
        else:
            self._agent_settle(run_id, 'completed')

    def _agent_request_closed(self, sid, error=''):
        """The child's only request left the runner without ever finishing a turn."""
        state = self._agent_state()
        with state.lock:
            run_id = state.children.get(sid)
            entry = state.live.get(run_id)
            cancel = (entry or {}).get('cancel_reason')
        if entry is None:
            return
        if cancel:
            status, reason = self._agent_cancelled_outcome(cancel)
            self._agent_settle(run_id, status, reason)
        else:
            from error_notice import safe_text
            self._agent_settle(run_id, 'failed', 'not_started',
                               safe_text(error or '子运行未能开始', 500))

    def _agent_cancel(self, entry, reason):
        state = self._agent_state()
        record = entry['record']
        with state.lock:
            if state.live.get(record['run_id']) is not entry:
                return
            entry.setdefault('cancel_reason', reason)
            record['cancel_requested'] = True
            if entry.get('grace') is None:
                grace = threading.Timer(AGENT_RUN_CANCEL_GRACE_S, self._agent_force_settle,
                                        args=(record['run_id'],))
                grace.daemon = True
                entry['grace'] = grace
                grace.start()
        try:
            from . import interrupt_source
            interrupt_source.mark(self, record['child'], 'agent_run', reason=reason)
            self.abort(record['child'])
        except Exception as exc:
            self._agent_log('子运行取消失败 %s: %s' % (record['run_id'], type(exc).__name__))

    def _agent_force_settle(self, run_id):
        state = self._agent_state()
        with state.lock:
            entry = state.live.get(run_id)
            reason = (entry or {}).get('cancel_reason') or 'cancelled'
        if entry is not None:
            status, reason = self._agent_cancelled_outcome(reason)
            self._agent_settle(run_id, status, reason, forced=True)

    def _agent_timeout(self, run_id):
        state = self._agent_state()
        with state.lock:
            entry = state.live.get(run_id)
        if entry is not None:
            self._agent_cancel(entry, 'timeout')

    def _agent_parent_closing(self, sid, ctx, reason):
        """The owning turn settles or is interrupted: its run goes with it."""
        state = self.__dict__.get('_agent_run_state')
        if state is None:
            return
        with state.lock:
            if isinstance(ctx, dict):
                ctx['_agent_turn_closed'] = True
            entry = state.live.get(state.active.get(sid))
        if entry is not None:
            self._agent_cancel(entry, reason)

    def _agent_runs_open(self):
        """Whether any run still has to write its terminal record."""
        state = self.__dict__.get('_agent_run_state')
        if state is None:
            return False
        with state.lock:
            return bool(state.live)

    # ---- wait / status / cancel ----------------------------------------
    def _agent_reconcile(self, entry):
        """A live entry whose child Conversation vanished can never settle itself."""
        record = entry['record']
        if record['child'] not in self.index and entry['dispatched']:
            self._agent_settle(record['run_id'], 'gone', 'child_missing')

    def agent_run_wait(self, parent_sid, run_id, timeout_s=90):
        """Block until the run settles or the timeout passes; never restarts anything."""
        self._agent_require_enabled()
        self._agent_caller(parent_sid)
        record, entry = self._agent_lookup(parent_sid, run_id)
        if entry is not None:
            self._agent_reconcile(entry)
            try:
                timeout = float(timeout_s)
            except (TypeError, ValueError):
                timeout = 0
            entry['done'].wait(max(0, min(timeout, AGENT_RUN_WAIT_MAX_S)))
            record = dict(entry['record'])   # settled in place before `done` is set
        return self._agent_public(record, reply=True)

    def agent_run_status(self, parent_sid, run_id):
        self._agent_require_enabled()
        self._agent_caller(parent_sid)
        record, entry = self._agent_lookup(parent_sid, run_id)
        if entry is not None:
            self._agent_reconcile(entry)
            record = dict(entry['record'])
        return self._agent_public(record)

    def agent_run_cancel(self, parent_sid, run_id):
        self._agent_require_enabled()
        self._agent_caller(parent_sid)
        record, entry = self._agent_lookup(parent_sid, run_id)
        if entry is not None:
            self._agent_cancel(entry, 'cancelled')
            record = dict(entry['record'])
        return self._agent_public(record)

    # ---- /agents --------------------------------------------------------
    def _agent_last_step(self, record, running):
        child = record.get('child') or ''
        if running:
            ctx = self._live.get(child) or {}
            for key in reversed(ctx.get('order') or []):
                part = (ctx.get('parts') or {}).get(key) or {}
                if part.get('type') == 'tool':
                    return '调用 ' + str(part.get('tool') or 'tool')
                if part.get('type') == 'approval':
                    return '等待审批 ' + str(part.get('tool') or '')
                if part.get('type') == 'text' and str(part.get('text') or '').strip():
                    return _first_line(part['text'], 90)
            return ''
        if record.get('status') == 'completed':
            text, problem = self._agent_reply(record)
            return _first_line(text, 90) if text else problem
        return _first_line(record.get('error'), 90) or {
            'timeout': '超过总时限，已取消', 'parent_turn_ended': '主回合已结束，已取消',
            'parent_aborted': '主回合被中断，已取消', 'cancelled': '已取消',
            'shutdown': 'Caroline 退出，已取消', 'backend_restart': '后端重启，结果未知',
            'child_missing': '子会话已不存在'}.get(record.get('reason') or '', '')

    def _agent_live_signature(self, child):
        try:
            parts = list(((self._live.get(child) or {}).get('parts') or {}).values())
        except RuntimeError:      # resized by the runner thread mid-copy; next poll retries
            return 0
        total = 0
        for part in parts:
            if not isinstance(part, dict):
                continue
            state = part.get('state') if isinstance(part.get('state'), dict) else {}
            total += (16 + len(str(part.get('text') or '')) + len(str(part.get('resolution') or ''))
                      + len(str(state.get('status') or '')) + len(str(state.get('output') or '')))
        return total

    def _agent_run_rows(self, parent_sid):
        state = self.__dict__.get('_agent_run_state')
        records = {row['run_id']: row for row in self._agent_records(parent_sid)}
        if state is not None:
            with state.lock:
                records.update((run_id, dict(entry['record'])) for run_id, entry in state.live.items()
                               if entry['record']['parent'] == parent_sid)
        rows = []
        for record in records.values():
            child = record.get('child') or ''
            running = record.get('status') == 'running'
            try:
                size = os.path.getsize(self._msg_path(child)) if child else 0
            except OSError:
                size = 0
            if running:
                # The page refetches a child's log only when `size` moves. A live turn
                # changes in memory first (streamed text, tool state, an approval being
                # asked or decided), so fold a cheap signature of it into the number.
                size += self._agent_live_signature(child)
            row = {'id': AGENT_ROW_PREFIX + record['run_id'], 'engine': record.get('engine') or '',
                   'kind': record.get('label') or 'agent', 'task': record.get('task_head') or '',
                   'model': record.get('model') or '', 'last': self._agent_last_step(record, running),
                   'started': record.get('started') or 0, 'size': size,
                   'phase': ('waiting_approval' if running and self._pending_ask(child)
                             else 'running' if running else 'done')}
            if running:
                row.update(status='running', updated=int(time.time() * 1000))
            else:
                ended = record.get('ended') or record.get('started') or 0
                row.update(status='done', outcome=record.get('status') or 'gone',
                           ended=ended, updated=ended)
            rows.append(row)
        return rows

    def subagents(self, sid):
        rows = super().subagents(sid)
        if sid not in self.index or self.agent_run_child(sid):
            return rows
        extra = self._agent_run_rows(sid)
        return sorted([*rows, *extra], key=lambda row: row.get('started') or 0) if extra else rows

    def subagent_log(self, sid, aid, limit_bytes=None, limit=None):
        if not isinstance(aid, str) or not aid.startswith(AGENT_ROW_PREFIX):
            return super().subagent_log(sid, aid, limit_bytes=limit_bytes, limit=limit)
        run_id = aid[len(AGENT_ROW_PREFIX):]
        if sid not in self.index or not _RUN_ID.fullmatch(run_id):
            return []
        try:
            record, _entry = self._agent_lookup(sid, run_id)
        except AgentRunError:
            return []
        child = record.get('child') or ''
        if child not in self.index or (self.agent_run_child(child) or {}).get('session') != sid:
            return []
        # Same public projection as an ordinary Conversation, so the page reuses its renderer.
        rows = self._presentation_messages(self.messages(child))
        live = self.live_message(child) if child in self._live else None
        if live:
            rows = [*rows, live]
        if limit:
            rows = rows[-limit:]
        from .shepherd_subagents import _bounded_messages
        return _bounded_messages(rows, limit_bytes)

    # ---- approvals for the trusted approval surface --------------------
    def _agent_approval_row(self, request_id, slot):
        sid = slot.get('sid') or ''
        marker = self.agent_run_child(sid)
        if marker is None:
            return None
        props = slot.get('props') or {}
        record = self._agent_read(marker.get('session'), marker.get('run')) or {}
        at = float(props.get('at') or 0) / 1000 or time.time()
        return {'id': AGENT_APPROVAL_PREFIX + request_id, 'kind': 'agent_tool',
                'name': str(props.get('tool') or 'tool').lower(),
                'intent': str(props.get('reason') or ''), 'input': props.get('input') or {},
                'status': 'waiting_user', 'approval_state': 'pending',
                'session_id': sid, 'parent_session_id': marker.get('session') or '',
                'agent': {'run_id': marker.get('run') or '',
                          # The id this run has in the parent's /agents list.
                          'row_id': AGENT_ROW_PREFIX + (marker.get('run') or ''),
                          'label': record.get('task_head') or '',
                          'engine': record.get('engine') or '', 'model': record.get('model') or ''},
                'created_at': at, 'updated_at': at}

    def agent_approvals(self):
        """Tool approvals waiting on the user inside agent-run Conversations only."""
        import copy
        with self._shepherd_approval_lock:
            slots = [(rid, {'sid': slot.get('sid'), 'props': copy.deepcopy(slot.get('props') or {})})
                     for rid, slot in self._shepherd_approvals.items()
                     if not slot['done'].is_set() and not slot.get('agent_decided')]
        rows = [self._agent_approval_row(rid, slot) for rid, slot in slots]
        return sorted((row for row in rows if row), key=lambda row: row['created_at'])

    def agent_approval_decide(self, op_id, approved):
        from app_control.runtime import AppControlError
        op_id = str(op_id or '')
        request_id = op_id[len(AGENT_APPROVAL_PREFIX):] if op_id.startswith(AGENT_APPROVAL_PREFIX) else ''
        with self._shepherd_approval_lock:
            slot = self._shepherd_approvals.get(request_id) if request_id else None
            if slot is None or self.agent_run_child(slot.get('sid') or '') is None:
                raise AppControlError('这条审批不存在或已结束', 404)
            if slot['done'].is_set() or slot.get('agent_decided'):
                raise AppControlError('这条审批已经结束，无法再处理', 409)
            # One decision per request: a second click cannot flip the first.
            slot['agent_decided'] = True
            row = self._agent_approval_row(request_id, slot)
        if not self.respond_permission(request_id, bool(approved)):
            raise AppControlError('这条审批已经结束，无法再处理', 409)
        row.update(status='queued' if approved else 'rejected',
                   approval_state='approved:ui_user' if approved else 'rejected:ui_user',
                   updated_at=time.time())
        return row

    # ---- deletion and restart ------------------------------------------
    def _agent_parent_deleted(self, parent_sid):
        """Children and records share the parent's lifetime."""
        if parent_sid in self.index:
            return
        state = self.__dict__.get('_agent_run_state')
        children = {row.get('child') for row in self._agent_records(parent_sid)}
        with self._lock:
            children.update(sid for sid, row in self.index.items() if isinstance(row, dict)
                            and (row.get('agent_parent') or {}).get('session') == parent_sid)
        if state is not None:
            with state.lock:
                entries = [entry for entry in state.live.values()
                           if entry['record']['parent'] == parent_sid]
            for entry in entries:
                self._agent_cancel(entry, 'parent_deleted')
                entry['done'].wait(5)
        for child in sorted(sid for sid in children if sid and sid in self.index):
            for attempt in range(30):
                try:
                    self.delete_session(child)
                    break
                except Conflict as exc:
                    # A just-cancelled child still holds its turn guard for a moment.
                    if attempt < 29:
                        time.sleep(.1)
                        continue
                    # Startup retries it: a child whose parent is gone is deleted then.
                    self._agent_log('子会话清理失败 %s: %s' % (child, type(exc).__name__))
                    break
                except Exception as exc:
                    self._agent_log('子会话清理失败 %s: %s' % (child, type(exc).__name__))
                    break
        root = self._agent_root()
        if root and _SID.fullmatch(parent_sid):
            shutil.rmtree(os.path.join(root, parent_sid), ignore_errors=True)

    def _agent_runs_recover(self):
        """After a restart no run is alive: close open records, drop orphaned children."""
        root = self._agent_root()
        try:
            parents = os.listdir(root) if root else []
        except OSError:
            parents = []
        for parent_sid in parents:
            for record in self._agent_records(parent_sid):
                if record.get('status') == 'running':
                    record.update(status='gone', reason='backend_restart',
                                  ended=int(time.time() * 1000))
                    try:
                        self._agent_write(record)
                    except Exception as exc:
                        self._agent_log('子运行记录收口失败 %s: %s' % (
                            record.get('run_id'), type(exc).__name__))
        for child in self._agent_hidden_ids():
            parent_sid = (self.agent_run_child(child) or {}).get('session') or ''
            if parent_sid in self.index:
                continue
            try:
                self.delete_session(child)
            except Exception as exc:
                self._agent_log('孤立子会话清理失败 %s: %s' % (child, type(exc).__name__))
            if root and _SID.fullmatch(parent_sid):
                shutil.rmtree(os.path.join(root, parent_sid), ignore_errors=True)
