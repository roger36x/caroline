"""E: one managed connection shared across Codex and Pi without duplicating secrets."""
import json
import secrets
import shutil
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import pytest

import codex_appserver as app
import pi_extensions
from model_services import CodexDispatch, PiDispatch, PilotQueue, PilotRoutes, SelectionConflict
from shepherd import Service
from shepherd.codex_connector import CodexFamilyConnector
from shepherd.pi_connector import PiConnector, pi_sdk_root


MODEL = 'caroline-shared-model'


def _fresh(sid, engine):
    bid = 'ubind_' + sid
    return {'lease': {'binding_id': bid}, 'turns': [], 'bindings': {bid: {
        'conversation_id': sid, 'binding_id': bid, 'engine': engine}}}


def test_shared_connection_isolates_engine_defaults_and_disables_together(tmp_path):
    vault = {}
    db = PilotRoutes(tmp_path / 'db', fixture_credential=vault.get)
    shared_a = db.register_shared_loopback('shared-A', MODEL, 8101)
    shared_b = db.register_shared_loopback('shared-B', MODEL, 8102)
    assert set(shared_a) == {'codex', 'pi'}
    assert shared_a['codex'].connection_id == shared_a['pi'].connection_id
    assert shared_a['codex'].route_id != shared_a['pi'].route_id
    assert shared_a['codex'].connection_id != shared_b['codex'].connection_id
    assert db.catalog(engine='codex') == [shared_a['codex'], shared_b['codex']]
    assert db.catalog(engine='pi') == [shared_a['pi'], shared_b['pi']]

    # Defaults are per-engine and creation-only (V1).
    db.set_default(shared_a['codex'])
    db.set_default(shared_b['pi'])
    codex_s = db.bind_new(_fresh('c1', 'codex'))
    pi_s = db.bind_new(_fresh('p1', 'pi'))
    assert codex_s.route == shared_a['codex']
    assert pi_s.route == shared_b['pi']

    # Cross-engine binding is rejected.
    with pytest.raises(SelectionConflict):
        db.bind_new(_fresh('bad_pi', 'pi'), shared_a['codex'])
    with pytest.raises(SelectionConflict):
        db.bind_new(_fresh('bad_cx', 'codex'), shared_b['pi'])

    # Protocol guard: Codex rejects chat_completions; Pi accepts it.
    with pytest.raises(ValueError):
        db.register_loopback('cx-chat', MODEL, 8103, engine='codex', protocol='chat_completions')
    pi_chat = db.register_loopback('pi-chat', MODEL, 8103, engine='pi', protocol='chat_completions')
    assert pi_chat.protocol == 'chat_completions'

    # Dispatch produces engine-specific authority and never writes secrets to models.json.
    secret_a = 'fixture-secret-' + secrets.token_hex(16)
    vault[shared_a['codex'].connection_id] = secret_a
    vault[shared_b['codex'].connection_id] = 'fixture-secret-' + secrets.token_hex(16)
    cx_dispatch = db.dispatch(codex_s)
    pi_dispatch = db.dispatch(pi_s)
    assert isinstance(cx_dispatch, CodexDispatch)
    assert isinstance(pi_dispatch, PiDispatch)

    agent_dir = tmp_path / 'pi_agent'
    agent_dir.mkdir(mode=0o700)
    pi_dispatch.configure(agent_dir)
    models_raw = (agent_dir / 'models.json').read_text(encoding='utf-8')
    assert secret_a not in models_raw
    assert vault[shared_b['codex'].connection_id] not in models_raw
    parsed = json.loads(models_raw)
    provider_cfg = parsed['providers'][pi_dispatch.provider]
    assert provider_cfg['apiKey'] == '$CAROLINE_MODEL_ACCESS'
    assert provider_cfg['api'] == 'openai-responses'
    assert provider_cfg['baseUrl'] == 'http://127.0.0.1:8102/v1'

    env = pi_dispatch.environment(agent_dir)
    assert env['PI_CODING_AGENT_DIR'] == str(agent_dir)
    assert env['HOME'] == str(agent_dir)
    assert env['CAROLINE_WEB_TOOLS'] == '0'
    assert env['CAROLINE_MODEL_ACCESS'] == vault[shared_b['codex'].connection_id]

    # Disabling a shared connection disables both engines at once.
    db.disable_connection(shared_a['codex'].connection_id)
    assert db.catalog(engine='codex') == [shared_b['codex']]
    assert [r.alias for r in db.catalog(engine='pi')] == ['pi-chat', 'shared-B']
    with pytest.raises(SelectionConflict):
        db.selected('c1')
    assert db.selected('p1') == pi_s


