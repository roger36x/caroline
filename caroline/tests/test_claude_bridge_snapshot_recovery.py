"""Pinned Claude bridge bundles survive temporary-file loss without hot reload."""
import concurrent.futures
import importlib.util
from pathlib import Path
import shutil
from unittest import mock

import pytest


@pytest.fixture
def snapshot(tmp_path):
    source = Path(__file__).resolve().parents[1] / 'lib/shepherd'
    # Copy sources so the hot-overwrite check cannot touch the shared tree.
    for path in source.glob('claude_*.mjs'):
        shutil.copyfile(path, tmp_path / path.name)
    shutil.copyfile(source / 'fallback_receipt.mjs', tmp_path / 'fallback_receipt.mjs')
    script = tmp_path / 'claude_bridge_snapshot.py'
    shutil.copyfile(source / script.name, script)
    spec = importlib.util.spec_from_file_location('isolated_bridge_recovery', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    module._cleanup()


def assert_bundle(snapshot, root):
    for name, data in snapshot._BUNDLE.items():
        assert (root / name).read_bytes() == data


@pytest.mark.parametrize('damage', ['entry', 'dependency', 'directory', 'changed', 'symlink'])
def test_rebuilds_whole_pinned_bundle(snapshot, damage, caplog):
    first = Path(snapshot.bridge_path('claude_resident_runner.mjs'))
    root = first.parent
    dependency = root / 'claude_dispatch.mjs'
    if damage == 'entry':
        first.unlink()
    elif damage == 'dependency':
        dependency.unlink()
    elif damage == 'directory':
        shutil.rmtree(root)
    elif damage == 'changed':
        dependency.chmod(0o700)
        dependency.write_bytes(b'changed')
    else:
        dependency.unlink()
        try:
            dependency.symlink_to(snapshot._SOURCE / dependency.name)
        except OSError:
            pytest.skip('symlink creation unavailable')
    # Recovery must never reload a newer installed bridge into this process.
    (snapshot._SOURCE / 'claude_resident_runner.mjs').write_bytes(b'new version')
    second = Path(snapshot.bridge_path(first.name))
    assert second.parent != root
    assert_bundle(snapshot, second.parent)
    assert 'rebuilding pinned bundle' in caplog.text
    assert Path(snapshot.bridge_path(first.name)) == second
    assert len(snapshot._ROOTS) == 2
    if damage != 'directory':
        assert root.is_dir()  # Existing children can still import their old files.
    snapshot._cleanup()
    assert not root.exists()
    assert not second.parent.exists()


def test_failed_rebuild_is_not_published_and_can_retry(snapshot):
    first = Path(snapshot.bridge_path('claude_resident_runner.mjs'))
    first.unlink()
    old_roots = snapshot._ROOTS.copy()
    created = []
    make = snapshot.tempfile.mkdtemp

    def record(**kwargs):
        path = make(**kwargs)
        created.append(Path(path))
        return path

    with mock.patch.object(snapshot.tempfile, 'mkdtemp', side_effect=record), \
            mock.patch.object(snapshot.os, 'fsync', side_effect=OSError('disk unavailable')):
        with pytest.raises(OSError, match='disk unavailable'):
            snapshot.bridge_path(first.name)
    assert snapshot._ROOT == str(first.parent)
    assert snapshot._ROOTS == old_roots
    assert created and all(not path.exists() for path in created)
    repaired = Path(snapshot.bridge_path(first.name))
    assert_bundle(snapshot, repaired.parent)


def test_concurrent_recovery_publishes_one_complete_bundle(snapshot):
    first = Path(snapshot.bridge_path('claude_resident_runner.mjs'))
    shutil.rmtree(first.parent)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        paths = list(pool.map(snapshot.bridge_path, ['claude_resident_runner.mjs'] * 16))
    assert len(set(paths)) == 1
    assert_bundle(snapshot, Path(paths[0]).parent)
    assert len(snapshot._ROOTS) == 2


def test_unknown_module_does_not_create_snapshot(snapshot):
    with pytest.raises(ValueError, match='unknown Claude bridge module'):
        snapshot.bridge_path('../unknown.mjs')
    assert not snapshot._ROOTS


def test_cleanup_allows_fresh_materialization(snapshot):
    first = Path(snapshot.bridge_path('claude_runner.mjs'))
    snapshot._cleanup()
    assert not first.exists()
    assert not snapshot._ROOT
    second = Path(snapshot.bridge_path(first.name))
    assert second != first
    assert_bundle(snapshot, second.parent)
