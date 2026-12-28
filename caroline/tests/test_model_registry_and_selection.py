"""Unified model service registry, sanitized catalog and B1/B2 session selection tests."""
import json
import secrets as fixture_random
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from model_registry import (
    ConflictError,
    ForbiddenError,
    IncompatibleError,
    MemorySecretStore,
    ModelServiceRegistry,
    RegistryError,
    validate_endpoint_url,
)


def test_templates_shared_engines_and_no_secret_in_sqlite(tmp_path):
    secrets = MemorySecretStore()
    reg = ModelServiceRegistry(tmp_path, secret_store=secrets)

    # One OpenAI API connection shared across Codex, Pi and Freehand.
    raw_secret = fixture_random.token_hex(24)
    created = reg.create_connection(
        alias='openai-team',
        service_id='openai',
        engines=['codex', 'pi', 'freehand'],
        protocol='responses',
        models=['gpt-6.3-astra', 'gpt-6.2-sol'],
        secret=raw_secret,
        operation_id='op-create-1',
    )
    assert created['revision'] == 1
    assert created['route_epoch'] == 1
    assert created['credential_epoch'] == 1
    assert len(created['routes']) == 6  # 3 engines x 2 models

    # Idempotent replay returns identical result; parameter change is rejected.
    replayed = reg.create_connection(
        alias='openai-team',
        service_id='openai',
        engines=['codex', 'pi', 'freehand'],
        protocol='responses',
        models=['gpt-6.3-astra', 'gpt-6.2-sol'],
        secret=raw_secret,
        operation_id='op-create-1',
    )
    assert replayed == created
    with pytest.raises(ConflictError):
        reg.create_connection(
            alias='openai-other',
            service_id='openai',
            engines=['codex'],
            protocol='responses',
            models=['gpt-6.3-astra'],
            operation_id='op-create-1',
        )

    # Raw secret never enters SQLite or public catalog.
    db_bytes = (tmp_path / 'model-services' / 'registry.sqlite3').read_bytes()
    assert raw_secret.encode('ascii') not in db_bytes
    catalog = reg.public_catalog()
    serialized = json.dumps(catalog, ensure_ascii=False)
    assert raw_secret not in serialized
    assert 'api.openai.com' not in serialized
    assert 'secret_ref' not in serialized
    assert len(reg.public_catalog(engine='codex')) == 2
    assert len(reg.public_catalog(engine='pi')) == 2

    # Claude Code can share Anthropic Messages, but not Codex protocols.
    with pytest.raises(IncompatibleError):
        reg.create_connection(service_id='custom', engines=['claude'], protocol='responses',
                              models=['fixture'], base_url='https://gateway.example')
    with pytest.raises(IncompatibleError):
        reg.create_connection(
            alias='ant-codex', service_id='anthropic', engines=['codex'],
            protocol='anthropic_messages', models=['claude-opus-4'],
        )
    ant = reg.create_connection(
        alias='ant-pi', service_id='anthropic', engines=['claude', 'pi', 'freehand'],
        protocol='anthropic_messages', models=['claude-sonnet-4'],
    )
    assert {r['engine'] for r in ant['routes']} == {'claude', 'pi', 'freehand'}


def test_url_boundaries_and_endpoint_change_pauses_routes(tmp_path):
    with pytest.raises(RegistryError):
        validate_endpoint_url('http://api.openai.com/v1', service_id='openai')
    with pytest.raises(RegistryError):
        validate_endpoint_url('https://user:pass@api.openai.com/v1', service_id='openai')
    with pytest.raises(RegistryError):
        validate_endpoint_url('https://evil.example/v1', service_id='openai')
    with pytest.raises(RegistryError):
        validate_endpoint_url('https://192.168.1.10/v1', service_id='custom')
    assert validate_endpoint_url(
        'https://192.168.1.10:8443/v1/', service_id='custom', allow_private_network=True
    ) == 'https://192.168.1.10:8443/v1'

    secrets = MemorySecretStore()
    reg = ModelServiceRegistry(tmp_path, secret_store=secrets)
    c = reg.create_connection(
        alias='gw', service_id='custom', engines=['codex', 'pi'],
        protocol='responses', models=['m1'], base_url='https://gw-one.example/v1',
        secret='k1',
    )
    cid = c['connection_id']
    # Updating endpoint pauses connection and bumps route_epoch without probing.
    upd = reg.update_endpoint_url(cid, 'responses', 'https://gw-two.example/v1', expected_revision=1)
    assert upd['status'] == 'paused'
    assert upd['route_epoch'] == 2
    assert reg.public_catalog() == []


