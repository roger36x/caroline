"""App Control Agent transport 的内核进程身份闭环。"""
import http.server
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LIB = os.path.join(ROOT, "caroline", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
if "deskcfg" not in sys.modules:
    sys.argv = ["test", os.path.join(ROOT, "frontend"), "0", "0", tempfile.mkdtemp()]

from app_control.capability import (issue, peer_pid, register_process, revoke, verify)

CLI = os.path.join(ROOT, "caroline", "bin", "app-control")
MCP = os.path.join(ROOT, "caroline", "bin", "app-control-mcp")


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send_json(self, value, code=200):
        payload = json.dumps(value).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.server.registered.wait(2)
        if getattr(self.server, 'routes', None):
            self.app_control_peer_pid = peer_pid(self.request)
            url = urllib.parse.urlsplit(self.path)
            return self.server.routes(self, url.path, url.query, self.command)
        allowed = verify(self.server.session_id,
                         self.headers.get("X-Desk-App-Control-Session", ""),
                         peer_pid(self.request))
        payload = json.dumps({"ok": allowed}).encode()
        self.send_response(200 if allowed else 403)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_POST = do_GET

    def log_message(self, *_args):
        pass


class _Server(getattr(socketserver, 'ThreadingUnixStreamServer', socketserver.ThreadingTCPServer)):
    daemon_threads = True


@unittest.skipIf(os.name == 'nt', 'Unix socket 内核身份契约；Windows 使用回环 TCP')
class UnixTransport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.socket_path = os.path.join(self.tmp.name, "app-control.sock")
        self.sid = "session-unix-test"
        self.token = issue(self.sid)
        self.server = _Server(self.socket_path, _Handler)
        self.server.session_id = self.sid
        self.server.registered = threading.Event()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        revoke(self.sid)
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def _env(self):
        env = dict(os.environ)
        env.update({
            "CAROLINE_SESSION_ID": self.sid,
            "CAROLINE_APP_CONTROL_SESSION_CAPABILITY": self.token,
            "CAROLINE_APP_CONTROL_SOCKET": self.socket_path,
            # 若实现错误地回退 TCP，这个端口会立即失败。
            "CAROLINE_UI_URL": "http://127.0.0.1:1",
        })
        return env

    def test_cli_uses_unix_socket_and_kernel_peer_pid(self):
        proc = subprocess.Popen(
            [sys.executable, CLI, "--session", self.sid, "tabs"],
            env=self._env(), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        register_process(self.sid, proc)
        self.server.registered.set()
        stdout, stderr = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0, stderr)
        self.assertEqual(json.loads(stdout), {"ok": True})

    def test_filter_preview_through_real_cli_and_mcp_processes(self):
        from app_control import api
        from app_control.runtime import AppControlRuntime
        from test_app_control_browser_ac import APPS
        rt = AppControlRuntime(os.path.join(self.tmp.name, 'preview.sqlite3'), apps_provider=lambda: APPS,
                               evidence_dir=self.tmp.name)
        self.addCleanup(rt.close)
        self.server.routes = api.handle
        rt.host_seen('browser', filter_summary_v1=True)
        def run(args, frames=(), serve=False):
            self.server.registered.clear()
            with subprocess.Popen([sys.executable, *args], env=self._env(), text=True, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                register_process(self.sid, proc)
                self.server.registered.set()
                if serve:
                    for name in ('select', 'wait'):
                        self.assertEqual(rt.wait_for_dispatch('browser', 2.8), 'browser')
                        op = rt.next_operation('browser', filter_summary_v1=True)
                        self.assertEqual(op['name'], name)
                        raw = {'scope': '#results', 'resource_id': 'test', 'observation_version': '1:8',
                               'truncated': False, 'buttons': [{'name': 'Example', 'disabled': False}]}
                        rt.complete(op['id'], True, {'_filter_summary': raw} if name == 'wait' else {'action_executed': True},
                                    observation_version='1:8', dispatch_id=op['dispatch_id'])
                payload = ''.join(json.dumps({'jsonrpc': '2.0', 'id': i, 'method': 'tools/call',
                                              'params': {'name': name, 'arguments': body}}) + '\n'
                                  for i, (name, body) in enumerate(frames, 1))
                out, _ = proc.communicate(payload, timeout=6)
                self.assertEqual(proc.returncode, 0)
                return [json.loads(line) for line in out.splitlines()] if frames else json.loads(out)
        with mock.patch.object(api, 'runtime', return_value=rt):
            self.assertEqual(run([CLI, 'probe'])['host']['observe_after'], 'filter_summary_v1')
            rt.offer('browser', 'test', 'win', session_id=self.sid)
            lease = rt.claim(self.sid, 'browser', 'test')['id']
            rt.inspect(lease, self.sid)
            read = rt.next_operation('browser')
            rt.complete(read['id'], True, {}, observation_version='1:7')
            value = {'node_id': '1:n1', 'value': 'new', 'wait_for': {'selector': '#results', 'state': 'visible'}}
            result = run([CLI, '--lease', lease, 'act', 'select', '--input', json.dumps(value), '--expected-version',
                          '1:7', '--idempotency-key', 'demo', '--timeout', '5', '--observe-after',
                          json.dumps({'scope': '#results'})], serve=True)
            preview = result['output']['observation']
            self.assertEqual(preview['buttons'][0]['name'], 'Example')
            replies = run([MCP], [('browser_status', {}), ('app_operation', {'operation_id': result['id']})])
            self.assertEqual(replies[1]['method'], 'notifications/tools/list_changed')
            self.assertEqual(replies[-1]['result']['structuredContent']['output']['observation'], preview)
            self.assertIsNone(rt.next_operation('browser'))

    def test_stolen_token_from_sibling_process_is_rejected(self):
        victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        def stop_victim():
            if victim.poll() is None:
                victim.kill()
            victim.wait(timeout=2)
        self.addCleanup(stop_victim)
        register_process(self.sid, victim)
        self.server.registered.set()
        attacker = subprocess.run(
            [sys.executable, CLI, "--session", self.sid, "tabs"],
            env=self._env(), text=True, capture_output=True, timeout=5)
        self.assertNotEqual(attacker.returncode, 0)
        self.assertIn("HTTP 403", attacker.stderr)

    def test_mcp_uses_same_unix_process_boundary(self):
        frame = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "browser_status", "arguments": {}},
        }) + "\n"
        proc = subprocess.Popen(
            [sys.executable, MCP], env=self._env(), text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        register_process(self.sid, proc)
        self.server.registered.set()
        stdout, stderr = proc.communicate(frame, timeout=5)
        self.assertEqual(proc.returncode, 0, stderr)
        row = json.loads(stdout)
        self.assertFalse(row["result"]["isError"])
        self.assertEqual(row["result"]["structuredContent"], {"ok": True})

class UnixServerSource(unittest.TestCase):
    def test_server_uses_dedicated_app_control_only_handler(self):
        with open(os.path.join(LIB, "ui_server.py"), encoding="utf-8") as source:
            text = source.read()
        start = text.index("class AppControlUnixHandler")
        end = text.index("class AppControlUnixServer", start)
        handler = text[start:end]
        self.assertIn("/workbench/app-control", handler)
        self.assertIn('{"error": "unknown"}', handler)
        self.assertNotIn("_peer(", handler)
        self.assertIn(
            "AppControlUnixServer(_APP_CONTROL_SOCKET, AppControlUnixHandler)", text)


if __name__ == "__main__":
    unittest.main()
