"""Caroline App Control MCP transport 的无网络协议回归。"""
import io
import json
import os
import runpy
from unittest import mock
import subprocess
import sys
import unittest


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SERVER = os.path.join(ROOT, "caroline", "bin", "app-control-mcp")


class AppControlMcp(unittest.TestCase):
    def test_initialize_and_tool_catalog_do_not_touch_browser(self):
        frames = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ]
        proc = subprocess.run(
            [sys.executable, SERVER],
            input="".join(json.dumps(row) + "\n" for row in frames),
            text=True, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            capture_output=True, timeout=2, check=True)
        rows = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual(rows[0]["result"]["serverInfo"]["name"], "desk-app-control")
        tools = {row["name"] for row in rows[1]["result"]["tools"]}
        self.assertIn("browser_status", tools)
        self.assertIn("app_inspect", tools)
        self.assertIn("app_act", tools)
        self.assertNotIn("browser_grants", tools)
        inspect = next(row for row in rows[1]["result"]["tools"]
                       if row["name"] == "app_inspect")
        self.assertIn("input", inspect["inputSchema"]["properties"])

    def test_filter_preview_requires_explicit_negotiation_and_updates_catalog(self):
        mod = runpy.run_path(SERVER)
        env = mod['call'].__globals__
        args = {'lease_id': 'l', 'action': 'select', 'input': {}, 'observe_after': {'scope': '#result'}}
        def offered():
            act = next(tool for tool in mod['tool_list']() if tool['name'] == 'app_act')
            return 'observe_after' in act['inputSchema']['properties']
        request = mock.Mock(return_value={'host': {'observe_after': 'filter_summary_v1'}})
        with mock.patch.dict(env, SESSION_ID='fixture', request=request, _log=lambda _: None):
            self.assertFalse(offered())
            with self.assertRaisesRegex(RuntimeError, 'unsupported'):
                mod['call']('app_act', args)
            request.assert_not_called()
            frame = {'id': 1, 'method': 'tools/call', 'params': {'name': 'browser_status'}}
            with mock.patch.object(sys, 'stdin', io.StringIO(json.dumps(frame) + '\n')), \
                    mock.patch.object(sys, 'stdout', io.StringIO()) as stream:
                mod['main']()
                self.assertEqual(json.loads(stream.getvalue().splitlines()[1])['method'],
                                 'notifications/tools/list_changed')
            self.assertTrue(offered())
            mod['call']('app_act', args)
            self.assertEqual(request.call_args.args[0], '/workbench/app-control/act-observe')
            request.return_value = {'host': {}}
            mod['call']('browser_status', {})
            self.assertFalse(offered())

    def test_run_forwards_the_whole_group(self):
        mod = runpy.run_path(SERVER)
        request = mock.Mock(return_value={'id': 'p1'})
        args = {'lease_id': 'l', 'steps': [{'action': 'click'}], 'expected_version': '1:2',
                'idempotency_key': 'k', 'intent': '改名称'}
        with mock.patch.dict(mod['call'].__globals__, SESSION_ID='fixture', request=request):
            mod['call']('app_run', args)
        self.assertEqual(request.call_args.args, ('/workbench/app-control/plan', {**args, 'session_id': 'fixture'}))
        self.assertEqual(set(mod['TOOL_DESCRIPTIONS_EN']), {tool['name'] for tool in mod['TOOLS']})

    def test_inspect_forwards_declared_observation_input(self):
        with open(SERVER, encoding="utf-8") as stream:
            source = stream.read()
        self.assertIn('"input": args.get("input") or {}', source)
        self.assertNotIn('"name": "browser_grants"', source)


if __name__ == "__main__":
    unittest.main()