def test_version_clocks_two_phase_secret_rotation_and_tombstone(tmp_path):
    secrets = MemorySecretStore()
    reg = ModelServiceRegistry(tmp_path, secret_store=secrets)
    c = reg.create_connection(
        alias='ds-main', service_id='deepseek', engines=['codex', 'pi'],
        protocol='responses', models=['deepseek-v4'], secret='sec-v1',
    )
    cid = c['connection_id']
    assert len(secrets._items) == 1

    # Rename increments revision only; route_epoch stays 1.
    ren = reg.rename_connection(cid, 'ds-renamed', expected_revision=1)
    assert ren['revision'] == 2 and ren['route_epoch'] == 1

    # Same-identity renewal bumps credential_epoch only; old orphan secret is removed.
    rot1 = reg.rotate_secret(cid, 'sec-v2', expected_revision=2, same_identity_renewal=True)
    assert rot1['revision'] == 3 and rot1['route_epoch'] == 1 and rot1['credential_epoch'] == 2
    assert list(secrets._items.values()) == ['sec-v2']

    # Key replacement bumps route_epoch too.
    rot2 = reg.rotate_secret(cid, 'sec-v3', expected_revision=3, same_identity_renewal=False)
    assert rot2['revision'] == 4 and rot2['route_epoch'] == 2 and rot2['credential_epoch'] == 3
    assert list(secrets._items.values()) == ['sec-v3']

    # Remove clears secrets, keeps tombstone, forbids resurrection.
    rem = reg.set_status(cid, 'removed', expected_revision=4)
    assert rem['status'] == 'removed'
    assert not secrets._items
    tomb = reg.tombstone_info(cid)
    assert tomb == {'connection_id': cid, 'alias': 'ds-renamed', 'service_id': 'deepseek',
                    'billing': 'api', 'status': 'removed'}
    with pytest.raises(ConflictError):
        reg.set_status(cid, 'active', expected_revision=5)


def test_remote_catalog_default_hidden_and_read_only_http_endpoint(tmp_path, monkeypatch):
    import deskcfg
    from system import api as sys_api

    monkeypatch.setattr(deskcfg, 'DATA_HOME', str(tmp_path))
    reg = ModelServiceRegistry(tmp_path)
    reg.create_connection(
        alias='local-only', service_id='openai', engines=['codex'],
        protocol='responses', models=['gpt-6.3-astra'], remote_allowed=False,
    )
    reg.create_connection(
        alias='remote-ok', service_id='deepseek', engines=['pi'],
        protocol='chat_completions', models=['deepseek-v4'], remote_allowed=True,
    )

    def invoke(method, *, local, query=None):
        sent = {}
        handler = SimpleNamespace(
            _lan_local_request=lambda: local,
            _send_json=lambda obj, status=200: sent.update(status=status, body=obj),
        )
        sys_api.handle(handler, '/workbench/model-services/catalog', query or {}, method)
        return sent['status'], sent['body']

    # Non-GET writes are rejected (405).
    st, _ = invoke('POST', local=True)
    assert st == 405

    # Local sees both; remote sees only explicitly remote_allowed connection (V10).
    st_loc, body_loc = invoke('GET', local=True)
    assert st_loc == 200 and len(body_loc['routes']) == 2
    assert body_loc['providers']['openai']['connections'] == 1
    assert body_loc['providers']['deepseek']['engines'] == ['pi']

    st_rem, body_rem = invoke('GET', local=False)
    assert st_rem == 200 and body_rem['remote'] is True
    assert [r['alias'] for r in body_rem['routes']] == ['remote-ok']
    assert body_rem['providers']['openai']['connections'] == 0
    assert body_rem['providers']['deepseek']['connections'] == 1

    conn = reg.list_connections(service_id='deepseek')[0]
    reg.set_status(conn['connection_id'], 'paused', expected_revision=conn['revision'])
    paused = invoke('GET', local=True)[1]['providers']['deepseek']
    assert paused['paused'] == 1 and paused['connections'] == 0 and not paused['engines']
    assert 'paused' not in invoke('GET', local=False)[1]['providers']['deepseek']



