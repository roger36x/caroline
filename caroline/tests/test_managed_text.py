"""受管连接的后台流水与记忆整理：只用会话自己的连接，只发对话正文，不回落到原生账号。"""
import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import pytest

import managed_text
import memory_targets
import test_shepherd_fork as base
from engine_adapters.recap import _RecapRun
from model_registry import default_registry
from model_services import SelectionConflict

REPLY = '标题: 限流试点\nLOG:已接入三个接口。\nEVENT:{}'


@pytest.fixture
def world():
    case = base.ForkFacade()
    case.setUp()
    try:
        yield case
    finally:
        case.doCleanups()


def _snap(ad, sid):
    with ad._lock:
        ad._turn_seq[sid] = 100
    snap = ad._recap_snapshot(sid, {'seq': 100, 'opts': {}})
    ad._recap_snapshots[sid] = snap
    return snap


def test_managed_conversation_arms_and_writes_its_own_recap(world):
    sid, _registry = world.managed_parent('codex')
    ad, seen = world.adapter, {}

    def generate(data_home, owner, binding, saved, prompt, system, timeout, run):
        seen.update(owner=owner, alias=saved['alias'], engine=binding['engine'], prompt=prompt)
        return REPLY, {'input': 5, 'output': 2}

    with mock.patch.object(ad, '_recap_schedule') as schedule:
        ad._recap_arm(sid, {'seq': 100})
        schedule.assert_called_once()
    snap = _snap(ad, sid)
    with mock.patch.object(managed_text, 'generate', generate), \
            mock.patch('shepherd.recap.generate', side_effect=AssertionError('native account used')), \
            mock.patch.object(ad, '_recap_journal') as journal, \
            mock.patch.object(ad, '_recap_events'), mock.patch.object(ad, '_recap_project_event'), \
            mock.patch.object(ad, '_recap_usage_record'), \
            mock.patch('engine_adapters.recap._save_autotitle'):
        assert ad._recap_fire(sid, 100, snap, force=True)
        journal.assert_called_once_with(sid, 100, '已接入三个接口。')
    assert (seen['owner'], seen['alias'], seen['engine']) == (sid, 'one', 'codex')
    assert '用户：hello' in seen['prompt'] and '助手：' in seen['prompt']


def test_changed_connection_discards_the_recap(world):
    sid, _registry = world.managed_parent('pi')
    ad = world.adapter
    snap = _snap(ad, sid)

    def generate(*_args):
        ad.index[sid]['model_selections'] = {}
        return REPLY, {}

    with mock.patch.object(managed_text, 'generate', generate), \
            mock.patch.object(ad, '_recap_journal') as journal, mock.patch.object(ad, '_recap_record'):
        assert not ad._recap_fire(sid, 100, snap, force=True)
        journal.assert_not_called()


def test_title_and_peer_questions_never_use_another_recipient(world):
    sid, _registry = world.managed_parent('codex')
    ad = world.adapter
    snap = _snap(ad, sid)
    with mock.patch('engine_adapters.recap.RecapMixin._recap_title_separately',
                    side_effect=AssertionError('other recipient')):
        assert ad._recap_title_separately(sid, snap) is False
    assert ad._recap_context_ready(sid, snap)
    assert not ad._recap_context_ready(sid, {**snap, 'source': ad.SRC_PEER})


def test_memory_follows_the_managed_connection(world, monkeypatch):
    sid, _registry = world.managed_parent('claude')
    ad = world.adapter
    monkeypatch.setattr(memory_targets, 'adapter', lambda: ad)
    with mock.patch('domains._domain_entry', return_value={'session': sid}):
        target = memory_targets.resolve('as-parent')
    assert target == {'engine': 'claude', 'model': 'managed-model', 'managed': sid,
                      'label': 'Claude Code · one · managed-model'}
    with mock.patch.object(managed_text, 'generate', return_value=('正文', {})) as run:
        assert memory_targets.generate(target, 'p', 's', '', 5) == ('正文', '', '', {})
        assert run.call_args.args[1] == sid
        ad.index[sid]['model_selections'] = {}
        text, reason, detail, _usage = memory_targets.generate(target, 'p', 's', '', 5)
        assert text is None and reason == 'engine' and '连接已变化' in detail
        run.assert_called_once()


def test_follow_never_reads_the_trial_adapter(world, monkeypatch):
    """2026-12-23：取到同名的试用适配器后，静默退回登记的 Claude 账号。"""
    from engine_adapters import persist
    from engine_adapters.shepherd import ShepherdTrialAdapter
    sid, _registry = world.managed_parent('codex')
    trial = ShepherdTrialAdapter(str(world.root / 'trial'), str(world.root / 'work'), mock.Mock())
    entry = {'session': sid, 'engine': 'claude', 'model': 'opus'}
    try:
        for order in ([trial, world.adapter], [world.adapter, trial]):
            monkeypatch.setattr(persist, '_ADAPTERS', order)
            with mock.patch('domains._domain_entry', return_value=entry):
                assert memory_targets.resolve('as-parent')['managed'] == sid
        monkeypatch.setattr(persist, '_ADAPTERS', [trial])
        assert memory_targets.adapter() is None
    finally:
        trial.shutdown()
    monkeypatch.setattr(persist, '_ADAPTERS', [world.adapter])
    with mock.patch('domains._domain_entry', return_value={**entry, 'session': 'adp_gone'}), \
            pytest.raises(memory_targets.TargetError, match='主会话'):
        memory_targets.resolve('as-parent')


