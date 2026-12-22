"""A stopped turn must say who stopped it, and stray Escape presses must not stop one."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

from engine_adapters import interrupt_source
from engine_adapters.cli_turn import TurnRunnerMixin

ROOT = Path(__file__).resolve().parents[2]


class Source(unittest.TestCase):
    def adapter(self, live=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ad = SimpleNamespace(dir=folder.name, _live=live if live is not None else {'adp_1': {'seq': 7}})
        ad._trace = lambda sid, row: TurnRunnerMixin._trace(ad, sid, row)
        ad.rows = lambda: [json.loads(line) for line in
                           (Path(folder.name) / 'trace/adp_1.jsonl').read_text(encoding='utf-8').splitlines()]
        return ad

    def test_first_source_wins_and_is_durable(self):
        ad = self.adapter()
        interrupt_source.mark(ad, 'adp_1', 'page', via='escape', device='mac', local=True)
        interrupt_source.mark(ad, 'adp_1', 'restart')
        self.assertEqual(ad._live['adp_1']['interrupt_source'], 'page')
        row, = ad.rows()
        self.assertEqual((row['ev'], row['source'], row['via'], row['device'], row['seq']),
                         ('interrupt', 'page', 'escape', 'mac', 7))
        self.assertGreater(row['t'], 0)

    def test_stop_without_a_live_turn_is_still_recorded(self):
        ad = self.adapter({})
        interrupt_source.mark(ad, 'adp_1', 'page')
        self.assertFalse(ad.rows()[0]['live'])
        interrupt_source.mark(SimpleNamespace(), 'adp_1', 'page')  # Adapters without a trace.

    def test_recording_failure_never_blocks_the_stop(self):
        def broken(*_):
            raise OSError('disk full')
        with self.assertLogs('engine_adapters.interrupt_source'):
            interrupt_source.mark(SimpleNamespace(_live={}, _trace=broken), 'adp_1', 'page')

    def test_only_people_count_as_the_user(self):
        for source, expected in (('page', True), ('close_session', True), ('restart', False),
                                 ('agent_run', False), (None, False)):
            self.assertEqual(interrupt_source.by_user({'aborted': 'interrupt', 'interrupt_source': source}), expected)
        self.assertTrue(interrupt_source.by_user({'aborted': 'recall'}))

    def test_device_never_stores_the_raw_agent(self):
        self.assertEqual(interrupt_source.device('Mozilla/5.0 (iPhone; CPU iPhone OS 27_0)'), 'iphone')
        self.assertEqual(interrupt_source.device('Mozilla/5.0 (Macintosh; Intel)'), 'mac')
        self.assertEqual(interrupt_source.device('curl/8'), 'script')
        self.assertEqual(interrupt_source.device(''), 'unknown')


@unittest.skipUnless(shutil.which('node'), 'node required')
class Escape(unittest.TestCase):
    def test_escape_stops_only_when_it_is_meant_for_the_conversation(self):
        composer = (ROOT / 'frontend/app-chat-composer.js').read_text(encoding='utf-8')
        page = (ROOT / 'frontend/app-chat-page.js').read_text(encoding='utf-8')
        escape = re.search(r'\nfunction hsEscape\(.*?\n\}', composer, re.S).group()
        listener = re.search(r'  v\.docKey = \(ev\) => \{.*?\n  \};', page, re.S).group()
        script = escape + r'''
const assert = require('node:assert/strict');
const calls = [];
function hsInterrupt(v, keep, via) { calls.push(via); }
const el = {isConnected: true, style: {}}, inp = {contains: () => false};
const v = {busy: true, el, inp}, pActive = {el};
const document = {removeEventListener() {}};
''' + listener + r'''
const at = tag => ({closest: s => tag && s.split(',').some(x => x.trim() === tag) ? {} : null});
const press = (tag, extra = {}) => {
  calls.length = 0;
  v.docKey({key: 'Escape', target: at(tag), preventDefault() {}, stopPropagation() {}, ...extra});
  return [...calls];
};
assert.deepEqual(press(''), ['escape-page']);
for (const tag of ['input', 'textarea', '[contenteditable="true"]', '.xterm']) assert.deepEqual(press(tag), []);
assert.deepEqual(press('', {keyCode: 229}), []);
assert.deepEqual(press('', {isComposing: true}), []);
calls.length = 0;
hsEscape(v, {keyCode: 229, isComposing: false, preventDefault() {}});
assert.deepEqual(calls, []);
hsEscape(v, {keyCode: 27, isComposing: false, preventDefault() {}});
assert.deepEqual(calls, ['escape']);
'''
        out = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(out.returncode, 0, out.stderr)


if __name__ == '__main__':
    unittest.main()