def test_b1_b2_session_selection_cancels_prewarm_and_gates_history_consent(tmp_path):
    from engine_adapters.shepherd import ShepherdAdapter

    reg = ModelServiceRegistry(tmp_path)
    c_a = reg.create_connection(
        alias='acct-A', service_id='openai', engines=['codex', 'pi'],
        protocol='responses', models=['gpt-6.3-astra'], remote_allowed=False,
    )
    c_b = reg.create_connection(
        alias='acct-B', service_id='openrouter', engines=['codex'],
        protocol='responses', models=['gpt-6.3-astra'], remote_allowed=True,
    )
    route_a_codex = next(r for r in c_a['routes'] if r['engine'] == 'codex')
    route_a_pi = next(r for r in c_a['routes'] if r['engine'] == 'pi')
    route_b_codex = c_b['routes'][0]

    bus = Mock()
    adapter = ShepherdAdapter(str(tmp_path), str(tmp_path), bus)
    row = adapter.create_session(opts={'active_engine': 'codex'})
    sid = row['id']

    # Track that _cancel_engine_prepare is called on every selection attempt.
    cancel_spy = Mock(wraps=adapter._cancel_engine_prepare)
    adapter._cancel_engine_prepare = cancel_spy

    # 1. Empty session commits managed route cleanly, without touching engine_opts.
    st, res = adapter.update_model_selection(sid, {
        'operation_id': 'op-1',
        'expected_revision': 0,
        'engine': 'codex',
        'model_source': 'managed',
        'route_id': route_a_codex['route_id'],
        'route_epoch': 1,
    }, registry=reg, remote=False)
    assert st == 200 and res['state'] == 'committed' and res['selection_revision'] == 1
    assert cancel_spy.call_count == 1
    from model_services import has_route_fields
    saved_opts = adapter.saved_engine_options(sid, 'codex')
    assert not has_route_fields(saved_opts) and 'model' not in saved_opts and 'provider' not in saved_opts
    assert adapter.model_selection_state(sid)['model_selections']['codex']['alias'] == 'acct-A'
    assert not adapter.can_fork_session(sid)
    assert not adapter._recap_context_ready(sid, {})
    assert not adapter.compact_available(sid)
    with pytest.raises(Exception, match='原生账号'):
        adapter.peer_prompt_async(sid, 'question')

    # 2. Idempotent replay succeeds; mismatching op_id or stale revision returns 409.
    st_rep, res_rep = adapter.update_model_selection(sid, {
        'operation_id': 'op-1',
        'expected_revision': 0,
        'engine': 'codex',
        'model_source': 'managed',
        'route_id': route_a_codex['route_id'],
        'route_epoch': 1,
    }, registry=reg, remote=False)
    assert st_rep == 200 and res_rep == res
    with pytest.raises(ConflictError):
        adapter.update_model_selection(sid, {
            'operation_id': 'op-1',
            'expected_revision': 0,
            'engine': 'codex',
            'model_source': 'managed',
            'route_id': route_b_codex['route_id'],
            'route_epoch': 1,
        }, registry=reg, remote=False)
    with pytest.raises(ConflictError):
        adapter.update_model_selection(sid, {
            'operation_id': 'op-stale',
            'expected_revision': 0,
            'engine': 'codex',
            'model_source': 'managed',
            'route_id': route_b_codex['route_id'],
            'route_epoch': 1,
        }, registry=reg, remote=False)

    # 3. Engine mismatch returns 422; remote accessing non-remote route returns 403.
    with pytest.raises(IncompatibleError):
        adapter.update_model_selection(sid, {
            'operation_id': 'op-wrong-eng',
            'expected_revision': 1,
            'engine': 'codex',
            'model_source': 'managed',
            'route_id': route_a_pi['route_id'],
            'route_epoch': 1,
        }, registry=reg, remote=False)
    with pytest.raises(ForbiddenError):
        adapter.update_model_selection(sid, {
            'operation_id': 'op-remote-blocked',
            'expected_revision': 1,
            'engine': 'codex',
            'model_source': 'managed',
            'route_id': route_a_codex['route_id'],
            'route_epoch': 1,
        }, registry=reg, remote=True)

    # 4. Legacy switch_engine cannot bypass managed selection (B2).
    with pytest.raises(Exception):
        adapter.switch_engine(sid, 'pi')

    # 5. Non-empty conversation crossing to another account requires consent (409 local / 403 remote).
    orig_state = adapter.service.coordinator.state
    adapter.service.coordinator.state = lambda _sid: {
        **(orig_state(_sid) or {}),
        'turns': [{'turn_hash': 'h1'}, {'turn_hash': 'h2'}],
    }
    st_wait, res_wait = adapter.update_model_selection(sid, {
        'operation_id': 'op-cross-local',
        'expected_revision': 1,
        'engine': 'codex',
        'model_source': 'managed',
        'route_id': route_b_codex['route_id'],
        'route_epoch': 1,
    }, registry=reg, remote=False)
    assert st_wait == 409
    assert res_wait['state'] == 'awaiting_consent'
    assert res_wait['through_seq'] == 2
    assert res_wait['target']['alias'] == 'acct-B'
    # Selection did not silently change and no prepare timer was scheduled.
    assert adapter.model_selection_state(sid)['selection_revision'] == 1
    assert sid not in adapter._prepare_timers

    with pytest.raises(ForbiddenError):
        adapter.update_model_selection(sid, {
            'operation_id': 'op-cross-remote',
            'expected_revision': 1,
            'engine': 'codex',
            'model_source': 'managed',
            'route_id': route_b_codex['route_id'],
            'route_epoch': 1,
        }, registry=reg, remote=True)

    # 6. Leaving the connection with consent allows the engine switch; the same service on the
    # new engine asks again before it may receive the history.
    def consented(payload):
        status, preview = adapter.update_model_selection(sid, payload, registry=reg, remote=False)
        assert status == 409 and preview['state'] == 'awaiting_consent'
        assert adapter.update_model_selection(sid, dict(payload, confirmation=preview['confirmation']),
                                              registry=reg, remote=False)[0] == 200
    consented({'operation_id': 'op-leave', 'expected_revision': 1, 'engine': 'codex',
               'model_source': 'native'})
    assert adapter.switch_engine(sid, 'pi')['engine'] == 'pi'
    consented({'operation_id': 'op-rejoin', 'expected_revision': 2, 'engine': 'pi',
               'model_source': 'managed', 'route_id': route_a_pi['route_id'], 'route_epoch': 1})
    assert list(adapter.model_selection_state(sid)['model_selections']) == ['pi']