def test_pi_dispatch_environment_strips_unapproved_parent_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'parent-openai-secret')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'parent-anthropic-secret')
    monkeypatch.setenv('HTTPS_PROXY', 'http://127.0.0.1:9999')
    vault = {}
    db = PilotRoutes(tmp_path / 'db', fixture_credential=vault.get)
    shared = db.register_shared_loopback('isolated-A', MODEL, 8111)
    vault[shared['pi'].connection_id] = 'managed-pi-token'
    sel = db.bind_new(_fresh('p_iso', 'pi'), shared['pi'])
    dispatch = db.dispatch(sel)
    agent_dir = tmp_path / 'agent'
    agent_dir.mkdir(mode=0o700)
    env = dispatch.environment(agent_dir)
    assert 'OPENAI_API_KEY' not in env
    assert 'ANTHROPIC_API_KEY' not in env
    assert 'HTTPS_PROXY' not in env
    assert env['CAROLINE_MODEL_ACCESS'] == 'managed-pi-token'
    assert env['CAROLINE_NETWORK_MODE'] == 'direct'


@contextmanager
def _responses_endpoint(expected_token, reply_text):
    observations = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            raw_body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            body = json.loads(raw_body)
            authorized = self.headers.get('Authorization') == 'Bearer ' + expected_token
            content = json.dumps(body.get('input', []), ensure_ascii=False)
            observations.append({
                'path': self.path,
                'authorized': authorized,
                'model': body.get('model'),
                'has_codex_a': 'codex-alpha' in content,
                'has_pi_a': 'pi-alpha' in content,
                'has_codex_b': 'codex-beta' in content,
                'has_pi_b': 'pi-beta' in content,
                'has_switch': 'pi-after-switch' in content,
            })
            if not authorized:
                self.send_error(401)
                return
            message = {
                'type': 'message', 'id': 'msg_shared_' + secrets.token_hex(4),
                'role': 'assistant', 'status': 'completed',
                'content': [{'type': 'output_text', 'text': reply_text, 'annotations': []}],
            }
            response = {
                'id': 'resp_shared_' + secrets.token_hex(4),
                'object': 'response', 'model': MODEL, 'status': 'completed',
                'output': [message],
                'usage': {'input_tokens': 30, 'output_tokens': 4, 'total_tokens': 34},
            }
            events = [
                {'type': 'response.created', 'response': {**response, 'status': 'in_progress', 'output': []}},
                {'type': 'response.output_item.added', 'output_index': 0, 'item': message},
                {'type': 'response.output_item.done', 'output_index': 0, 'item': message},
                {'type': 'response.completed', 'response': response},
            ]
            raw = ''.join('event: ' + ev['type'] + '\ndata: ' + json.dumps(ev) + '\n\n'
                          for ev in events).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, observations
        finally:
            server.shutdown()
            thread.join(3)


def _pi_available():
    if not shutil.which('node'):
        return False
    try:
        sdk = pi_sdk_root()
        return bool(PiConnector.availability(sdk_root=sdk).get('available'))
    except Exception:
        return False


@pytest.mark.native
@pytest.mark.skipif(not (shutil.which('codex') and _pi_available()),
                    reason='requires local Codex binary and Pi SDK')
