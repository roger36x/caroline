"""A1: two localhost model endpoints, no native settings, real Codex optional."""
import json
import secrets
import shutil
import threading
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import pytest

import codex_appserver as app
from model_services import PilotQueue, PilotRoutes, SelectionConflict
from shepherd import Service
from shepherd.codex_connector import CodexFamilyConnector


MODEL = 'caroline-test-identical'


def fresh(sid):
    bid = 'ubind_' + sid
    return {'lease': {'binding_id': bid}, 'turns': [], 'bindings': {bid: {
        'conversation_id': sid, 'binding_id': bid, 'engine': 'codex'}}}


def test_defaults_are_creation_only_and_selections_survive_reopen(tmp_path):
    db = PilotRoutes(tmp_path, fixture_credential=None)
    a, b = [db.register_loopback(alias, MODEL, port) for alias, port in [('a', 8001), ('b', 8002)]]
    assert db.catalog() == [a, b]
    assert a.route_id != b.route_id and a.connection_id != b.connection_id
    assert db.bind_new(fresh('old')) is None
    db.set_default(a)
    first = db.bind_new(fresh('first'))
    db.set_default(b)
    second = db.bind_new(fresh('second'))
    db = PilotRoutes(tmp_path, fixture_credential=None)
    assert db.selected('old') is None and db.selected('unbound') is None
    assert db.selected('first') == first and first.route == a
    assert db.selected('second') == second and second.route == b
    with pytest.raises(SelectionConflict):
        db.bind_new(fresh('old'), b)
    with pytest.raises(SelectionConflict):
        db.bind_new(fresh('first'), b)
    with pytest.raises(SelectionConflict):
        db.bind_new(dict(fresh('nonempty'), turns=[{}]), b)


def test_no_alias_fallback_or_stale_dispatch(tmp_path):
    fn = Mock(side_effect=AssertionError('unauthorized credential access'))
    db = PilotRoutes(tmp_path, fixture_credential=fn)
    route = db.register_loopback('fixture', MODEL, 8091)
    db.set_default(route)
    selection = db.bind_new(fresh('first'))
    dispatch = db.dispatch(selection)
    for stale in (replace(selection, revision=5), replace(selection, binding_id='ubind_other'),
                  replace(selection, route=replace(route, model='other'))):
        with pytest.raises(SelectionConflict):
            db.dispatch(stale)
    with pytest.raises(SelectionConflict):
        dispatch.verify(fresh('wrong')['bindings']['ubind_wrong'])
    db.disable(route)
    assert not db.catalog()
    with pytest.raises(SelectionConflict):
        db.bind_new(fresh('later'))
    with pytest.raises(SelectionConflict):
        dispatch.environment(tmp_path)
    with pytest.raises(SelectionConflict):
        db.selected('first')
    fn.assert_not_called()


@pytest.mark.parametrize('port', [0, True, 65536, 'localhost', 'https://example.invalid'])
def test_only_local_ports(tmp_path, port):
    with pytest.raises(ValueError):
        PilotRoutes(tmp_path, fixture_credential=None).register_loopback('fixture', MODEL, port)


@contextmanager
def endpoint(expected):
    observations = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            authorized = self.headers.get('Authorization') == 'Bearer ' + expected
            # Do not persist headers, credentials or prompts in fixture diagnostics.
            content = json.dumps(body.get('input', []))
            observations.append((self.path, authorized, body.get('model'),
                                 'question-alpha' in content, 'question-beta' in content))
            if not authorized:
                self.send_error(401)
                return
            message = {'type': 'message', 'id': 'msg_fixture', 'role': 'assistant',
                       'content': [{'type': 'output_text', 'text': 'done', 'annotations': []}],
                       'status': 'completed'}
            response = {'id': 'resp_fixture', 'object': 'response', 'status': 'completed',
                        'output': [message], 'usage': {'input_tokens': 50, 'output_tokens': 2, 'total_tokens': 52}}
            events = [{'type': 'response.created', 'response': {**response, 'status': 'in_progress', 'output': []}},
                      {'type': 'response.output_item.added', 'output_index': 0, 'item': message},
                      {'type': 'response.output_item.done', 'output_index': 0, 'item': message},
                      {'type': 'response.completed', 'response': response}]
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


