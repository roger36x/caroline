"""Codex and Pi record no issuer for a result; reused ids pair by call order. Loopback only."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import uuid
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))

from shepherd.source_codec import (codex_public, merge_extra_tool_outputs, pi_public, seal_incomplete_tools,
                                   separate_reused_codex_ids, separate_reused_pi_ids)
from shepherd.store import InvalidState
from test_shepherd_claude_reused_ids import _committed


def codex(steps):
    """'+A' is a call, 'a' its result, '!x' a notify() result."""
    items = []
    for step in steps.split():
        if step[0] == '+':
            items.append({'type': 'custom_tool_call', 'call_id': 'c', 'name': 'exec', 'input': step[1:]})
        else:
            items.append({'type': 'custom_tool_call_output', 'call_id': 'c', 'output': step.lstrip('!'),
                          **({'name': 'exec'} if step[0] == '!' else {})})
    return items, lambda rows: merge_extra_tool_outputs(codex_public(separate_reused_codex_ids(rows), version=2))


def pi(steps):
    """'+A+B' is one reply with two calls, '~A' a failed generation."""
    entries = []
    for step in steps.split():
        if step[0] in '+~':
            message = {'role': 'assistant', 'stopReason': 'toolUse' if step[0] == '+' else 'aborted',
                       'content': [{'type': 'toolCall', 'id': 'c', 'name': 'bash', 'arguments': {'command': name}}
                                   for name in step[1:].split('+')]}
        else:
            message = {'role': 'toolResult', 'toolCallId': 'c', 'toolName': 'bash',
                       'content': [{'type': 'text', 'text': step}]}
        entries.append({'type': 'message', 'message': message})
    return entries, lambda rows: pi_public(separate_reused_pi_ids(rows), version=4, allow_incomplete=True)


def text(output):
    return output if isinstance(output, str) else ''.join(block['text'] for block in output)


def pairs(public):
    outputs = {i['call_id']: text(i['output']) for i in public if i['type'].endswith('_output')}
    calls = [i for i in public if i['type'] in ('function_call', 'custom_tool_call')]
    assert len({i['call_id'] for i in calls}) == len(calls)
    return [(i.get('input') or json.loads(i['arguments']).get('command'), outputs.get(i['call_id'])) for i in calls]


@pytest.mark.parametrize('engine,steps,expected', [
    (codex, '+A a +B b', [('A', 'a'), ('B', 'b')]),
    (codex, '+A +B a b', [('A', 'a'), ('B', 'b')]),
    (codex, '+A a !x +B b !y', [('A', 'ax'), ('B', 'by')]),
    (codex, '+A a +B', [('A', 'a'), ('B', None)]),
    (pi, '+A a +B b', [('A', 'a'), ('B', 'b')]),
    (pi, '+A+B a b', [('A', 'a'), ('B', 'b')]),
    (pi, '~A +B b', [('B', 'b')]),
    (pi, '+A a +B', [('A', 'a'), ('B', None)]),
])
def test_results_pair_by_call_order(engine, steps, expected):
    native, project = engine(steps)
    before = json.dumps(native)
    public = project(native)
    assert pairs(public) == expected and json.dumps(native) == before
    assert len(seal_incomplete_tools(public)['unfinished_tool_ids']) == sum(r is None for _c, r in expected)


@pytest.mark.parametrize('engine,steps', [
    (codex, '+A +B a'), (codex, '+A +B a b !x'), (codex, '+A +B !x a b'), (codex, 'a +A +B b'),
    (codex, '+A +B a +C c'), (pi, '+A+B a'), (pi, '+A+B a b c'), (pi, 'a +A +B b'), (pi, '+A a a +B b'),
])
def test_unprovable_pairing_still_fails_closed(engine, steps):
    native, project = engine(steps)
    with pytest.raises(InvalidState):
        seal_incomplete_tools(project(native))


def test_unique_ids_pass_through_unchanged():
    for native, separate in ((codex('+A a')[0], separate_reused_codex_ids), (pi('+A a')[0], separate_reused_pi_ids)):
        assert separate(native) is native


def _product(root, engine, replies):
    """The product dispatcher; the scripted model answers every step with id call_0."""
    import codex_appserver as app
    from shepherd_product_fixture import ProductFixture
    product = ProductFixture(root)
    product.env['CAROLINE_PI_PERMISSION_MODE'] = 'bypassPermissions'
    handler = product.model.server.RequestHandlerClass
    original, pending = handler.do_POST, list(replies)

    def post(request):
        if not pending:
            return original(request)
        body = json.loads(request.rfile.read(int(request.headers.get('Content-Length') or 0)))
        calls, serial = pending.pop(0), uuid.uuid4().hex
        if engine == 'codex':
            items = [{'type': 'custom_tool_call', 'id': f'ctc_{serial}{n}', 'call_id': 'call_0', 'name': 'exec',
                      'status': 'completed', 'input': ('await new Promise(r => setTimeout(r, 1500)); ' if slow else '')
                      + f'text("{name}");'} for n, (name, slow) in enumerate(calls)]
            response = {'id': 'resp_' + serial, 'object': 'response', 'status': 'completed', 'output': items,
                        'usage': {'input_tokens': 50, 'output_tokens': 5, 'total_tokens': 55}}
            events = [{'type': 'response.created', 'response': {**response, 'status': 'in_progress', 'output': []}}]
            for n, item in enumerate(items):
                events += [{'type': 'response.output_item.added', 'output_index': n, 'item': item},
                           {'type': 'response.output_item.done', 'output_index': n, 'item': item}]
            events.append({'type': 'response.completed', 'response': response})
        else:
            events = [{'type': 'message_start', 'message': {'id': 'msg_' + serial, 'type': 'message',
                'role': 'assistant', 'content': [], 'model': body['model'], 'stop_reason': None,
                'stop_sequence': None, 'usage': {'input_tokens': 100, 'output_tokens': 0}}}]
            for n, (name, slow) in enumerate(calls):
                command = ('sleep 1.5; ' if slow else '') + 'echo ' + name
                events += [{'type': 'content_block_start', 'index': n, 'content_block': {
                               'type': 'tool_use', 'id': 'call_0', 'name': 'bash', 'input': {}}},
                           {'type': 'content_block_delta', 'index': n, 'delta': {
                               'type': 'input_json_delta', 'partial_json': json.dumps({'command': command})}},
                           {'type': 'content_block_stop', 'index': n}]
            events += [{'type': 'message_delta', 'delta': {'stop_reason': 'tool_use', 'stop_sequence': None},
                        'usage': {'output_tokens': 5}}, {'type': 'message_stop'}]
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


TWO_REPLIES = [[('OUT-A', False)], [('OUT-B', False)]]
ONE_REPLY = [[('OUT-A', True), ('OUT-B', False)]]  # The first call finishes last.


def _assert_committed(product):
    rows = pairs(_committed(product))
    assert len(rows) == 2
    for name, (command, output) in zip(('OUT-A', 'OUT-B'), rows):
        assert name in command and name in output


@pytest.mark.native
@pytest.mark.parametrize('replies', [TWO_REPLIES, ONE_REPLY], ids=['two-replies', 'one-reply'])
@pytest.mark.parametrize('engine', ['codex', 'pi'])
def test_reused_id_turn_commits_and_reaches_other_engines(engine, replies):
    assert shutil.which(engine)
    with tempfile.TemporaryDirectory() as root:
        product = _product(root, engine, replies)
        try:
            other = 'pi' if engine == 'codex' else 'codex'
            for target in (engine, engine, 'claude', other, engine):
                error, ctx = product.turn(target, 'continue')
                assert error is None and '_projection_failures' not in ctx, target
            product.reopen()
            assert product.turn(engine, 'after reopen')[0] is None
            _assert_committed(product)
        finally:
            product.close()


@pytest.mark.native
@pytest.mark.parametrize('engine', ['codex', 'pi'])
def test_conversation_locked_by_an_older_version_recovers_after_update(engine):
    assert shutil.which(engine)
    with tempfile.TemporaryDirectory() as root:
        product = _product(root, engine, TWO_REPLIES)
        try:
            with mock.patch(f'shepherd.unified_connector.separate_reused_{engine}_ids', lambda rows: rows):
                with pytest.raises(AssertionError):
                    product.turn(engine, 'first')
                product.reopen()
                product.adapter._recovery.recover_guarded(product.sid, trigger='send_before')
                locked = product.adapter.service.coordinator.state(product.sid)
                assert locked['inflight']['state'] == 'needs_reconciliation'
            product.reopen()
            product.adapter._recovery.recover_guarded(product.sid, trigger='send_before')
            _assert_committed(product)
            assert product.turn(engine, 'second')[0] is None
        finally:
            product.close()
