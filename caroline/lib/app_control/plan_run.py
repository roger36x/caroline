"""连续执行的推进：用户确认整组后，后端逐步“读页核对 → 执行 → 等结果”。

整组是 operations 里一条 name='plan' 的动作，批准后处于 executing，自身从不派发给宿主；
每一步另建普通动作，沿用原有的派发、回执、超时和暂停规则。推进挂在 _expire 上：子动作无论
因完成、拒绝、暂停、撤销还是超时结束，下一次访问账本都会看到并决定继续或停下。
"""
import json

from . import plan as rules

READ_ATTEMPTS = 4          # 页面还在跳转或目标还没渲染时，最多读这么多次
READ_INPUT = {'include_offscreen': True, 'max_nodes': 2000}
RETRY_READ = {'navigation_pending'}
RETRY_MATCH = {'target_not_found', 'target_disabled'}
MAX_NEW_NODES, MAX_NEW_LINES, MAX_LINE = 60, 40, 200


def _pairs(document):
    return {(str(n.get('role') or '').lower(), str(n.get('name') or '')) for n in document.get('nodes') or []
            if isinstance(n, dict) and n.get('visible') and n.get('name')}


def _lines(document):
    return [line.strip()[:MAX_LINE] for line in str(document.get('text') or '').splitlines() if line.strip()]


def compact(document):
    return {'url': str(document.get('url') or ''), 'title': str(document.get('title') or ''),
            'pairs': sorted(_pairs(document)), 'lines': _lines(document)}


def changes(before, document):
    """执行前后页面的差别。带上新节点编号，助理接着操作时不必再读整页。"""
    old_pairs, old_lines = {tuple(pair) for pair in before.get('pairs') or []}, set(before.get('lines') or [])
    added = [{key: node[key] for key in ('node_id', 'role', 'name', 'states') if node.get(key)}
             for node in document.get('nodes') or [] if isinstance(node, dict) and node.get('visible')
             and node.get('name') and (str(node.get('role') or '').lower(), str(node['name'])) not in old_pairs]
    lines = [line for line in _lines(document) if line not in old_lines]
    return {'url_before': before.get('url', ''), 'url': str(document.get('url') or ''),
            'title': str(document.get('title') or ''),
            'added': added[:MAX_NEW_NODES], 'new_text': lines[:MAX_NEW_LINES],
            'removed_count': len(old_pairs - _pairs(document)),
            'truncated': len(added) > MAX_NEW_NODES or len(lines) > MAX_NEW_LINES or bool(document.get('truncated'))}


