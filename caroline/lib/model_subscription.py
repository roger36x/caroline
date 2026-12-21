"""Stage A2: Isolated OIDC/OAuth subscription lifecycle, independent of API keys.

Never reads native login files, never persists tokens in SQLite, never falls
back across billing modes (subscription <-> api), and never retries on unknown
tool/turn outcomes.
"""
import base64
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class SubscriptionError(RuntimeError):
    """Base error for managed subscription authorization and lifecycle."""
    allow_retry = False
    allow_billing_fallback = False

    def __init__(self, message, *, category='subscription_error'):
        super().__init__(message)
        self.category = category


class AuthorizationDeniedError(SubscriptionError):
    def __init__(self, message='授权已取消或被拒绝', *, category='authorization_denied'):
        super().__init__(message, category=category)


class EntitlementMissingError(SubscriptionError):
    def __init__(self, message='账号已登录但无可用推理套餐权益'):
        super().__init__(message, category='entitlement_missing')


class WorkspaceMismatchError(SubscriptionError):
    def __init__(self, message='检测到账号或工作区变化，请新建独立连接而非覆盖原连接'):
        super().__init__(message, category='workspace_mismatch')


class RefreshPausedError(SubscriptionError):
    def __init__(self, message, *, category='refresh_paused'):
        super().__init__(message, category=category)


class RevocationPartialError(SubscriptionError):
    def __init__(self, message='已在本地停用并清除凭证，但远端撤销未确认'):
        super().__init__(message, category='remote_revoke_failed')


@dataclass(frozen=True)
class AuthRequest:
    state: str
    nonce: str
    code_challenge: str
    authorization_url: str
    expires_at: float


@dataclass(frozen=True)
class SubscriptionRecord:
    connection_id: str
    alias: str
    subject: str
    workspace_id: str
    plan: str
    inference_entitled: bool
    status: str
    credential_epoch: int
    billing: str = 'subscription'


@dataclass(frozen=True)
class AccessGrant:
    connection_id: str
    credential_epoch: int
    access_token: str
    expires_at: float
    billing: str = 'subscription'


@dataclass(frozen=True)
class ProviderErrorClassification:
    category: str
    http_status: int
    detail_code: str
    allow_retry: bool = False
    allow_billing_fallback: bool = False


_QUOTA_CODES = frozenset({
    'insufficient_quota', 'usage_limit_reached', 'plan_limit_exceeded',
    'quota_exceeded', 'billing_hard_limit_reached',
})
_RATE_CODES = frozenset({'rate_limit_exceeded', 'too_many_requests', 'slow_down'})
_POLICY_CODES = frozenset({'policy_denied', 'entitlement_required', 'organization_restricted'})


def classify_provider_error(status_code, *, error_code=None, error_type=None, message=''):
    """Classify structured provider failures without guessing quota from generic errors."""
    code = str(error_code or '').strip().lower()
    etype = str(error_type or '').strip().lower()
    if status_code == 401 or code in ('invalid_api_key', 'invalid_token', 'token_expired', 'unauthorized'):
        return ProviderErrorClassification('unauthorized', int(status_code or 401), code or 'unauthorized')
    if code in _QUOTA_CODES or etype in _QUOTA_CODES:
        return ProviderErrorClassification('quota_exceeded', int(status_code or 429), code or etype)
    if code in _RATE_CODES or (status_code == 429 and not code):
        # Plain 429 without explicit quota code is rate limiting, never guessed as quota exhaustion.
        return ProviderErrorClassification('rate_limited', int(status_code or 429), code or 'http_429')
    if status_code == 403 and (code in _POLICY_CODES or etype in _POLICY_CODES):
        return ProviderErrorClassification('policy_denied', 403, code or etype)
    # Unrecognized errors stay generic provider_error; never fabricate quota exhaustion.
    return ProviderErrorClassification('provider_error', int(status_code or 0), code or etype or 'unclassified')


def _pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode('ascii')).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')


