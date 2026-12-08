"""A Windows session must end when its child exits, even if ConPTY never delivers EOF."""
import threading
import time
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
import termpty


class FakeProc:
    def __init__(self, *, eof_after_exit):
        self.exited = threading.Event()
        self.eof_after_exit = eof_after_exit
        self.released = threading.Event()
        self.exitstatus = None

    def read(self, _size):
        self.exited.wait()
        if self.eof_after_exit:
            raise EOFError
        self.released.wait()
        raise EOFError

    def isalive(self):
        return not self.exited.is_set()

    def exit(self, code):
        self.exitstatus = code
        self.exited.set()


class WindowsExit(unittest.TestCase):
    def run_session(self, proc):
        closed = []
        sess = {'id': 'win-exit', 'pid': 4242, 'proc': proc, 'buf': bytearray(),
                'on_close': closed.append, 'alive': True}
        self.addCleanup(proc.released.set)
        with mock.patch.dict(termpty._PTY, {'win-exit': sess}), \
             mock.patch.object(termpty, '_WIN_EXIT_POLL_S', .01), \
             mock.patch.object(termpty, '_WIN_EXIT_DRAIN_S', .05):
            for target in (termpty._win_reader, termpty._win_exit_watch):
                threading.Thread(target=target, args=(sess,), daemon=True).start()
            time.sleep(.03)
            self.assertTrue(sess['alive'])
            self.assertEqual(closed, [])
            proc.exit(7)
            deadline = time.monotonic() + 5
            while not closed and time.monotonic() < deadline:
                time.sleep(.01)
            # A late EOF must not report the same exit twice.
            proc.released.set()
            time.sleep(.1)
        self.assertFalse(sess['alive'])
        self.assertEqual([info['code'] for info in closed], [7])

    def test_exit_is_reported_when_eof_never_arrives(self):
        self.run_session(FakeProc(eof_after_exit=False))

    def test_normal_eof_reports_exit_once(self):
        self.run_session(FakeProc(eof_after_exit=True))


if __name__ == '__main__':
    unittest.main()
