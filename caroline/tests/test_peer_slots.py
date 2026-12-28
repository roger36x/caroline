"""Real mailbox, CLI and UI code, isolated sessions; no external provider."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock
import urllib.error

from test_desk_msg import _load
from test_peer_message_route import Handler, ui_contract
import test_frontend_recall as frontend_harness
from test_frontend_page_queue import QUEUE_DOM
from peer_slots import PeerSlots, SlotError
from peer_message import MODEL_HEAD, TAIL


class Slots(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cli = _load(tmp.name)
        self.target = 'adp_receiver'
        self.source = 'adp_me'
        self.ids = [self.target, self.source] + [f'adp_{i}' for i in range(10)]
        self.bus = mock.Mock()
        self.state = {'state': 'ready'}
        self.coordinator = {}
        self.receipt = {'status': 'started'}
        self.ad = SimpleNamespace(
            name='shepherd', _live={sid: {'seq': 10} for sid in self.ids[1:]},
            _peer_blocks={}, index=dict.fromkeys(self.ids),
            turn_state=lambda sid: self.state,
            service=SimpleNamespace(coordinator=SimpleNamespace(state=lambda sid: self.coordinator)),
            _active_turn=lambda state: state.get('active_turn'), session_locale=lambda sid: 'zh',
            session_options=lambda sid, opts: opts, request_status=lambda *a: self.receipt,
            prompt_async=mock.Mock(side_effect=lambda *a, **kw: self.receipt))
        self.box = self.new_box()
        self.settings = {}
        for patch in (mock.patch('workbench._wb_state_read', side_effect=lambda: self.settings),
                      mock.patch('self_update.admit_work', side_effect=lambda **kw: nullcontext(True))):
            patch.start()
            self.addCleanup(patch.stop)

    def new_box(self):
        box = PeerSlots(self.root, self.bus, lambda sid: self.ad)
        box._schedule = mock.Mock()  # drive ready boundaries explicitly
        return box

    def send(self, text='hello', *, source=None, target=None, replace=False):
        src = source or self.source
        frame = self.cli['FRAME'].format(head=MODEL_HEAD, text=text, sid=src)
        return self.box.send(target or self.target, src, frame, 'desktop · private title:', replace)

    def items(self):
        return self.box.snapshot(self.target)['items']

    def test_racing_inserts_and_replacement_cas(self):
        def attempt(i):
            try:
                return self.send(str(i))['id']
            except SlotError as exc:
                self.assertEqual(exc.status, 409)
                return None
        with ThreadPoolExecutor(max_workers=8) as pool:
            won = list(filter(None, pool.map(attempt, range(12))))
        self.assertEqual(len(won), 1)
        with self.assertRaisesRegex(SlotError, '--replace'):
            self.send()
        for i in range(5):
            last = self.send('new-' + str(i), replace=True)
        with self.assertRaises(SlotError):
            self.box.action(self.target, won[0], 'withdraw')
        self.assertEqual([x['preview'] for x in self.items()], ['new-4'])
        self.box.action(self.target, last['id'], 'withdraw')
        self.assertFalse(self.items())
        with self.assertRaises(SlotError):
            self.send(replace=True)
        self.box.drain(self.target)
        self.ad.prompt_async.assert_not_called()

    def test_per_turn_three_distinct_targets_even_after_consumption(self):
        for i in range(3):
            self.send(target=f'adp_{i}')
        self.send(target='adp_2', replace=True)
        self.box.forget('adp_0')
        with self.assertRaisesRegex(SlotError, '3'):
            self.send()
        self.ad._live[self.source] = {'seq': 11}
        self.send()
        self.box.drain(self.target)
        with self.assertRaises(SlotError):
            self.send()

    def test_four_sources_busy_user_priority_and_batch(self):
        self.state['state'] = 'running'
        for i in range(4):
            self.send(f'notice {i}', source=f'adp_{i}')
        with self.assertRaisesRegex(SlotError, '4'):
            self.send()
        self.send('changed', source='adp_0', replace=True)
        self.box.drain(self.target)
        self.state['state'] = 'ready'
        self.box.priority(self.target, 'desktop', 1, True)
        self.box.priority(self.target, 'phone', 2, True)
        self.box.priority(self.target, 'phone', 1, False)
        self.box.priority(self.target, 'desktop', 2, False)
        self.box.drain(self.target)
        self.ad.prompt_async.assert_not_called()
        self.box.priority(self.target, 'phone', 3, False)
        self.box.drain(self.target)
        self.box.drain(self.target)
        self.ad.prompt_async.assert_called_once()
        args, kwargs = self.ad.prompt_async.call_args
        self.assertEqual(args[0], self.target)
        self.assertNotIn('private title', args[1])
        self.assertEqual(kwargs['peer_head'].count('private title'), 4)
        self.assertIn('changed', args[1]); self.assertNotIn('notice 0', args[1])
        self.assertEqual(args[1].count(TAIL), 1)
        for i in range(4):
            self.assertIn(f'adp_{i}', args[1])
        self.assertFalse(self.items())

    def test_held_until_explicit_confirmation_and_max_depth_on_merge(self):
        self.ad._live[self.source]['client_request_id'] = 'notice_200_' + 'a'*32
        item = self.send('held')
        self.assertEqual(item['status'], 'confirm')
        self.box.drain(self.target)
        self.ad.prompt_async.assert_not_called()
        self.ad._live['adp_1']['client_request_id'] = 'notice_1_' + 'b'*32
        self.send('auto', source='adp_1'); self.send('other', source='adp_2')
        self.box.drain(self.target)
        args, kw = self.ad.prompt_async.call_args
        self.assertNotIn('held', args[1])
        self.assertTrue(kw['client_request_id'].startswith('notice_2_'))
        self.box.action(self.target, item['id'], 'confirm')
        self.box.drain(self.target)
        self.assertTrue(self.ad.prompt_async.call_args.kwargs['client_request_id'].startswith('notice_1_'))
        self.assertEqual(self.ad.prompt_async.call_count, 2)

    def relay(self, hops, start=None):
        """Two assistants answering each other: every notice turn sends the next notice."""
        sid, other = start or (self.source, self.target)
        for _ in range(hops):
            self.ad.prompt_async.reset_mock()
            item = self.send(source=sid, target=other)
            self.box.drain(other)
            if item['status'] == 'confirm':
                self.ad.prompt_async.assert_not_called()
                return sid, other
            rid = self.ad.prompt_async.call_args.kwargs['client_request_id']
            self.box.drain(other)
            self.ad._live.pop(sid, None)
            self.ad._live[other] = {'seq': 10, 'client_request_id': rid}
            sid, other = other, sid
        return sid, other

    def held(self, sid):
        return self.box.snapshot(sid)['items'][0].get('held')

    def test_hourly_limit_default_choice_and_sliding_window(self):
        with mock.patch('peer_slots.time.time', side_effect=lambda: self.now):
            self.now = 1_000_000.0
            _, target = self.relay(31)
            self.assertEqual(self.held(target), {'reason': 'hour', 'count': 30})
            self.box.forget(target)
        for limit in (10, 100):
            self.setUp(); self.settings = {'collaboration': {'hourly_hops': limit}}
            _, target = self.relay(limit + 1)
            self.assertEqual(self.held(target)['count'], limit)
        # The same number of hops spread over more than an hour never reaches the limit.
        self.setUp()
        with mock.patch('peer_slots.time.time', side_effect=lambda: self.now):
            self.now, pair = 1_000_000.0, None
            for _ in range(60):
                pair = self.relay(1, pair); self.now += 150
            self.assertFalse(self.box.snapshot(pair[0])['items'])

    def test_total_limit_applies_without_an_hourly_one_and_raising_cannot_release_it(self):
        self.settings = {'collaboration': {'hourly_hops': 0}}
        sender, target = self.relay(201)
        self.assertEqual(self.held(target), {'reason': 'total', 'count': 200})
        self.box.limit_changed()
        self.assertEqual(self.box.snapshot(target)['items'][0]['state'], 'confirm')
        self.box.user_spoke(target)
        self.assertEqual(self.box.snapshot(target)['items'][0]['state'], 'pending')

    def test_raising_the_limit_releases_and_keeps_counting(self):
        self.settings = {'collaboration': {'hourly_hops': 10}}
        sender, target = self.relay(11)
        self.box.limit_changed()                      # unchanged: still held
        self.assertTrue(self.held(target))
        self.settings = {'collaboration': {'hourly_hops': 30}}
        self.box.limit_changed()
        self.assertIsNone(self.held(target))
        self.ad._live.pop(target, None); self.box.drain(target)
        rid = self.ad.prompt_async.call_args.kwargs['client_request_id']
        self.assertTrue(rid.startswith('notice_11_'))
        self.assertEqual(len(self.box._chain(target, rid)), 11)

    def test_speaking_or_confirming_restarts_the_count_but_not_other_holds(self):
        self.settings = {'collaboration': {'hourly_hops': 10}}
        for resume in ('speak', 'confirm'):
            self.setUp(); self.settings = {'collaboration': {'hourly_hops': 10}}
            sender, target = self.relay(11)
            item = self.box.snapshot(target)['items'][0]
            if resume == 'speak': self.box.user_spoke(target)
            else: self.box.action(target, item['id'], 'confirm')
            self.ad._live.pop(target, None); self.box.drain(target)
            rid = self.ad.prompt_async.call_args.kwargs['client_request_id']
            self.assertTrue(rid.startswith('notice_1_'))
            self.assertEqual(len(self.box._chain(target, rid)), 1)
        self.setUp(); self.send(); self.box.boundary(self.target, False)
        self.box.post_restart(self.target, {'id': 'r', 'source': 'restart', 'text': 'x', 'body': 'x', 'head': 'h',
                                            'state': 'confirm', 'depth': 1})
        self.box.user_spoke(self.target)
        self.assertEqual({x['state'] for x in self.items()}, {'paused', 'confirm'})

    def test_count_survives_a_restart(self):
        sid, _ = self.relay(5)
        self.box = self.new_box()
        rid = self.ad._live[sid]['client_request_id']
        self.assertEqual(len(self.box._chain(sid, rid)), 5)
        self.assertEqual(self.box._chain(sid, 'notice_5_' + '0'*32), [])
        self.ad._live.pop(sid)
        self.box.post_restart(sid, {'id': 'r', 'source': 'restart', 'text': 'x', 'body': 'x', 'head': 'h',
                                    'state': 'pending', 'depth': 5, 'seq': 1})
        with mock.patch('restart_resume.superseded', return_value=False), mock.patch('restart_resume.dispatched'), \
             mock.patch('peer_slots.merge_notices', return_value=('x', 'h')):
            self.box.drain(sid)
        again = self.ad.prompt_async.call_args.kwargs['client_request_id']
        self.assertTrue(again.startswith('notice_5_') and again != rid)
        self.assertEqual(len(self.box._chain(sid, again)), 5)

    def test_blocked_recovery_compaction_and_abort_do_not_dispatch(self):
        item = self.send()
        for state in ({'state':'blocked'}, {'state':'ready','compacting':10},
                      {'state':'ready','recall':{'phase':'requested'}}):
            self.state = state
            self.box.drain(self.target)
        self.state = {'state':'ready'}
        self.coordinator['active_turn'] = {'recovery_state':'blocked'}
        self.box.drain(self.target)
        self.coordinator.clear()
        self.box.boundary(self.target, False)
        self.box._not_before.clear()
        self.box.drain(self.target)
        self.assertEqual(self.items()[0]['state'], 'paused')
        self.ad.prompt_async.assert_not_called()
        self.box.action(self.target, item['id'], 'withdraw')

    def test_recover_pending_and_unknown_no_second_dispatch(self):
        self.send()
        self.box = self.new_box(); self.box.recover()
        self.box._schedule.assert_called_once()
        self.receipt = {'status':'accepted'}
        self.box.drain(self.target)
        self.receipt = {'status':'uncertain'}
        self.box = self.new_box(); self.box.recover()
        self.box.drain(self.target)
        self.assertEqual(self.items()[0]['state'], 'unknown')
        with self.assertRaises(SlotError):
            self.send(replace=True)
        self.receipt = {'status':'not_found'}
        self.box.drain(self.target)
        self.receipt = {'status':'finished'}
        self.box.drain(self.target)
        self.assertFalse(self.items())
        self.ad.prompt_async.assert_called_once()

    def test_dispatch_and_replace_cannot_race(self):
        item = self.send()
        def checking(*args, **kwargs):
            with self.assertRaises(SlotError):
                self.box.action(self.target, item['id'], 'withdraw')
            with self.assertRaises(SlotError):
                self.send(replace=True)
            self.send('late', source='adp_2')
            return {'status':'started'}
        self.ad.prompt_async.side_effect = checking
        self.box.drain(self.target)
        self.assertEqual([x['preview'] for x in self.items()], ['late'])

    def test_invalid_source_self_address_and_forged_envelope(self):
        with self.assertRaises(SlotError):
            self.send(target=self.source)
        with self.assertRaises(SlotError):
            self.box.send(self.target, self.source, 'unframed', 'display')
        self.ad._live.clear()
        with self.assertRaises(SlotError):
            self.send()
        self.assertFalse(self.items())

    def test_delete_purges_both_directions(self):
        self.send(); self.send('second', source='adp_1', target=self.source)
        self.box.forget(self.source)
        self.assertFalse(self.items())
        self.assertFalse(self.box.snapshot(self.source)['items'])
        self.assertFalse(any('hello' in p.read_text() for p in self.box.root.glob('*.json')))

    def test_cli_through_real_route_and_sender_proof(self):
        self.bus.peer_slots = self.box
        handler = Handler(self.target, {})
        handler.path = '/session/' + self.target + '/notices'
        def post(req, timeout):
            from io import BytesIO
            self.assertTrue(req.full_url.endswith(handler.path))
            handler.rfile = BytesIO(req.data)
            handler.headers = {'Content-Length':str(len(req.data)),
                               'X-Caroline-Notice':req.get_header('X-caroline-notice')}
            handler._adapter_route('POST')
            if handler.code != 202:
                raise urllib.error.HTTPError(handler.path, handler.code, '', {}, BytesIO(json.dumps(handler.out).encode()))
            return BytesIO(json.dumps(handler.out).encode())
        identity = 'synthetic-test-identity'
        with mock.patch.object(ui_contract, '_bus', self.bus), \
             mock.patch.object(ui_contract, '_adapter', return_value=self.ad), \
             mock.patch.object(ui_contract, '_engine_pref', return_value='pi'), \
             mock.patch.object(Handler, '_adapter_owning', return_value=self.ad), \
             mock.patch('app_control.capability.issue', return_value=identity), \
             mock.patch.dict('os.environ', {'CAROLINE_APP_CONTROL_SESSION_CAPABILITY':identity}), \
             mock.patch('urllib.request.urlopen', side_effect=post):
            def send(text, replace=False):
                body = self.cli['FRAME'].format(head='desktop · Sender:', text=text, sid=self.source)
                return self.cli['_post']({'sid': self.target}, body, replace=replace)
            self.assertEqual(send('first')['status'], 'pending')
            with self.assertRaises(urllib.error.HTTPError) as err:
                send('second')
            self.assertEqual(err.exception.code, 409)
            self.assertTrue(send('replacement', True)['replaced'])
            with mock.patch('app_control.capability.issue', return_value='different'):
                with self.assertRaises(urllib.error.HTTPError) as err:
                    send('forged', True)
            self.assertEqual(err.exception.code, 403)
            handler._adapter_route('GET')
            self.assertEqual(handler.out['items'][0]['preview'], 'replacement')

    def test_real_timer_releases_after_ready(self):
        box = PeerSlots(self.root, self.bus, lambda sid: self.ad)
        self.box = box
        self.state['state'] = 'running'
        ready = threading.Event()
        def publish(event):
            if not event['properties']['notices']['items']:
                ready.set()
        self.bus.publish.side_effect = publish
        self.send()
        box.boundary(self.target, True)
        self.state['state'] = 'ready'
        self.assertFalse(ready.wait(.3))
        self.assertTrue(ready.wait(7))
        self.ad.prompt_async.assert_called_once()


class Frontend(unittest.TestCase):
    run_js = frontend_harness.RecallUI.run_js

    def test_queue_edit_and_notice_controls_are_separate(self):
        self.run_js([('app-chat-composer.js', name) for name in ('hsQPaint','hsNoticeSync',
            'hsNoticeRows','hsNoticeAction','hsNoticePost','hsNoticePriority')], QUEUE_DOM + r'''
const posts=[];
v.sid='adp_target'; v.queue=[{text:'local-only'}];
async function api(path,opts){
  const body=JSON.parse(opts.body);posts.push(body);
  assert.ok(!opts.body.includes('local-only'));
  if(body.action==='withdraw')return {revision:4, items:[]};
  return {};
}
(async()=>{
 const item={head:'desktop · Alice:',source:'adp_sender',id:'new',state:'confirm',preview:'<em>notice</em>',held:{reason:'hour',count:30}};
 let opened=0;globalThis.openHopLimitSettings=()=>{opened++};
 hsNoticeSync(v,{revision:3,items:[item]});
 hsNoticeSync(v,{revision:2,items:[]});
 assert.equal(box.children.length,2);
 const group=box.children[1],row=group.children[0];
 assert.equal(row.onclick,undefined);
 assert.ok(row.children[0].textContent.includes('Alice'));
 assert.ok(row.children[0].textContent.includes('<em>notice</em>'));
 assert.equal(row.children[1].textContent,'确认投递');
 assert.ok(row.children[0].textContent.startsWith('1 小时内已自动转手 30 次，待确认'));
 assert.equal(row.children[2].textContent,'调整上限');click(row.children[2]);assert.equal(opened,1);
 click(row.children[3]);await new Promise(r=>setImmediate(r));
 assert.equal(posts[0].pending,true);
 assert.deepEqual(posts[1],{id:'new',action:'withdraw'});
 assert.equal(box.children.length,1);assert.equal(v.queue[0].text,'local-only');
 v.queue=[];hsQPaint(v);assert.equal(posts[2].pending,false);assert.equal(box.hidden,true);
 hsNoticeSync(v,{revision:4.5,items:[{...item,held:{reason:'total',count:200}},{...item,id:'r',source:'restart',held:undefined}]});
 const [total,plain]=box.children[0].children;
 assert.ok(total.children[0].textContent.startsWith('已连续自动转手 200 次，待确认'));assert.equal(total.children.length,3);
 assert.ok(plain.children[0].textContent.startsWith('待确认 · '));assert.equal(plain.children.length,3);
 hsNoticeSync(v,{revision:5,items:[{...item,state:'unknown'}]});
 assert.equal(box.hidden,false);assert.equal(box.children[0].children[0].children.length,1);
})().catch(e=>{console.error(e);process.exitCode=1});
''')


class LocalHTTP(unittest.TestCase):
    def setUp(self):
        from test_shepherd_product import ShepherdFacade
        ShepherdFacade.setUp(self)

    def test_signed_cli_to_busy_shepherd_through_loopback(self):
        """Real CLI, HTTP, admission and receipts; no native model invocation."""
        import http.server
        import os
        import subprocess
        import sys
        import time
        import urllib.request
        from app_control.capability import issue, revoke
        ad = self.adapter
        source, target = [ad.create_session('workflow', opts={'active_engine':'pi'})['id']
                          for _ in range(2)]
        self.addCleanup(revoke, source)
        state = {'conversation_id':target, 'turns':[], 'active_turn':None}
        ad.service.coordinator = SimpleNamespace(state=lambda _:state)
        ad._live[source] = {'seq':1, 'client_request_id':'user_input'}
        ad._live[target] = {'seq':2, 'client_request_id':'busy'}
        calls = []
        arrived = threading.Event()
        def fake_run(sid, text, opts, atts):
            rid = ad._delivery_local.rid
            calls.append((sid, text, opts.get('_peer_head'), rid))
            ad.requests.update(sid, rid, 'started', attempt_id='mock_attempt')
            state['turns'].append({'attempt_id':'mock_attempt', 'turn_id':'t1', 'outcome':'completed'})
            arrived.set()

        class HTTP(ui_contract.UiContractMixin, http.server.BaseHTTPRequestHandler):
            def do_POST(self): self._adapter_route('POST')
            def do_GET(self): self._adapter_route('GET')
            def log_message(self, *args): pass
            def _send_json(self, obj, code=200):
                self.send_response(code)
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())

        box = PeerSlots(ad.data_home, ad.bus, lambda sid: ad)
        ad.bus.peer_slots = box
        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), HTTP) as server, \
             mock.patch.object(ui_contract, '_bus', ad.bus), \
             mock.patch.object(ui_contract, '_adapter', return_value=ad), \
             mock.patch.object(ui_contract, '_engine_pref', return_value='pi'), \
             mock.patch.object(HTTP, '_adapter_owning', return_value=ad), \
             mock.patch.object(ad, '_before_turn_start'), \
             mock.patch.object(ad, 'recover_pending'), \
             mock.patch.object(ad, 'execution_options', return_value={'active_engine':'pi'}), \
             mock.patch('workbench._wb_state_read', return_value={}), \
             mock.patch.object(ad, '_run', side_effect=fake_run):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_port
                cli = Path(__file__).resolve().parents[1] / 'bin' / 'caroline-msg'
                env = {k:os.environ[k] for k in ('PATH','SYSTEMROOT','TEMP','TMP') if k in os.environ}
                env.update(HOME=self.tmp.name, CAROLINE_REPO_ROOT=str(self.workspace),
                           CAROLINE_SESSION_ID=source, CAROLINE_DATA_HOME=ad.data_home,
                           CAROLINE_UI_PORT=str(port), CAROLINE_ROLE='local',
                           CAROLINE_APP_CONTROL_SESSION_CAPABILITY=issue(source), PYTHONUTF8='1')
                def send(*args):
                    return subprocess.run([sys.executable,str(cli),'send',*args],env=env,
                                          timeout=10,capture_output=True,text=True,encoding='utf-8')
                def inbox():
                    url = f'http://127.0.0.1:{port}/session/{target}/notices'
                    with urllib.request.urlopen(url,timeout=3) as response:
                        return json.load(response)['items']
                first = send(target,'first')
                self.assertEqual(first.returncode,0,first.stderr)
                self.assertIn('409',send(target,'second').stderr)
                self.assertEqual(send('--replace',target,'updated').returncode,0)
                self.assertEqual([r['preview'] for r in inbox()],['updated'])
                self.assertFalse(calls)
                box.boundary(target, True)
                ad._live.pop(target)
                self.assertTrue(arrived.wait(5))
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline and (inbox() or ad.requests.blocking(target)):
                    time.sleep(.05)
                self.assertFalse(inbox())
                self.assertEqual(len(calls),1)
                sid,text,head,rid = calls[0]
                self.assertEqual(sid,target)
                self.assertIn('updated',text); self.assertNotIn(head,text)
                self.assertTrue(rid.startswith('notice_1_'))
                self.assertEqual(ad.request_status(sid,rid)['status'],'finished')
            finally:
                server.shutdown()
                thread.join(2)
                for _,timer in list(box._timers.values()): timer.cancel()
                ad._live.clear()
