"""Codex code mode notify() adds results to one exec call; loopback model only."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))

from shepherd.source_codec import (UNKNOWN_TOOL_OUTPUT, codex_public, merge_extra_tool_outputs,
                                   seal_incomplete_tools)
from shepherd.store import InvalidState, SourceVerificationError

CALL = {'type': 'custom_tool_call', 'call_id': 'c', 'name': 'exec', 'input': 'x'}
FINAL = {'type': 'custom_tool_call_output', 'call_id': 'c',
         'output': [{'type': 'input_text', 'text': 'final'}]}
EXTRA = {'type': 'custom_tool_call_output', 'call_id': 'c', 'name': 'exec', 'output': 'progress'}


def test_extra_results_are_kept_in_order_under_one_call():
    native = [CALL, FINAL, EXTRA, {**EXTRA, 'output': 'more'}]
    before = json.dumps(native)
    public = merge_extra_tool_outputs(codex_public(native, version=2))
    assert [item['type'] for item in public] == ['custom_tool_call', 'custom_tool_call_output']
    assert [block['text'] for block in public[1]['output']] == ['final', 'progress', 'more']
    assert seal_incomplete_tools(public)['unfinished_tool_ids'] == []
    assert json.dumps(native) == before
    single = codex_public([CALL, FINAL], version=2)
    assert merge_extra_tool_outputs(single) == single


@pytest.mark.parametrize('native', [
    [FINAL], [FINAL, CALL],
    [{'type': 'function_call', 'call_id': 'c', 'name': 'shell', 'arguments': '{}'},
     {'type': 'function_call_output', 'call_id': 'c', 'output': 'a'},
     {'type': 'function_call_output', 'call_id': 'c', 'output': 'b'}],
], ids=['orphan', 'reversed', 'repeated-function-result'])
def test_unpaired_results_still_fail_closed(native):
    with pytest.raises(InvalidState, match='工具结果缺少唯一对应调用'):
        seal_incomplete_tools(merge_extra_tool_outputs(codex_public(native, version=2)))


@pytest.mark.parametrize('items,valid', [
    ([CALL, FINAL, EXTRA], True), ([CALL, FINAL, EXTRA, CALL, FINAL], True),
    ([EXTRA], False), ([CALL, FINAL, EXTRA, CALL], False),
])
def test_working_context_accepts_only_extra_results_of_a_finished_call(tmp_path, items, valid):
    from shepherd.codex_working_context import read_working_context
    path = tmp_path / 'rollout.jsonl'
    rows = [{'type': 'session_meta', 'payload': {'id': 't'}}]
    rows += [{'type': 'response_item', 'payload': item} for item in items]
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    if valid:
        assert read_working_context(str(path), thread_id='t')['items'] == items
    else:
        with pytest.raises(SourceVerificationError):
            read_working_context(str(path), thread_id='t')


def _product(root, script):
    """The product dispatcher with a real Codex whose first reply runs ``script``."""
    import codex_appserver as app
    from shepherd_product_fixture import ProductFixture
    product = ProductFixture(root)
    handler = product.model.server.RequestHandlerClass
    original, sent = handler.do_POST, []

    def post(request):
        if sent or not request.path.endswith('/responses'):
            return original(request)
        sent.append(True)
        request.rfile.read(int(request.headers.get('Content-Length') or 0))
        call = {'type': 'custom_tool_call', 'id': 'ctc_notify', 'call_id': 'call_notify',
                'name': 'exec', 'input': script, 'status': 'completed'}
        response = {'id': 'resp_notify', 'object': 'response', 'status': 'completed', 'output': [call],
                    'usage': {'input_tokens': 50, 'output_tokens': 5, 'total_tokens': 55}}
        events = [{'type': 'response.created', 'response': {**response, 'status': 'in_progress', 'output': []}},
                  {'type': 'response.output_item.added', 'output_index': 0, 'item': call},
                  {'type': 'response.output_item.done', 'output_index': 0, 'item': call},
                  {'type': 'response.completed', 'response': response}]
        raw = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n' for e in events).encode()
        request.send_response(200)
        request.send_header('Content-Type', 'text/event-stream')
        request.send_header('Content-Length', str(len(raw)))
        request.end_headers()
        request.wfile.write(raw)

    handler.do_POST = post
    argv = app._appserver_argv.side_effect

    def code_mode(binary, opts=None):
        command = argv(binary, opts)
        at = command.index('app-server')
        return command[:at] + ['-c', 'features.code_mode=true', '-c', 'features.code_mode_only=true'] + command[at:]

    app._appserver_argv.side_effect = code_mode
    return product


NOTIFY = 'notify("progress 1"); notify("progress 2"); text("final");'


@pytest.mark.native
def test_notify_turn_commits_and_survives_switch_compact_and_reopen():
    assert shutil.which('codex')
    with tempfile.TemporaryDirectory() as root:
        product = _product(root, NOTIFY)
        try:
            for engine in ('codex', 'codex', 'claude', 'pi', 'codex'):
                error, ctx = product.turn(engine, 'continue')
                assert error is None and '_projection_failures' not in ctx, engine
                if engine != 'codex':
                    sent = json.dumps(product.model.requests[-1])
                    assert all(text in sent for text in ('final', 'progress 1', 'progress 2')), engine
            result, _ctx = product.compact('codex')
            assert result['ok'], result
            product.reopen()
            assert product.turn('codex', 'after reopen')[0] is None
            state = product.adapter.service.coordinator.state(product.sid)
            assert not state.get('inflight')
            assert {row['outcome'] for row in state['turns']} == {'completed'}
        finally:
            product.close()


@pytest.mark.native
def test_conversation_locked_by_an_older_version_recovers_after_update():
    assert shutil.which('codex')
    with tempfile.TemporaryDirectory() as root:
        product = _product(root, NOTIFY)
        try:
            # Older versions rejected the native snapshot, then the archive itself.
            with mock.patch('shepherd.codex_working_context.read_working_context',
                            side_effect=SourceVerificationError('unpaired')), \
                 mock.patch('shepherd.unified_connector.merge_extra_tool_outputs', lambda items: items):
                with pytest.raises(AssertionError):
                    product.turn('codex', 'first')
                product.reopen()
                product.adapter._recovery.recover_guarded(product.sid, trigger='send_before')
                locked = product.adapter.service.coordinator.state(product.sid)
                assert locked['inflight']['state'] == 'needs_reconciliation'
                assert '工具结果缺少唯一对应调用' in json.dumps(locked, ensure_ascii=False)
            product.reopen()
            product.adapter._recovery.recover_guarded(product.sid, trigger='send_before')
            state = product.adapter.service.coordinator.state(product.sid)
            assert not state.get('inflight')
            assert [row['history_state'] for row in state['turns']] == ['available']
            assert product.turn('codex', 'second')[0] is None
            sent = json.dumps(product.model.requests[-1])
            assert 'progress 1' in sent and 'progress 2' in sent
        finally:
            product.close()


@pytest.mark.native
def test_stopping_after_notify_does_not_lock_the_conversation():
    assert shutil.which('codex')
    with tempfile.TemporaryDirectory() as root:
        product = _product(root, 'notify("progress 1"); await new Promise(r => setTimeout(r, 20000)); text("final");')
        try:
            from shepherd.unified_runners import UnifiedRunner
            capture, timers = UnifiedRunner._capture, []

            def observed(runner, kind, entries):
                capture(runner, kind, entries)
                # Stop once the call is archived and running, however slow the start was.
                if any(entry.get('type') == 'custom_tool_call' for entry in entries):
                    timers.append(threading.Timer(2, runner.cancel))
                    timers[-1].start()

            with mock.patch.object(UnifiedRunner, '_capture', observed):
                product.dispatch('codex', product.context('codex', 'first'))
            assert len(timers) == 1
            state = product.adapter.service.coordinator.state(product.sid)
            assert not state.get('inflight')
            assert [row['outcome'] for row in state['turns']] == ['interrupted']
            assert product.turn('codex', 'second')[0] is None
            sent = [item for item in product.model.requests[-1]['input'] if item.get('call_id') == 'call_notify']
            # Codex may stop before it records the abort; Caroline then seals the call as unknown.
            output = json.dumps(sent[1]['output'], ensure_ascii=False)
            assert len(sent) == 2 and ('aborted' in output or UNKNOWN_TOOL_OUTPUT in output)
        finally:
            product.close()
