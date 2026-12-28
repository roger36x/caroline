"""Pinned engines through the production Shepherd dispatcher and UI projection."""
import tempfile
import threading
import unittest
from contextlib import ExitStack
from unittest import mock

import pytest
from shepherd_product_fixture import ProductFixture


@pytest.mark.native
class ProductNative(unittest.TestCase):
    def test_claude_auto_window_survives_cold_restart_without_a_catalog(self):
        from shepherd.resident_process import drop
        with tempfile.TemporaryDirectory() as root, ExitStack() as cleanup:
            product = ProductFixture(root)
            cleanup.callback(product.close)
            for index in range(3):
                text = 'first-turn-marker' + ' history item' * 7000 if index == 0 else 'continue'
                ctx = product.context('claude', text)
                ctx['opts']['model'] = 'opus'
                self.assertIsNone(product.dispatch('claude', ctx, use_real_catalog=True))
                runner = ctx['_shepherd_runner']
                diag = runner.connector.admission
                if index == 0:
                    self.assertEqual(diag['window_source'], 'unknown')
                    actual = runner.claude_window.window
                    self.assertGreater(actual, 16384)
                else:
                    self.assertEqual(diag['window_source'], 'claude_usage')
                    self.assertEqual(diag['planning_window'], actual)
                    self.assertGreater(diag['history_tokens'], 16384)
                    self.assertFalse(diag['reason'])
                    self.assertNotIn('_history_reduction', ctx)
                    self.assertIn('first-turn-marker', str(product.model.requests[-1]))
                if index == 1:
                    drop(runner.binding['binding_id'])
                    product.reopen()
            self.assertEqual(len(product.model.requests), 3)

    def test_mixed_summary_and_tail_reach_model_once_after_switch(self):
        from shepherd.harness import ExecutionHarness
        from test_shepherd_unified_storage import JournalRunner
        for engine in ('pi', 'claude', 'codex'):
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as root, ExitStack() as stack:
                product = ProductFixture(root)
                stack.callback(product.close)
                product.context('pi' if engine != 'pi' else 'claude', 'init')
                service = product.adapter.service
                active = service.active(product.sid)
                c, lease = service.connector(active['binding']), active['lease']
                for index, message in enumerate(('archived-violet-37 ' + 'detail ' * 30000, 'recent-green-93')):
                    public = [{'type':'message','role':'assistant','content':[
                        {'type':'output_text','text':message}]}]
                    ExecutionHarness(service.coordinator,c,JournalRunner(c,public)).run(product.sid,
                        lease_id=lease['lease_id'], generation=lease['generation'], prompt='previous',
                        input_public=[{'type':'message','role':'user','content':[
                            {'type':'input_text','text':f'fixture-{index}'}]}])
                ctx = product.context(engine, 'continue')
                with mock.patch('shepherd.execution_budget.model_context_window', return_value=64000):
                    self.assertIsNone(product.dispatch(engine,ctx))
                record = ctx['_history_reduction']
                self.assertTrue(record['fullTail'])
                self.assertEqual((record['loadedRounds'],record['totalRounds']), (1,2))
                for marker in ('archived-violet-37','recent-green-93'):
                    self.assertEqual(str(product.model.requests[-1]).count(marker),1)
                product.reopen()
                self.assertIsNone(product.turn(engine, 'resume')[0])
                for marker in ('archived-violet-37','recent-green-93'):
                    self.assertEqual(str(product.model.requests[-1]).count(marker),1)

    def test_pi_system_transcript_survives_reopen_and_following_turn(self):
        with tempfile.TemporaryDirectory() as root:
            product = ProductFixture(root)
            try:
                for index in range(3):
                    if index == 1:
                        product.reopen()
                    error, ctx = product.turn('pi', 'verify Pi transcript and continuation')
                    self.assertIsNone(error)
                    self.assertNotIn('_projection_failures', ctx)
                    self.assertTrue(ctx['parts'])
                state = product.adapter.service.coordinator.state(product.sid)
                self.assertIsNone(state.get('active_turn'))
                self.assertEqual([turn['outcome'] for turn in state['turns']], ['completed'] * 3)
            finally:
                product.close()

    def test_four_engines_send_compact_switch_and_continue(self):
        with tempfile.TemporaryDirectory() as root, ExitStack() as cleanup:
            product = ProductFixture(root)
            cleanup.callback(product.close)
            engines = ('claude','pi','codex','claude','pi')
            for index,engine in enumerate(engines):
                with self.subTest(engine=engine):
                    if index==4:
                        product.reopen()
                    error,ctx = product.turn(engine,'hello from product fixture' +
                        (' archived detail' * 16000 if engine in ('claude','pi') else ''))
                    self.assertIsNone(error)
                    self.assertNotIn('_projection_failures',ctx)
                    self.assertTrue(ctx['parts'])
                    if engine in ('claude','pi','codex'):
                        from engine_adapters.command_manifest import resolve
                        available=product.adapter.compact_available(product.sid)
                        self.assertTrue(available)
                        manifest=resolve(engine=engine,shepherd=True,caps={'compact':available})
                        self.assertIn('/compact',[c['name'] for c in manifest['commands']])
                        result,ctx = product.compact(engine)
                        self.assertTrue(result['ok'],result)
                        self.assertIsNotNone(ctx['_shepherd_runner'].checkpoint)
                        self.assertNotIn('_projection_failures',ctx)
                        error,ctx = product.turn(engine,'continue after compact')
                        self.assertIsNone(error)
                        self.assertNotIn('_projection_failures',ctx)
            state=product.adapter.service.coordinator.state(product.sid)
            self.assertIsNone(state.get('active_turn'))
            self.assertTrue(all(t['outcome']=='completed' for t in state['turns']))

    def test_clear_removes_earlier_turns_from_the_real_model_request(self):
        for engine in ('claude', 'pi', 'codex'):
            for restart in (False, True):
                with self.subTest(engine=engine, restart=restart), \
                        tempfile.TemporaryDirectory() as root, ExitStack() as cleanup:
                    product = ProductFixture(root)
                    cleanup.callback(product.close)
                    self.assertIsNone(product.turn(engine, 'cleared-violet-37')[0])
                    self.assertIsNone(product.turn(engine, 'cleared-amber-52')[0])
                    self.assertIn('cleared-violet-37', str(product.model.requests[-1]))
                    # Ledger only: a host that outlives the clear must not be reused either.
                    if restart:
                        self.assertEqual(product.adapter.clear_context(product.sid)['result'], 'success')
                        product.reopen()
                    else:
                        product.adapter.service.coordinator.clear_context(product.sid)
                    start = len(product.model.requests)
                    self.assertIsNone(product.turn(engine, 'fresh-green-93')[0])
                    self.assertIsNone(product.turn(engine, 'fresh-blue-11')[0])
                    other = 'pi' if engine != 'pi' else 'codex'
                    self.assertIsNone(product.turn(other, 'after-switch')[0])
                    requests = product.model.requests[start:]
                    self.assertTrue(requests)
                    self.assertNotIn('cleared-', str(requests))
                    self.assertIn('fresh-green-93', str(requests[-1]))

    def test_display_failure_preserves_archive_terminal_and_following_turn(self):
        for engine in ('claude','pi','codex'):
            with self.subTest(engine=engine),tempfile.TemporaryDirectory() as root:
                product = ProductFixture(root)
                try:
                    ctx=product.context(engine,'hello with display failure')
                    worker=product.adapter._worker(engine)
                    method='_app_event' if engine == 'codex' else 'handle_event'
                    handler=getattr(worker,method)
                    failed=[]
                    def broken(*args):
                        event=args[0]
                        name=event if isinstance(event,str) else event['type']
                        if name in ('stream_event','message_update','item/started') and not failed:
                            failed.append(name)
                            raise AttributeError('synthetic display regression')
                        return handler(*args)
                    with mock.patch.object(worker,method,side_effect=broken):
                        with self.assertLogs('engine_adapters.shepherd_events',level='ERROR'):
                            self.assertIsNone(product.dispatch(engine,ctx))
                    self.assertTrue(failed)
                    self.assertEqual(ctx['_projection_failures'],1)
                    notice=product.adapter.session_environment(product.sid)
                    self.assertEqual(notice['state'],'warning')
                    self.assertEqual(notice['scope'],'turn')
                    state=product.adapter.service.coordinator.state(product.sid)
                    turn=state['turns'][-1]
                    self.assertEqual(turn['outcome'],'completed')
                    connector=product.adapter.service.connector(state['bindings'][turn['producer_binding_id']])
                    source=connector.resolve_source(turn['source_ref'])
                    self.assertIn('image-fixture-ok',str(source))
                    product.reopen()
                    self.assertEqual(product.adapter.session_environment(product.sid)['state'],'warning')
                    product.adapter._clear_turn_error_environment(product.sid)
                    self.assertIsNone(product.adapter.session_environment(product.sid))
                    error,_=product.turn(engine,'next turn remains usable')
                    self.assertIsNone(error)
                finally:product.close()

    def test_four_engines_cancel_and_continue_through_product_dispatch(self):
        for engine in ('claude','pi','codex'):
            with self.subTest(engine=engine),tempfile.TemporaryDirectory() as root:
                requested,release=threading.Event(),threading.Event()
                def wait(_):
                    requested.set();release.wait(30);return 100
                product=ProductFixture(root,input_tokens=wait)
                thread=None
                try:
                    ctx=product.context(engine,'wait before cancel')
                    results=[]
                    def run():
                        try:results.append(product.dispatch(engine,ctx))
                        except Exception as exc:results.append(exc)
                    thread=threading.Thread(target=run,daemon=True);thread.start()
                    self.assertTrue(requested.wait(20))
                    ctx['aborted']='interrupt'
                    self.assertTrue(product.adapter._soft_interrupt(product.sid,ctx.get('proc')))
                    thread.join(15)
                    self.assertFalse(thread.is_alive())
                    self.assertEqual(len(results),1)
                    self.assertNotIsInstance(results[0],Exception)
                    state=product.adapter.service.coordinator.state(product.sid)
                    self.assertEqual(state['turns'][-1]['outcome'],'interrupted')
                    self.assertNotIn('_projection_failures',ctx)
                    release.set()
                    error,ctx=product.turn(engine,'continue after cancellation')
                    self.assertIsNone(error)
                    self.assertNotIn('_projection_failures',ctx)
                finally:
                    release.set()
                    if thread:thread.join(20)
                    product.close()

    def test_four_engines_cancel_manual_compaction_then_continue(self):
        for engine in ('claude','pi','codex'):
            with self.subTest(engine=engine),tempfile.TemporaryDirectory() as root:
                product=ProductFixture(root)
                requested,release=threading.Event(),threading.Event()
                thread=None
                try:
                    # Remain within Claude's native window before the explicit
                    # compact; this case verifies cancellation, not overflow.
                    error,_=product.turn(engine,'previous context ' * 8000)
                    self.assertIsNone(error)
                    error,_=product.turn(engine,'second context ' * 8000)
                    self.assertIsNone(error)
                    result,_=product.compact(engine)
                    self.assertTrue(result['ok'], result)
                    error,_=product.turn(engine,'more context after checkpoint ' * 8000)
                    self.assertIsNone(error)
                    error,_=product.turn(engine,'next context after checkpoint ' * 8000)
                    self.assertIsNone(error)
                    active=product.adapter.service.active(product.sid)
                    archive=product.adapter.service.connector(active['binding']).archive
                    checkpoints=archive.checkpoint_candidates()
                    self.assertTrue(checkpoints)
                    def pause(_path):
                        requested.set();release.wait(30)
                    product.before_request=pause
                    results=[]
                    def run():
                        try:results.append(product.compact(engine))
                        except Exception as exc:results.append(exc)
                    thread=threading.Thread(target=run,daemon=True);thread.start()
                    self.assertTrue(requested.wait(20), str(results)[:1800])
                    ctx=product.adapter._live[product.sid]
                    ctx['aborted']='interrupt'
                    product.adapter._soft_interrupt(product.sid,ctx.get('proc'))
                    thread.join(15)
                    self.assertFalse(thread.is_alive())
                    self.assertEqual(len(results),1)
                    self.assertNotIsInstance(results[0],Exception)
                    if engine=='claude':
                        # 2.1.268 emits compact_result=failed + a successful
                        # local-command result, not an aborted terminal. Do
                        # not relabel a native failure from English wording.
                        self.assertEqual(results[0][0]['result'],'failed')
                        self.assertFalse(results[0][0]['ok'])
                    else:
                        self.assertEqual(results[0][0], {'ok':True,'result':'cancelled'},
                            ''.join(getattr(ctx['_shepherd_runner'].process,'errors',()))[-4000:])
                    state=product.adapter.service.coordinator.state(product.sid)
                    self.assertEqual(state['turns'][-1]['outcome'],
                                     'failed' if engine=='claude' else 'interrupted')
                    self.assertIsNone(ctx['_shepherd_runner'].checkpoint)
                    self.assertEqual(archive.checkpoint_candidates(), checkpoints)
                    finishes=[e['properties'] for e in product.bus.events
                              if e['type']=='session.compact' and not e['properties'].get('running')]
                    self.assertEqual(finishes[-1]['result'], 'failed' if engine=='claude' else 'cancelled')
                    self.assertEqual(bool(finishes[-1]['error']),engine=='claude')
                    release.set()
                    product.before_request=None
                    error,_=product.turn(engine,'continue after cancelled compaction')
                    self.assertIsNone(error)
                finally:
                    release.set()
                    if thread:thread.join(20)
                    product.close()
