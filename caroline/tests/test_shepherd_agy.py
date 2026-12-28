"""Antigravity as a Shepherd engine, against a scripted `agy acp` stand-in."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))
from shepherd.agy_codec import (
    MAX_HISTORY_BYTES, agy_public, encode_round, history_resource)
from shepherd.agy_runner import PROFILE_ENV
from shepherd.harness import ExecutionHarness
from shepherd.service import Service
from shepherd.store import InvalidState
from shepherd.unified_runners import UnifiedRunner

FAKE = ROOT / 'caroline/tests/shepherd/fake_agy.py'


def chunk(text, kind='agent_message_chunk'):
    return {'sessionUpdate': kind, 'content': {'type': 'text', 'text': text}}


class Codec(unittest.TestCase):
    UPDATES = [
        chunk('plan', 'agent_thought_chunk'), chunk('I will ', ), chunk('run it'),
        {'sessionUpdate': 'usage_update', 'used': 1, 'size': 2},
        {'sessionUpdate': 'tool_call', 'toolCallId': 'c1', 'name': 'run_command',
         'status': 'pending', 'rawInput': {'command': 'ls'}},
        {'sessionUpdate': 'tool_call_update', 'toolCallId': 'c1', 'status': 'completed',
         'rawOutput': 'a.txt'},
        chunk('done')]

    def test_updates_project_to_public_items_in_native_order(self):
        # Text before a tool step is commentary; only text after the last step answers.
        public = agy_public(self.UPDATES)
        self.assertEqual([item['type'] for item in public],
                         ['reasoning', 'reasoning', 'function_call', 'function_call_output', 'message'])
        self.assertEqual(public[1]['summary'][0]['text'], 'I will run it')
        self.assertEqual(public[4]['content'][0]['text'], 'done')
        self.assertEqual(json.loads(public[2]['arguments']), {'command': 'ls'})
        self.assertEqual(public[3], {'type': 'function_call_output', 'call_id': 'c1', 'output': 'a.txt'})

    def test_v2_receipts_keep_their_original_projection(self):
        public = agy_public(self.UPDATES, version=2)
        self.assertEqual([item['type'] for item in public],
                         ['reasoning', 'message', 'function_call', 'function_call_output', 'message'])
        self.assertEqual(public[1]['content'][0]['text'], 'I will run it')

    def test_text_and_thought_after_last_tool(self):
        public = agy_public([
            {'sessionUpdate': 'tool_call', 'toolCallId': 'c1', 'name': 'x', 'status': 'completed'},
            chunk('a'), chunk('t', 'agent_thought_chunk'), chunk('b')])
        self.assertEqual([item['type'] for item in public],
                         ['function_call', 'function_call_output', 'message', 'reasoning', 'message'])

    def test_unreviewed_update_is_never_projected(self):
        with self.assertRaises(InvalidState):
            agy_public([{'sessionUpdate': 'brand_new_kind'}])

    def test_other_engine_round_becomes_inert_history(self):
        rows = encode_round({'offset': 3, 'public': [
            {'type': 'message', 'role': 'user', 'content': [
                {'type': 'input_text', 'text': 'look'}, {'type': 'input_image', 'image_url': 'x'}]},
            {'type': 'reasoning', 'summary': []},
            {'type': 'function_call', 'call_id': 'k', 'name': 'Bash', 'arguments': '{"command":"ls"}'},
            {'type': 'function_call_output', 'call_id': 'k', 'output': 'x' * 30000},
            {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'ok'}]}]})
        self.assertEqual([row['role'] for row in rows], ['user', 'tool_call', 'tool_output', 'assistant'])
        self.assertEqual(rows[0]['omitted_images'], 1)
        self.assertLess(len(rows[2]['output']), 21000)
        self.assertTrue(all(row['seq'] == 3 for row in rows))
        block = history_resource(rows)
        self.assertEqual(block['type'], 'resource')
        self.assertEqual(json.loads(block['resource']['text'])['rounds'], rows)

    def test_history_resource_compacts_bulky_tools_within_byte_budget(self):
        rows = [{'role': 'user', 'text': 'first question', 'seq': 1}]
        for i in range(6):
            rows.append({'role': 'tool_call', 'call_id': f'c{i}', 'name': 'bash',
                         'input': 'a' * 8000, 'seq': 1})
            rows.append({'role': 'tool_output', 'call_id': f'c{i}',
                         'output': 'b' * 8000, 'seq': 1})
        rows.append({'role': 'assistant', 'text': 'first answer', 'seq': 1})
        block = history_resource(rows)
        raw = block['resource']['text']
        self.assertLessEqual(len(raw.encode('utf-8')), MAX_HISTORY_BYTES)
        parsed = json.loads(raw)
        self.assertTrue(parsed['truncated'])
        self.assertEqual(parsed['rounds'][0]['text'], 'first question')
        self.assertEqual(parsed['rounds'][-1]['text'], 'first answer')
        self.assertIn('shepherd retrieve', parsed['notice'])

    def test_history_resource_omits_tools_and_old_messages_under_heavy_load(self):
        # 120 bulky tool calls (~240KB+) cannot fit even after compacting previews:
        # drop tool rows while preserving all user/assistant messages.
        rows = [{'role': 'user', 'text': 'keep user 1', 'seq': 1}]
        for i in range(120):
            rows.append({'role': 'tool_call', 'call_id': f't{i}', 'name': 'read',
                         'input': 'x' * 2000, 'seq': 1})
            rows.append({'role': 'tool_output', 'call_id': f't{i}',
                         'output': 'y' * 2000, 'seq': 1})
        rows.append({'role': 'assistant', 'text': 'keep assistant 1', 'seq': 1})
        block = history_resource(rows)
        raw = block['resource']['text']
        self.assertLessEqual(len(raw.encode('utf-8')), MAX_HISTORY_BYTES)
        parsed = json.loads(raw)
        self.assertTrue(parsed['truncated'])
        self.assertEqual(parsed['omitted_tool_items'], 240)
        self.assertEqual([r['text'] for r in parsed['rounds']], ['keep user 1', 'keep assistant 1'])

        # Huge multi-byte UTF-8 messages: keep newest and stay strictly under max_bytes.
        big_msgs = [
            {'role': 'user', 'text': '旧消息' * 3000, 'seq': 1},
            {'role': 'assistant', 'text': '旧回复' * 3000, 'seq': 1},
            {'role': 'user', 'text': '最新中文提问' * 2000, 'seq': 2},
        ]
        small = history_resource(big_msgs, max_bytes=4096)
        raw_small = small['resource']['text']
        self.assertLessEqual(len(raw_small.encode('utf-8')), 4096)
        parsed_small = json.loads(raw_small)
        self.assertTrue(parsed_small['truncated'])
        self.assertEqual(parsed_small['omitted_items'], 2)
        self.assertEqual(len(parsed_small['rounds']), 1)
        self.assertTrue(parsed_small['rounds'][0]['text'].startswith('最新中文提问'))


class ToolView(unittest.TestCase):
    """Native agy tool calls → the tool cards every engine shares (display only)."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'agy_tool_view', ROOT / 'caroline/lib/engine_adapters/agy_tool_view.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.view = module.tool_view

    def test_file_and_command_tools_use_the_shared_names_and_keys(self):
        self.assertEqual(self.view('read_file', 'read', {'Path': '/a/note.txt', 'StartLine': 1}),
                         ('read', {'file_path': '/a/note.txt'}, True))
        self.assertEqual(self.view('write_file', 'edit', {'Path': '/a/o.txt', 'Content': 'x', 'Overwrite': True}),
                         ('write', {'file_path': '/a/o.txt', 'content': 'x'}, True))
        # The one-line summary is agy's own, never the command line with its paths.
        self.assertEqual(
            self.view('run_command', 'execute', {'CommandLine': '# why\n/bin/tool --root /x',
                                                 'WaitMsBeforeAsync': 10000, 'toolSummary': '读取历史'}),
            ('bash', {'command': '# why\n/bin/tool --root /x', 'description': '读取历史'}, True))
        self.assertEqual(self.view('grep_search', 'search', {'Query': 'foo', 'SearchPath': '/a'}),
                         ('grep', {'pattern': 'foo', 'path': '/a'}, True))

    def test_plan_steps_become_the_todo_card(self):
        tool, view, described = self.view('update_steps', 'other', {'steps': [
            {'status': 'done', 'title': '盘点'}, {'status': 'in_progress', 'title': '同步'}, 'bad']})
        self.assertEqual((tool, described), ('todowrite', True))
        self.assertEqual(view['todos'], [{'content': '盘点', 'status': 'completed'},
                                         {'content': '同步', 'status': 'in_progress'}])

    def test_unshaped_tools_keep_arguments_and_gain_a_summary(self):
        tool, view, described = self.view('schedule', 'other', {
            'DurationSeconds': 240, 'Prompt': '检查部署', 'TimerCondition': 'a/task-78'})
        self.assertEqual((tool, described, view['description'], view['DurationSeconds']),
                         ('schedule', True, '检查部署', 240))
        self.assertEqual(self.view('manage_task', 'other', {'Action': 'status', 'TaskId': 'a/task-78'})[1]['description'],
                         'status task-78')
        # Nothing recognisable: the caller falls back to agy's own title.
        self.assertEqual(self.view('mystery', 'other', {}), ('mystery', {}, False))
        self.assertEqual(self.view('read_file', 'read', None), ('read', {}, False))


