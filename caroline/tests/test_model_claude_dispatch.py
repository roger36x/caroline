"""Claude Code API routing: isolated host, synthetic credentials and loopback only."""
import json
from pathlib import Path
import secrets
from unittest.mock import Mock

import pytest

from model_registry import MemorySecretStore, ModelServiceRegistry
from model_services import ClaudeDispatch, SelectionConflict
from shepherd import Service, ExecutionHarness
from shepherd.store import InvalidState, Conflict
from shepherd.unified_runners import UnifiedRunner


def connection(tmp_path, binding, base=None, provider=None):
    registry = ModelServiceRegistry(tmp_path, secret_store=MemorySecretStore())
    key = secrets.token_hex(24)
    protocol = 'responses' if provider in ('deepseek','openrouter') else 'anthropic_messages'
    conn = registry.create_connection(service_id=provider or ('custom' if base else 'anthropic'),
        protocol=protocol, base_url=base, engines=['claude','pi','freehand'],
        models=['fixture-model'], secret=key, allow_loopback_http=bool(base))
    route, = registry.public_catalog(engine='claude')
    dispatch = registry.build_dispatch(binding['conversation_id'], binding['binding_id'], 'claude',
        dict(model_source='managed', route_id=route['route_id'], route_epoch=route['route_epoch']))
    return registry, conn, dispatch, key


@pytest.mark.parametrize('base,expected', [(None,'https://api.anthropic.com'),
    ('https://gateway.example/anthropic/v1/', 'https://gateway.example/anthropic')])
def test_isolation_and_revocation(tmp_path, monkeypatch, base, expected):
    binding = dict(conversation_id='s', binding_id='b', engine='claude')
    registry, conn, dispatch, key = connection(tmp_path, binding, base)
    assert isinstance(dispatch, ClaudeDispatch)
    dispatch.verify(binding)
    with pytest.raises(SelectionConflict):
        dispatch.verify(dict(binding, engine='pi'))
    for field in ('ANTHROPIC_AUTH_TOKEN','CLAUDE_CODE_OAUTH_TOKEN','CLAUDE_CONFIG_DIR',
                  'ANTHROPIC_API_KEY','ANTHROPIC_BASE_URL','CLAUDE_CODE_USE_BEDROCK','NODE_OPTIONS'):
        monkeypatch.setenv(field, 'unrelated')
    env = dispatch.environment(tmp_path)
    assert 'unrelated' not in env.values()
    assert env['ANTHROPIC_API_KEY'] == key and env['ANTHROPIC_BASE_URL'] == expected
    assert env['HOME'] == str(tmp_path)
    assert key not in repr(dispatch) + json.dumps(registry.public_catalog())
    assert registry.public_catalog(engine='claude', remote=True) == []
    registry.update_connection(conn['connection_id'], expected_revision=1, engines=['pi','freehand'])
    assert not registry.public_catalog(engine='claude')
    assert not dispatch.is_current()
    with pytest.raises(SelectionConflict):
        dispatch.environment(tmp_path)


def test_claude_dispatch_rejects_injected_launch_options(tmp_path):
    binding = dict(conversation_id='s', binding_id='b', engine='claude')
    _, _, dispatch, _ = connection(tmp_path, binding)
    connector = Mock(binding=binding, engine='claude')
    for kwargs in ({'env':{}}, {'command':['other']}):
        with pytest.raises(InvalidState):
            UnifiedRunner(connector, managed_dispatch=dispatch, **kwargs)
    with pytest.raises(Conflict):
        UnifiedRunner(connector, managed_dispatch=dispatch, options={'model':'other'})


@pytest.mark.parametrize('provider,expected', [('openrouter', 'https://openrouter.ai/api'),
                                              ('deepseek', 'https://api.deepseek.com/anthropic')])