def test_file_secret_store_0600_atomic_and_rejects_symlinks(tmp_path):
    import os, stat
    from model_registry import FileSecretStore

    secret_file = tmp_path / 'private' / 'model-secrets.json'
    store = FileSecretStore(secret_file)
    store.put('sec_1', 'sk-secret-alpha')
    assert store.get('sec_1') == 'sk-secret-alpha'
    assert store.has('sec_1') is True
    assert stat.S_IMODE(os.lstat(secret_file).st_mode) == 0o600
    assert stat.S_IMODE(os.lstat(secret_file.parent).st_mode) == 0o700

    store.delete('sec_1')
    assert store.get('sec_1') is None
    assert store.has('sec_1') is False

    # Symlink target must be rejected.
    target = tmp_path / 'real.json'
    target.write_text('{}', encoding='utf-8')
    link = tmp_path / 'link.json'
    link.symlink_to(target)
    bad = FileSecretStore(link)
    with pytest.raises(RegistryError):
        bad.put('sec_2', 'sk-should-fail')


def test_local_connections_http_crud_verify_and_remote_403(tmp_path, monkeypatch):
    import io, threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import deskcfg
    from system import api as sys_api

    monkeypatch.setattr(deskcfg, 'DATA_HOME', str(tmp_path))
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(tmp_path / 'secrets' / 'model-secrets.json'))
    assert sys_api.owns('/workbench/model-services/connections', 'POST')
    assert sys_api.owns('/workbench/model-services/verify', 'POST')
    assert sys_api.owns('/workbench/model-services/catalog', 'GET')

    expected_key = fixture_random.token_hex(24)

    class ProbeHandler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == '/v1/models' and self.headers.get('Authorization') == 'Bearer ' + expected_key:
                raw = json.dumps({'data': [{'id': 'm-one'}, {'id': 'm-two'}]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                raw = json.dumps({'error': {'code': 'invalid_api_key'}}).encode()
                self.send_response(401)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

    def invoke(path, method, *, local=True, body=None, headers=None, query=''):
        raw = json.dumps(body).encode('utf-8') if body is not None else b''
        hdrs = {'Content-Length': str(len(raw)), **(headers or {})}
        sent = {}
        handler = SimpleNamespace(
            _lan_local_request=lambda: local,
            headers=hdrs,
            rfile=io.BytesIO(raw),
            _send_json=lambda obj, status=200: sent.update(status=status, body=obj),
        )
        sys_api.handle(handler, path, query, method)
        return sent['status'], sent['body']

    with ThreadingHTTPServer(('127.0.0.1', 0), ProbeHandler) as srv:
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base_url = f'http://127.0.0.1:{srv.server_port}/v1'

            # Remote requests are forbidden (403); missing settings header on writes is forbidden (403).
            st_rem, _ = invoke('/workbench/model-services/connections', 'GET', local=False)
            assert st_rem == 403
            st_hdr, _ = invoke('/workbench/model-services/connections', 'POST', local=True, body={})
            assert st_hdr == 403

            local_hdr = {'X-Caroline-Settings': '1'}
            status, initial = invoke('/workbench/model-services/connections', 'GET')
            assert status == 200
            assert initial['templates']['openai']['engines'] == ('codex', 'pi', 'freehand')
            assert initial['templates']['anthropic']['engines'] == ('claude', 'pi', 'freehand')
            for wrong, expected in [({'engines': ['claude']}, 422),
                                    ({'billing': 'subscription'}, 422),
                                    ({'remote_allowed': 'false'}, 400),
                                    ({'engines': 'pi'}, 400)]:
                st, _ = invoke('/workbench/model-services/connections', 'POST', body={
                    'service_id':'openai', 'engines':['pi'], 'alias':'unsupported',
                    'protocol':'responses', 'models':['fixture'], **wrong,
                }, headers=local_hdr)
                assert st == expected

            st_create, created = invoke('/workbench/model-services/connections', 'POST', body={
                'alias': 'gw-main',
                'service_id': 'custom',
                'engines': ['codex', 'pi'],
                'protocol': 'responses',
                'models': ['m-one'],
                'base_url': base_url,
                'secret': expected_key,
                'allow_loopback_http': True,
                'operation_id': 'http-op-1',
            }, headers=local_hdr)
            assert st_create == 201
            cid = created['connection_id']

            # GET never returns raw secret or secret_ref.
            st_list, listed = invoke('/workbench/model-services/connections', 'GET', query='service_id=custom')
            assert st_list == 200
            dumped = json.dumps(listed, ensure_ascii=False)
            assert expected_key not in dumped and 'secret_ref' not in dumped
            assert len(listed['connections']) == 1 and listed['connections'][0]['has_secret'] is True

            # Verify succeeds against loopback probe and marks routes verified.
            st_v, vres = invoke('/workbench/model-services/verify', 'POST',
                                body={'connection_id': cid}, headers=local_hdr)
            assert st_v == 200 and vres['ok'] is True and vres['model_count'] == 2

            # PATCH pauses connection and rotates secret.
            st_p, patched = invoke('/workbench/model-services/connections', 'PATCH', body={
                'connection_id': cid, 'expected_revision': 1,
                'status': 'paused', 'secret': 'sk-rotated-key', 'operation_id': 'http-op-2',
            }, headers=local_hdr)
            assert st_p == 200 and patched['status'] == 'paused' and patched['revision'] == 2

            # Verify now fails with structured unauthorized (401) without leaking key.
            st_v2, vres2 = invoke('/workbench/model-services/verify', 'POST',
                                  body={'connection_id': cid}, headers=local_hdr)
            assert st_v2 == 200 and vres2['ok'] is False and vres2['category'] == 'unauthorized'
            assert 'sk-rotated-key' not in json.dumps(vres2)

            # DELETE removes connection and erases stored secret.
            st_d, deleted = invoke('/workbench/model-services/connections', 'DELETE', body={
                'connection_id': cid, 'expected_revision': 2, 'operation_id': 'http-op-3',
            }, headers=local_hdr)
            assert st_d == 200 and deleted['status'] == 'removed'
            secrets_raw = (tmp_path / 'secrets' / 'model-secrets.json').read_text(encoding='utf-8')
            assert expected_key not in secrets_raw and 'sk-rotated-key' not in secrets_raw
        finally:
            srv.shutdown()
            t.join(3)


def test_file_backed_registry_real_codex_and_pi_end_to_end(tmp_path, monkeypatch):
    """Full pipeline: 0600 FileSecretStore -> ModelServiceRegistry -> real Codex & Pi turns."""
    import secrets as secmod
    import shutil
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import codex_appserver as app
    import credstore
    import pi_extensions
    from model_registry import default_registry
    from model_services import SelectionConflict
    from shepherd import Service
    from shepherd.codex_connector import CodexFamilyConnector
    from shepherd.harness import ExecutionHarness
    from shepherd.pi_connector import PiConnector, pi_sdk_root
    from shepherd.unified_runners import UnifiedRunner

    if not shutil.which('codex') or not shutil.which('node'):
        pytest.skip('requires local codex and node')
    try:
        if not PiConnector.availability(sdk_root=pi_sdk_root()).get('available'):
            pytest.skip('requires local Pi SDK')
    except Exception:
        pytest.skip('requires local Pi SDK')

    secrets_path = tmp_path / 'vault' / 'model-secrets.json'
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(secrets_path))
    home, work = tmp_path / 'user_home', tmp_path / 'work'
    home.mkdir()
    work.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('CFFIXED_USER_HOME', str(home))
    monkeypatch.setenv('CODEX_HOME', str(home))
    monkeypatch.setenv('OPENAI_API_KEY', 'should-never-be-sent')
    for obj, attr in [(credstore, '_secrets_read'), (app, 'catalog'),
                      (CodexFamilyConnector, '_seed_private_config'),
                      (pi_extensions, 'provider_extension_args'),
                      (pi_extensions, 'web_extension_args')]:
        monkeypatch.setattr(obj, attr, Mock(side_effect=AssertionError('native config accessed')))

    shared_key = 'sk-file-shared-' + secmod.token_hex(16)
    seen = []

    class SharedHandler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            auth_ok = self.headers.get('Authorization') == 'Bearer ' + shared_key
            seen.append((auth_ok, body.get('model')))
            if not auth_ok:
                self.send_error(401)
                return
            msg = {'type': 'message', 'id': 'msg_' + secmod.token_hex(4), 'role': 'assistant',
                   'status': 'completed',
                   'content': [{'type': 'output_text', 'text': 'shared-ok', 'annotations': []}]}
            resp = {'id': 'resp_' + secmod.token_hex(4), 'object': 'response',
                    'model': body.get('model'), 'status': 'completed', 'output': [msg],
                    'usage': {'input_tokens': 20, 'output_tokens': 3, 'total_tokens': 23}}
            evs = [{'type': 'response.created', 'response': {**resp, 'status': 'in_progress', 'output': []}},
                   {'type': 'response.output_item.added', 'output_index': 0, 'item': msg},
                   {'type': 'response.output_item.done', 'output_index': 0, 'item': msg},
                   {'type': 'response.completed', 'response': resp}]
            raw = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n' for e in evs).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(('127.0.0.1', 0), SharedHandler) as srv:
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            reg = default_registry(tmp_path)
            created = reg.create_connection(
                alias='file-shared',
                service_id='custom',
                engines=['codex', 'pi'],
                protocol='responses',
                models=['unified-demo-model'],
                base_url=f'http://127.0.0.1:{srv.server_port}/v1',
                secret=shared_key,
                allow_loopback_http=True,
            )
            r_cx = next(r for r in created['routes'] if r['engine'] == 'codex')
            r_pi = next(r for r in created['routes'] if r['engine'] == 'pi')

            svc = Service(tmp_path / 'archive', storage='unified')
            svc.create('e2e_cx', 'codex', work)
            svc.create('e2e_pi', 'pi', work)

            for sid, eng, r_info in (('e2e_cx', 'codex', r_cx), ('e2e_pi', 'pi', r_pi)):
                active = svc.active(sid)
                binding = active['binding']
                lease = active['lease']
                dispatch = reg.build_dispatch(sid, binding['binding_id'], eng, {
                    'model_source': 'managed',
                    'route_id': r_info['route_id'],
                    'route_epoch': 1,
                }, allow_tools=False)
                connector = svc.connector(binding)
                runner = UnifiedRunner(connector, managed_dispatch=dispatch, timeout=20)
                result = ExecutionHarness(svc.coordinator, connector, runner).run(
                    sid, lease_id=lease['lease_id'], generation=lease['generation'],
                    attempt_id='att_' + eng, prompt='hello-' + eng,
                    input_public=[{'type': 'message', 'role': 'user',
                                   'content': [{'type': 'input_text', 'text': 'hello-' + eng}]}],
                )
                assert result['terminal_state'] == 'completed'

            assert seen == [(True, 'unified-demo-model'), (True, 'unified-demo-model')]

            # Pausing the shared connection blocks both engines immediately without native fallback.
            reg.set_status(created['connection_id'], 'paused', expected_revision=1)
            for sid, eng, r_info in (('e2e_cx', 'codex', r_cx), ('e2e_pi', 'pi', r_pi)):
                binding = svc.active(sid)['binding']
                with pytest.raises(SelectionConflict):
                    reg.build_dispatch(sid, binding['binding_id'], eng, {
                        'model_source': 'managed',
                        'route_id': r_info['route_id'],
                        'route_epoch': 1,
                    })
        finally:
            srv.shutdown()
            t.join(3)
            for sid in ('e2e_cx', 'e2e_pi'):
                b = svc.active(sid)['binding'] if 'svc' in locals() else None
                if b:
                    if b['engine'] == 'codex':
                        app.evict_session('shepherd:' + b['binding_id'])
                    else:
                        from shepherd.resident_process import drop
                        drop(b['binding_id'])



@pytest.mark.parametrize('engine', ['pi', 'codex'])
def test_browser_send_respects_managed_connection_and_selection_revision(tmp_path, monkeypatch, engine):
    """The browser always sends engine. A matching engine is not a new legacy switch."""
    from engine_adapters.shepherd import ShepherdAdapter
    from engine_adapters.cli_turn import TurnRunnerMixin
    from test_peer_message_route import Handler, ui_contract
    from model_registry import default_registry
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(tmp_path / 'vault' / 'local.json'))
    ad = ShepherdAdapter(str(tmp_path), str(tmp_path), Mock())
    sid = ad.create_session(opts={'active_engine': engine})['id']
    reg = default_registry(tmp_path)
    route = reg.create_connection(alias='test', service_id='openai', engines=[engine],
                                  protocol='responses', models=['model-a'])['routes'][0]
    monkeypatch.setattr(Handler, '_adapter_owning', lambda self, _: ad)
    monkeypatch.setattr(ui_contract, '_engine_pref', lambda:engine)
    monkeypatch.setattr(ui_contract, '_wb_state_read', lambda:{})
    monkeypatch.setattr(ad, 'execution_options', lambda *args:{})
    monkeypatch.setattr(ad, 'recover_pending', lambda *args, **kw:None)
    delivery = Mock()
    monkeypatch.setattr(TurnRunnerMixin, 'prompt_async', delivery)

    def call(endpoint, method, body, local=True):
        h = Handler(sid, body)
        h.path = f'/session/{sid}/{endpoint}'
        h._lan_local_request = lambda: local
        h._adapter_route(method)
        return h.code, h.out

    select = dict(operation_id='select1', engine=engine, model_source='managed',
                  expected_revision=0, route_id=route['route_id'], route_epoch=1)
    status, body = call('selection', 'PUT', select)
    assert status == 200 and body['selection_revision'] == 1
    message = dict(parts=[{'type':'text','text':'fixture'}], engine=engine, selection_revision=1)
    try:
        for rid, patch, local in [('stale', {'selection_revision':0}, True),
                                  ('other', {'engine':'claude'}, True),
                                  ('not-shared', {}, False)]:
            status, body = call('prompt_async', 'POST', dict(message, client_request_id=rid) | patch, local)
            assert status == 409 and body['code'] == 'model_selection_changed'
            assert ad.requests.get(sid, rid)['status'] == 'rejected'
        delivery.assert_not_called()
        status, _ = call('prompt_async', 'POST', dict(message,client_request_id='accepted1'))
        assert status == 202
        delivery.assert_called_once()
        assert '_before_dispatch' not in delivery.call_args.kwargs
        status, body = call('selection', 'PUT', dict(operation_id='change2', expected_revision=1,
                                                      engine=engine, model_source='native'))
        assert status == 409 and body['code'] == 'selection_busy'
        assert call('selection','PUT',select)[0] == 200  # replay existing operation
        assert ad.model_selection_state(sid)['selection_revision'] == 1
        ad.requests.update(sid, 'accepted1', 'rejected')
        reg.set_status(reg.public_catalog()[0]['connection_id'], 'paused', expected_revision=1)
        status, body = call('prompt_async', 'POST', dict(message,client_request_id='paused1'))
        assert status == 409 and body['code'] == 'model_selection_changed'
        delivery.assert_called_once()
    finally:
        ad.shutdown()


