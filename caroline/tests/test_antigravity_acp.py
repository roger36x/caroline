import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import patch

import pytest

from deskcfg import SHEPHERD_ENGINES
from engine import GUI_ENGINES
from engine_adapters.agy_acp import AcpConnection, AcpError
from engine_adapters.antigravity import AntigravityAdapter
from engine_adapters.bus import EventBus
from engines.antigravity import SPEC


# Deliberately a process with a real stdio pipe, not an acp dependency or an
# authenticated Google service. Never record prompt text or environment values.
CHILD = r'''
import json, os, sys
case, log = sys.argv[1:]
def emit(**frame):
    print(json.dumps(dict(jsonrpc='2.0', **frame)), flush=True)
def update(session, text):
    emit(method='session/update', params={'sessionId':session, 'update':
         {'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':text}}})
def result(frame, body):
    emit(id=frame['id'], result=body)
def record(line):
    with open(log, 'a', encoding='utf-8') as handle:
        handle.write(line + '\n')
record('clean-env' if not ('OPENAI_API_KEY' in os.environ or 'GOOGLE_API_KEY' in os.environ)
       and os.environ.get('CAROLINE_SESSION_ID') == 'adp_preview' else 'bad-env')
for line in sys.stdin:
    frame=json.loads(line)
    method=frame.get('method')
    params=frame.get('params') or {}
    record(method or str(frame.get('result') or frame.get('error')))
    if method=='initialize':
        result(frame, {'protocolVersion':1,'agentCapabilities':{'loadSession':True}})
    elif method=='session/new':
        if case=='auth':
            emit(id=frame['id'], error={'code':-32000,'message':'untrusted detail'})
        else:
            result(frame, {'sessionId':'agy_session','configOptions':[{'id':'model','currentValue':'gemini-test'}]})
    elif method=='session/load':
        assert params['sessionId']=='agy_session'
        if case=='load-error':
            emit(id=frame['id'], error={'code':-32603,'message':'not found'})
        else:
            update('agy_session','old-message')
            result(frame, {})
    elif method=='session/set_config_option':
        assert params['value']=='default'
        result(frame, {'configOptions':[{'id':'mode','currentValue':'other' if case=='wrong-mode' else 'default'}]})
    elif method=='session/prompt':
        if case=='eof':
            break
        if case in ('permission','cancel'):
            prompt=frame
            emit(id='fs-request',method='fs/write_text_file',params={})
            emit(id='permission-1',method='session/request_permission',params={'sessionId':'agy_session',
                 'toolCall':{'title':'Review an example action'},'options':[
                   {'kind':'allow_always','optionId':'always'}, {'kind':'allow_once','optionId':'once'},
                   {'kind':'reject_once','optionId':'deny'}]})
        else:
            update('other_session','must-not-appear')
            update('agy_session','hello')
            result(frame, {'stopReason':'unexpected' if case=='unknown-stop' else 'end_turn'})
    elif method=='session/cancel':
        result(prompt, {'stopReason':'cancelled'})
    elif frame.get('id')=='permission-1' and case=='permission':
        result(prompt, {'stopReason':'end_turn'})
'''


@pytest.fixture
def adapter(tmp_path):
    if os.name == 'nt':
        pytest.skip('Antigravity preview uses a private POSIX CLI profile')
    bus = EventBus()
    ad = AntigravityAdapter(str(tmp_path / 'data'), str(tmp_path), bus)
    ad._term_register = lambda *_: None
    ad.session_cwd = lambda _: str(tmp_path)
    ad.TURN_TIMEOUT = 5
    ad.interrupt_kill = False
    sid = ad.create_session()['id']
    return ad, sid


def run(adapter, tmp_path, case, *, seeded=False, saved=(), execute=None):
    ad, sid = adapter
    if seeded:
        ad._set_engine_sid(sid, 'agy_session')
    log = tmp_path / 'acp-log'
    ctx = {'sid': sid, 'text': 'message', 'saved': saved, 'order': [], 'parts': {}, 'msg_id': 'answer',
           't0': int(time.time() * 1000) - 50}
    ad._live[sid] = ctx
    dispatches = []

    def spawn(_sid, args, **kwargs):
        assert args[1:] == ['acp', '--gemini-dir', ad.build_cmd('', '', {})[3]]
        assert os.path.isdir(args[3])
        return subprocess.Popen([sys.executable, '-u', '-c', CHILD, case, str(log)], **kwargs)

    with patch.object(ad, '_spawn_process', spawn), patch.object(ad, '_delivery_dispatched',
            side_effect=lambda *args, **kwargs: dispatches.append(kwargs)), patch(
            'engine_adapters.antigravity.shutil.which', return_value=sys.executable):
        def dispatch():
            return ad._turn_dispatch(ctx, ad.build_cmd('', '', {}), {'OPENAI_API_KEY': 'example-only',
                'GOOGLE_API_KEY': 'example-only', 'CAROLINE_SESSION_ID': 'adp_preview'}, None)
        failure = execute(dispatch, ad, sid) if execute else dispatch()
    return ctx, log.read_text(encoding='utf-8').splitlines(), failure, dispatches


