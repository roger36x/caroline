"""No live CLI, external requests or enterprise identity needed."""
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

import pi_extensions
import settings
from engine_adapters.pi import PiAdapter
from engine_adapters.freehand import FreehandAdapter
from system import api


PROVIDER = 'test-company'
ENTRY = {'id':PROVIDER + '/first', 'provider':PROVIDER, 'name':'Example', 'model':'first'}


@pytest.fixture
def probe(tmp_path, monkeypatch):
    import deskcfg
    monkeypatch.setattr(deskcfg, 'DATA_HOME', str(tmp_path))
    monkeypatch.setattr(pi_extensions, 'ENTERPRISE_PROVIDERS',
                        {PROVIDER:('Example Inc.', 'test-cli', 'DEMO_ON', 'example.ts')})
    monkeypatch.setattr(pi_extensions, 'sys', SimpleNamespace(platform='darwin'))
    monkeypatch.setattr(pi_extensions, 'local_provider_extensions', lambda:([], []))
    monkeypatch.setattr(settings, '_PI_PROBE_CACHE', {'at':1, 'value':{
        'models':[ENTRY, dict(ENTRY), {'provider':'alien','id':'alien/first','name':'secret'}],
        'enterprise':{PROVIDER:'ready'}}})
    run = Mock(side_effect=AssertionError('must not execute a provider without a refresh'))
    monkeypatch.setattr(settings, '_pi_probe_refresh', run)
    monkeypatch.setattr(settings, '_pi_env', lambda:{})
    monkeypatch.setattr(settings, '_pi_installed', lambda:True)
    return run


def test_projection_is_read_only_not_a_new_account(probe):
    service, = settings.enterprise_catalog()
    assert service['models'] == ['Example'] and service['status']=='cached'
    assert service['engines']==['pi','freehand','claude','codex']
    assert settings.enterprise_catalog('codex') == [service]
    assert 'secret' not in json.dumps(service)
    assert settings.enterprise_catalog('freehand')==settings.enterprise_catalog('pi')
    probe.assert_not_called()


def test_native_ids_preserved_and_local_overrides_not_claimed(probe, monkeypatch):
    monkeypatch.setattr(settings,'_pi_model_catalog',lambda:[ENTRY])
    monkeypatch.setattr(settings,'_pi_current_model',lambda:ENTRY['id'])
    monkeypatch.setattr('shepherd.pi_connector.pi_sdk_root', lambda:'test')
    monkeypatch.setattr('shutil.which',lambda _: 'test')
    item, = PiAdapter.model_options()
    assert item['id']==ENTRY['id'] and item['providerLabel']=='Example Inc.'
    assert item['sourceKind']=='enterprise'
    other, = FreehandAdapter._pi_models({'models':[]})
    assert other['id']=='pi/'+ENTRY['id'] and other['sourceKind']=='enterprise'
    assert other['providerLabel'] == item['providerLabel']
    monkeypatch.setenv('DEMO_ON','0')
    assert not settings.enterprise_catalog(refresh=True)
    monkeypatch.delenv('DEMO_ON')
    monkeypatch.setattr(pi_extensions, 'local_provider_extensions', lambda:(['/tmp/example.ts'],[]))
    assert not settings.enterprise_catalog() and 'sourceKind' not in PiAdapter.model_options()[0]
    probe.assert_not_called()


@pytest.mark.parametrize('status', ['ready','empty','missing','login','denied','unavailable'])
def test_status_protocol_accepts_only_known_provider_and_enum(probe, monkeypatch, status):
    result = SimpleNamespace(stdout=json.dumps({'type':'response','command':'get_available_models',
        'success':True,'data':{'models':[{**ENTRY,'id':'first'}]}}),returncode=0,
        stderr=f'CAROLINE_CATALOG:alien:ready\nCAROLINE_CATALOG:{PROVIDER}:{status}\n'
               f'CAROLINE_CATALOG:{PROVIDER}:private-value\nother diagnostic')
    monkeypatch.setattr(settings.subprocess,'run',lambda *a,**kw:result)
    parsed = settings._pi_probe_once([], '', {}, 1)
    assert parsed['enterprise'] == {PROVIDER:status}
    assert 'private' not in str(parsed)
    probe.side_effect=None; probe.return_value=parsed
    row, = settings.enterprise_catalog(refresh=True)
    assert row['status']==status
    if status in ('missing','denied','login','empty'):
        assert not row['models']
    probe.assert_called_once_with({}, None, keep_previous=False)


