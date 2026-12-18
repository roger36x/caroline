"""发布流程等待、断线恢复与人工交接；仅使用临时数据库和模拟宿主。"""
import os
from test_app_control_browser_ac import Base, APPS
from app_control.runtime import AppControlError, AppControlRuntime


class ReleaseWait(Base):
    def begin(self, condition=None):
        return self.rt.act(self.lease, 's1', 'wait', condition or {
            'selector': '#continue', 'state': 'enabled', 'timeout_ms': 1000000})

    def finish(self, dispatched, ok=True, error=''):
        return self.rt.complete(dispatched['id'], ok, {'url': 'https://test/release'}, error,
                                '1:8', dispatched['dispatch_id'])

    def restart(self):
        path = self.rt.db_path
        self.rt.close()
        self.rt = AppControlRuntime(path, apps_provider=lambda: APPS,
                                    clock=lambda: self.now[0], evidence_dir=os.path.join(self.tmp.name, 'ev'))
        self.rt.NOTIFY_DELAY_S = 10 ** 6

    def test_fifteen_minute_wait_has_short_probes_and_fixed_deadline(self):
        op = self.begin()
        first = self.rt.next_operation('browser')
        self.assertLessEqual(first['input']['timeout_ms'], 1000)
        pending = self.finish(first, False, 'wait_timeout')
        self.assertEqual(pending['status'], 'queued')
        self.assertIsNone(self.rt.next_operation('browser'))
        self.now[0] += 900
        self.restart()
        second = self.rt.next_operation('browser')
        self.assertEqual(second['id'], op['id'])
        self.assertEqual(second['wait_deadline'], 2000)
        done = self.finish(second)
        self.assertEqual(done['status'], 'succeeded')
        self.assertTrue(done['output']['condition_met'])

    def test_lost_probe_and_late_receipt_do_not_finish_new_attempt(self):
        self.begin()
        first = self.rt.next_operation('browser')
        self.now[0] += 6
        self.assertIsNone(self.rt.next_operation('browser'))
        self.now[0] += 1
        second = self.rt.next_operation('browser')
        self.assertNotEqual(first['dispatch_id'], second['dispatch_id'])
        self.assertEqual(self.finish(first)['status'], 'running')
        self.assertEqual(self.finish(second)['status'], 'succeeded')

    def test_restart_during_probe_reissues_only_read(self):
        self.begin()
        first = self.rt.next_operation('browser')
        self.restart()
        second = self.rt.next_operation('browser')
        self.assertEqual(second['name'], 'wait')
        self.assertNotEqual(second['dispatch_id'], first['dispatch_id'])
        self.assertEqual(self.finish(first)['status'], 'running')
        self.assertEqual(self.finish(second)['status'], 'succeeded')

    def test_wait_deadline_survives_restarts_and_offline_host(self):
        op = self.begin({'selector': '#done', 'timeout_ms': 10000})
        self.rt.next_operation('browser')
        self.now[0] += 11
        self.restart()
        self.assertIsNone(self.rt.next_operation('browser'))
        self.assertEqual(self.rt.get_operation(op['id'])['error'], 'wait_timeout')

    def test_postcondition_does_not_replay_approved_click(self):
        op = self.rt.act(self.lease, 's1', 'click', {
            'selector': '#publish', 'wait_for': {'selector': '[role=dialog]', 'state': 'visible',
                                               'timeout_ms': 10000}}, idempotency_key='publish-once')
        self.rt.approve(op['id'], True, 'ui_user')
        click = self.rt.next_operation('browser')
        self.assertEqual(click['name'], 'click')
        pending = self.rt.complete(click['id'], True, {'clicked': True}, observation_version='1:8')
        self.assertTrue(pending['output']['action_executed'])
        self.restart()
        probe = self.rt.next_operation('browser')
        self.assertEqual(probe['name'], 'wait')
        self.finish(probe, False, 'wait_timeout')
        self.now[0] += 11
        failed = self.rt.get_operation(op['id'])
        self.assertEqual(failed['error'], 'postcondition_timeout')
        self.assertTrue(failed['output']['action_executed'])
        repeated = self.rt.act(self.lease, 's1', 'click', op['input'], idempotency_key='publish-once')
        self.assertEqual(repeated['id'], op['id'])
        self.assertIsNone(self.rt.next_operation('browser'))

    def test_inflight_write_is_never_replayed_on_restart(self):
        op = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish',
            'wait_for': {'selector': '[role=dialog]'}}, idempotency_key='uncertain')
        self.rt.approve(op['id'], True, 'ui_user')
        self.rt.next_operation('browser')
        self.restart()
        self.assertIsNone(self.rt.next_operation('browser'))
        self.assertEqual(self.rt.get_operation(op['id'])['error'], 'runtime_restarted_during_execution')

    def lost_write(self, restart):
        self.observe()
        def click(key):
            return self.rt.act(self.lease, 's1', 'click', {'selector': '#publish'}, idempotency_key=key)
        original = click('once')
        self.rt.approve(original['id'], True)
        self.assertEqual(self.rt.next_operation('browser', wake=True)['id'], original['id'])
        queued = click('queued')
        self.rt.approve(queued['id'], True)
        pending = click('pending')
        reload_op = self.rt.act(self.lease, 's1', 'reload', {})
        self.now[0] += 11
        if restart:
            self.restart()
        self.assertIsNone(self.rt.next_operation('browser', wake=not restart), 'another input was dispatched')
        saved = self.rt.receipt(original['id'], 's1')
        self.assertEqual(saved['status'], 'failed')  # dispatch failed to confirm, not evidence of no effect
        self.assertEqual(saved['output']['outcome'], 'unknown')
        self.assertTrue(saved['output']['execution_uncertain'])
        self.assertTrue(saved['output']['requires_reinspect'])
        self.assertEqual(saved['next_step'], 'verify_outcome_do_not_replay')
        self.assertTrue(self.rt.trace(original['id'], 's1')['output']['execution_uncertain'])
        for op in (queued, pending, reload_op):
            self.assertEqual(self.rt.get_operation(op['id'])['status'], 'cancelled')
        blank = self.rt.inspect(self.lease, 's1')
        self.assertEqual(self.rt.next_operation('browser')['id'], blank['id'])
        self.rt.complete(blank['id'], True, {'url': 'about:blank'})
        with self.assertRaisesRegex(AppControlError, 'unconfirmed_write_reinspect_required'):
            self.rt.act(self.lease, 's1', 'reload', {})
        self.assertEqual(self.rt.complete(original['id'], True, {'clicked': True}), saved)
        self.assertEqual(click('once'), saved)
        with self.assertRaisesRegex(AppControlError, 'reinspect_required'):
            click('new')
        self.observe()
        self.assertIsNone(self.rt.next_operation('browser', wake=True))
        self.assertEqual(click('once'), saved)
        self.assertEqual(click('new')['status'], 'waiting_user')

    def test_lost_write_does_not_cancel_other_tabs_or_mark_lost_reads_uncertain(self):
        self.rt.offer('browser', 'other', 'w', session_id='s2')
        other = self.rt.claim('s2', 'browser', 'other')['id']
        write = self.rt.act(self.lease, 's1', 'click', {'selector': '#x'}, idempotency_key='once')
        self.rt.approve(write['id'], True)
        self.assertEqual(self.rt.next_operation('browser')['id'], write['id'])
        read = self.rt.inspect(other, 's2')
        self.now[0] += 11
        self.assertEqual(self.rt.next_operation('browser', wake=True)['id'], read['id'])
        self.now[0] += 16
        self.assertIsNone(self.rt.receipt(read['id'], 's2')['output'])
        self.assertFalse(self.rt.get_lease(other)['needs_inspect'])
        self.assertTrue(self.rt.get_lease(self.lease)['needs_inspect'])

    def test_redelegation_during_inflight_write_preserves_uncertainty(self):
        op = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish'}, idempotency_key='once')
        self.rt.approve(op['id'], True)
        self.assertEqual(self.rt.next_operation('browser')['id'], op['id'])
        self.rt.offer('browser', 'tab-1', 'w1', session_id='s2')
        other = self.rt.claim('s2', 'browser', 'tab-1')['id']
        saved = self.rt.receipt(op['id'], 's1')
        self.assertEqual(saved['next_step'], 'verify_outcome_do_not_replay')
        self.assertEqual(self.rt.complete(op['id'], True, {'clicked': True}), saved)
        self.assertNotIn(op['id'], str(self.rt.resources('s2')))
        for action in ('reload', 'close'):
            with self.assertRaisesRegex(AppControlError, 'unconfirmed_write_reinspect_required'):
                self.rt.act(other, 's2', action, {}, idempotency_key='other')
        doc = self.run_op(self.rt.inspect(other, 's2'), output={'url': 'https://new.test/'}, version='1:7')
        self.assertNotIn(op['id'], str(doc))
        self.assertIsNone(self.rt.next_operation('browser'))

    def test_legacy_unowned_snapshot_does_not_supply_approval_after_new_read(self):
        old = self.observe()
        pending = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish'}, '1:7', 'pending')
        queued = self.rt.act(self.lease, 's1', 'fill', {'selector': '#field', 'value': 'x'})
        # Simulate a pre-ownership database, including a pending and a queued input.
        with self.rt.db:
            self.rt.db.execute('ALTER TABLE observations DROP COLUMN lease_id')
        self.restart()
        self.assertEqual(self.rt.resources('s1')[0]['title'], '')
        self.assertEqual(self.rt.trace(old['id'], 's1')['page']['title'], '')
        self.assertEqual(self.rt.receipt(old['id'], 's1')['output']['title'], '发布管理')
        for op in (pending, queued):
            self.assertEqual(self.rt.get_operation(op['id'])['status'], 'cancelled')
        self.observe(title='new')
        with self.assertRaises(AppControlError):
            self.rt.approve(pending['id'], True)
        self.restart()
        self.assertEqual(self.rt.resources('s1')[0]['title'], 'new')
        self.assertIsNone(self.rt.next_operation('browser'))

    def test_lost_write_timeout_blocks_following_inputs(self):
        self.lost_write(False)

    def test_lost_write_restart_blocks_following_inputs(self):
        self.lost_write(True)

    def test_human_intervention_cancels_old_work_and_requires_fresh_inspect(self):
        self.observe()
        op = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish'}, idempotency_key='old')
        self.rt.approve(op['id'], True, 'ui_user')
        self.rt.pause(self.lease)
        self.rt.resume(self.lease)
        self.assertIsNone(self.rt.next_operation('browser'))
        self.assertEqual(self.rt.get_operation(op['id'])['status'], 'cancelled')
        with self.assertRaisesRegex(AppControlError, 'reinspect_required'):
            self.rt.act(self.lease, 's1', 'click', {'selector': '#publish'}, idempotency_key='new')
        self.observe(url='https://test/different-release')
        new = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish'}, idempotency_key='new')
        self.assertEqual(new['status'], 'waiting_user')

    def test_old_inspect_cannot_unlock_handoff(self):
        op = self.rt.inspect(self.lease, 's1')
        self.rt.next_operation('browser')
        self.rt.pause(self.lease)
        self.rt.resume(self.lease)
        self.rt.complete(op['id'], True, {'url': 'https://test/old'}, observation_version='1:7')
        self.assertTrue(self.rt.get_lease(self.lease)['needs_inspect'])

    def test_pause_ends_durable_wait(self):
        op = self.begin()
        probe = self.rt.next_operation('browser')
        self.rt.pause(self.lease)
        self.rt.resume(self.lease)
        self.assertEqual(self.finish(probe)['status'], 'cancelled')
        self.assertEqual(self.rt.get_operation(op['id'])['error'], 'human_intervention_reinspect_required')

    def test_failure_condition_and_resource_change_are_terminal(self):
        for error in ('wait_aborted', 'resource_changed', 'invalid_selector', 'locator_ambiguous'):
            op = self.begin()
            probe = self.rt.next_operation('browser')
            self.assertEqual(self.finish(probe, False, error)['error'], error)
            self.assertEqual(self.rt.get_operation(op['id'])['status'], 'failed')

    def test_new_read_does_not_shorten_long_wait_lease(self):
        self.begin({'selector': '#done', 'timeout_ms': 1800000})
        expires = self.rt.get_lease(self.lease)['expires_at']
        self.rt.inspect(self.lease, 's1')
        self.assertEqual(self.rt.get_lease(self.lease)['expires_at'], expires)

    def test_wait_for_is_validated_before_any_click(self):
        for condition in ({}, {'event': 'not_supported'}, {'state': 'enabled'},
                          {'selector': '#done', 'timeout_ms': 1800001},
                          {'locator': {'nth': 1}}, {'selector': '#done', 'arbitrary_js': 'alert(1)'}):
            with self.assertRaises(AppControlError):
                self.rt.act(self.lease, 's1', 'click', {'selector': '#publish', 'wait_for': condition},
                            idempotency_key='bad')
        self.assertIsNone(self.rt.next_operation('browser'))

    def test_trace_does_not_leak_wait_text(self):
        op = self.begin({'text': 'private-business-content', 'timeout_ms': 20000})
        trace = self.rt.trace(op['id'], 's1')
        self.assertNotIn('private-business-content', str(trace))
        self.assertEqual(trace['output']['phase'], 'waiting')

    def test_wait_blocks_queued_write_but_allows_inspection_between_probes(self):
        waiting = self.begin()
        write = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish'}, idempotency_key='later')
        self.rt.approve(write['id'], True, 'ui_user')
        probe = self.rt.next_operation('browser')
        self.assertEqual(probe['id'], waiting['id'])
        self.finish(probe, False, 'wait_timeout')
        self.assertIsNone(self.rt.next_operation('browser'))
        inspect = self.rt.inspect(self.lease, 's1')
        self.assertEqual(self.rt.next_operation('browser')['id'], inspect['id'])

    def test_lease_expiry_cancels_running_probe(self):
        op = self.begin()
        probe = self.rt.next_operation('browser')
        with self.rt.db:
            self.rt.db.execute('UPDATE leases SET expires_at=? WHERE id=?', (self.now[0], self.lease))
        done = self.finish(probe)
        self.assertEqual(done['status'], 'cancelled')
        self.assertEqual(self.rt.get_operation(op['id'])['error'], 'lease_expired')

    def test_navigation_context_loss_retries_only_the_probe(self):
        self.begin()
        probe = self.rt.next_operation('browser')
        self.assertEqual(self.finish(probe, False, 'wait_context_changed')['status'], 'queued')
        self.now[0] += 2
        self.assertEqual(self.rt.next_operation('browser')['name'], 'wait')

    def test_old_approved_version_is_rejected_after_postcondition(self):
        self.observe()
        first = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish',
            'wait_for': {'selector': '[role=dialog]'}}, '1:7', 'first')
        second = self.rt.act(self.lease, 's1', 'click', {'selector': '#confirm'}, '1:7', 'second')
        self.rt.approve(first['id'], True, 'ui_user')
        self.rt.approve(second['id'], True, 'ui_user')
        self.rt.next_operation('browser')
        self.rt.complete(first['id'], True, {'clicked': True}, observation_version='1:8')
        probe = self.rt.next_operation('browser')
        self.finish(probe)
        self.assertIsNone(self.rt.next_operation('browser'))
        self.assertEqual(self.rt.get_operation(second['id'])['error'], 'stale_observation_version')

    def test_click_completing_after_human_pause_does_not_start_postcondition(self):
        op = self.rt.act(self.lease, 's1', 'click', {'selector': '#publish',
            'wait_for': {'selector': '[role=dialog]'}}, idempotency_key='started')
        self.rt.approve(op['id'], True, 'ui_user')
        self.rt.next_operation('browser')
        self.rt.pause(self.lease)
        self.rt.resume(self.lease)
        done = self.rt.complete(op['id'], True, {'clicked': True}, observation_version='1:8')
        self.assertTrue(done['output']['action_executed'])
        self.assertEqual(done['error'], 'human_intervention_reinspect_required')
        self.assertIsNone(self.rt.next_operation('browser'))