def test_one_connection_shared_by_real_codex_and_real_pi(tmp_path, monkeypatch):
    import credstore
    home, work = tmp_path / 'user_home', tmp_path / 'work'
    home.mkdir()
    work.mkdir()
    # Poison user home and env to ensure neither Codex nor Pi reads native configs.
    poison_pi = home / '.pi' / 'agent'
    poison_pi.mkdir(parents=True)
    (poison_pi / 'models.json').write_text('{"providers":{"broken":true}}', encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('CFFIXED_USER_HOME', str(home))
    monkeypatch.setenv('CODEX_HOME', str(home))
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(poison_pi))
    monkeypatch.setenv('OPENAI_API_KEY', 'poison-native-key')
    for obj, attr in [
        (credstore, '_secrets_read'),
        (app, 'catalog'),
        (CodexFamilyConnector, '_seed_private_config'),
        (pi_extensions, 'provider_extension_args'),
        (pi_extensions, 'web_extension_args'),
    ]:
        monkeypatch.setattr(obj, attr, Mock(side_effect=AssertionError('native config/extension accessed')))

    token_a, token_b = secrets.token_hex(24), secrets.token_hex(24)
    with (_responses_endpoint(token_a, 'reply-from-A') as (port_a, calls_a),
          _responses_endpoint(token_b, 'reply-from-B') as (port_b, calls_b)):
        vault = {}
        db = PilotRoutes(tmp_path / 'db', fixture_credential=vault.get)
        svc = Service(tmp_path / 'archive', storage='unified')

        # One credential per account, shared by both Codex and Pi.
        shared_a = db.register_shared_loopback('acct-A', MODEL, port_a)
        shared_b = db.register_shared_loopback('acct-B', MODEL, port_b)
        vault[shared_a['codex'].connection_id] = token_a
        vault[shared_b['codex'].connection_id] = token_b
        assert len(vault) == 2

        svc.create('cx_a', 'codex', work)
        svc.create('pi_a', 'pi', work)
        svc.create('pi_b', 'pi', work)
        sel_cx_a = db.bind_new(svc.coordinator.state('cx_a'), shared_a['codex'])
        sel_pi_a = db.bind_new(svc.coordinator.state('pi_a'), shared_a['pi'])
        sel_pi_b = db.bind_new(svc.coordinator.state('pi_b'), shared_b['pi'])

        queue = PilotQueue(svc, db)
        try:
            r1 = queue.send(queue.enqueue(sel_cx_a, 'codex-alpha'))
            r2 = queue.send(queue.enqueue(sel_pi_a, 'pi-alpha'))
            r3 = queue.send(queue.enqueue(sel_pi_b, 'pi-beta'))
            assert r1['terminal_state'] == 'completed'
            assert r2['terminal_state'] == 'completed'
            assert r3['terminal_state'] == 'completed'

            assert len(calls_a) == 2
            assert all(c['authorized'] and c['model'] == MODEL for c in calls_a)
            assert any(c['has_codex_a'] for c in calls_a)
            assert any(c['has_pi_a'] for c in calls_a)
            assert not any(c['has_pi_b'] for c in calls_a)

            assert len(calls_b) == 1
            assert calls_b[0]['authorized'] and calls_b[0]['has_pi_b']

            # Explicit history transfer on Pi: acct-A -> acct-B carries verified prior turn.
            preview = db.request_change(svc.coordinator, sel_pi_a, shared_b['pi'])
            assert preview.through == 1
            assert len(calls_b) == 1  # No pre-warm before confirmation (V2).
            sel_pi_a_switched = db.confirm_change(svc.coordinator, preview)
            r4 = queue.send(queue.enqueue(sel_pi_a_switched, 'pi-after-switch'))
            assert r4['terminal_state'] == 'completed'
            assert len(calls_b) == 2
            assert calls_b[1]['authorized'] and calls_b[1]['has_pi_a'] and calls_b[1]['has_switch']

            # Disabling shared acct-A blocks Codex on acct-A; acct-B keeps working.
            db.disable_connection(shared_a['codex'].connection_id)
            with pytest.raises(SelectionConflict):
                queue.enqueue(sel_cx_a, 'should-block')
            r5 = queue.send(queue.enqueue(sel_pi_b, 'codex-beta'))
            assert r5['terminal_state'] == 'completed'
            assert len(calls_a) == 2
            assert len(calls_b) == 3
        finally:
            for sid in ('cx_a', 'pi_a', 'pi_b'):
                binding = svc.active(sid)['binding']
                if binding:
                    if binding['engine'] == 'codex':
                        app.evict_session('shepherd:' + binding['binding_id'])
                    else:
                        from shepherd.resident_process import drop
                        drop(binding['binding_id'])