def test_missing_pi_is_reported_without_a_probe(probe, monkeypatch):
    monkeypatch.setattr(settings, '_pi_installed', lambda:False)
    for refresh in (False, True):
        row, = settings.enterprise_catalog(refresh=refresh)
        assert row['status']=='no_pi' and not row['models']
    probe.assert_not_called()


def test_provider_receipt_counts_as_sign_in(probe, monkeypatch):
    checks = Mock(return_value=False)
    monkeypatch.setattr(settings, '_pi_auth_ready', checks)
    monkeypatch.setattr(settings, '_PI_CRED_CACHE', {'at':0, 'value':None})
    for status, expected in (('ready', True), ('login', False)):
        monkeypatch.setattr(settings, '_pi_probe', lambda: {'models':[ENTRY], 'enterprise':{PROVIDER:status}})
        assert settings._pi_credentials_refresh(1)['logged_in'] is expected
    checks.assert_not_called()  # the native CLI does not know this provider


def test_auth_not_inferred_from_cache_or_missing_receipt(probe):
    probe.side_effect=None
    for response in ({'unknown':True, 'models':[]}, {'models':[ENTRY]},
                     {'models':[], 'enterprise':{PROVIDER:'ready'}}):
        probe.return_value=response
        assert settings.enterprise_catalog(refresh=True)[0]['status']=='unavailable'


def test_refresh_local_only_and_enterprise_is_not_api_route(probe):
    path='/workbench/model-services/enterprise/refresh'
    assert api.owns(path, 'POST')
    def request(local=True, method='POST', target=path, **headers):
        h=SimpleNamespace(_lan_local_request=lambda:local,headers=headers,
                          _send_json=lambda body,status=200:(status,body))
        return api.handle(h,target,'',method)
    auth={'X-Caroline-Settings':'1'}
    assert request(False, **auth)[0]==403
    assert request(**auth, **{'Sec-Fetch-Site':'cross-site'})[0]==403
    assert request(**auth, **{'Content-Length':'12'})[0]==400
    assert request()[0]==403 and request(method='GET')[0]==405
    catalog='/workbench/model-services/catalog'
    assert 'enterprise' not in request(False,'GET',catalog)[1]
    summary=request(True,'GET',catalog)[1]
    assert not summary['routes'] and len(summary['enterprise'])==1
    probe.assert_not_called()
    probe.side_effect=None; probe.return_value={'models':[ENTRY],'enterprise':{PROVIDER:'ready'}}
    assert request(**auth)[1]['enterprise'][0]['status']=='ready'
    probe.assert_called_once()