def test_first_turn_is_streamed_with_native_completion(adapter, tmp_path):
    ad, sid = adapter
    events = []
    with patch.object(ad.bus, 'publish', side_effect=events.append):
        ctx, frames, error, dispatches = run(adapter, tmp_path, 'first')
    assert not error
    assert frames == ['clean-env', 'initialize', 'session/new', 'session/set_config_option', 'session/prompt']
    assert ctx['parts']['answer_pX']['text'] == 'hello'
    assert ctx['actual_model'] == 'gemini-test'
    assert ctx['native_terminal'] == {'source': 'session/prompt', 'status': 'completed'}
    assert ctx['ms'] >= 50
    stats = [ev['properties'] for ev in events if ev.get('type') == 'session.stats']
    assert len(stats) == 1 and stats[0]['sessionID'] == sid and stats[0]['ms'] == ctx['ms']
    assert dispatches == [{'engine_session_id': 'agy_session'}]


def test_load_reuses_native_session_without_replay(adapter, tmp_path):
    ctx, frames, error, dispatches = run(adapter, tmp_path, 'resume', seeded=True)
    assert not error and len(dispatches) == 1
    assert 'session/load' in frames and 'session/new' not in frames
    assert ctx['parts']['answer_pX']['text'] == 'hello'


@pytest.mark.parametrize('case,seeded', [('wrong-mode', False), ('load-error', True), ('auth', False), ('image', False)])
def test_startup_failure_never_dispatches(adapter, tmp_path, case, seeded):
    saved = [('image', '', '', 'image/png', 'aGVsbG8=')] if case == 'image' else []
    ctx, frames, error, dispatches = run(adapter, tmp_path, case, seeded=seeded, saved=saved)
    assert error and 'session/prompt' not in frames and not dispatches
    assert 'native_terminal' not in ctx
    if seeded:
        assert 'session/new' not in frames
    if case == 'auth':
        assert ctx['engine_failure']['code'] == 'AUTH' and 'untrusted detail' not in error


@pytest.mark.parametrize('case', ['eof', 'unknown-stop'])
def test_missing_terminal_keeps_delivery_unconfirmed(adapter, tmp_path, case):
    ctx, frames, error, dispatches = run(adapter, tmp_path, case)
    assert error and frames.count('session/prompt') == len(dispatches) == 1
    assert 'native_terminal' not in ctx


@pytest.mark.parametrize('choice,result', [(True, 'once'), (False, 'deny'), (None, 'deny')])
def test_permission_routes_single_use_or_denies(adapter, tmp_path, choice, result):
    ad, _ = adapter
    ad.PERMISSION_TIMEOUT = .18 if choice is None else 5

    def control(dispatch, ad, sid):
        out = []
        thread = threading.Thread(target=lambda: out.append(dispatch()))
        thread.start()
        if choice is not None:
            end = time.monotonic() + 3
            while time.monotonic() < end and not ad._pending_ask(sid):
                time.sleep(.01)
            ask, = ad._pending_ask(sid)
            assert not ad.respond_permission(ask['id'], True, sid='different_session')
            assert ad.respond_permission(ask['id'], choice, sid=sid)
            assert not ad.respond_permission(ask['id'], True)
        thread.join(6)
        assert not ad._pending_ask(sid)
        return out[0]

    ctx, frames, error, _ = run(adapter, tmp_path, 'permission', execute=control)
    assert not error and ctx['native_terminal']['status'] == 'completed'
    assert any("'optionId': '" + result + "'" in line for line in frames)
    assert any("'code': -32601" in line for line in frames)
    assert not any("'optionId': 'always'" in line for line in frames)


