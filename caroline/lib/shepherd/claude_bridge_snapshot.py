"""Process-pinned Claude JS bridge bundle.

sync-home may replace product files while the Caroline Python process is alive. Read
all mutually dependent bridge modules at import time and materialize those exact
bytes for every child launched by this process.
"""
import atexit
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading

_NAMES = ('claude_runner.mjs', 'claude_resident_runner.mjs', 'claude_bootstrap.mjs',
          'claude_store_bridge.mjs', 'claude_sqlite_store.mjs',
          'claude_memory_store.mjs', 'claude_unified_bootstrap.mjs',
          'claude_sdk_options.mjs', 'claude_binary_version.mjs',
          'claude_dispatch.mjs', 'fallback_receipt.mjs')
_SOURCE = Path(__file__).resolve().parent
_BUNDLE = {name: (_SOURCE / name).read_bytes() for name in _NAMES}
_LOCK = threading.Lock()
_ROOT = ''
_ROOTS = set()
_LOG = logging.getLogger(__name__)


def _bundle_intact(root):
    try:
        directory = Path(root)
        if directory.is_symlink() or not directory.is_dir():
            return False
        for name, data in _BUNDLE.items():
            path = directory / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
                return False
        return True
    except OSError:
        return False


def bridge_path(name):
    if name not in _BUNDLE:
        raise ValueError('unknown Claude bridge module')
    global _ROOT
    with _LOCK:
        if not _ROOT or not _bundle_intact(_ROOT):
            if _ROOT:
                _LOG.warning('Claude bridge snapshot missing or changed; rebuilding pinned bundle')
            root = tempfile.mkdtemp(prefix='caroline-claude-bridge-')
            try:
                os.chmod(root, 0o700)
                for filename, data in _BUNDLE.items():
                    path = os.path.join(root, filename)
                    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o500)
                    with os.fdopen(fd, 'wb') as stream:
                        stream.write(data); stream.flush(); os.fsync(stream.fileno())
            except BaseException:
                shutil.rmtree(root, ignore_errors=True)
                raise
            # Publish only a complete bundle. Keep older roots for children
            # which may still import modules from their pinned generation.
            _ROOTS.add(root)
            _ROOT = root
        return os.path.join(_ROOT, name)


def _cleanup():
    global _ROOT
    with _LOCK:
        for root in _ROOTS:
            shutil.rmtree(root, ignore_errors=True)
        _ROOTS.clear()
        _ROOT = ''


atexit.register(_cleanup)