@pytest.mark.skipif(not hasattr(os, 'O_NOFOLLOW'), reason='POSIX extension checks')
def test_local_catalog_survives_extension_updates_and_checks_access_on_use(tmp_path, monkeypatch):
    monkeypatch.setenv('CAROLINE_DATA_HOME', str(tmp_path))
    root = pi_extensions.local_provider_dir()
    root.mkdir(mode=0o700)
    path = root / 'example.ts'
    path.write_text('// first version')
    path.chmod(0o600)
    monkeypatch.setattr(pi_extensions, 'ENTERPRISE_PROVIDERS', {})
    monkeypatch.setattr(pi_extensions, 'LOCAL_ENTERPRISE_PROVIDERS',
                        {PROVIDER:(path.name, 'test-cli')})
    models = [ENTRY, dict(ENTRY, id=PROVIDER + '/second', name='Second')]
    probe = {'models':models, 'enterprise':{PROVIDER:'ready'}}
    monkeypatch.setattr(settings, '_PI_PROBE_CACHE', {'at':1, 'value':probe})
    monkeypatch.setattr(settings, '_pi_env', lambda:{})
    monkeypatch.setattr(settings, '_pi_installed', lambda:True)
    monkeypatch.setattr(settings, '_pi_probe_refresh', lambda *a, **k:probe)
    monkeypatch.setattr(settings, '_pi_model_catalog', lambda:models)
    monkeypatch.setattr(settings, '_pi_current_model', lambda:ENTRY['id'])
    monkeypatch.setattr('shepherd.pi_connector.pi_sdk_root', lambda:'test')
    monkeypatch.setattr('shutil.which', lambda _:'test')
    for refresh in (False, True):
        service, = settings.enterprise_catalog(refresh=refresh)
        assert service['models'] == ['Example', 'Second']
        assert service['status'] == 'on_request' and service['engines'] == ['pi', 'freehand', 'claude', 'codex']
    assert settings.enterprise_catalog('claude') == settings.enterprise_catalog('codex')
    native = PiAdapter.model_options()
    forwarded = FreehandAdapter._pi_models({'models':[]})
    assert all(m.get('sourceKind') == 'enterprise' for m in native + forwarded)
    assert [m['id'] for m in forwarded] == ['pi/' + m['id'] for m in models]
    assert [m['providerLabel'] for m in forwarded] == [PROVIDER, PROVIDER]
    assert PiAdapter.provider_label('openai-codex') == 'OpenAI Codex'
    monkeypatch.setattr(settings, '_pi_probe_refresh', lambda *a, **k:{'unknown':True})
    assert settings.enterprise_catalog(refresh=True)[0]['status'] == 'unavailable'
    path.chmod(0o666)
    assert not settings.enterprise_catalog()
    path.chmod(0o600)
    path.write_text('// updated by its owner')
    assert settings.enterprise_catalog('claude')[0]['status'] == 'on_request'
    assert all(m.get('sourceKind') == 'enterprise' for m in PiAdapter.model_options())
    real = root / 'elsewhere'
    path.rename(real)
    path.symlink_to(real)
    assert not pi_extensions.enterprise_providers()
    path.unlink()
    real.rename(root / 'other.ts')
    assert not pi_extensions.enterprise_providers()
    assert all('sourceKind' not in m for m in PiAdapter.model_options())


@pytest.mark.parametrize('second, calls', [('listed', 2), ('unknown', 2)])
def test_ready_provider_without_models_is_checked_once_more(monkeypatch, tmp_path, second, calls):
    """Pi can start with an empty list although the extension reported ready."""
    empty = {'models':[], 'current_model':'unknown/unknown', 'thinking':'low', 'unknown':False,
             'enterprise':{PROVIDER:'ready'}}
    good = {**empty, 'models':[ENTRY], 'current_model':ENTRY['id']}
    answers = [empty, good if second == 'listed' else {**empty, 'unknown':True}, good]
    once, log = Mock(side_effect=answers), Mock()
    monkeypatch.setattr(settings, '_pi_probe_once', once)
    monkeypatch.setattr(settings, '_pi_probe_log', log)
    monkeypatch.setattr(settings, '_pi_catalog_path', lambda: str(tmp_path / 'c.json'))
    monkeypatch.setattr(settings, '_PI_PROBE_CACHE', {'at':0, 'value':None})
    got = settings._pi_probe_refresh({}, None, keep_previous=False)
    assert once.call_count == calls and log.call_count == 1
    assert got == (good if second == 'listed' else empty)
    if second == 'listed':
        once.side_effect = [good]
        settings._pi_probe_refresh({}, None)
        assert once.call_count == calls + 1   # a normal answer is never probed twice


@pytest.mark.parametrize('second, expected', [('good', 'good'), ('empty', 'first'), ('unknown', 'first')])
def test_listed_models_without_a_current_one_are_checked_once_more(monkeypatch, tmp_path, second, expected):
    """A busy computer lets Pi pick its default before the providers are ready."""
    first = {'models':[ENTRY], 'current_model':'unknown/unknown', 'thinking':'low', 'unknown':False,
             'enterprise':{PROVIDER:'ready'}}
    answers = {'first':first, 'good':{**first, 'current_model':ENTRY['id']},
               'empty':{**first, 'models':[]}, 'unknown':{**first, 'models':[], 'unknown':True}}
    once, log = Mock(side_effect=[first, answers[second]]), Mock()
    monkeypatch.setattr(settings, '_pi_probe_once', once)
    monkeypatch.setattr(settings, '_pi_probe_log', log)
    monkeypatch.setattr(settings, '_pi_catalog_path', lambda: str(tmp_path / 'c.json'))
    monkeypatch.setattr(settings, '_PI_PROBE_CACHE', {'at':0, 'value':None})
    assert settings._pi_probe_refresh({}, None, keep_previous=False) == answers[expected]
    assert once.call_count == 2 and log.call_count == 1
