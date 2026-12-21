"""No actual credentials, home, installation or interactive desktop needed."""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid

import pytest

import credstore
import model_compatibility as review

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('engine, prefix', [('claude', 'ANTHROPIC'), ('codex', 'OPENAI')])
@pytest.mark.parametrize('credential_in_file', [False, True])
def test_cross_source_override_blocks_instead_of_changing_recipient(
        tmp_path, monkeypatch, engine, prefix, credential_in_file):
    import settings
    monkeypatch.setattr(credstore, '_launch_values', {})
    key, base = prefix+'_API_KEY', prefix+'_BASE_URL'
    marker = secrets.token_hex(24)
    parent, stored = ({base: 'https://example.invalid'}, {key: marker})
    if not credential_in_file:
        parent, stored = stored, parent
    credstore.capture_launch_credentials(parent)
    path = tmp_path / '.config/caroline/env'
    path.parent.mkdir(parents=True)
    path.write_text(''.join(f'{name}={v}\n' for name, v in stored.items()), encoding='utf-8')
    monkeypatch.setattr(credstore, 'SECRETS_PATH', str(path))
    assert review.review(tmp_path, tmp_path/'data', {}) == [engine+'_split']
    assert settings._gateway_section(('logged_in', lambda: True), key, base)['source_conflict']
    with pytest.raises(ValueError, match='未发送请求'):
        credstore.secrets_env({}, engine=engine)
    assert not credstore.secrets_env({}, engine='pi')
    # A complete file overrides the parent as a single source, not per field.
    path.write_text(f'{base}=https://example.invalid\n{key}={marker}\n', encoding='utf-8')
    assert review.review(tmp_path, tmp_path/'data', {}) == []
    assert set(credstore.secrets_env({}, engine=engine)) == {base, key}


def test_filtered_legacy_settings_report_no_values(tmp_path, monkeypatch):
    monkeypatch.setattr(credstore, '_launch_values', {})
    config = tmp_path/'.config/caroline/env'
    config.parent.mkdir(parents=True)
    config.write_text('FREEHAND_HOME=/different/local/profile', encoding='utf-8')
    env = {'CAROLINE_REVIEW_ENV_ONLY': '1'}
    credstore.restrict_backend_environment(env)
    assert review.review(tmp_path, tmp_path/'data', env) == ['profile_override', 'provider_env']
    for engine in ('pi', 'freehand', 'shepherd'):
        assert 'CAROLINE_REVIEW_ENV_ONLY' not in credstore.secrets_env(env, engine=engine)


def test_offline_review_only_reports_categories(tmp_path, monkeypatch):
    monkeypatch.setattr(credstore, '_launch_values', {})
    marker = secrets.token_hex(16)
    config = tmp_path / '.config/caroline/env'
    pi = tmp_path / 'pi/models.json'
    codex = tmp_path / '.codex/config.toml'
    for file in (config, pi, codex):
        file.parent.mkdir(parents=True)
    config.write_text('DEEPSEEK_API_KEY='+marker, encoding='utf-8')
    pi.write_text(json.dumps({'providers': {marker: {'apiKey': '!never-run-this-command'}}}), encoding='utf-8')
    codex.write_text('[model_providers.local]\nenv_key="CUSTOM_PROVIDER_KEY"\n', encoding='utf-8')
    env = {'PI_CODING_AGENT_DIR': str(pi.parent)}
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **kw: pytest.fail('executed external command'))
    result = review.review(tmp_path, tmp_path/'data', env)
    assert result == ['codex_reference', 'pi_reference', 'provider_env']
    pi.write_text('{', encoding='utf-8')
    assert review.review(tmp_path, tmp_path/'data', env) == ['codex_reference', 'provider_env', 'unknown']


@pytest.mark.skipif(os.name == 'nt', reason='POSIX private status socket')
def test_stale_and_foreign_clients_never_get_status(tmp_path, monkeypatch):
    from app_control import capability
    with tempfile.TemporaryDirectory(dir='/tmp') as folder:
        generation = str(uuid.uuid4())
        server = review.NativeReview(os.getppid(), generation, tmp_path, directory=folder)
        assert not server.sock.get_inheritable()
        assert server.root.stat().st_mode & 0o077 == 0
        called = []
        monkeypatch.setattr(review, 'review', lambda *args: called.append(True) or [])
        try:
            for pid, text in [(os.getpid(), 'review-v1 '+generation),
                              (0, 'review-v1 '+generation),
                              (os.getppid(), 'review-v1 '+str(uuid.uuid4())),
                              (os.getppid(), 'manage '+generation)]:
                a, b = socket.socketpair()
                with a, b:
                    monkeypatch.setattr(capability, 'peer_pid', lambda sock: pid)
                    b.sendall((text+'\n').encode())
                    b.shutdown(socket.SHUT_WR)
                    server._answer(a)
                    a.shutdown(socket.SHUT_WR)
                    assert not b.recv(256)
            assert not called
        finally:
            server.close()
        assert not server.root.exists()