class PlanMixin:
    _plan_busy = False

    def _plan_schema(self):
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS plans (
              id TEXT PRIMARY KEY REFERENCES operations(id),
              lease_id TEXT NOT NULL,
              origin TEXT NOT NULL,
              cursor INTEGER NOT NULL DEFAULT 0,
              phase TEXT NOT NULL DEFAULT 'start',
              child_id TEXT NOT NULL DEFAULT '',
              attempts INTEGER NOT NULL DEFAULT 0,
              before_json TEXT NOT NULL DEFAULT '',
              results_json TEXT NOT NULL DEFAULT '[]')""")
            if 'plan_id' not in {row['name'] for row in self.db.execute('PRAGMA table_info(operations)')}:
                self.db.execute("ALTER TABLE operations ADD COLUMN plan_id TEXT NOT NULL DEFAULT ''")

    def _plan_recover(self, now):
        """重启后不续跑：不能确认重启前那一步的效果。"""
        from .runtime import TERMINAL
        rows = self.db.execute("SELECT p.*,o.input_json FROM plans p JOIN operations o ON o.id=p.id "
                               "WHERE o.status='executing'").fetchall()
        for row in rows:
            child = self.db.execute('SELECT * FROM operations WHERE id=?', (row['child_id'],)).fetchone()
            if row['phase'] == 'act' and child and child['status'] in TERMINAL:
                self._record_step(row, json.loads(row['input_json'])['steps'], child)
            self._stop_plan(row['id'], 'runtime_restarted_during_execution', now)

    @staticmethod
    def _step_input(step):
        value = {}
        if 'value' in step:
            value['text' if step['action'] == 'type' else 'value'] = step['value']
        if 'key' in step:
            value['key'] = step['key']
        if 'expect' in step:
            value['wait_for'] = step['expect']
        return value

    def submit_plan(self, lease_id, session_id, steps, expected_version, idempotency_key, anchor=None, intent=''):
        from .runtime import AppControlError, _loads
        from .manifest import action_spec
        try:
            steps = rules.validate(steps)
        except rules.PlanError as exc:
            raise AppControlError(str(exc), 422)
        if not str(intent or '').strip():
            raise AppControlError('必须用 intent 写明这组操作要做什么', 422)
        if not expected_version:
            raise AppControlError('请先 inspect document，并带上 expected_version', 422)
        with self._lock, self.db:
            lease = self._active_lease(lease_id, session_id)
            if lease['app_id'] != 'browser':
                raise AppControlError('连续执行只支持内置浏览器', 409)
            control = self._control_for_existing_adapter('browser')
            for number, step in enumerate(steps, 1):
                spec = action_spec(control, step['action'])
                if not spec:
                    raise AppControlError(f"第 {number} 步：动作未声明 {step['action']}", 404)
                try:      # 确认之前就把参数问题全部报出来，不在执行到一半时才发现
                    self._check_action_input(control, spec, step['action'],
                                             {'node_id': '0:0', **self._step_input(step)}, expected_version)
                except AppControlError as exc:
                    raise AppControlError(f'第 {number} 步：{exc}', exc.code)
            row = self.db.execute('SELECT version,value_json FROM observations WHERE app_id=? AND resource_id=? '
                                  'AND lease_id=?', ('browser', lease['resource_id'], lease_id)).fetchone()
            url = (_loads(row['value_json'], {}) or {}).get('url') if row else ''
            site = rules.origin(url)
            if not site:
                raise AppControlError('请先 inspect document，再提交连续操作', 409)
            steps = [{**step, 'confirm': True} if rules.expected_confirmation(step, url) else step for step in steps]
            # 整组本身不派发，结束时间由各步骤决定；这里的期限只用于满足账本字段。
            op = self._enqueue_admitted(lease_id, session_id, 'act', 'plan', {'steps': steps}, 'external_write',
                                        300000, 'required', expected_version, idempotency_key, approval='always',
                                        anchor=anchor, intent=intent)
            self.db.execute('INSERT OR IGNORE INTO plans(id,lease_id,origin) VALUES(?,?,?)',
                            (op['id'], lease_id, site))
            return op

    def _plan_running(self, lease_id):
        return self.db.execute("SELECT 1 FROM operations WHERE lease_id=? AND name='plan' AND status='executing'",
                               (lease_id,)).fetchone() is not None

    def _advance_plans(self):
        if self._plan_busy:
            return
        self._plan_busy = True
        try:
            for row in self.db.execute("SELECT p.*,o.session_id,o.input_json FROM plans p JOIN operations o "
                                       "ON o.id=p.id WHERE o.status='executing'").fetchall():
                self._advance_plan(row)
        finally:
            self._plan_busy = False

    def _advance_plan(self, row):
        from .runtime import AppControlError, TERMINAL
        child = self.db.execute('SELECT * FROM operations WHERE id=?', (row['child_id'],)).fetchone()
        if child and child['status'] not in TERMINAL:
            return
        now = self.clock()
        try:
            steps = json.loads(row['input_json'])['steps']
            lease = self.db.execute('SELECT status,needs_inspect FROM leases WHERE id=?', (row['lease_id'],)).fetchone()
            if row['phase'] == 'act':
                self._record_step(row, steps, child)
                if child['status'] != 'succeeded':
                    raise rules.PlanStop(child['error'] or child['status'])
            if not lease or lease['status'] != 'active' or (lease['needs_inspect'] and row['phase'] != 'start'):
                raise rules.PlanStop('human_intervention_reinspect_required' if lease and lease['status'] in (
                    'active', 'paused') else 'lease_unavailable')
            if row['phase'] == 'start':
                return self._plan_read(row, 'read', 0)
            if row['phase'] == 'act':
                done = row['cursor'] + 1 == len(steps)
                self.db.execute('UPDATE plans SET cursor=cursor+1 WHERE id=?', (row['id'],))
                return self._plan_read(row, 'final' if done else 'read', 0)
            if child['status'] != 'succeeded':
                if child['error'] in RETRY_READ and row['attempts'] + 1 < READ_ATTEMPTS:
                    return self._plan_read(row, row['phase'], row['attempts'] + 1)
                raise rules.PlanStop(child['error'] or child['status'])
            document = json.loads(child['output_json'])
            if row['phase'] == 'final':
                return self._finish_plan(row, document, child['after_version'], now)
            if not row['before_json']:
                self.db.execute('UPDATE plans SET before_json=? WHERE id=?',
                                (json.dumps(compact(document), ensure_ascii=False), row['id']))
            step = steps[row['cursor']]
            try:
                node = rules.match(step, document, row['origin'])
            except rules.PlanStop as stop:
                if stop.code in RETRY_MATCH and row['attempts'] + 1 < READ_ATTEMPTS:
                    return self._plan_read(row, 'read', row['attempts'] + 1)
                raise
            reason = rules.needs_confirmation(step, node, document.get('url'))
            op = self.act(row['lease_id'], row['session_id'], step['action'],
                          {'node_id': node['node_id'], **self._step_input(step)}, child['after_version'],
                          f"{row['id']}:{row['cursor']}", self._plan_anchor(row['id']),
                          f"第 {row['cursor'] + 1} 步：{step['target']['name']}",
                          plan={'id': row['id'], 'confirm': bool(reason)})
            self.db.execute("UPDATE plans SET phase='act',child_id=?,attempts=0 WHERE id=?", (op['id'], row['id']))
        except rules.PlanStop as stop:
            self._stop_plan(row['id'], stop.code, now)
        except AppControlError as exc:
            self._stop_plan(row['id'], str(exc), now)

    def _plan_anchor(self, plan_id):
        row = self.db.execute('SELECT turn_id,turn_seq,after_part_id,after_part_index FROM operations WHERE id=?',
                              (plan_id,)).fetchone()
        return dict(row)

    def _plan_read(self, row, phase, attempts):
        op = self._enqueue_admitted(row['lease_id'], row['session_id'], 'inspect', 'document', dict(READ_INPUT),
                                    'read_only', 15000, 'keyed', '', '', approval='never',
                                    anchor=self._plan_anchor(row['id']), plan={'id': row['id'], 'confirm': False})
        if attempts:
            self.db.execute('UPDATE operations SET poll_after=? WHERE id=?', (self.clock() + 0.5 * attempts, op['id']))
        self.db.execute('UPDATE plans SET phase=?,child_id=?,attempts=? WHERE id=?',
                        (phase, op['id'], attempts, row['id']))

    def _record_step(self, row, steps, child):
        step, output = steps[row['cursor']], json.loads(child['output_json'] or 'null') or {}
        status = 'done' if child['status'] == 'succeeded' else (
            'executed_unverified' if output.get('action_executed') else
            'unknown' if output.get('execution_uncertain') else 'not_executed')
        results = json.loads(row['results_json']) + [{
            'step': row['cursor'] + 1, 'action': step['action'], 'name': step['target']['name'],
            'status': status, 'operation_id': child['id'], **({'error': child['error']} if child['error'] else {})}]
        self.db.execute('UPDATE plans SET results_json=? WHERE id=?',
                        (json.dumps(results, ensure_ascii=False), row['id']))

    def _plan_output(self, plan_id):
        row = self.db.execute('SELECT p.results_json,p.before_json,o.input_json FROM plans p JOIN operations o '
                              'ON o.id=p.id WHERE p.id=?', (plan_id,)).fetchone()
        results = json.loads(row['results_json'])
        return row, {'steps': results, 'total': len(json.loads(row['input_json'])['steps']),
                     'completed': sum(result['status'] == 'done' for result in results)}

    def _finish_plan(self, row, document, version, now):
        stored, output = self._plan_output(row['id'])
        output['changes'] = changes(json.loads(stored['before_json'] or '{}'), document)
        output['observation_version'] = version
        self._close_plan(row['id'], 'succeeded', '', output, version, now)

    def _stop_plan(self, plan_id, code, now):
        """停在这里。未派发的子动作一并取消；已执行的如实列出，不重做。"""
        self.db.execute("UPDATE operations SET status='cancelled',error='plan_stopped',"
                        "approval_state=CASE WHEN approval_state='pending' THEN 'cancelled' ELSE approval_state END,"
                        "updated_at=?,finished_at=? WHERE plan_id=? AND wait_json='' "
                        "AND status IN ('queued','waiting_user')", (now, now, plan_id))
        _stored, output = self._plan_output(plan_id)
        output.update(stopped_at=min(output['completed'] + 1, output['total']), requires_reinspect=True)
        if any(result['status'] == 'unknown' for result in output['steps']) or (
                code == 'runtime_restarted_during_execution'):
            output.update(execution_uncertain=True, outcome='unknown')
        self._close_plan(plan_id, 'failed', code, output, '', now)

    def _close_plan(self, plan_id, status, error, output, version, now):
        self.db.execute("UPDATE operations SET status=?,error=?,output_json=?,after_version=?,updated_at=?,"
                        "finished_at=? WHERE id=? AND status='executing'",
                        (status, error, json.dumps(output, ensure_ascii=False), version, now, now, plan_id))
        row = self.db.execute('SELECT app_id,resource_id,lease_id FROM operations WHERE id=?', (plan_id,)).fetchone()
        self._event('action_completed' if status == 'succeeded' else 'failed', row['app_id'], row['resource_id'],
                    row['lease_id'], plan_id, {'status': status, 'error': error, 'completed': output['completed']})
