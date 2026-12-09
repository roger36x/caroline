"""Replay receipts read-only; state recovery reuses one actionable card."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))
SOURCE = (ROOT / 'frontend/app-chat-overlays.js').read_text(encoding='utf-8')
CORE = (ROOT / 'frontend/app-chat-core.js').read_text(encoding='utf-8')
SHAPES = (ROOT / 'frontend/app-chat-reconcile.js').read_text(encoding='utf-8')


def fn(name, source=SOURCE):
    start = source.index('function ' + name + '(')
    return source[start:source.index('\n}', start) + 3]


@unittest.skipUnless(shutil.which('node'), 'requires node')
class ApprovalReplay(unittest.TestCase):
    def test_timeout_receipt_uses_expiry_reason_in_live_event_handler(self):
        self.assertIn('timeout: "审批已过期，操作未执行"', CORE)

    def test_refresh_reuses_card_and_never_reactivates_resolved_receipt(self):
        script = r'''
const assert = require('node:assert/strict');
class Node {
  constructor() { this.children = []; this.fields = {}; }
  set innerHTML(value) {
    this.html = value; this.fields = {};
    for (const cls of ['hs-ico','hs-t1','hs-t2','hs-t3','hs-acts','hs-lnk','hs-pill']) {
      if (value.includes(cls)) this.fields['.'+cls] = new Node();
    }
    if (this.fields['.hs-acts']) this.fields['.hs-acts'].querySelectorAll = () => [this.fields['.hs-pill']];
  }
  get innerHTML() { return this.html || ''; }
  querySelector(s) { return this.fields[s] || null; }
  insertBefore(el) { el.remove(); this.children.push(el); el.parentNode = this; }
  remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(x=>x!==this); this.parentNode = null; }
}
const document = { createElement: () => new Node() };
const HS_ICONS = { lock:'lock', unlock:'unlock' };
const hsToolLabel = x => x;
const hsToolArg = x => x.state.input.command || '';
const hsScroll = () => {};
const hsAskQuestions = () => false;
const hsNewTurn = () => { throw Error('unexpected new turn'); };
const turn = { holder: new Node(), proc: new Node(), parts: new Map() };
const view = { turns:[turn], inp:{dataset:{}} };
let revealed = 0;
function hsProcHost(t) { return t.proc; }
function hsProcPlacePart(part, el) { part.turn.proc.insertBefore(el); }
function hsProcPlace(t, el) { t.proc.insertBefore(el); }
function hsProcReveal() { revealed++; }
function hsPart(v, mid, id, type) {
  if (!turn.parts.has(id)) turn.parts.set(id, {id, mid, type, turn});
  return turn.parts.get(id);
}
''' + ''.join(fn(n) for n in ['hsApprovalLabel', 'hsPaintApproval', 'hsAsk', 'hsAskClose']) + r'''
const part = hsPart(view, 'm', 'receipt', 'approval');
Object.assign(part, {requestID:'req', resolution:'pending', reason:'run test', input:{command:'echo test'}, at:100});
hsPaintApproval(view, part);
const original = part.el;
assert.equal(original.querySelector('.hs-acts'), null);
hsAsk(view, {id:'req', historyID:'receipt', messageID:'m', reason:'run test', input:part.input});
assert.equal(part.el, original);
assert.equal(turn.holder.children.length, 0);
assert.equal(turn.proc.children.length, 1);
assert.ok(part.el.querySelector('.hs-acts'));
hsPaintApproval(view, part); // A pending snapshot must not erase active controls.
assert.ok(part.el.querySelector('.hs-acts'));
hsAskClose(view);
assert.equal(turn.holder.children.length, 0);
assert.equal(turn.proc.children.length, 1);
Object.assign(part, {resolution:'timeout', resolvedAt:200});
hsPaintApproval(view, part);
assert.equal(part.el.querySelector('.hs-acts'), null);
assert.match(part.el.querySelector('.hs-t3').textContent, /审批已过期，操作未执行/);
assert.equal(part.el.querySelector('.hs-t2').textContent, 'echo test');
assert.equal(turn.proc.children.length, 1);
assert.ok(revealed > 0);
// A fresh page paints the persisted result without acquiring an approval handle.
const fresh = { ...part, el:null, turn:{holder:new Node(),proc:new Node(),parts:new Map()} };
fresh.turn.parts.set(fresh.id, fresh);
hsPaintApproval({}, fresh);
assert.equal(fresh.el.querySelector('.hs-acts'), null);
assert.match(fresh.el.querySelector('.hs-t3').textContent, /审批已过期，操作未执行/);
''' + fn('hsProcessShape', SHAPES) + fn('hsShapeSame', SHAPES) + r'''
assert.equal(hsShapeSame(hsProcessShape([{...part,resolution:'pending'}]), hsProcessShape([part])), false);
assert.equal(hsShapeSame(hsProcessShape([]), hsProcessShape([part])), false);
'''
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=20, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


class BackendApprovalPersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bus = _Bus()
        import engine_adapters as ea
        self.ea = ea

    def tearDown(self):
        self.tmp.cleanup()

    def _live_ctx(self, adapter, sid, msg_id='msg_a_1'):
        adapter.index[sid] = {'id': sid, 'title': 't', 'time': {'created': 1, 'updated': 1}}
        ctx = {'sid': sid, 'msg_id': msg_id, 't0': 1000, 'parts': {}, 'order': []}
        adapter._live[sid] = ctx
        return ctx

    def test_shepherd_permission_persists_across_reload(self):
        ad = self.ea.ShepherdAdapter(self.tmp.name, self.tmp.name, self.bus)
        sid = 'adp_appr_1'
        ctx = self._live_ctx(ad, sid)
        out = {}

        def ask():
            out['res'] = ad._ask_claude_permission(sid, {
                'id': 'agy_req_1', 'tool': 'Antigravity',
                'title': 'write_file /tmp/a.css', 'input': {'command': 'write_file /tmp/a.css'},
            })

        t = threading.Thread(target=ask)
        t.start()
        for _ in range(100):
            if ad._pending_ask(sid):
                break
            threading.Event().wait(0.01)
        asks = ad._pending_ask(sid)
        self.assertEqual(len(asks), 1)
        self.assertEqual(asks[0]['historyID'], 'msg_a_1_approval_1')
        self.assertEqual(asks[0]['messageID'], 'msg_a_1')
        # Reload while pending sees the pending approval part in live_message.
        live_parts = ad.live_message(sid)['parts']
        self.assertEqual([p['type'] for p in live_parts], ['approval'])
        self.assertEqual(live_parts[0]['resolution'], 'pending')

        self.assertTrue(ad.respond_permission('agy_req_1', True))
        t.join(timeout=5)
        self.assertTrue(out['res']['allow'])
        # Resolved approval stays in live snapshot and emits message.part.updated.
        updated = [e['properties']['part'] for e in self.bus.events if e['type'] == 'message.part.updated']
        self.assertEqual(updated[-1]['type'], 'approval')
        self.assertEqual(updated[-1]['resolution'], 'approved')
        self.assertTrue(updated[-1]['resolvedAt'] >= updated[-1]['at'])

        # Turn settlement writes the resolved approval into durable message history.
        ad._finish_turn(sid, ctx, None)
        msgs = ad.projected_history(sid)
        approvals = [p for m in msgs for p in m.get('parts', []) if p.get('type') == 'approval']
        self.assertEqual(len(approvals), 1)
        self.assertEqual(approvals[0]['id'], 'msg_a_1_approval_1')
        self.assertEqual(approvals[0]['resolution'], 'approved')
        self.assertEqual(approvals[0]['reason'], 'write_file /tmp/a.css')

    def test_codex_approval_persists_with_history_id(self):
        class FakeConn:
            def __init__(self):
                self.answered = []
            def answer_approval(self, msg_id, result):
                self.answered.append((msg_id, result))

        ad = self.ea.CodexAdapter(self.tmp.name, self.tmp.name, self.bus)
        sid = 'cx_appr_1'
        ctx = self._live_ctx(ad, sid)
        conn = FakeConn()
        ask = {'jsonrpc': '2.0', 'id': 7, 'method': 'item/commandExecution/requestApproval',
               'params': {'reason': 'run make', 'command': 'make test', 'cwd': '/tmp'}}
        self.assertTrue(ad._approval_ask(sid, ask, conn))
        asks = ad._pending_ask(sid)
        self.assertEqual(len(asks), 1)
        self.assertEqual(asks[0]['historyID'], 'msg_a_1_approval_1')
        self.assertTrue(ad.respond_permission(asks[0]['id'], False))
        ad._finish_turn(sid, ctx, None)
        msgs = ad.projected_history(sid)
        approvals = [p for m in msgs for p in m.get('parts', []) if p.get('type') == 'approval']
        self.assertEqual(len(approvals), 1)
        self.assertEqual(approvals[0]['resolution'], 'denied')

    def test_pi_gate_persists_but_ask_user_question_skips_receipt(self):
        class FakeProc:
            def __init__(self):
                self.stdin = self
                self.written = []
            def poll(self):
                return None
            def write(self, data):
                self.written.append(data)
            def flush(self):
                pass

        ad = self.ea.PiAdapter(self.tmp.name, self.tmp.name, self.bus)
        sid = 'pi_appr_1'
        ctx = self._live_ctx(ad, sid)
        ctx['proc'] = FakeProc()
        ad.handle_event({
            'type': 'extension_ui_request',
            'id': 'pi_q_1', 'method': 'confirm', 'title': '继续吗？', 'message': '继续吗？',
        }, ctx)
        self.assertEqual(ctx['order'], [])
        ad.respond_permission('pi_q_1', True)
        ad.handle_event({
            'type': 'extension_ui_request',
            'id': 'pi_gate_1', 'method': 'confirm',
            'title': ad.GATE_PREFIX + 'bash',
            'message': '{"tool":"bash","input":{"command":"ls"}}',
        }, ctx)
        self.assertEqual(ctx['order'], ['msg_a_1_approval_1'])
        self.assertTrue(ad.respond_permission('pi_gate_1', True))
        ad._finish_turn(sid, ctx, None)
        msgs = ad.projected_history(sid)
        approvals = [p for m in msgs for p in m.get('parts', []) if p.get('type') == 'approval']
        self.assertEqual(len(approvals), 1)
        self.assertEqual(approvals[0]['resolution'], 'approved')

    def test_recovered_live_checkpoint_marks_pending_approval_unavailable(self):
        ad = self.ea.AntigravityAdapter(self.tmp.name, self.tmp.name, self.bus)
        sid = 'agy_crash_1'
        ctx = self._live_ctx(ad, sid)
        ad._record_approval_asked(sid, {
            'id': 'agy_1', 'sessionID': sid, 'tool': 'Antigravity',
            'reason': 'edit file', 'input': {'command': 'edit file'},
        }, ctx)
        ad._live.pop(sid)
        recovered = ad._recovered_live_message(sid)
        self.assertIsNotNone(recovered)
        part = recovered['parts'][0]
        self.assertEqual(part['type'], 'approval')
        self.assertEqual(part['resolution'], 'unavailable')
        self.assertTrue(part.get('resolvedAt'))