@pytest.mark.parametrize('engine', ['pi', 'codex', 'claude'])
def test_managed_shepherd_dispatch_never_reads_native_provider(tmp_path, monkeypatch, engine):
    from engine_adapters.shepherd import ShepherdAdapter
    from model_registry import default_registry
    from shepherd.store import Conflict
    import secrets
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(tmp_path / 'vault' / 'test.json'))
    ad = ShepherdAdapter(str(tmp_path), str(tmp_path), Mock())
    try:
        sid = ad.create_session(opts={'active_engine':engine})['id']
        registry = default_registry(tmp_path)
        service_id, protocol = ('anthropic', 'anthropic_messages') if engine == 'claude' else ('openai', 'responses')
        route = registry.create_connection(alias='one', service_id=service_id, engines=[engine],
            secret=secrets.token_hex(16), protocol=protocol, models=['managed-model'])['routes'][0]
        ad.update_model_selection(sid, dict(operation_id='choose', engine=engine, model_source='managed',
            expected_revision=0, route_id=route['route_id'], route_epoch=1), registry=registry)
        blocked = Mock(side_effect=AssertionError('native configuration used'))
        monkeypatch.setattr('credstore.secrets_env', blocked)
        worker = Mock(options_catalog=blocked, spawn_env=blocked, build_cmd=blocked)
        worker.system_body.return_value = 'system'
        worker._turn_system_prompt.return_value = 'system'
        monkeypatch.setattr(ad, '_worker', lambda _:worker)
        monkeypatch.setattr(ad, '_connector', lambda _: SimpleNamespace(unified=True))
        runner = Mock(image_transport=None)
        runner.system_prompt_hash.return_value = 'fixture'
        create = Mock(return_value=runner)
        monkeypatch.setattr('shepherd.unified_runners.UnifiedRunner', create)
        harness = Mock()
        harness.run.return_value = {'terminal_state':'completed'}
        monkeypatch.setattr('engine_adapters.shepherd.ExecutionHarness', Mock(return_value=harness))
        ctx = {'sid':sid, 'seq': 1, 'text':'test', 'saved':[], 'opts':{
               'model':'native-default', 'provider':'native', '_grounding':'fixture'}}
        ad._turn_dispatch(ctx, [], {}, None)
        args = create.call_args.kwargs
        assert args['managed_dispatch'].model == 'managed-model'
        assert args['env'] is None and args['options']['provider'] == args['managed_dispatch'].provider
        assert ctx['_usage_model'] == 'managed-model'
        blocked.assert_not_called()
        with pytest.raises(Conflict):
            ad._managed_turn_dispatch(sid, {'engine':engine}, False)
        with pytest.raises(Conflict):
            ad._managed_turn_dispatch(sid, {'engine':'freehand'}, True)
    finally:
        ad.shutdown()


