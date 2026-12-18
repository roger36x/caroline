"""Same-document filter previews must not extend write authority or persist page text."""
import copy
import json
import sys
from unittest import mock

from test_app_control_browser_ac import APPS, Base, load_cli
from app_control.runtime import AppControlError, AppControlRuntime
from app_control.manifest import validate_agent_control


class FilterPreview(Base):
    def setUp(self):
        super().setUp()
        self.observe()
        self.spec = {'scope': '#results', 'max_nodes': 2}
        self.input = {'node_id': '1:n3', 'value': 'month',
                      'wait_for': {'selector': '#results', 'state': 'visible'}}

    def request(self, **changes):
        return self.rt.act(self.lease, 's1', 'select', {**self.input, **changes}, '1:7', 'filter',
                           observe_after=self.spec)

    def claim(self):
        return self.rt.next_operation('browser', filter_summary_v1=True)

    def start(self):
        self.rt.host_seen('browser', filter_summary_v1=True)
        self.request()
        op = self.claim()
        self.assertEqual(op['name'], 'select')
        self.assertTrue(op['dispatch_id'])
        self.assertNotIn('observe_after', op['input'])
        self.assertEqual(self.rt.complete(op['id'], True)['status'], 'running')
        self.rt.complete(op['id'], True, {'action_executed': True}, observation_version='1:9',
                         dispatch_id=op['dispatch_id'])
        wait = self.claim()
        self.assertEqual(wait['name'], 'wait')
        self.assertNotEqual(wait['dispatch_id'], op['dispatch_id'])
        self.assertEqual(wait['observe_after']['operation'], op['id'])
        return wait

    def finish(self, op, **changes):
        raw = {'resource_id': 'tab-1', 'scope': '#results', 'observation_version': '1:10',
               'truncated': False, 'buttons': [{'name': 'example-only', 'disabled': False, 'node_id': 'discard'}],
               'text': 'not-requested', **changes}
        self.rt.complete(op['id'], True, {'_filter_summary': raw}, observation_version='1:10',
                         dispatch_id=op['dispatch_id'])
        return self.rt.receipt(op['id'], 's1')

    def test_cli_explicit_preview_does_not_fall_back_to_act(self):
        cli = load_cli()
        argv = ['app-control', '--session', 's1', '--lease', self.lease, 'act', 'select', '--input',
                json.dumps(self.input), '--expected-version', '1:7', '--idempotency-key', 'filter',
                '--observe-after', json.dumps(self.spec)]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(cli, 'request', side_effect=RuntimeError('404')) as request:
            with self.assertRaisesRegex(RuntimeError, '404'):
                cli.main()
        request.assert_called_once()
        path, body = request.call_args.args
        self.assertEqual(path, '/workbench/app-control/act-observe')
        self.assertEqual(body['observe_after'], self.spec)
        self.assertEqual(body['input'], self.input)

    def test_legacy_and_downgrade_reject_before_input(self):
        with self.assertRaisesRegex(AppControlError, 'observe_after_unsupported'):
            self.request()
        self.rt.host_seen('browser', filter_summary_v1=True)
        op = self.request()
        self.assertIsNone(self.rt.next_operation('browser'))
        self.assertEqual(self.rt.receipt(op['id'])['error'], 'observe_after_unsupported')

    def test_scope_and_target_are_strict(self):
        for bad in ('*', '#a > button', '#results,body', False):
            with self.assertRaisesRegex(AppControlError, 'invalid_observe_after'):
                self.spec['scope'] = bad
                self.request()
        self.spec['scope'] = '#results'
        for changes in ({'node_id': '2:n3'}, {'selector': '#period'}, {'wait_for': {'selector': '#other'}}):
            with self.assertRaisesRegex(AppControlError, 'invalid_observe_after'):
                self.request(**changes)
        self.assertIsNone(self.claim())

    def test_preview_is_session_scoped_short_lived_and_not_a_write_guard(self):
        op = self.start()
        saved = self.finish(op)
        self.assertTrue(saved['output']['requires_reinspect'])
        self.assertEqual(saved['output']['observation']['buttons'], [{'name': 'example-only', 'disabled': False}])
        with self.assertRaises(AppControlError):
            self.rt.receipt(op['id'], 's2')
        for data in (self.rt.receipt(op['id']), self.rt.trace(op['id'], 's1')):
            self.assertNotIn('example-only', json.dumps(data))
        self.assertNotIn('example-only', '\n'.join(self.rt.db.iterdump()))
        with mock.patch('app_control.runtime.time.monotonic', return_value=10**12):
            self.assertEqual(self.rt.receipt(op['id'], 's1')['output']['observation_error'], 'preview_expired')
        self.assertFalse(self.rt._filter_cache)

    def test_wrong_resource_invalidates_preview_and_preserves_action_evidence(self):
        op = self.start()
        saved = self.finish(op, resource_id='wrong')
        self.assertEqual(saved['error'], 'filter_context_changed')
        self.assertTrue(saved['output']['action_executed'])
        self.assertFalse(saved['output']['condition_met'])
        self.assertNotIn('observation', saved['output'])
        self.assertIsNone(self.claim())

    def test_excess_buttons_keep_condition_but_not_preview(self):
        saved = self.finish(self.start(), buttons=[{'name': 'a', 'disabled': False}] * 3)
        self.assertTrue(saved['output']['condition_met'])
        self.assertEqual(saved['output']['observation_error'], 'scope_truncated')
        self.assertNotIn('observation', saved['output'])

    def test_pause_revokes_preview_even_after_resume(self):
        op = self.start()
        self.finish(op)
        self.rt.pause(self.lease)
        self.rt.resume(self.lease)
        self.assertNotIn('observation', self.rt.receipt(op['id'], 's1')['output'])
        self.assertTrue(self.rt.get_lease(self.lease)['needs_inspect'])

    def test_fence_cancels_enqueued_inputs_and_lifts_only_after_document(self):
        self.rt.host_seen('browser', filter_summary_v1=True)
        select = self.request()
        queued = self.rt.act(self.lease, 's1', 'fill', {'selector': '#name', 'value': 'demo'})
        guarded = self.rt.act(self.lease, 's1', 'click', {'selector': '#save'}, idempotency_key='save')
        op = self.start()
        for item in (queued, guarded):
            self.assertEqual(self.rt.receipt(item['id'])['error'], 'filter_reinspect_required')
        self.finish(op)
        self.assertEqual(self.request()['id'], select['id'])
        for version in ('', '1:7', '1:10'):
            with self.assertRaisesRegex(AppControlError, 'filter_reinspect_required'):
                self.rt.act(self.lease, 's1', 'fill', {'selector': '#name', 'value': 'demo'}, version)
        self.assertIsNone(self.claim())
        self.observe()
        self.assertNotIn('observation', self.rt.receipt(op['id'], 's1')['output'])
        self.assertEqual(self.rt.act(self.lease, 's1', 'fill', {'selector': '#name', 'value': 'demo'}, '1:7')['status'], 'queued')

    def test_undeclared_or_sensitive_observation_cannot_be_read_via_filter(self):
        apps = copy.deepcopy(APPS)
        self.rt.apps_provider = lambda: apps
        control = apps[0]['agent_control']
        select = next(x for x in control['actions'] if x['name'] == 'select')
        select.pop('observe_after')
        for sensitive in (False, True):
            if sensitive:
                select['observe_after'] = 'filter_summary_v1'
                next(x for x in control['observations'] if x['name'] == 'document')['sensitive'] = True
            self.assertNotIn('observe_after', self.rt.host_seen('browser', filter_summary_v1=True))
            with self.assertRaisesRegex(AppControlError, 'observe_after_unsupported'):
                self.request()
        select['observe_after'] = 'unknown'
        self.assertTrue(any('observe_after' in error for error in validate_agent_control(control)))

    def test_bounds_and_byte_budget(self):
        for limit in (0, 41, False, 1.0, '2'):
            self.spec['max_nodes'] = limit
            with self.assertRaisesRegex(AppControlError, 'invalid_observe_after'):
                self.request()
        self.spec['max_nodes'] = 40
        result = self.finish(self.start(), buttons=[{'name': '例' * 120, 'disabled': False}] * 40)
        self.assertEqual(result['output']['observation_error'], 'scope_truncated')
        self.assertNotIn('observation', result['output'])

    def test_cache_global_limit_and_revoke(self):
        op = self.start()
        self.rt._filter_cache.update({str(i): ('prior', 10**12, {}) for i in range(32)})
        self.finish(op)
        self.assertEqual(len(self.rt._filter_cache), 32)
        self.assertNotIn('0', self.rt._filter_cache)
        self.rt.revoke(self.lease)
        self.assertNotIn(self.lease, self.rt._filter_cache)
        self.assertNotIn('observation', self.rt.receipt(op['id'], 's1')['output'])

    def test_first_receipt_changed_document_stops_before_wait(self):
        self.rt.host_seen('browser', filter_summary_v1=True)
        self.request()
        op = self.claim()
        self.rt.complete(op['id'], True, {'effect_verified': True, 'selected_values': ['discard-me']},
                         observation_version='2:1', dispatch_id=op['dispatch_id'])
        receipt = self.rt.receipt(op['id'], 's1')
        self.assertEqual(receipt['error'], 'filter_context_changed')
        self.assertFalse(receipt['output']['effect_verified'])
        self.assertTrue(receipt['output']['action_executed'])
        self.assertNotIn('discard-me', '\n'.join(self.rt.db.iterdump()))
        self.assertIsNone(self.claim())

    def test_wait_cannot_backdate_or_hide_missing_evidence(self):
        for i, version in enumerate(('1:8', '2:9', '1:10')):
            if i:
                self.observe()
                self.lease = self._new_tab(str(i))
            op = self.start()
            self.rt.complete(op['id'], True, {'target_value': 'discard-me'}, observation_version=version,
                             dispatch_id=op['dispatch_id'])
            receipt = self.rt.receipt(op['id'], 's1')
            self.assertEqual(receipt['error'], 'filter_context_changed')
            self.assertFalse(receipt['output']['condition_met'])
            self.assertNotIn('discard-me', '\n'.join(self.rt.db.iterdump()))

    def _new_tab(self, key):
        self.rt.offer('browser', key, 'w1', session_id='s1')
        self.lease = self.rt.claim('s1', 'browser', key)['id']
        self.observe()
        return self.lease

    def restart(self):
        path = self.rt.db_path
        self.rt.close()
        self.rt = AppControlRuntime(path, apps_provider=lambda: APPS, clock=lambda: self.now[0],
                                    evidence_dir=self.tmp.name)

    def test_restart_reissues_only_probe_and_late_receipt_is_discarded(self):
        old = self.start()
        self.restart()
        probe = self.claim()
        self.assertEqual(probe['name'], 'wait')
        self.assertNotEqual(probe['dispatch_id'], old['dispatch_id'])
        self.assertEqual(self.rt.complete(old['id'], True, dispatch_id=old['dispatch_id'])['status'], 'running')
        self.assertIn('observation', self.finish(probe)['output'])
        self.restart()
        self.assertNotIn('observation', self.rt.receipt(old['id'], 's1')['output'])
        self.assertIsNone(self.claim())

    def test_downgrade_during_wait_does_not_reissue_select(self):
        probe = self.start()
        self.restart()
        self.assertIsNone(self.rt.next_operation('browser'))
        result = self.rt.receipt(probe['id'], 's1')
        self.assertEqual(result['error'], 'observe_after_unsupported')
        self.assertTrue(result['output']['action_executed'])
        self.assertIsNone(self.claim())

    def test_pause_during_wait_never_exposes_late_results(self):
        op = self.start()
        self.rt.pause(self.lease)
        saved = self.finish(op)
        self.assertNotIn('observation', saved['output'])
        self.assertFalse(self.rt._filter_cache)