def test_cancel_reaches_native_turn_and_never_approves(adapter, tmp_path):
    def control(dispatch, ad, sid):
        out = []
        thread = threading.Thread(target=lambda: out.append(dispatch()))
        thread.start()
        end = time.monotonic() + 3
        while time.monotonic() < end and not ad._pending_ask(sid):
            time.sleep(.01)
        assert ad._pending_ask(sid)
        assert ad.abort(sid)['state'] == 'cancelling'
        thread.join(6)
        assert not ad._pending_ask(sid)
        return out[0]

    ctx, frames, error, _ = run(adapter, tmp_path, 'cancel', execute=control)
    assert not error and ctx['native_terminal']['status'] == 'interrupted'
    assert frames.count('session/cancel') == 1
    assert not any("'optionId':" in line for line in frames)


def test_oversized_frame_never_enters_delivery_fence():
    class Proc:
        stdout = io.BytesIO()
        stdin = io.BytesIO()
    conn = AcpConnection(Proc())
    conn.MAX_FRAME = 16
    calls = []
    with pytest.raises(AcpError, match='超限'):
        conn.exchange('session/prompt', {'prompt': 'too big'}, before_send=lambda: calls.append(True))
    assert calls == [] and conn.proc.stdin.getvalue() == b''


def test_registration_and_badge_are_independent():
    assert 'antigravity' in GUI_ENGINES and 'antigravity' in SHEPHERD_ENGINES
    assert SPEC.manifest().get('shepherd') is not False
    frontend = Path(__file__).resolve().parents[2] / 'frontend'
    assert 'brand-antigravity' in (frontend / 'app-events.js').read_text(encoding='utf-8')
    svg = (frontend / 'icons/antigravity-engine.svg').read_text(encoding='utf-8')
    assert svg.count('<use href="#tick"') == 24
    assert '.brand-antigravity' in (frontend / 'style.css').read_text(encoding='utf-8')


def test_message_text_before_a_tool_stays_in_the_process_area(adapter):
    ad, sid = adapter
    ctx = {'sid': sid, 'order': [], 'parts': {}, 'msg_id': 'm'}
    say = lambda text, kind='agent_message_chunk': ad.handle_event({'type': 'agy_update', 'update': {
        'sessionUpdate': kind, 'content': {'type': 'text', 'text': text}}}, ctx)
    say('think', 'agent_thought_chunk')
    say('reading the log.')
    ad.handle_event({'type': 'agy_update', 'update': {'sessionUpdate': 'tool_call',
                     'toolCallId': 'c1', 'name': 'read_file', 'status': 'completed'}}, ctx)
    say('the ')
    say('answer')
    # Before the native terminal every message chunk is still process text.
    assert [ctx['parts'][pid]['type'] for pid in ctx['order']] == ['reasoning', 'reasoning', 'tool', 'reasoning']
    ad.handle_event({'type': 'agy_terminal'}, ctx)
    parts = [(ctx['parts'][pid]['type'], ctx['parts'][pid].get('text')) for pid in ctx['order']]
    assert parts[1] == ('reasoning', 'reading the log.')
    assert parts[3] == ('text', 'the answer')


def test_login_uses_acp_login_with_flag_after_subcommand(tmp_path):
    # agy >= 1.5 rejects a top-level --gemini-dir and exits immediately.
    import engines.antigravity as agy_engine
    opened = []
    with patch.object(agy_engine.SPEC, 'available', return_value=True), \
            patch('engines.antigravity.shutil.which', return_value='/opt/agy'), \
            patch('oscompat.open_system_terminal', opened.append):
        agy_engine.open_login(str(tmp_path))
    profile = agy_engine.profile_dir(str(tmp_path))
    assert opened == ['cd ~ && /opt/agy acp --login --gemini-dir ' + profile]


def test_build_cmd_adds_skip_permissions_only_in_auto_mode(adapter):
    ad, _sid = adapter
    for mode in ('', 'default', 'accept-edits', 'plan'):
        assert '--dangerously-skip-permissions' not in ad.build_cmd('', '', {'mode': mode})
    cmd = ad.build_cmd('', '', {'mode': 'auto'})
    assert cmd[-1] == '--dangerously-skip-permissions'