class Execution(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        bin_dir = self.root / 'bin'; bin_dir.mkdir()
        launcher = bin_dir / 'agy'
        launcher.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, FAKE))
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
        self.profile = self.root / 'profile'
        self.work = self.root / 'work'; self.work.mkdir()
        self.env = {**os.environ, 'PATH': str(bin_dir) + os.pathsep + os.environ.get('PATH', ''),
                    PROFILE_ENV: str(self.profile), 'SECRET_TOKEN': 'must-not-reach-agy'}
        patcher = mock.patch.dict(os.environ, {'PATH': self.env['PATH']})
        patcher.start(); self.addCleanup(patcher.stop)
        self.service = Service(self.root / 'state', storage='unified')
        self.service.create('conversation', 'antigravity', self.work)
        self.addCleanup(self._drop_resident)

    def _drop_resident(self):
        from shepherd.resident_process import drop
        state = self.service.coordinator.state('conversation') or {}
        for bid in list((state.get('bindings') or {}).keys()):
            drop(bid)

    def log(self, event=None):
        path = self.profile / 'fake-log.jsonl'
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [row for row in rows if event is None or row['event'] == event]

    def turn(self, prompt, *, options=None, permission=None, on_event=None, system='SYSTEM RULES',
             before=None):
        active = self.service.active('conversation'); lease = active['lease']
        connector = self.service.connector(active['binding'])
        events = []
        def observe(event):
            events.append(event)
            if on_event: on_event(event, runner)
        runner = UnifiedRunner(connector, on_event=observe, on_permission=permission,
                               options={'model': 'default', '_context_window': 1000000, **(options or {})},
                               system_text=system, env=self.env, timeout=20)
        if before: before(runner)
        result = ExecutionHarness(self.service.coordinator, connector, runner).run(
            'conversation', lease_id=lease['lease_id'], generation=lease['generation'],
            prompt=prompt, input_public=[{'type': 'message', 'role': 'user', 'content': [
                {'type': 'input_text', 'text': prompt}]}])
        return result, events

    def public(self):
        from shepherd.projector import ReadProjector
        from shepherd.source_resolver import SourceResolver
        state = self.service.coordinator.state('conversation')
        resolver = SourceResolver([self.service.connector(b) for b in state['bindings'].values()])
        return ReadProjector(self.service.store, resolver).project('conversation', 1)

    def test_turns_continue_one_native_session(self):
        result, events = self.turn('first')
        self.assertEqual(result['terminal_state'], 'completed')
        first = self.log('prompt')[0]
        self.assertEqual(first['system'].split('\n')[0], 'SYSTEM RULES')
        self.assertIn('不要把命令转入后台', first['system'])  # One-turn process: no background work.
        self.assertEqual(first['config']['mode'], 'default')  # Never inherits an auto-approve mode.
        self.assertEqual(first['history'], [])
        kinds = [event['type'] for event in events]
        self.assertIn('agy_model', kinds); self.assertIn('agy_usage', kinds)
        result, _ = self.turn('second', options={'model': 'default', 'effort': 'low'})
        self.assertEqual(result['terminal_state'], 'completed')
        second = self.log('prompt')[1]
        self.assertEqual((second['session'], second['prior'], second['history']),
                         (first['session'], 1, []))
        self.assertEqual(second['config']['thought_level'], 'low')
        # Consecutive turns reuse the resident agy process without re-initializing or resuming.
        self.assertEqual(len(self.log('initialize')), 1)
        self.assertEqual([row['event'] for row in self.log() if row['event'].startswith('session/')],
                         ['session/new'])
        # Only changed config options are sent; unchanged mode/model are skipped.
        self.assertEqual([(row['configId'], row['value']) for row in self.log('set_config')],
                         [('mode', 'default'), ('thought_level', 'low')])
        # Dropping the resident (e.g. restart/eviction) falls back to cold session/resume without replay.
        self._drop_resident()
        result, _ = self.turn('third', options={'model': 'default', 'effort': 'low'})
        self.assertEqual(result['terminal_state'], 'completed')
        self.assertEqual(len(self.log('initialize')), 2)
        self.assertEqual([row['event'] for row in self.log() if row['event'].startswith('session/')],
                         ['session/new', 'session/resume'])  # No replay when agy can resume.
        rounds = self.public()
        self.assertEqual(len(rounds), 3)
        texts = [item['content'][0]['text'] for item in rounds[1]['public'] if item['type'] == 'message']
        self.assertEqual(texts, ['second', 'answer to: second'])  # Load-time replay is not this turn.
        archive = (self.root / 'state').rglob('*')
        self.assertFalse(any('must-not-be-archived' in path.read_text(errors='ignore')
                             for path in archive if path.is_file()))

    def test_system_change_rotates_resident_and_unchanged_turn_skips_config_rpcs(self):
        from shepherd.resident_process import roster
        self.turn('first')
        bid = self.service.active('conversation')['binding']['binding_id']
        pid1 = next(pid for item, pid, _, _ in roster() if item == bid)
        before_cfg = len(self.log('set_config'))
        self.turn('second')
        pid2 = next(pid for item, pid, _, _ in roster() if item == bid)
        self.assertEqual(pid1, pid2)
        self.assertEqual(len(self.log('initialize')), 1)
        self.assertEqual(len(self.log('set_config')), before_cfg)  # No redundant config RPCs.
        # Changing the system prompt must rotate to a fresh process and resume with new rules.
        self.turn('third', system='UPDATED RULES')
        pid3 = next(pid for item, pid, _, _ in roster() if item == bid)
        self.assertNotEqual(pid2, pid3)
        self.assertEqual(len(self.log('initialize')), 2)
        self.assertEqual(self.log('prompt')[-1]['system'].split('\n')[0], 'UPDATED RULES')

    def test_cleared_context_never_reuses_the_warm_host_or_native_session(self):
        self.turn('first')
        self.turn('second')
        # Ledger only: the resident host is deliberately left running.
        self.service.coordinator.clear_context('conversation')
        self.turn('third')
        old, new = self.log('prompt')[0], self.log('prompt')[-1]
        self.assertNotEqual(new['session'], old['session'])
        self.assertEqual((new['prior'], new['history']), (0, []))
        self.turn('fourth')
        self.assertEqual((self.log('prompt')[-1]['session'], self.log('prompt')[-1]['prior']),
                         (new['session'], 1))

    def test_older_agy_without_resume_loads_the_session(self):
        self.profile.mkdir(mode=0o700); (self.profile / 'legacy').write_text('')
        self.turn('first')
        self._drop_resident()
        self.turn('second')
        self.assertEqual([row['event'] for row in self.log() if row['event'].startswith('session/')],
                         ['session/new', 'session/load'])
        self.assertEqual(self.log('prompt')[1]['prior'], 1)

    def test_selected_mode_reaches_agy_and_unknown_falls_back(self):
        self.turn('tool one', options={'mode': 'auto'})  # Nothing answers; auto must not ask.
        self.turn('two', options={'mode': 'bogus'})
        self.turn('three', options={'mode': 'accept-edits'})
        self.assertEqual([row['config']['mode'] for row in self.log('prompt')],
                         ['auto', 'default', 'accept-edits'])
        self.assertEqual(self.log('permission'), [])

    def compact(self):
        active = self.service.active('conversation'); lease = active['lease']
        connector = self.service.connector(active['binding'])
        runner = UnifiedRunner(connector, options={'model': 'default', '_context_window': 1000000},
                               system_text='SYSTEM RULES', env=self.env, timeout=20)
        return ExecutionHarness(self.service.coordinator, connector, runner).run(
            'conversation', lease_id=lease['lease_id'], generation=lease['generation'],
            prompt='/compact', input_public=[{'type': 'message', 'role': 'user',
                'content': [{'type': 'input_text', 'text': '/compact'}]}])

    def test_manual_compact_uses_the_native_command_and_keeps_the_session(self):
        self.turn('first')
        self.assertEqual(self.compact()['terminal_state'], 'completed')
        result, _ = self.turn('after')
        self.assertEqual(result['terminal_state'], 'completed')
        prompts = self.log('prompt')
        self.assertEqual([row['text'] for row in prompts], ['first', '/compact', 'after'])
        self.assertEqual(len({row['session'] for row in prompts}), 1)
        self.assertEqual(prompts[2]['history'], [])
        text = json.dumps(self.public(), ensure_ascii=False)
        self.assertNotIn('native summary must stay private', text)
        self.assertIn('answer to: after', text)

    def side(self, session, history=()):
        from engine_adapters.recap import _RecapRun
        from shepherd.agy_runner import run_sidecar
        return run_sidecar(binary=str(self.root / 'bin/agy'), profile=str(self.profile),
                           cwd=str(self.work), env=self.env, system='SIDE RULES', session=session,
                           history=list(history), prompt='side question', timeout=20,
                           run=_RecapRun('conversation', 1))

    def test_side_question_forks_read_only_and_removes_its_session(self):
        self.turn('first')
        main = self.log('prompt')[0]['session']
        self.assertEqual(self.side(main), 'answer to: side question')
        asked = self.log('prompt')[1]
        self.assertNotEqual(asked['session'], main)
        self.assertEqual((asked['prior'], asked['config']['mode'], asked['system']),
                         (1, 'plan', 'SIDE RULES'))
        self.assertFalse((self.profile / 'antigravity-cli/conversations' / (asked['session'] + '.db')).exists())
        self.assertIsNone(self.side('sess-missing'))  # Caller rebuilds from verified history.
        rows = [{'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'q'}]}]
        self.assertEqual(self.side('', rows), 'answer to: side question')
        self.assertEqual(len(self.log('prompt')[-1]['history']), 1)
        result, _ = self.turn('second')  # The Binding's own session was never touched.
        self.assertEqual((self.log('prompt')[-1]['session'], self.log('prompt')[-1]['prior']), (main, 1))

    def test_physical_delete_removes_the_native_sessions_it_created(self):
        from shepherd.agy_runner import forget_binding
        self.turn('first')
        session = self.log('prompt')[0]['session']
        binding = self.service.active('conversation')['binding']['binding_id']
        store = self.root / 'antigravity-cli'
        for name in ('conversations/%s.db', 'conversations/%s.db-wal', 'annotations/%s.pbtxt',
                     'brain/%s/plan.md', 'conversations/keep-%s.db'):
            target = self.profile / 'antigravity-cli' / (name % session)
            target.parent.mkdir(parents=True, exist_ok=True); target.write_text('x')
        index = self.root / 'state/native/antigravity' / (binding + '.json')
        self.assertEqual(json.loads(index.read_text())['sessions'], [session])
        forget_binding(self.root / 'state', binding)
        left = sorted(str(path.relative_to(self.profile / 'antigravity-cli'))
                      for path in (self.profile / 'antigravity-cli').rglob('*') if path.is_file())
        self.assertEqual(left, ['conversations/keep-%s.db' % session])
        self.assertFalse(index.exists())

    def test_child_environment_is_allowlisted(self):
        from shepherd.agy_runner import _child_env
        self.env.update({
            'CAROLINE_SESSION_ID': 'adp_test_agy',
            'CAROLINE_ENGINE': 'antigravity',
            'CAROLINE_PUBLIC_ENGINE': 'shepherd',
            'CAROLINE_UI_PORT': '7865',
            'CAROLINE_REPO_ROOT': str(self.work),
            'CAROLINE_TEMPORARY_ASSISTANT': '1',
            'CAROLINE_APP_CONTROL_SESSION_CAPABILITY': 'cap-for-turn-only',
            'OPENAI_API_KEY': 'must-not-reach-agy',
        })
        captured = {}
        import shepherd.resident_process as module
        original = module.ResidentProcess
        def spy(command, **kwargs):
            captured.update(kwargs['env'])
            return original(command, **kwargs)
        with mock.patch.object(module, 'ResidentProcess', spy):
            self.turn('env')
        self.assertNotIn('SECRET_TOKEN', captured)
        self.assertNotIn('OPENAI_API_KEY', captured)
        self.assertNotIn(PROFILE_ENV, captured)
        self.assertIn('HOME', captured)
        self.assertEqual(captured.get('CAROLINE_SESSION_ID'), 'adp_test_agy')
        self.assertEqual(captured.get('CAROLINE_ENGINE'), 'antigravity')
        self.assertEqual(captured.get('CAROLINE_PUBLIC_ENGINE'), 'shepherd')
        self.assertEqual(captured.get('CAROLINE_UI_PORT'), '7865')
        self.assertEqual(captured.get('CAROLINE_REPO_ROOT'), str(self.work))
        self.assertEqual(captured.get('CAROLINE_TEMPORARY_ASSISTANT'), '1')
        # Read-only sidecar calls keep the narrower OS-only allowlist.
        sidecar_env = _child_env(self.env)
        self.assertNotIn('CAROLINE_SESSION_ID', sidecar_env)
        self.assertNotIn('CAROLINE_APP_CONTROL_SESSION_CAPABILITY', sidecar_env)
        self.assertNotIn('SECRET_TOKEN', sidecar_env)

    def test_permission_allow_and_deny(self):
        for allow in (True, False):
            with self.subTest(allow=allow):
                asked = []
                def permission(request):
                    asked.append(request)
                    return {'allow': allow}
                result, events = self.turn('tool please', permission=permission)
                self.assertEqual(result['terminal_state'], 'completed')
                self.assertEqual(asked[0]['title'], 'echo hi')
                self.assertEqual(asked[0]['input']['command'], 'echo hi')
                outcome = self.log('permission')[-1]['outcome']
                self.assertEqual(outcome, {'outcome': 'selected', 'optionId': 'yes' if allow else 'no'})
                items = self.public()[-1]['public']
                output = next(item for item in items if item['type'] == 'function_call_output')
                self.assertEqual(output['output'], 'hi\n' if allow else '[工具执行失败] denied by user')

    def test_cancel_is_confirmed_and_session_continues(self):
        def on_event(event, runner):
            if event['type'] == 'agy_update' and event['update'].get('sessionUpdate') == 'agent_message_chunk':
                threading.Thread(target=runner.cancel).start()
        result, _ = self.turn('wait here', on_event=on_event)
        self.assertEqual(result['terminal_state'], 'interrupted_confirmed')
        self.assertEqual(len(self.log('cancel')), 1)
        result, _ = self.turn('after cancel')
        self.assertEqual(result['terminal_state'], 'completed')
        last = self.log('prompt')[-1]
        # An interrupted first turn saved no Working Context: the next turn starts
        # a clean native session and carries the interrupted round as history.
        self.assertEqual(last['prior'], 0)
        self.assertEqual([row['text'] for row in json.loads(last['history'][0])['rounds']],
                         ['wait here', 'started'])

    def test_interrupted_round_is_not_resent_to_the_session_that_holds_it(self):
        self.turn('first')
        def on_event(event, runner):
            if event['type'] == 'agy_update' and event['update'].get('sessionUpdate') == 'agent_message_chunk':
                threading.Thread(target=runner.cancel).start()
        self.turn('wait here', on_event=on_event)
        self.turn('third')
        last = self.log('prompt')[-1]
        self.assertEqual((last['prior'], last['history']), (2, []))

    def test_turn_ending_with_a_backgrounded_command_fails_visibly_and_keeps_content(self):
        from shepherd.resident_process import roster
        bid = self.service.active('conversation')['binding']['binding_id']
        result, events = self.turn('background job')
        # Not sealed as completed (which the source check rejects, isolating the turn).
        self.assertEqual(result['terminal_state'], 'failed_recoverable')
        self.assertFalse(any(item == bid for item, *_ in roster()))  # Resident dropped to kill background jobs.
        errors = [event['message'] for event in events if event.get('type') == 'agy_error']
        self.assertEqual(len(errors), 1)
        self.assertIn('后台命令不会继续运行', errors[0])
        again, _ = self.turn('after')
        self.assertEqual(again['terminal_state'], 'completed')

    def test_native_rejection_is_recoverable_failure(self):
        from shepherd.resident_process import roster
        bid = self.service.active('conversation')['binding']['binding_id']
        result, events = self.turn('reject this')
        self.assertEqual(result['terminal_state'], 'failed_recoverable')
        self.assertFalse(any(item == bid for item, *_ in roster()))
        self.assertTrue(any(event['type'] == 'agy_error' and not event['auth'] for event in events))
        result, _ = self.turn('next')
        self.assertEqual(result['terminal_state'], 'completed')

    def test_login_required_before_dispatch_sends_nothing(self):
        self.profile.mkdir(mode=0o700)
        (self.profile / 'logged-out').write_text('')
        with self.assertRaises(Exception) as caught:
            self.turn('hello')
        self.assertIn('登录', str(caught.exception))
        self.assertEqual(self.log('prompt'), [])

    def test_lost_native_session_rebuilds_from_archive(self):
        self.turn('first'); self.turn('second')
        self._drop_resident()
        for path in self.profile.glob('session-*.json'):
            path.unlink()
        result, _ = self.turn('third')
        self.assertEqual(result['terminal_state'], 'completed')
        last = self.log('prompt')[-1]
        self.assertEqual(last['prior'], 0)
        texts = [row['text'] for row in json.loads(last['history'][0])['rounds']]
        self.assertEqual(texts, ['first', 'answer to: first', 'second', 'answer to: second'])

    def test_unknown_window_sends_bounded_summary_not_full_history(self):
        self.turn('first')
        self._drop_resident()
        for path in self.profile.glob('session-*.json'):
            path.unlink()
        result, _ = self.turn('second', options={'_context_window': 0})
        self.assertEqual(result['terminal_state'], 'completed')
        entry = self.log('prompt')[-1]
        self.assertEqual(entry['block_types'], ['text', 'resource'])
        self.assertLessEqual(len(entry['history'][0].encode('utf-8')), MAX_HISTORY_BYTES)
        rows = json.loads(entry['history'][0])['rounds']
        self.assertEqual(len(rows), 1)
        self.assertIn('answer to: first', rows[0]['text'])

    def test_switch_in_carries_other_engine_history(self):
        self.turn('first')
        state = self.service.coordinator.state('conversation')
        binding = next(iter(state['bindings'].values()))
        connector = self.service.connector(binding)
        rows = connector.encode({'offset': 1, 'public': [
            {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'q'}]},
            {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'a'}]}]})
        self.assertEqual([row['role'] for row in rows], ['user', 'assistant'])


