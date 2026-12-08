"""Birth identity must survive setuid descendants, because the backend spawns /bin/ps constantly."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import process_birth
import self_update_apply as apply
from shepherd import recovery


@unittest.skipUnless(sys.platform == 'darwin', 'Darwin process table')
class DarwinBirth(unittest.TestCase):
    def setuid_child(self):
        child = subprocess.Popen(['/usr/bin/top', '-l', '5', '-s', '2'],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        time.sleep(.3)
        self.assertNotEqual(os.stat('/usr/bin/top').st_mode & 0o4000, 0)
        return child

    def test_matches_kernel_start_time_reported_by_proc_pidinfo(self):
        raw = ctypes.create_string_buffer(136)
        libproc = ctypes.CDLL('/usr/lib/libproc.dylib')
        self.assertEqual(libproc.proc_pidinfo(os.getpid(), 3, 0, raw, 136), 136)
        expected = (int.from_bytes(raw.raw[120:128], 'little'),
                    int.from_bytes(raw.raw[128:136], 'little'))
        self.assertEqual(process_birth.darwin_birth(os.getpid()), expected)

    def test_setuid_descendant_has_identity_in_every_consumer(self):
        child = self.setuid_child()
        birth = process_birth.darwin_birth(child.pid)
        self.assertIsNotNone(birth)
        token = apply.process_start_token(child.pid)
        self.assertEqual(token, 'darwin:%d:%d' % birth)
        self.assertTrue(apply.process_matches_token(child.pid, token))
        self.assertFalse(apply.process_matches_token(child.pid, 'darwin:1:1'))
        self.assertEqual(recovery._process_start_token(child.pid), 'darwin-tv:%d:%d' % birth)

    def test_transaction_observation_survives_setuid_child(self):
        wrapper = subprocess.Popen(
            ['sh', '-c', '/usr/bin/top -l 5 -s 2 >/dev/null & wait'], start_new_session=True)
        self.addCleanup(wrapper.wait)
        self.addCleanup(lambda: os.killpg(wrapper.pid, 9))
        time.sleep(.3)
        receipts = apply.observe_transaction_descendants(wrapper)
        self.assertTrue(receipts)

    def test_zombie_and_missing_process_have_no_birth(self):
        pid = os.fork()
        if pid == 0:
            os._exit(0)
        self.addCleanup(os.waitpid, pid, 0)
        time.sleep(.2)
        self.assertIsNone(process_birth.darwin_birth(pid))
        self.assertFalse(apply.process_matches_token(pid, 'darwin:1:1'))
        self.assertIsNone(process_birth.darwin_birth(0))
        self.assertIsNone(process_birth.darwin_birth(2 ** 30))

    def test_process_outside_signal_authority_is_not_waited_for(self):
        launchd_token = apply.process_start_token(1)
        self.assertEqual(launchd_token, '')  # pid 1 is excluded before any lookup
        syslogd = subprocess.run(['pgrep', '-x', 'syslogd'], capture_output=True, text=True)
        pid = int(syslogd.stdout.split()[0])
        self.assertFalse(apply.process_matches_token(pid, apply.process_start_token(pid)))


if __name__ == '__main__':
    unittest.main()
