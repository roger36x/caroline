"""A planned restart wakes exactly the conversations it interrupted, once."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import restart_resume as resume
from peer_message import TAIL, split_peer_message
from peer_slots import PeerSlots
import test_peer_slots

OLD, NEW = {'boot_id': 'old-boot-1'}, {'boot_id': 'new-boot-2'}
OP = 'a' * 32


class Base(test_peer_slots.Slots):
    def setUp(self):
        super().setUp()
        self.ad._live = {}
        self.ad.index = {sid: {'title': 'title ' + sid} for sid in self.ids}
        self.ad._msg_path = lambda sid: str(self.root / (sid + '.jsonl'))
        self.ad.agent_run_child = lambda sid: (self.ad.index.get(sid) or {}).get('agent_parent')

    def live(self, sid, seq=100, **extra):
        self.ad._live[sid] = {'sid': sid, 'seq': seq, 'text': 'finish the report',
                              '_user_text': 'finish the report', 'parts': {}, 'order': [], **extra}
        return self.ad._live[sid]

    def store(self, sid, *rows):
        with open(self.ad._msg_path(sid), 'a', encoding='utf-8') as stream:
            for role, seq, extra in rows:
                text = extra.pop('text', 'x')
                stream.write(json.dumps({'info': {'role': role, 'seq': seq, **extra},
                                         'parts': [{'type': 'text', 'text': text}]}) + '\n')

    def arm(self, initiator='', note=''):
        return resume.arm(self.root, [self.ad], OP, OLD['boot_id'], initiator, note)

    def capture(self, operation=OP):
        resume.capture(self.root, [self.ad], operation)

    def reboot(self):
        """Everything in memory is gone; only the files survive."""
        self.ad._live = {}
        self.box = self.new_box()
        count = resume.deliver(self.root, self.box, NEW)
        self.box.recover()
        return count

    def notice(self, sid):
        items = self.box.snapshot(sid)['items']
        return items[0] if items else None


# Only this file's behaviour; the inherited mailbox cases run in their own module.
for _name in [name for name in dir(test_peer_slots.Slots) if name.startswith('test_')]:
    setattr(Base, _name, None)


class Resume(Base):
    def test_interrupted_turns_are_woken_once(self):
        ctx = self.live('adp_1')
        ctx['parts'] = {'p': {'type': 'tool', 'tool': 'Bash', 'state': {'status': 'running', 'input': {
            'command': 'git push --token SECRET', 'description': 'publish the branch'}}}}
        ctx['order'] = ['p']
        self.live('adp_2')
        self.arm('adp_1', 'check the version')
        self.capture()
        self.assertEqual(self.reboot(), 2)
        self.store('adp_1', ('user', 100, {}), ('assistant', 100, {'interrupted': True}))
        self.box.drain('adp_1')
        sid, text = self.ad.prompt_async.call_args.args[:2]
        self.assertEqual(sid, 'adp_1')
        for part in ('old-boot', 'new-boot', '不要再次重启', 'check the version', 'title adp_2 (adp_2)',
                     'finish the report', 'publish the branch', '重做前必须先问用户', '不新增任何授权'):
            self.assertIn(part, text)
        self.assertNotIn('SECRET', text)
        self.assertEqual(split_peer_message(text, 'h'), (text, 'h'))
        self.box.drain('adp_2')
        other = self.ad.prompt_async.call_args.args[1]
        self.assertNotIn('check the version', other)  # A private reminder, not an instruction to others.
        self.box.drain('adp_1'); self.box.drain('adp_2')
        self.assertEqual(self.ad.prompt_async.call_count, 2)
        self.assertEqual(self.reboot(), 0)

    def test_who_is_not_woken(self):
        self.live('adp_1', aborted='interrupt', interrupt_source='page')
        self.live('adp_2', text='/compact')
        self.live('adp_3', peer_request_id='pm_x')
        self.live('adp_4', aside_turn=True)
        self.live('adp_5')
        self.live('adp_6')
        self.ad.index['adp_6']['agent_parent'] = {'parent': 'adp_5'}
        self.arm()
        self.capture()
        self.assertEqual(self.reboot(), 1)
        self.box.drain('adp_5')
        self.assertIn('1 个一次性子运行', self.ad.prompt_async.call_args.args[1])

    def test_a_stop_nobody_asked_for_waits_for_the_user(self):
        for sid, source in (('adp_1', 'page'), ('adp_2', None), ('adp_3', 'close_session')):
            self.live(sid, aborted='interrupt', interrupt_source=source)
        self.arm(); self.capture()
        self.assertEqual(self.reboot(), 1)
        self.assertEqual(self.notice('adp_2')['state'], 'confirm')

    def test_final_list_replaces_the_one_taken_at_submission(self):
        self.live('adp_1'); self.live('adp_2')
        self.arm()
        self.ad._live.pop('adp_1')  # Finished on its own while the host took over.
        self.live('adp_3')
        self.capture()
        self.assertEqual(self.reboot(), 2)
        self.assertIsNone(self.notice('adp_1'))

    def test_accepted_record_survives_a_forced_kill(self):
        self.live('adp_1'); self.live('adp_2')
        self.arm()
        resume.accepted(self.root, OP)
        self.assertEqual(self.reboot(), 2)
        self.store('adp_1', ('user', 100, {}), ('assistant', 100, {}))  # Completed before the kill.
        self.box.drain('adp_1')
        self.ad.prompt_async.assert_not_called()
        self.assertIsNone(self.notice('adp_1'))
        self.store('adp_2', ('user', 100, {}))  # Killed before its terminal was stored.
        self.box.drain('adp_2')
        self.ad.prompt_async.assert_called_once()

    def test_refused_crashed_or_ordinary_exit_wakes_nobody(self):
        self.live('adp_1')
        self.arm()
        self.assertEqual(self.reboot(), 0)  # Never confirmed.
        self.live('adp_1')
        self.arm(); resume.disarm(self.root, OP); self.capture()
        self.assertEqual(self.reboot(), 0)
        self.live('adp_1')
        self.arm(); resume.accepted(self.root, OP)
        self.capture('')  # The host gave up, admission reopened, the user quit later.
        self.assertEqual(self.reboot(), 0)
        self.live('adp_1')
        self.arm()
        with mock.patch.object(resume.time, 'time', return_value=time.time() + 600):
            self.capture()
        self.assertEqual(self.reboot(), 0)

    def test_same_backend_never_delivers_its_own_record(self):
        self.live('adp_1'); self.arm(); self.capture()
        self.assertEqual(resume.deliver(self.root, self.box, OLD), 0)
        self.assertEqual(self.reboot(), 1)

    def test_users_new_message_wins_but_a_peer_notice_does_not(self):
        self.live('adp_1'); self.live('adp_2'); self.arm(); self.capture(); self.reboot()
        stopped = ('assistant', 100, {'interrupted': True})
        self.store('adp_1', dict_row(stopped), ('user', 200, {'text': 'never mind'}), ('assistant', 200, {}))
        self.store('adp_2', dict_row(stopped), ('user', 200, {'text': 'peer' + TAIL}), ('assistant', 200, {}))
        self.box.drain('adp_1')
        self.ad.prompt_async.assert_not_called()
        self.box.drain('adp_2')
        self.ad.prompt_async.assert_called_once()

    def test_initiator_that_ended_normally_still_gets_the_result(self):
        self.live('adp_1'); self.live('adp_2')
        self.arm('adp_1', 'verify')
        self.ad._live.pop('adp_1')
        self.store('adp_1', ('user', 100, {}), ('assistant', 100, {}))
        self.capture(); self.reboot()
        self.box.drain('adp_1')
        text = self.ad.prompt_async.call_args.args[1]
        self.assertIn('verify', text)
        self.assertNotIn('从断点继续', text)

    def test_initiator_stopped_by_the_user_stays_stopped(self):
        for live in (True, False):
            with self.subTest(live=live):
                ctx = self.live('adp_1'); self.arm('adp_1', 'verify')
                if live:
                    ctx.update(aborted='interrupt', interrupt_source='page')
                else:
                    self.ad._live.pop('adp_1')
                    self.store('adp_1', ('user', 100, {}), ('assistant', 100, {'interrupted': True}))
                self.capture()
                self.assertEqual(self.reboot(), 0)

    def test_repeated_restarts_stop_and_ask(self):
        self.live('adp_1')
        for attempt in (1, 2, 3):
            self.arm(); self.capture(); self.reboot()
            if attempt == 3:
                break
            self.assertEqual(self.notice('adp_1')['state'], 'pending')
            self.box.drain('adp_1')
            call = self.ad.prompt_async.call_args
            self.assertIn('finish the report', call.args[1])
            self.live('adp_1', seq=100 + attempt, client_request_id=call.kwargs['client_request_id'],
                      _user_text=call.args[1])
        self.assertEqual(self.notice('adp_1')['state'], 'confirm')
        self.box.drain('adp_1')
        self.assertEqual(self.ad.prompt_async.call_count, 2)
        self.box.action('adp_1', self.notice('adp_1')['id'], 'confirm')
        self.box.drain('adp_1')
        self.assertEqual(self.ad.prompt_async.call_count, 3)

    def test_late_start_waits_for_the_user(self):
        self.live('adp_1'); self.arm(); self.capture()
        with mock.patch.object(resume.time, 'time', return_value=time.time() + 3600):
            self.reboot()
        self.assertEqual(self.notice('adp_1')['state'], 'confirm')

    def test_mailbox_full_of_ordinary_notices_still_accepts_it(self):
        self.live(self.target)
        for i in range(4):
            self.live(f'adp_{i}')
            self.send(f'notice {i}', source=f'adp_{i}')
        self.arm(); self.capture(); self.reboot()
        self.assertEqual(len(self.items()), 5)
        self.box.drain(self.target)
        text = self.ad.prompt_async.call_args.args[1]
        self.assertIn('notice 3', text); self.assertIn('从断点继续', text)
        self.assertEqual(text.count(TAIL), 1)

    def test_blocked_conversation_waits_and_withdrawal_works(self):
        self.live('adp_1'); self.arm(); self.capture(); self.reboot()
        self.state = {'state': 'blocked'}
        self.assertEqual(self.box.drain('adp_1'), 15)
        self.ad.prompt_async.assert_not_called()
        self.box.action('adp_1', self.notice('adp_1')['id'], 'withdraw')
        self.assertIsNone(self.notice('adp_1'))

    def test_english_conversation_gets_english_text(self):
        self.ad.session_locale = lambda sid: 'en'
        self.live('adp_1'); self.arm('adp_1', 'verify'); self.capture(); self.reboot()
        self.box.drain('adp_1')
        text = self.ad.prompt_async.call_args.args[1]
        self.assertIn('Do not restart again', text)
        self.assertNotRegex(text, '[\u4e00-\u9fff]')

    def test_tail_reader_handles_lines_longer_than_a_chunk(self):
        self.store('adp_1', *[('assistant', n, {'text': '长' * n * 7}) for n in range(1, 40)])
        rows = resume._tail_infos(self.ad._msg_path('adp_1'), chunk=64)
        self.assertEqual([row['info']['seq'] for row in rows], list(range(39, 0, -1)))


class ShutdownHook(unittest.TestCase):
    def test_exit_records_turns_before_aborting_them(self):
        code = '''
import json, sys
sys.path.insert(0, sys.argv[3])
import engine, lifecycle, restart_resume as resume
from deskcfg import DATA_HOME
class Adapter:
    index = {"adp_1": {"title": "t"}}
    _live = {"adp_1": {"seq": 5, "text": "work"}}
    session_locale = staticmethod(lambda sid: "zh")
    def shutdown(self, timeout=0):
        self._live["adp_1"]["aborted"] = "interrupt"
engine._shepherd_adapter = Adapter()
resume.arm(DATA_HOME, engine.live_adapters(), "a" * 32, "old")
lifecycle._OPERATION = "a" * 32
engine._cleanup()
record = resume._load(DATA_HOME)["record"]
print(json.dumps([record["state"], list(record["sessions"]), Adapter._live["adp_1"]["aborted"]]))
'''
        lib = str(Path(resume.__file__).parent)
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, 'HOME': home, 'CAROLINE_DATA_HOME': home + '/data',
                   'CAROLINE_REPO_ROOT': home + '/work', 'PYTHONPATH': lib}
            frontend = str(Path(lib).parents[1] / 'frontend')
            out = subprocess.run([sys.executable, '-c', code, frontend, '7999', lib], env=env,
                                 capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        self.assertEqual(json.loads(out.stdout.strip().splitlines()[-1]), ['final', ['adp_1'], 'interrupt'])


def dict_row(row):
    return row[0], row[1], dict(row[2])


import test_shepherd_agy


class RealAdapter(test_shepherd_agy.Product):
    """Running turn -> shutdown -> new adapter on the same data -> continued turn."""

    def test_turn_continues_in_the_next_backend(self):
        from engine_adapters.shepherd import ShepherdAdapter
        home = str(self.root / 'data')
        old = self.adapter
        idle = lambda ad: not ad._live.get(self.sid)
        def until(check, timeout=20):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if check():
                    return True
                time.sleep(.05)
            return False
        def logged(count):
            path = self.profile / 'fake-log.jsonl'
            return path.exists() and len(self.log('prompt')) >= count
        with mock.patch('workbench._wb_state_read', return_value={}):
            old.prompt_async(self.sid, 'wait for the build', {}, [])
            self.assertTrue(until(lambda: logged(1)))
            resume.arm(home, [old], OP, OLD['boot_id'], self.sid, 'verify the build')
            resume.capture(home, [old], OP)
            with mock.patch('lifecycle.status', return_value={'operation_id': OP}):
                old.shutdown(timeout=8)
            self.assertTrue(until(lambda: idle(old)))
            stored = [row['info'] for row in old.messages(self.sid) if row['info'].get('interrupted')]
            self.assertEqual([row['interruptSource'] for row in stored], ['restart'])
            new = ShepherdAdapter(home, str(self.root / 'work'), self.bus)
            self.addCleanup(new.shutdown)
            self.adapter = new
            box = PeerSlots(home, self.bus, lambda sid: new)
            box._schedule = mock.Mock()
            self.assertEqual(resume.deliver(home, box, NEW), 1)
            self.assertTrue(until(lambda: (box.drain(self.sid), logged(2))[1]))
            # The scripted engine waits again because the notice quotes the request.
            new.shutdown(timeout=8)
            self.assertTrue(until(lambda: idle(new)))
        first, second = self.log('prompt')
        self.assertTrue(second['history'] or second['session'] == first['session'])  # Context is kept.
        text = second['text']
        for part in ('verify the build', 'wait for the build', '不要再次重启'):
            self.assertIn(part, text)
        self.assertEqual(len(self.log('prompt')), 2)


for _name in [name for name in dir(test_shepherd_agy.Product) if name.startswith('test_')]:
    if _name not in vars(RealAdapter):
        setattr(RealAdapter, _name, None)
# Imported cases belong to their own modules.
del test_shepherd_agy, test_peer_slots


if __name__ == '__main__':
    unittest.main()