def _wait_peer_index_idle(timeout=10):
    """回合结算后 peer_context 在模块级后台线程里补建检索索引，适配器关停不等它。
    临时目录要等它写完再删，否则并行负载下 rmtree 会撞上正在写入的 retrieval 目录。"""
    import time
    import peer_context
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with peer_context._INDEX_LOCK:
            if not peer_context._INDEX_RUNNING:
                return
        time.sleep(.05)


class Product(unittest.TestCase):
    """Production facade: runner selection, event boundary, approval bridge."""

    def setUp(self):
        from engine_adapters.shepherd import ShepherdAdapter
        from test_engine_adapters_gui import Recorder
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        bin_dir = self.root / 'bin'; bin_dir.mkdir()
        launcher = bin_dir / 'agy'
        launcher.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, FAKE))
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
        path = str(bin_dir) + os.pathsep + os.environ.get('PATH', '')
        patcher = mock.patch.dict(os.environ, {'PATH': path})
        patcher.start(); self.addCleanup(patcher.stop)
        work = self.root / 'work'; (work / 'prompts').mkdir(parents=True)
        (work / 'prompts/style.md').write_text('')
        self.bus = Recorder()
        self.adapter = ShepherdAdapter(str(self.root / 'data'), str(work), self.bus)
        self.adapter._recovery.stop()
        self.addCleanup(_wait_peer_index_idle)   # 清理按后进先出：在关停之后、删目录之前执行
        self.addCleanup(self.adapter.shutdown)
        self.sid = self.adapter.create_session(opts={'active_engine': 'antigravity'})['id']
        self.profile = self.root / 'data/adapter/antigravity/agy'
        self.seq = 0
        self.addCleanup(self._drop_resident)

    def _drop_resident(self):
        from shepherd.resident_process import drop
        state = self.adapter.service.coordinator.state(self.sid) or {}
        for bid in list((state.get('bindings') or {}).keys()):
            drop(bid)

    def turn(self, prompt, opts=None):
        self.seq += 1
        ctx = {'sid': self.sid, 'msg_id': 'msg_%d' % self.seq, 'seq': self.seq, 'parts': {},
               'order': [], 'last_tool': None, 't0': 1, 'text': prompt, '_user_text': prompt,
               'opts': dict(opts or {}), 'saved': []}
        self.adapter._live[self.sid] = ctx
        self.adapter._turn_seq[self.sid] = self.seq
        try:
            return self.adapter._turn_dispatch(ctx, None, dict(os.environ), None), ctx
        finally:
            self.adapter._live.pop(self.sid, None)

    def log(self, event):
        rows = [json.loads(line) for line in (self.profile / 'fake-log.jsonl').read_text().splitlines()]
        return [row for row in rows if row['event'] == event]

    def test_turn_projects_parts_and_learns_the_catalog(self):
        worker = self.adapter._worker('antigravity')
        self.assertEqual([row['id'] for row in worker.options_catalog()['models']], ['default'])
        error, ctx = self.turn('hello')
        self.assertIsNone(error)
        parts = [ctx['parts'][key] for key in ctx['order']]
        self.assertEqual([(part['type'], part['text']) for part in parts],
                         [('reasoning', 'thinking hard'), ('text', 'answer to: hello')])
        self.assertEqual(ctx['actual_model'], 'gemini-4-neon')
        self.assertEqual(ctx['_token_usage']['total'], 125)
        self.assertGreater(ctx['ms'], 0)
        stats = self.bus.of('session.stats')
        self.assertEqual(len(stats), 1)
        self.assertEqual((stats[0]['sessionID'], stats[0]['tokens'], stats[0]['ms']),
                         (self.sid, 125, ctx['ms']))
        self.assertIn('shared conversation', self.log('prompt')[0]['system'])
        models = worker.options_catalog()['models']
        self.assertEqual([row['id'] for row in models],
                         ['gemini-4-neon', 'claude-opus-5-5', 'orchestrator'])
        self.assertEqual(models[0]['contextWindow'], 1048576)  # From agy's own usage report.
        error, _ = self.turn('again', {'model': 'claude-opus-5-5', 'effort': 'low'})
        self.assertIsNone(error)
        first, second = self.log('prompt')
        self.assertEqual(second['session'], first['session'])  # Model change keeps the session.
        self.assertEqual(second['config'], {'model': 'claude-opus-5-5', 'thought_level': 'low',
                                            'mode': 'default'})

    def settings(self):
        return self.adapter.saved_engine_options(self.sid, 'antigravity')

    def notices(self):
        """Distinct notices; one notice is republished as the environment changes."""
        return {row['issueID']: row['label'] for row in self.bus.of('session.environment')
                if row.get('stage') == 'model_options'}

    def test_unsupported_effort_is_lowered_and_never_blocks_the_session(self):
        choice = {'model': 'claude-opus-5-5', 'effort': 'xhigh'}
        self.adapter.update_session_options(self.sid, choice, engine='antigravity')
        error, _ = self.turn('hello', choice)
        self.assertIsNone(error)
        sent = self.log('prompt')[0]['config']
        self.assertEqual((sent['model'], sent['thought_level']), ('claude-opus-5-5', 'high'))
        self.assertEqual(self.settings()['effort'], 'high')
        self.assertEqual(self.settings()['model'], 'claude-opus-5-5')
        expected = ['claude-opus-5-5 不支持推理强度 xhigh，本轮改用 high']
        self.assertEqual(list(self.notices().values()), expected)
        error, _ = self.turn('again', self.settings())
        self.assertIsNone(error)
        self.assertEqual(list(self.notices().values()), expected)  # Once, not every turn.

    def test_model_without_levels_still_runs(self):
        choice = {'model': 'orchestrator', 'effort': 'high'}
        self.adapter.update_session_options(self.sid, choice, engine='antigravity')
        error, _ = self.turn('hello', choice)
        self.assertIsNone(error)
        self.assertEqual(self.log('prompt')[0]['config']['model'], 'orchestrator')
        self.assertNotIn('thought_level', [row['configId'] for row in self.log('set_config')])
        self.assertEqual(self.settings().get('effort'), '')

    def test_newer_choice_is_not_overwritten_and_child_runs_do_not_fail(self):
        choice = {'model': 'claude-opus-5-5', 'effort': 'xhigh'}
        self.adapter.update_session_options(self.sid, {**choice, 'effort': 'low'}, engine='antigravity')
        error, _ = self.turn('hello', choice)
        self.assertIsNone(error)
        self.assertEqual(self.settings()['effort'], 'low')
        self.adapter.update_session_options(self.sid, choice, engine='antigravity')
        with mock.patch.object(self.adapter, 'agent_run_child', return_value=True):
            error, _ = self.turn('child', choice)
        self.assertIsNone(error)
        self.assertEqual(self.settings()['effort'], 'xhigh')

    def test_unavailable_model_is_named_and_never_replaced(self):
        from shepherd.store import Conflict
        with self.assertRaisesRegex(Conflict, 'retired-model'):
            error, _ = self.turn('hello', {'model': 'retired-model'})
            raise Conflict(error or 'sent')
        self.assertFalse(any(row['event'] == 'prompt' for row in map(json.loads,
            (self.profile / 'fake-log.jsonl').read_text().splitlines())))

    def test_catalog_keeps_levels_per_model(self):
        import time
        worker = self.adapter._worker('antigravity')
        # A cache written before per-model levels must not leak its shared list.
        worker._agy_catalog = {'models': [{'id': 'claude-opus-5-5', 'label': 'x'}],
                               'efforts': [{'id': 'xhigh', 'label': 'Extra'}]}
        self.profile.mkdir(mode=0o700, parents=True)  # agy profiles must be private.
        (self.profile / 'antigravity-cli').mkdir(mode=0o700)
        self.assertEqual(worker.options_catalog()['models'][0]['efforts'], [])
        expected = {'gemini-4-neon': ['low', 'medium', 'high', 'xhigh'],
                    'claude-opus-5-5': ['low', 'medium', 'high'], 'orchestrator': []}
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if set(worker._agy_catalog.get('modelEfforts') or {}) == set(expected):
                break
            time.sleep(.05)
        self.assertEqual({row['id']: [item['id'] for item in row['efforts']]
                          for row in worker.options_catalog()['models']}, expected)
        self.assertNotIn('efforts', worker._agy_catalog)
        self.assertFalse((self.profile / 'fake-log.jsonl').read_text().count('"prompt"'))

    def test_tool_card_and_approval_bridge(self):
        import time
        def approve():
            for _ in range(200):
                asks = self.adapter._pending_ask(self.sid)
                if asks:
                    return self.adapter.respond_permission(asks[0]['id'], True)
                time.sleep(.05)
        thread = threading.Thread(target=approve); thread.start()
        error, ctx = self.turn('tool please')
        thread.join()
        self.assertIsNone(error)
        asked = self.bus.of('permission.asked')
        self.assertEqual((asked[0]['tool'], asked[0]['reason']), ('Antigravity', 'echo hi'))
        tool = next(part for part in ctx['parts'].values() if part['type'] == 'tool')
        self.assertEqual((tool['tool'], tool['state']['status'], tool['state']['input'],
                          tool['state']['output']),
                         ('bash', 'done', {'command': 'echo hi'}, 'hi\n'))
        self.assertNotIn('title', tool['state'])  # The command already says it.
        kinds = [ctx['parts'][key]['type'] for key in ctx['order']]
        self.assertEqual(kinds, ['reasoning', 'tool', 'approval', 'text'])
        approval = next(part for part in ctx['parts'].values() if part['type'] == 'approval')
        self.assertEqual((approval['tool'], approval['reason'], approval['resolution']),
                         ('Antigravity', 'echo hi', 'approved'))

    def test_native_failure_surfaces_as_engine_error(self):
        error, ctx = self.turn('reject this')
        self.assertIn('Antigravity', error)
        self.assertEqual(ctx['engine_failure']['code'], 'ENGINE')
        error, ctx = self.turn('auth please')
        self.assertEqual(ctx['engine_failure']['code'], 'AUTH')

    def test_modes_are_offered_and_applied(self):
        worker = self.adapter._worker('antigravity')
        self.assertEqual([row['id'] for row in worker.options_catalog()['modes']],
                         ['default', 'accept-edits', 'plan', 'auto'])
        self.assertEqual(worker.normalize_options({'mode': 'plan'}).get('mode'), 'plan')
        self.assertNotIn('mode', worker.normalize_options({'mode': 'bypassPermissions'}))
        error, _ = self.turn('hello', {'mode': 'plan'})
        self.assertIsNone(error)
        first = self.log('prompt')[0]
        self.assertEqual((first['config']['mode'], first['skip_permissions']), ('plan', False))

    def test_auto_mode_passes_skip_permissions_and_isolates_resident_host(self):
        with mock.patch.dict(os.environ, {'SHEPHERD_RESIDENT_PROCESS': '1'}):
            error, _ = self.turn('first auto', {'mode': 'auto'})
            self.assertIsNone(error)
            error, _ = self.turn('second auto', {'mode': 'auto'})
            self.assertIsNone(error)
            error, _ = self.turn('back to default', {'mode': 'default'})
            self.assertIsNone(error)
            error, _ = self.turn('auto again', {'mode': 'auto'})
            self.assertIsNone(error)
            result = self.adapter.compact_session(self.sid)
            self.assertEqual((result.get('ok'), result.get('result')), (True, 'success'), result)
        rows = self.log('prompt')
        self.assertEqual([r['skip_permissions'] for r in rows], [True, True, False, True, False])
        self.assertEqual(rows[0]['pid'], rows[1]['pid'])
        self.assertNotEqual(rows[1]['pid'], rows[2]['pid'])
        self.assertNotEqual(rows[2]['pid'], rows[3]['pid'])

    def test_compact_runs_as_a_serialized_turn(self):
        self.assertTrue(self.adapter.compact_available(self.sid))
        error, _ = self.turn('hello')
        self.assertIsNone(error)
        result = self.adapter.compact_session(self.sid)
        self.assertEqual((result.get('ok'), result.get('result')), (True, 'success'), result)
        main, compact = self.log('prompt')
        self.assertEqual((compact['text'], compact['session']), ('/compact', main['session']))

    def test_recap_asks_a_disposable_fork(self):
        from engine_adapters.recap import _RecapRun
        error, _ = self.turn('hello')
        self.assertIsNone(error)
        before = self.adapter.service.active(self.sid)
        snap = self.adapter._recap_snapshot(self.sid, {'seq': 1, 'opts': {}})
        snap['_prompt'] = 'recap now'
        answer = self.adapter.recap_generate(self.sid, _RecapRun(self.sid, 1), snap)
        self.assertEqual(answer, 'answer to: recap now')
        main, side = self.log('prompt')
        self.assertNotEqual(side['session'], main['session'])
        self.assertEqual((side['prior'], side['config']['mode'], side['history']), (1, 'plan', []))
        self.assertEqual(self.adapter.service.active(self.sid), before)


if __name__ == '__main__':
    unittest.main()
