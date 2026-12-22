"""Agent runs: real Freehand runtime and a loopback-only model; no upstream provider."""
from collections import defaultdict
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from test_peer_message_route import Handler, ui_contract
from engine_adapters import shepherd_agent_runs as agent_runs
from engine_adapters.shepherd_agent_runs import AgentRunError
from agent_run_auth import HEADER, request_proof
from shepherd.store import Conflict

CLI = Path(__file__).resolve().parents[1] / 'bin' / 'caroline-agent'


def until(check, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError('condition not reached in %ss' % timeout)


class Model(BaseHTTPRequestHandler):
    """Loopback chat model. `HOLD:<name>` blocks, `USE-TOOL` asks for one shell command."""

    def log_message(self, *_):
        pass

    def do_POST(self):
        server = self.server
        request = json.loads(self.rfile.read(int(self.headers['content-length'])))
        server.calls.append(request)
        messages = request.get('messages') or []
        # Every Conversation in this file has a single turn.
        prompt = json.dumps([row for row in messages if row.get('role') == 'user'], ensure_ascii=False)
        after_tool = any(row.get('role') == 'tool' for row in messages)
        hold = re.search(r'HOLD:(\w+)', prompt)
        if hold and not after_tool:
            server.entered[hold[1]].set()
            deadline = time.monotonic() + 60
            while not server.release[hold[1]].wait(.05):
                if server.closing or time.monotonic() > deadline:
                    break
        if 'USE-TOOL' in prompt and not after_tool:
            delta = {'role': 'assistant', 'tool_calls': [{
                'id': 'call_demo', 'index': 0, 'type': 'function', 'function': {
                    'name': 'bash', 'arguments': json.dumps({
                        'command': 'touch exact-approved', 'description': 'test approval'})}}]}
            finish = 'tool_calls'
        else:
            task = re.search(r'TASK:(\w+)', prompt)
            delta = {'role': 'assistant',
                     'content': 'final answer for ' + (task[1] if task else 'nobody')}
            finish = 'stop'
        frames = [{'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]},
                  {'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}],
                   'usage': {'prompt_tokens': 20, 'completion_tokens': 5, 'total_tokens': 25}}]
        body = ''.join('data: ' + json.dumps({'id': 'local', 'object': 'chat.completion.chunk',
                       'created': 1, 'model': 'local-test', **frame}) + '\n\n'
                       for frame in frames) + 'data: [DONE]\n\n'
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())
        except OSError:
            pass  # The cancelled host already closed its connection.


class Base(unittest.TestCase):
    def new_adapter(self):
        from engine_adapters.shepherd import ShepherdAdapter
        from test_engine_adapters_gui import Recorder
        adapter = ShepherdAdapter(str(self.root / 'data'), str(self.work), Recorder())
        adapter._recovery.stop()
        self.addCleanup(adapter.shutdown)
        return adapter

    def setUp(self):
        from engine_adapters.freehand import FreehandAdapter
        from engine_adapters.recap import RecapMixin
        from test_shepherd_agy import _wait_peer_index_idle
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / 'work'
        (self.work / 'prompts').mkdir(parents=True)
        (self.work / 'prompts/style.md').write_text('')
        self.model = ThreadingHTTPServer(('127.0.0.1', 0), Model)
        self.model.daemon_threads = True
        self.model.calls = []
        self.model.closing = False
        self.model.entered = defaultdict(threading.Event)
        self.model.release = defaultdict(threading.Event)
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        threading.Thread(target=self.model.serve_forever, daemon=True).start()
        self.home = self.root / 'fh'
        self.home.mkdir()
        (self.home / 'config.json').write_text(json.dumps({
            'provider': 'openai-chat', 'model': 'local-test',
            'api_base': 'http://127.0.0.1:%s/v1' % self.model.server_port, 'auth': 'none',
            'context_window': 128000, 'retry_budget_s': 0,
            'compaction': {'keep_recent_tokens': 80}}))
        self.recap_arm = mock.Mock()
        self.wb_state = {}
        for patcher in (
                mock.patch.dict(os.environ, {'HOME': str(self.root), 'FREEHAND_HOME': str(self.home)}),
                mock.patch.object(FreehandAdapter, '_pi_models', staticmethod(lambda state: [])),
                mock.patch.object(RecapMixin, '_recap_arm', self.recap_arm),
                mock.patch('workbench._wb_state_read', side_effect=lambda: self.wb_state),
                mock.patch('self_update.begin_work', return_value=True),
                mock.patch('self_update.finish_work'),
                mock.patch('self_update.external_draining', return_value=False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop(agent_runs.AGENT_RUN_ENV, None)
        self.addCleanup(_wait_peer_index_idle)
        self.adapter = self.new_adapter()
        self.adapter.grounding = lambda sid, first_turn: {'constant': 'TEST-GROUNDING', 'scene': ''}
        self.parent = self.adapter.create_session(opts={'active_engine': 'freehand'})['id']
        self.addCleanup(self.stop_all)   # Runs first: nothing may stay blocked in the model.

    def stop_all(self):
        self.model.closing = True
        for sid, ctx in list(self.adapter._live.items()):
            if ctx.get('_fake'):
                self.adapter._live.pop(sid, None)

    # A caller is "running" when it owns a live, uninterrupted turn context.
    def fake_turn(self, sid=None, engine='freehand', mode='default'):
        sid = sid or self.parent
        ctx = {'_fake': True, 'sid': sid, 'seq': 7, 'msg_id': 'msg_fake', 'opts': {'mode': mode},
               'client_request_id': 'request_fake', 'producer_engine': engine,
               'parts': {}, 'order': []}
        self.adapter._live[sid] = ctx
        return ctx

    def real_turn(self, name='parent'):
        """A real parent turn that stays inside its model call until released."""
        self.adapter.prompt_async(self.parent, 'HOLD:%s parent-secret-history' % name,
                                  self.adapter.execution_options(self.parent), [],
                                  client_request_id='request_' + name)
        self.assertTrue(self.model.entered[name].wait(30))
        return self.adapter._live[self.parent]

    def idle(self, sid):
        until(lambda: sid not in self.adapter._live)

    def start(self, task='TASK:one do the thing\nsecond line', target='freehand:local-test', **kw):
        return self.adapter.agent_run_start(self.parent, target, task, **kw)

    def record(self, run_id):
        return self.adapter._agent_read(self.parent, run_id)

    def rows(self):
        return len(self.adapter.index)


@unittest.skipUnless(shutil.which('freehand'), 'optional Freehand installation required')
class AgentRuns(Base):
    def test_full_chain_inside_a_real_parent_turn(self):
        ad = self.adapter
        self.real_turn()
        targets = ad.agent_targets(self.parent)
        self.assertEqual([(t['id'], t['engine'], t['model']) for t in targets],
                         [('freehand:local-test', 'freehand', 'local-test')])
        self.assertTrue(targets[0]['label'])
        task = 'TASK:one do the thing\nsecond line'
        run = self.start(task, client_request_id='retry-1')
        self.assertEqual(run['status'], 'running')
        self.assertEqual(self.start(task, client_request_id='retry-1')['run_id'], run['run_id'])
        done = ad.agent_run_wait(self.parent, run['run_id'], 30)
        self.assertEqual((done['status'], done['reply']), ('completed', 'final answer for one'))
        self.assertEqual(ad.agent_run_wait(self.parent, run['run_id'], 0)['reply'], done['reply'])
        status = ad.agent_run_status(self.parent, run['run_id'])
        self.assertEqual(status['status'], 'completed')
        self.assertNotIn('reply', status)

        record = self.record(run['run_id'])
        child = record['child']
        self.assertEqual((record['parent'], record['engine'], record['model'], record['mode']),
                         (self.parent, 'freehand', 'local-test', 'default'))
        self.assertEqual(record['parent_turn']['client_request_id'], 'request_parent')
        self.assertEqual(record['task_head'], 'TASK:one do the thing')
        self.assertEqual(record['task_sha256'], hashlib.sha256(task.encode()).hexdigest())
        self.assertTrue(record['started'] <= record['ended'])
        self.assertNotIn('second line', json.dumps(record, ensure_ascii=False))
        # The child saw only its task, never the parent's history.
        wire = json.dumps(self.model.calls[-1]['messages'])
        self.assertIn('second line', wire)
        self.assertNotIn('parent-secret-history', wire)

        # Hidden everywhere a user lists Conversations; visible under the parent's /agents.
        self.assertEqual(ad.agent_run_child(child), {'session': self.parent, 'run': run['run_id']})
        self.assertEqual([row['id'] for row in ad.list_sessions()], [self.parent])
        with mock.patch.object(ad._history_retrieval, 'search_cached',
                               return_value={'hits': []}) as search:
            ad.search_sessions('final answer')
        self.assertIn(child, search.call_args.kwargs['exclude'])
        cli = runpy.run_path(str(CLI.parent / 'caroline-msg'), run_name='agent_runs_test')
        cli['sessions'].__globals__['DATA'] = str(self.root / 'data' / 'adapter')
        self.assertEqual([row['sid'] for row in cli['sessions']()], [self.parent])
        agents = ad.subagents(self.parent)
        self.assertEqual(len(agents), 1)
        row = agents[0]
        self.assertEqual((row['id'], row['engine'], row['task'], row['status'], row['outcome']),
                         ('shepherd:agent:' + run['run_id'], 'freehand', 'TASK:one do the thing',
                          'done', 'completed'))
        self.assertEqual(row['last'], 'final answer for one')
        self.assertTrue(row['kind'] and row['started'] and row['ended'] and row['size'])
        log = ad.subagent_log(self.parent, row['id'])
        self.assertEqual([m['info']['role'] for m in log], ['user', 'assistant'])
        self.assertEqual(log[0]['parts'][0]['text'], task)
        self.assertEqual([p['text'] for p in log[1]['parts'] if p['type'] == 'text'],
                         ['final answer for one'])
        self.assertEqual(ad.subagent_log(self.parent, row['id'], limit=1)[0]['info']['role'], 'assistant')
        self.assertEqual(ad.subagent_log(child, row['id']), [])

        self.model.release['parent'].set()
        self.idle(self.parent)
        self.assertEqual(self.record(run['run_id'])['status'], 'completed')
        # Journal, titles and task projection are armed for the parent only.
        # Arming follows the ready state, after the turn has left _live.
        until(lambda: self.recap_arm.called)
        self.assertEqual([call.args[0] for call in self.recap_arm.call_args_list], [self.parent])
        # A restarted backend still reports the settled run.
        again = self.new_adapter()
        self.assertEqual(again._agent_read(self.parent, run['run_id'])['status'], 'completed')
        self.assertEqual(again.subagents(self.parent)[0]['outcome'], 'completed')
        self.assertEqual([row['id'] for row in again.list_sessions()], [self.parent])

    def test_every_admission_refusal_leaves_nothing_behind(self):
        ad = self.adapter
        before = self.rows()
        records = self.root / 'data' / 'agent-runs' / self.parent

        def refused(code, *args, **kwargs):
            with self.assertRaises(AgentRunError) as caught:
                ad.agent_run_start(*args, **kwargs)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(self.rows(), before)
            self.assertEqual(list(records.glob('*.json')) if records.exists() else [], [])
            self.assertFalse(ad._agent_state().active)
            return caught.exception

        ok = ('freehand:local-test', 'TASK:x')
        refused('agent_run_no_turn', self.parent, *ok)
        refused('agent_run_parent_missing', 'adp_unknown', *ok)
        ctx = self.fake_turn()
        ctx['aborted'] = 'interrupt'
        refused('agent_run_no_turn', self.parent, *ok)
        ctx.pop('aborted')
        with mock.patch.dict(os.environ, {agent_runs.AGENT_RUN_ENV: '0'}):
            self.assertEqual(refused('agent_runs_disabled', self.parent, *ok).status, 403)
        for target in ('pi:anything', 'freehand:not-in-catalog', 'freehand:', 'local-test', None):
            refused('agent_run_target', self.parent, target, 'TASK:x')
        refused('agent_run_task_empty', self.parent, ok[0], ' \n ')
        refused('agent_run_task_empty', self.parent, ok[0], None)
        refused('agent_run_task_too_large', self.parent, ok[0], 'x' * (64 * 1024 + 1))
        refused('agent_run_bad_id', self.parent, *ok, client_request_id='bad id')
        ad.index[self.parent]['model_selections'] = {'freehand': {}}
        refused('agent_run_managed', self.parent, *ok)
        ad.index[self.parent].pop('model_selections')
        # The model stops being usable between listing and dispatch: the engine's own check refuses.
        worker = ad._worker('freehand')
        with mock.patch.object(ad, '_agent_target_rows', return_value=[{
                'id': 'freehand:vanished', 'engine': 'freehand', 'model': 'vanished', 'label': 'x'}]):
            self.assertIn('模型', str(refused('agent_run_refused', self.parent,
                                             'freehand:vanished', 'TASK:x')))
        self.assertTrue(worker)
        # A whole slash command is refused by the ordinary prompt path after the child exists.
        refused('agent_run_refused', self.parent, ok[0], '/compact')
        with mock.patch.object(ad, '_agent_dispatch', side_effect=OSError('disk')):
            refused('agent_run_start_failed', self.parent, *ok)
        self.assertEqual(ad._agent_hidden_ids(), [])

        # Depth limit and the single slot need a real child.
        run = self.start('HOLD:slot TASK:slot')
        self.assertTrue(self.model.entered['slot'].wait(30))
        child = self.record(run['run_id'])['child']
        with self.assertRaises(AgentRunError) as busy:
            self.start('TASK:second')
        self.assertEqual(busy.exception.code, 'agent_run_busy')
        with self.assertRaises(AgentRunError) as depth:
            ad.agent_run_start(child, *ok)
        self.assertEqual(depth.exception.code, 'agent_run_depth')
        with self.assertRaises(AgentRunError) as depth:
            ad.agent_targets(child)
        self.assertEqual(depth.exception.code, 'agent_run_depth')
        self.assertEqual(self.rows(), before + 1)
        self.model.release['slot'].set()
        self.assertEqual(ad.agent_run_wait(self.parent, run['run_id'], 30)['status'], 'completed')
        for call in (ad.agent_run_status, ad.agent_run_wait, ad.agent_run_cancel):
            with self.assertRaises(AgentRunError) as missing:
                call(self.parent, 'run_' + '0' * 20)
            self.assertEqual(missing.exception.status, 404)
            with self.assertRaises(AgentRunError):
                call(self.parent, '../escape')
        # Another session cannot read this parent's run.
        other = ad.create_session(opts={'active_engine': 'freehand'})['id']
        self.fake_turn(other)
        with self.assertRaises(AgentRunError) as foreign:
            ad.agent_run_wait(other, run['run_id'], 0)
        self.assertEqual(foreign.exception.status, 404)

    def test_disabled_switch_covers_every_entry(self):
        ad = self.adapter
        self.fake_turn()
        with mock.patch.dict(os.environ, {agent_runs.AGENT_RUN_ENV: '0'}):
            for call in (lambda: ad.agent_targets(self.parent),
                         lambda: self.start(),
                         lambda: ad.agent_run_wait(self.parent, 'run_' + '0' * 20, 0),
                         lambda: ad.agent_run_status(self.parent, 'run_' + '0' * 20),
                         lambda: ad.agent_run_cancel(self.parent, 'run_' + '0' * 20)):
                with self.assertRaises(AgentRunError) as caught:
                    call()
                self.assertEqual((caught.exception.code, caught.exception.status),
                                 ('agent_runs_disabled', 403))
                self.assertIn('未启用', str(caught.exception))

    def test_child_is_one_shot_on_every_message_path(self):
        ad = self.adapter
        self.fake_turn()
        run = self.start('HOLD:once TASK:once')
        self.assertTrue(self.model.entered['once'].wait(30))
        child = self.record(run['run_id'])['child']
        opts = ad.execution_options(child)

        def refused():
            with self.assertRaises(AgentRunError) as caught:
                ad.prompt_async(child, 'follow-up', opts, [], client_request_id='again')
            self.assertEqual(caught.exception.code, 'agent_run_one_shot')
            with self.assertRaises(AgentRunError):   # a forged token is not the dispatch token
                ad.prompt_async(child, 'follow-up', opts, [], _agent_run_token=object())
            with self.assertRaises(AgentRunError):
                ad.prompt_async(child, 'ask', opts, [], peer_request_id='pm_' + 'a' * 32)
            with self.assertRaises(AgentRunError):
                ad.peer_prompt_async(child, 'ask', opts, peer_request_id='pm_' + 'a' * 32)
            with self.assertRaises(Conflict):
                ad.fork_session(child, 'msg')
            with self.assertRaises(Conflict):
                ad.fork_session(child, assistant_parent='as-fixture')
            self.assertFalse(ad.can_fork_session(child))
            self.assertFalse(ad.compact_available(child))
            self.assertFalse(ad.compact_session(child).get('ok'))
            with self.assertRaises(AgentRunError):
                ad.update_session_options(child, {'mode': 'bypassPermissions'}, engine='freehand')
            with self.assertRaises(AgentRunError):
                ad.switch_engine(child, 'pi')
            from model_registry import ConflictError
            with self.assertRaises(ConflictError):
                ad.update_model_selection(child, {}, registry=None)

        refused()                      # while its only turn is running
        self.assertEqual(ad.execution_options(child)['mode'], 'default')
        self.model.release['once'].set()
        self.assertEqual(ad.agent_run_wait(self.parent, run['run_id'], 30)['status'], 'completed')
        calls = len(self.model.calls)
        refused()                      # and after it settled
        self.assertEqual(len(self.model.calls), calls)
        self.assertEqual(len(ad.messages(child)), 2)

    def test_parent_turn_settling_cancels_the_run(self):
        ad = self.adapter
        self.real_turn()
        run = self.start('HOLD:child TASK:child')
        self.assertTrue(self.model.entered['child'].wait(30))
        self.model.release['parent'].set()
        self.idle(self.parent)
        ended = until(lambda: (self.record(run['run_id'])['status'] != 'running'
                               and self.record(run['run_id'])))
        self.assertEqual((ended['status'], ended['reason']), ('stopped', 'parent_turn_ended'))
        self.idle(ended['child'])
        self.assertEqual(ad.subagents(self.parent)[0]['outcome'], 'stopped')
        # The slot is free for the parent's next turn, and the old result stays readable.
        self.fake_turn()
        self.assertEqual(ad.agent_run_wait(self.parent, run['run_id'], 0)['status'], 'stopped')
        self.assertEqual(ad.agent_run_wait(self.parent, self.start('TASK:next')['run_id'], 30)['reply'],
                         'final answer for next')

    def test_parent_interrupt_cancels_the_run(self):
        ad = self.adapter
        self.real_turn()
        run = self.start('HOLD:child TASK:child')
        self.assertTrue(self.model.entered['child'].wait(30))
        ad.abort(self.parent)
        ended = until(lambda: (self.record(run['run_id'])['status'] != 'running'
                               and self.record(run['run_id'])))
        self.assertEqual((ended['status'], ended['reason']), ('stopped', 'parent_aborted'))
        self.idle(self.parent)
        self.idle(ended['child'])
        with self.assertRaises(AgentRunError):
            self.start('TASK:after')    # no running turn any more

    def test_cancel_and_backend_shutdown(self):
        ad = self.adapter
        self.fake_turn()
        run = self.start('HOLD:cancel TASK:cancel')
        self.assertTrue(self.model.entered['cancel'].wait(30))
        self.assertEqual(ad.subagents(self.parent)[0]['status'], 'running')
        asked = ad.agent_run_cancel(self.parent, run['run_id'])
        self.assertIn(asked['status'], ('running', 'stopped'))
        done = ad.agent_run_wait(self.parent, run['run_id'], 30)
        self.assertEqual((done['status'], done['reason']), ('stopped', 'cancelled'))
        self.assertEqual(ad.agent_run_cancel(self.parent, run['run_id'])['status'], 'stopped')
        self.idle(self.record(run['run_id'])['child'])

        second = self.start('HOLD:down TASK:down')
        self.assertTrue(self.model.entered['down'].wait(30))
        child = self.record(second['run_id'])['child']
        self.adapter._live.pop(self.parent)          # only the child's turn is really live
        ad.shutdown()
        self.assertNotIn(child, ad._live)
        self.assertEqual(self.record(second['run_id'])['status'], 'stopped')

    def test_shutdown_waits_for_the_run_record(self):
        ad = self.adapter
        self.fake_turn()
        run = self.start('HOLD:late TASK:late')
        self.assertTrue(self.model.entered['late'].wait(30))
        child = self.record(run['run_id'])['child']
        ad._live.pop(self.parent)
        finished = ad._agent_child_finished

        def late(*args):
            # The child has already left _live; its record is not written yet.
            self.assertNotIn(child, ad._live)
            time.sleep(.5)
            return finished(*args)

        with mock.patch.object(ad, '_agent_child_finished', late):
            ad.shutdown()
        self.assertEqual(self.record(run['run_id'])['status'], 'stopped')

    def test_total_deadline_fails_the_run(self):
        ad = self.adapter
        self.fake_turn()
        with mock.patch.object(agent_runs, 'AGENT_RUN_TIMEOUT_S', .3):
            run = self.start('HOLD:slow TASK:slow')
        done = ad.agent_run_wait(self.parent, run['run_id'], 30)
        self.assertEqual((done['status'], done['reason']), ('failed', 'timeout'))
        self.assertEqual(ad.subagents(self.parent)[0]['outcome'], 'failed')
        self.idle(self.record(run['run_id'])['child'])

    def test_unconfirmed_cancel_is_settled_after_the_grace(self):
        ad = self.adapter
        self.fake_turn()
        run = self.start('HOLD:stuck TASK:stuck')
        self.assertTrue(self.model.entered['stuck'].wait(30))
        child = self.record(run['run_id'])['child']
        real_abort = ad.abort
        with mock.patch.object(agent_runs, 'AGENT_RUN_CANCEL_GRACE_S', .2), \
             mock.patch.object(ad, 'abort', return_value=None):
            ad.agent_run_cancel(self.parent, run['run_id'])
            done = ad.agent_run_wait(self.parent, run['run_id'], 10)
        self.assertEqual((done['status'], done['reason']), ('stopped', 'cancelled'))
        self.assertTrue(self.record(run['run_id'])['forced'])
        self.assertFalse(ad._agent_state().active)
        real_abort(child)
        self.idle(child)
        self.assertEqual(self.record(run['run_id'])['status'], 'stopped')

    def test_deleting_the_parent_removes_children_and_records(self):
        ad = self.adapter
        self.fake_turn()
        run = self.start()
        ad.agent_run_wait(self.parent, run['run_id'], 30)
        child = self.record(run['run_id'])['child']
        self.idle(child)
        records = self.root / 'data' / 'agent-runs' / self.parent
        self.assertTrue(records.is_dir())
        ad._live.pop(self.parent)
        ad.delete_session(self.parent)
        self.assertEqual(ad.index, {})
        self.assertFalse(records.exists())
        self.assertFalse(Path(ad._msg_path(child)).exists())
        self.assertIsNone(ad.service.store.load_raw(child))

    def approval_run(self, mode='default'):
        self.fake_turn(mode=mode)
        run = self.start('USE-TOOL TASK:tool')
        return run, self.record(run['run_id'])['child']

    def test_default_mode_approvals_reach_the_approval_surface(self):
        from app_control.runtime import AppControlError
        ad = self.adapter
        marker = self.work / 'exact-approved'
        for approved in (True, False):
            run, child = self.approval_run()
            row = until(ad.agent_approvals)[0]
            self.assertEqual(ad.subagents(self.parent)[-1]['phase'], 'waiting_approval')
            self.assertTrue(row['id'].startswith('agentask_'))
            self.assertEqual({k: row[k] for k in ('kind', 'name', 'input', 'status', 'approval_state',
                                                  'session_id', 'parent_session_id')},
                             {'kind': 'agent_tool', 'name': 'bash',
                              'input': {'command': 'touch exact-approved'}, 'status': 'waiting_user',
                              'approval_state': 'pending', 'session_id': child,
                              'parent_session_id': self.parent})
            self.assertEqual(row['agent'], {'run_id': run['run_id'],
                                            'row_id': 'shepherd:agent:' + run['run_id'],
                                            'label': 'USE-TOOL TASK:tool',
                                            'engine': 'freehand', 'model': 'local-test'})
            # The pending approval is found from the parent's /agents row by that id.
            self.assertIn(row['agent']['row_id'], [a['id'] for a in self.adapter.subagents(self.parent)])
            self.assertTrue(row['intent'])
            self.assertAlmostEqual(row['created_at'], time.time(), delta=60)
            self.assertEqual(row['created_at'], row['updated_at'])
            # An ordinary Conversation's approval is not part of this surface.
            ordinary = {'done': threading.Event(), 'result': None, 'sid': self.parent,
                        'props': {'id': 'plain', 'tool': 'Bash', 'input': {}, 'reason': 'r'}}
            ad._shepherd_approvals['plain'] = ordinary
            self.assertEqual([r['id'] for r in ad.agent_approvals()], [row['id']])
            with self.assertRaises(AppControlError) as plain:
                ad.agent_approval_decide('agentask_plain', True)
            self.assertEqual(plain.exception.code, 404)
            self.assertFalse(ordinary['done'].is_set())
            ad._shepherd_approvals.pop('plain')

            decided = ad.agent_approval_decide(row['id'], approved)
            self.assertEqual((decided['id'], decided['status'], decided['approval_state']),
                             (row['id'], 'queued', 'approved:ui_user') if approved else
                             (row['id'], 'rejected', 'rejected:ui_user'))
            with self.assertRaises(AppControlError) as twice:
                ad.agent_approval_decide(row['id'], not approved)
            self.assertIn(twice.exception.code, (404, 409))
            done = ad.agent_run_wait(self.parent, run['run_id'], 30)
            self.assertEqual((done['status'], done['reply']), ('completed', 'final answer for tool'))
            self.assertEqual(marker.exists(), approved)
            self.assertEqual(ad.agent_approvals(), [])
            with self.assertRaises(AppControlError) as gone:
                ad.agent_approval_decide(row['id'], True)
            self.assertEqual(gone.exception.code, 404)
            if approved:
                marker.unlink()
            self.idle(child)
        with self.assertRaises(AppControlError):
            ad.agent_approval_decide('op_not_an_agent', True)

    def test_approval_surface_reaches_the_real_adapter_through_the_api_layer(self):
        # The approval API finds adapters through the loaded registry, not an import;
        # this is the only place both halves meet a real ShepherdAdapter.
        from app_control import api
        ad = self.adapter
        run, child = self.approval_run()
        pending = until(api._agent_pending)
        mine = [row for row in pending if row['session_id'] == child]
        self.assertEqual(len(mine), 1)
        row_id = mine[0]['agent']['row_id']
        before = next(a for a in ad.subagents(self.parent) if a['id'] == row_id)
        self.assertEqual((before['status'], before['phase']), ('running', 'waiting_approval'))
        asked = [part for message in ad.subagent_log(self.parent, row_id)
                 for part in message.get('parts') or [] if part.get('type') == 'approval']
        self.assertEqual([(part['tool'].lower(), part['resolution']) for part in asked],
                         [('bash', 'pending')])
        decided = api._agent_decide(mine[0]['id'], True)
        self.assertEqual((decided['status'], decided['approval_state']), ('queued', 'approved:ui_user'))
        done = ad.agent_run_wait(self.parent, run['run_id'], 30)
        self.assertEqual(done['status'], 'completed')
        self.assertEqual([row for row in api._agent_pending() if row['session_id'] == child], [])
        after = next(a for a in ad.subagents(self.parent) if a['id'] == row_id)
        # The read-only view refetches a child's log only when `size` moves.
        self.assertNotEqual(after['size'], before['size'])
        resolved = [part for message in ad.subagent_log(self.parent, row_id)
                    for part in message.get('parts') or [] if part.get('type') == 'approval']
        self.assertEqual([part['resolution'] for part in resolved], ['approved'])
        (self.work / 'exact-approved').unlink()
        self.idle(child)

    def test_real_command_process_over_real_http_inside_a_real_parent_turn(self):
        # Nothing scripted between the command and the child engine: a real server
        # thread, the real `caroline-agent` process, the capability the backend issued.
        import http.server
        import subprocess
        from app_control.capability import issue
        ad = self.adapter
        self.real_turn()

        class HTTP(ui_contract.UiContractMixin, http.server.BaseHTTPRequestHandler):
            def do_POST(self): self._adapter_route('POST')
            def do_GET(self): self._adapter_route('GET')
            def log_message(self, *args): pass
            def _send_json(self, obj, code=200):
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())

        task = self.root / 'task.md'
        task.write_text('TASK:cli do the thing\nsecond line', encoding='utf-8')
        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), HTTP) as server, \
             mock.patch.object(ui_contract, '_adapter', return_value=ad), \
             mock.patch.object(ui_contract, '_engine_pref', return_value='pi'), \
             mock.patch.object(HTTP, '_adapter_owning',
                               side_effect=lambda sid: ad if sid in ad.index else None), \
             mock.patch('self_update.admit_work',
                        side_effect=lambda **kw: contextlib.nullcontext(True)):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'TEMP', 'TMP', 'TMPDIR')
                       if k in os.environ}
                env.update(HOME=str(self.root), CAROLINE_SESSION_ID=self.parent,
                           CAROLINE_UI_PORT=str(server.server_port), PYTHONUTF8='1',
                           CAROLINE_APP_CONTROL_SESSION_CAPABILITY=issue(self.parent))

                def cli(*args, **extra):
                    return subprocess.run([sys.executable, str(CLI), *args], env={**env, **extra},
                                          timeout=60, capture_output=True, text=True, encoding='utf-8')
                listed = cli('list')
                self.assertEqual(listed.returncode, 0, listed.stderr)
                self.assertIn('freehand:local-test', listed.stdout)
                ran = cli('run', '--target', 'freehand:local-test', '--task-file', str(task),
                          '--wait', '40')
                self.assertEqual(ran.returncode, 0, ran.stderr)
                self.assertEqual(ran.stdout.strip(), 'final answer for cli')
                # The same process without the issued capability, or as another session, is refused.
                forged = cli('list', CAROLINE_APP_CONTROL_SESSION_CAPABILITY='not-the-capability')
                self.assertNotEqual(forged.returncode, 0)
                self.assertIn('身份', forged.stderr)
                other = ad.create_session(opts={'active_engine': 'freehand'})['id']
                stolen = cli('list', CAROLINE_SESSION_ID=other)
                self.assertNotEqual(stolen.returncode, 0)
                self.assertIn('身份', stolen.stderr)
            finally:
                server.shutdown()
        run = self.adapter._agent_records(self.parent)[-1]
        self.assertEqual((run['status'], run['engine'], run['model']),
                         ('completed', 'freehand', 'local-test'))
        # The child saw the task only, never the parent's history.
        child_calls = [call for call in self.model.calls if 'TASK:cli' in json.dumps(call)]
        self.assertTrue(child_calls)
        self.assertNotIn('parent-secret-history', json.dumps(child_calls))
        self.idle(run['child'])

    def test_permission_mode_follows_the_parent_and_never_rises(self):
        ad = self.adapter
        mode = lambda engine, value: ad._agent_child_mode(
            self.parent, {'producer_engine': engine, 'opts': {'mode': value}}, 'freehand')
        for engine in ('claude', 'pi', 'freehand'):
            for value in ('default', 'acceptEdits', 'bypassPermissions'):
                self.assertEqual(mode(engine, value), value)
            self.assertEqual(mode(engine, 'plan'), 'default')
            self.assertEqual(mode(engine, 'unknown'), 'default')
        for engine, value in (('codex', 'bypassPermissions'), ('antigravity', 'auto'),
                              ('codex', 'danger-full-access')):
            self.assertEqual(mode(engine, value), 'default')
        # No mode on the live turn: the parent's saved option decides.
        ad.update_session_options(self.parent, {'mode': 'acceptEdits'}, engine='freehand')
        self.assertEqual(ad._agent_child_mode(self.parent, {'producer_engine': 'freehand'},
                                              'freehand'), 'acceptEdits')

        marker = self.work / 'exact-approved'
        # A bypass parent hands bypass down: the command runs without any approval.
        run, child = self.approval_run('bypassPermissions')
        done = ad.agent_run_wait(self.parent, run['run_id'], 30)
        self.assertEqual((done['status'], done['mode']), ('completed', 'bypassPermissions'))
        self.assertTrue(marker.exists())
        self.assertEqual(ad.agent_approvals(), [])
        marker.unlink()
        self.idle(child)
        # A default parent stays default even when the global Freehand default is bypass.
        self.wb_state = {'engine_opts': {'freehand': {'mode': 'bypassPermissions'}}}
        run, child = self.approval_run('default')
        self.assertEqual(self.record(run['run_id'])['mode'], 'default')
        row = until(ad.agent_approvals)[0]
        self.assertFalse(marker.exists())
        ad.agent_approval_decide(row['id'], False)
        self.assertEqual(ad.agent_run_wait(self.parent, run['run_id'], 30)['status'], 'completed')
        self.assertFalse(marker.exists())
        self.idle(child)

    def test_failed_child_reports_failure_not_an_empty_success(self):
        ad = self.adapter
        self.fake_turn()
        worker = ad._worker('freehand')
        with mock.patch.object(worker, 'execution_options', side_effect=[
                {'model': 'local-test'}, Conflict('模型连接已失效')]):
            with mock.patch.object(ad, '_agent_target_rows', return_value=[{
                    'id': 'freehand:local-test', 'engine': 'freehand', 'model': 'local-test',
                    'label': 'x'}]):
                run = self.start()
            done = ad.agent_run_wait(self.parent, run['run_id'], 30)
        self.assertEqual((done['status'], done['reason']), ('failed', 'engine_error'))
        self.assertIn('模型连接已失效', done['error'])
        self.assertIsNone(done['reply'])
        self.assertTrue(done['reply_missing'])
        self.idle(self.record(run['run_id'])['child'])
        # Completed but without trailing text is reported, never returned as ''.
        record = self.record(run['run_id'])
        ad._rewrite_msgs(record['child'], msgs=[{
            'info': {'id': 'a', 'role': 'assistant', 'sessionID': record['child']},
            'parts': [{'type': 'text', 'text': 'interim'},
                      {'type': 'tool', 'tool': 'bash', 'state': {'status': 'done'}}]}])
        self.assertEqual(ad._agent_reply(record), (None, '子运行结束时没有最终回复正文'))

    def test_restart_closes_open_records_and_orphaned_children(self):
        ad = self.adapter
        self.fake_turn()
        run = self.start('TASK:crash')
        ad.agent_run_wait(self.parent, run['run_id'], 30)
        child = self.record(run['run_id'])['child']
        self.idle(child)
        # A crashed backend leaves the record open on disk.
        ad._agent_write({**self.record(run['run_id']), 'status': 'running', 'reason': '', 'ended': 0})
        ad._live.pop(self.parent)
        orphan = ad.create_session(opts={'active_engine': 'freehand'})['id']
        ad.index[orphan]['agent_parent'] = {'session': 'adp_deleted_parent', 'run': 'run_' + '1' * 20}
        ad._save_index()
        again = self.new_adapter()
        closed = again._agent_read(self.parent, run['run_id'])
        self.assertEqual((closed['status'], closed['reason']), ('gone', 'backend_restart'))
        self.assertTrue(closed['ended'])
        self.assertNotIn(orphan, again.index)
        self.assertIn(child, again.index)
        self.assertEqual(again.subagents(self.parent)[0]['outcome'], 'gone')
        again._live[self.parent] = {'sid': self.parent, '_fake': True}
        try:
            with self.assertRaises(AgentRunError):
                again.prompt_async(child, 'late', {}, [])
            self.assertEqual(again.agent_run_wait(self.parent, run['run_id'], 0)['status'], 'gone')
        finally:
            again._live.pop(self.parent, None)


