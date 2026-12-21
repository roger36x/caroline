"""Stage A2, V8 & V11: Isolated mock OIDC subscription lifecycle tests."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
import time

import pytest

from model_subscription import (
    AuthorizationDeniedError,
    EntitlementMissingError,
    RefreshPausedError,
    RevocationPartialError,
    SubscriptionAuthManager,
    SubscriptionError,
    WorkspaceMismatchError,
    classify_provider_error,
)


class _FakeClock:
    def __init__(self, start=1_700_000_000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


@contextmanager
def _mock_oidc():
    state = {
        'codes': {},
        'refresh_tokens': {},
        'refresh_calls': 0,
        'revoke_calls': 0,
        'revoke_status': 200,
        'refresh_delay': 0.0,
        'refresh_override': None,
        'lock': threading.Lock(),
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _json(self, status, obj):
            raw = json.dumps(obj).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
            if self.path == '/token':
                grant = body.get('grant_type')
                if grant == 'authorization_code':
                    code = body.get('code')
                    with state['lock']:
                        entry = state['codes'].pop(code, None)
                    if not entry:
                        self._json(400, {'error': 'invalid_grant'})
                        return
                    access = 'at_' + secrets.token_hex(12)
                    refresh = 'rt_' + secrets.token_hex(12)
                    claims = {
                        'sub': entry['sub'],
                        'workspace_id': entry['workspace_id'],
                        'plan': entry['plan'],
                        'inference_entitled': entry['entitled'],
                        'nonce': entry.get('nonce', body.get('expected_nonce')),
                    }
                    with state['lock']:
                        state['refresh_tokens'][refresh] = entry
                    self._json(200, {
                        'access_token': access,
                        'refresh_token': refresh,
                        'expires_in': entry.get('expires_in', 600),
                        'id_claims': claims,
                    })
                    return
                if grant == 'refresh_token':
                    delay = state['refresh_delay']
                    if delay:
                        time.sleep(delay)
                    rt = body.get('refresh_token')
                    with state['lock']:
                        state['refresh_calls'] += 1
                        override = state['refresh_override']
                        entry = state['refresh_tokens'].pop(rt, None)
                    if override is not None:
                        self._json(override[0], override[1])
                        return
                    if not entry:
                        self._json(401, {'error': 'invalid_grant'})
                        return
                    access = 'at_' + secrets.token_hex(12)
                    new_rt = 'rt_' + secrets.token_hex(12)
                    with state['lock']:
                        state['refresh_tokens'][new_rt] = entry
                    self._json(200, {
                        'access_token': access,
                        'refresh_token': new_rt,
                        'expires_in': entry.get('expires_in', 600),
                        'id_claims': {
                            'sub': entry['sub'],
                            'workspace_id': entry['workspace_id'],
                            'inference_entitled': entry['entitled'],
                        },
                    })
                    return
                self._json(400, {'error': 'unsupported_grant_type'})
                return
            if self.path == '/revoke':
                with state['lock']:
                    state['revoke_calls'] += 1
                    st = state['revoke_status']
                self._json(st, {'revoked': st == 200})
                return
            self._json(404, {'error': 'not_found'})

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            yield base, state
        finally:
            server.shutdown()
            t.join(3)


def _issue_code(oidc_state, *, sub='user_1', workspace_id='ws_1', plan='plus',
                entitled=True, expires_in=600, nonce=None):
    code = 'code_' + secrets.token_hex(8)
    entry = {'sub': sub, 'workspace_id': workspace_id, 'plan': plan,
             'entitled': entitled, 'expires_in': expires_in}
    if nonce is not None:
        entry['nonce'] = nonce
    with oidc_state['lock']:
        oidc_state['codes'][code] = entry
    return code


def test_denied_expired_replayed_and_bad_nonce_callbacks_create_nothing(tmp_path):
    clock = _FakeClock()
    vault = {}
    with _mock_oidc() as (base, oidc):
        mgr = SubscriptionAuthManager(
            tmp_path, authorize_url=base + '/authorize', token_url=base + '/token',
            revoke_url=base + '/revoke', token_vault=vault, clock=clock,
        )
        # User denies consent.
        req1 = mgr.begin_authorization('personal')
        with pytest.raises(AuthorizationDeniedError) as exc1:
            mgr.complete_authorization(req1.state, error='access_denied')
        assert exc1.value.category == 'authorization_denied'
        assert not vault

        # Replaying a consumed state fails.
        with pytest.raises(AuthorizationDeniedError) as exc2:
            mgr.complete_authorization(req1.state, code=_issue_code(oidc))
        assert exc2.value.category == 'invalid_state'

        # Expired state fails.
        req2 = mgr.begin_authorization('expired-case')
        clock.advance(400)
        with pytest.raises(AuthorizationDeniedError) as exc3:
            mgr.complete_authorization(req2.state, code=_issue_code(oidc))
        assert exc3.value.category == 'state_expired'

        # Nonce mismatch fails.
        req3 = mgr.begin_authorization('bad-nonce')
        with pytest.raises(AuthorizationDeniedError) as exc4:
            mgr.complete_authorization(req3.state, code=_issue_code(oidc, nonce='wrong-nonce'))
        assert exc4.value.category == 'nonce_mismatch'
        assert not vault


def test_identity_without_inference_entitlement_never_dispatches(tmp_path):
    clock = _FakeClock()
    vault = {}
    with _mock_oidc() as (base, oidc):
        mgr = SubscriptionAuthManager(
            tmp_path, authorize_url=base + '/authorize', token_url=base + '/token',
            revoke_url=base + '/revoke', token_vault=vault, clock=clock,
        )
        req = mgr.begin_authorization('no-plan')
        rec = mgr.complete_authorization(req.state, code=_issue_code(oidc, plan='free', entitled=False))
        assert rec.status == 'entitlement_missing'
        assert rec.inference_entitled is False
        assert rec.connection_id not in vault
        with pytest.raises(EntitlementMissingError) as exc:
            mgr.acquire_access(rec.connection_id)
        assert exc.value.allow_billing_fallback is False
        assert exc.value.allow_retry is False


def test_workspace_change_on_reauth_never_overwrites_existing_connection(tmp_path):
    clock = _FakeClock()
    vault = {}
    with _mock_oidc() as (base, oidc):
        mgr = SubscriptionAuthManager(
            tmp_path, authorize_url=base + '/authorize', token_url=base + '/token',
            revoke_url=base + '/revoke', token_vault=vault, clock=clock,
        )
        req = mgr.begin_authorization('team-a')
        rec = mgr.complete_authorization(req.state, code=_issue_code(oidc, sub='u1', workspace_id='ws_A'))
        original_token = vault[rec.connection_id]['access_token']

        reauth = mgr.begin_authorization('team-a', target_connection_id=rec.connection_id)
        with pytest.raises(WorkspaceMismatchError):
            mgr.complete_authorization(reauth.state, code=_issue_code(oidc, sub='u1', workspace_id='ws_B'))

        after = mgr.get(rec.connection_id)
        assert after.workspace_id == 'ws_A'
        assert after.credential_epoch == 1
        assert vault[rec.connection_id]['access_token'] == original_token


def test_single_flight_concurrent_refresh_and_no_tokens_in_sqlite(tmp_path):
    clock = _FakeClock()
    vault = {}
    with _mock_oidc() as (base, oidc):
        oidc['refresh_delay'] = 0.05
        mgr = SubscriptionAuthManager(
            tmp_path, authorize_url=base + '/authorize', token_url=base + '/token',
            revoke_url=base + '/revoke', token_vault=vault, clock=clock,
        )
        req = mgr.begin_authorization('concurrent-sub')
        rec = mgr.complete_authorization(req.state, code=_issue_code(oidc, expires_in=120))
        old_token = vault[rec.connection_id]['access_token']
        old_refresh = vault[rec.connection_id]['refresh_token']

        # Advance mock clock past expiry and fire 8 concurrent acquisitions (V8).
        clock.advance(130)
        results = []
        errors = []
        barrier = threading.Barrier(8)

        def worker():
            try:
                barrier.wait()
                results.append(mgr.acquire_access(rec.connection_id))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)

        assert not errors
        assert len(results) == 8
        assert oidc['refresh_calls'] == 1
        assert all(r.credential_epoch == 2 for r in results)
        assert len({r.access_token for r in results}) == 1
        assert results[0].access_token != old_token

        # Verify SQLite never contains raw access or refresh tokens.
        db_bytes = (tmp_path / 'subscriptions.sqlite3').read_bytes()
        for secret_val in (old_token, old_refresh, results[0].access_token,
                           vault[rec.connection_id]['refresh_token']):
            assert secret_val.encode('ascii') not in db_bytes


def test_v8_tool_and_unknown_outcome_boundaries_pause_refresh(tmp_path):
    clock = _FakeClock()
    vault = {}
    with _mock_oidc() as (base, oidc):
        mgr = SubscriptionAuthManager(
            tmp_path, authorize_url=base + '/authorize', token_url=base + '/token',
            revoke_url=base + '/revoke', token_vault=vault, clock=clock,
        )
        req = mgr.begin_authorization('tool-boundary')
        rec = mgr.complete_authorization(req.state, code=_issue_code(oidc, expires_in=60))
        clock.advance(70)

        with pytest.raises(RefreshPausedError) as exc_unknown:
            mgr.acquire_access(rec.connection_id, result_unknown=True)
        assert exc_unknown.value.category == 'outcome_unknown'
        assert oidc['refresh_calls'] == 0

        with pytest.raises(RefreshPausedError) as exc_tool:
            mgr.acquire_access(rec.connection_id, phase='post_tool_confirm', safe_to_continue=False)
        assert exc_tool.value.category == 'unsafe_tool_resume'
        assert oidc['refresh_calls'] == 0

        # When safe to resume after tool confirmation, refresh proceeds once.
        grant = mgr.acquire_access(rec.connection_id, phase='post_tool_confirm', safe_to_continue=True)
        assert grant.credential_epoch == 2
        assert oidc['refresh_calls'] == 1


def test_local_disable_and_remote_revoke_are_distinct_and_honest(tmp_path):
    clock = _FakeClock()
    vault = {}
    with _mock_oidc() as (base, oidc):
        mgr = SubscriptionAuthManager(
            tmp_path, authorize_url=base + '/authorize', token_url=base + '/token',
            revoke_url=base + '/revoke', token_vault=vault, clock=clock,
        )
        # 1. Local disable clears local dispatch without calling remote revoke.
        r1 = mgr.begin_authorization('local-only-pause')
        rec1 = mgr.complete_authorization(r1.state, code=_issue_code(oidc))
        paused = mgr.disable_local(rec1.connection_id)
        assert paused.status == 'paused'
        assert rec1.connection_id not in vault
        assert oidc['revoke_calls'] == 0
        with pytest.raises(SubscriptionError):
            mgr.acquire_access(rec1.connection_id)

        # 2. Remote revoke failure disables locally and honestly reports unconfirmed remote revoke.
        oidc['revoke_status'] = 503
        r2 = mgr.begin_authorization('partial-revoke')
        rec2 = mgr.complete_authorization(r2.state, code=_issue_code(oidc))
        with pytest.raises(RevocationPartialError):
            mgr.revoke(rec2.connection_id)
        assert rec2.connection_id not in vault
        assert mgr.get(rec2.connection_id).status == 'local_disabled_remote_revoke_failed'

        # 3. Remote revoke 200 marks fully revoked.
        oidc['revoke_status'] = 200
        r3 = mgr.begin_authorization('full-revoke')
        rec3 = mgr.complete_authorization(r3.state, code=_issue_code(oidc))
        revoked = mgr.revoke(rec3.connection_id)
        assert revoked.status == 'revoked'
        assert rec3.connection_id not in vault


def test_v11_error_classification_never_guesses_quota_or_switches_billing():
    c401 = classify_provider_error(401, error_code='invalid_token')
    assert (c401.category, c401.allow_retry, c401.allow_billing_fallback) == ('unauthorized', False, False)

    c_quota = classify_provider_error(429, error_code='usage_limit_reached')
    assert (c_quota.category, c_quota.allow_billing_fallback) == ('quota_exceeded', False)

    c_rate = classify_provider_error(429)
    assert c_rate.category == 'rate_limited'

    c_unknown = classify_provider_error(500, error_code='internal_failure', message='stream interrupted')
    assert (c_unknown.category, c_unknown.allow_retry, c_unknown.allow_billing_fallback) == (
        'provider_error', False, False)


def test_refresh_rejected_invalid_grant_requires_reauth_without_api_fallback(tmp_path):
    clock = _FakeClock()
    vault = {}
    with _mock_oidc() as (base, oidc):
        mgr = SubscriptionAuthManager(
            tmp_path, authorize_url=base + '/authorize', token_url=base + '/token',
            revoke_url=base + '/revoke', token_vault=vault, clock=clock,
        )
        req = mgr.begin_authorization('revoked-refresh')
        rec = mgr.complete_authorization(req.state, code=_issue_code(oidc, expires_in=60))
        clock.advance(70)
        oidc['refresh_override'] = (401, {'error': 'invalid_grant'})
        with pytest.raises(SubscriptionError) as exc:
            mgr.acquire_access(rec.connection_id)
        assert exc.value.category == 'reauth_required'
        assert exc.value.allow_billing_fallback is False
        assert rec.connection_id not in vault
        assert mgr.get(rec.connection_id).status == 'reauth_required'
