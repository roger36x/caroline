#!/usr/bin/env python3
"""Scripted stand-in for `agy acp`; replays the frame shapes observed from agy 1.5.24.

State lives under --gemini-dir so separate processes share sessions like the real CLI.
The prompt text selects the scenario; nothing here talks to a network.
"""
import json
import os
import sys
import time

args = sys.argv[1:]
assert args[0] == 'acp' and args[1] == '--gemini-dir', args
ROOT = args[2]
SKIP_PERMISSIONS = '--dangerously-skip-permissions' in args[3:]
assert set(args[3:]) <= {'--dangerously-skip-permissions'}, args
LOG = os.path.join(ROOT, 'fake-log.jsonl')
# As observed: levels belong to the selected model and some models report none.
LEVELS = {'gemini-4-neon': ['low', 'medium', 'high', 'xhigh'],
          'claude-opus-5-5': ['low', 'medium', 'high'], 'orchestrator': []}
OPTIONS = {'model': list(LEVELS), 'thought_level': [],
           'mode': ['default', 'accept-edits', 'auto', 'plan']}


def path(sid):
    return os.path.join(ROOT, 'session-' + sid + '.json')


def load(sid):
    with open(path(sid)) as stream:
        return json.load(stream)


def save(session):
    with open(path(session['id']), 'w') as stream:
        json.dump(session, stream)


def out(**frame):
    sys.stdout.write(json.dumps({'jsonrpc': '2.0', **frame}) + '\n')
    sys.stdout.flush()


def note(**row):
    with open(LOG, 'a') as stream:
        stream.write(json.dumps(row) + '\n')


def config(session):
    options = {**OPTIONS, 'thought_level': LEVELS[session['config']['model']]}
    return [{'id': key, 'type': 'select', 'currentValue': session['config'][key],
             'options': [{'value': value, 'name': value.title()} for value in values]}
            for key, values in options.items() if values]


def update(sid, **value):
    out(method='session/update', params={'sessionId': sid, 'update': value})


def chunk(sid, text, kind='agent_message_chunk'):
    update(sid, sessionUpdate=kind, content={'type': 'text', 'text': text})


def read():
    line = sys.stdin.readline()
    return json.loads(line) if line else None


def prompt(frame, session):
    sid = session['id']
    blocks = frame['params']['prompt']
    text = ' '.join(block.get('text', '') for block in blocks if block.get('type') == 'text')
    history = [block['resource']['text'] for block in blocks if block.get('type') == 'resource']
    note(event='prompt', session=sid, text=text, history=history,
         block_types=[block.get('type') for block in blocks],
         images=sum(block.get('type') == 'image' for block in blocks), config=session['config'],
         system=session.get('system', ''), prior=len(session['turns']),
         skip_permissions=SKIP_PERMISSIONS, pid=os.getpid())
    session['turns'].append(text)
    save(session)
    if text == '/compact':
        chunk(sid, 'native summary must stay private')
        update(sid, sessionUpdate='usage_update', used=300, size=1048576)
        return out(id=frame['id'], result={'stopReason': 'end_turn', 'usage': {
            'inputTokens': 10, 'outputTokens': 5, 'totalTokens': 15}})
    if 'reject' in text:
        return out(id=frame['id'], error={'code': -32603, 'message': 'internal'})
    if 'auth' in text:
        return out(id=frame['id'], error={'code': -32000, 'message': 'Authentication required'})
    if 'crash' in text:
        chunk(sid, 'partial')
        sys.exit(3)
    update(sid, sessionUpdate='available_commands_update', availableCommands=[])
    update(sid, sessionUpdate='brand_new_kind', secret='must-not-be-archived')
    chunk(sid, 'thinking ', 'agent_thought_chunk')
    chunk(sid, 'hard', 'agent_thought_chunk')
    if 'wait' in text:
        chunk(sid, 'started')
        while True:
            other = read()
            if other is None:
                sys.exit(0)
            if other.get('method') == 'session/cancel':
                note(event='cancel', session=sid)
                return out(id=frame['id'], result={'stopReason': 'cancelled'})
    if 'background' in text:
        # A command moved to the background: the call never reaches a terminal status.
        update(sid, sessionUpdate='tool_call', toolCallId='call-bg', name='run_command',
               kind='execute', title='sleep 600', status='in_progress',
               rawInput={'CommandLine': 'sleep 600', 'toolSummary': 'long job'})
    if 'tool' in text:
        update(sid, sessionUpdate='tool_call', toolCallId='call-1', name='run_command',
               kind='execute', title='echo hi', status='pending', rawInput={'command': 'echo hi'})
        if session['config']['mode'] != 'auto':
          out(id='perm-1', method='session/request_permission', params={
            'sessionId': sid, 'toolCall': {'toolCallId': 'call-1', 'kind': 'execute',
                                           'title': 'echo hi', 'rawInput': {'command': 'echo hi'}},
            'options': [{'optionId': 'yes', 'kind': 'allow_once', 'name': 'Allow'},
                        {'optionId': 'no', 'kind': 'reject_once', 'name': 'Reject'}]})
          answer = read()
          outcome = (answer.get('result') or {}).get('outcome') or {}
          note(event='permission', outcome=outcome)
          allowed = outcome.get('optionId') == 'yes'
        else:
          allowed = True
        update(sid, sessionUpdate='tool_call_update', toolCallId='call-1',
               status='completed' if allowed else 'failed',
               rawOutput='hi\n' if allowed else 'denied by user')
    chunk(sid, 'answer ')
    chunk(sid, 'to: ' + text)
    update(sid, sessionUpdate='usage_update', used=1200, size=1048576)
    out(id=frame['id'], result={'stopReason': 'end_turn', 'usage': {
        'inputTokens': 100, 'outputTokens': 20, 'cachedReadTokens': 40,
        'cachedWriteTokens': 0, 'thoughtTokens': 5, 'totalTokens': 125}})


