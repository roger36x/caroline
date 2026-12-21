"""Offline-only workbench pilot. No remote management, native profiles or real keys.

The only destinations are two servers owned by this backend generation. Each
relaunch replaces the ports and in-memory fixture credentials before admission.
An old workbench row stays marked offline even if its routing store disappears.
"""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import threading
import uuid

from model_services import PilotRoutes, SelectionConflict

MODEL = 'caroline-local-demo'
ACCOUNTS = ('A', 'B')
PREFIX = 'adp_lab_'


def managed(sid):
    return isinstance(sid, str) and sid.startswith(PREFIX)


class _Fixture(BaseHTTPRequestHandler):
    # Never log paths, headers, prompts or request parsing failures.
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def do_POST(self):
        if (self.path != '/v1/responses' or not self.server.active
                or not secrets.compare_digest(self.headers.get('Authorization', '').encode(),
                                              ('Bearer ' + self.server.marker).encode())):
            self.send_error(403)
            return
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 4 * 1024 * 1024:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict) or body.get('model') != MODEL:
                raise ValueError
        except (ValueError, RecursionError):
            self.send_error(400)
            return
        # One fixed, tool-free response. Nothing supplied by the caller is echoed.
        text = '模拟连接 ' + self.server.account + ' 已收到消息。仅在本机验证路由，未调用在线模型。'
        message = {'id': 'msg_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant',
                   'status': 'completed', 'content': [{'type': 'output_text', 'text': text, 'annotations': []}]}
        response = {'id': 'resp_' + uuid.uuid4().hex, 'object': 'response', 'model': MODEL,
                    'status': 'completed', 'output': [message]}
        events = [{'type': 'response.created', 'response': {**response, 'output': [], 'status': 'in_progress'}},
                  {'type': 'response.output_item.added', 'item': message, 'output_index': 0},
                  {'type': 'response.output_item.done', 'item': message, 'output_index': 0},
                  {'type': 'response.completed', 'response': response}]
        raw = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n' for e in events).encode()
        self.server.requests += 1
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class LabRoutes(PilotRoutes):
    """Two fixed accounts. The UI cannot supply a URL, port or a model ID."""
    def __init__(self, root):
        self.servers = {}
        self.running = False
        super().__init__(root, fixture_credential=self._credential)
        try:
            for alias in ACCOUNTS:
                server = ThreadingHTTPServer(('127.0.0.1', 0), _Fixture)
                server.marker = secrets.token_hex(32)
                server.account, server.requests, server.active = alias, 0, False
                threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
                self.servers[alias] = server
            with self.transaction() as db:
                db.execute('CREATE TABLE IF NOT EXISTS lab_paused(alias TEXT PRIMARY KEY)')
                for alias, server in self.servers.items():
                    existing = db.execute('SELECT * FROM routes WHERE alias=?', (alias,)).fetchone()
                    if existing is None:
                        db.execute('INSERT INTO routes(route_id,connection_id,alias,model,route_epoch,'
                                   'port,enabled,engine,protocol,billing) VALUES (?,?,?,?,1,?,1,\'codex\',\'responses\',\'api\')',
                                   (uuid.uuid4().hex, uuid.uuid4().hex, alias, MODEL, server.server_port))
                    else:
                        db.execute('UPDATE routes SET port=? WHERE alias=?', (server.server_port, alias))
                    server.active = not db.execute('SELECT 1 FROM lab_paused WHERE alias=?', (alias,)).fetchone()
                if not db.execute('SELECT 1 FROM defaults WHERE engine=?', ('codex',)).fetchone():
                    db.execute("INSERT INTO defaults SELECT 'codex', route_id, route_epoch FROM routes WHERE alias='A'")
            self.accounts = {r.alias: r for r in self.catalog()}
            if set(self.accounts) != set(ACCOUNTS) or any(r.model != MODEL or not all(
                    re.fullmatch('[0-9a-f]{32}', k) for k in (r.connection_id, r.route_id))
                    for r in self.accounts.values()):
                raise SelectionConflict('模拟连接数据异常')
            self.running = True
        except BaseException:
            self.close()
            raise

    def _credential(self, cid):
        for alias, route in self.accounts.items():
            if route.connection_id == cid and self.running and self.servers[alias].active:
                return self.servers[alias].marker
        raise SelectionConflict('模拟连接不可用')

    def check(self, selection):
        port = super().check(selection)
        route = selection.route
        server = self.servers.get(route.alias)
        if (not self.running or not server or not server.active or port != server.server_port
                or self.accounts.get(route.alias) != route):
            raise SelectionConflict('模拟连接已暂停或目标已变更')
        return port

    def default(self):
        with self.transaction() as db:
            row = db.execute('SELECT routes.* FROM routes JOIN defaults USING(route_id,route_epoch) '
                             "WHERE engine='codex'").fetchone()
            route = self._route(row)
        if self.accounts.get(route.alias) != route:
            raise SelectionConflict('模拟默认值不可用')
        return route

    def pause(self, alias, paused):
        with self.transaction() as db:
            if paused:
                db.execute('INSERT OR IGNORE INTO lab_paused VALUES (?)', (alias,))
            else:
                db.execute('DELETE FROM lab_paused WHERE alias=?', (alias,))
            bindings = db.execute('SELECT binding_id FROM selections WHERE route_id=?',
                                  (self.accounts[alias].route_id,)).fetchall()
        self.servers[alias].active = not paused
        if paused:
            from codex_appserver import evict_session
            for row in bindings:
                evict_session('shepherd:' + row[0])

    def close(self):
        self.running = False
        for server in self.servers.values():
            server.active = False
            server.shutdown()
            server.server_close()