@pytest.mark.native
@pytest.mark.skipif(not shutil.which('codex'), reason='requires local Codex binary')
def test_two_accounts_real_unified_codex(tmp_path, monkeypatch):
    import credstore
    home, work = tmp_path/'user', tmp_path/'work'
    home.mkdir()
    work.mkdir()
    for key in ('HOME', 'CFFIXED_USER_HOME', 'CODEX_HOME'):
        monkeypatch.setenv(key, str(home))
    for obj, attr in [(credstore, '_secrets_read'), (app, 'catalog'),
                      (CodexFamilyConnector, '_seed_private_config')]:
        monkeypatch.setattr(obj, attr, Mock(side_effect=AssertionError('native configuration accessed')))
    values = [secrets.token_hex(24) for _ in range(2)]
    with endpoint(values[0]) as (port_a, calls_a), endpoint(values[1]) as (port_b, calls_b):
        vault = {}
        db = PilotRoutes(tmp_path/'db', fixture_credential=vault.get)
        svc = Service(tmp_path/'archive', storage='unified')
        routes = [db.register_loopback('account-A', MODEL, port_a),
                  db.register_loopback('account-B', MODEL, port_b)]
        snapshots = []
        for index, route in enumerate(routes):
            vault[route.connection_id] = values[index]
            sid = 'pilot_' + str(index)
            db.set_default(route)
            svc.create(sid, 'codex', work)
            snapshots.append(db.bind_new(svc.coordinator.state(sid)))

        queue = PilotQueue(svc, db)

        def send(index, prompt):
            row = queue.send(queue.enqueue(snapshots[index], prompt))
            assert row['terminal_state'] == 'completed'

        try:
            send(0, 'question-alpha')
            send(1, 'question-beta')
            app.drop_session('shepherd:' + snapshots[0].binding_id)
            send(0, 'after local process replacement')
            resident_a, resident_b = ['shepherd:' + item.binding_id for item in snapshots]
            assert {resident_a, resident_b} <= app.live_session_ids()
            # No network activity or recipient secret lookup while awaiting consent.
            old = snapshots[0]
            queued = queue.enqueue(old, 'must not cross accounts')
            preview = db.request_change(svc.coordinator, old, routes[1])
            assert preview.through == 2
            with pytest.raises(SelectionConflict):
                queue.send(queued)
            assert (len(calls_a), len(calls_b)) == (2, 1)
            db.cancel_change(old.session_id, preview.operation_id)
            with pytest.raises(SelectionConflict):
                db.confirm_change(svc.coordinator, preview)
            preview = db.request_change(svc.coordinator, old, routes[1])
            snapshots[0] = db.confirm_change(svc.coordinator, preview)
            assert snapshots[0].revision == old.revision + 1
            with pytest.raises(SelectionConflict):
                db.confirm_change(svc.coordinator, preview)
            with pytest.raises(SelectionConflict):
                queue.send(queued)
            queue.cancel(queued)
            assert resident_a not in app.live_session_ids()
            assert (len(calls_a), len(calls_b)) == (2, 1)
            send(0, 'carry approved public text to B')
            assert calls_b[-1] == ('/v1/responses', True, MODEL, True, False)
            preview = db.request_change(svc.coordinator, snapshots[0], routes[0])
            snapshots[0] = db.confirm_change(svc.coordinator, preview)
            with pytest.raises(SelectionConflict):
                db.dispatch(old)  # even though account A was selected again
            send(0, 'return to A')
            db.disable(routes[0])
            assert resident_a not in app.live_session_ids()
            assert resident_b in app.live_session_ids()
            with pytest.raises(SelectionConflict):
                send(0, 'must not be delivered')
            send(1, 'still on B')
            assert calls_a == [('/v1/responses', True, MODEL, True, False)] * 3
            assert calls_b == [('/v1/responses', True, MODEL, False, True),
                               ('/v1/responses', True, MODEL, True, False),
                               ('/v1/responses', True, MODEL, False, True)]
            for path in tmp_path.rglob('*'):
                if path.is_file() and not path.is_symlink() and path.stat().st_size < 4_000_000:
                    content = path.read_bytes()
                    if any(value.encode() in content for value in values):
                        pytest.fail('simulated authorization persisted in ' + path.name)
        finally:
            for selection in snapshots:
                app.drop_session('shepherd:' + selection.binding_id)


