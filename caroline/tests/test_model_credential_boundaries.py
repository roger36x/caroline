"""No actual engine, account or user configuration is used in these checks."""
import io
import json
import secrets
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import credstore
import settings
from system import api

ROOT = Path(__file__).resolve().parents[2]


def request(body=None, *, local=False, site='same-origin'):
    data = json.dumps(body).encode()
    h = SimpleNamespace(headers={'Content-Length': str(len(data)), 'Sec-Fetch-Site': site},
                        rfile=io.BytesIO(data), _lan_local_request=lambda: local,
                        _send_json=lambda obj, code=200: (code, obj))
    return api.handle(h, '/workbench/settings', {}, 'GET' if body is None else 'PUT')


@pytest.mark.parametrize('local', [False, True])
def test_settings_return_presence_only(monkeypatch, local):
    import engines
    monkeypatch.setattr(engines, 'ENGINES', {k: engines.ENGINES[k] for k in ('claude', 'codex')})
    monkeypatch.setattr(settings, '_claude_subscription', lambda: None)
    monkeypatch.setattr(settings, '_codex_logged_in', lambda: False)
    monkeypatch.setattr(settings, '_wb_state_read', lambda: {})
    values = {name + '_' + part: secrets.token_hex(16) for name in ('ANTHROPIC', 'OPENAI')
              for part in ('API_KEY', 'BASE_URL')}
    monkeypatch.setattr(settings, '_secrets_read', lambda: values)
    code, result = request(local=local)
    assert code == 200
    assert not any(v in json.dumps(result) for v in values.values())
    for engine in ('claude', 'codex'):
        section = result[engine]
        assert 'api_key' not in section and 'base_url' not in section
        assert section['api_key_set'] and section['base_url_set']
        assert section['api_key_mask'] == credstore._mask_key('x') == '•' * 12
    assert result['claude']['unknown']
    assert not credstore._mask_key('')


@pytest.mark.parametrize('engine', ['claude', 'codex'])
@pytest.mark.parametrize('local', [False, True])
@pytest.mark.parametrize('patch', [{'api_key': None}, {'api_key': ''}, {'api_key': '•' * 12},
                                   {'api_key': 'fixture'}, {'base_url': 'https://example.invalid'}])
def test_legacy_sensitive_patch_has_no_side_effects(monkeypatch, engine, local, patch):
    update = Mock()
    monkeypatch.setattr(settings, '_wb_state_patch', update)
    monkeypatch.setattr(credstore, '_secrets_write', update)
    code, result = request({'ui': {'log_overlay': True}, engine: patch}, local=local)
    assert code == 403 and not result['ok']
    update.assert_not_called()


def test_ui_still_works_but_login_requires_local_request(monkeypatch):
    apply = Mock()
    monkeypatch.setattr(settings, '_wb_state_patch', apply)
    assert request({'ui': {'theme': 'light'}})[0] == 200
    apply.assert_called_once_with({'ui': {'theme': 'light'}})
    assert request([])[0] == 400
    monkeypatch.setattr(api, '_settings_apply', Mock(side_effect=AssertionError('must not launch')))
    for engine in ('claude', 'codex', 'antigravity'):
        assert request({'login': engine})[0] == 403
        assert request({'login': engine}, local=True, site='cross-site')[0] == 403


def test_no_secret_editor_in_web_settings():
    code = '\n'.join((ROOT/'frontend'/f'app-settings-{part}.js').read_text(encoding='utf-8')
                     for part in ('core', 'sections'))
    for old in ('keyField(', 'api_key:', 'base_url:', 's.claude.api_key)', 's.codex.api_key)', 'ckRow'):
        assert old not in code