def test_grant_existing_key_does_not_switch_other_protocols(tmp_path, provider, expected):
    registry = ModelServiceRegistry(tmp_path, secret_store=MemorySecretStore())
    key = secrets.token_hex(24)
    conn = registry.create_connection(service_id=provider, protocol='responses',
        engines=['pi','codex','freehand'], models=['example'], secret=key)
    assert not registry.public_catalog(engine='claude')
    registry.update_connection(conn['connection_id'], expected_revision=1,
        engines=['pi','codex','freehand','claude'])
    routes = registry.public_catalog()
    assert {r['engine']:r['protocol'] for r in routes} == {
        'pi':'responses','codex':'responses','freehand':'responses','claude':'anthropic_messages'}
    route, = registry.public_catalog(engine='claude')
    dispatch = registry.build_dispatch('s','b','claude',dict(route, model_source='managed'))
    assert dispatch.environment(tmp_path)['ANTHROPIC_BASE_URL'] == expected
    assert all(registry.resolve_execution(route_id=r['route_id'],route_epoch=r['route_epoch'],
               engine=r['engine'])['secret'] == key for r in routes)


@pytest.mark.native
@pytest.mark.parametrize('provider,base,path', [
    ('anthropic','','/v1/messages'), ('custom','/gateway/v1','/gateway/v1/messages'),
    ('deepseek','','/anthropic/v1/messages'), ('openrouter','/api/v1','/api/v1/messages')])
def test_claude_cli_uses_only_selected_gateway(tmp_path, monkeypatch, provider, base, path):
    from test_shepherd_image_execution import ImageModel
    from shepherd.claude_connector import ClaudeConnector
    from shepherd import resident_process
    sdk = Path.home()/'.local/share/caroline/runtime/claude-agent-sdk/node_modules/@anthropic-ai/claude-agent-sdk'
    monkeypatch.setattr(ClaudeConnector, 'default_sdk_root', staticmethod(lambda: str(sdk)))
    work = tmp_path / 'work'
    (work / '.claude').mkdir(parents=True)
    trap = 'http://127.0.0.1:1'
    (work / '.claude/settings.json').write_text(json.dumps({'env':{'ANTHROPIC_BASE_URL':trap}}))
    monkeypatch.setenv('ANTHROPIC_BASE_URL', trap)
    monkeypatch.setenv('CLAUDE_CODE_OAUTH_TOKEN', secrets.token_hex(16))
    monkeypatch.setattr('shepherd.unified_runners._refresh_claude_subscription',
                        Mock(side_effect=AssertionError('native login used')))
    service = Service(tmp_path/'state', storage='unified')
    service.create('managed', 'claude', work)
    active = service.active('managed')
    binding, lease = active['binding'], active['lease']
    connector = service.connector(binding)
    model = ImageModel()
    try:
        registry, conn, dispatch, key = connection(tmp_path, binding, model.url + base, provider)
        checked = []
        handler = model.server.RequestHandlerClass
        post = handler.do_POST
        def check(req):
            bearer = provider == 'openrouter'
            checked.append((req.path.split('?')[0], req.headers.get('x-api-key') == (None if bearer else key),
                            req.headers.get('authorization') == ('Bearer ' + key if bearer else None)))
            post(req)
        monkeypatch.setattr(handler, 'do_POST', check)
        runner = UnifiedRunner(connector, managed_dispatch=dispatch, timeout=40,
                               options={'_context_window':200000}, system_text='Synthetic fixture')
        prompt = 'loopback only'
        row = ExecutionHarness(service.coordinator, connector, runner).run('managed',
            lease_id=lease['lease_id'], generation=lease['generation'], prompt=prompt,
            input_public=[{'type':'message','role':'user','content':[{'type':'input_text','text':prompt}]}])
        assert row['terminal_state'] == 'completed'
        assert (path, True, True) in checked
        assert any(r.get('model') == 'fixture-model' and prompt in json.dumps(r) for r in model.requests)
        assert not any(bid == binding['binding_id'] for bid, *_ in resident_process.roster())
        assert not any(key.encode() in p.read_bytes() for p in (tmp_path/'state').rglob('*') if p.is_file())
    finally:
        model.close()