@pytest.mark.parametrize('path', ['/workbench/engine', '/workbench/state'])
@pytest.mark.parametrize('field', ['route_id', 'model_source', 'connection_id', '_codex_dispatch'])
def test_legacy_defaults_cannot_set_managed_route(path, field):
    import io
    from types import SimpleNamespace
    from core import api as core
    from system import api as system
    from engine_adapters.shepherd import ShepherdAdapter
    patch = {field: 'untrusted', 'model': 'native'}
    assert ShepherdAdapter._engine_input_options(patch, inherited=True) == {'model': 'native'}
    api, key = (core, 'engine_opts') if path == '/workbench/state' else (system, 'opts')
    body = json.dumps({key: {'codex': patch}}).encode()
    h = SimpleNamespace(headers={'Content-Length': str(len(body))}, rfile=io.BytesIO(body),
                        _send_json=lambda obj, code=200: code)
    assert api.handle(h, path, {}, 'PUT') == 400


@pytest.fixture
def transfer_case(tmp_path):
    from types import SimpleNamespace
    credential = Mock(side_effect=AssertionError('preview must not start an engine or load auth'))
    routes = PilotRoutes(tmp_path, fixture_credential=credential)
    a, b, c = (routes.register_loopback(name, MODEL, 8001 + n) for n, name in enumerate('abc'))
    state = fresh('first')
    state.update(active_binding_id='ubind_first', producer_generation=1, mode='active')
    selection = routes.bind_new(state, a)
    state['turns'] = [{'turn_hash': 'fixture', 'history_state': 'available',
                       'outcome': 'completed', 'producer_binding_id': 'ubind_first'}]
    coordinator = SimpleNamespace(state=lambda sid: state)
    yield routes, selection, b, c, coordinator, state
    credential.assert_not_called()


@pytest.mark.parametrize('change', ['account', 'through', 'content', 'append', 'generation',
                                     'inflight', 'switch', 'expired', 'disabled', 'restart'])
def test_transfer_cannot_admit_stale_or_substituted_history(transfer_case, tmp_path, change, monkeypatch):
    routes, source, b, c, coordinator, state = transfer_case
    preview = routes.request_change(coordinator, source, b)
    assert routes.selected('first') == source
    if change == 'account':
        preview = replace(preview, target=c)
    elif change == 'through':
        preview = replace(preview, through=0)
    elif change == 'content':
        state['turns'][0]['turn_hash'] = 'updated'
    elif change == 'append':
        state['turns'].append(dict(state['turns'][0]))
    elif change == 'generation':
        state['producer_generation'] += 1
    elif change == 'inflight':
        state['active_turn'] = {'phase': 'reserved'}
    elif change == 'switch':
        state['pending_switch'] = {'engine': 'pi'}
    elif change == 'expired':
        monkeypatch.setattr('model_services.time.monotonic', lambda: preview.expires + 1)
    elif change == 'disabled':
        routes.disable(b)
    else:
        routes = PilotRoutes(tmp_path, fixture_credential=None)
    with pytest.raises(SelectionConflict):
        routes.confirm_change(coordinator, preview)
    assert routes.selected('first') == source
    with pytest.raises(SelectionConflict):
        routes.dispatch(source)
    routes.cancel_change('first', routes.pending_change('first'))
    assert routes.dispatch(source).model == MODEL