@pytest.mark.parametrize('saved,label', [({'model': 'opus'}, 'Claude Code · opus'), ({}, 'Claude Code')])
def test_memory_follows_a_main_session_from_before_shepherd(world, monkeypatch, saved, label):
    """2026-12-24：440049f 之后，旧对话的助理整理记忆会直接报错。"""
    import engine
    from engine_adapters import ClaudeAdapter, persist
    native = ClaudeAdapter(str(world.root / 'native'), str(world.root / 'work'), mock.Mock())
    sid = native.create_session('as-parent', opts=saved)['id']
    monkeypatch.setattr(persist, '_ADAPTERS', [world.adapter])
    def load(name):
        if name != 'claude':
            raise RuntimeError('engine unavailable')
        return native
    monkeypatch.setattr(engine, '_adapter', load)
    # The registered default differs: the conversation decides, not the registry.
    entry = {'session': sid, 'engine': 'codex', 'model': 'gpt'}
    with mock.patch('domains._domain_entry', return_value=entry):
        assert memory_targets.resolve('as-parent') == {
            'engine': 'claude', 'model': saved.get('model', 'default'), 'label': label}
        native.index.pop(sid)
        with pytest.raises(memory_targets.TargetError, match='主会话'):
            memory_targets.resolve('as-parent')


def test_paused_connection_fails_closed(world):
    sid, registry = world.managed_parent('codex')
    ad = world.adapter
    binding, saved = managed_text.current(ad, sid)
    registry.set_status(registry.public_catalog()[0]['connection_id'], 'paused', expected_revision=1)
    with mock.patch.object(managed_text, '_codex', side_effect=AssertionError('dispatched')), \
            pytest.raises(SelectionConflict):
        managed_text.generate(ad.data_home, sid, binding, saved, 'p', 's', 5, _RecapRun(sid, 1))


def test_transcript_keeps_the_latest_text_within_the_limit(world):
    sid, _registry = world.managed_parent('pi')
    full = managed_text.transcript(world.adapter, sid)
    assert full.startswith('用户：')
    with mock.patch.object(managed_text, 'TURN_CHARS', 4):
        assert '中间略' in managed_text.transcript(world.adapter, sid)


def test_every_installed_engine_offers_at_least_its_default(monkeypatch):
    ad = mock.Mock()
    ad._agent_target_rows.side_effect = lambda engines: (
        [{'id': 'pi:a/b', 'engine': 'pi', 'label': 'B'}] if engines == ('pi',) else [])
    monkeypatch.setattr(memory_targets, 'adapter', lambda: ad)
    monkeypatch.setattr('cli_path.which', lambda name: None if name == 'agy' else '/bin/' + name)
    ids = [row['id'] for row in memory_targets.choices()]
    assert {'claude:default', 'codex:default', 'pi:default', 'pi:a/b', 'freehand:default'} <= set(ids)
    assert not any(i.startswith('antigravity') for i in ids) and len(ids) == len(set(ids))


@pytest.mark.parametrize('engine', ['codex', 'pi'])
def test_real_cli_sends_only_to_the_chosen_endpoint(world, monkeypatch, engine):
    if not shutil.which(engine) or not shutil.which('node'):
        pytest.skip('requires local ' + engine)
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(world.root / 'vault' / 'e2e.json'))
    monkeypatch.setenv('OPENAI_API_KEY', 'should-never-be-sent')
    monkeypatch.setattr('pi_extensions.provider_extension_args',
                        mock.Mock(side_effect=AssertionError('native config accessed')))
    import secrets
    key, seen = 'sk-fixture-' + secrets.token_hex(12), []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            seen.append((self.headers.get('Authorization') == 'Bearer ' + key, body['model'],
                         'material' in json.dumps(body)))
            msg = {'type': 'message', 'id': 'msg_1', 'role': 'assistant', 'status': 'completed',
                   'content': [{'type': 'output_text', 'text': 'managed-ok', 'annotations': []}]}
            resp = {'id': 'resp_1', 'object': 'response', 'model': body['model'], 'status': 'completed',
                    'output': [msg], 'usage': {'input_tokens': 20, 'output_tokens': 3, 'total_tokens': 23}}
            events = [{'type': 'response.created', 'response': {**resp, 'status': 'in_progress', 'output': []}},
                      {'type': 'response.output_item.added', 'output_index': 0, 'item': msg},
                      {'type': 'response.output_item.done', 'output_index': 0, 'item': msg},
                      {'type': 'response.completed', 'response': resp}]
            raw = ''.join('event: %s\ndata: %s\n\n' % (e['type'], json.dumps(e)) for e in events).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            registry = default_registry(world.root / 'e2e')
            route = registry.create_connection(
                alias='fixture', service_id='custom', engines=[engine], protocol='responses',
                models=['demo-model'], base_url='http://127.0.0.1:%d/v1' % server.server_port,
                secret=key, allow_loopback_http=True)['routes'][0]
            binding = {'engine': engine, 'conversation_id': 'adp_fixture', 'binding_id': 'bind_fixture'}
            saved = {'model_source': 'managed', 'billing': 'api',
                     'route_id': route['route_id'], 'route_epoch': 1}
            text, _usage = managed_text.generate(world.root / 'e2e', 'adp_fixture', binding, saved,
                                                 'material', 'system', 60, _RecapRun('adp_fixture', 1))
        finally:
            server.shutdown()
    assert text.strip() == 'managed-ok'
    assert seen == [(True, 'demo-model', True)]