def test_engine_credentials_are_opt_in_and_never_cross_providers(monkeypatch, tmp_path):
    from shepherd.codex_connector import CodexFamilyConnector
    config = tmp_path / 'fixture'
    marker = secrets.token_hex(16)
    config.write_text(f'export OPENAI_API_KEY="{marker}"\nANTHROPIC_API_KEY={marker}\n'
                      f'UNRELATED={marker}\nCAROLINE_SERVE_PORT=7876\nPATH=wrong\n', encoding='utf-8')
    monkeypatch.setattr(credstore, 'SECRETS_PATH', str(config))
    parent = {'HOME': str(tmp_path), 'PATH': 'keep', 'CAROLINE_HOST_CONTROL_TOKEN': marker,
              'UNRELATED': marker, 'OPENAI_BASE_URL': 'https://untrusted.invalid'}
    for name, expected in [('claude', 'ANTHROPIC_API_KEY'), ('codex', 'OPENAI_API_KEY'),
                           ('pi', None), ('freehand', None), ('antigravity', None), (None, None)]:
        env = credstore.secrets_env(parent, engine=name)
        assert {k for k, v in env.items() if v == marker} == ({expected} if expected else set())
        assert 'OPENAI_BASE_URL' not in env and env['PATH'] == 'keep'
    monkeypatch.setenv('UNRELATED', marker)
    child = CodexFamilyConnector._env('codex', str(tmp_path))
    assert 'UNRELATED' not in child and child['CODEX_HOME'] == str(tmp_path)
    assert {k for k, v in child.items() if v == marker} == {'OPENAI_API_KEY'}
    credstore.restrict_backend_environment(parent)
    credstore.load_startup_settings(parent)
    assert parent['CAROLINE_SERVE_PORT'] == '7876'
    assert {k for k, v in parent.items() if v == marker} == {'CAROLINE_HOST_CONTROL_TOKEN'}


@pytest.mark.parametrize('source', ['environment', 'file'])
def test_internal_domains_reach_the_pi_web_tools(tmp_path, source):
    # The web tools read this in the Pi process. Losing it silently disables the block.
    config = tmp_path / 'fixture'
    config.write_text('CAROLINE_INTERNAL_DOMAINS=corp.example\n' if source == 'file' else '', encoding='utf-8')
    host = {'CAROLINE_INTERNAL_DOMAINS': 'corp.example'} if source == 'environment' else {}
    credstore.restrict_backend_environment(host)
    credstore.load_startup_settings(host, config)
    facade = credstore.secrets_env(host, engine='shepherd')
    for parent in (host, facade):
        assert credstore.secrets_env(parent, engine='pi')['CAROLINE_INTERNAL_DOMAINS'] == 'corp.example'
        assert 'CAROLINE_INTERNAL_DOMAINS' not in credstore.secrets_env(parent, engine='antigravity')


def test_launcher_does_not_evaluate_credential_file(tmp_path):
    import shutil
    import subprocess
    bash = shutil.which('bash')
    if not bash:
        pytest.skip('POSIX launcher')
    launcher = (ROOT/'caroline/bin/caroline').read_text(encoding='utf-8')
    section = launcher[launcher.index('# Never source'):launcher.index('SCRIPT_DIR=')]
    config = tmp_path/'.config/caroline/env'
    config.parent.mkdir(parents=True)
    config.write_text('UNRELATED=$(touch unexpected)\n', encoding='utf-8')
    script = section + '\nbash -c \'test -z "${UNRELATED+x}${OPENAI_API_KEY+x}${CAROLINE_HOST_CONTROL_TOKEN+x}${CAROLINE_REMOTE_TOKEN+x}${CAROLINE_APP_CONTROL_HOST_TOKEN+x}"\'\n'
    proc = subprocess.run([bash, '-eu', '-c', script, 'launcher', 'ui'], cwd=tmp_path,
                          env={'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin',
                               'OPENAI_API_KEY': secrets.token_hex(16),
                               'CAROLINE_HOST_CONTROL_TOKEN': secrets.token_hex(16),
                               'CAROLINE_APP_CONTROL_HOST_TOKEN': secrets.token_hex(16),
                               'CAROLINE_REMOTE_TOKEN': secrets.token_hex(16)}, capture_output=True)
    assert proc.returncode == 0 and not (tmp_path/'unexpected').exists()


@pytest.mark.parametrize('source', ['ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_API_KEY'])
def test_explicit_claude_channel_never_reads_or_uses_subscription(monkeypatch, source):
    import claude_token
    monkeypatch.setattr(claude_token, 'read', Mock(side_effect=AssertionError('no native credential')))
    for original in ({}, {claude_token.ENV_NAME: secrets.token_hex(16)}):
        assert claude_token.ENV_NAME not in claude_token.apply({**original, source: 'fixture'})