class Lab:
    """One instance per native backend. No operation is reachable by HTTP."""
    def __init__(self, adapter):
        self.adapter = adapter
        self.root = Path(adapter.data_home) / 'model-lab'
        self.routes = LabRoutes(self.root)
        self.lock = threading.RLock()
        self.previews = {}
        adapter.model_lab = self

    def close(self):
        self.routes.close()

    def describe(self, sid):
        selected = self.routes.selected(sid)
        if not selected or self.routes.accounts.get(selected.route.alias) != selected.route:
            raise SelectionConflict('找不到该模拟会话的连接')
        alias = selected.route.alias
        return {'account': alias, 'revision': selected.revision,
                'paused': not self.routes.servers[alias].active,
                'pending': bool(self.routes.pending_change(sid))}

    def _snapshot(self):
        return {'default': self.routes.default().alias,
                'paused': [a for a in ACCOUNTS if not self.routes.servers[a].active]}

    @contextmanager
    def _idle(self, sid):
        ad = self.adapter
        with ad._lock:
            guard = ad._turn_locks.setdefault(sid, threading.Lock())
        if not guard.acquire(blocking=False):
            raise SelectionConflict('等待当前回合结束')
        try:
            if sid not in ad.index or ad.requests.blocking(sid):
                raise SelectionConflict('存在未决回合或会话已删除')
            yield
        finally:
            guard.release()

    def command(self, body):
        with self.lock:
            return self._command(body)

    def _command(self, body):
        ad, db = self.adapter, self.routes
        op = body.get('action')
        alias = body.get('account')
        if op == 'status':
            return self._snapshot()
        if op in ('default', 'pause', 'resume', 'create'):
            if alias not in ACCOUNTS:
                raise SelectionConflict('无效的模拟账号')
            if op == 'create':
                if not db.servers[alias].active:
                    raise SelectionConflict('模拟账号已暂停')
                row = ad.create_session(opts={'active_engine': 'codex'}, _lab_route=db.accounts[alias])
                return {'sid': row['id'], **self.describe(row['id'])}
            if op == 'default':
                if not db.servers[alias].active:
                    raise SelectionConflict('模拟账号已暂停')
                db.set_default(db.accounts[alias])
            else:
                db.pause(alias, op == 'pause')
            return self._snapshot()
        sid = body.get('sid')
        if not managed(sid) or sid not in ad.index:
            raise SelectionConflict('仅限独立模拟会话')
        if op == 'restore':
            return self.describe(sid)
        selected = db.selected(sid)
        if (not selected or type(body.get('revision')) is not int or body['revision'] != selected.revision):
            raise SelectionConflict('模型选择已变更')
        if op == 'send':
            rid = body.get('request')
            text = body.get('text')
            if (not isinstance(rid, str) or not re.fullmatch(r'prompt_[a-z0-9_]{4,110}', rid)
                    or not isinstance(text, str) or not text.strip() or text.strip().startswith('/')
                    or len(text.encode('utf-8')) > 16384):
                raise SelectionConflict('仅限 16 KiB 以内的普通文本')
            receipt = ad.prompt_async(sid, text, client_request_id=rid, _lab_dispatch=db.dispatch(selected))
            if receipt.get('status') in ('rejected', 'cancelled', 'not_found'):
                raise SelectionConflict('请求未接受')
            return {'accepted': True}
        with self._idle(sid):
            if op == 'cancel':
                pending = db.pending_change(sid)
                if not pending or body.get('operation') != pending:
                    raise SelectionConflict('操作已过期')
                db.cancel_change(sid, pending)
                self.previews.pop(sid, None)
            elif op == 'preview':
                pending = db.pending_change(sid)
                if pending:
                    return {'operation': pending, 'stale': True}
                if alias not in ACCOUNTS or not db.servers[alias].active:
                    raise SelectionConflict('目标已暂停')
                preview = db.request_change(ad.service.coordinator, selected, db.accounts[alias])
                self.previews[sid] = preview
                return {'operation': preview.operation_id, 'through': preview.through,
                        'source': selected.route.alias, 'account': alias}
            elif op == 'confirm':
                preview = self.previews.get(sid)
                if (not preview or preview.operation_id != body.get('operation')
                        or not db.servers[preview.target.alias].active):
                    raise SelectionConflict('请核对切换状态')
                db.confirm_change(ad.service.coordinator, preview)
                self.previews.pop(sid, None)
            else:
                raise SelectionConflict('未知操作')
        return self.describe(sid)