def test_concurrent_approvals_have_one_winner(transfer_case):
    from concurrent.futures import ThreadPoolExecutor
    routes, source, b, c, coordinator, _ = transfer_case
    preview = routes.request_change(coordinator, source, b)
    with pytest.raises(SelectionConflict):
        routes.request_change(coordinator, source, c)
    barrier = threading.Barrier(2)

    def confirm():
        barrier.wait(timeout=3)
        try:
            return routes.confirm_change(coordinator, preview)
        except SelectionConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(confirm) for _ in range(2)]
        winners = list(filter(None, (f.result(timeout=8) for f in results)))
    assert winners == [replace(source, route=b, revision=source.revision + 1)]
    assert routes.pending_change('first') is None
    assert routes.selected('first') == winners[0]


@pytest.mark.parametrize('nontext', [
    {'type': 'function_call_output', 'output': 'result'},
    {'type': 'message', 'role': 'developer', 'content': 'system instructions'},
    {'type': 'message', 'role': 'user', 'content': [{'type': 'input_image'}]},
    {'type': 'reasoning', 'summary': []},
])
def test_account_transfer_only_admits_public_dialogue(nontext):
    from shepherd.store import Conflict
    from shepherd.unified_connector import _text_only_history
    with pytest.raises(Conflict):
        _text_only_history([{'public': [nontext]}])


def test_stale_queue_never_silently_uses_new_account(transfer_case):
    db, first, b, _, coordinator, _ = transfer_case
    queue = PilotQueue(None, db)
    old = queue.enqueue(first, 'old queued text')
    next_item = queue.enqueue(first, 'second queued text')
    with pytest.raises(SelectionConflict):
        queue.send(next_item)
    preview = db.request_change(coordinator, first, b)
    changed = db.confirm_change(coordinator, preview)
    for item in [old, next_item]:
        with pytest.raises(SelectionConflict) as stale:
            queue.send(item)
        assert stale.value.abort_queued_turn
        queue.cancel(item)
    assert queue.enqueue(changed, 'new message').selection.route == b


def test_previously_approved_prefix_is_rechecked_before_history_loading(transfer_case):
    routes, source, b, _, coordinator, state = transfer_case
    preview = routes.request_change(coordinator, source, b)
    selection = routes.confirm_change(coordinator, preview)
    dispatch = routes.dispatch(selection)
    dispatch.verify_history(state)
    state['turns'].append(dict(state['turns'][0], turn_hash='later'))
    dispatch.verify_history(state)
    state['turns'][0]['turn_hash'] = 'repaired'
    with pytest.raises(SelectionConflict):
        dispatch.verify_history(state)


@pytest.mark.native
@pytest.mark.skipif(not shutil.which('codex'), reason='requires local Codex binary')
def test_no_retry_or_other_account_on_401(tmp_path, monkeypatch):
    from shepherd.store import Conflict
    import credstore
    monkeypatch.setattr(credstore, '_secrets_read', Mock(side_effect=AssertionError('native auth lookup')))
    work = tmp_path/'work'
    work.mkdir()
    with endpoint(secrets.token_hex(24)) as (port_a, a), endpoint(secrets.token_hex(24)) as (port_b, b):
        vault = Mock(return_value=secrets.token_hex(24))
        db = PilotRoutes(tmp_path/'db', fixture_credential=vault)
        wrong = db.register_loopback('unauthorized', MODEL, port_a)
        db.set_default(db.register_loopback('other', MODEL, port_b))
        svc = Service(tmp_path/'archive', storage='unified')
        svc.create('denial', 'codex', work)
        selection = db.bind_new(svc.coordinator.state('denial'), wrong)
        queue = PilotQueue(svc, db)
        item = queue.enqueue(selection, 'no fallback')
        try:
            try:
                result = queue.send(item)
            except (Conflict, app.AppServerError):
                # Engines may report 401 as a transport error or a failed terminal.
                pass
            else:
                assert result['terminal_state'] == 'failed_recoverable'
            with pytest.raises(SelectionConflict):
                queue.send(item)
            assert db.selected('denial') == selection
            vault.assert_called_once_with(wrong.connection_id)
            assert a == [('/v1/responses', False, MODEL, False, False)]
            assert not b
        finally:
            app.drop_session('shepherd:' + selection.binding_id)