def test_history_preview_is_single_use_local_and_bound_to_route_and_turns(tmp_path, monkeypatch):
    from engine_adapters.shepherd import ShepherdAdapter
    from test_peer_message_route import Handler, ui_contract
    from model_registry import default_registry
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(tmp_path/'vault'/'test.json'))
    reg = default_registry(tmp_path)
    ad = ShepherdAdapter(str(tmp_path), str(tmp_path), Mock())
    sid = ad.create_session(opts={'active_engine':'pi'})['id']
    route = reg.create_connection(alias='destination', service_id='openai', engines=['pi'],
        protocol='responses', models=['one','two'], remote_allowed=True)['routes'][0]
    request = dict(operation_id='first', engine='pi', model_source='managed',
                   route_id=route['route_id'], route_epoch=1, expected_revision=0)
    original = ad.service.coordinator.state
    turns = [{'turn_hash':'first'}]
    monkeypatch.setattr(ad.service.coordinator, 'state', lambda sid:{**original(sid), 'turns':turns})
    monkeypatch.setattr(Handler, '_adapter_owning', lambda self, _:ad)
    monkeypatch.setattr(ui_contract, '_engine_pref', lambda:'pi')
    def put(payload, local=True, same=True, header=True):
        h = Handler(sid, payload)
        h.path = f'/session/{sid}/selection'
        h._lan_local_request = lambda:local
        h.headers['Sec-Fetch-Site'] = 'same-origin' if same else 'cross-site'
        if header:
            h.headers['X-Caroline-Settings'] = '1'
        h._adapter_route('PUT')
        return h.code, h.out
    def preview(op):
        status, body = put(op)
        assert status == 409 and body['state'] == 'awaiting_consent'
        return dict(op, confirmation=body['confirmation'])
    try:
        assert put(request, local=False)[0] == 403
        first = preview(request)
        for options in ({'local':False}, {'header':False}, {'same':False}):
            assert put(first, **options)[0] == 403
        turns[0]['turn_hash'] = 'different'
        assert put(first)[1]['code'] == 'consent_expired'
        assert ad.model_selection_state(sid)['selection_revision'] == 0
        next_request = preview(request)
        assert put(dict(next_request, operation_id='wrong'))[1]['code'] == 'consent_expired'
        expired = preview(request)
        ad._selection_previews[sid] = (0, *ad._selection_previews[sid][1:])
        assert put(expired)[1]['code'] == 'consent_expired'
        first = preview(request)
        assert put(first)[0] == 200
        assert put(first)[1]['selection_revision'] == 1
        assert 'confirmation' not in str(ad.index[sid])
        back = dict(operation_id='back', engine='pi', model_source='native', expected_revision=1)
        assert put(back, local=False)[0] == 403
        assert put(preview(back))[1]['selection_revision'] == 2
        assert not ad.model_selection_state(sid)['model_selections']
        old = preview(dict(request, operation_id='new', expected_revision=2))
        cid = reg.public_catalog()[0]['connection_id']
        reg.rename_connection(cid, 'other', expected_revision=1)
        assert put(old)[1]['code'] == 'consent_expired'
    finally:
        ad.shutdown()


