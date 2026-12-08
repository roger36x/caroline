"""Shepherd state writes must still flush to disk.

Some slow Shepherd test files replace os.fsync with a no-op
(conftest.skip_disk_sync). This file keeps the real call path covered.
"""
import os
from unittest import mock

from shepherd import store


def test_state_replace_flushes_file_and_directory(tmp_path):
    path = tmp_path / 'state' / 'value.json'
    with mock.patch.object(store.os, 'fsync', wraps=os.fsync) as fsync, \
         mock.patch.object(store.oscompat, 'fsync_directory') as fsync_directory:
        store._replace_json(str(path), {'ok': True})
    assert fsync.call_count == 1
    fsync_directory.assert_called_once_with(str(path.parent))
    assert path.read_text(encoding='utf-8') == '{"ok": true}'