def test_non_native_or_install_check_never_enables_review(monkeypatch):
    monkeypatch.delenv('CAROLINE_MODEL_REVIEW', raising=False)
    assert review.start('/unused') is None
    monkeypatch.setenv('CAROLINE_MODEL_REVIEW', '1')
    monkeypatch.setattr(sys, 'platform', 'darwin')
    monkeypatch.setenv('CAROLINE_INSTALL_CHECK', '1')
    with pytest.raises(ValueError, match='supervisor'):
        review.start('/unused')


def test_webkit_review_only_accepts_workbench_request():
    src = (ROOT/'desktop/native/main.swift').read_text(encoding='utf-8')
    bridge = src.split('if message.name == "modelReview" {', 1)[1].split('if message.name == "startup"')[0]
    for check in ('message.frameInfo.isMainFrame', 'message.webView === web',
                  'origin.protocol == "http"', 'origin.host == "127.0.0.1"', 'origin.port == PORT',
                  'web.url?.path == "/"', 'message.body as? String == "review-v1"'):
        assert check in bridge
    sheet = src.split('private func showModelReview()', 1)[1].split('func userContentController(')[0]
    assert sheet.count('reviewDocument == document') == 2
    assert sheet.count('modelReviewTarget == target') == 2
    assert 'evaluateJavaScript' not in sheet and 'response == .alertFirstButtonReturn' in sheet


@pytest.mark.native
@pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('swiftc'), reason='requires macOS Swift')
def test_swift_parent_and_python_child_verify_each_other(tmp_path):
    # Compile the product reader and launch a real child: on Darwin the client
    # and server both read LOCAL_PEERPID, not a client-reported process ID.
    child = tmp_path/'review_child.py'
    child.write_text('''import os, sys
sys.path.insert(0, sys.argv[1])
# app_control imports deskcfg, which expects the real backend argument layout.
sys.argv = ['ui_server.py', os.environ['HOME'], '0', '0', os.environ['HOME']]
from model_compatibility import start
channel = start(os.environ['HOME'] + '/data')
try:
    print('ready', flush=True)
    sys.stdin.readline()
finally:
    channel.close()
''', encoding='utf-8')
    driver = tmp_path/'main.swift'
    driver.write_text('''import Foundation
import Darwin
let child = Process(), ready = Pipe(), stop = Pipe()
let generation = UUID().uuidString.lowercased()
child.environment = ["HOME":CommandLine.arguments[1],"CFFIXED_USER_HOME":CommandLine.arguments[1],
    "CAROLINE_MODEL_REVIEW":"1", "CAROLINE_NATIVE_LAUNCH":"1",
    "CAROLINE_HOST_INSTANCE_ID":UUID().uuidString.lowercased(), "CAROLINE_LAUNCH_GENERATION":generation,
    "CAROLINE_NATIVE_HOST_PID":String(getpid())]
child.executableURL = URL(fileURLWithPath:CommandLine.arguments[2])
child.arguments = ["-I", "-B", CommandLine.arguments[3], CommandLine.arguments[4]]
child.standardInput = stop; child.standardOutput = ready
try child.run()
let data = ready.fileHandleForReading.readData(ofLength:6)
let wrong = readModelReview(ModelReviewTarget(pid:getpid(), generation:generation))
let correct = readModelReview(ModelReviewTarget(pid:child.processIdentifier, generation:generation))
stop.fileHandleForWriting.closeFile(); child.waitUntilExit()
guard data == Data("ready\\n".utf8) else { exit(11) }
guard wrong == nil else { exit(12) }
guard child.terminationStatus == 0 else { exit(13) }
guard let flags = correct else { exit(14) }
guard !flags.isEmpty else { exit(15) }
guard flags == ["pi_reference"] else { exit(16) }
''', encoding='utf-8')
    pi = tmp_path/'.pi/agent/models.json'
    pi.parent.mkdir(parents=True)
    pi.write_text(json.dumps({'providers': {'local': {'apiKey': 'CUSTOM_KEY'}}}), encoding='utf-8')
    binary = tmp_path/'driver'
    subprocess.run(['swiftc', str(ROOT/'desktop/native/backend_supervisor.swift'), str(driver),
                    '-o', str(binary)], timeout=70, check=True)
    done = subprocess.run([str(binary), str(tmp_path), sys.executable, str(child), str(ROOT/'caroline/lib')],
                          capture_output=True, timeout=18)
    if done.returncode or done.stdout:
        types = [k for k in (b'ImportError', b'ModuleNotFoundError', b'ValueError', b'local check failed',
                              b'NameError', b'PermissionError', b'FileNotFoundError') if k in done.stderr]
        pytest.fail(f'native review stage={done.returncode}; errors={types}')
