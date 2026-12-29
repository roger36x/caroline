"""连续执行的推进；仅临时 Runtime 与模拟宿主，不打开网页。"""
import json
import os
import unittest

from test_app_control_browser_ac import APPS, Base
from app_control.runtime import AppControlError, AppControlRuntime

URL = 'https://demo.test/list'


def node(i, name, role='button', **extra):
    return {'node_id': f'1:{i}', 'role': role, 'name': name, 'visible': True, 'states': {}, **extra}


def step(name, action='click', role='button', **extra):
    return {'action': action, 'target': {'role': role, 'name': name},
            **({'expect': {'text': 'ok'}} if action in ('click', 'press') else {}), **extra}


FORM = [node(1, '编辑'), node(2, '名称', 'textbox'), node(3, '下一步'), node(4, '提交')]


class PlanRun(Base):
    def setUp(self):
        super().setUp()
        self.page = {'url': URL, 'title': '列表', 'nodes': list(FORM), 'text': '第一行', 'truncated': False}
        self.version, self.sent = 7, []
        self.run_op(self.rt.inspect(self.lease, 's1'), output=self.doc(), version='1:7')

    def doc(self):
        return {'schema': 'desk.browser.document/v1', 'observation_version': f'1:{self.version}', **self.page,
                'approval_guard': {'token': 'proof', 'version': f'1:{self.version}'}}

    def submit(self, *steps, key='once', approve=True):
        op = self.rt.submit_plan(self.lease, 's1', list(steps), f'1:{self.version}', key, intent='改名称')
        if approve:
            self.rt.approve(op['id'], True, 'ui_user')
        return op['id']

    def host(self, limit=60, fail=None, on_act=None):
        """模拟宿主：读页返回当前页面，动作立即成功，等待条件立即满足。"""
        idle = 0
        for _ in range(limit):
            self.now[0] += 1
            op = self.rt.next_operation('browser')
            if not op:
                idle += 1               # 重读之间有间隔，连续几次没活才算停下
                if idle == 3:
                    return
                continue
            idle = 0
            if op['kind'] == 'inspect':
                self.version += 1
                self.rt.complete(op['id'], True, self.doc(), '', f'1:{self.version}', op.get('dispatch_id', ''))
                continue
            if op['name'] == 'wait':
                ok = fail != 'expect'
                self.rt.complete(op['id'], ok, {}, '' if ok else 'wait_timeout', f'1:{self.version}', op['dispatch_id'])
                continue
            self.sent.append((op['name'], op['input']['node_id'], '_approval_guard' in op['input']))
            if on_act:
                on_act(op)
            self.version += 1
            ok = fail != op['name']
            self.rt.complete(op['id'], ok, {'action_executed': ok, 'approval_revalidated': True},
                             '' if ok else 'element_occluded', f'1:{self.version}', op.get('dispatch_id', ''))
        self.fail('没有停下来')

    def result(self, plan_id):
        op = self.rt.get_operation(plan_id, 's1')
        return op['status'], op['error'], [row['status'] for row in op['output']['steps']]

    def test_one_confirmation_runs_every_listed_step(self):
        plan_id = self.submit(step('编辑'), step('名称', 'fill', 'textbox', value='新名'), step('下一步'), approve=False)
        self.host()
        self.assertEqual(self.sent, [])                     # 确认之前什么都不做
        card, = self.rt.pending_all()
        self.assertEqual((card['id'], [bool(row.get('confirm')) for row in card['input']['steps']]),
                         (plan_id, [False] * 3))
        self.rt.approve(plan_id, True, 'ui_user')
        self.assertEqual(self.rt.get_operation(plan_id)['next_step'], 'wait_operation')
        self.host(on_act=lambda op: op['name'] == 'click' and self.page.update(
            nodes=FORM + [node(9, '新弹窗', 'dialog')], text='第一行\n已打开'))
        self.assertEqual(self.sent, [('click', '1:1', False), ('fill', '1:2', False), ('click', '1:3', False)])
        self.assertEqual(self.result(plan_id), ('succeeded', '', ['done'] * 3))
        op = self.rt.receipt(plan_id, 's1')
        self.assertEqual([row['name'] for row in op['output']['changes']['added']], ['新弹窗'])
        self.assertEqual(op['output']['changes']['new_text'], ['已打开'])
        # 返回的版本可直接用于下一次操作，不必重新读整页。
        self.assertEqual(self.rt.act(self.lease, 's1', 'fill', {'node_id': '1:2', 'value': 'x'},
                                     op['output']['observation_version'])['status'], 'queued')
        # 账本里只多一条审批，各步仍可追溯到这次确认。
        self.assertEqual([row['id'] for row in self.rt.approval_history()], [plan_id])
        rows = self.rt.db.execute("SELECT approval_state FROM operations WHERE plan_id=? AND name='click'", (plan_id,))
        self.assertEqual({row[0] for row in rows}, {'approved:plan'})

    def test_same_key_never_runs_twice(self):
        plan_id = self.submit(step('编辑'), step('下一步'))
        self.host()
        again = self.rt.submit_plan(self.lease, 's1', [step('编辑'), step('下一步')], f'1:{self.version}', 'once',
                                    intent='改名称')
        self.assertEqual((again['id'], again['status']), (plan_id, 'succeeded'))
        self.host()
        self.assertEqual(len(self.sent), 2)

    def test_risky_step_waits_for_its_own_confirmation(self):
        plan_id = self.submit(step('编辑'), step('提交'), step('下一步'))
        marks = [bool(row.get('confirm')) for row in self.rt.get_operation(plan_id)['input']['steps']]
        self.assertEqual(marks, [False, True, False])       # 卡片上提前标出会再问一次的步骤
        self.host()
        self.assertEqual(self.sent, [('click', '1:1', False)])
        pending, = self.rt.pending_all()
        self.assertEqual((pending['name'], pending['intent']), ('click', '第 2 步：提交'))
        self.rt.approve(pending['id'], True, 'ui_user')
        self.host()
        self.assertEqual(self.sent[1:], [('click', '1:4', True), ('click', '1:3', False)])   # 单独确认仍做整页比对
        self.assertEqual(self.result(plan_id)[0], 'succeeded')

    def test_rejecting_or_ignoring_a_risky_step_stops_the_rest(self):
        for decide, error in ((True, 'user_rejected'), (False, 'approval_timeout')):
            plan_id = self.submit(step('编辑'), step('提交'), step('下一步'), key=error)
            self.host()
            pending, = self.rt.pending_all()
            if decide:
                self.rt.approve(pending['id'], False, 'ui_user')
            else:
                self.now[0] += 3600
            status = self.rt.get_operation(plan_id)
            self.assertEqual((status['status'], status['error']), ('failed', error))
            self.assertEqual([row['status'] for row in status['output']['steps']], ['done', 'not_executed'])
            self.sent.clear()
            if decide:
                self.host()
                self.assertEqual(self.sent, [])

    def test_rejected_group_does_nothing(self):
        plan_id = self.submit(step('编辑'), step('下一步'), approve=False)
        self.rt.approve(plan_id, False, 'ui_user')
        self.host()
        self.assertEqual((self.rt.get_operation(plan_id)['status'], self.sent), ('rejected', []))

    def test_missing_target_is_retried_then_stops_without_guessing(self):
        plan_id = self.submit(step('编辑'), step('不存在'), step('下一步'))
        self.host()
        self.assertEqual(self.result(plan_id), ('failed', 'target_not_found', ['done']))
        output = self.rt.get_operation(plan_id)['output']
        self.assertEqual((output['completed'], output['stopped_at'], output['requires_reinspect']), (1, 2, True))
        self.assertEqual(len(self.sent), 1)

    def test_late_target_is_found_on_a_later_read(self):
        late, self.page['nodes'] = self.page['nodes'], FORM[:1]
        plan_id = self.submit(step('编辑'), step('下一步'))
        reads = []
        original = self.doc

        def doc():
            reads.append(1)
            if len(reads) == 3:
                self.page['nodes'] = late
            return original()
        self.doc = doc
        self.host()
        self.assertEqual(self.result(plan_id)[0], 'succeeded')

    def test_failed_step_or_missing_result_stops(self):
        for fail, step_status, error in (('click', 'not_executed', 'element_occluded'),
                                         ('expect', 'executed_unverified', 'postcondition_timeout')):
            plan_id = self.submit(step('编辑'), step('下一步'), key=fail)
            self.host(fail=fail)
            self.now[0] += 20
            self.assertEqual(self.result(plan_id), ('failed', error, [step_status]))
            self.run_op(self.rt.inspect(self.lease, 's1'), output=self.doc(), version=f'1:{self.version}')

    def test_leaving_the_site_stops(self):
        plan_id = self.submit(step('编辑'), step('下一步'))
        self.host(on_act=lambda op: self.page.update(url='https://other.test/'))
        self.assertEqual(self.result(plan_id), ('failed', 'origin_changed', ['done']))

    def test_user_touching_the_page_stops_the_group(self):
        plan_id = self.submit(step('编辑'), step('下一步'))
        self.host(on_act=lambda op: self.rt.pause(self.lease))
        self.assertEqual(self.rt.get_operation(plan_id)['status'], 'failed')
        self.rt.resume(self.lease)
        self.host()
        self.assertEqual(len(self.sent), 1)                 # 交还后也不接着点

    def test_revoking_the_tab_stops_the_group(self):
        plan_id = self.submit(step('编辑'), step('下一步'))
        self.rt.revoke(self.lease)
        self.host()
        self.assertEqual((self.rt.get_operation(plan_id)['status'], self.sent), ('failed', []))

    def test_agent_cannot_interleave_or_escape_its_session(self):
        self.submit(step('编辑'), step('下一步'))
        for call in (lambda: self.rt.inspect(self.lease, 's1'),
                     lambda: self.rt.act(self.lease, 's1', 'fill', {'node_id': '1:2', 'value': 'x'})):
            with self.assertRaisesRegex(AppControlError, 'plan_in_progress'):
                call()
        with self.assertRaises(AppControlError):
            self.rt.act(self.lease, 's1', 'plan', {'steps': []}, idempotency_key='x')
        with self.assertRaises(AppControlError):
            self.rt.submit_plan(self.lease, 'other', [step('编辑'), step('下一步')], '1:7', 'k', intent='x')

    def test_bad_requests_are_refused_before_asking_the_user(self):
        good = [step('编辑'), step('下一步')]
        for steps, version, intent in ((good[:1], '1:7', 'x'), (good, '', 'x'), (good, '1:7', ' '), (good, '1:6', 'x'),
                                       ([step('编辑', expect={'state': 'nope', 'text': 'x'}), good[1]], '1:7', 'x')):
            with self.assertRaises(AppControlError):
                self.rt.submit_plan(self.lease, 's1', steps, version, 'bad', intent=intent)
        self.assertEqual(self.rt.pending_all(), [])

    def test_restart_never_resumes_a_group(self):
        plan_id = self.submit(step('编辑'), step('下一步'))
        self.now[0] += 1
        read = self.rt.next_operation('browser')
        self.rt.complete(read['id'], True, self.doc(), '', '1:8')
        self.assertEqual(self.rt.next_operation('browser')['name'], 'click')    # 已交给网页，结果未知
        self.rt.close()
        self.rt = AppControlRuntime(os.path.join(self.tmp.name, 'rt.sqlite3'), apps_provider=lambda: APPS,
                                    clock=lambda: self.now[0], evidence_dir=os.path.join(self.tmp.name, 'ev'))
        op = self.rt.get_operation(plan_id)
        self.assertEqual((op['status'], op['next_step']), ('failed', 'verify_outcome_do_not_replay'))
        self.assertEqual(op['output']['steps'][0]['status'], 'unknown')
        self.assertIsNone(self.rt.next_operation('browser'))


