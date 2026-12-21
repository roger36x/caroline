"""Foreground Claude Agent children through the unified archive; loopback model only."""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))

PARENT_MARKER = 'Synthetic parent fixture'
CHILD_TEXT = 'CHILD-REPORT-7F3A'


def _sse(model, block, delta, stop):
    events = [
        {'type':'message_start','message':{'id':'msg_'+uuid.uuid4().hex,'type':'message',
         'role':'assistant','content':[],'model':model,'stop_reason':None,'stop_sequence':None,
         'usage':{'input_tokens':10,'output_tokens':0}}},
        {'type':'content_block_start','index':0,'content_block':block},
        {'type':'content_block_delta','index':0,'delta':delta},
        {'type':'content_block_stop','index':0},
        {'type':'message_delta','delta':{'stop_reason':stop,'stop_sequence':None},
         'usage':{'output_tokens':5}},
        {'type':'message_stop'}]
    return ''.join('event: '+e['type']+'\ndata: '+json.dumps(e)+'\n\n' for e in events).encode()


class Model:
    """Parent asks for one foreground Agent on its first request of a turn."""
    def __init__(self):
        self.parent, self.child, self.spawn = [], [], True
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if 'count_tokens' in self.path:
                    raw, kind = b'{"input_tokens":10}', 'application/json'
                else:
                    kind = 'text/event-stream'
                    parent = PARENT_MARKER in json.dumps(body.get('system') or '')
                    last = json.dumps(body['messages'][-1])
                    (outer.parent if parent else outer.child).append(body)
                    if parent and outer.spawn and 'tool_result' not in last:
                        raw = _sse(body['model'], {'type':'tool_use','id':'toolu_'+uuid.uuid4().hex[:20],
                            'name':'Agent','input':{}}, {'type':'input_json_delta','partial_json':json.dumps(
                            {'description':'probe child','prompt':'Report the fixture token',
                             'subagent_type':'general-purpose'})}, 'tool_use')
                    else:
                        raw = _sse(body['model'], {'type':'text','text':''}, {'type':'text_delta',
                            'text':'PARENT-DONE' if parent else CHILD_TEXT}, 'end_turn')
                self.send_response(200)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)


@pytest.mark.native
def test_foreground_agent_children_archive_with_parent_turn(tmp_path, monkeypatch):
    from shepherd.service import Service
    from shepherd.harness import ExecutionHarness
    from shepherd.unified_runners import UnifiedRunner
    from shepherd import resident_process

    cli = os.environ.get('DESK_SHEPHERD_CLAUDE_BINARY') or shutil.which('claude')
    sdk = os.environ.get('DESK_SHEPHERD_CLAUDE_SDK_ROOT') or str(Path.home() /
        '.local/share/caroline/runtime/claude-agent-sdk/node_modules/@anthropic-ai/claude-agent-sdk')
    assert cli and Path(sdk, 'sdk.mjs').is_file(), 'Claude runtime required for native gate'
    model = Model()
    service = Service(tmp_path/'state', storage='unified')
    work = tmp_path/'work'
    work.mkdir()
    service.create('children', 'claude', work)
    active = service.active('children')
    connector = service.connector(active['binding'])
    bid = active['binding']['binding_id']
    env = {**os.environ,'DESK_SHEPHERD_CLAUDE_BINARY':cli,
           'DESK_SHEPHERD_CLAUDE_SDK_ROOT':sdk,'ANTHROPIC_BASE_URL':model.url,
           'ANTHROPIC_API_KEY':'fixture','ANTHROPIC_AUTH_TOKEN':'',
           'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC':'1'}
    monkeypatch.setattr(resident_process, '_SOFT_RSS_MB', 0)
    hosts = []
    try:
        for seq in (1, 2, 3):
            if seq == 3:
                assert resident_process.drop(bid)  # cold rebuild from the archive
            model.spawn = seq != 2
            runner = UnifiedRunner(connector, timeout=60, env=env,
                options={'model':'gpt-5.6','mode':'bypassPermissions','_context_window':1000000},
                system_text=PARENT_MARKER)
            prompt = f'Current human request {seq}'
            lease = active['lease']
            row = ExecutionHarness(service.coordinator, connector, runner).run('children',
                lease_id=lease['lease_id'], generation=lease['generation'], prompt=prompt,
                input_public=[{'type':'message','role':'user',
                               'content':[{'type':'input_text','text':prompt}]}])
            assert row['terminal_state'] == 'completed'
            resolved = connector.resolve_source(row['source'])
            events = resolved['source']['events']
            children = [e for e in events if e.get('type') == 'claude_child_entry']
            public = json.dumps(resolved['public'], ensure_ascii=False)
            if seq == 2:
                assert not children
            else:
                paths = {e['subpath'] for e in children}
                assert len(paths) == 1 and re.fullmatch(r'subagents/agent-[A-Za-z0-9_-]+', paths.pop())
                assert any(e['value'].get('type') == 'agent_metadata' for e in children)
                assert CHILD_TEXT in json.dumps([e['value'] for e in children])
                assert all(e['value'].get('isSidechain') for e in children
                           if e['value'].get('type') in ('user', 'assistant'))
                # The parent sees the child only through the Agent tool result.
                main = [e['value'] for e in events if e.get('type') == 'claude_entry']
                assert not any(entry.get('isSidechain') for entry in main)
                assert '"Agent"' in public and 'PARENT-DONE' in public
            assert prompt in public
            hosts.append(next(pid for binding, pid, _, _ in resident_process.roster() if binding == bid))
            active = service.active('children')
        assert hosts[0] == hosts[1] and hosts[1] != hosts[2]
        tools = {t['name'] for t in model.parent[0].get('tools', [])}
        assert 'Agent' in tools
        assert not tools & {'Workflow', 'Monitor', 'ScheduleWakeup'}
        assert len(model.child) == 2
        assert len(service.coordinator.state('children')['turns']) == 3
        # /agents lists both archived children and opens a hash-verified detail.
        from types import SimpleNamespace
        from engine_adapters import ClaudeAdapter, ShepherdAdapter
        view = object.__new__(ShepherdAdapter)
        view.shepherd_root, view.index, view.trial = str(tmp_path/'state'), {'children': {}}, False
        view.service = service
        worker = ClaudeAdapter(str(tmp_path/'adapters'), str(tmp_path),
                               SimpleNamespace(publish=lambda _: None))
        view._worker = lambda engine: worker if engine == 'claude' else SimpleNamespace(
            subagents=lambda sid: [], subagent_log=lambda sid, aid, **kw: [])
        rows = view.subagents('children')
        assert len(rows) == 2
        assert all(row['engine'] == 'claude' and row['status'] == 'done'
                   and row['outcome'] == 'completed' and row['task'] == 'probe child'
                   and row['kind'] == 'general-purpose' and row['last'] == CHILD_TEXT
                   and row['id'].startswith('shepherd:claude:' + bid + ':') for row in rows)
        assert view.running_agents('children') == 0
        assert view.subagents('children') == rows  # unchanged archive hits the cache
        detail = view.subagent_log('children', rows[0]['id'])
        assert CHILD_TEXT in json.dumps(detail, ensure_ascii=False)
        assert view.subagent_log('children', rows[0]['id'][:-1] + '!') == []
    finally:
        resident_process.drop(bid)
        model.close()
