"""A pending approval must not stop archive acknowledgements; loopback model only."""
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import types

import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))
sys.path.insert(0, str(ROOT / 'caroline/tests'))

from shepherd.permission_worker import PermissionWorker


def test_requests_are_asked_one_at_a_time_in_order():
    asked, sent, gate, finished = [], [], threading.Event(), threading.Event()
    progress = []

    def ask(row):
        asked.append(row['id'])
        assert gate.wait(5)
        return {'allow':row['id'] == 'a'}

    def send(frame):
        sent.append(frame)
        if len(sent) == 2:
            finished.set()

    worker = PermissionWorker(ask, send, on_request=lambda: progress.append(1))
    worker.submit({'id':'a'})
    worker.submit({'id':'b'})
    assert len(progress) == 2  # Marked by the consumer, before any decision.
    time.sleep(.05)
    assert asked == ['a'] and not sent
    gate.set()
    assert finished.wait(5)
    assert sent == [{'type':'permission_result','id':'a','allow':True},
                    {'type':'permission_result','id':'b','allow':False}]
    worker.close()


def test_close_withdraws_visible_request_and_never_replies_late():
    asked, sent, started = [], [], threading.Event()

    def ask(row):
        asked.append(row['id'])
        started.set()
        assert row['_withdrawn'].wait(5)
        return {'allow':True}

    worker = PermissionWorker(ask, sent.append)
    worker.submit({'id':'visible'})
    worker.submit({'id':'queued'})
    assert started.wait(5)
    worker.close()
    assert not worker._thread.is_alive()
    assert asked == ['visible'] and sent == []


def test_callback_failure_denies_the_tool_and_fails_the_turn():
    sent, done = [], threading.Event()

    def ask(_row):
        raise RuntimeError('approval ledger unavailable')

    worker = PermissionWorker(ask, lambda frame: (sent.append(frame), done.set()))
    worker.submit({'id':'a'})
    assert done.wait(5)
    assert sent[0]['allow'] is False
    with pytest.raises(RuntimeError, match='approval ledger unavailable'):
        worker.check()
    worker.close()


def test_cancelled_turn_denies_without_asking_and_missing_asker_denies():
    sent, done, cancelled = [], threading.Event(), threading.Event()
    cancelled.set()
    worker = PermissionWorker(lambda _: pytest.fail('asked after cancel'),
                              lambda frame: (sent.append(frame), done.set()), cancelled=cancelled)
    worker.submit({'id':'a'})
    assert done.wait(5)
    worker.close()
    PermissionWorker(None, sent.append).submit({'id':'b'})
    assert [(row['id'], row['allow']) for row in sent] == [('a', False), ('b', False)]


def test_adapter_retires_a_withdrawn_request():
    from engine_adapters import ShepherdAdapter
    view = object.__new__(ShepherdAdapter)
    resolved, withdrawn = [], threading.Event()
    withdrawn.set()
    view._shepherd_approval_lock, view._shepherd_approvals = threading.Lock(), {}
    view._live, view.bus = {}, types.SimpleNamespace(publish=lambda _: None)
    view._record_approval_asked = lambda sid, props: props
    view._record_approval_resolved = lambda sid, rid, result: resolved.append((rid, result))
    view._pending_ask = lambda sid: []
    started = time.monotonic()
    answer = view._ask_claude_permission('s', {'id':'a','_withdrawn':withdrawn})
    assert time.monotonic() - started < 5
    assert answer['allow'] is False and resolved == [('a', 'timeout')]
    assert not view._shepherd_approvals


@pytest.mark.native
@pytest.mark.parametrize('resident', [True, False], ids=['resident', 'oneshot'])
def test_archive_is_acknowledged_while_approval_waits(tmp_path, monkeypatch, resident):
    import test_shepherd_claude_children as fixture
    from shepherd import resident_process
    from shepherd.harness import ExecutionHarness
    from shepherd.service import Service
    from shepherd.unified_runners import UnifiedRunner

    cli = os.environ.get('DESK_SHEPHERD_CLAUDE_BINARY') or shutil.which('claude')
    sdk = os.environ.get('DESK_SHEPHERD_CLAUDE_SDK_ROOT') or str(Path.home() /
        '.local/share/caroline/runtime/claude-agent-sdk/node_modules/@anthropic-ai/claude-agent-sdk')
    assert cli and Path(sdk, 'sdk.mjs').is_file(), 'Claude runtime required for native gate'
    monkeypatch.setenv('CAROLINE_SHEPHERD_PERSIST', '1' if resident else '0')
    work = tmp_path.resolve()/'work'
    work.mkdir()
    target = work/'out.txt'
    original = fixture._sse

    def sse(model, block, delta, stop):
        if block.get('name') == 'Agent':
            block = {**block, 'name':'Write'}
            delta = {**delta, 'partial_json':json.dumps({'file_path':str(target),'content':'ok'})}
        return original(model, block, delta, stop)

    monkeypatch.setattr(fixture, '_sse', sse)
    model = fixture.Model()
    service = Service(tmp_path/'state', storage='unified')
    service.create('wait', 'claude', work)
    active = service.active('wait')
    connector = service.connector(active['binding'])
    env = {**os.environ,'DESK_SHEPHERD_CLAUDE_BINARY':cli,
           'DESK_SHEPHERD_CLAUDE_SDK_ROOT':sdk,'ANTHROPIC_BASE_URL':model.url,
           'ANTHROPIC_API_KEY':'fixture','ANTHROPIC_AUTH_TOKEN':'',
           'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC':'1'}
    tool_archived, during_wait = threading.Event(), []

    def permission(_row):
        # The tool_use entry reaches the archive only if the consumer keeps running.
        during_wait.append(tool_archived.wait(10))
        return {'allow':True}

    runner = UnifiedRunner(connector, timeout=60, env=env, on_permission=permission,
        options={'model':'gpt-5.6','mode':'default','_context_window':1000000},
        system_text=fixture.PARENT_MARKER)
    capture = runner._capture

    def observed(kind, entries):
        capture(kind, entries)
        if any(entry.get('type') == 'assistant' for entry in entries):
            tool_archived.set()

    monkeypatch.setattr(runner, '_capture', observed)
    try:
        lease = active['lease']
        row = ExecutionHarness(service.coordinator, connector, runner).run('wait',
            lease_id=lease['lease_id'], generation=lease['generation'], prompt='write',
            input_public=[{'type':'message','role':'user',
                           'content':[{'type':'input_text','text':'write'}]}])
        assert during_wait == [True]
        assert row['terminal_state'] == 'completed'
        assert target.read_text(encoding='utf-8') == 'ok'
    finally:
        resident_process.drop(active['binding']['binding_id'])
        model.close()
