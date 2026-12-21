"""Upgrade fixtures use a private home, no login or provider requests."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import credstore
import model_migration as migration
from model_registry import ConflictError, RegistryError, default_registry


@pytest.fixture
def old(tmp_path, monkeypatch):
    home = tmp_path / 'user'
    folder = home / '.config/caroline'
    folder.mkdir(parents=True, mode=0o700)
    path = folder / 'env'
    data = home / '.local/share/caroline/data'
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    monkeypatch.setenv('CAROLINE_MODEL_SECRETS_PATH', str(folder/'fixture.json'))
    monkeypatch.setattr(credstore, 'SECRETS_PATH', str(path))
    monkeypatch.setattr(credstore, '_launch_values', {})
    monkeypatch.setattr('socket.create_connection', Mock(side_effect=AssertionError('unexpected network')))
    return SimpleNamespace(path=path, data=data, reg=default_registry(data), log=Mock(),
                           openai='sk-proj-' + secrets.token_hex(24),
                           anthropic='sk-ant-api03-' + secrets.token_hex(24))


def run(old, options=None):
    return migration.startup(old.data, lambda: {'engine_opts':options or {}}, old.log)


def test_upgrade_snapshot_idempotent_and_reversible(old):
    old.path.write_text(f'export OPENAI_API_KEY="{old.openai}"\nOPENAI_BASE_URL=https://api.openai.com/v1/\n'
                        f'ANTHROPIC_API_KEY={old.anthropic}\nANTHROPIC_MODEL=claude-sonnet-4-6\n')
    before = old.path.read_bytes()
    opts = {'codex':{'model':'gpt-5.4'}}
    assert run(old, opts) == []
    reg = old.reg
    records = reg.list_connections()
    assert len(records) == 2
    assert {r['native_source'] for r in records} == {'claude','codex'}
    assert all(r['status'] == 'active' and r['has_secret'] and not r['remote_allowed'] for r in records)
    assert not reg.public_catalog(remote=True)
    assert {r['model'] for r in reg.public_catalog()} == {'gpt-5.4','claude-sonnet-4-6'}
    assert len(reg.public_catalog()) == 5
    for r in reg.public_catalog():
        assert not r['verified']
        value = reg.resolve_execution(route_id=r['route_id'], route_epoch=1, engine=r['engine'])
        assert value['secret'] == (old.openai if r['service_id']=='openai' else old.anthropic)
    assert run(old, {'codex':{'model':'gpt-5.5'}}) == []
    assert reg.list_connections() == records
    with reg._tx() as db:
        assert db.execute('SELECT count(*) FROM defaults').fetchone()[0] == 0
    for secret in [old.openai,old.anthropic]:
        assert secret.encode() not in reg.path.read_bytes()
        assert secret not in json.dumps([records,reg.import_report()]) + str(old.log.call_args_list)
    for r in records:
        reg.set_status(r['connection_id'], 'removed', expected_revision=1)
    assert not reg.list_connections()
    assert run(old, opts) == []
    assert not reg.public_catalog() and not reg.list_connections()
    assert all(not x['has_secret'] for x in reg.list_connections(include_removed=True))
    assert old.path.read_bytes() == before
    assert credstore.secrets_env({}, engine='codex')['OPENAI_API_KEY'] == old.openai
    assert credstore.secrets_env({}, engine='claude')['ANTHROPIC_API_KEY'] == old.anthropic


def test_missing_model_stays_paused_until_explicitly_completed(old):
    old.path.write_text('OPENAI_API_KEY=' + old.openai)
    run(old, {'codex':{'model':'auto'}})
    row, = old.reg.list_connections()
    assert row['status'] == 'paused' and not row['models'] and not old.reg.public_catalog()
    assert old.reg.import_report()[0]['state'] == 'needsModel'
    with pytest.raises(RegistryError):
        old.reg.set_status(row['connection_id'], 'active', expected_revision=1)
    old.reg.update_connection(row['connection_id'], expected_revision=1, models=['gpt-5.4'], status='active')
    assert len(old.reg.public_catalog()) == 3 and old.reg.import_report()[0]['state'] == 'imported'
    assert not old.reg.public_catalog(remote=True)
    assert run(old) == []
    with pytest.raises(RegistryError):
        old.reg.create_connection(alias='invalid', service_id='openai', engines=['pi'], protocol='responses', models=[])


def test_native_login_env_and_alternate_data_home_not_persisted(old):
    credstore._launch_values['OPENAI_API_KEY'] = old.openai
    assert run(old) == []
    old.path.write_text('ANTHROPIC_AUTH_TOKEN=' + old.anthropic)
    assert run(old)[0]['state'] == 'manual'
    assert not old.reg.list_connections() and not old.reg.secrets.path.exists()
    old.path.write_text('OPENAI_API_KEY=' + old.openai)
    other = old.data.parent/'other'
    assert migration.startup(other, Mock(side_effect=AssertionError()),old.log) == []
    assert not other.exists()


@pytest.mark.parametrize('kind', ['duplicate','mixed','split','auth_only','insecure','malformed','masked','copy','private'])
def test_never_guess_ambiguous_recipient_or_token(old, kind):
    value = 'OPENAI_API_KEY=' + old.openai
    if kind == 'duplicate': value += '\n' + value
    if kind == 'split': credstore._launch_values['OPENAI_BASE_URL'] = 'https://elsewhere.example/v1'
    if kind == 'mixed': value = 'ANTHROPIC_API_KEY=' + old.anthropic + '\nANTHROPIC_AUTH_TOKEN=' + old.openai
    if kind == 'auth_only': value = 'ANTHROPIC_AUTH_TOKEN=' + old.anthropic
    if kind == 'insecure': value += '\nOPENAI_BASE_URL=http://gateway.example'
    if kind == 'private': value += '\nOPENAI_BASE_URL=https://192.168.0.5/v1'
    if kind == 'malformed': value += '\nOPENAI_BASE_URL=https://api.openai.com/v1?secret=' + old.openai
    if kind == 'masked': value = 'OPENAI_API_KEY=${API_KEY}'
    if kind == 'copy': value += '\nANTHROPIC_API_KEY=' + old.openai
    old.path.write_text(value)
    report = run(old)
    assert report and all(x['state']=='manual' for x in report)
    assert not old.reg.list_connections()
    assert not old.reg.secrets.path.exists()
    assert old.openai not in str(report) and old.anthropic not in str(report)


def test_import_concurrency_preexisting_connection_and_failure_preserve_native(old):
    old.path.write_text(f'OPENAI_API_KEY={old.openai}\nANTHROPIC_API_KEY={old.anthropic}')
    old.reg.create_connection(alias='original',service_id='openai',models=['fixture'],
        engines=['codex'],protocol='responses',secret=old.openai)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _:run(old),range(8)))
    assert all(r==[{'state':'existing','source':'codex','service':'openai'}] for r in results)
    assert len(old.reg.list_connections()) == 2
    assert len(json.loads(old.reg.secrets.path.read_text())) == 2
    assert old.reg.list_connections()[0]['alias'] == 'original'
    assert old.openai not in str(old.log.call_args_list)


def test_corrupt_destination_is_not_reset(old):
    old.path.write_text('OPENAI_API_KEY=' + old.openai)
    old.reg.secrets.path.write_text('broken')
    assert run(old)[0]['state'] == 'failed'
    assert old.reg.secrets.path.read_text() == 'broken' and old.log.called
    assert old.openai not in str(old.log.call_args_list)
    assert not old.reg.list_connections() and not old.reg.imported_sources()


def test_gateway_confirmation_local_exact_address_only(old, monkeypatch):
    import deskcfg
    from system import api
    monkeypatch.setattr(deskcfg, 'DATA_HOME', str(old.data))
    endpoint = 'https://customer.example/api/v1'
    old.path.write_text(f'OPENAI_API_KEY={old.openai}\nOPENAI_BASE_URL={endpoint}')
    report = run(old)
    assert report == [{'state':'review', 'source':'codex', 'service':'custom'}]
    assert not old.reg.list_connections()
    request = dict(service_id='custom', protocol='responses', alias='gateway', models=['example'],
                   native_import=True, source='codex', engines=['codex'], base_url=endpoint)
    def call(body, local=True, header=True, path='connections'):
        raw = json.dumps(body).encode()
        headers = {'Content-Length':str(len(raw))}
        if header: headers['X-Caroline-Settings'] = '1'
        h = SimpleNamespace(_lan_local_request=lambda:local, headers=headers, rfile=BytesIO(raw),
            _native_import_report=report, _send_json=lambda msg,status=200:(status,msg))
        return api.handle(h, '/workbench/model-services/'+path,'service_id=custom', 'POST' if body else 'GET')
    assert 'native_imports' not in call(None,False,path='catalog')[1]
    assert call(None)[1]['native_imports'] == report
    assert call(request,False)[0] == call(request,header=False)[0] == 403
    assert call(request)[0] == 409  # no preview
    request['preview'] = call(None)[1]['gateway_reviews'][0]['preview']
    old.path.write_text(old.path.read_text().replace(old.openai, secrets.token_hex(25)))
    assert call(request)[0] == 409  # same address, changed identity
    request['preview'] = call(None)[1]['gateway_reviews'][0]['preview']
    assert call(dict(request, base_url='https://other.example/v1'))[0]==409
    assert call(dict(request, remote_allowed=True))[0]==400
    assert not old.reg.list_connections()
    status, body = call(request)
    assert status == 201 and old.openai not in str(body)
    assert call(request)[0] == 409
    row, = old.reg.list_connections()
    assert row['base_url']==endpoint and row['has_secret'] and row['engines']==['codex']
    assert not old.reg.public_catalog(remote=True)
    assert call(None)[1]['native_imports'][0]['state']=='imported'
    with pytest.raises(ConflictError):
        old.reg.update_connection(row['connection_id'], expected_revision=1,base_url='https://other.example')
    assert run(old) == []