class Routes(unittest.TestCase):
    """HTTP identity proof; the adapter is real, no engine is started."""

    def setUp(self):
        from engine_adapters.shepherd import ShepherdAdapter
        from test_engine_adapters_gui import Recorder
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root / 'work' / 'prompts').mkdir(parents=True)
        self.adapter = ShepherdAdapter(str(root / 'data'), str(root / 'work'), Recorder())
        self.adapter._recovery.stop()
        self.addCleanup(self.adapter.shutdown)
        self.sid = self.adapter.create_session(opts={'active_engine': 'freehand'})['id']
        self.other = self.adapter.create_session(opts={'active_engine': 'freehand'})['id']
        self.keys = {self.sid: 'synthetic-identity-one', self.other: 'synthetic-identity-two'}
        os.environ.pop(agent_runs.AGENT_RUN_ENV, None)
        for patcher in (
                mock.patch.object(ui_contract, '_adapter', return_value=self.adapter),
                mock.patch.object(ui_contract, '_engine_pref', return_value='pi'),
                mock.patch.object(Handler, '_adapter_owning',
                                  side_effect=lambda sid: self.adapter if sid in self.adapter.index else None),
                mock.patch('app_control.capability.issue', side_effect=lambda sid: self.keys[sid]),
                mock.patch('self_update.admit_work',
                           side_effect=lambda **kw: contextlib.nullcontext(True))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def live(self, sid=None):
        sid = sid or self.sid
        self.adapter._live[sid] = {'sid': sid, 'seq': 1, 'msg_id': 'm', 'opts': {}}
        self.addCleanup(self.adapter._live.pop, sid, None)

    def call(self, method, suffix, body=None, *, sid=None, key=None, proof=None, signed_path=None,
             headers=None):
        sid = sid or self.sid
        path = '/session/%s/agent-runs%s' % (sid, suffix)
        raw = b'' if body is None else json.dumps(body).encode()
        handler = Handler(sid, {})
        handler.path = path
        handler.rfile = io.BytesIO(raw)
        if proof is None:
            proof = request_proof(key or self.keys[self.sid], method, signed_path or path, raw)
        handler.headers = {'Content-Length': str(len(raw)), HEADER: proof, **(headers or {})}
        handler._adapter_route(method)
        return handler.code, handler.out

    def test_valid_proof_reaches_the_adapter(self):
        self.live()
        with mock.patch.object(self.adapter, 'agent_targets', return_value=[{'id': 'freehand:m'}]) as targets, \
             mock.patch.object(self.adapter, 'agent_run_start', return_value={'run_id': 'r'}) as start, \
             mock.patch.object(self.adapter, 'agent_run_wait', return_value={'status': 'completed'}) as wait, \
             mock.patch.object(self.adapter, 'agent_run_status', return_value={'status': 'running'}) as status, \
             mock.patch.object(self.adapter, 'agent_run_cancel', return_value={'status': 'running'}) as cancel:
            self.assertEqual(self.call('GET', '/targets'), (200, {'targets': [{'id': 'freehand:m'}]}))
            targets.assert_called_once_with(self.sid)
            self.assertEqual(self.call('POST', '', {'target': 'freehand:m', 'task': 'do', 'request_id': 'n1'}),
                             (202, {'run_id': 'r'}))
            start.assert_called_once_with(self.sid, 'freehand:m', 'do', 'n1')
            self.assertEqual(self.call('POST', '/run_1/wait', {'timeout': 5})[0], 200)
            wait.assert_called_once_with(self.sid, 'run_1', 5)
            self.assertEqual(self.call('GET', '/run_1')[0], 200)
            status.assert_called_once_with(self.sid, 'run_1')
            self.assertEqual(self.call('POST', '/run_1/cancel', {})[0], 200)
            cancel.assert_called_once_with(self.sid, 'run_1')
            self.assertEqual(self.call('POST', '/run_1/unknown', {})[0], 404)
            self.assertEqual(self.call('POST', '', [1])[0], 400)

    def test_identity_is_required_and_bound_to_the_request(self):
        from peer_message import send_proof
        self.live()
        self.live(self.other)
        body = {'target': 'freehand:m', 'task': 'do'}
        raw = json.dumps(body).encode()
        path = '/session/%s/agent-runs' % self.sid
        with mock.patch.object(self.adapter, 'agent_run_start') as start, \
             mock.patch.object(self.adapter, 'agent_targets') as targets:
            refusals = (
                dict(proof=''),                                   # no proof
                dict(proof='0' * 64),                             # wrong proof
                dict(key='guessed-key'),                          # wrong capability
                dict(key=self.keys[self.other]),                  # another session's capability
                dict(signed_path=path + '/run_1/cancel'),         # proof for a different path
                dict(proof=request_proof(self.keys[self.sid], 'GET', path, raw)),         # other method
                dict(proof=request_proof(self.keys[self.sid], 'POST', path, raw + b' ')),  # other body
                dict(proof=send_proof(self.keys[self.sid], self.sid, raw)),               # a notice proof
            )
            for kwargs in refusals:
                code, out = self.call('POST', '', body, **kwargs)
                self.assertEqual((code, out['code']), (403, 'agent_run_identity'), kwargs)
            # Own capability, somebody else's session id in the path.
            code, out = self.call('POST', '', body, sid=self.other,
                                  proof=request_proof(self.keys[self.sid], 'POST',
                                                      '/session/%s/agent-runs' % self.other, raw))
            self.assertEqual(code, 403)
            self.assertEqual(self.call('GET', '/targets', sid='adp_unknown', proof='0' * 64)[0], 403)
            start.assert_not_called()
            targets.assert_not_called()
        self.assertTrue(out['error'])

    def test_caller_needs_a_running_turn_and_the_switch(self):
        code, out = self.call('GET', '/targets')
        self.assertEqual((code, out['code']), (409, 'agent_run_no_turn'))
        self.assertIn('正在执行的回合', out['error'])
        code, out = self.call('POST', '', {'target': 'freehand:m', 'task': 'do'})
        self.assertEqual((code, out['code']), (409, 'agent_run_no_turn'))
        self.live()
        self.adapter._live[self.sid]['aborted'] = 'interrupt'
        self.assertEqual(self.call('GET', '/run_' + '0' * 20)[1]['code'], 'agent_run_no_turn')
        self.adapter._live[self.sid].pop('aborted')
        self.assertEqual(self.call('GET', '/run_' + '0' * 20)[0], 404)
        self.assertEqual(self.call('POST', '/run_' + '0' * 20 + '/wait', {'timeout': 0})[0], 404)
        with mock.patch.dict(os.environ, {agent_runs.AGENT_RUN_ENV: '0'}):
            for method, suffix, body in (('GET', '/targets', None), ('POST', '', {'target': 't', 'task': 'x'}),
                                         ('GET', '/run_' + '0' * 20, None),
                                         ('POST', '/run_' + '0' * 20 + '/wait', {}),
                                         ('POST', '/run_' + '0' * 20 + '/cancel', {})):
                code, out = self.call(method, suffix, body)
                self.assertEqual((code, out['code']), (403, 'agent_runs_disabled'))
                self.assertIn('未启用', out['error'])

    def test_request_size_and_work_admission(self):
        self.live()
        handler = Handler(self.sid, {})
        handler.path = '/session/%s/agent-runs' % self.sid
        handler.headers = {'Content-Length': str(512 * 1024 + 1), HEADER: '0' * 64}
        handler.rfile = io.BytesIO(b'')
        handler._adapter_route('POST')
        self.assertEqual(handler.code, 413)
        self.assertTrue(handler.close_connection)
        handler.headers = {'Content-Length': 'many', HEADER: '0' * 64}
        handler._adapter_route('POST')
        self.assertEqual(handler.code, 400)
        handler._adapter_route('PUT')
        self.assertEqual(handler.code, 400)
        with mock.patch('self_update.admit_work',
                        side_effect=lambda **kw: contextlib.nullcontext(False)), \
             mock.patch.object(self.adapter, 'agent_run_start') as start:
            self.assertEqual(self.call('POST', '', {'target': 'freehand:m', 'task': 'do'})[0], 409)
            start.assert_not_called()

    def test_children_neither_receive_nor_send_notices(self):
        from peer_slots import PeerSlots
        from peer_message import MODEL_HEAD, send_proof
        cli = runpy.run_path(str(CLI.parent / 'caroline-msg'), run_name='agent_runs_notice')
        bus = mock.Mock()
        bus.peer_slots = PeerSlots(Path(self.adapter.dir), bus, lambda sid: self.adapter)
        self.live()
        self.live(self.other)

        def send(source, target):
            text = cli['FRAME'].format(head=MODEL_HEAD, text='hello', sid=source)
            raw = json.dumps({'action': 'send', 'source': source, 'replace': False,
                              'parts': [{'type': 'text', 'text': text}]}).encode()
            handler = Handler(target, {})
            handler.path = '/session/%s/notices' % target
            handler.rfile = io.BytesIO(raw)
            handler.headers = {'Content-Length': str(len(raw)),
                               'X-Caroline-Notice': send_proof(self.keys[source], target, raw)}
            with mock.patch.object(ui_contract, '_bus', bus):
                handler._adapter_route('POST')
            return handler.code, handler.out

        self.assertEqual(send(self.sid, self.other)[0], 202)
        self.adapter.index[self.other]['agent_parent'] = {'session': self.sid, 'run': 'run_' + '0' * 20}
        code, out = send(self.sid, self.other)
        self.assertEqual((code, out['error']), (409, '子运行是一次性的，不接受留言'))
        code, out = send(self.other, self.sid)
        self.assertEqual((code, out['error']), (403, '子运行不能发送跨会话留言'))


class Cli(unittest.TestCase):
    """The command against the real route; the adapter's run methods are scripted."""

    def setUp(self):
        self.sid = 'adp_caller'
        self.key = 'synthetic-cli-identity'
        self.adapter = mock.Mock()
        self.adapter.index = {self.sid: {}}
        self.adapter.name = 'shepherd'
        env = {'CAROLINE_SESSION_ID': self.sid, 'CAROLINE_UI_PORT': '1',
               'CAROLINE_APP_CONTROL_SESSION_CAPABILITY': self.key}
        with mock.patch.dict(os.environ, env):
            self.cli = runpy.run_path(str(CLI), run_name='caroline_agent_test')
        self.requests = []
        for patcher in (
                mock.patch.dict(os.environ, env),
                mock.patch.object(ui_contract, '_adapter', return_value=self.adapter),
                mock.patch.object(ui_contract, '_engine_pref', return_value='pi'),
                mock.patch.object(Handler, '_adapter_owning', return_value=self.adapter),
                mock.patch('app_control.capability.issue', return_value=self.key),
                mock.patch('self_update.admit_work',
                           side_effect=lambda **kw: contextlib.nullcontext(True)),
                mock.patch('urllib.request.urlopen', side_effect=self.urlopen)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def urlopen(self, req, timeout):
        self.requests.append((req.get_method(), req.full_url, timeout))
        self.assertTrue(req.full_url.startswith('http://127.0.0.1:1/session/adp_caller/agent-runs'))
        handler = Handler(self.sid, {})
        handler.path = req.full_url[len('http://127.0.0.1:1'):]
        data = req.data or b''
        handler.rfile = io.BytesIO(data)
        handler.headers = {'Content-Length': str(len(data)), HEADER: req.get_header('X-caroline-agent-run')}
        handler._adapter_route(req.get_method())
        if handler.code >= 400:
            raise urllib.error.HTTPError(req.full_url, handler.code, '', {},
                                         io.BytesIO(json.dumps(handler.out).encode()))
        return io.BytesIO(json.dumps(handler.out).encode())

    def run_cli(self, *argv, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
             mock.patch('sys.stdin', io.StringIO(stdin) if stdin is not None else sys.stdin):
            try:
                code = self.cli['main'](list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def task_file(self, text='do the thing\nwith details'):
        handle = tempfile.NamedTemporaryFile('w', suffix='.md', delete=False, encoding='utf-8')
        handle.write(text)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_run_prints_the_reply_and_exits_zero(self):
        self.adapter.agent_run_start.return_value = {'run_id': 'run_1', 'status': 'running'}
        self.adapter.agent_run_wait.return_value = {'run_id': 'run_1', 'status': 'completed',
                                                    'reply': '结论:完成'}
        code, out, err = self.run_cli('run', '--target', 'freehand:m', '--task-file', self.task_file())
        self.assertEqual((code, out, err), (0, '结论:完成\n', ''))
        sid, target, task, nonce = self.adapter.agent_run_start.call_args.args
        self.assertEqual((sid, target, task), (self.sid, 'freehand:m', 'do the thing\nwith details'))
        self.assertRegex(nonce, r'^[0-9a-f]{32}$')
        self.adapter.agent_run_wait.assert_called_once_with(self.sid, 'run_1', 90.0)
        self.assertEqual(self.requests[-1][2], 110.0)
        # Standard input, explicit wait, machine-readable output.
        code, out, _ = self.run_cli('run', '--target', 'freehand:m', '--wait', '5', '--json',
                                    stdin='from stdin')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['reply'], '结论:完成')
        self.assertEqual(self.adapter.agent_run_start.call_args.args[2], 'from stdin')
        self.assertEqual(self.adapter.agent_run_wait.call_args.args[2], 5.0)

    def test_run_outcomes_map_to_exit_codes(self):
        self.adapter.agent_run_start.return_value = {'run_id': 'run_1', 'status': 'running'}
        path = self.task_file()
        cases = (
            ({'run_id': 'run_1', 'status': 'running'}, 3, 'run_1\n', 'caroline-agent wait --run run_1'),
            ({'run_id': 'run_1', 'status': 'failed', 'reason': 'timeout'}, 1, '', 'timeout'),
            ({'run_id': 'run_1', 'status': 'failed', 'error': '模型连接已失效', 'reply': None}, 1, '',
             '模型连接已失效'),
            ({'run_id': 'run_1', 'status': 'gone', 'reason': 'backend_restart'}, 1, '', '无法判定'),
            ({'run_id': 'run_1', 'status': 'stopped', 'reason': 'cancelled'}, 4, '', '已取消'),
            ({'run_id': 'run_1', 'status': 'completed', 'reply': None, 'reply_missing': True,
              'reply_error': '子运行结束时没有最终回复正文'}, 5, '', '没有最终回复正文'),
        )
        for result, expected, stdout, stderr in cases:
            self.adapter.agent_run_wait.return_value = result
            code, out, err = self.run_cli('run', '--target', 'freehand:m', '--task-file', path)
            self.assertEqual((code, out), (expected, stdout), result)
            self.assertIn(stderr, err)
            code, out, err = self.run_cli('wait', '--run', 'run_1', '--json')
            self.assertEqual((code, json.loads(out)), (expected, result))
        # --wait 0 returns the run id at once without waiting.
        self.adapter.agent_run_wait.reset_mock()
        code, out, err = self.run_cli('run', '--target', 'freehand:m', '--task-file', path, '--wait', '0')
        self.assertEqual((code, out), (3, 'run_1\n'))
        self.adapter.agent_run_wait.assert_not_called()
        # A lost wait still hands the run id back instead of inviting a second dispatch.
        self.adapter.agent_run_wait.side_effect = RuntimeError('boom')
        code, out, err = self.run_cli('run', '--target', 'freehand:m', '--task-file', path)
        self.assertEqual((code, out), (3, 'run_1\n'))
        self.assertIn('等待结果时出错', err)

    def test_refusals_and_usage_errors(self):
        self.adapter.agent_run_start.side_effect = AgentRunError(
            '当前会话已有一个子运行在执行；等它结束或先取消', 409, 'agent_run_busy')
        code, out, err = self.run_cli('run', '--target', 'freehand:m', '--task-file', self.task_file())
        self.assertEqual((code, out), (1, ''))
        self.assertIn('(409)', err)
        self.assertIn('已有一个子运行', err)
        code, _, err = self.run_cli('run', '--target', 'freehand:m', '--task-file', self.task_file('  \n'))
        self.assertEqual(code, 2)
        self.assertIn('任务说明', err)
        code, _, err = self.run_cli('run', '--target', 'freehand:m', '--task-file', '/nonexistent/task.md')
        self.assertEqual(code, 2)
        self.assertEqual(self.run_cli('run', '--task-file', self.task_file())[0], 2)   # --target required
        self.cli['main'].__globals__['ME'] = ''
        code, _, err = self.run_cli('list')
        self.assertEqual(code, 2)
        self.assertIn('CAROLINE_SESSION_ID', err)
        self.cli['main'].__globals__['ME'] = self.sid
        with mock.patch.dict(os.environ, {'CAROLINE_APP_CONTROL_SESSION_CAPABILITY': 'forged'}):
            code, _, err = self.run_cli('list')
        self.assertEqual(code, 1)
        self.assertIn('身份', err)

    def test_list_status_and_cancel(self):
        self.adapter.agent_targets.return_value = [
            {'id': 'freehand:local', 'engine': 'freehand', 'model': 'local', 'label': 'Freehand · Local',
             'default': True}]
        code, out, _ = self.run_cli('list')
        self.assertEqual(code, 0)
        self.assertIn('freehand:local', out)
        self.assertIn('Freehand · Local', out)
        code, out, _ = self.run_cli('list', '--json')
        self.assertEqual(json.loads(out)['targets'][0]['id'], 'freehand:local')
        self.adapter.agent_targets.return_value = []
        self.assertIn('没有可用的目标', self.run_cli('list')[1])
        self.adapter.agent_run_status.return_value = {'run_id': 'run_1', 'status': 'running',
                                                      'target': 'freehand:local'}
        code, out, _ = self.run_cli('status', '--run', 'run_1')
        self.assertEqual((code, out), (0, 'run_1  running  freehand:local\n'))
        self.assertEqual(json.loads(self.run_cli('status', '--run', 'run_1', '--json')[1])['status'],
                         'running')
        self.adapter.agent_run_cancel.return_value = {'run_id': 'run_1', 'status': 'running'}
        code, out, _ = self.run_cli('cancel', '--run', 'run_1')
        self.assertEqual(code, 0)
        self.assertIn('已请求取消 run_1', out)
        self.adapter.agent_run_cancel.assert_called_once_with(self.sid, 'run_1')

    def test_help_is_chinese_and_lists_exit_codes(self):
        code, out, _ = self.run_cli('--help')
        self.assertEqual(code, 0)
        for word in ('子运行', 'list', 'run', 'wait', 'status', 'cancel', '退出码'):
            self.assertIn(word, out)

    def test_command_is_registered_for_every_installer(self):
        import desk_launcher
        root = CLI.parents[2]
        self.assertIn('caroline-agent', desk_launcher.TOOLS)
        self.assertIn('for _tool in caroline caroline-agent ',
                      (root / 'caroline/bin/caroline').read_text(encoding='utf-8'))
        self.assertTrue(os.access(CLI, os.X_OK))
        for name in ('orientation.md', 'orientation.en.md'):
            self.assertIn('caroline-agent run --target', (root / 'common' / name).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
