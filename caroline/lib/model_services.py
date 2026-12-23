"""Host-owned dispatch for managed Claude Code, Codex, Pi and Freehand connections.

ModelServiceRegistry provides API routes. The lab store below is separate and
accepts synthetic loopback fixtures only. Never accept dispatch objects from UI.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import threading
import uuid


# These fields never belong in provider-agnostic engine defaults or native opts.
ROUTE_FIELDS = frozenset({'model_source', 'model_selections', 'route_id', 'route_epoch',
                          'connection_id', 'credential_epoch', 'selection_revision',
                          '_codex_dispatch', '_managed_dispatch'})
SUPPORTED_ENGINES = frozenset({'codex', 'pi'})  # isolated lab only
MANAGED_ENGINES = SUPPORTED_ENGINES | {'freehand', 'claude'}
SUPPORTED_PROTOCOLS = frozenset({'responses', 'chat_completions'})
_MINIMAL_ENV_KEYS = frozenset({'LANG', 'PATH', 'TMPDIR', 'TMP', 'TEMP',
                               'USER', 'LOGNAME', 'LC_ALL', 'LC_CTYPE'})


def has_route_fields(value):
    return isinstance(value, dict) and not ROUTE_FIELDS.isdisjoint(value)


def has_routed_defaults(options):
    return isinstance(options, dict) and any(has_route_fields(v) for v in options.values())


class SelectionConflict(RuntimeError):
    """The operation needs a new explicit selection, not native fallback."""
    abort_queued_turn = True


@dataclass(frozen=True)
class Route:
    route_id: str
    connection_id: str
    alias: str
    model: str
    route_epoch: int
    engine: str = 'codex'
    protocol: str = 'responses'
    billing: str = 'api'


@dataclass(frozen=True)
class Selection:
    session_id: str
    binding_id: str
    revision: int
    route: Route


@dataclass(frozen=True)
class Transfer:
    """A short-lived preview, not an approval. No prompt or credential data."""
    operation_id: str
    source: Selection
    target: Route
    through: int
    generation: int
    history_digest: str
    expires: float


def _dispatch_base_url(checked):
    if isinstance(checked, str) and checked:
        return checked
    return f'http://127.0.0.1:{checked}/v1'


def _route_credentials(store, selection):
    # Resolve the endpoint and secret from one versioned row, never a later
    # connection lookup that could cross an intervening account replacement.
    if hasattr(store, 'resolve_credentials'):
        return store.resolve_credentials(selection)
    return (_dispatch_base_url(store.check(selection)),
            store.fixture_credential(selection.route.connection_id))


def _is_loopback_url(url):
    return url.startswith('http://127.0.0.1:') or url.startswith('http://localhost:')


def _managed_network_env(base_url):
    if _is_loopback_url(base_url):
        return {'NO_PROXY': '127.0.0.1,localhost', 'no_proxy': '127.0.0.1,localhost',
                'CAROLINE_NETWORK_MODE': 'direct'}
    # Real HTTPS providers inherit only explicit Caroline network/proxy settings, never ambient secrets.
    keys = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
            'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
            'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'NODE_EXTRA_CA_CERTS',
            'CAROLINE_NETWORK_MODE', 'CAROLINE_NETWORK_REVISION', 'CAROLINE_NETWORK_RESOLUTION')
    return {k: v for k, v in os.environ.items() if k in keys}


@dataclass(frozen=True)
class CodexDispatch:
    """In-process authority, never obtained from a conversation options dict."""
    selection: Selection
    _store: object = field(repr=False)

    @property
    def allow_tools(self):
        return bool(getattr(self._store, 'allow_tools', False))

    @property
    def provider(self):
        route = self.selection.route
        return f'caroline_{route.route_id}_{route.route_epoch}_{self.selection.revision}'

    @property
    def model(self):
        return self.selection.route.model

    def verify(self, binding):
        if (binding.get('engine') != 'codex' or
                binding.get('conversation_id') != self.selection.session_id or
                binding.get('binding_id') != self.selection.binding_id):
            raise SelectionConflict('执行绑定与已确认的模型选择不符')
        self.check_current()

    def check_current(self):
        self._store.check(self.selection)

    def verify_history(self, state):
        self._store.check_history(self.selection, state)

    def is_current(self):
        try:
            self.check_current()
        except (SelectionConflict, sqlite3.Error):
            return False
        return True

    def configure(self, home):
        """Write only public protocol configuration to a fresh private HOME."""
        base_url = _dispatch_base_url(self._store.check(self.selection))
        safe_name = json.dumps(self.selection.route.alias or 'Caroline managed')
        safe_url = json.dumps(base_url)
        with (Path(home) / 'config.toml').open('x', encoding='utf-8') as f:
            f.write(f'''model_provider = "{self.provider}"
check_for_update_on_startup = false
web_search = "disabled"
[analytics]
enabled = false
[shell_environment_policy]
inherit = "core"
exclude = ["CAROLINE_MODEL_ACCESS"]
[model_providers.{self.provider}]
name = {safe_name}
base_url = {safe_url}
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
env_key = "CAROLINE_MODEL_ACCESS"
request_max_retries = 0
stream_max_retries = 0
''')

    def environment(self, home):
        base_url, value = _route_credentials(self._store, self.selection)
        if not isinstance(value, str) or not value:
            raise SelectionConflict('缺少受管连接授权')
        # Never read native profiles or ambient secrets.
        env = {k: v for k, v in os.environ.items() if k.upper() in _MINIMAL_ENV_KEYS}
        env.update(_managed_network_env(base_url))
        env.update(HOME=str(home), CODEX_HOME=str(home), CFFIXED_USER_HOME=str(home),
                   CAROLINE_MODEL_ACCESS=value)
        return env


_PI_API_MAP = {
    'responses': 'openai-responses',
    'chat_completions': 'openai-completions',
    'anthropic_messages': 'anthropic-messages',
    'google_generative_ai': 'google-generative-ai',
}


@dataclass(frozen=True)
class _ManagedDispatch:
    """Versioned, binding-specific authority. Never serialize this into options."""
    selection: Selection
    _store: object = field(repr=False)

    @property
    def allow_tools(self):
        return bool(getattr(self._store, 'allow_tools', False))

    @property
    def provider(self):
        route = self.selection.route
        return f'caroline_{route.route_id}_{route.route_epoch}_{self.selection.revision}'

    @property
    def model(self):
        return self.selection.route.model

    def verify(self, binding):
        if (binding.get('engine') != self.engine or self.selection.route.engine != self.engine or
                binding.get('conversation_id') != self.selection.session_id or
                binding.get('binding_id') != self.selection.binding_id):
            raise SelectionConflict('执行绑定与已确认的模型选择不符')
        self.check_current()

    def check_current(self):
        self._store.check(self.selection)

    def verify_history(self, state):
        self._store.check_history(self.selection, state)

    def is_current(self):
        try:
            self.check_current()
        except (SelectionConflict, sqlite3.Error):
            return False
        return True


@dataclass(frozen=True)
class ClaudeDispatch(_ManagedDispatch):
    """One isolated Claude Code invocation; no subscription or native config."""
    engine = 'claude'
    service_id: str

    def verify(self, binding):
        route = self.selection.route
        if route.protocol != 'anthropic_messages' or route.billing not in ('api', 'enterprise'):
            raise SelectionConflict('Claude Code 需要 Anthropic Messages API 连接')
        super().verify(binding)

    def environment(self, home):
        base, value = _route_credentials(self._store, self.selection)
        if not isinstance(value, str) or not re.fullmatch(r'[!-~]{1,4096}', value):
            raise SelectionConflict('缺少有效的 Claude Code API 密钥')
        # Claude Code appends /v1/messages. Accept the same optional /v1 suffix
        # as catalog discovery, keeping any gateway path prefix intact.
        base = base.rstrip('/').removesuffix('/v1')
        env = {k: v for k, v in os.environ.items() if k.upper() in _MINIMAL_ENV_KEYS}
        env.update(_managed_network_env(base))
        env.update(HOME=str(home), USERPROFILE=str(home), CFFIXED_USER_HOME=str(home),
                   ANTHROPIC_BASE_URL=base, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')
        # OpenRouter uses bearer auth. Never send the key in both headers.
        auth = 'ANTHROPIC_AUTH_TOKEN' if self.service_id == 'openrouter' else 'ANTHROPIC_API_KEY'
        env[auth] = value
        return env


class PiDispatch(_ManagedDispatch):
    """In-process authority for isolated Pi execution sharing a managed connection."""
    engine = 'pi'

    @property
    def model_ref(self):
        return f'{self.provider}/{self.model}'

    def configure(self, agent_dir, *, max_tokens=4096):
        """Write only public protocol metadata to a fresh private agentDir; never write secrets."""
        base_url = _dispatch_base_url(self._store.check(self.selection))
        api = _PI_API_MAP.get(self.selection.route.protocol, 'openai-responses')
        auth_header = api in ('openai-responses', 'openai-completions')
        payload = {
            'providers': {
                self.provider: {
                    'name': self.selection.route.alias or 'Caroline managed',
                    'baseUrl': base_url,
                    'apiKey': '$CAROLINE_MODEL_ACCESS',
                    'api': api,
                    'authHeader': auth_header,
                    'models': [{
                        'id': self.model,
                        'name': self.model,
                        'reasoning': False,
                        'input': ['text'],
                        'contextWindow': 128000,
                        'maxTokens': max_tokens,
                    }],
                }
            }
        }
        with (Path(agent_dir) / 'models.json').open('x', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def environment(self, agent_dir):
        base_url, value = _route_credentials(self._store, self.selection)
        if not isinstance(value, str) or not value:
            raise SelectionConflict('缺少受管连接授权')
        # Isolated Pi never reads ~/.pi, local extensions, or ambient secrets.
        env = {k: v for k, v in os.environ.items() if k.upper() in _MINIMAL_ENV_KEYS}
        env.update(_managed_network_env(base_url))
        env.update(HOME=str(agent_dir), PI_CODING_AGENT_DIR=str(agent_dir),
                   CFFIXED_USER_HOME=str(agent_dir),
                   CAROLINE_WEB_TOOLS='0',
                   CAROLINE_MODEL_ACCESS=value)
        return env


class FreehandDispatch(PiDispatch):
    """Only the model transport is shared. Freehand owns the agent and tools."""
    engine = 'freehand'


def _evict_binding(engine, binding_id):
    if engine == 'codex':
        from codex_appserver import evict_session
        evict_session('shepherd:' + binding_id)
    elif engine == 'pi':
        from shepherd.resident_process import drop
        drop(binding_id)


class PilotRoutes:
    """One owner, one isolated database. No credentials in SQLite or options.

    One connection_id may be authorized for multiple engines (Codex and Pi)
    without duplicating credentials. Only new, empty conversations can be
    enrolled; explicit in-process confirmation is required to change routes.
    """
    def __init__(self, directory, *, fixture_credential):
        root = Path(directory)
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path = root / 'routes.sqlite3'
        self.fixture_credential = fixture_credential
        # A previous host's preview cannot be confirmed by a new owner instance.
        self._host = uuid.uuid4().hex
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS routes(
                    route_id TEXT PRIMARY KEY, connection_id TEXT NOT NULL,
                    alias TEXT NOT NULL, model TEXT NOT NULL,
                    route_epoch INTEGER NOT NULL, port INTEGER NOT NULL, enabled INTEGER NOT NULL,
                    engine TEXT NOT NULL DEFAULT 'codex',
                    protocol TEXT NOT NULL DEFAULT 'responses',
                    billing TEXT NOT NULL DEFAULT 'api',
                    UNIQUE(connection_id, engine),
                    UNIQUE(alias, engine));
                CREATE TABLE IF NOT EXISTS defaults(
                    engine TEXT PRIMARY KEY, route_id TEXT NOT NULL, route_epoch INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS selections(
                    session_id TEXT PRIMARY KEY, binding_id TEXT NOT NULL UNIQUE,
                    revision INTEGER NOT NULL, route_id TEXT, route_epoch INTEGER);
                CREATE TABLE IF NOT EXISTS transfers(
                    operation_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                    host TEXT NOT NULL, requested_at REAL NOT NULL,
                    source_route TEXT NOT NULL, source_epoch INTEGER NOT NULL,
                    source_revision INTEGER NOT NULL, target_route TEXT NOT NULL,
                    target_epoch INTEGER NOT NULL, generation INTEGER NOT NULL,
                    through_seq INTEGER NOT NULL, history_digest TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','cancelled','approved')));
                CREATE UNIQUE INDEX IF NOT EXISTS one_pending_transfer
                    ON transfers(session_id) WHERE status='pending';
            ''')
            cols = {row[1] for row in db.execute('PRAGMA table_info(routes)').fetchall()}
            for name, default in (('engine', "'codex'"), ('protocol', "'responses'"), ('billing', "'api'")):
                if name not in cols:
                    db.execute(f'ALTER TABLE routes ADD COLUMN {name} TEXT NOT NULL DEFAULT {default}')

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN IMMEDIATE')
            yield db

    @staticmethod
    def _route(row):
        if not row or not row['enabled']:
            raise SelectionConflict('模型连接已停用或不存在')
        return Route(
            route_id=row['route_id'],
            connection_id=row['connection_id'],
            alias=row['alias'],
            model=row['model'],
            route_epoch=row['route_epoch'],
            engine=row['engine'],
            protocol=row['protocol'],
            billing=row['billing'],
        )

    def register_loopback(self, alias, model, port, *, engine='codex', protocol='responses',
                          connection_id=None, billing='api'):
        if (type(port) is not int or not 0 < port < 65536 or not isinstance(alias, str)
                or not alias.strip() or engine not in SUPPORTED_ENGINES
                or protocol not in SUPPORTED_PROTOCOLS
                or billing not in ('api', 'subscription')
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:-]{0,159}', model)):
            raise ValueError('模拟模型、协议、引擎或本机端口无效')
        if engine == 'codex' and protocol != 'responses':
            raise ValueError('Codex 受管路由仅支持 responses 协议')
        cid = connection_id or uuid.uuid4().hex
        if not isinstance(cid, str) or not re.fullmatch(r'[0-9a-f]{32}', cid):
            raise ValueError('连接标识无效')
        route = Route(uuid.uuid4().hex, cid, alias.strip(), model, 1,
                      engine=engine, protocol=protocol, billing=billing)
        with self.transaction() as db:
            db.execute('INSERT INTO routes(route_id,connection_id,alias,model,route_epoch,'
                       'port,enabled,engine,protocol,billing) VALUES (?,?,?,?,?,?,1,?,?,?)',
                       (route.route_id, route.connection_id, route.alias, route.model,
                        1, port, route.engine, route.protocol, route.billing))
        return route

    def register_shared_loopback(self, alias, model, port, *, engines=('codex', 'pi'),
                                 protocol='responses', billing='api'):
        """Create one connection_id authorized across multiple engines in one transaction."""
        engine_list = tuple(dict.fromkeys(engines))
        if not engine_list or any(e not in SUPPORTED_ENGINES for e in engine_list):
            raise ValueError('引擎列表无效')
        if (type(port) is not int or not 0 < port < 65536 or not isinstance(alias, str)
                or not alias.strip() or protocol not in SUPPORTED_PROTOCOLS
                or billing not in ('api', 'subscription')
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:-]{0,159}', model)):
            raise ValueError('模拟模型、协议或本机端口无效')
        if 'codex' in engine_list and protocol != 'responses':
            raise ValueError('Codex 受管路由仅支持 responses 协议')
        cid = uuid.uuid4().hex
        created = {}
        with self.transaction() as db:
            for engine in engine_list:
                route = Route(uuid.uuid4().hex, cid, alias.strip(), model, 1,
                              engine=engine, protocol=protocol, billing=billing)
                db.execute('INSERT INTO routes(route_id,connection_id,alias,model,route_epoch,'
                           'port,enabled,engine,protocol,billing) VALUES (?,?,?,?,?,?,1,?,?,?)',
                           (route.route_id, route.connection_id, route.alias, route.model,
                            1, port, route.engine, route.protocol, route.billing))
                created[engine] = route
        return created

    def catalog(self, *, engine=None):
        if engine is not None and engine not in SUPPORTED_ENGINES:
            raise ValueError('未知引擎')
        with self.transaction() as db:
            if engine is None:
                rows = db.execute('SELECT * FROM routes WHERE enabled=1 ORDER BY alias, engine')
            else:
                rows = db.execute('SELECT * FROM routes WHERE enabled=1 AND engine=? ORDER BY alias',
                                  (engine,))
            return [self._route(row) for row in rows]

    def disable(self, route):
        with self.transaction() as db:
            changed = db.execute('UPDATE routes SET enabled=0, route_epoch=route_epoch+1 '
                                 'WHERE route_id=? AND route_epoch=? AND enabled=1',
                                 (route.route_id, route.route_epoch))
            if not changed.rowcount:
                raise SelectionConflict('连接版本冲突')
            bindings = db.execute('SELECT binding_id FROM selections WHERE route_id=?',
                                  (route.route_id,)).fetchall()
        # Close outside the transaction; a busy turn checks again before submit
        # and retires its own connection when its terminal has been observed.
        for binding in bindings:
            _evict_binding(route.engine, binding['binding_id'])

    def disable_connection(self, connection_id):
        """Disable every engine route sharing one connection_id and evict all engines."""
        with self.transaction() as db:
            rows = db.execute('SELECT route_id, engine FROM routes WHERE connection_id=? AND enabled=1',
                              (connection_id,)).fetchall()
            if not rows:
                raise SelectionConflict('模型连接已停用或不存在')
            db.execute('UPDATE routes SET enabled=0, route_epoch=route_epoch+1 '
                       'WHERE connection_id=? AND enabled=1', (connection_id,))
            evictions = []
            for row in rows:
                bindings = db.execute('SELECT binding_id FROM selections WHERE route_id=?',
                                      (row['route_id'],)).fetchall()
                evictions.extend((row['engine'], b['binding_id']) for b in bindings)
        for engine, binding_id in evictions:
            _evict_binding(engine, binding_id)

    def set_default(self, route, *, engine=None):
        with self.transaction() as db:
            if route is None:
                target_engine = engine or 'codex'
                if target_engine not in SUPPORTED_ENGINES:
                    raise ValueError('未知引擎')
                db.execute('DELETE FROM defaults WHERE engine=?', (target_engine,))
                return
            current = self._route(db.execute('SELECT * FROM routes WHERE route_id=?',
                                             (route.route_id,)).fetchone())
            if current != route or (engine is not None and current.engine != engine):
                raise SelectionConflict('连接已变化')
            db.execute('INSERT OR REPLACE INTO defaults VALUES (?,?,?)',
                       (current.engine, current.route_id, current.route_epoch))

    def bind_new(self, state, route=None):
        """Call once after creating a fresh unified conversation, never on load."""
        binding = state['bindings'][state['lease']['binding_id']]
        engine = binding['engine']
        if (engine not in SUPPORTED_ENGINES or state['turns'] or len(state['bindings']) != 1
                or not binding['binding_id'].startswith('ubind_')):
            raise SelectionConflict('仅支持新的空白受管会话')
        sid = binding['conversation_id']
        with self.transaction() as db:
            if db.execute('SELECT 1 FROM selections WHERE session_id=?', (sid,)).fetchone():
                raise SelectionConflict('已绑定的会话不能改用另一账号')
            if route is None:
                default = db.execute('SELECT * FROM defaults WHERE engine=?', (engine,)).fetchone()
                if default:
                    route = self._route(db.execute('SELECT * FROM routes WHERE route_id=? '
                        'AND route_epoch=?', (default['route_id'], default['route_epoch'])).fetchone())
            else:
                current = self._route(db.execute('SELECT * FROM routes WHERE route_id=?',
                                                 (route.route_id,)).fetchone())
                if current != route or current.engine != engine:
                    raise SelectionConflict('模型选择已失效或与会话引擎不匹配')
            db.execute('INSERT INTO selections VALUES (?,?,?,?,?)',
                       (sid, binding['binding_id'], 1, route and route.route_id, route and route.route_epoch))
        return Selection(sid, binding['binding_id'], 1, route) if route else None

    def _resolve(self, db, sid):
        row = db.execute('SELECT * FROM selections WHERE session_id=?', (sid,)).fetchone()
        if not row or row['route_id'] is None:
            return None, None
        target = db.execute('SELECT * FROM routes WHERE route_id=? AND route_epoch=?',
                            (row['route_id'], row['route_epoch'])).fetchone()
        route = self._route(target)
        return Selection(sid, row['binding_id'], row['revision'], route), target['port']

    def selected(self, sid):
        with self.transaction() as db:
            return self._resolve(db, sid)[0]

    def check(self, selection):
        with self.transaction() as db:
            current, port = self._resolve(db, selection.session_id)
            if db.execute("SELECT 1 FROM transfers WHERE session_id=? AND status='pending'",
                          (selection.session_id,)).fetchone():
                raise SelectionConflict('切换连接等待确认，未发送消息')
            if current != selection:
                raise SelectionConflict('待发消息的模型选择已变化')
            return port

    def check_history(self, selection, state):
        """A later repair of the already approved prefix needs fresh consent."""
        if selection.revision == 1:
            return  # Enrolment admits only an empty conversation.
        from shepherd.coordinator import digest
        with self.transaction() as db:
            row = db.execute("SELECT through_seq,history_digest,generation FROM transfers "
                             "WHERE session_id=? AND source_revision=? AND target_route=? "
                             "AND target_epoch=? AND status='approved'",
                             (selection.session_id, selection.revision - 1,
                              selection.route.route_id, selection.route.route_epoch)).fetchone()
        if (not row or state.get('active_binding_id') != selection.binding_id
                or state.get('producer_generation') != row['generation']
                or len(state['turns']) < row['through_seq']
                or digest([t['turn_hash'] for t in state['turns'][:row['through_seq']]])
                != row['history_digest']):
            raise SelectionConflict('已确认的历史不再匹配，未发送消息')

    def dispatch(self, selection):
        if not isinstance(selection, Selection):
            raise SelectionConflict('未选定受管模型')
        self.check(selection)
        if selection.route.engine == 'pi':
            return PiDispatch(selection, self)
        if selection.route.engine == 'codex':
            return CodexDispatch(selection, self)
        raise SelectionConflict('暂不支持该受管引擎')

    @staticmethod
    def _history_boundary(coordinator, selection):
        from shepherd.coordinator import digest
        state = coordinator.state(selection.session_id)
        if (not state or state.get('active_turn') or state.get('pending_switch')
                or state.get('tombstone') or state.get('mode') != 'active'
                or state.get('active_binding_id') != selection.binding_id
                or len(state['bindings']) != 1):
            raise SelectionConflict('会话有未完成操作或绑定已变化')
        turns = state['turns']
        if any(t['history_state'] != 'available' or t['outcome'] != 'completed'
               or t['producer_binding_id'] != selection.binding_id
               or t.get('unfinished_tool_ids') for t in turns):
            raise SelectionConflict('当前历史尚不能完整核验，请新建空白会话')
        return (len(turns), state['producer_generation'], digest([t['turn_hash'] for t in turns]))

    def _validate_change(self, db, source, target):
        current, _ = self._resolve(db, source.session_id)
        if current != source or target.route_id == source.route.route_id:
            raise SelectionConflict('原连接或选择版本已变化')
        actual = self._route(db.execute('SELECT * FROM routes WHERE route_id=?',
                                        (target.route_id,)).fetchone())
        if actual != target or actual.engine != source.route.engine:
            raise SelectionConflict('目标连接已变化或与会话引擎不匹配')

    def request_change(self, coordinator, source, target):
        """Read only manifest metadata; never prepare a target or fetch its secret."""
        with self.transaction() as db:
            self._validate_change(db, source, target)
            through, generation, fingerprint = self._history_boundary(coordinator, source)
            if db.execute("SELECT 1 FROM transfers WHERE session_id=? AND status='pending'",
                          (source.session_id,)).fetchone():
                raise SelectionConflict('已有待确认的切换，请先取消或确认')
            now = time.monotonic()
            op = uuid.uuid4().hex
            db.execute("INSERT INTO transfers VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'pending')",
                       (op, source.session_id, self._host, now, source.route.route_id,
                        source.route.route_epoch, source.revision, target.route_id,
                        target.route_epoch, generation, through, fingerprint))
        return Transfer(op, source, target, through, generation, fingerprint, now + 120)

    def cancel_change(self, sid, operation_id):
        # Cancellation also works after a host restart. It can never grant access.
        with self.transaction() as db:
            result = db.execute("UPDATE transfers SET status='cancelled' WHERE operation_id=? "
                                "AND session_id=? AND status='pending'", (operation_id, sid))
            if result.rowcount != 1:
                raise SelectionConflict('该确认已作废')

    def pending_change(self, sid):
        with self.transaction() as db:
            row = db.execute("SELECT operation_id FROM transfers WHERE session_id=? AND status='pending'",
                             (sid,)).fetchone()
            return row[0] if row else None

    def confirm_change(self, coordinator, preview):
        """Host only. Serialize with dispatch checks and compare every preview field.

        begin_round reserves an active turn before UnifiedRunner revalidates its
        dispatch. A racing send therefore either blocks confirmation here, or
        fails the revision check before preparing any context.
        """
        source, target = preview.source, preview.target
        with self.transaction() as db:
            row = db.execute("SELECT * FROM transfers WHERE operation_id=? AND host=? "
                             "AND status='pending'", (preview.operation_id, self._host)).fetchone()
            if not row or time.monotonic() >= row['requested_at'] + 120:
                raise SelectionConflict('确认已过期，请取消原操作后重新选择')
            self._validate_change(db, source, target)
            recorded = (row['session_id'], row['source_route'], row['source_epoch'],
                        row['source_revision'], row['target_route'], row['target_epoch'],
                        row['through_seq'], row['generation'], row['history_digest'], row['requested_at'] + 120)
            if recorded != (source.session_id, source.route.route_id, source.route.route_epoch,
                            source.revision, target.route_id, target.route_epoch,
                            preview.through, preview.generation, preview.history_digest, preview.expires):
                raise SelectionConflict('确认内容与切换请求不一致')
            if self._history_boundary(coordinator, source) != (
                    preview.through, preview.generation, preview.history_digest):
                raise SelectionConflict('待传递历史已变化，请重新确认')
            db.execute('UPDATE selections SET revision=revision+1, route_id=?, route_epoch=? '
                       'WHERE session_id=?', (target.route_id, target.route_epoch, source.session_id))
            db.execute("UPDATE transfers SET status='approved' WHERE operation_id=?", (preview.operation_id,))
            result = self._resolve(db, source.session_id)[0]
        _evict_binding(source.route.engine, source.binding_id)
        return result


@dataclass(frozen=True)
class QueuedMessage:
    request_id: str
    selection: Selection
    text: str = field(repr=False)


class PilotQueue:
    """In-memory pilot ingress. Only callers with a verified selection can enqueue.

    No delivery replay on restart or unknown status. The real turn records and
    recovery evidence belong to Shepherd, not a second message database.
    """
    def __init__(self, service, routes):
        self.service = service
        self.routes = routes
        self._lock = threading.Lock()
        self._pending = {}
        self._busy = set()

    def enqueue(self, selection, text):
        if not isinstance(text, str) or not text.strip() or text.startswith('/'):
            raise ValueError('模拟会话仅支持普通文本消息')
        self.routes.check(selection)
        item = QueuedMessage(uuid.uuid4().hex, selection, text)
        with self._lock:
            self._pending.setdefault(selection.session_id, []).append(item)
        return item

    def cancel(self, item):
        with self._lock:
            queue = self._pending.get(item.selection.session_id, [])
            if item not in queue:
                raise SelectionConflict('该消息不在待发队列')
            queue.remove(item)

    def send(self, item):
        from shepherd.harness import ExecutionHarness
        from shepherd.unified_runners import UnifiedRunner
        sid = item.selection.session_id
        with self._lock:
            queue = self._pending.get(sid, [])
            if sid in self._busy or not queue or queue[0] != item:
                raise SelectionConflict('已有在途操作或该消息不在队首')
            # A changed selection remains queued for explicit cancellation;
            # refreshing it to the new account would change the recipient.
            dispatch = self.routes.dispatch(item.selection)
            self._busy.add(sid)
            queue.pop(0)
            if not queue:
                self._pending.pop(sid)
        try:
            active = self.service.active(sid)
            if not active['binding'] or active['state'].get('active_turn'):
                raise SelectionConflict('当前会话有未决回合或未选定执行引擎')
            dispatch.verify(active['binding'])
            dispatch.verify_history(active['state'])
            lease = active['lease']
            connector = self.service.connector(active['binding'])
            runner = UnifiedRunner(connector, managed_dispatch=dispatch, timeout=20)
            return ExecutionHarness(self.service.coordinator, connector, runner).run(
                sid, lease_id=lease['lease_id'], generation=lease['generation'],
                attempt_id='pilot_' + item.request_id, prompt=item.text,
                input_public=[{'type': 'message', 'role': 'user', 'content': [
                    {'type': 'input_text', 'text': item.text}]}])
        finally:
            with self._lock:
                self._busy.discard(sid)
