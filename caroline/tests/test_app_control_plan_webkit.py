"""连续执行贯通验证：真实 Runtime + 真实页面适配器 + 原生鼠标事件；只用本地合成页面。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

import pytest
from test_app_control_browser_ac import APPS
from app_control.runtime import AppControlRuntime

ROOT = Path(__file__).resolve().parents[2]
PAGE = '''<!doctype html><meta charset=utf-8><title>实例</title><body>
<p id=clock></p><button onclick="openForm()">编辑</button><button>删除</button><button>详情</button><button>详情</button>
<div id=box></div><script>
setInterval(() => { clock.textContent = '已运行 ' + performance.now(); }, 100);
function openForm() { setTimeout(() => { box.innerHTML = `<div role=dialog aria-label="编辑实例">
  <label>名称 <input id=name></label><label><input type=checkbox id=agree> 同步到备份</label>
  <button onclick="next()">下一步</button></div>`; }, 400); }
function next() { box.innerHTML = '<p>确认信息：' + document.getElementById('name').value
  + '</p><button onclick="saved = (window.saved || 0) + 1; box.innerHTML = \\'<p>已保存</p>\\'">保存</button>'; }
</script>'''


def step(action, role, name, **extra):
    return {'action': action, 'target': {'role': role, 'name': name}, **extra}


OPEN = step('click', 'button', '编辑', expect={'selector': '[role=dialog]', 'state': 'visible'})
FILL = step('fill', 'textbox', '名称', value='demo')
NEXT = step('click', 'button', '下一步', expect={'text': '确认信息：demo'})
SAVE = step('click', 'button', '保存', expect={'text': '已保存'})


@unittest.skipUnless(sys.platform == 'darwin' and os.environ.get('DESK_WEBKIT_TESTS') == '1', '需显式启用 WebKit 测试')
@pytest.mark.desktop
class PlanOnRealPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='plan-fixture-')
        cls.addClassCleanup(cls.build.cleanup)
        cls.binary = str(Path(cls.build.name) / 'plan')
        cls.page = Path(cls.build.name) / 'page.html'
        cls.page.write_text(PAGE, encoding='utf-8')
        subprocess.run(['swiftc', str(Path(__file__).parent / 'fixtures/app_control_plan_webkit.swift'), '-o', cls.binary],
                       check=True, capture_output=True, text=True, timeout=120)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = AppControlRuntime(str(Path(tmp.name) / 'r.sqlite3'), apps_provider=lambda: APPS)
        self.addCleanup(self.rt.close)
        self.host = subprocess.Popen([self.binary, str(ROOT / 'desktop/shared/js/app-control-dom.js'), str(self.page)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')
        self.addCleanup(lambda: (self.host.kill(), self.host.wait(), self.host.stdin.close(), self.host.stdout.close()))
        self.assertTrue(json.loads(self.host.stdout.readline())['ready'])
        self.rt.offer('browser', 'tab', 'win', session_id='s1')
        self.lease = self.rt.claim('s1', 'browser', 'tab')['id']
        op = self.rt.inspect(self.lease, 's1')
        self.pump(lambda: self.rt.get_operation(op['id'])['status'] == 'succeeded')
        self.version = self.rt.get_operation(op['id'])['after_version']

    def send(self, row):
        self.host.stdin.write(json.dumps(row) + '\n')
        self.host.stdin.flush()
        return json.loads(self.host.stdout.readline())

    def js(self, code):
        return self.send({'eval': code})['value']

    def pump(self, done, seconds=20):
        """照正式宿主的顺序领取并执行，直到 done() 为真。"""
        deadline = time.monotonic() + seconds
        while not done():
            self.assertLess(time.monotonic(), deadline, '没有在时限内结束')
            op = self.rt.next_operation('browser')
            if not op:
                time.sleep(.02)
                continue
            name, value = op['name'], op['input']
            if name in ('click', 'check', 'uncheck'):
                ready = self.send({'command': {'kind': 'act', 'name': 'prepare_pointer',
                                               'input': {**value, 'pointer_action': name}}})
                row = ready
                if ready.get('ok') and not ready['output'].get('skip'):
                    before = ready['output']
                    self.send({'x': before['x'], 'y': before['y']})
                    row = self.send({'command': {'kind': 'act', 'name': 'settle', 'input': {
                        **value, 'before_rev': before['rev'], 'before_url': before['url'], 'action': name,
                        'approval_revalidated': before.get('approval_revalidated', False),
                        **({'desired_checked': name == 'check'} if name != 'click' else {})}}})
            else:
                row = self.send({'command': {'kind': op['kind'], 'name': name, 'input': value}})
            self.rt.complete(op['id'], bool(row.get('ok')), row.get('output'), row.get('error', ''),
                             row.get('observation_version', ''), op.get('dispatch_id', ''))

    def run_plan(self, *steps, until=('succeeded', 'failed')):
        op = self.rt.submit_plan(self.lease, 's1', list(steps), self.version, 'once', intent='改名称')
        self.rt.approve(op['id'], True, 'ui_user')
        self.pump(lambda: self.rt.get_operation(op['id'])['status'] in until or self.rt.pending_all())
        return self.rt.get_operation(op['id'], 's1')

    def test_steps_run_while_the_page_keeps_changing(self):
        started = time.monotonic()
        op = self.run_plan(OPEN, FILL, step('check', 'checkbox', '同步到备份'), NEXT)
        self.assertEqual((op['status'], op['error']), ('succeeded', ''), op['output'])
        self.assertLess(time.monotonic() - started, 12)
        self.assertEqual([row['status'] for row in op['output']['steps']], ['done'] * 4)
        added = {row['name']: row for row in op['output']['changes']['added']}
        self.assertIn('保存', added)
        self.assertTrue(any('确认信息：demo' in line for line in op['output']['changes']['new_text']))
        # 结果里的编号和版本可直接用于下一步，不必再读页。
        last = self.rt.act(self.lease, 's1', 'click', {'node_id': added['保存']['node_id']},
                           op['output']['observation_version'], 'save', intent='保存')
        self.assertEqual(last['status'], 'waiting_user')

    def test_submitting_step_is_not_run_before_its_own_confirmation(self):
        op = self.run_plan(OPEN, FILL, NEXT, SAVE)
        self.assertEqual(op['status'], 'executing')
        waiting, = self.rt.pending_all()
        self.assertEqual(waiting['name'], 'click')
        self.assertIsNone(self.js('window.saved || null'))
        self.js('clearInterval(1)')          # 单独确认仍做整页比对，合成页面先停下跳动的内容
        self.rt.approve(waiting['id'], False, 'ui_user')
        self.pump(lambda: self.rt.get_operation(op['id'])['status'] == 'failed')
        op = self.rt.get_operation(op['id'], 's1')
        self.assertEqual([row['status'] for row in op['output']['steps']], ['done'] * 3 + ['not_executed'])
        self.assertIsNone(self.js('window.saved || null'))

    def test_duplicate_names_stop_before_anything_is_clicked(self):
        op = self.run_plan(step('click', 'button', '详情', expect={'text': 'x'}), OPEN)
        self.assertEqual((op['status'], op['error'], op['output']['steps']), ('failed', 'target_ambiguous', []))
        self.assertEqual(self.js('box.innerHTML'), '')


if __name__ == '__main__':
    unittest.main()