def test_credentials_probes_acp_login_models_and_cleans_temp_session(tmp_path):
    if os.name == 'nt':
        pytest.skip('Antigravity preview uses a private POSIX CLI profile')
    import engines.antigravity as agy_engine
    agy_engine.invalidate_auth_cache()
    probe_child = r'''
import json, os, sys
case, profile = sys.argv[1:]
def emit(**frame):
    print(json.dumps(dict(jsonrpc='2.0', **frame)), flush=True)
for line in sys.stdin:
    frame = json.loads(line)
    method = frame.get('method')
    if method == 'initialize':
        emit(id=frame['id'], result={'protocolVersion': 1})
    elif method == 'session/new':
        if case == 'unauth':
            emit(id=frame['id'], error={'code': -32000, 'message': 'Authentication required'})
        elif case == 'error':
            emit(id=frame['id'], error={'code': -32603, 'message': 'internal'})
        else:
            conv_dir = os.path.join(profile, 'antigravity-cli', 'conversations')
            os.makedirs(conv_dir, exist_ok=True)
            open(os.path.join(conv_dir, 'probe_sess_1.db'), 'w').close()
            emit(id=frame['id'], result={'sessionId': 'probe_sess_1', 'configOptions': [
                {'id': 'model', 'options': [{'value': 'gemini-3-pro'}, {'value': 'gemini-3-flash'}]}]})
'''
    profile = agy_engine.profile_dir(str(tmp_path))
    calls = []
    real_popen = subprocess.Popen

    def fake_popen(case):
        def _popen(args, **kwargs):
            calls.append(args)
            assert args[1:] == ['acp', '--gemini-dir', profile]
            return real_popen([sys.executable, '-u', '-c', probe_child, case, profile], **kwargs)
        return _popen

    with patch('engines.antigravity.sys.platform', 'darwin'), \
            patch('engines.antigravity.shutil.which', return_value='/opt/agy'):
        with patch('engines.antigravity.subprocess.Popen', side_effect=fake_popen('ok')):
            got = agy_engine.probe_credentials(str(tmp_path), force=True)
        assert got == {'installed': True, 'logged_in': True, 'unknown': False,
                       'supported': True, 'models': ['gemini-3-pro', 'gemini-3-flash']}
        assert not os.path.exists(os.path.join(profile, 'antigravity-cli', 'conversations', 'probe_sess_1.db'))
        # Second call within TTL hits memory cache without spawning again.
        with patch('engines.antigravity.subprocess.Popen', side_effect=AssertionError('should use cache')):
            cached = agy_engine.probe_credentials(str(tmp_path))
        assert cached['logged_in'] is True and cached['models'] == ['gemini-3-pro', 'gemini-3-flash']

        # Invalidate and verify -32000 reports explicitly signed out (not unknown).
        agy_engine.invalidate_auth_cache()
        with patch('engines.antigravity.subprocess.Popen', side_effect=fake_popen('unauth')):
            signed_out = agy_engine.probe_credentials(str(tmp_path))
        assert signed_out == {'installed': True, 'logged_in': False, 'unknown': False,
                              'supported': True, 'models': []}

        # Non-auth error reports unknown rather than falsely saying signed out.
        agy_engine.invalidate_auth_cache()
        with patch('engines.antigravity.subprocess.Popen', side_effect=fake_popen('error')):
            unknown = agy_engine.probe_credentials(str(tmp_path))
        assert unknown == {'installed': True, 'logged_in': False, 'unknown': True,
                           'supported': True, 'models': []}

    agy_engine.invalidate_auth_cache()


def test_open_login_and_note_auth_state_update_cache(tmp_path):
    if os.name == 'nt':
        pytest.skip('Antigravity preview uses a private POSIX CLI profile')
    import engines.antigravity as agy_engine
    agy_engine.invalidate_auth_cache()
    with patch('engines.antigravity.sys.platform', 'darwin'), \
            patch('engines.antigravity.shutil.which', return_value='/opt/agy'), \
            patch('oscompat.open_system_terminal'):
        agy_engine.note_auth_state(True, ['m1', 'm2'])
        got = agy_engine.probe_credentials(str(tmp_path))
        assert got['logged_in'] is True and got['models'] == ['m1', 'm2']
        agy_engine.note_auth_state(False)
        got2 = agy_engine.probe_credentials(str(tmp_path))
        assert got2['logged_in'] is False and got2['unknown'] is False
        agy_engine.note_auth_state(True, ['m1'])
        agy_engine.open_login(str(tmp_path))
        assert agy_engine._AUTH_CACHE['value'] is None
    agy_engine.invalidate_auth_cache()