def _loopback_only(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost') or not parsed.port:
        raise ValueError('A2 模拟 OIDC 端点仅允许本机回环地址')
    return url


def _http_post_json(url, payload, *, timeout=5.0):
    _loopback_only(url)
    raw = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url, data=raw, method='POST',
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as exc:
        body = {}
        try:
            body = json.loads(exc.read().decode('utf-8') or '{}')
        except Exception:
            pass
        return exc.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SubscriptionError(f'OIDC 传输失败：{type(exc).__name__}', category='transport_error') from exc


class SubscriptionAuthManager:
    """Host-owned OIDC authorization and single-flight token refresh manager.

    SQLite stores only non-secret metadata. Tokens live solely in the injected
    in-memory/keychain `token_vault` mapping keyed by connection_id.
    """

    def __init__(self, directory, *, authorize_url, token_url, revoke_url,
                 client_id='caroline-local-client', token_vault=None, clock=time.time,
                 auth_ttl=300.0, refresh_skew=30.0):
        self.authorize_url = _loopback_only(authorize_url)
        self.token_url = _loopback_only(token_url)
        self.revoke_url = _loopback_only(revoke_url)
        self.client_id = client_id
        self.token_vault = token_vault if token_vault is not None else {}
        self.clock = clock
        self.auth_ttl = float(auth_ttl)
        self.refresh_skew = float(refresh_skew)
        self._locks_guard = threading.Lock()
        self._refresh_locks = {}
        self._pending_verifiers = {}

        root = Path(directory)
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path = root / 'subscriptions.sqlite3'
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS pending_auth(
                    state TEXT PRIMARY KEY,
                    alias TEXT NOT NULL,
                    target_connection_id TEXT,
                    nonce TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','completed','denied','failed'))
                );
                CREATE TABLE IF NOT EXISTS subscriptions(
                    connection_id TEXT PRIMARY KEY,
                    alias TEXT NOT NULL UNIQUE,
                    subject TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    plan TEXT NOT NULL,
                    inference_entitled INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'active','entitlement_missing','paused',
                        'reauth_required','revoked','local_disabled_remote_revoke_failed')),
                    credential_epoch INTEGER NOT NULL,
                    expires_at REAL NOT NULL
                );
            ''')

    @contextmanager
    def _tx(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN IMMEDIATE')
            yield db

    def _lock_for(self, connection_id):
        with self._locks_guard:
            lock = self._refresh_locks.get(connection_id)
            if lock is None:
                lock = threading.Lock()
                self._refresh_locks[connection_id] = lock
            return lock

    @staticmethod
    def _record(row):
        if row is None:
            return None
        return SubscriptionRecord(
            connection_id=row['connection_id'],
            alias=row['alias'],
            subject=row['subject'],
            workspace_id=row['workspace_id'],
            plan=row['plan'],
            inference_entitled=bool(row['inference_entitled']),
            status=row['status'],
            credential_epoch=row['credential_epoch'],
        )

    def get(self, connection_id):
        with self._tx() as db:
            return self._record(db.execute(
                'SELECT * FROM subscriptions WHERE connection_id=?', (connection_id,)).fetchone())

    def begin_authorization(self, alias, *, target_connection_id=None):
        if not isinstance(alias, str) or not alias.strip():
            raise ValueError('连接别名不能为空')
        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(18)
        verifier = secrets.token_urlsafe(32)
        challenge = _pkce_challenge(verifier)
        expires_at = self.clock() + self.auth_ttl
        with self._tx() as db:
            if target_connection_id is not None:
                if not db.execute('SELECT 1 FROM subscriptions WHERE connection_id=?',
                                  (target_connection_id,)).fetchone():
                    raise SubscriptionError('目标订阅连接不存在', category='not_found')
            db.execute('INSERT INTO pending_auth VALUES (?,?,?,?,?,?)',
                       (state, alias.strip(), target_connection_id, nonce, expires_at, 'pending'))
        self._pending_verifiers[state] = verifier
        params = urllib.parse.urlencode({
            'client_id': self.client_id,
            'response_type': 'code',
            'state': state,
            'nonce': nonce,
            'code_challenge': challenge,
            'code_challenge_method': 'S256',
        })
        return AuthRequest(state, nonce, challenge, f'{self.authorize_url}?{params}', expires_at)

    def complete_authorization(self, state, *, code=None, error=None, error_description=''):
        verifier = self._pending_verifiers.pop(state, None)
        failure = None
        with self._tx() as db:
            pending = db.execute('SELECT * FROM pending_auth WHERE state=?', (state,)).fetchone()
            if not pending or pending['status'] != 'pending':
                failure = ('授权状态无效或已使用', 'invalid_state')
            elif self.clock() >= pending['expires_at']:
                db.execute("UPDATE pending_auth SET status='failed' WHERE state=?", (state,))
                failure = ('授权请求已过期', 'state_expired')
            elif error:
                final_status = 'denied' if error == 'access_denied' else 'failed'
                db.execute('UPDATE pending_auth SET status=? WHERE state=?', (final_status, state))
                failure = (
                    error_description or f'授权失败：{error}',
                    'authorization_denied' if error == 'access_denied' else 'callback_error',
                )
            elif not code or not verifier:
                db.execute("UPDATE pending_auth SET status='failed' WHERE state=?", (state,))
                failure = ('缺少授权码或本地校验器', 'callback_error')
            else:
                db.execute("UPDATE pending_auth SET status='completed' WHERE state=?", (state,))
                alias = pending['alias']
                target_cid = pending['target_connection_id']
                expected_nonce = pending['nonce']
        if failure is not None:
            raise AuthorizationDeniedError(failure[0], category=failure[1])

        status, body = _http_post_json(self.token_url, {
            'grant_type': 'authorization_code',
            'client_id': self.client_id,
            'code': code,
            'code_verifier': verifier,
            'expected_nonce': expected_nonce,
        })
        if status != 200 or not isinstance(body, dict) or not body.get('access_token'):
            err = body.get('error') if isinstance(body, dict) else 'token_exchange_failed'
            raise AuthorizationDeniedError(f'令牌换取失败：{err}', category='token_exchange_failed')

        claims = body.get('id_claims') or {}
        if claims.get('nonce') != expected_nonce:
            raise AuthorizationDeniedError('身份 nonce 校验失败', category='nonce_mismatch')
        subject = str(claims.get('sub') or '').strip()
        workspace_id = str(claims.get('workspace_id') or '').strip()
        plan = str(claims.get('plan') or 'unknown').strip()
        entitled = bool(claims.get('inference_entitled'))
        if not subject or not workspace_id:
            raise AuthorizationDeniedError('身份声明缺少账号或工作区标识', category='invalid_claims')

        expires_in = float(body.get('expires_in', 3600))
        expires_at = self.clock() + max(0.0, expires_in)
        refresh_token = str(body.get('refresh_token') or '')
        access_token = str(body['access_token'])
        rec_status = 'active' if entitled else 'entitlement_missing'

        with self._tx() as db:
            if target_cid is not None:
                existing = db.execute('SELECT * FROM subscriptions WHERE connection_id=?',
                                      (target_cid,)).fetchone()
                if not existing:
                    raise SubscriptionError('目标订阅连接不存在', category='not_found')
                if existing['subject'] != subject or existing['workspace_id'] != workspace_id:
                    raise WorkspaceMismatchError()
                new_epoch = existing['credential_epoch'] + 1
                db.execute('''UPDATE subscriptions
                              SET plan=?, inference_entitled=?, status=?, credential_epoch=?, expires_at=?
                              WHERE connection_id=?''',
                           (plan, int(entitled), rec_status, new_epoch, expires_at, target_cid))
                cid = target_cid
            else:
                cid = uuid.uuid4().hex
                db.execute('''INSERT INTO subscriptions VALUES (?,?,?,?,?,?,?,?,?)''',
                           (cid, alias, subject, workspace_id, plan, int(entitled),
                            rec_status, 1, expires_at))
            record = self._record(db.execute(
                'SELECT * FROM subscriptions WHERE connection_id=?', (cid,)).fetchone())

        if entitled:
            self.token_vault[cid] = {
                'access_token': access_token,
                'refresh_token': refresh_token,
                'credential_epoch': record.credential_epoch,
            }
        else:
            # Identity-only login never stores usable inference tokens.
            self.token_vault.pop(cid, None)
        return record

    def acquire_access(self, connection_id, *, phase='preflight',
                       safe_to_continue=True, result_unknown=False):
        """Return a valid AccessGrant, refreshing at most once concurrently (single-flight)."""
        now = self.clock()
        with self._tx() as db:
            row = db.execute('SELECT * FROM subscriptions WHERE connection_id=?',
                             (connection_id,)).fetchone()
        if not row:
            raise SubscriptionError('订阅连接不存在', category='not_found')
        if row['status'] == 'entitlement_missing' or not row['inference_entitled']:
            raise EntitlementMissingError()
        if row['status'] != 'active':
            raise SubscriptionError(f'订阅连接当前状态不可用：{row["status"]}', category=row['status'])

        vault_entry = self.token_vault.get(connection_id)
        if not vault_entry or not vault_entry.get('access_token'):
            raise SubscriptionError('缺少本机订阅凭证，请重新登录', category='reauth_required')

        if now + self.refresh_skew < row['expires_at']:
            return AccessGrant(connection_id, row['credential_epoch'],
                               vault_entry['access_token'], row['expires_at'])

        # Token expired or within refresh skew: enforce V8 turn/tool boundaries.
        if result_unknown:
            raise RefreshPausedError('上一请求结果未知，已暂停刷新并等待核实；不重发不换计费',
                                     category='outcome_unknown')
        if phase == 'post_tool_confirm' and not safe_to_continue:
            raise RefreshPausedError('工具确认后无法安全续接，已暂停并等待核实；不重复执行工具',
                                     category='unsafe_tool_resume')

        # Single-flight refresh per connection_id.
        with self._lock_for(connection_id):
            now = self.clock()
            with self._tx() as db:
                row = db.execute('SELECT * FROM subscriptions WHERE connection_id=?',
                                 (connection_id,)).fetchone()
            if not row or row['status'] != 'active' or not row['inference_entitled']:
                raise SubscriptionError('订阅连接已不可用', category=(row['status'] if row else 'not_found'))
            vault_entry = self.token_vault.get(connection_id)
            if not vault_entry or not vault_entry.get('access_token'):
                raise SubscriptionError('缺少本机订阅凭证，请重新登录', category='reauth_required')
            if now + self.refresh_skew < row['expires_at']:
                # Another concurrent caller already completed the refresh.
                return AccessGrant(connection_id, row['credential_epoch'],
                                   vault_entry['access_token'], row['expires_at'])

            refresh_token = vault_entry.get('refresh_token')
            if not refresh_token:
                self._mark_status(connection_id, 'reauth_required')
                self.token_vault.pop(connection_id, None)
                raise SubscriptionError('缺少刷新令牌，请重新授权', category='reauth_required')

            status, body = _http_post_json(self.token_url, {
                'grant_type': 'refresh_token',
                'client_id': self.client_id,
                'refresh_token': refresh_token,
            })
            if status != 200 or not isinstance(body, dict) or not body.get('access_token'):
                err = str(body.get('error') or '') if isinstance(body, dict) else ''
                if status in (400, 401) or err in ('invalid_grant', 'revoked'):
                    self._mark_status(connection_id, 'reauth_required')
                    self.token_vault.pop(connection_id, None)
                    raise SubscriptionError('订阅刷新被拒绝，请重新登录（不会切换 API 计费）',
                                            category='reauth_required')
                raise SubscriptionError(f'订阅刷新失败（HTTP {status}）', category='refresh_failed')

            claims = body.get('id_claims') or {}
            if claims:
                if (claims.get('sub') and claims['sub'] != row['subject']) or (
                        claims.get('workspace_id') and claims['workspace_id'] != row['workspace_id']):
                    self._mark_status(connection_id, 'reauth_required')
                    self.token_vault.pop(connection_id, None)
                    raise WorkspaceMismatchError()
                if 'inference_entitled' in claims and not claims['inference_entitled']:
                    self._mark_status(connection_id, 'entitlement_missing', entitled=False)
                    self.token_vault.pop(connection_id, None)
                    raise EntitlementMissingError()

            new_expires_at = self.clock() + max(0.0, float(body.get('expires_in', 3600)))
            new_epoch = row['credential_epoch'] + 1
            new_access = str(body['access_token'])
            new_refresh = str(body.get('refresh_token') or refresh_token)
            with self._tx() as db:
                db.execute('''UPDATE subscriptions SET credential_epoch=?, expires_at=?
                              WHERE connection_id=? AND status='active' ''',
                           (new_epoch, new_expires_at, connection_id))
            self.token_vault[connection_id] = {
                'access_token': new_access,
                'refresh_token': new_refresh,
                'credential_epoch': new_epoch,
            }
            return AccessGrant(connection_id, new_epoch, new_access, new_expires_at)

    def _mark_status(self, connection_id, status, *, entitled=None):
        with self._tx() as db:
            if entitled is None:
                db.execute('UPDATE subscriptions SET status=? WHERE connection_id=?',
                           (status, connection_id))
            else:
                db.execute('UPDATE subscriptions SET status=?, inference_entitled=? WHERE connection_id=?',
                           (status, int(entitled), connection_id))

    def disable_local(self, connection_id):
        """Disable locally without claiming remote revocation."""
        with self._lock_for(connection_id):
            with self._tx() as db:
                changed = db.execute("UPDATE subscriptions SET status='paused' WHERE connection_id=?",
                                     (connection_id,))
                if not changed.rowcount:
                    raise SubscriptionError('订阅连接不存在', category='not_found')
            self.token_vault.pop(connection_id, None)
        return self.get(connection_id)

    def revoke(self, connection_id):
        """Always disable locally first; report partial failure honestly if remote revoke fails."""
        with self._lock_for(connection_id):
            vault_entry = self.token_vault.pop(connection_id, None)
            with self._tx() as db:
                row = db.execute('SELECT * FROM subscriptions WHERE connection_id=?',
                                 (connection_id,)).fetchone()
                if not row:
                    raise SubscriptionError('订阅连接不存在', category='not_found')
                db.execute("UPDATE subscriptions SET status='local_disabled_remote_revoke_failed' "
                           "WHERE connection_id=?", (connection_id,))
            token = (vault_entry or {}).get('refresh_token') or (vault_entry or {}).get('access_token') or ''
            try:
                status, _ = _http_post_json(self.revoke_url, {
                    'client_id': self.client_id,
                    'token': token,
                })
            except SubscriptionError as exc:
                raise RevocationPartialError() from exc
            if status != 200:
                raise RevocationPartialError()
            self._mark_status(connection_id, 'revoked')
        return self.get(connection_id)