def test_claude_auth_is_process_only(monkeypatch):
    import claude_token
    from shepherd.runners import claude_process_env
    marker = secrets.token_hex(16)
    monkeypatch.setenv('UNRELATED', marker)
    env = claude_process_env({claude_token.ENV_NAME: marker})
    assert {k for k, v in env.items() if v == marker} == {claude_token.ENV_NAME}
    folder = ROOT/'caroline/lib/shepherd'
    for name in ['runners.py', 'unified_runners.py', 'recap.py']:
        src = (folder/name).read_text(encoding='utf-8')
        for key in ("'env':runtime_env", "'env':clean_claude_parent_env", "'env': self.env", "'env':env,"):
            assert key not in src


@pytest.mark.parametrize('pi', [False, True])
def test_memory_keeps_channel_selection_in_host_only(monkeypatch, pi):
    from memory_engine import project_memory
    monkeypatch.setenv('MEMORY_ENGINE_PROJECT_MEMORY', 'off')
    monkeypatch.setenv('MEMORY_ENGINE_PI_MODELS', 'fixture/model')
    monkeypatch.setenv('MEMORY_ENGINE_CMD', 'fixture')
    monkeypatch.setenv('PI_CODING_AGENT_DIR', '/fixture/pi')
    monkeypatch.setenv('CAROLINE_HOST_CONTROL_TOKEN', secrets.token_hex(16))
    monkeypatch.setenv('CAROLINE_REMOTE_TOKEN', secrets.token_hex(16))
    monkeypatch.setenv('OPENAI_API_KEY', secrets.token_hex(16))
    import os
    host = dict(os.environ)
    credstore.restrict_backend_environment(host)
    assert host['MEMORY_ENGINE_PROJECT_MEMORY'] == 'off'
    assert host['MEMORY_ENGINE_PI_MODELS'] == 'fixture/model'
    assert host['MEMORY_ENGINE_CMD'] == 'fixture'
    child = project_memory._model_env(pi=pi)
    assert not any(k.startswith(('MEMORY_ENGINE_', 'CAROLINE_')) for k in child)
    assert 'OPENAI_API_KEY' not in child and child['PATH']
    assert ('PI_CODING_AGENT_DIR' in child) == pi


def test_facade_keeps_only_selected_engine_paths_after_dispatch():
    parent = {'FREEHAND_HOME': '/fixture/freehand', 'CODEX_HOME': '/fixture/codex',
              'PI_CODING_AGENT_DIR': '/fixture/pi', 'UNRELATED': 'not-forwarded'}
    facade = credstore.secrets_env(parent, engine='shepherd')
    assert 'UNRELATED' not in facade
    child = credstore.secrets_env(facade, engine='freehand')
    assert child == {'FREEHAND_HOME': '/fixture/freehand', 'PI_CODING_AGENT_DIR': '/fixture/pi'}
    assert credstore.secrets_env(facade, engine='pi') == {'PI_CODING_AGENT_DIR': '/fixture/pi'}


def test_remote_auth_frozen_without_child_inheritance(monkeypatch):
    import os
    import remote_auth
    monkeypatch.setattr(remote_auth, '_RUNTIME_TOKEN', None)
    marker = secrets.token_hex(16)
    monkeypatch.setenv(remote_auth.TOKEN_ENV, marker)
    remote_auth.load_runtime_token()
    assert remote_auth.token() == marker
    assert remote_auth.TOKEN_ENV not in os.environ


@pytest.mark.parametrize('engine', ['codex', 'claude'])
def test_native_launch_identity_and_gateway_preserved(monkeypatch, tmp_path, engine):
    monkeypatch.setattr(credstore, '_launch_values', {})
    monkeypatch.setattr(credstore, 'SECRETS_PATH', str(tmp_path / 'missing'))
    monkeypatch.setattr(settings, '_secrets_read', lambda: {})
    parent = {key: secrets.token_hex(18) for key in credstore._LAUNCH_KEYS}
    expected = {key: value for key, value in parent.items() if key in credstore._NATIVE_KEYS[engine]}
    credstore.capture_launch_credentials(parent)
    assert not parent
    for _ in range(2):  # normal and restored turn
        facade = credstore.secrets_env(parent, engine='shepherd')
        assert not facade
        if credstore.secrets_env(facade, engine=engine) != expected:
            pytest.fail('native engine credential source changed')
        for other in ('pi', 'freehand', 'antigravity', None):
            assert not credstore.secrets_env(parent, engine=other)
    key = 'ANTHROPIC_API_KEY' if engine == 'claude' else 'OPENAI_API_KEY'
    section = settings._gateway_section(('logged_in', lambda: True), key, key.replace('API_KEY', 'BASE_URL'))
    assert section['logged_in'] and section['api_key_set'] and section['base_url_set']
    if any(v in json.dumps(section) for v in expected.values()):
        pytest.fail('raw configuration reached settings')


