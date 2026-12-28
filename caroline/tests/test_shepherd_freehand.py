"""Real Freehand Python runtime with disposable HOME and loopback-only model."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from shepherd.freehand_codec import encode_round, public
from shepherd.freehand_runner import check_ready
from shepherd.store import Conflict, SourceVerificationError
from shepherd.context_admission import RejectionTracker


class ModelCatalog(unittest.TestCase):
    def test_native_sol_uses_only_the_matching_pi_codex_route(self):
        from engine_adapters.freehand import FreehandAdapter
        worker = FreehandAdapter.__new__(FreehandAdapter)
        legacy = 'gpt-6.1-sol'
        codex = 'pi/openai-codex/' + legacy
        native = {'models': [{'id': legacy, 'default': True, 'route': 'old', 'provider': 'native'},
                             {'id': 'local-test', 'default': False, 'route': 'local', 'provider': 'native'}],
                  'native_overhead': 100}
        pi = [{'id': 'pi/other/' + legacy, 'default': False, 'provider': 'other'},
              {'id': codex, 'default': False, 'provider': 'openai-codex',
               'defaultEffort': 'high', 'efforts': [{'id': 'high'}]}]
        with mock.patch('engine_adapters.freehand.catalog', return_value=native), \
             mock.patch.object(worker, '_pi_models', return_value=pi), \
             mock.patch('shepherd.freehand_pi.resolve', return_value=('codex', {'provider':'openai-codex'})):
            menu = worker.options_catalog()['models']
            self.assertEqual([m['id'] for m in menu], ['local-test', 'pi/other/' + legacy, codex])
            self.assertEqual([m['id'] for m in menu if m['default']], [codex])
            self.assertEqual(worker.normalize_options({'model': legacy})['model'], codex)
            for opts in ({}, {'model':'default'}, {'model':legacy}, {'model':codex}):
                execution = worker.execution_options(opts)
                self.assertEqual(execution['model'], codex)
                self.assertEqual(execution['_freehand_route'], 'codex')
                self.assertEqual(execution['_freehand_pi']['provider'], 'openai-codex')
            self.assertEqual(worker.execution_options({'model':'local-test'})['_freehand_route'], 'local')
            pi.pop()
            for opts in ({}, {'model':legacy}):
                with self.assertRaisesRegex(Conflict, 'Pi 模型已不可用'):
                    worker.execution_options(opts)


class Codec(unittest.TestCase):
    def test_order_and_replay(self):
        begin = {'type': 'start', 'call': 'call_demo', 'name': 'bash', 'args': {'command': 'echo demo'}}
        end = {'type': 'end', 'call': 'call_demo', 'output': 'demo'}
        answer = {'type': 'answer', 'text': 'answer'}
        items = public([begin, end, answer])
        rows = encode_round({'round_id': 'r', 'offset': 1, 'entry_hash': '1'*64, 'public': items})
        self.assertEqual([i['type'] for i in rows], ['function_call', 'function_call_output', 'message'])
        self.assertEqual(rows[0]['call_id'], rows[1]['call_id'])
        for events in ([end], [begin, answer], [begin, end, end], [answer, begin], [{'type': 'unknown'}]):
            with self.assertRaises(SourceVerificationError):
                public(events)

    def test_even_bypass_requires_matching_call_and_arguments(self):
        from shepherd.freehand_runner import approve_tool
        runner = mock.Mock(options={'mode': 'bypassPermissions'}, operation='turn')
        runner.cancelled.is_set.return_value = False
        runner.connector.native_cwd = os.getcwd()
        call = {'call': 'c1', 'name': 'write', 'args': {'file_path': 'x', 'content': 'ok'}}
        for change in ({'name': 'bash'}, {'call': 'c2'}, {'request': ''},
                       {'args': {'file_path': 'other', 'content': 'ok'}}):
            with self.assertRaises(Conflict):
                approve_tool(runner, call, {**call, 'request': 'a', **change})
        runner.operation = 'compact'
        self.assertFalse(approve_tool(runner, call, dict(call, request='a')))
        runner.operation = 'turn'
        runner.cancelled.is_set.return_value = True
        self.assertFalse(approve_tool(runner, call, dict(call, request='a')))
        runner.on_permission.assert_not_called()

    def test_isolated_file_tool_import_and_replace(self):
        import subprocess
        tool = Path(__file__).resolve().parents[1] / 'lib/shepherd/freehand_files.py'
        with tempfile.TemporaryDirectory() as tmp:
            code = '''
import os, runpy, sys
from pathlib import Path
before = list(sys.path)
apply = runpy.run_path(sys.argv[1])['apply']
assert sys.path == before
p = Path('script')
p.write_text('old', encoding='utf-8')
p.chmod(0o700)
apply('edit', {'file_path':'script', 'old_string':'old', 'new_string':'new'}, [], lambda: None)
assert p.read_text(encoding='utf-8') == 'new'
if os.name != 'nt':
    assert p.stat().st_mode & 0o777 == 0o700
'''
            subprocess.run([sys.executable, '-I', '-c', code, str(tool)], cwd=tmp, check=True, timeout=15)

    def test_file_tool_cancel_before_replace_preserves_original(self):
        from shepherd.freehand_files import apply
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve() / 'sample.txt'
            target.write_text('original')
            with self.assertRaises(InterruptedError):
                apply('write', {'file_path':str(target), 'content':'changed'},
                      [str(target.parent)], mock.Mock(side_effect=InterruptedError))
            self.assertEqual(target.read_text(), 'original')
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_reject_bad_receipt(self):
        import hashlib
        data = {'system': 'new', 'prefix': []}
        ack = {'type': 'ready', 'system': hashlib.sha256(b'new').hexdigest(), 'history': 1,
               'receipt': {'checkpoint_id': 'a', 'text_sha256': 'x'}}
        with self.assertRaises(Conflict):
            check_ready(ack, data, {'checkpoint_id': 'a', 'text_sha256': 'y'})

    def test_no_replay_after_tool(self):
        tracker = RejectionTracker('freehand')
        tracker.observe({'type': 'start'})
        tracker.observe({'type': 'failure', 'status': 'context_full'})
        self.assertTrue(tracker.rejected)
        self.assertFalse(tracker.retryable('failed_recoverable'))


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['content-length'])))
        if hasattr(self.server, 'expected_auth'):
            self.server.auth_matches.append(self.headers.get('Authorization') == 'Bearer ' + self.server.expected_auth)
        self.server.calls.append(request)
        self.server.affinity.append(self.headers.get('x-session-affinity'))
        if getattr(self.server, 'deny', False):
            self.send_response(403)
            self.send_header('Content-Type','application/json')
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"private-fixture-error"}}')
            return
        tool = self.server.tool
        self.server.tool = False
        if tool:
            name, args = ('bash', {'command': 'touch exact-approved', 'description': 'test approval'}) if tool is True else tool
            delta = {'role': 'assistant', 'tool_calls': [{'id': 'call_demo', 'index': 0, 'type': 'function',
                'function': {'name': name, 'arguments': json.dumps(args)}}]}
        else:
            delta = {'role': 'assistant', 'content': 'local reply'}
        if getattr(self.server, 'thinking', ''):
            delta['reasoning_content'] = self.server.thinking
        frames = [{'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]},
                  {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls' if tool else 'stop'}],
                   'usage': {'prompt_tokens': 20, 'completion_tokens': 5, 'total_tokens': 25}}]
        if getattr(self.server, 'simulate_cache', False):
            # Only a repeat with the same nonempty key and unchanged prefix can hit.
            key = request.get('prompt_cache_key')
            hit = key and any(prev.get('prompt_cache_key') == key
                              and prev['messages'] == request['messages'][:len(prev['messages'])]
                              for prev in self.server.calls[:-1])
            frames[-1]['usage']['prompt_tokens_details'] = {'cached_tokens': 12 if hit else 0}
        body = ''.join('data: '+json.dumps({'id': 'local', 'object': 'chat.completion.chunk',
                        'created': 1, 'model': 'local-test', **f})+'\n\n' for f in frames)+'data: [DONE]\n\n'
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())


def _wait_pi_refresh_idle(timeout=30):
    """Pi 目录缓存过期后由后台线程启动 pi 刷新，它会向当前 HOME 写 .pi/agent。
    HOME 指向用例的临时目录，要等它结束再删，否则 rmtree 会撞上新写入的文件。"""
    import settings
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with settings._PI_PROBE_LOCK:
            if not any(settings._PI_BACKGROUND.values()):
                return
        time.sleep(.05)


@unittest.skipUnless(shutil.which('freehand'), 'optional Freehand installation required')
class Native(unittest.TestCase):
    def setUp(self):
        from engine_adapters.shepherd import ShepherdAdapter
        from test_engine_adapters_gui import Recorder
        from test_shepherd_agy import _wait_peer_index_idle
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.work = root / 'work'
        (self.work / 'prompts').mkdir(parents=True)
        (self.work / 'prompts/style.md').write_text('')
        self.model = ThreadingHTTPServer(('127.0.0.1', 0), Model)
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        self.model.calls = []
        self.model.affinity = []
        self.model.tool = False
        threading.Thread(target=self.model.serve_forever, daemon=True).start()
        self.home = root / 'fh'
        self.home.mkdir()
        (self.home/'config.json').write_text(json.dumps({'provider': 'openai-chat', 'model': 'local-test',
            'api_base': 'http://127.0.0.1:%s/v1' % self.model.server_port, 'auth': 'none',
            'context_window': 128000, 'retry_budget_s': 0, 'compaction': {'keep_recent_tokens': 80}}))
        patcher = mock.patch.dict(os.environ, {'HOME':str(root), 'FREEHAND_HOME':str(self.home)})
        patcher.start(); self.addCleanup(patcher.stop)
        self.adapter = ShepherdAdapter(str(root / 'data'), str(self.work), Recorder())
        self.adapter._recovery.stop()
        self.addCleanup(_wait_peer_index_idle)
        self.addCleanup(_wait_pi_refresh_idle)
        self.addCleanup(self.adapter.shutdown)
        self.sid = self.adapter.create_session(opts={'active_engine': 'freehand'})['id']
        self.seq = 0

    def turn(self, prompt, grounding='CURRENT-SYSTEM', *, interrupted=False, expected_error=None):
        self.seq += 1
        ctx = {'sid': self.sid, 'msg_id': 'msg_%d' % self.seq, 'seq': self.seq, 'parts': {},
               'order': [], 'last_tool': None, 't0': 1, 'text': prompt, '_user_text': prompt,
               'opts': {**self.adapter.execution_options(self.sid), '_grounding': grounding}, 'saved': []}
        self.adapter._live[self.sid] = ctx
        self.adapter._turn_seq[self.sid] = self.seq
        try:
            error = self.adapter._turn_dispatch(ctx, None, dict(os.environ), None)
            if expected_error:
                self.assertIn(expected_error, error)
            elif interrupted:
                self.assertIn('回合未完成', error)
            else:
                self.assertIsNone(error)
            return ctx
        finally:
            self.adapter._live.pop(self.sid, None)

    def test_cold_restore_and_current_instructions(self):
        first = self.turn('question-one')
        self.assertEqual([p['text'] for p in first['parts'].values() if p['type']=='text'], ['local reply'])
        self.turn('question-two', 'NEW-SYSTEM')
        self.assertEqual(len(self.model.calls), 2)
        wire = json.dumps(self.model.calls[-1]['messages'])
        self.assertEqual(wire.count('question-one'), 1)
        self.assertEqual(wire.count('question-two'), 1)
        self.assertIn('local reply', wire)
        self.assertIn('NEW-SYSTEM', wire)
        self.assertNotIn('CURRENT-SYSTEM', wire)
        self.assertFalse((self.home / 'sessions').exists())

    def reopen(self):
        from engine_adapters.shepherd import ShepherdAdapter
        from test_engine_adapters_gui import Recorder
        old = self.adapter
        old.shutdown()
        self.adapter = ShepherdAdapter(old.data_home, str(self.work), Recorder())
        self.adapter._recovery.stop()
        self.addCleanup(self.adapter.shutdown)

    def test_clear_removes_earlier_turns_from_model_requests(self):
        def wire(prompt):
            before = len(self.model.calls)
            self.turn(prompt)
            self.assertEqual(len(self.model.calls), before + 1)
            return json.dumps(self.model.calls[-1])
        self.turn('cleared-violet ' + 'abcde ' * 800)
        self.turn('cleared-amber ' + '12345 ' * 100)
        result = self.adapter.compact_session(self.sid)  # An old checkpoint exists too.
        self.assertTrue(result['ok'], result)
        self.assertIn('cleared-amber', wire('cleared-green'))
        self.assertEqual(self.adapter.clear_context(self.sid)['result'], 'success')
        first = wire('fresh-one')
        self.assertIn('fresh-one', first)
        self.assertNotIn('cleared-', first)
        second = wire('fresh-two')
        self.assertIn('fresh-one', second)
        self.assertNotIn('cleared-', second)
        self.reopen()
        third = wire('fresh-three')
        self.assertIn('fresh-two', third)
        self.assertNotIn('cleared-', third)
        # Clear, then restart before anything else is sent.
        self.assertEqual(self.adapter.clear_context(self.sid)['result'], 'success')
        self.reopen()
        last = wire('newest')
        self.assertNotIn('cleared-', last)
        self.assertNotIn('fresh-', last)

    def test_cross_engine_suffix_once(self):
        from shepherd.resident_process import drop
        from test_shepherd_agy import FAKE
        launch = self.home / 'agy'
        launch.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, FAKE))
        launch.chmod(0o700)
        service = self.adapter.service
        with mock.patch.dict(os.environ, {'PATH': str(self.home)+os.pathsep+os.environ['PATH']}):
            self.turn('first-fh')
            active = service.switch(self.sid, 'antigravity', str(self.work))
            try:
                self.turn('middle-agy')
            finally:
                drop(active['binding']['binding_id'])
            service.switch(self.sid, 'freehand', str(self.work))
            self.turn('last-fh')
        messages = self.model.calls[-1]['messages']
        self.assertEqual(json.dumps(messages).count('first-fh'), 1)
        self.assertEqual(json.dumps(messages).count('answer to: middle-agy'), 1)
        self.assertEqual(json.dumps(messages).count('last-fh'), 1)
        self.assertEqual(len(self.model.calls), 2)

    def test_unknown_window_sends_bounded_history(self):
        self.turn('important fact: green')
        worker = self.adapter._worker('freehand')
        actual = worker.execution_options
        with mock.patch.object(worker, 'execution_options', side_effect=lambda opts: {
                **actual(opts), '_context_window': 0}), mock.patch(
                'shepherd.unified_archive.UnifiedArchive.checkpoint', return_value=None):
            ctx = self.turn('small-model')
        self.assertIn('_history_reduction', ctx)
        wire = json.dumps(self.model.calls[-1]['messages'])
        self.assertIn('Recent verified rounds:', wire)
        self.assertIn('important fact: green', wire)
        self.turn('back-to-normal')
        self.assertEqual(json.dumps(self.model.calls[-1]['messages']).count('small-model'), 1)

    def test_switch_and_fallback_restore(self):
        self.turn('history-before-switch')
        service = self.adapter.service
        service.switch(self.sid, 'pi', str(self.work))
        service.switch(self.sid, 'freehand', str(self.work))
        self.turn('history-after-switch')
        self.assertEqual(json.dumps(self.model.calls[-1]).count('history-before-switch'), 1)
        worker = self.adapter._worker('freehand')
        actual = worker.execution_options
        with mock.patch.object(worker, 'execution_options', side_effect=lambda opts: {
                **actual(opts), '_context_window': 0, '_freehand_route': 'invalid'}):
            with self.assertRaisesRegex(Conflict, '服务配置已改变'):
                self.turn('must-not-dispatch')
        self.assertEqual(len(self.model.calls), 2)

    def use_pi_model(self, *, cache=False):
        from shepherd.pi_connector import pi_sdk_root
        if not pi_sdk_root() or not shutil.which('node'):
            self.skipTest('optional Pi SDK required')
        directory = self.home / 'pi'
        directory.mkdir()
        self.pi_config = directory / 'models.json'
        self.pi_config.write_text(json.dumps({'providers': {'fixture': {
            'baseUrl': 'http://127.0.0.1:%s/v1' % self.model.server_port,
            'api': 'openai-completions', 'apiKey': 'loopback-only',
            'models': [{'id': 'local-test', 'name': 'Local test', 'reasoning': False,
                        'input': ['text'], 'contextWindow': 128000, 'maxTokens': 4096}]}}}), encoding='utf-8')
        if cache:
            self.model.simulate_cache = True
            config = json.loads(self.pi_config.read_text(encoding='utf-8'))
            config['providers']['fixture']['models'][0]['compat'] = {
                'promptCacheKeyMode': 'enabled', 'sendSessionAffinityHeaders': True}
            self.pi_config.write_text(json.dumps(config), encoding='utf-8')
        for patcher in [mock.patch.dict(os.environ, {'PI_CODING_AGENT_DIR': str(directory)}),
                        mock.patch('pi_extensions.provider_extension_args', return_value=[]),
                        mock.patch('settings._pi_current_model', return_value='fixture/local-test'),
                        mock.patch('settings._pi_model_catalog', return_value=[{
                            'id':'fixture/local-test', 'provider':'fixture', 'name':'Local test',
                            'thinking_levels':['off'], 'input':['text'], 'context_window':128000}])]:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.pi_id = 'pi/fixture/local-test'
        self.adapter.update_session_options(self.sid, {'model':self.pi_id, 'effort':'off'}, engine='freehand')

    def set_mode(self, mode):
        self.adapter.update_session_options(self.sid, {'mode':mode}, engine='freehand')
        return self.adapter.execution_options(self.sid)['mode']

    def test_permission_catalog(self):
        opts = self.adapter.options_for_session(self.sid)
        self.assertEqual([m['id'] for m in opts['modes']], ['default', 'acceptEdits', 'bypassPermissions'])
        self.assertEqual(opts['ui']['modeDefault'], 'default')
        self.assertEqual(self.adapter.execution_options(self.sid)['mode'], 'default')
        self.assertEqual(self.set_mode('bypassPermissions'), 'bypassPermissions')
        self.assertEqual(self.set_mode('unrecognized'), 'default')
        self.assertEqual(self.set_mode('acceptEdits'), 'acceptEdits')
        self.adapter.update_session_options(self.sid, {'effort':'high'}, engine='pi')
        self.assertEqual(self.adapter.execution_options(self.sid)['mode'], 'acceptEdits')

    def test_three_permission_modes(self):
        target = self.work/'sample.txt'
        shell = self.work/'exact-approved'
        write = ('write', {'file_path':'sample.txt', 'content':'before $(touch exact-approved)'})
        edit = ('edit', {'file_path':str(target), 'old_string':'before', 'new_string':'after'})
        with mock.patch.object(self.adapter, '_ask_claude_permission', return_value={'allow':False}) as ask:
            self.model.tool = write
            self.turn('confirm writes')
            ask.assert_called_once()
            self.assertEqual(ask.call_args.args[1]['tool'], 'Write')
            self.assertFalse(target.exists())
            ask.reset_mock()
            self.set_mode('acceptEdits')
            self.model.tool = write
            self.turn('make file')
            self.assertEqual(target.read_text(), write[1]['content'])
            self.model.tool = edit
            ctx = self.turn('change one word')
            self.assertEqual(target.read_text(), 'after $(touch exact-approved)')
            self.assertIn('edit', [p.get('tool') for p in ctx['parts'].values()])
            self.assertIn('edit', [t['function']['name'] for t in self.model.calls[-1]['tools']])
            ask.assert_not_called()
            self.model.tool = True
            self.turn('bash still asks')
            ask.assert_called_once()
            self.assertFalse(shell.exists())
            ask.reset_mock()
            self.set_mode('bypassPermissions')
            self.model.tool = True
            self.turn('shell allowed')
            ask.assert_not_called()
            self.assertTrue(shell.exists())
            shell.unlink()
            self.set_mode('default')
            self.model.tool = True
            self.turn('back to default')
            ask.assert_called_once()
            self.assertFalse(shell.exists())

    def test_pi_permission_modes(self):
        self.use_pi_model()
        self.test_three_permission_modes()

    def test_auto_edits_reject_outside_and_links(self):
        self.set_mode('acceptEdits')
        outside = self.work.parent/'outside.txt'
        outside.write_text('unchanged')
        (self.work/'link').symlink_to(outside)
        with mock.patch.object(self.adapter, '_ask_claude_permission', return_value={'allow':True}) as ask:
            for target in ('../outside.txt', str(outside), 'link'):
                self.model.tool = ('write', {'file_path':target, 'content':'wrong'})
                ctx = self.turn('invalid write')
                self.assertEqual(outside.read_text(), 'unchanged')
                self.assertEqual([p['state']['status'] for p in ctx['parts'].values()
                                  if p.get('tool') == 'write'], ['error'])
            ask.assert_not_called()

    def test_bypass_keeps_managed_guards(self):
        self.set_mode('bypassPermissions')
        managed = self.work/'.memory'/'_sealed'
        managed.mkdir(parents=True)
        with mock.patch.object(self.adapter, '_ask_claude_permission', return_value={'allow':True}) as ask:
            for tool in [('write', {'file_path':'.memory/_sealed/demo', 'content':'wrong'}),
                         ('bash', {'command':'echo wrong > .memory/_sealed/demo', 'description':'fixture'}),
                         ('bash', {'command':'cat live-request-context-demo.txt', 'description':'fixture'})]:
                self.model.tool = tool
                ctx = self.turn('protected operation')
                self.assertFalse((managed/'demo').exists())
                self.assertTrue(any('blocked' in p.get('state', {}).get('output', '')
                                    for p in ctx['parts'].values()))
            ask.assert_not_called()

    def test_child_cannot_inherit_remembered_bypass(self):
        ad = self.adapter
        ad.index[self.sid]['domain'] = 'as-fixture'
        self.set_mode('bypassPermissions')
        with mock.patch('domains._ensure_domain_dir', return_value=str(self.work)), \
             mock.patch('workbench._wb_state_read', return_value={
                 'engine_opts': {'freehand': {'mode':'bypassPermissions'}}}):
            self.turn('fork anchor')
            ad._rewrite_msgs(self.sid, msgs=[{
                'info': {'id':'assistant', 'role':'assistant', 'sessionID':self.sid, 'seq':self.seq},
                'parts': [{'type':'text','text':'local reply'}]}])
            child = ad.fork_session(self.sid, assistant_parent='as-fixture')['id']
            self.assertEqual(ad.execution_options(child)['mode'], 'default')
            # Simulate an older child first selecting this engine.
            ad.index[child]['engine_opts'].pop('freehand')
            fallback = {'mode':'bypassPermissions'}
            self.assertEqual(ad.session_options(child, fallback, engine='freehand')['mode'], 'default')
            ad.update_session_options(child, {'effort':'low'}, fallback, engine='freehand')
            self.assertEqual(ad.execution_options(child)['mode'], 'default')
            ad.update_session_options(child, {'mode':'acceptEdits'}, engine='freehand')
            self.assertEqual(ad.execution_options(child)['mode'], 'acceptEdits')
            self.assertEqual(ad.execution_options(self.sid)['mode'], 'bypassPermissions')

    def test_pi_menu_and_route(self):
        self.use_pi_model()
        worker = self.adapter._worker('freehand')
        rows = worker.options_catalog()['models']
        self.assertEqual([m['id'] for m in rows if m['default']], ['local-test'])
        self.assertEqual(rows[-1]['id'], self.pi_id)
        self.assertEqual(rows[-1]['efforts'][0]['id'], 'off')
        self.assertNotIn('route', rows[-1])
        opts = worker.execution_options({'model':self.pi_id})
        self.assertEqual(opts['_context_window'],128000)
        self.assertNotEqual(opts['_freehand_route'],worker.execution_options({})['_freehand_route'])
        self.assertNotIn('_freehand_pi',worker.execution_options({'_freehand_pi':'injected'}))
        with self.assertRaises(Conflict):
            worker.execution_options({'model':self.pi_id,'effort':'high'})
        with self.assertRaises(Conflict):
            worker.execution_options({'model':'pi/wrong/local-test'})
        self.pi_config.write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(Conflict,'Pi 模型'):
            self.turn('no-dispatch')
        self.assertEqual(self.model.calls, [])

    def test_pi_cache_affinity_across_turns_and_tools(self):
        self.use_pi_model(cache=True)
        first = self.turn('cache anchor')
        self.model.tool = True
        with mock.patch.object(self.adapter, '_ask_claude_permission', return_value={'allow':False}):
            second = self.turn('tool loop')
        self.assertEqual(len(self.model.calls), 3)
        key = self.model.calls[0].get('prompt_cache_key')
        self.assertTrue(key)
        self.assertNotIn(self.sid, key)
        self.assertEqual(self.model.affinity, [key]*3)
        self.assertEqual([r.get('prompt_cache_key') for r in self.model.calls], [key]*3)
        for a, b in zip(self.model.calls, self.model.calls[1:]):
            self.assertEqual(a['messages'], b['messages'][:len(a['messages'])])
            self.assertEqual(a['tools'], b['tools'])
        self.assertEqual(first['_token_usage']['cached'], 0)
        self.assertEqual(second['_token_usage']['cached'], 24)
        self.assertEqual(second['_token_usage']['total'], 50)
        self.assertEqual(self.adapter._turn_usage(second)['cached'], 24)
        changed = self.turn('new instructions', grounding='DIFFERENT-GROUNDING')
        self.assertEqual(self.model.calls[-1]['prompt_cache_key'], key)
        self.assertEqual(changed['_token_usage']['cached'], 0)
        self.assertIn('DIFFERENT-GROUNDING', json.dumps(self.model.calls[-1]['messages']))
        self.sid = self.adapter.create_session(opts={'active_engine': 'freehand'})['id']
        self.adapter.update_session_options(self.sid, {'model':self.pi_id, 'effort':'off'}, engine='freehand')
        other = self.turn('cache anchor')
        self.assertTrue(self.model.calls[-1].get('prompt_cache_key'))
        self.assertNotEqual(key, self.model.calls[-1]['prompt_cache_key'])
        self.assertEqual(other['_token_usage']['cached'], 0)

    def test_pi_real_sdk_turns_and_tools(self):
        self.use_pi_model()
        self.test_cold_restore_and_current_instructions()
        self.assertEqual(self.model.calls[0]['model'],'local-test')
        self.assertEqual(self.model.calls[0]['tools'][0]['function']['name'],'bash')
        self.test_approval_gates_actual_shell()
        self.assertIn('tool', [m['role'] for m in self.model.calls[-1]['messages']])
        self.assertEqual(len(self.model.calls),6)

    def test_pi_readable_thinking_is_shown_but_not_replayed(self):
        self.use_pi_model()
        self.model.thinking = 'visible thought\n\n'
        self.set_mode('bypassPermissions')
        self.model.tool = True
        ctx = self.turn('show thinking')
        kinds = [(p['type'], p.get('text')) for p in map(ctx['parts'].get, ctx['order'])]  # saved as UI history
        self.assertEqual([k for k in kinds if k[0] == 'reasoning'], [('reasoning', 'visible thought')] * 2)
        self.assertEqual(kinds[-1], ('text', 'local reply'))
        self.turn('next')
        self.assertNotIn('visible thought', json.dumps(self.model.calls[-1]['messages']))

    def test_managed_freehand_isolated_transport_approvals_and_history(self):
        import secrets
        from model_registry import default_registry
        from shepherd.pi_connector import pi_sdk_root
        if not pi_sdk_root() or not shutil.which('node'):
            self.skipTest('optional Pi SDK required')
        self.turn('before-switch')
        marker = secrets.token_hex(24)
        with mock.patch.dict(os.environ, {'CAROLINE_MODEL_SECRETS_PATH':str(self.home/'vault'/'test.json')}):
            registry = default_registry(self.adapter.data_home)
            created = registry.create_connection(alias='shared', service_id='custom',
                engines=['freehand','pi'], protocol='chat_completions', models=['local-test'],
                secret=marker, base_url=f'http://127.0.0.1:{self.model.server_port}/v1',
                allow_loopback_http=True)
            route = next(r for r in created['routes'] if r['engine'] == 'freehand')
            op = dict(operation_id='select', engine='freehand', model_source='managed',
                      route_id=route['route_id'], route_epoch=1, expected_revision=0)
            select = self.adapter.update_model_selection
            status, preview = select(self.sid, op, registry=registry)
            self.assertEqual(status, 409)
            self.assertEqual(len(self.model.calls), 1)
            result = select(self.sid, dict(op, confirmation=preview['confirmation']), registry=registry)
            self.assertEqual(result[0], 200)
            self.model.expected_auth = marker
            self.model.auth_matches = []
            self.test_approval_gates_actual_shell()
            self.assertEqual(self.model.auth_matches, [True]*4)
            self.assertIn('before-switch', str(self.model.calls[1]['messages']))
            self.model.tool = ('bash', {'command':'test -z "$CAROLINE_MODEL_ACCESS" && touch private-env',
                                        'description':'assert transport isolation'})
            with mock.patch.object(self.adapter, '_ask_claude_permission', return_value={'allow':True}):
                self.turn('check isolation')
            self.assertTrue((self.work/'private-env').exists())
            self.assertNotIn(marker, str(self.model.calls))
            self.assertNotIn(marker, str(self.adapter.model_selection_state(self.sid)))
            self.model.deny = True
            prior = len(self.model.calls)
            self.turn('should not fallback', expected_error='Pi 模型请求失败')
            self.assertEqual(len(self.model.calls), prior + 1)

    def test_pi_error_stops_without_fallback(self):
        self.use_pi_model()
        self.model.deny = True
        failed = self.turn('declined-pi-request', expected_error='Pi 模型请求失败')
        self.assertEqual(len(self.model.calls), 1)
        self.assertNotIn('private-fixture-error', str(failed.get('engine_error')))
        self.assertIn('Pi', failed.get('engine_error', ''))

    def test_pi_cancel_while_waiting_for_permission(self):
        self.use_pi_model()
        self.test_cancel_during_permission()

    def test_pi_native_switch_and_recap(self):
        from engine_adapters.recap import _RecapRun
        self.use_pi_model(cache=True)
        self.turn('pi-marker-A')
        chat_key = self.model.calls[-1]['prompt_cache_key']
        snap = self.adapter._recap_snapshot(self.sid, {'seq':1,'opts':self.adapter.execution_options(self.sid)})
        snap['_prompt'] = 'pi-side-recap'
        self.assertEqual(self.adapter.recap_generate(self.sid, _RecapRun(self.sid, 1), snap),'local reply')
        self.assertFalse(self.model.calls[-1].get('tools'))
        self.assertIn('pi-side-recap',json.dumps(self.model.calls[-1]))
        self.assertNotEqual(self.model.calls[-1]['prompt_cache_key'], chat_key)
        self.adapter.update_session_options(self.sid, {'model':'local-test', 'effort':''}, engine='freehand')
        self.turn('native-marker-B')
        self.adapter.update_session_options(self.sid, {'model':self.pi_id, 'effort':'off'}, engine='freehand')
        self.turn('pi-marker-C')
        self.assertEqual(self.model.calls[-1]['prompt_cache_key'], chat_key)
        wire = json.dumps(self.model.calls[-1]['messages'])
        for marker in ['pi-marker-A','native-marker-B','pi-marker-C']:
            self.assertEqual(wire.count(marker),1)
        self.assertNotIn('pi-side-recap',wire)

    def test_pi_mixed_summary_and_recent_turn(self):
        self.use_pi_model()
        self.turn('old-history-' + 'long sample data '*17000)
        self.model.tool = True
        with mock.patch.object(self.adapter, '_ask_claude_permission', return_value={'allow':False}) as ask:
            self.turn('recent-marker-61fh')
            ask.assert_called_once()
        worker = self.adapter._worker('freehand')
        actual = worker.execution_options
        with mock.patch.object(worker, 'execution_options', side_effect=lambda opts: {
                **actual(opts), '_context_window': 48000}):
            self.turn('current-marker-61fh')
        messages = self.model.calls[-1]['messages']
        wire = json.dumps(messages)
        self.assertIn('This summary covers only the prefix', wire)
        self.assertEqual(wire.count('recent-marker-61fh'), 1)
        self.assertEqual(wire.count('current-marker-61fh'), 1)
        self.assertLess(wire.index('recent-marker-61fh'), wire.index('current-marker-61fh'))
        self.assertEqual(len(self.model.calls), 4)
        self.assertEqual(sum(m['role']=='tool' for m in messages), 1)
        self.assertFalse((self.work/'exact-approved').exists())
        self.turn('follow-up-61fh')
        wire = json.dumps(self.model.calls[-1]['messages'])
        self.assertEqual(wire.count('recent-marker-61fh'), 1)
        self.assertEqual(wire.count('current-marker-61fh'), 1)

    def test_pi_real_sdk_compact(self):
        self.use_pi_model(cache=True)
        self.turn('old-' + 'abcde '*800)
        self.turn('recent-' + '12345 '*100)
        result = self.adapter.compact_session(self.sid)
        self.assertTrue(result.get('ok'), result)
        self.assertFalse(self.model.calls[-1].get('tools'))
        chat_key = self.model.calls[0]['prompt_cache_key']
        self.assertNotEqual(self.model.calls[-1]['prompt_cache_key'], chat_key)
        self.turn('after-compaction')
        self.assertEqual(self.model.calls[-1]['prompt_cache_key'], chat_key)
        wire = json.dumps(self.model.calls[-1]['messages'])
        self.assertNotIn('abcde '*100, wire)
        self.assertIn('recent-',wire)
        self.assertNotIn('/compact',wire)

    def test_missing_grounding_blocks_before_dispatch(self):
        with self.assertRaisesRegex(Conflict, '系统约定构造失败'):
            self.turn('no-dispatch', '')
        self.assertEqual(self.model.calls, [])

    def test_manual_compaction_restores_tail(self):
        self.turn('old-' + 'abcde '*800)
        self.turn('recent-' + '12345 '*100)
        result = self.adapter.compact_session(self.sid)
        self.assertTrue(result.get('ok'), result)
        self.turn('after-compaction')
        wire = json.dumps(self.model.calls[-1]['messages'])
        self.assertNotIn('abcde '*100, wire)
        self.assertIn('recent-', wire)
        self.assertIn('local reply', wire)
        self.assertNotIn('/compact', wire)
        from shepherd.context_fallback import _native_text
        connector = self.adapter.service.connector(self.adapter.service.active(self.sid)['binding'])
        opts = self.adapter._worker('freehand').execution_options({})
        _, cp, _ = connector.context(opts, read_only=True)
        self.assertIn('local reply', _native_text(cp['payload']['native'], 10000))

    def test_recap_disposable_branch(self):
        from engine_adapters.recap import _RecapRun
        self.set_mode('bypassPermissions')
        self.turn('before-recap')
        before = self.adapter.service.active(self.sid)
        snap = self.adapter._recap_snapshot(self.sid, {'seq': 1, 'opts': {}})
        snap['_prompt'] = 'recap-now'
        self.model.tool = True
        answer = self.adapter.recap_generate(self.sid, _RecapRun(self.sid, 1), snap)
        self.assertEqual(answer, 'local reply')
        self.assertFalse((self.work/'exact-approved').exists())
        self.assertFalse(self.model.calls[1].get('tools'))
        self.assertEqual(self.adapter.service.active(self.sid), before)
        self.turn('after-recap')
        self.assertNotIn('recap-now', json.dumps(self.model.calls[-1]))

    def test_cancel_during_permission(self):
        self.model.tool = True
        def stop(sid, request):
            self.adapter._live[sid]['_shepherd_runner'].cancel()
            return {'allow': True}
        with mock.patch.object(self.adapter, '_ask_claude_permission', side_effect=stop):
            self.turn('cancel before execution', interrupted=True)
        self.assertFalse((self.work/'exact-approved').exists())
        state = self.adapter.service.active(self.sid)['state']
        self.assertEqual(state['turns'][-1]['outcome'], 'interrupted')
        self.turn('recover')
        self.assertEqual(len(self.model.calls), 2)

    def test_failed_compaction_does_not_replace_checkpoint(self):
        marker = 'fh-before-declined-compaction'
        self.turn(marker)
        connector = self.adapter.service.connector(self.adapter.service.active(self.sid)['binding'])
        opts = self.adapter._worker('freehand').execution_options({})
        _, before, _ = connector.context(opts, read_only=True)
        self.assertIsNotNone(before)
        self.assertFalse(self.adapter.compact_session(self.sid).get('ok'))
        _, after, _ = connector.context(opts, read_only=True)
        self.assertEqual(before, after)
        self.turn('continue')
        messages = self.model.calls[-1]['messages']
        self.assertEqual(json.dumps(messages).count(marker), 1)
        self.assertNotIn('/compact', json.dumps([m for m in messages if m['role'] == 'user']))

    def test_modified_approval_is_not_consent(self):
        self.model.tool = True
        result = {'allow': True, 'updatedInput': {'command': 'echo other'}}
        with mock.patch.object(self.adapter, '_ask_claude_permission', return_value=result):
            self.turn('edit-decision')
        self.assertFalse((self.work/'exact-approved').exists())

    def test_approval_gates_actual_shell(self):
        for allow in (False, True):
            self.model.tool = True
            with mock.patch.object(self.adapter, '_ask_claude_permission', return_value={'allow':allow}) as ask:
                self.turn('tool')
                ask.assert_called_once()
                self.assertEqual(ask.call_args.args[1]['input'], {'command':'touch exact-approved'})
            self.assertEqual((self.work/'exact-approved').exists(), allow)
