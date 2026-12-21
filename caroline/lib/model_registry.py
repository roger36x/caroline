"""Host-owned unified model service registry, templates, endpoints and routes.

Implements the data model and security invariants from architecture design v1.1:
- Metadata lives in DATA_HOME/model-services/registry.sqlite3 (never stores secrets,
  login URLs, inference payloads or raw upstream errors).
- Secrets live solely in an injected SecretStore (owner-only local file in the default registry)
  and are updated via candidate-write -> atomic-ref-swap -> orphan-cleanup.
- Separate version clocks: revision (metadata edits), route_epoch (security/routing
  boundary), credential_epoch (same-identity renewal), selection_revision (session).
- Idempotent operation log keyed by operation_id prevents replay and parameter swap.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


SERVICE_TEMPLATES = {
    'openai': {
        'service_id': 'openai',
        'version': 1,
        'label': 'OpenAI',
        'default_base_url': 'https://api.openai.com/v1',
        'allowed_hosts': ('api.openai.com',),
        'protocols': ('responses', 'chat_completions'),
        'engines': ('codex', 'pi', 'freehand'),
        'billing_modes': ('api', 'subscription'),
    },
    'anthropic': {
        'service_id': 'anthropic',
        'version': 1,
        'label': 'Anthropic',
        'default_base_url': 'https://api.anthropic.com',
        'allowed_hosts': ('api.anthropic.com',),
        'protocols': ('anthropic_messages',),
        'engines': ('claude', 'pi', 'freehand'),
        'billing_modes': ('api',),
    },
    'gemini': {
        'service_id': 'gemini',
        'version': 1,
        'label': 'Google Gemini',
        'default_base_url': 'https://generativelanguage.googleapis.com',
        'allowed_hosts': ('generativelanguage.googleapis.com',),
        'protocols': ('google_generative_ai',),
        'engines': ('pi', 'freehand'),
        'billing_modes': ('api',),
    },
    'deepseek': {
        'service_id': 'deepseek',
        'version': 1,
        'label': 'DeepSeek',
        'default_base_url': 'https://api.deepseek.com',
        'allowed_hosts': ('api.deepseek.com',),
        'protocols': ('chat_completions', 'responses'),
        'engines': ('codex', 'claude', 'pi', 'freehand'),
        'engine_protocols': {'claude': 'anthropic_messages'},
        'billing_modes': ('api',),
    },
    'openrouter': {
        'service_id': 'openrouter',
        'version': 1,
        'label': 'OpenRouter',
        'default_base_url': 'https://openrouter.ai/api/v1',
        'allowed_hosts': ('openrouter.ai',),
        'protocols': ('chat_completions', 'responses'),
        'engines': ('codex', 'claude', 'pi', 'freehand'),
        'engine_protocols': {'claude': 'anthropic_messages'},
        'billing_modes': ('api',),
    },
    'custom': {
        'service_id': 'custom',
        'version': 1,
        'label': 'Custom Gateway',
        'default_base_url': '',
        'allowed_hosts': None,
        'protocols': ('responses', 'chat_completions', 'anthropic_messages', 'google_generative_ai'),
        'engines': ('codex', 'claude', 'pi', 'freehand'),
        'billing_modes': ('api',),
    },
}

ENGINE_PROTOCOLS = {
    'claude': frozenset({'anthropic_messages'}),
    'codex': frozenset({'responses'}),
    'pi': frozenset({'responses', 'chat_completions', 'anthropic_messages', 'google_generative_ai'}),
    'freehand': frozenset({'responses', 'chat_completions', 'anthropic_messages', 'google_generative_ai'}),
}

_MODEL_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_./:-]{0,159}$')


class RegistryError(RuntimeError):
    http_status = 400

    def __init__(self, message, *, code='registry_error', status=None):
        super().__init__(message)
        self.code = code
        if status is not None:
            self.http_status = status


class ConflictError(RegistryError):
    http_status = 409

    def __init__(self, message, *, code='conflict'):
        super().__init__(message, code=code, status=409)


class IncompatibleError(RegistryError):
    http_status = 422

    def __init__(self, message, *, code='incompatible'):
        super().__init__(message, code=code, status=422)


class ForbiddenError(RegistryError):
    http_status = 403

    def __init__(self, message, *, code='forbidden'):
        super().__init__(message, code=code, status=403)


class MemorySecretStore:
    """In-memory SecretStore implementing two-phase candidate/swap/cleanup semantics."""

    def __init__(self):
        self._items = {}

    def put(self, ref, secret):
        if not isinstance(ref, str) or not ref or not isinstance(secret, str) or not secret:
            raise ValueError('无效的凭证引用或密钥值')
        self._items[ref] = secret

    def get(self, ref):
        return self._items.get(ref)

    def delete(self, ref):
        self._items.pop(ref, None)

    def has(self, ref):
        return ref in self._items


def default_secrets_path():
    override = os.environ.get('CAROLINE_MODEL_SECRETS_PATH', '').strip()
    if override:
        return Path(override).expanduser()
    return Path('~/.config/caroline/model-secrets.json').expanduser()


class FileSecretStore:
    """Owner-only 0600 JSON secret store with atomic writes and symlink rejection.

    Stored outside repo/workspace/SQLite/logs (default: ~/.config/caroline/model-secrets.json).
    Compatible across macOS, Windows and Linux without native keychain prompts.
    """

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_secrets_path()

    @contextmanager
    def _locked(self):
        # Each HTTP request constructs a new registry; serialize by path across
        # instances/processes rather than using a per-object mutex.
        from durable_json import locked
        self._ensure_safe_paths()
        with locked(str(self.path)):
            yield

    def _ensure_safe_paths(self):
        parent = self.path.parent
        parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if parent.is_symlink():
            raise RegistryError('凭证目录不能是符号链接', code='unsafe_secret_path')
        from oscompat import loose_mode
        if loose_mode(parent.stat().st_mode):
            os.chmod(parent, 0o700)
        if os.path.lexists(self.path):
            st = os.lstat(self.path)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise RegistryError('凭证文件不能是符号链接或特殊文件', code='unsafe_secret_path')

    def _read_all(self):
        self._ensure_safe_paths()
        if not self.path.exists():
            return {}
        try:
            raw = self.path.read_text(encoding='utf-8')
            data = json.loads(raw)
            if not isinstance(data, dict) or not all(isinstance(v, str) and v for v in data.values()):
                raise ValueError('invalid secret store')
            return data
        except (OSError, ValueError):
            raise RegistryError('凭证文件无法读取，已保留原文件', code='unreadable_secret_store', status=503) from None

    def _write_all(self, data):
        self._ensure_safe_paths()
        tmp = self.path.with_name(f'.{self.path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        except BaseException:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def put(self, ref, secret):
        if not isinstance(ref, str) or not ref or not isinstance(secret, str) or not secret:
            raise ValueError('无效的凭证引用或密钥值')
        with self._locked():
            data = self._read_all()
            data[ref] = secret
            self._write_all(data)

    def get(self, ref):
        if not isinstance(ref, str) or not ref:
            return None
        with self._locked():
            return self._read_all().get(ref)

    def delete(self, ref):
        if not isinstance(ref, str) or not ref:
            return
        with self._locked():
            data = self._read_all()
            if ref in data:
                data.pop(ref, None)
                self._write_all(data)

    def has(self, ref):
        return self.get(ref) is not None


def default_registry(data_home):
    """Return production ModelServiceRegistry backed by 0600 FileSecretStore."""
    return ModelServiceRegistry(data_home, secret_store=FileSecretStore())


def validate_endpoint_url(url, *, service_id, allow_loopback_http=False, allow_private_network=False):
    """Validate and canonicalize an endpoint base URL against v1.1 security boundaries."""
    if not isinstance(url, str) or not url.strip() or len(url) > 512:
        raise RegistryError('服务地址无效', code='invalid_url')
    raw = url.strip()
    if any(ch.isspace() for ch in raw):
        raise RegistryError('服务地址不能包含空白字符', code='invalid_url')
    parsed = urllib.parse.urlparse(raw)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise RegistryError('服务地址不允许携带用户信息、查询参数或片段', code='invalid_url')
    host = (parsed.hostname or '').lower()
    if not host:
        raise RegistryError('服务地址缺少主机名', code='invalid_url')
    try:
        port = parsed.port
    except ValueError as exc:
        raise RegistryError('服务地址端口无效', code='invalid_url') from exc

    is_loopback = host in ('127.0.0.1', 'localhost', '::1')
    try:
        ip = ipaddress.ip_address(host)
        is_loopback = is_loopback or ip.is_loopback
        is_private = (ip.is_private or ip.is_link_local or ip.is_reserved
                      or ip.is_multicast or ip.is_unspecified)
    except ValueError:
        is_private = host.endswith('.local') or host.endswith('.internal')

    if parsed.scheme == 'https':
        pass
    elif parsed.scheme == 'http' and allow_loopback_http and is_loopback:
        pass
    else:
        raise RegistryError('仅允许 HTTPS 服务地址（环回 HTTP 仅限模拟环境）', code='insecure_url')

    if is_private and not is_loopback and not allow_private_network:
        raise RegistryError('私网地址需要单独确认后才可启用', code='private_network_unapproved')

    template = SERVICE_TEMPLATES.get(service_id)
    if not template:
        raise RegistryError('未知服务模板', code='unknown_service')
    allowed_hosts = template['allowed_hosts']
    if allowed_hosts is not None and not (allow_loopback_http and is_loopback):
        if host not in allowed_hosts:
            raise RegistryError(f'官方服务 {template["label"]} 不允许指向非官方主机', code='host_not_allowed')

    path = re.sub(r'/+', '/', parsed.path or '').rstrip('/')
    host_netloc = f'[{host}]' if ':' in host else host
    netloc = f'{host_netloc}:{port}' if port else host_netloc
    return f'{parsed.scheme}://{netloc}{path}'


def _route_protocol(template, engine, protocol):
    # Some providers expose Messages alongside their ordinary catalog/API.
    # Never infer this capability for an arbitrary OpenAI-compatible gateway.
    return template.get('engine_protocols', {}).get(engine, protocol)


def dispatch_templates():
    """Advertise only installed dispatch implementations, not future metadata types."""
    from model_services import MANAGED_ENGINES
    return {key: {**tpl, 'engines': tuple(e for e in tpl['engines'] if e in MANAGED_ENGINES),
                  'billing_modes': ('api',)} for key, tpl in SERVICE_TEMPLATES.items()}


def require_dispatchable(engine, billing):
    from model_services import MANAGED_ENGINES
    if engine not in MANAGED_ENGINES or billing != 'api':
        raise IncompatibleError('此引擎或计费方式尚未接入受管 API 服务', code='dispatch_unavailable')


def _op_digest(action, payload):
    canonical = json.dumps({'action': action, 'payload': payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class PublicRoute:
    route_id: str
    connection_id: str
    alias: str
    service_id: str
    billing: str
    engine: str
    protocol: str
    model: str
    route_epoch: int
    credential_epoch: int
    verified: bool
    remote_allowed: bool

    def to_public_dict(self):
        return {
            'route_id': self.route_id,
            'connection_id': self.connection_id,
            'alias': self.alias,
            'service_id': self.service_id,
            'billing': self.billing,
            'engine': self.engine,
            'protocol': self.protocol,
            'model': self.model,
            'route_epoch': self.route_epoch,
            'credential_epoch': self.credential_epoch,
            'verified': self.verified,
            'remote_allowed': self.remote_allowed,
        }


class _RejectProviderRedirect(urllib.request.HTTPRedirectHandler):
    # Never forward validation credentials beyond the selected endpoint.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ModelServiceRegistry:
    """Host-owned SQLite metadata registry for unified multi-engine providers."""

    def __init__(self, data_home, *, secret_store=None, clock=time.time):
        self.root = Path(data_home) / 'model-services'
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path = self.root / 'registry.sqlite3'
        self.secrets = secret_store if secret_store is not None else MemorySecretStore()
        self.clock = clock
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS connections(
                    connection_id TEXT PRIMARY KEY,
                    alias TEXT NOT NULL,
                    service_id TEXT NOT NULL,
                    template_version INTEGER NOT NULL,
                    billing TEXT NOT NULL CHECK(billing IN ('api','subscription')),
                    status TEXT NOT NULL CHECK(status IN ('active','paused','removed')),
                    revision INTEGER NOT NULL,
                    route_epoch INTEGER NOT NULL,
                    credential_epoch INTEGER NOT NULL,
                    secret_ref TEXT,
                    allowed_engines TEXT NOT NULL,
                    remote_allowed INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS active_alias_unique
                    ON connections(alias) WHERE status != 'removed';
                CREATE TABLE IF NOT EXISTS automatic_names(
                    connection_id TEXT PRIMARY KEY REFERENCES connections(connection_id),
                    base TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS endpoints(
                    endpoint_id TEXT PRIMARY KEY,
                    connection_id TEXT NOT NULL,
                    protocol TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    enabled INTEGER NOT NULL,
                    UNIQUE(connection_id, protocol)
                );
                CREATE TABLE IF NOT EXISTS routes(
                    route_id TEXT PRIMARY KEY,
                    connection_id TEXT NOT NULL,
                    endpoint_id TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    protocol TEXT NOT NULL,
                    model TEXT NOT NULL,
                    route_epoch INTEGER NOT NULL,
                    enabled INTEGER NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(connection_id, engine, protocol, model)
                );
                -- Never store an old value, a digest of it, or a login identifier.
                -- The marker survives deletion and prevents resurrection on restart.
                CREATE TABLE IF NOT EXISTS native_imports(
                    source TEXT PRIMARY KEY,
                    connection_id TEXT NOT NULL UNIQUE REFERENCES connections(connection_id)
                );
                CREATE TABLE IF NOT EXISTS defaults(
                    engine TEXT PRIMARY KEY,
                    route_id TEXT NOT NULL,
                    route_epoch INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS operations(
                    operation_id TEXT PRIMARY KEY,
                    action TEXT NOT NULL,
                    request_digest TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
            ''')

    @contextmanager
    def _tx(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN IMMEDIATE')
            yield db

    def _idempotent_check(self, db, operation_id, action, payload):
        if not operation_id:
            return None, None
        digest = _op_digest(action, payload)
        row = db.execute('SELECT action, request_digest, result_json FROM operations WHERE operation_id=?',
                         (operation_id,)).fetchone()
        if row is None:
            return digest, None
        if row['action'] != action or row['request_digest'] != digest:
            raise ConflictError('操作标识重复但参数不一致', code='operation_mismatch')
        return digest, json.loads(row['result_json'])

    def _record_op(self, db, operation_id, action, digest, result):
        if operation_id and digest:
            db.execute('INSERT INTO operations VALUES (?,?,?,?,?)',
                       (operation_id, action, digest, json.dumps(result, ensure_ascii=False), self.clock()))

    def imported_sources(self):
        with self._tx() as db:
            return {r['source'] for r in db.execute('SELECT source FROM native_imports')}

    def import_report(self):
        # Local-only metadata. A removed connection stays removed on startup.
        with self._tx() as db:
            return [dict(row) for row in db.execute("""
                SELECT n.source, c.service_id AS service,
                       CASE WHEN c.status='removed' THEN 'removed'
                            WHEN EXISTS(SELECT 1 FROM routes r WHERE r.connection_id=c.connection_id)
                              THEN 'imported' ELSE 'needsModel' END AS state
                FROM native_imports n JOIN connections c USING(connection_id)
            """)]

    def _check_import(self, db, source, secret):
        if db.execute('SELECT 1 FROM native_imports WHERE source=?', (source,)).fetchone():
            raise ConflictError('原生配置已处理', code='already_imported')
        for row in db.execute("SELECT secret_ref FROM connections WHERE status!='removed' AND secret_ref IS NOT NULL"):
            if self.secrets.get(row['secret_ref']) == secret:
                raise ConflictError('此密钥已经配置，请核对已有连接', code='already_managed')

    def _automatic_name(self, db, base):
        """Allocate under the create transaction; never renumber a user-supplied name."""
        used = {r['alias'] for r in db.execute("SELECT alias FROM connections WHERE status!='removed'")}
        group = db.execute("SELECT c.connection_id, c.alias FROM automatic_names n "
                           "JOIN connections c USING(connection_id) WHERE n.base=? AND c.status!='removed'",
                           (base,)).fetchall()
        if not group and base not in used:
            return base
        number = 1
        def allocate():
            nonlocal number
            while f'{base} {number}' in used:
                number += 1
            name = f'{base} {number}'
            used.add(name)
            return name
        for row in group:
            if row['alias'] == base:
                db.execute('UPDATE connections SET alias=?, revision=revision+1, updated_at=? '
                           'WHERE connection_id=?', (allocate(), self.clock(), row['connection_id']))
        return allocate()

    def _detach_name(self, db, cid):
        match = db.execute('SELECT base FROM automatic_names WHERE connection_id=?', (cid,)).fetchone()
        if not match:
            return
        db.execute('DELETE FROM automatic_names WHERE connection_id=?', (cid,))
        remaining = db.execute('SELECT connection_id FROM automatic_names WHERE base=?', (match['base'],)).fetchall()
        if len(remaining) == 1 and not db.execute(
                "SELECT 1 FROM connections WHERE alias=? AND status!='removed'", (match['base'],)).fetchone():
            db.execute('UPDATE connections SET alias=?, revision=revision+1, updated_at=? WHERE connection_id=?',
                       (match['base'], self.clock(), remaining[0]['connection_id']))

    def create_connection(self, *, alias=None, service_id, engines, protocol, models,
                          base_url=None, billing='api', secret=None,
                          remote_allowed=False, allow_loopback_http=False,
                          allow_private_network=False, operation_id=None, _native_source=None):
        """Create one managed connection usable across all approved compatible engines."""
        template = SERVICE_TEMPLATES.get(service_id)
        if not template:
            raise RegistryError('未知服务模板', code='unknown_service')
        if alias is not None and not isinstance(alias, str):
            raise RegistryError('连接名称格式无效', code='invalid_alias')
        alias = (alias or '').strip()
        if billing not in template['billing_modes']:
            raise IncompatibleError(f'{template["label"]} 不支持 {billing} 计费方式')
        if protocol not in template['protocols']:
            raise IncompatibleError(f'{template["label"]} 不支持协议 {protocol}')
        engine_list = tuple(dict.fromkeys(engines or ()))
        if not engine_list:
            raise RegistryError('必须至少选择一个授权引擎', code='empty_engines')
        for eng in engine_list:
            if eng not in template['engines']:
                raise IncompatibleError(f'首版不支持将 {template["label"]} 受管连接授权给 {eng}')
            if _route_protocol(template, eng, protocol) not in ENGINE_PROTOCOLS.get(eng, ()):
                raise IncompatibleError(f'引擎 {eng} 不兼容协议 {protocol}')
        model_list = tuple(dict.fromkeys(m.strip() for m in (models or ()) if isinstance(m, str) and m.strip()))
        if _native_source is not None and (_native_source not in ('codex', 'claude') or not secret
                                           or remote_allowed or billing != 'api' or operation_id):
            raise RegistryError('旧配置导入参数无效')
        # An imported key without a known model is inert until the user supplies IDs.
        initial_status = 'active' if model_list else 'paused'
        if (not model_list and not _native_source) or any(not _MODEL_RE.fullmatch(m) for m in model_list):
            raise RegistryError('模型列表无效', code='invalid_models')

        target_url = base_url if base_url is not None else template['default_base_url']
        canonical_url = validate_endpoint_url(
            target_url, service_id=service_id,
            allow_loopback_http=allow_loopback_http,
            allow_private_network=allow_private_network,
        )
        # Never put raw secret into operation digest payload.
        op_payload = {
            'alias': alias.strip(), 'service_id': service_id, 'engines': list(engine_list),
            'protocol': protocol, 'models': list(model_list), 'base_url': canonical_url,
            'billing': billing, 'remote_allowed': bool(remote_allowed), 'has_secret': bool(secret),
        }

        candidate_ref = None
        if secret is not None:
            if not isinstance(secret, str) or not secret.strip():
                raise RegistryError('密钥不能为空', code='invalid_secret')
            candidate_ref = 'sec_' + uuid.uuid4().hex
            self.secrets.put(candidate_ref, secret.strip())

        try:
            with self._tx() as db:
                if _native_source:
                    self._check_import(db, _native_source, secret)
                digest, replay = self._idempotent_check(db, operation_id, 'create', op_payload)
                if replay is not None:
                    if candidate_ref:
                        self.secrets.delete(candidate_ref)
                    return replay
                automatic = not alias
                if automatic:
                    base = (urllib.parse.urlsplit(canonical_url).hostname if service_id == 'custom'
                            else template['label'])
                    alias = self._automatic_name(db, base)
                now = self.clock()
                cid = uuid.uuid4().hex
                eid = uuid.uuid4().hex
                try:
                    db.execute('''INSERT INTO connections VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                               (cid, alias.strip(), service_id, template['version'], billing, initial_status,
                                1, 1, 1 if candidate_ref else 0, candidate_ref,
                                json.dumps(list(engine_list)), int(bool(remote_allowed)), now, now))
                except sqlite3.IntegrityError as exc:
                    raise ConflictError('连接别名已存在', code='duplicate_alias') from exc
                if automatic:
                    db.execute('INSERT INTO automatic_names VALUES (?,?)', (cid, base))
                if _native_source:
                    db.execute('INSERT INTO native_imports VALUES (?,?)', (_native_source, cid))
                db.execute('INSERT INTO endpoints VALUES (?,?,?,?,?)',
                           (eid, cid, protocol, canonical_url, int(bool(model_list))))
                routes = []
                for eng in engine_list:
                    wire = _route_protocol(template, eng, protocol)
                    for model in model_list:
                        rid = uuid.uuid4().hex
                        db.execute('INSERT INTO routes VALUES (?,?,?,?,?,?,1,1,0)',
                                   (rid, cid, eid, eng, wire, model))
                        routes.append({'route_id': rid, 'engine': eng, 'protocol': wire, 'model': model})
                result = {
                    'connection_id': cid,
                    'alias': alias.strip(),
                    'service_id': service_id,
                    'billing': billing,
                    'status': initial_status,
                    'revision': 1,
                    'route_epoch': 1,
                    'credential_epoch': 1 if candidate_ref else 0,
                    'engines': list(engine_list),
                    'remote_allowed': bool(remote_allowed),
                    'routes': routes,
                }
                self._record_op(db, operation_id, 'create', digest, result)
                return result
        except BaseException:
            if candidate_ref:
                self.secrets.delete(candidate_ref)
            raise

    def rename_connection(self, connection_id, new_alias, *, expected_revision, operation_id=None):
        """Rename metadata only: increments revision, keeps route_epoch intact."""
        if not isinstance(new_alias, str) or not new_alias.strip():
            raise RegistryError('连接别名不能为空', code='invalid_alias')
        op_payload = {'connection_id': connection_id, 'alias': new_alias.strip(),
                      'expected_revision': expected_revision}
        with self._tx() as db:
            digest, replay = self._idempotent_check(db, operation_id, 'rename', op_payload)
            if replay is not None:
                return replay
            row = db.execute('SELECT * FROM connections WHERE connection_id=?', (connection_id,)).fetchone()
            if not row or row['status'] == 'removed':
                raise RegistryError('连接不存在或已移除', code='not_found', status=404)
            if row['revision'] != expected_revision:
                raise ConflictError('连接版本冲突，请刷新后重试')
            new_rev = row['revision'] + 1
            try:
                db.execute('UPDATE connections SET alias=?, revision=?, updated_at=? WHERE connection_id=?',
                           (new_alias.strip(), new_rev, self.clock(), connection_id))
            except sqlite3.IntegrityError as exc:
                raise ConflictError('连接别名已存在', code='duplicate_alias') from exc
            self._detach_name(db, connection_id)
            result = {'connection_id': connection_id, 'alias': new_alias.strip(),
                      'revision': new_rev, 'route_epoch': row['route_epoch']}
            self._record_op(db, operation_id, 'rename', digest, result)
            return result

    def rotate_secret(self, connection_id, new_secret, *, expected_revision,
                      same_identity_renewal=False, operation_id=None):
        """Two-phase secret update: write candidate, swap ref atomically, clean orphan."""
        if not isinstance(new_secret, str) or not new_secret.strip():
            raise RegistryError('密钥不能为空', code='invalid_secret')
        op_payload = {'connection_id': connection_id, 'expected_revision': expected_revision,
                      'same_identity_renewal': bool(same_identity_renewal)}
        candidate_ref = 'sec_' + uuid.uuid4().hex
        self.secrets.put(candidate_ref, new_secret.strip())
        old_ref = None
        try:
            with self._tx() as db:
                digest, replay = self._idempotent_check(db, operation_id, 'rotate_secret', op_payload)
                if replay is not None:
                    self.secrets.delete(candidate_ref)
                    return replay
                row = db.execute('SELECT * FROM connections WHERE connection_id=?', (connection_id,)).fetchone()
                if not row or row['status'] == 'removed':
                    raise RegistryError('连接不存在或已移除', code='not_found', status=404)
                if row['revision'] != expected_revision:
                    raise ConflictError('连接版本冲突')
                old_ref = row['secret_ref']
                new_rev = row['revision'] + 1
                new_cred_epoch = row['credential_epoch'] + 1
                new_route_epoch = row['route_epoch'] if same_identity_renewal else row['route_epoch'] + 1
                db.execute('''UPDATE connections
                              SET secret_ref=?, revision=?, route_epoch=?, credential_epoch=?, updated_at=?
                              WHERE connection_id=?''',
                           (candidate_ref, new_rev, new_route_epoch, new_cred_epoch, self.clock(), connection_id))
                if new_route_epoch != row['route_epoch']:
                    db.execute('UPDATE routes SET route_epoch=?, verified=0 WHERE connection_id=?',
                               (new_route_epoch, connection_id))
                result = {'connection_id': connection_id, 'revision': new_rev,
                          'route_epoch': new_route_epoch, 'credential_epoch': new_cred_epoch}
                self._record_op(db, operation_id, 'rotate_secret', digest, result)
        except BaseException:
            self.secrets.delete(candidate_ref)
            raise
        if old_ref:
            self.secrets.delete(old_ref)
        return result

    def update_endpoint_url(self, connection_id, protocol, new_url, *, expected_revision,
                            allow_loopback_http=False, allow_private_network=False, operation_id=None):
        """Changing base_url pauses old routes and bumps route_epoch; never probes with old key."""
        with self._tx() as db:
            row = db.execute('SELECT * FROM connections WHERE connection_id=?', (connection_id,)).fetchone()
            if not row or row['status'] == 'removed':
                raise RegistryError('连接不存在或已移除', code='not_found', status=404)
            service_id = row['service_id']
        canonical = validate_endpoint_url(
            new_url, service_id=service_id,
            allow_loopback_http=allow_loopback_http,
            allow_private_network=allow_private_network,
        )
        op_payload = {'connection_id': connection_id, 'protocol': protocol,
                      'base_url': canonical, 'expected_revision': expected_revision}
        with self._tx() as db:
            digest, replay = self._idempotent_check(db, operation_id, 'update_endpoint', op_payload)
            if replay is not None:
                return replay
            row = db.execute('SELECT * FROM connections WHERE connection_id=?', (connection_id,)).fetchone()
            if not row or row['status'] == 'removed':
                raise RegistryError('连接不存在或已移除', code='not_found', status=404)
            if row['revision'] != expected_revision:
                raise ConflictError('连接版本冲突')
            ep = db.execute('SELECT endpoint_id FROM endpoints WHERE connection_id=? AND protocol=?',
                            (connection_id, protocol)).fetchone()
            if not ep:
                raise RegistryError('协议入口不存在', code='not_found', status=404)
            new_rev = row['revision'] + 1
            new_epoch = row['route_epoch'] + 1
            db.execute('UPDATE endpoints SET base_url=? WHERE endpoint_id=?', (canonical, ep['endpoint_id']))
            db.execute('UPDATE connections SET status=\'paused\', revision=?, route_epoch=?, updated_at=? '
                       'WHERE connection_id=?', (new_rev, new_epoch, self.clock(), connection_id))
            db.execute('UPDATE routes SET enabled=0, route_epoch=?, verified=0 WHERE connection_id=?',
                       (new_epoch, connection_id))
            result = {'connection_id': connection_id, 'status': 'paused',
                      'revision': new_rev, 'route_epoch': new_epoch}
            self._record_op(db, operation_id, 'update_endpoint', digest, result)
            return result

    def set_status(self, connection_id, status, *, expected_revision, operation_id=None):
        """Pause, resume or tombstone-remove a connection without deleting history."""
        if status not in ('active', 'paused', 'removed'):
            raise RegistryError('无效的连接状态')
        op_payload = {'connection_id': connection_id, 'status': status, 'expected_revision': expected_revision}
        old_ref = None
        with self._tx() as db:
            digest, replay = self._idempotent_check(db, operation_id, 'set_status', op_payload)
            if replay is not None:
                return replay
            row = db.execute('SELECT * FROM connections WHERE connection_id=?', (connection_id,)).fetchone()
            if not row:
                raise RegistryError('连接不存在', code='not_found', status=404)
            if row['status'] == 'removed' and status != 'removed':
                raise ConflictError('已移除的连接不可恢复，请新建连接')
            if row['revision'] != expected_revision:
                raise ConflictError('连接版本冲突')
            new_rev = row['revision'] + 1
            if status == 'active' and not db.execute(
                    'SELECT 1 FROM routes WHERE connection_id=?', (connection_id,)).fetchone():
                raise RegistryError('先补充模型 ID 再启用此连接', code='invalid_models')
            new_epoch = row['route_epoch'] + (1 if status != row['status'] else 0)
            if status == 'removed':
                old_ref = row['secret_ref']
                db.execute('''UPDATE connections SET status='removed', secret_ref=NULL,
                              revision=?, route_epoch=?, updated_at=? WHERE connection_id=?''',
                           (new_rev, new_epoch, self.clock(), connection_id))
                db.execute('UPDATE routes SET enabled=0, route_epoch=? WHERE connection_id=?',
                           (new_epoch, connection_id))
            else:
                db.execute('UPDATE connections SET status=?, revision=?, route_epoch=?, updated_at=? '
                           'WHERE connection_id=?', (status, new_rev, new_epoch, self.clock(), connection_id))
                db.execute('UPDATE routes SET enabled=?, route_epoch=? WHERE connection_id=?',
                           (1 if status == 'active' else 0, new_epoch, connection_id))
            if status == 'removed':
                self._detach_name(db, connection_id)
            result = {'connection_id': connection_id, 'status': status,
                      'revision': new_rev, 'route_epoch': new_epoch}
            self._record_op(db, operation_id, 'set_status', digest, result)
        if old_ref:
            self.secrets.delete(old_ref)
        return result

    def mark_verified(self, route_id, *, route_epoch):
        with self._tx() as db:
            changed = db.execute('UPDATE routes SET verified=1 WHERE route_id=? AND route_epoch=? AND enabled=1',
                                 (route_id, route_epoch))
            if not changed.rowcount:
                raise ConflictError('路由版本已变化或未启用')

    def public_catalog(self, *, engine=None, remote=False):
        """Return sanitized catalog snapshot: never leaks secrets, refs, account IDs or URLs."""
        if engine is not None and engine not in ENGINE_PROTOCOLS:
            return []
        with self._tx() as db:
            sql = '''
                SELECT r.route_id, r.connection_id, c.alias, c.service_id, c.billing,
                       r.engine, r.protocol, r.model, r.route_epoch, c.credential_epoch,
                       r.verified, c.remote_allowed
                FROM routes r
                JOIN connections c ON c.connection_id = r.connection_id
                WHERE c.status = 'active' AND r.enabled = 1
            '''
            params = []
            if engine is not None:
                sql += ' AND r.engine = ?'
                params.append(engine)
            if remote:
                sql += ' AND c.remote_allowed = 1'
            sql += ' ORDER BY c.alias, r.engine, r.model'
            rows = db.execute(sql, params).fetchall()
            return [PublicRoute(
                route_id=r['route_id'], connection_id=r['connection_id'], alias=r['alias'],
                service_id=r['service_id'], billing=r['billing'], engine=r['engine'],
                protocol=r['protocol'], model=r['model'], route_epoch=r['route_epoch'],
                credential_epoch=r['credential_epoch'], verified=bool(r['verified']),
                remote_allowed=bool(r['remote_allowed']),
            ).to_public_dict() for r in rows]

    def public_provider_summary(self, *, remote=False):
        """Sanitized per-service counts for the Settings -> API Services view."""
        summary = {sid: {'connections': 0, 'engines': [], 'verified': 0} for sid in SERVICE_TEMPLATES}
        with self._tx() as db:
            sql = "SELECT service_id, allowed_engines, status, connection_id FROM connections "
            sql += ("WHERE status='active' AND remote_allowed=1" if remote
                    else "WHERE status IN ('active','paused')")
            for row in db.execute(sql).fetchall():
                sid = row['service_id']
                if sid not in summary:
                    continue
                if row['status'] == 'paused':
                    # A paused key is configured, but grants no active engine or route.
                    summary[sid]['paused'] = summary[sid].get('paused', 0) + 1
                    continue
                summary[sid]['connections'] += 1
                engines = set(summary[sid]['engines']) | set(json.loads(row['allowed_engines']))
                summary[sid]['engines'] = sorted(engines)
                v = db.execute('SELECT COUNT(*) FROM routes WHERE connection_id=? AND enabled=1 AND verified=1',
                               (row['connection_id'],)).fetchone()[0]
                summary[sid]['verified'] += int(v > 0)
        return summary

    def resolve_route(self, route_id, *, route_epoch, engine, remote=False):
        """Validate a requested route for session selection; never returns secrets or URLs."""
        if isinstance(route_id, str) and route_id.startswith('ent_'):
            from model_enterprise import resolve
            return resolve(route_id, route_epoch, engine, remote)[0]
        with self._tx() as db:
            row = db.execute('''
                SELECT r.route_id, r.connection_id, c.alias, c.service_id, c.billing,
                       r.engine, r.protocol, r.model, r.route_epoch, c.credential_epoch,
                       r.verified, c.remote_allowed, c.status, r.enabled
                FROM routes r JOIN connections c ON c.connection_id = r.connection_id
                WHERE r.route_id = ?
            ''', (route_id,)).fetchone()
        if not row or row['status'] != 'active' or not row['enabled']:
            raise ConflictError('原连接不可用或已停用', code='route_unavailable')
        if row['engine'] != engine:
            raise IncompatibleError('该连接路由不支持所选引擎', code='engine_mismatch')
        if row['route_epoch'] != route_epoch:
            raise ConflictError('连接版本已变化，请重新选择', code='epoch_mismatch')
        if remote and not row['remote_allowed']:
            raise ForbiddenError('该连接未向远程设备开放，请在本机配置', code='remote_disallowed')
        return PublicRoute(
            route_id=row['route_id'], connection_id=row['connection_id'], alias=row['alias'],
            service_id=row['service_id'], billing=row['billing'], engine=row['engine'],
            protocol=row['protocol'], model=row['model'], route_epoch=row['route_epoch'],
            credential_epoch=row['credential_epoch'], verified=bool(row['verified']),
            remote_allowed=bool(row['remote_allowed']),
        ).to_public_dict()

    def tombstone_info(self, connection_id):
        """Return non-secret historical attribution even after a connection is removed."""
        with self._tx() as db:
            row = db.execute('SELECT connection_id, alias, service_id, billing, status FROM connections WHERE connection_id=?',
                             (connection_id,)).fetchone()
        if not row:
            return None
        return {
            'connection_id': row['connection_id'],
            'alias': row['alias'],
            'service_id': row['service_id'],
            'billing': row['billing'],
            'status': row['status'],
        }

    def list_connections(self, *, service_id=None, include_removed=False):
        """Local management view: sanitized metadata only, never returns secrets or refs."""
        with self._tx() as db:
            sql = 'SELECT c.*, n.source AS native_source FROM connections c LEFT JOIN native_imports n USING(connection_id)'
            clauses, params = [], []
            if not include_removed:
                clauses.append("status != 'removed'")
            if service_id:
                clauses.append('service_id = ?')
                params.append(service_id)
            if clauses:
                sql += ' WHERE ' + ' AND '.join(clauses)
            sql += ' ORDER BY created_at ASC, alias ASC'
            rows = db.execute(sql, params).fetchall()
            out = []
            for row in rows:
                cid = row['connection_id']
                eps = db.execute('SELECT endpoint_id, protocol, base_url, enabled FROM endpoints WHERE connection_id=?',
                                 (cid,)).fetchall()
                routes = db.execute(
                    'SELECT route_id, engine, protocol, model, route_epoch, enabled, verified '
                    'FROM routes WHERE connection_id=? ORDER BY engine, model', (cid,)
                ).fetchall()
                models = list(dict.fromkeys(r['model'] for r in routes))
                protocol = eps[0]['protocol'] if eps else ''
                base_url = eps[0]['base_url'] if eps else ''
                out.append({
                    'connection_id': cid,
                    'alias': row['alias'],
                    'service_id': row['service_id'],
                    'billing': row['billing'],
                    'status': row['status'],
                    'revision': row['revision'],
                    'route_epoch': row['route_epoch'],
                    'credential_epoch': row['credential_epoch'],
                    'has_secret': bool(row['secret_ref'] and self.secrets.has(row['secret_ref'])),
                    'native_source': row['native_source'],
                    'engines': json.loads(row['allowed_engines']),
                    'protocol': protocol,
                    'base_url': base_url,
                    'models': models,
                    'remote_allowed': bool(row['remote_allowed']),
                    'routes': [{
                        'route_id': r['route_id'], 'engine': r['engine'],
                        'protocol': r['protocol'], 'model': r['model'],
                        'route_epoch': r['route_epoch'], 'enabled': bool(r['enabled']),
                        'verified': bool(r['verified']),
                    } for r in routes],
                })
            return out

    def update_connection(self, connection_id, *, expected_revision, alias=None,
                          status=None, remote_allowed=None, secret=None,
                          base_url=None, engines=None, protocol=None, models=None,
                          allow_loopback_http=False, allow_private_network=False,
                          operation_id=None):
        """Atomic local update supporting metadata edits, secret rotation, and route rebuild."""
        with self._tx() as db:
            cur = db.execute('SELECT * FROM connections WHERE connection_id=?', (connection_id,)).fetchone()
            if not cur or cur['status'] == 'removed':
                raise RegistryError('连接不存在或已移除', code='not_found', status=404)
            cur_ep = db.execute('SELECT * FROM endpoints WHERE connection_id=?', (connection_id,)).fetchone()
            cur_routes = db.execute('SELECT * FROM routes WHERE connection_id=?', (connection_id,)).fetchall()

        service_id = cur['service_id']
        template = SERVICE_TEMPLATES[service_id]
        next_alias = cur['alias'] if alias is None else str(alias).strip()
        if not next_alias:
            raise RegistryError('连接别名不能为空', code='invalid_alias')
        next_status = cur['status'] if status is None else status
        if next_status not in ('active', 'paused', 'removed'):
            raise RegistryError('无效的连接状态')
        next_remote = bool(cur['remote_allowed']) if remote_allowed is None else bool(remote_allowed)
        next_protocol = cur_ep['protocol'] if protocol is None else protocol
        if next_protocol not in template['protocols']:
            raise IncompatibleError(f'{template["label"]} 不支持协议 {next_protocol}')
        next_engines = (tuple(json.loads(cur['allowed_engines'])) if engines is None
                        else tuple(dict.fromkeys(engines)))
        if not next_engines:
            raise RegistryError('必须至少选择一个授权引擎', code='empty_engines')
        for eng in next_engines:
            if eng not in template['engines']:
                raise IncompatibleError(f'首版不支持将 {template["label"]} 受管连接授权给 {eng}')
            if _route_protocol(template, eng, next_protocol) not in ENGINE_PROTOCOLS.get(eng, ()):
                raise IncompatibleError(f'引擎 {eng} 不兼容协议 {next_protocol}')
        cur_models = tuple(dict.fromkeys(r['model'] for r in cur_routes))
        next_models = (cur_models if models is None
                       else tuple(dict.fromkeys(m.strip() for m in models if isinstance(m, str) and m.strip())))
        if not next_models or any(not _MODEL_RE.fullmatch(m) for m in next_models):
            raise RegistryError('模型列表无效', code='invalid_models')
        next_url = cur_ep['base_url']
        url_changed = False
        if base_url is not None:
            next_url = validate_endpoint_url(
                base_url, service_id=service_id,
                allow_loopback_http=allow_loopback_http,
                allow_private_network=allow_private_network,
            )
            url_changed = (next_url != cur_ep['base_url'])
            if url_changed and secret is None and cur['secret_ref']:
                raise ConflictError('改用其他服务地址时必须同时提供新密钥', code='endpoint_requires_secret')
            if url_changed and status is None:
                # Changing endpoint URL pauses routes until explicitly resumed/verified.
                next_status = 'paused'

        boundary_changed = (
            url_changed
            or next_protocol != cur_ep['protocol']
            or tuple(next_engines) != tuple(json.loads(cur['allowed_engines']))
            or next_models != cur_models
            or secret is not None
            or next_status != cur['status']
        )

        op_payload = {
            'connection_id': connection_id, 'expected_revision': expected_revision,
            'alias': next_alias, 'status': next_status, 'remote_allowed': next_remote,
            'protocol': next_protocol, 'base_url': next_url, 'engines': list(next_engines),
            'models': list(next_models), 'has_new_secret': secret is not None,
        }

        candidate_ref = None
        if secret is not None:
            if not isinstance(secret, str) or not secret.strip():
                raise RegistryError('密钥不能为空', code='invalid_secret')
            candidate_ref = 'sec_' + uuid.uuid4().hex
            self.secrets.put(candidate_ref, secret.strip())

        old_ref = None
        try:
            with self._tx() as db:
                digest, replay = self._idempotent_check(db, operation_id, 'update_connection', op_payload)
                if replay is not None:
                    if candidate_ref:
                        self.secrets.delete(candidate_ref)
                    return replay
                row = db.execute('SELECT * FROM connections WHERE connection_id=?', (connection_id,)).fetchone()
                if not row or row['status'] == 'removed':
                    raise RegistryError('连接不存在或已移除', code='not_found', status=404)
                if row['revision'] != expected_revision:
                    raise ConflictError('连接版本冲突，请刷新后重试')

                new_rev = row['revision'] + 1
                new_epoch = row['route_epoch'] + (1 if boundary_changed else 0)
                new_cred_epoch = row['credential_epoch'] + (1 if candidate_ref else 0)
                new_secret_ref = row['secret_ref']
                if next_status == 'removed':
                    old_ref = row['secret_ref']
                    new_secret_ref = None
                    if candidate_ref:
                        self.secrets.delete(candidate_ref)
                        candidate_ref = None
                elif candidate_ref is not None:
                    old_ref = row['secret_ref']
                    new_secret_ref = candidate_ref

                try:
                    db.execute('''UPDATE connections
                                  SET alias=?, status=?, revision=?, route_epoch=?, credential_epoch=?,
                                      secret_ref=?, allowed_engines=?, remote_allowed=?, updated_at=?
                                  WHERE connection_id=?''',
                               (next_alias, next_status, new_rev, new_epoch, new_cred_epoch,
                                new_secret_ref, json.dumps(list(next_engines)), int(next_remote),
                                self.clock(), connection_id))
                except sqlite3.IntegrityError as exc:
                    raise ConflictError('连接别名已存在', code='duplicate_alias') from exc

                if alias is not None or next_status == 'removed':
                    self._detach_name(db, connection_id)
                ep_id = cur_ep['endpoint_id']
                db.execute('UPDATE endpoints SET protocol=?, base_url=?, enabled=? WHERE endpoint_id=?',
                           (next_protocol, next_url, 1 if next_status == 'active' else 0, ep_id))

                routes_changed = (
                    next_protocol != cur_ep['protocol']
                    or tuple(next_engines) != tuple(json.loads(cur['allowed_engines']))
                    or next_models != cur_models
                )
                if routes_changed:
                    db.execute('DELETE FROM routes WHERE connection_id=?', (connection_id,))
                    for eng in next_engines:
                        wire = _route_protocol(template, eng, next_protocol)
                        for model in next_models:
                            db.execute('INSERT INTO routes VALUES (?,?,?,?,?,?,?, ?,0)',
                                       (uuid.uuid4().hex, connection_id, ep_id, eng, wire,
                                        model, new_epoch, 1 if next_status == 'active' else 0))
                else:
                    db.execute('UPDATE routes SET enabled=?, route_epoch=?, '
                               'verified=CASE WHEN ? THEN 0 ELSE verified END WHERE connection_id=?',
                               (1 if next_status == 'active' else 0, new_epoch, boundary_changed, connection_id))

                result = {
                    'connection_id': connection_id, 'alias': next_alias, 'status': next_status,
                    'revision': new_rev, 'route_epoch': new_epoch, 'credential_epoch': new_cred_epoch,
                    'remote_allowed': next_remote, 'engines': list(next_engines),
                    'protocol': next_protocol, 'models': list(next_models),
                }
                self._record_op(db, operation_id, 'update_connection', digest, result)
        except BaseException:
            if candidate_ref:
                self.secrets.delete(candidate_ref)
            raise
        if old_ref:
            self.secrets.delete(old_ref)
        return result

    def resolve_execution(self, *, route_id, route_epoch, engine):
        """Internal host-only resolution returning base_url and secret for execution."""
        with self._tx() as db:
            row = db.execute('''
                SELECT r.route_id, r.connection_id, r.engine, r.protocol, r.model, r.route_epoch,
                       r.enabled, c.alias, c.service_id, c.billing, c.status, c.secret_ref,
                       e.base_url
                FROM routes r
                JOIN connections c ON c.connection_id = r.connection_id
                JOIN endpoints e ON e.endpoint_id = r.endpoint_id
                WHERE r.route_id = ?
            ''', (route_id,)).fetchone()
        if not row or row['status'] != 'active' or not row['enabled']:
            raise ConflictError('所选受管连接已停用或不存在，不会自动退回原生账号', code='route_unavailable')
        if row['engine'] != engine:
            raise IncompatibleError('所选受管路由与当前引擎不匹配', code='engine_mismatch')
        if row['route_epoch'] != route_epoch:
            raise ConflictError('受管连接配置已变化，请重新选择模型', code='epoch_mismatch')
        secret = self.secrets.get(row['secret_ref']) if row['secret_ref'] else None
        if not secret:
            raise ConflictError('受管连接缺少本地密钥，请在「设置 → API 服务」重新配置', code='missing_secret')
        return {
            'route_id': row['route_id'],
            'connection_id': row['connection_id'],
            'alias': row['alias'],
            'service_id': row['service_id'],
            'billing': row['billing'],
            'engine': row['engine'],
            'protocol': row['protocol'],
            'model': row['model'],
            'route_epoch': row['route_epoch'],
            'base_url': (row['base_url'].removesuffix('/v1') + '/anthropic'
                         if engine == 'claude' and row['service_id'] == 'deepseek' else row['base_url']),
            'secret': secret,
        }

    def build_dispatch(self, sid, binding_id, engine, selection_record, *, allow_tools=True):
        """Construct a verified engine dispatch backed by this registry."""
        from model_services import ClaudeDispatch, CodexDispatch, PiDispatch, FreehandDispatch, Route, Selection, SelectionConflict
        if not isinstance(selection_record, dict) or selection_record.get('model_source') != 'managed':
            return None
        if selection_record.get('billing') == 'enterprise':
            from model_enterprise import build_dispatch
            return build_dispatch(sid, binding_id, engine, selection_record, allow_tools)
        require_dispatchable(engine, selection_record.get('billing', 'api'))
        route_id = selection_record.get('route_id')
        route_epoch = selection_record.get('route_epoch')
        if not route_id or type(route_epoch) is not int:
            raise SelectionConflict('受管模型选择记录不完整，请重新选择')
        try:
            resolved = self.resolve_execution(route_id=route_id, route_epoch=route_epoch, engine=engine)
        except RegistryError as exc:
            raise SelectionConflict(str(exc)) from exc
        require_dispatchable(engine, resolved['billing'])
        route = Route(
            route_id=resolved['route_id'],
            connection_id=resolved['connection_id'],
            alias=resolved['alias'],
            model=resolved['model'],
            route_epoch=resolved['route_epoch'],
            engine=resolved['engine'],
            protocol=resolved['protocol'],
            billing=resolved['billing'],
        )
        sel = Selection(session_id=sid, binding_id=binding_id, revision=1, route=route)
        store = _RegistryDispatchStore(self, allow_tools=allow_tools)
        if engine == 'claude':
            return ClaudeDispatch(sel, store, resolved['service_id'])
        if engine == 'codex':
            return CodexDispatch(sel, store)
        if engine == 'pi':
            return PiDispatch(sel, store)
        if engine == 'freehand':
            return FreehandDispatch(sel, store)
        raise SelectionConflict(f'引擎 {engine} 暂不支持受管连接派发')

    def connection_models(self, connection_id, *, expected_revision=None, timeout=8.0, verify=False):
        """Look up the pinned address and key locally. Never accept a replacement URL here."""
        with self._tx() as db:
            row = db.execute('''
                SELECT c.connection_id, c.service_id, c.status, c.secret_ref, c.route_epoch, c.revision,
                       e.protocol, e.base_url
                FROM connections c
                JOIN endpoints e ON e.connection_id = c.connection_id
                WHERE c.connection_id = ?
            ''', (connection_id,)).fetchone()
        if not row or row['status'] == 'removed':
            raise RegistryError('连接不存在或已移除', code='not_found', status=404)
        secret = self.secrets.get(row['secret_ref']) if row['secret_ref'] else None
        if not secret:
            raise RegistryError('连接尚未配置密钥', code='missing_secret')

        if expected_revision is not None and row['revision'] != expected_revision:
            raise ConflictError('连接版本冲突，请刷新后重试')
        result = _read_model_catalog(row['base_url'], row['protocol'], secret, timeout)
        if not result['ok']:
            return result
        with self._tx() as db:
            current = db.execute('SELECT revision FROM connections WHERE connection_id=?',
                                 (connection_id,)).fetchone()
            if not current or current['revision'] != row['revision']:
                raise ConflictError('读取期间连接已变化，请刷新后重试')
            if verify and row['status'] == 'active':
                db.execute('UPDATE routes SET verified=1 WHERE connection_id=? AND route_epoch=? '
                           'AND enabled=1 AND protocol=?', (connection_id, row['route_epoch'], row['protocol']))
        return result

    def verify_connection(self, connection_id, *, timeout=8.0):
        result = self.connection_models(connection_id, timeout=timeout, verify=True)
        result.pop('models', None)
        return result


def discover_models(service_id, protocol, secret, base_url=None):
    """Local-only, explicit preview. No registry write, inference, or key persistence."""
    template = SERVICE_TEMPLATES.get(service_id) if isinstance(service_id, str) else None
    if not template or protocol not in template['protocols']:
        raise RegistryError('请核对服务和协议', code='invalid_protocol')
    if service_id != 'custom' and base_url is not None:
        raise RegistryError('官方目录地址不可更改', code='invalid_url')
    try:
        base = validate_endpoint_url(base_url or template['default_base_url'], service_id=service_id)
    except ValueError:
        raise RegistryError('请核对服务地址', code='invalid_url') from None
    return _read_model_catalog(base, protocol, secret, 10)


def _chat_id(entry, protocol, secret):
    if not isinstance(entry, dict):
        return None
    mid = entry.get('id')
    if protocol == 'google_generative_ai':
        methods = entry.get('supportedGenerationMethods')
        if methods is not None and (not isinstance(methods, list) or 'generateContent' not in methods):
            return None
        name = entry.get('name')
        if isinstance(name, str) and name.startswith('models/'):
            mid = name[7:]
    architecture = entry.get('architecture')
    if isinstance(architecture, dict):
        outputs = architecture.get('output_modalities')
        if isinstance(outputs, list) and 'text' not in outputs:
            return None
    if not isinstance(mid, str) or not _MODEL_RE.fullmatch(mid) or secret in mid:
        return None
    if mid.startswith(('text-embedding-', 'dall-e-', 'whisper-', 'tts-', 'gpt-image-',
                       'omni-moderation-', 'text-moderation-', 'sora-')):
        return None
    return mid


def _read_model_catalog(base, protocol, secret, timeout):
    """Bound memory/time and follow known cursor fields only, never provider URLs."""
    from model_subscription import classify_provider_error
    if not isinstance(secret, str) or not re.fullmatch(r'[!-~]{1,4096}', secret):
        raise RegistryError('请检查 API Key', code='invalid_secret')
    headers = {'Accept': 'application/json'}
    base = base.rstrip('/')
    params = {}
    if protocol == 'anthropic_messages':
        url = base + ('/models' if base.endswith('/v1') else '/v1/models')
        headers.update({'x-api-key':secret,'anthropic-version':'2023-06-01'})
        params['limit'] = 1000
    elif protocol == 'google_generative_ai':
        url = base + ('/models' if '/v1' in base else '/v1beta/models')
        headers['x-goog-api-key'] = secret
        params['pageSize'] = 1000
    else:
        url = base + '/models'
        headers['Authorization'] = 'Bearer ' + secret
    opener = urllib.request.build_opener(_RejectProviderRedirect())
    budget = 8 * 1024 * 1024
    deadline = time.monotonic() + timeout
    ids, seen = {}, set()
    status = 0
    def failure(category):
        return {'ok':False, 'status':status, 'category':category, 'model_count':0,
                'allow_billing_fallback':False}
    try:
        for _ in range(10):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return failure('network_error')
            path = url + ('?' + urllib.parse.urlencode(params) if params else '')
            req = urllib.request.Request(path, method='GET', headers=headers)
            with opener.open(req, timeout=remaining) as resp:
                status = resp.status
                raw = resp.read(budget + 1)
            budget -= len(raw)
            if budget < 0:
                return failure('catalog_limit')
            parsed = json.loads(raw)
            models = parsed.get('data', parsed.get('models')) if isinstance(parsed, dict) else None
            if not isinstance(models, list):
                return failure('invalid_response')
            for entry in models:
                mid = _chat_id(entry, protocol, secret)
                if mid:
                    ids[mid] = None
            if len(ids) > 4096:
                return failure('catalog_limit')
            if protocol == 'google_generative_ai' and parsed.get('nextPageToken'):
                key, cursor = 'pageToken', parsed['nextPageToken']
            elif protocol == 'anthropic_messages' and parsed.get('has_more'):
                key, cursor = 'after_id', parsed.get('last_id')
            else:
                if not ids:
                    return failure('empty_catalog')
                return {'ok':True, 'status':status, 'category':'ok', 'model_count':len(ids), 'models':list(ids)}
            if not isinstance(cursor, str) or not (0 < len(cursor) <= 2048) or cursor in seen:
                return failure('invalid_response')
            seen.add(cursor)
            params[key] = cursor
        return failure('catalog_limit')
    except urllib.error.HTTPError as exc:
        status = exc.code
        with closing(exc):
            try:
                obj = json.loads(exc.read(8192)).get('error')
                code = obj.get('code') or obj.get('type') if isinstance(obj, dict) else ''
            except (ValueError, AttributeError, RecursionError, OSError, http.client.HTTPException):
                code = ''
        return failure(classify_provider_error(status, error_code=code).category)
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
        return failure('network_error')
    except (ValueError, RecursionError):
        return failure('invalid_response')


class _RegistryDispatchStore:
    """Bind engine dispatches to versioned registry credentials."""

    def __init__(self, registry, *, allow_tools=True):
        self.registry = registry
        self.allow_tools = bool(allow_tools)

    def resolve_credentials(self, selection):
        from model_services import SelectionConflict
        try:
            resolved = self.registry.resolve_execution(
                route_id=selection.route.route_id,
                route_epoch=selection.route.route_epoch,
                engine=selection.route.engine,
            )
            if resolved['connection_id'] != selection.route.connection_id:
                raise SelectionConflict('连接已变化，请重新选择')
            return resolved['base_url'], resolved['secret']
        except RegistryError as exc:
            raise SelectionConflict(str(exc)) from exc

    def check_history(self, selection, state):
        # History consent for registry routes is enforced by PUT /session/{sid}/selection.
        self.check(selection)

    def check(self, selection):
        return self.resolve_credentials(selection)[0]