class LabChannel:
    """Single-purpose local protocol; not the read-only configuration checker."""
    def __init__(self, identity):
        from app_control.capability import peer_pid
        self.peer_pid = peer_pid
        self.generation = identity.LAUNCH_GENERATION
        self.parent = identity.HOST_PID
        if (self.parent <= 1 or self.parent != os.getppid() or not identity.facts()['supervised']
                or str(uuid.UUID(self.generation)) != self.generation):
            raise ValueError('invalid owner')
        self.lab = None
        self.seen = set()
        self.path = Path('/tmp') / ('caroline-lab-' + self.generation) / 'commands'
        self.path.parent.mkdir(mode=0o700)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.set_inheritable(False)
        try:
            self.sock.bind(str(self.path))
            self.sock.settimeout(0.5)
            self.sock.listen(4)
        except BaseException:
            self.sock.close()
            raise
        self.thread = threading.Thread(target=self.serve, name='offline-model-lab', daemon=True)
        self.thread.start()

    def close(self):
        self.sock.close()
        self.thread.join(3)
        if self.lab:
            self.lab.close()
        self.path.unlink(missing_ok=True)
        self.path.parent.rmdir()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with conn:
                try:
                    self.answer(conn)
                except Exception as exc:
                    # Transport loss is an unknown outcome, never a reason to retry.
                    print('model lab: transport failed:', type(exc).__name__)

    def answer(self, conn):
        if self.peer_pid(conn) != self.parent or os.getppid() != self.parent:
            return
        conn.settimeout(4)
        with conn.makefile('rb') as stream:
            raw = stream.readline(100001)
        if len(raw) > 100000 or not raw.endswith(b'\n'):
            return
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get('generation') != self.generation:
            return
        nonce = data.get('nonce')
        if (not isinstance(nonce, str) or not re.fullmatch(r'[a-f0-9-]{36}', nonce)
                or nonce in self.seen or len(self.seen) >= 100000):
            return
        self.seen.add(nonce)
        reply = {'generation': self.generation, 'nonce': nonce}
        try:
            from engine import _shepherd
            if self.lab is None:
                self.lab = Lab(_shepherd())
            reply['result'] = self.lab.command(data)
        except SelectionConflict:
            reply['error'] = 'conflict'
        except Exception as exc:
            print('model lab: command failed:', type(exc).__name__)
            reply['error'] = 'unknown'
        conn.sendall(json.dumps(reply).encode() + b'\n')
