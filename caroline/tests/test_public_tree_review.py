"""Fail-closed publication and hygiene reviews for the working tree and Git index."""
import hashlib
from _platform import symlink
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('public_guard', ROOT / 'scripts/check_public_tree.py')
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.DEVNULL)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, 'init', '--quiet')
    return tmp_path


def put(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def review(root, name='asset.bin', data=b'bin\0fixture', rules=None):
    put(root, name, data)
    blob_rules, digest = guard._inspect_blob(name, data, hygiene_only=False)
    row = {'path': name,
           'findings_sha256': digest or hashlib.sha256(data).hexdigest(),
           'rules': rules or sorted(blob_rules) or ['binary-file-review'],
           'reason': 'Synthetic regression fixture; no user data.'}
    put(root, guard.REVIEW_MANIFEST, json.dumps({'schema': 2, 'reviews': [row]}).encode())
    return row


def save_rows(root, rows):
    put(root, guard.REVIEW_MANIFEST, json.dumps({'schema': 2, 'reviews': rows}).encode())


def test_raw_scan_still_reports_reviewed_binary(repo):
    review(repo)
    assert ('asset.bin', ['binary-file-review']) in guard.inspect(repo)[1]
    assert guard.inspect(repo, reviewed=True)[1] == []


def test_ui_images_and_other_binaries_all_require_exact_byte_review(repo):
    put(repo, 'frontend/icons/sample.png', b'\x89PNG\r\n\x1a\n\0fixture')
    put(repo, 'desktop/icons/icon.icns', b'icns\0fixture')
    save_rows(repo, [])
    findings = dict(guard.inspect(repo, reviewed=True)[1])
    assert findings['frontend/icons/sample.png'] == ['binary-file-review']
    assert findings['desktop/icons/icon.icns'] == ['binary-file-review']


def test_unrelated_edits_to_reviewed_text_do_not_break_review_but_new_findings_do(repo):
    ip1 = '192.' + '168.1.10'
    ip2 = '10.' + '9.8.7'
    base = f'// comment\nconst sample = "{ip1}";\n'.encode()
    review(repo, 'frontend/app.js', base, ['private-ip-review'])
    assert guard.inspect(repo, reviewed=True)[1] == []
    # Unrelated UI copy edit leaves the matched finding set identical -> still passes.
    put(repo, 'frontend/app.js', base + b'const label = "Updated tooltip";\n')
    assert guard.inspect(repo, reviewed=True)[1] == []
    # Adding a new private IP changes findings_sha256 -> fails closed.
    put(repo, 'frontend/app.js', base + f'const other = "{ip2}";\n'.encode())
    assert 'review-manifest-mismatch' in dict(guard.inspect(repo, reviewed=True)[1])['frontend/app.js']


def test_false_positive_home_paths_placeholders_and_rfc2606_hosts_are_not_flagged(repo):
    put(repo, 'docs/guide.md', (
        b'Run "$HOME/.local/share/caroline/home/caroline/bin/caroline-restart".\n'
        b'Never commit /Users/alice or /home/user/project or /Users/.../file.\n'
        b'Use sub.internal.example, a.corp.test, b.internal.invalid, c.corp.localhost.\n'
        b'{"apiKey": "fixture", "password": "synthetic"}\n'
    ))
    save_rows(repo, [])
    assert guard.inspect(repo, reviewed=True)[1] == []
    # Real personal paths (including file:// and ../) and multi-label internal hosts still fail closed.
    for idx, line in enumerate((
        'Path: ' + '/' + 'Users/realdev/repo',
        'URI: file://' + '/' + 'Users/roger/x',
        'Rel: ~/..' + '/' + 'Users/roger',
    )):
        name = f'docs/home_{idx}.md'
        put(repo, name, (line + '\n').encode())
        assert dict(guard.inspect(repo, reviewed=True)[1])[name] == ['personal-home-path']
    for idx, host in enumerate((
        'api.' + 'corp.acme.com',
        'svc.' + 'intranet.acme.cn',
        'settings.' + 'intranet.description',
    )):
        name = f'docs/host_{idx}.md'
        put(repo, name, (host + '\n').encode())
        assert dict(guard.inspect(repo, reviewed=True)[1])[name] == ['private-host']


@pytest.mark.parametrize('data', [b'changed\0fixture', b'now clean text'])
def test_changed_binary_or_now_clean_review_requires_reapproval(repo, data):
    review(repo)
    put(repo, 'asset.bin', data)
    assert 'review-manifest-mismatch' in dict(guard.inspect(repo, reviewed=True)[1])['asset.bin']


def test_deleted_review_requires_removal(repo):
    review(repo)
    (repo / 'asset.bin').unlink()
    assert guard.inspect(repo, reviewed=True)[1] == [('asset.bin', ['review-manifest-mismatch'])]


def test_new_file_cannot_inherit_review_by_same_bytes(repo):
    review(repo)
    put(repo, 'another.bin', b'bin\0fixture')
    assert guard.inspect(repo, reviewed=True)[1] == [('another.bin', ['binary-file-review'])]


def test_new_rule_requires_review_even_if_previous_entry_exists(repo):
    payload = ('gh' + 'p_' + 'A' * 25).encode()
    put(repo, 'fixture.txt', payload)
    row = {'path': 'fixture.txt', 'findings_sha256': hashlib.sha256(payload).hexdigest(),
           'rules': ['private-host'], 'reason': 'Synthetic regression fixture.'}
    save_rows(repo, [row])
    rules = dict(guard.inspect(repo, reviewed=True)[1])['fixture.txt']
    assert set(rules) == {'credential-token', 'review-manifest-mismatch'}


def test_synthetic_token_requires_exact_finding_review(repo):
    payload = ('gh' + 'p_' + 'A' * 25).encode()
    review(repo, 'fixture.txt', payload, ['credential-token'])
    assert guard.inspect(repo, reviewed=True)[1] == []
    # Mutating the token itself changes findings_sha256 -> fails closed.
    put(repo, 'fixture.txt', ('gh' + 'p_' + 'B' * 25).encode())
    assert guard.inspect(repo, reviewed=True)[1]


def test_hygiene_mode_enforces_hard_redlines_without_blocking_internal_hosts_or_ips(repo):
    token = ('gh' + 'p_' + 'A' * 25).encode()
    review(repo, 'test_redline.py', token, ['credential-token'])
    internal_host = 'service.' + 'corp'
    internal_ip = '10.' + '1.2.3'
    put(repo, 'internal_only.py', f'HOST = "{internal_host}"\nIP = "{internal_ip}"\n'.encode())
    assert guard.inspect(repo, reviewed=True, hygiene_only=True)[1] == []
    # Adding a real unreviewed secret or private file still fails hygiene mode.
    put(repo, 'leak.py', ('sk-' + 'Z' * 25).encode())
    put(repo, 'secret.pem', b'cert')
    findings = dict(guard.inspect(repo, reviewed=True, hygiene_only=True)[1])
    assert findings['leak.py'] == ['credential-token']
    assert findings['secret.pem'] == ['private-file-type']


def test_symlink_cannot_inherit_review(repo):
    review(repo)
    (repo / 'asset.bin').rename(repo / 'target.bin')
    symlink('target.bin', repo / 'asset.bin')
    assert 'symlink-review' in dict(guard.inspect(repo, reviewed=True)[1])['asset.bin']


def test_missing_manifest_fails_closed(repo, capsys):
    assert guard.main(['--root', str(repo), '--reviewed']) == 2
    assert 'No file content was logged' in capsys.readouterr().out


@pytest.mark.parametrize('mutation', ['duplicate', 'digest', 'empty_reason', 'unknown_rule', 'forbidden_path', 'extra_field', 'unsorted_rules', 'schema'])
def test_invalid_manifest_fails_closed(repo, mutation):
    row = review(repo)
    rows = [row]
    if mutation == 'duplicate':
        rows.append(row.copy())
    elif mutation == 'digest':
        row['findings_sha256'] = 'invalid'
    elif mutation == 'empty_reason':
        row['reason'] = ' '
    elif mutation == 'unknown_rule':
        row['rules'] = ['symlink-review']
    elif mutation == 'forbidden_path':
        row['path'] = 'config/settings.json'
    elif mutation == 'extra_field':
        row['approved'] = True
    elif mutation == 'unsorted_rules':
        row['rules'] = ['private-host', 'binary-file-review']
    save_rows(repo, rows)
    if mutation == 'schema':
        put(repo, guard.REVIEW_MANIFEST, b'{"schema": true, "reviews": []}')
    assert guard.main(['--root', str(repo), '--reviewed']) == 2


def test_duplicate_json_keys_fail_closed(repo):
    put(repo, guard.REVIEW_MANIFEST, b'{"schema": 2, "schema": 2, "reviews": []}')
    assert guard.main(['--root', str(repo), '--reviewed']) == 2


def test_symlink_manifest_fails_closed(repo):
    review(repo)
    path = repo / guard.REVIEW_MANIFEST
    path.rename(repo / 'manifest.json')
    symlink('../manifest.json', path)
    assert guard.main(['--root', str(repo), '--reviewed']) == 2


def test_staged_scan_uses_index_manifest_and_content_not_worktree(repo):
    review(repo)
    git(repo, 'add', '.')
    put(repo, 'asset.bin', b'unstaged\0changed')
    put(repo, guard.REVIEW_MANIFEST, b'invalid unstaged manifest')
    assert guard.inspect(repo, staged=True, reviewed=True)[1] == []
    assert guard.main(['--root', str(repo), '--reviewed']) == 2


def test_staged_content_drift_cannot_use_unstaged_approval(repo):
    row = review(repo)
    git(repo, 'add', '.')
    changed = b'staged\0change'
    put(repo, 'asset.bin', changed)
    git(repo, 'add', 'asset.bin')
    row['findings_sha256'] = hashlib.sha256(changed).hexdigest()
    save_rows(repo, [row])
    assert guard.inspect(repo, reviewed=True)[1] == []
    assert 'review-manifest-mismatch' in dict(guard.inspect(repo, staged=True, reviewed=True)[1])['asset.bin']


def test_staged_unchanged_sensitive_files_are_scanned(repo):
    review(repo)
    put(repo, 'unexpected.bin', b'new\0binary')
    git(repo, 'add', '.')
    assert ('unexpected.bin', ['binary-file-review']) in guard.inspect(repo, staged=True, reviewed=True)[1]


def test_unreviewable_paths_always_block(repo):
    review(repo)
    put(repo, 'config/settings.json', b'{}')
    assert ('config/settings.json', ['private-or-generated-directory']) in guard.inspect(repo, reviewed=True)[1]


def test_cli_never_logs_matched_content(repo, capsys):
    payload = ('gh' + 'p_' + 'A' * 25).encode()
    put(repo, 'sensitive.txt', payload)
    assert guard.main(['--root', str(repo)]) == 1
    output = capsys.readouterr().out
    assert payload.decode() not in output
    assert 'credential-token' in output


def test_ci_and_gates_separate_public_review_from_hygiene_redlines():
    workflow = (ROOT / '.github/workflows/check.yml').read_text(encoding='utf-8')
    gate = (ROOT / 'scripts/dev/refactor-gate.sh').read_text(encoding='utf-8')
    requirements = (ROOT / 'scripts/dev/python-test-requirements.txt').read_text(encoding='utf-8')
    assert 'source caroline/lib/provision/python_runtime.sh' in workflow
    assert 'desk_python_ensure' in workflow
    assert 'sys.version_info[:3] == (3, 12, 14)' in workflow
    assert 'actions/setup-python' not in workflow
    assert 'node-version: "22.23.2"' in workflow
    assert 'scripts/check_public_tree.py --reviewed' in workflow
    assert 'bash scripts/dev/refactor-gate.sh full' in workflow
    assert 'scripts/check_public_tree.py --hygiene --reviewed' in gate
    assert 'scripts/check_public_tree.py --reviewed' in gate
    assert 'caroline/lib/provision/python-requirements.txt' in requirements
    assert 'pytest==' in requirements
    assert '--ignore-scripts @earendil-works/pi-coding-agent@1.0.2' in workflow
