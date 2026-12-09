"""本机私有 Provider 扩展目录：只加载当前用户独占可写的顶层 *.ts。"""
import os

import pytest

import pi_extensions


@pytest.fixture
def provider_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CAROLINE_DATA_HOME", str(tmp_path))
    root = tmp_path / pi_extensions.LOCAL_PROVIDER_DIR_NAME
    root.mkdir(mode=0o700)
    os.chmod(root, 0o700)
    return root


def _write(path, mode=0o600):
    path.write_text("export default function () {}\n")
    os.chmod(path, mode)
    return path


def test_missing_directory_adds_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CAROLINE_DATA_HOME", str(tmp_path))
    args = pi_extensions.provider_extension_args()
    assert len(args) == 2 and args[1].endswith("pi_providers.ts")


def test_loads_top_level_ts_after_builtin(provider_dir):
    first = _write(provider_dir / "b.ts")
    second = _write(provider_dir / "a.ts")
    (provider_dir / "helper").mkdir()
    _write(provider_dir / "helper" / "nested.ts")
    _write(provider_dir / "notes.json")
    args = pi_extensions.provider_extension_args()
    assert args[1].endswith("pi_providers.ts")
    assert args[2:] == ["--extension", str(second), "--extension", str(first)]


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="POSIX permissions")
def test_rejects_group_or_world_writable_file(provider_dir):
    _write(provider_dir / "open.ts", 0o620)
    _write(provider_dir / "ok.ts")
    loaded, rejected = pi_extensions.local_provider_extensions()
    assert loaded == [str(provider_dir / "ok.ts")]
    assert [path for path, _ in rejected] == [str(provider_dir / "open.ts")]


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="POSIX permissions")
def test_rejects_writable_directory(provider_dir):
    _write(provider_dir / "ok.ts")
    os.chmod(provider_dir, 0o777)
    loaded, rejected = pi_extensions.local_provider_extensions()
    assert loaded == [] and rejected[0][0] == str(provider_dir)


def test_rejects_symlink(provider_dir, tmp_path):
    target = _write(tmp_path / "outside.ts")
    (provider_dir / "link.ts").symlink_to(target)
    loaded, rejected = pi_extensions.local_provider_extensions()
    assert loaded == []
    assert rejected[0][0] == str(provider_dir / "link.ts")


def test_directory_path_that_is_a_file_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("CAROLINE_DATA_HOME", str(tmp_path))
    _write(tmp_path / pi_extensions.LOCAL_PROVIDER_DIR_NAME)
    loaded, rejected = pi_extensions.local_provider_extensions()
    assert loaded == [] and rejected