def main():
    while True:
        frame = read()
        if frame is None:
            return
        method, params = frame.get('method'), frame.get('params') or {}
        if method == 'initialize':
            note(event='initialize', pid=os.getpid())
            legacy = os.path.exists(os.path.join(ROOT, 'legacy'))  # Before resume/fork existed.
            out(id=frame['id'], result={'protocolVersion': 1, 'agentCapabilities': {
                'loadSession': True, 'promptCapabilities': {
                    'image': True, 'audio': False, 'embeddedContext': True},
                **({} if legacy else {'sessionCapabilities': {'resume': {}, 'fork': {}, 'close': {}}})}})
        elif method == 'session/close':
            note(event=method, session=params.get('sessionId'))
            out(id=frame['id'], result={})
        elif method in ('session/new', 'session/load', 'session/resume', 'session/fork'):
            if os.path.exists(os.path.join(ROOT, 'logged-out')):
                out(id=frame['id'], error={'code': -32000, 'message': 'Authentication required'})
                continue
            system = ((params.get('_meta') or {}).get('antigravity') or {}).get(
                'systemPrompt', {}).get('append', '')
            count = len([name for name in os.listdir(ROOT) if name.startswith('session-')])
            if method == 'session/new':
                session = {'id': 'sess-%d' % (count + 1), 'turns': [],
                           'config': {'model': 'gemini-4-neon', 'thought_level': 'high', 'mode': 'auto'}}
            elif not os.path.exists(path(params['sessionId'])):
                out(id=frame['id'], error={'code': -32602, 'message': 'session not found'})
                continue
            elif method == 'session/fork':
                session = {**load(params['sessionId']), 'id': 'sess-%d' % (count + 1)}
                # Real agy keeps one database per session under its profile.
                os.makedirs(os.path.join(ROOT, 'antigravity-cli', 'conversations'), exist_ok=True)
                open(os.path.join(ROOT, 'antigravity-cli', 'conversations', session['id'] + '.db'), 'w').close()
            elif method == 'session/resume':
                session = load(params['sessionId'])
            else:
                session = load(params['sessionId'])
                for old in session['turns']:  # Real agy replays history while loading.
                    update(session['id'], sessionUpdate='user_message_chunk',
                           content={'type': 'text', 'text': old})
                    chunk(session['id'], 'replayed answer')
            session['system'] = system
            save(session)
            note(event=method, session=session['id'], cwd=params.get('cwd'))
            result = {'configOptions': config(session)}
            if method in ('session/new', 'session/fork'):
                result['sessionId'] = session['id']
            out(id=frame['id'], result=result)
        elif method == 'session/set_config_option':
            session = load(params['sessionId'])
            offered = (LEVELS[session['config']['model']] if params['configId'] == 'thought_level'
                       else OPTIONS.get(params['configId'], ()))
            if params['value'] not in offered:
                out(id=frame['id'], error={'code': -32602, 'message': 'bad option'})
                continue
            session['config'][params['configId']] = params['value']
            if (params['configId'] == 'model'
                    and session['config']['thought_level'] not in LEVELS[params['value']]):
                session['config']['thought_level'] = 'high'
            save(session)
            note(event='set_config', session=session['id'], configId=params['configId'],
                 value=params['value'])
            out(id=frame['id'], result={'configOptions': config(session)})
        elif method == 'session/prompt':
            prompt(frame, load(params['sessionId']))
        elif 'id' in frame:
            out(id=frame['id'], error={'code': -32601, 'message': 'unknown'})


main()
