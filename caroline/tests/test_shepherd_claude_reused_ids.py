"""A provider may reuse one tool call id within a turn; loopback model only."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))

from shepherd.source_codec import claude_public, seal_incomplete_tools, separate_reused_call_ids
from shepherd.store import InvalidState


def call(uuid, call_id='c', command='x'):
    return {'type': 'assistant', 'uuid': uuid, 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': call_id, 'name': 'Bash', 'input': {'command': command}}]}}


def result(source, text, call_id='c'):
    return {'type': 'user', 'uuid': 'r-' + text, 'message': {'role': 'user', 'content': [
        {'type': 'tool_result', 'tool_use_id': call_id, 'content': text}]},
        **({'sourceToolAssistantUUID': source} if source else {})}


def project(entries):
    return seal_incomplete_tools(claude_public(separate_reused_call_ids(entries), version=2))


def pairs(public):
    outputs = {i['call_id']: i['output'] for i in public if i['type'] == 'function_call_output'}
    return [(json.loads(i['arguments'])['command'], outputs.get(i['call_id']))
            for i in public if i['type'] == 'function_call']


@pytest.mark.parametrize('entries', [
    [call('1', command='A'), result('1', 'a'), call('2', command='B'), result('2', 'b')],
    [call('1', command='A'), call('2', command='B'), result('2', 'b'), result('1', 'a')],
], ids=['two-replies', 'parallel-out-of-order'])
def test_results_follow_the_recorded_issuer(entries):
    before = json.dumps(entries)
    sealed = project(entries)
    assert pairs(sealed['public']) == [('A', 'a'), ('B', 'b')]
    assert sealed['unfinished_tool_ids'] == [] and json.dumps(entries) == before


def test_unique_ids_pass_through_unchanged():
    entries = [call('1'), result(None, 'a'), call('2', 'd'), result(None, 'b', 'd')]
    assert separate_reused_call_ids(entries) is entries


def test_unfinished_reused_call_is_reported_as_the_one_without_a_result():
    sealed = project([call('1', command='A'), call('2', command='B'), result('2', 'b')])
    assert sealed['unfinished_tool_ids'] == ['c']


@pytest.mark.parametrize('entries', [
    [call('1'), result(None, 'a'), call('2'), result('2', 'b')],
    [call('1'), result('1', 'a'), call('2'), result('9', 'b')],
    [call('1'), result('1', 'a'), result('1', 'b'), call('2'), result('2', 'b')],
    [call('1'), result('2', 'b'), call('2'), result('1', 'a')],
    [call('1'), call('2'), call('3', 'c_r2')],
    [call('1'), call('1')],
], ids=['no-issuer', 'unknown-issuer', 'repeated-result', 'result-first', 'name-taken', 'same-entry'])
def test_ambiguous_or_broken_pairing_still_fails_closed(entries):
    with pytest.raises(InvalidState):
        project(entries)


def _product(root, replies):
    """The product dispatcher with a real Claude CLI and scripted first replies."""
    from shepherd_product_fixture import ProductFixture
    product = ProductFixture(root)
    handler = product.model.server.RequestHandlerClass
    original, pending = handler.do_POST, list(replies)

    def post(request):
        if not pending or 'count_tokens' in request.path or '/messages' not in request.path:
            return original(request)
        body = json.loads(request.rfile.read(int(request.headers.get('Content-Length') or 0)))
        events = [{'type': 'message_start', 'message': {'id': f'msg_{len(pending)}', 'type': 'message',
            'role': 'assistant', 'content': [], 'model': body['model'], 'stop_reason': None,
            'stop_sequence': None, 'usage': {'input_tokens': 100, 'output_tokens': 0}}}]
        for index, command in enumerate(pending.pop(0)):
            events += [{'type': 'content_block_start', 'index': index, 'content_block': {
                           'type': 'tool_use', 'id': 'call_0', 'name': 'Bash', 'input': {}}},
                       {'type': 'content_block_delta', 'index': index, 'delta': {
                           'type': 'input_json_delta', 'partial_json': json.dumps({'command': command})}},
                       {'type': 'content_block_stop', 'index': index}]
        events += [{'type': 'message_delta', 'delta': {'stop_reason': 'tool_use', 'stop_sequence': None},
                    'usage': {'output_tokens': 5}}, {'type': 'message_stop'}]
        raw = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n' for e in events).encode()
        request.send_response(200)
        request.send_header('Content-Type', 'text/event-stream')
        request.send_header('Content-Length', str(len(raw)))
        request.end_headers()
        request.wfile.write(raw)

    handler.do_POST = post
    return product


def _committed(product):
    from shepherd.projector import ReadProjector
    from shepherd.source_resolver import SourceResolver
    service = product.adapter.service
    state = service.coordinator.state(product.sid)
    assert not state.get('inflight')
    reader = ReadProjector(service.store, SourceResolver(
        [service.connector(binding) for binding in state['bindings'].values()]))
    return reader._public(state['turns'][0])


@pytest.mark.native
@pytest.mark.parametrize('replies', [[['echo A'], ['echo B']], [['sleep 2; echo A', 'echo B']]],
                         ids=['two-replies', 'one-reply'])
def test_reused_id_turn_commits_and_reaches_other_engines(replies):
    assert shutil.which('claude')
    with tempfile.TemporaryDirectory() as root:
        product = _product(root, replies)
        try:
            for engine in ('claude', 'claude', 'pi', 'codex', 'claude'):
                error, ctx = product.turn(engine, 'continue')
                assert error is None and '_projection_failures' not in ctx, engine
            product.reopen()
            assert product.turn('claude', 'after reopen')[0] is None
            assert [(command[-1], output) for command, output in pairs(_committed(product))] == [
                ('A', 'A'), ('B', 'B')]
        finally:
            product.close()


@pytest.mark.native
def test_conversation_locked_by_an_older_version_recovers_after_update():
    assert shutil.which('claude')
    with tempfile.TemporaryDirectory() as root:
        product = _product(root, [['echo A'], ['echo B']])
        try:
            with mock.patch('shepherd.unified_connector.separate_reused_call_ids', lambda entries: entries):
                with pytest.raises(AssertionError):
                    product.turn('claude', 'first')
                product.reopen()
                product.adapter._recovery.recover_guarded(product.sid, trigger='send_before')
                locked = product.adapter.service.coordinator.state(product.sid)
                assert locked['inflight']['state'] == 'needs_reconciliation'
            product.reopen()
            product.adapter._recovery.recover_guarded(product.sid, trigger='send_before')
            assert [output for _command, output in pairs(_committed(product))] == ['A', 'B']
            assert product.turn('claude', 'second')[0] is None
        finally:
            product.close()
