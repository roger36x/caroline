"""运行中的 Claude 会话跟上轮换后的登录令牌；只用假令牌，不读钥匙串。

2026-12-25 用户反馈：短时间内反复要求重新登录。令牌约 8 小时到期，续期会让会话手里的副本立即作废。
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))

from shepherd import claude_credential_sync as cs  # noqa: E402


class Process:
    code = None

    def poll(self):
        return self.code


def oauth(token, expires, **extra):
    return {'accessToken': token, 'expiresAt': int(expires * 1000), 'subscriptionType': 'max', **extra}


class CredentialSync(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.now = time.time()
        patch = mock.patch.dict(cs._WATCHED, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def copy(self, name, token='old', expires=60):
        path = self.root / name / 'claude-resume-x' / '.credentials.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'claudeAiOauth': oauth(token, self.now + expires), 'other': 1}))
        path.chmod(0o600)
        return path

    def token(self, path):
        return json.loads(path.read_text())['claudeAiOauth']['accessToken']

    def watch(self, name):
        process = Process()
        cs._WATCHED[process] = (str(self.root / name), '/bin/claude', {})
        return process

    def fresh(self):
        return oauth('new', self.now + 28800, refreshToken='secret-refresh')

    def test_copy_gets_the_new_token_but_never_the_refresh_token(self):
        path = self.copy('a')
        self.assertEqual(cs.sync([self.root / 'a'], self.fresh()), 1)
        self.assertEqual(self.token(path), 'new')
        self.assertNotIn('refresh', path.read_text())
        self.assertEqual(json.loads(path.read_text())['other'], 1)
        if os.name == 'posix':
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual([p.name for p in path.parent.iterdir()], ['.credentials.json'])
        self.assertEqual(cs.sync([self.root / 'a'], self.fresh()), 0)    # 已是最新，不重写

    def test_an_older_keychain_token_never_replaces_a_newer_copy(self):
        path = self.copy('a', 'newer', 9000)
        self.assertEqual(cs.sync([self.root / 'a'], oauth('old', self.now + 60)), 0)
        self.assertEqual(self.token(path), 'newer')

    def test_only_live_sessions_are_updated(self):
        live, dead = self.copy('live'), self.copy('dead')
        self.watch('live')
        self.watch('dead').code = 0
        self.assertEqual(cs.sync_live(self.fresh), 1)
        self.assertEqual((self.token(live), self.token(dead)), ('new', 'old'))

    def test_copies_change_while_the_refresh_request_is_still_running(self):
        """旧令牌在续期那一刻就作废，不能等整次请求结束才换。"""
        path = self.copy('a')
        self.watch('a')
        keychain, seen = {'value': None}, []

        def ensure(binary, env):
            keychain['value'] = self.fresh()
            deadline = time.time() + 5
            while self.token(path) != 'new' and time.time() < deadline:
                time.sleep(.02)
            seen.append(self.token(path))
            return 'refreshed'
        self.assertEqual(cs.refresh('/bin/claude', {}, ensure, lambda: keychain['value']), 'refreshed')
        self.assertEqual(seen, ['new'])

    def test_other_auth_modes_do_not_read_the_keychain(self):
        self.copy('a')
        self.watch('a')
        read = mock.Mock()
        self.assertEqual(cs.refresh('/bin/claude', {}, lambda binary, env: 'skipped', read), 'skipped')
        read.assert_not_called()

    def test_wait_ends_at_the_refresh_window_of_the_earliest_copy(self):
        self.copy('a', expires=4000)
        self.copy('b', expires=1000)
        rows = [(str(self.root / name), '', {}) for name in 'ab']
        self.assertAlmostEqual(cs._wait_seconds(rows, self.now), 700, delta=1)
        self.assertIsNone(cs._wait_seconds([(str(self.root / 'none'), '', {})], self.now))

    def test_background_refreshes_before_expiry_and_stops_with_the_session(self):
        path, process = self.copy('a', expires=200), Process()
        calls = []

        def ensure(binary, env):
            calls.append(binary)
            cs.sync_live(self.fresh)
            return 'refreshed'
        with mock.patch.object(cs, '_POLL_S', .02), mock.patch.object(cs, '_thread', None), \
                mock.patch.object(cs, 'refresh', ensure):
            cs.watch(process, self.root / 'a', '/bin/claude', {})
            thread = cs._thread
            deadline = time.time() + 5
            while self.token(path) != 'new' and time.time() < deadline:
                time.sleep(.02)
            time.sleep(.1)
            process.code = 0
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertEqual((self.token(path), calls), ('new', ['/bin/claude']))   # 只续一次


if __name__ == '__main__':
    unittest.main()