def test_managed_history_carries_only_declared_conversation_text():
    from shepherd.unified_connector import _managed_history
    from shepherd.turn_inputs import TurnInputs
    original = [{'public':TurnInputs.public_input('question', context='private-file') + [
        {'type':'reasoning','text':'private-thinking'}, {'type':'function_call_output','output':'private-tool'},
        {'type':'message','role':'assistant','content':[{'type':'output_text','text':'answer'}],
         'metadata':'private-meta'}]}]
    result = _managed_history(original)
    assert [m['content'] for m in result[0]['public']] == ['question','answer']
    assert 'private-' not in str(result) and 'private-tool' in str(original)


def test_concurrent_secret_store_instances_preserve_sibling_entries(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from model_registry import FileSecretStore
    path = tmp_path/'vault'/'test.json'
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: FileSecretStore(path).put(str(i), fixture_random.token_hex(12)), range(20)))
    assert len(json.loads(path.read_text())) == 20
    path.write_text('not-json')
    with pytest.raises(RegistryError, match='保留原文件'):
        FileSecretStore(path).put('new', fixture_random.token_hex(12))
    assert path.read_text() == 'not-json'


def test_probe_never_follows_redirect_and_html_is_not_a_verified_model_list(tmp_path):
    import threading
    from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
    calls = []
    class Probe(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_GET(self):
            calls.append(self.path)
            if len(calls) == 1:
                self.send_response(302)
                self.send_header('Location','/different')
            else:
                self.send_response(200)
            self.end_headers()
            self.wfile.write(b'<html>Sign in</html>')
    with ThreadingHTTPServer(('127.0.0.1', 0), Probe) as srv:
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:
            reg = ModelServiceRegistry(tmp_path)
            cid = reg.create_connection(alias='fixture', service_id='custom', protocol='responses',
                models=['one'], engines=['pi'], secret=fixture_random.token_hex(20),
                base_url=f'http://127.0.0.1:{srv.server_port}/v1', allow_loopback_http=True)['connection_id']
            assert not reg.verify_connection(cid)['ok']
            assert calls == ['/v1/models']
            assert reg.verify_connection(cid)['category'] == 'invalid_response'
            reg.update_connection(cid, expected_revision=1, alias='renamed')
            assert not reg.public_catalog()[0]['verified']
        finally:
            srv.shutdown()
