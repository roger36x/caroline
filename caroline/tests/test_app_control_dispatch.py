"""Wake hints and dispatch: isolated SQLite only; no network, user data or shell."""
import threading
import time
from unittest import mock

from test_app_control_browser_ac import Base, APPS
from test_app_control_runtime import DESK_APP
from app_control.runtime import AppControlError


class Dispatch(Base):
    def other(self, key, session='s2'):
        self.rt.offer('browser', key, 'w', session_id=session)
        return self.rt.claim(session, 'browser', key)['id']

    def start_waiter(self):
        entered = threading.Event()
        done = threading.Event()
        result = []
        original = self.rt._dispatch_changed.wait_for

        def wait_for(*args, **kwargs):
            entered.set()
            return original(*args, **kwargs)

        def worker():
            try:
                result.append(self.rt.wait_for_dispatch('desk', 1.2))
            finally:
                done.set()

        with mock.patch.object(self.rt._dispatch_changed, 'wait_for', wait_for):
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 2)
            self.assertTrue(entered.wait(1))
        return done, result

    def take(self):
        return self.rt.next_operation('browser', wake=True)

    def test_idle_hint_only_skips_when_expiry_has_no_work(self):
        self.assertFalse(self.rt.dispatch_idle())
        self.rt.pause(self.lease)
        self.assertFalse(self.rt.dispatch_idle())
        self.rt.revoke(self.lease)
        self.assertTrue(self.rt.dispatch_idle())
        # An enqueue in the interval between two waits is not lost.
        other = self.other('another')
        self.rt.inspect(other, 's2')
        self.assertFalse(self.rt.dispatch_idle())
        self.assertEqual(self.rt.wait_for_dispatch('desk', 0), 'browser')
        self.assertEqual(self.take()['resource_id'], 'another')

    def test_expiration_must_be_swept_before_idle(self):
        self.now[0] += 3600
        self.assertFalse(self.rt.dispatch_idle())
        self.assertIsNone(self.take())
        self.assertTrue(self.rt.dispatch_idle())
        self.rt.offer('browser', 'offered', 'w', session_id='s2')
        self.assertFalse(self.rt.dispatch_idle())

    def test_wait_releases_db_and_only_hints_then_pause_wins(self):
        done, result = self.start_waiter()
        with self.rt._lock:
            self.assertFalse(self.rt.db.in_transaction)
        with self.assertRaisesRegex(AppControlError, 'wake_already_waiting'):
            self.rt.wait_for_dispatch('browser', 0)
        op = self.rt.inspect(self.lease, 's1')
        self.assertTrue(done.wait(1))
        self.assertEqual(result, ['browser'])
        self.assertEqual(self.rt.get_operation(op['id'])['status'], 'queued')
        self.rt.pause(self.lease)
        self.assertIsNone(self.take())
        self.assertEqual(self.rt.wait_for_dispatch('browser', .02), '')

    def test_approval_required_and_claim_still_uses_lifecycle_gate(self):
        op = self.rt.act(self.lease, 's1', 'click', {'selector': '#x'}, idempotency_key='one')
        self.assertEqual(self.rt.wait_for_dispatch('browser', 0), '')
        self.assertFalse(self.rt.dispatch_idle())
        done, result = self.start_waiter()
        self.rt.approve(op['id'], True)
        self.assertTrue(done.wait(1))
        self.assertEqual(result, ['browser'])
        with mock.patch('lifecycle.begin', return_value=False):
            self.assertIsNone(self.take())
        self.assertEqual(self.take()['id'], op['id'])
        self.assertFalse(self.rt.dispatch_idle())
        self.assertIsNone(self.take())
        self.assertEqual(self.rt.wait_for_dispatch('desk', 0), '')

    def test_desk_and_browser_ready_before_wait_use_host_preference(self):
        self.rt.apps_provider = lambda: [*APPS, DESK_APP]
        key = 'desk-window:fixture:navigation'
        self.rt.offer('desk', key, 'fixture', session_id='s1')
        lease = self.rt.claim('s1', 'desk', key)['id']
        self.rt.inspect(lease, 's1', 'surface')
        self.rt.inspect(self.lease, 's1')
        for first in ('desk', 'browser'):
            self.assertEqual(self.rt.wait_for_dispatch(first, 0), first)
            self.assertEqual(self.rt.host_status(first)['status'], 'online')
        self.assertEqual(self.rt.next_operation('desk', wake=True)['resource_id'], key)
        self.assertEqual(self.rt.wait_for_dispatch('desk', 0), 'browser')

    def test_sessions_rotate_same_resource_serializes_two_read_cap(self):
        second = self.other('two', 's1')
        third = self.other('three', 's2')
        fourth = self.other('four', 's3')
        for lease, sid in [(self.lease, 's1'), (self.lease, 's1'), (second, 's1'), (third, 's2'), (fourth, 's3')]:
            self.rt.inspect(lease, sid)
        first = self.take()
        self.assertEqual(first['resource_id'], 'tab-1')
        other = self.take()
        self.assertEqual(other['session_id'], 's2')
        self.assertIsNone(self.take())
        self.assertEqual(self.rt.wait_for_dispatch('browser', 0), '')
        self.rt.complete(other['id'], True, {})
        self.assertEqual(self.rt.wait_for_dispatch('desk', 0), 'browser')
        other = self.take()
        self.assertEqual(other['session_id'], 's3')
        self.rt.complete(other['id'], True, {})
        self.assertEqual(self.take()['resource_id'], 'two')

    def test_input_drains_reads_and_does_not_overlap(self):
        other = self.other('two')
        self.rt.inspect(self.lease, 's1')
        read = self.take()
        self.rt.inspect(self.lease, 's1')
        write = self.rt.act(other, 's2', 'fill', {'selector': '#x', 'value': 'sample'})
        self.assertIsNone(self.take())
        self.assertEqual(self.rt.wait_for_dispatch('browser', 0), '')
        self.rt.complete(read['id'], True, {})
        self.assertEqual(self.take()['id'], write['id'])
        self.assertIsNone(self.take())
        done, result = self.start_waiter()
        self.rt.complete(write['id'], True, {})
        self.assertTrue(done.wait(1))
        self.assertEqual(result, ['browser'])

    def test_delayed_probe_wakes_on_clock_without_replaying_input(self):
        self.rt.clock = time.time
        self.rt.db.execute('UPDATE leases SET expires_at=?', (time.time() + 300,))
        self.rt.db.commit()
        op = self.rt.act(self.lease, 's1', 'click', {'selector': '#x', 'wait_for': {'selector': '#done'}},
                         idempotency_key='wait')
        self.rt.approve(op['id'], True)
        self.assertEqual(self.take()['name'], 'click')
        self.rt.complete(op['id'], True, {'action_executed': True})
        probe = self.take()
        self.rt.complete(op['id'], False, error='wait_timeout', dispatch_id=probe['dispatch_id'])
        self.rt.act(self.lease, 's1', 'fill', {'selector': '#field', 'value': 'x'})
        self.assertEqual(self.rt.wait_for_dispatch('browser', .02), '')
        self.assertEqual(self.rt.wait_for_dispatch('browser', 1.5), 'browser')
        resumed = self.take()
        self.assertEqual((resumed['id'], resumed['name']), (op['id'], 'wait'))
        self.assertNotEqual(resumed['dispatch_id'], probe['dispatch_id'])

    def test_shutdown_drains_a_wait_and_releases_slot(self):
        done, result = self.start_waiter()
        self.rt.close()
        self.assertTrue(done.wait(1))
        self.assertEqual(result, [''])
        self.assertFalse(self.rt._dispatch_waiting)
        self.assertFalse(self.rt.dispatch_idle())