def test_posix_launch_preserves_native_sources_but_not_in_helpers(tmp_path):
    import shutil
    import subprocess
    import sys
    bash = shutil.which('bash')
    if not bash or sys.platform == 'win32':
        pytest.skip('requires POSIX launcher')
    launcher = (ROOT/'caroline/bin/caroline').read_text(encoding='utf-8')
    preflight = launcher[launcher.index('# Never source'):launcher.index('SCRIPT_DIR=')]
    handoff = launcher[launcher.index('    # One-shot handoff'):launcher.index('    if [[ "${CAROLINE_NATIVE_LAUNCH:-}" != "1" ]] && command -v caffeinate')]
    probe = tmp_path / 'child.py'
    probe.write_text('''import os,sys,hashlib
import credstore
if any(k in os.environ for k in credstore._LAUNCH_KEYS): sys.exit(21)
if sys.argv[1] == 'preflight': sys.exit(0)
credstore.capture_launch_credentials(os.environ)
if 'CAROLINE_NATIVE_CREDENTIAL_PIPE' in os.environ: sys.exit(22)
try: os.fstat(9)
except OSError: pass
else: sys.exit(23)
for engine,keys in credstore._NATIVE_KEYS.items():
    native = credstore.secrets_env({},engine=engine)
    if set(native) != set(keys): sys.exit(24)
    for k,v in native.items():
        if hashlib.sha256(v.encode()).hexdigest() != expected[k]: sys.exit(25)
if credstore.secrets_env({},engine='pi'): sys.exit(26)
''', encoding='utf-8')
    import hashlib
    values = {name: secrets.token_hex(19) + ' *$() ;="' for name in credstore._LAUNCH_KEYS}
    digests = {k: hashlib.sha256(v.encode()).hexdigest() for k,v in values.items()}
    probe.write_text('expected = ' + repr(digests) + '\n' + probe.read_text(), encoding='utf-8')
    command = 'PYTHONPATH="$3" "$2" -B child.py '
    script = preflight + command + 'preflight\n' + handoff + command + 'backend\n'
    result = subprocess.run([bash, '-eu', '-c', script, 'launcher', 'ui', sys.executable,
                             str(ROOT / 'caroline/lib')], cwd=tmp_path, timeout=12,
                            env={'HOME':str(tmp_path), 'PATH':'/usr/bin:/bin', **values}, capture_output=True)
    if result.stdout or result.stderr or result.returncode:
        pytest.fail(f'one-shot handoff failed: status={result.returncode}, output={len(result.stdout)+len(result.stderr)} bytes')


def test_corrupt_launch_pipe_cannot_select_native_fallback(monkeypatch):
    monkeypatch.setattr(credstore, '_launch_values', {})
    with pytest.raises(RuntimeError, match='交接失败'):
        credstore.capture_launch_credentials({'CAROLINE_NATIVE_CREDENTIAL_PIPE': 'invalid'})


def test_existing_native_file_stays_unchanged_on_read(monkeypatch, tmp_path):
    monkeypatch.setattr(credstore, '_launch_values', {})
    file = tmp_path/'legacy'
    value = secrets.token_hex(20)
    file.write_text('export ANTHROPIC_AUTH_TOKEN="' + value + '"\n', encoding='utf-8')
    original = file.read_bytes()
    monkeypatch.setattr(credstore, 'SECRETS_PATH', str(file))
    monkeypatch.setattr(settings, '_secrets_read', credstore._secrets_read)
    state = settings._gateway_section(('subscription', lambda: None), 'ANTHROPIC_API_KEY', 'ANTHROPIC_BASE_URL')
    assert state['unknown'] and state['api_key_set'] and not state['base_url_set']
    assert not credstore.secrets_env({}, engine='codex')
    assert credstore.secrets_env({}, engine='claude').get('ANTHROPIC_AUTH_TOKEN') == value
    assert file.read_bytes() == original
