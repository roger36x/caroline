"""Offline acceptance must boot the real payload, without user state or engines."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from unittest.mock import Mock, patch

import pytest
from provision import install_check
from shepherd import capabilities, cli

ROOT = Path(__file__).resolve().parents[2]


def test_environment_is_whitelisted_not_credential_blacklisted(tmp_path, monkeypatch):
    monkeypatch.setenv('UNEXPECTED_PROVIDER_SECRET', 'never-copy')
    monkeypatch.setenv('CAROLINE_APP_CONTROL_HOST_TOKEN', 'never-copy')
    monkeypatch.setenv('CAROLINE_NATIVE_WRITER_SESSION_ID', 'never-copy')
    monkeypatch.setenv('PYTHONPATH', '/user/overrides')
    monkeypatch.setenv('CAROLINE_RUNTIME_PATH', '/user/engines')
    env = install_check.isolated_env(ROOT, tmp_path)
    for name in ('UNEXPECTED_PROVIDER_SECRET', 'CAROLINE_APP_CONTROL_HOST_TOKEN',
                 'CAROLINE_NATIVE_WRITER_SESSION_ID', 'CAROLINE_RUNTIME_PATH'):
        assert name not in env
    assert env['PYTHONPATH'] == str(ROOT / 'caroline/lib')
    assert env['HOME'] == str(tmp_path / 'home')
    assert env['CAROLINE_DATA_HOME'] == str(tmp_path / 'data')
    assert env['CAROLINE_INSTALL_CHECK'] == '1'
    assert '/user/engines' not in env['PATH']


def test_real_backend_boot_probe_frontend_and_shepherd_status():
    report = install_check.check(ROOT)
    assert report['ok'], report
    assert report['checks'] == {
        'python_packages': 'passed', 'backend_probe': 'passed',
        'frontend_entry': 'passed', 'session_creation_offline': 'passed',
        'shepherd_initialization_offline': 'passed', 'shepherd_status_offline': 'passed'}
    assert report['model_requests'] == 'not_run'
    assert report['mode'] == 'isolated-offline'


def test_session_creation_failure_rejects_an_otherwise_ready_backend(monkeypatch):
    original = install_check._get

    def fail_create(opener, url, timeout):
        if isinstance(url, install_check.urllib.request.Request) and url.get_method() == 'POST':
            raise RuntimeError('session index commit failed')
        return original(opener, url, timeout)

    monkeypatch.setattr(install_check, '_get', fail_create)
    report = install_check.check(ROOT)
    assert not report['ok']
    assert report['checks']['backend_probe'] == 'passed'
    assert report['checks']['frontend_entry'] == 'passed'
    assert 'session_creation_offline' not in report['checks']
    assert 'session index commit failed' in report['error']
    assert report['model_requests'] == 'not_run'


def test_shepherd_initialization_failure_rejects_an_otherwise_ready_backend(monkeypatch):
    original = install_check.subprocess.run

    def fail_initialize(argv, **kwargs):
        if argv[1:3] == ['-X', 'utf8=0']:
            return subprocess.CompletedProcess(argv, 1, '', 'UnicodeDecodeError')
        return original(argv, **kwargs)

    monkeypatch.setattr(install_check.subprocess, 'run', fail_initialize)
    report = install_check.check(ROOT)
    assert not report['ok']
    assert report['checks']['session_creation_offline'] == 'passed'
    assert 'shepherd_initialization_offline' not in report['checks']
    assert 'Shepherd offline runner initialization failed' in report['error']
    assert report['model_requests'] == 'not_run'


def _payload(tmp_path, backend):
    (tmp_path / 'caroline/lib').mkdir(parents=True)
    (tmp_path / 'frontend').mkdir()
    (tmp_path / 'frontend/index.html').write_text('<!doctype html>')
    (tmp_path / 'caroline/lib/ui_server.py').write_text(backend)
    return tmp_path


def test_offline_shepherd_status_never_runs_engine_protocol_probes(capsys):
    with patch.object(capabilities.ClaudeConnector, 'availability') as claude, \
            patch.object(capabilities.PiConnector, 'availability') as pi, \
            patch.object(capabilities.CodexFamilyConnector, 'availability') as codex:
        assert cli.main(['status', '--offline']) == 0
    for probe in (claude, pi, codex):
        probe.assert_not_called()
    matrix = json.loads(capsys.readouterr().out)['connectors']
    assert set(matrix) == {'claude', 'codex', 'pi'}
    assert all(row['availability']['reason'] == 'not_checked' and not row['enabled']
               for row in matrix.values())


def test_missing_import_fails_acceptance_instead_of_passing_unit_count(tmp_path):
    root = _payload(tmp_path, 'import nonexistent_removed_delivery_module\n')
    report = install_check.check(root, timeout=3)
    assert not report['ok']
    assert 'ModuleNotFoundError' in report['error']
    assert 'nonexistent_removed_delivery_module' in report['error']
    assert report['checks'] == {'python_packages': 'passed'}


def test_missing_python_packages_fails_before_backend_spawn(monkeypatch):
    monkeypatch.setattr(install_check.importlib.util, 'find_spec', lambda name: None)
    spawn = Mock()
    monkeypatch.setattr(install_check.subprocess, 'Popen', spawn)
    report = install_check.check(ROOT)
    assert not report['ok'] and 'PyYAML' in report['error']
    spawn.assert_not_called()


def test_missing_pillow_fails_before_backend_spawn(monkeypatch):
    original = install_check.importlib.util.find_spec
    monkeypatch.setattr(install_check.importlib.util, 'find_spec',
                        lambda name: None if name == 'PIL' else original(name))
    spawn = Mock()
    monkeypatch.setattr(install_check.subprocess, 'Popen', spawn)
    report = install_check.check(ROOT)
    assert not report['ok'] and 'Pillow' in report['error']
    spawn.assert_not_called()


def test_incomplete_payload_is_rejected_before_spawn(tmp_path, monkeypatch):
    spawn = Mock()
    monkeypatch.setattr(install_check.subprocess, 'Popen', spawn)
    report = install_check.check(tmp_path)
    assert not report['ok'] and 'Incomplete payload' in report['error']
    spawn.assert_not_called()


def test_never_accepts_another_backends_probe_identity(monkeypatch):
    monkeypatch.setattr(install_check, '_get', lambda *args: json.dumps({
        'desk': True, 'pid': -1, 'boot_id': 'unrelated'}).encode())
    report = install_check.check(ROOT)
    assert not report['ok'] and 'identity mismatch' in report['error']


def test_startup_timeout_terminates_only_owned_child(tmp_path):
    root = _payload(tmp_path, 'import time\ntime.sleep(60)\n')
    report = install_check.check(root, timeout=0.1)
    assert not report['ok'] and 'timed out' in report['error']
    assert report['duration_s'] < 8


@pytest.mark.skipif(os.name == 'nt', reason='POSIX SIGTERM/SIGINT 转交契约；Windows 使用宿主事件')
@pytest.mark.parametrize('termination', [signal.SIGTERM, signal.SIGINT])
def test_interrupted_cli_reaps_its_separate_backend_session(tmp_path, termination):
    root = _payload(tmp_path / 'payload', '''import os, sys, time
from pathlib import Path
Path(sys.argv[4], 'backend.pid').write_text(str(os.getpid()))
time.sleep(60)
''')
    temporary = tmp_path / 'temporary'
    temporary.mkdir()
    proc = subprocess.Popen([sys.executable, str(Path(install_check.__file__)),
                             '--root', str(root), '--timeout', '30'],
                            env=dict(os.environ, TMPDIR=str(temporary)),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    child = None
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            markers = list(temporary.glob('desk-install-check-*/workspace/backend.pid'))
            if markers:
                child = int(markers[0].read_text())
                break
            time.sleep(0.02)
        assert child is not None, 'backend fixture never started'
        proc.send_signal(termination)
        out, error = proc.communicate(timeout=8)
        assert proc.returncode == 130, error
        assert json.loads(out)['ok'] is False
        with pytest.raises(ProcessLookupError):
            os.kill(child, 0)
        assert not list(temporary.glob('desk-install-check-*'))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        if child is not None:
            try:
                os.kill(child, signal.SIGTERM)
            except ProcessLookupError:
                pass


def test_report_saved_atomically_without_credentials(tmp_path):
    target = tmp_path / 'reports/install-check.json'
    install_check.save_report(target, {'ok': False, 'model_requests': 'not_run'})
    assert json.loads(target.read_text())['ok'] is False
    if sys.platform != 'win32':  # Windows permissions are ACLs, not POSIX mode bits.
        assert target.stat().st_mode & 0o777 == 0o600
    assert list(target.parent.iterdir()) == [target]


def test_module_full_release_and_installation_use_same_offline_acceptance():
    gate = (ROOT / 'scripts/dev/refactor-gate.sh').read_text(encoding='utf-8')
    release = (ROOT / 'scripts/dev/release.sh').read_text(encoding='utf-8')
    launcher = (ROOT / 'caroline/bin/caroline').read_text(encoding='utf-8')
    assert 'provision/install_check.py' in gate
    assert 'if [[ "$mode" == module || "$mode" == full || "$mode" == release ]]; then' in gate
    assert 'install-check)' in launcher
    assert 'provision/install_check.py' in launcher
    assert 'install-check.json' in release
    assert 'provision/install_check.py' in release
    assert release.index('caroline" prepare') < release.index('caroline" install-check')
    assert release.index('caroline" install-check') < release.index('open "$HOME/Applications/Caroline.app"')


def test_backend_skips_external_background_work_before_acceptance_serving():
    source = (ROOT / 'caroline/lib/ui_server.py').read_text(encoding='utf-8')
    boundary = source.index('if os.environ.get("CAROLINE_INSTALL_CHECK") == "1":')
    assert source.index('_SERVER_THREAD.start()') < boundary
    assert source.index('_APP_CONTROL_THREAD.start()') < boundary
    for external in ('resident").start_sweep', '_claude_theme_boot()',
                     'memory_scheduler").start_background', 'target=_prewarm_codex_catalog',
                     'larkbot_api.start_background', 'arrangement.scheduler',
                     'self_update").start_background', 'task_watch.start'):
        assert source.index(external, boundary) > boundary
    assert '_serve_until_shutdown()\n    sys.exit(0)' in source[boundary:]


def test_installed_settings_do_not_disclose_or_mutate_credentials(monkeypatch, tmp_path):
    """Probe the isolated booted application, not an imported handler or user's app."""
    import secrets
    from urllib.error import HTTPError
    from urllib.request import Request

    if os.name == 'posix':
        import tempfile
        nested = tmp_path / ('nested-' * 14)
        nested.mkdir()
        monkeypatch.setattr(tempfile, 'tempdir', str(nested))
    marker = secrets.token_hex(24)
    original_env = install_check.isolated_env
    original_get = install_check._get
    checked = []

    def isolated(root, sandbox):
        env = original_env(root, sandbox)
        home = Path(env['HOME'])
        env['CFFIXED_USER_HOME'] = str(home)
        config = home/'.config/caroline/env'
        config.parent.mkdir(mode=0o700, parents=True)
        config.write_text(''.join(f'{family}_API_KEY={marker}\n'
                                  f'{family}_BASE_URL=https://{marker}.invalid\n'
                                  for family in ('OPENAI', 'ANTHROPIC')), encoding='utf-8')
        config.chmod(0o600)
        return env

    def read_settings(opener, url):
        with opener.open(url, timeout=15) as response:
            if 'no-store' not in response.headers.get('Cache-Control', ''):
                raise RuntimeError('settings cache protection missing')
            raw = response.read()
        if marker.encode() in raw:
            raise RuntimeError('credential marker in settings response')
        obj = json.loads(raw)
        for engine in ('claude', 'codex'):
            info = obj[engine]
            if not info.get('api_key_set') or not info.get('base_url_set'):
                raise RuntimeError('configured status missing')
            if 'api_key' in info or 'base_url' in info:
                raise RuntimeError('sensitive field in response')
        return obj['ui']

    def probe(opener, url, timeout):
        raw = original_get(opener, url, timeout)
        # install_check has already verified the backend PID before fetching '/'.
        if isinstance(url, str) and url.endswith('/') and not checked:
            target = url + 'workbench/settings'
            before = read_settings(opener, target)
            change = {'ui': {'log_overlay': not before['log_overlay']}, 'codex': {'api_key': ''}}
            request = Request(target, data=json.dumps(change).encode(), method='PUT',
                              headers={'Content-Type': 'application/json'})
            try:
                original_get(opener, request, timeout)
            except HTTPError as exc:
                with exc:
                    if exc.code != 403 or marker.encode() in exc.read():
                        raise RuntimeError('unexpected legacy write response') from None
            else:
                raise RuntimeError('legacy sensitive write accepted')
            if before != read_settings(opener, target):
                raise RuntimeError('partially applied sensitive update')
            checked.append(True)
        return raw

    monkeypatch.setattr(install_check, 'isolated_env', isolated)
    monkeypatch.setattr(install_check, '_get', probe)
    report = install_check.check(ROOT)
    assert report['ok'], (report['checks'], report.get('error', '').replace(marker, '<omitted>')[:110])
    assert checked and report['model_requests'] == 'not_run'