class PlanEntry(unittest.TestCase):
    """接口与命令行：身份校验沿用 act，命令行只回结果。"""

    def test_api_requires_the_session_and_returns_the_pending_group(self):
        import test_app_control_api as http
        case = http.ApiBoundary('test_session_capability_is_stable_scoped_and_revocable')
        case.setUp()
        self.addCleanup(case.tearDown)
        case.rt.apps_provider = lambda: APPS
        case.rt.offer('browser', 'tab', 'win', session_id='s1')
        lease = case.rt.claim('s1', 'browser', 'tab')['id']
        op = case.rt.inspect(lease, 's1')
        sent = case.rt.next_operation('browser')
        case.rt.complete(op['id'], True, {'schema': 'desk.browser.document/v1', 'observation_version': '1:7', 'url': URL,
                                          'title': '', 'nodes': FORM, 'text': '', 'truncated': False},
                         '', '1:7', sent.get('dispatch_id', ''))
        body = {'session_id': 's1', 'lease_id': lease, 'steps': [step('编辑'), step('提交')],
                'expected_version': '1:7', 'idempotency_key': 'k', 'intent': '改名称'}
        path = http.api.PREFIX + '/plan'
        self.assertEqual(case.call(path, 'POST', body, session_capability='wrong')[0], 403)
        code, result = case.call(path, 'POST', body)
        self.assertEqual((code, result['status'], result['name']), (202, 'waiting_user', 'plan'))
        self.assertEqual(case.call(path, 'POST', {**body, 'steps': [step('编辑')], 'idempotency_key': 'k2'})[0], 422)

    def test_cli_reads_steps_from_stdin_and_prints_only_the_outcome(self):
        import contextlib
        import io
        import runpy
        import sys
        from unittest import mock
        cli = runpy.run_path(os.path.join(os.path.dirname(__file__), '..', 'bin', 'app-control'))
        steps, sent, out = [step('编辑'), step('提交')], [], io.StringIO()

        def request(path, body=None, *args, **kwargs):
            sent.append((path, body))
            return {'id': 'p1', 'status': 'succeeded', 'input': {'steps': steps}, 'output': {'completed': 2}}
        argv = ['app-control', '--lease', 'l1', 'run', '-', '--expected-version', '1:7', '--idempotency-key', 'k',
                '--intent', '改名称']
        with mock.patch.dict(cli['main'].__globals__, request=request, session_id=lambda args: 's1',
                             lease=lambda args: 'l1'), mock.patch.object(sys, 'argv', argv), \
                mock.patch.object(sys, 'stdin', io.StringIO(json.dumps(steps))), contextlib.redirect_stdout(out):
            cli['main']()
        self.assertEqual((sent[0][0], sent[0][1]['steps']), ('/workbench/app-control/plan', steps))
        self.assertIn('completed', out.getvalue())
        self.assertNotIn('编辑', out.getvalue())


if __name__ == '__main__':
    unittest.main()
