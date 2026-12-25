"""Quota readings: official response shapes, account match and expiry. No live CLI."""
import json
import time

import pytest

import engine_quota as quota
from system import api

FUTURE = int(time.time()) + 86400


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(quota, '_CACHE', {})
    monkeypatch.setattr(quota, '_log', lambda *a: None)


def codex(used=57, resets=FUTURE):
    return {'rateLimits': {'primary': {'usedPercent': used, 'windowDurationMins': 10080, 'resetsAt': resets},
                           'secondary': {'usedPercent': 5, 'windowDurationMins': 300, 'resetsAt': resets}}}


def test_codex_windows_are_told_apart_by_duration():
    value = quota.parse_codex(codex())['']
    assert value['week'] == {'used': 57, 'resets_at': FUTURE} and value['short']['used'] == 5
    assert quota.parse_codex({'rateLimits': {'primary': {'usedPercent': 5, 'windowDurationMins': 300}}}) is None
    assert quota.parse_codex({}) is None


def test_claude_week_and_model_windows():
    value = quota.parse_claude({'rate_limits_available': True, 'rate_limits': {
        'five_hour': None, 'seven_day': {'utilization': 32, 'resets_at': '2026-12-28T14:00:00+00:00'},
        'model_scoped': [{'display_name': 'Example', 'utilization': 28, 'resets_at': None},
                         {'display_name': 'Empty', 'utilization': None}]}})['']
    assert value['week'] == {'used': 32, 'resets_at': 1798466400} and value['short'] is None
    assert value['models'] == [{'name': 'Example', 'used': 28, 'resets_at': None}]
    # API keys and restricted tokens have no plan limits.
    assert quota.parse_claude({'rate_limits_available': False, 'rate_limits': None}) is None


def test_antigravity_groups_have_separate_limits():
    text = ('### Session\n- Total tokens: 0\n\n### Quota\n- **Gemini Models**\n'
            '  - Weekly Limit Remaining: 80% (resets 2026-12-28 22:00 +08)\n'
            '  - Five Hour Limit Remaining: 99.4% (resets 2026-12-25 02:24 PST)\n'
            '- **Claude and GPT models**\n  - Weekly Limit Remaining: 100%\n'
            '- **Later models**\n  - Weekly Limit Remaining: 1%\n')
    value = quota.parse_antigravity(text)
    assert set(value) == {'gemini', 'claude-gpt'}
    assert value['gemini']['week'] == {'used': 20, 'resets_at': 1798466400}
    assert value['claude-gpt']['week'] == {'used': 0, 'resets_at': None}
    assert quota.parse_antigravity('I can help with that.') is None


def test_reads_are_shared_failures_stay_empty_and_expired_windows_hide(monkeypatch):
    calls = []

    def read():
        calls.append(1)
        return quota.parse_codex(codex())
    monkeypatch.setitem(quota._READERS, 'codex', read)
    assert quota.for_menu('codex') == quota.for_menu('codex') and len(calls) == 1
    quota._CACHE['codex'] = (time.monotonic() - quota._TTL - 1, quota.parse_codex(codex()))

    def broken():
        raise OSError('no cli')
    monkeypatch.setitem(quota._READERS, 'codex', broken)
    assert quota.for_menu('codex') == {}   # the old number is not reused
    quota._CACHE['codex'] = (time.monotonic(), quota.parse_codex(codex(resets=int(time.time()) - 1)))
    assert quota.for_menu('codex') == {} and quota.for_menu('unknown') == {}


@pytest.mark.parametrize('account, shown', [('same', True), ('other', False), (None, False)])
def test_pi_shows_codex_quota_only_for_the_same_account(monkeypatch, tmp_path, account, shown):
    (tmp_path / 'codex').mkdir()
    (tmp_path / 'pi').mkdir()
    (tmp_path / 'codex/auth.json').write_text(json.dumps({'tokens': {'account_id': account and 'same'}}))
    (tmp_path / 'pi/auth.json').write_text(json.dumps({'openai-codex': {'accountId': account}}))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'codex'))
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(tmp_path / 'pi'))
    monkeypatch.setitem(quota._READERS, 'codex', lambda: quota.parse_codex(codex()))
    for engine in ('pi', 'freehand'):
        assert set(quota.for_menu(engine)) == ({'openai-codex'} if shown else set())


def test_endpoint_returns_groups_only(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setitem(quota._READERS, 'codex', lambda: quota.parse_codex(codex()))
    handler = SimpleNamespace(headers={}, _send_json=lambda body, status=200: (status, body))
    path = '/workbench/model-services/quota'
    assert api.owns(path, 'GET')
    status, body = api.handle(handler, path, {'engine': ['codex']}, 'GET')
    assert status == 200 and body['groups']['']['week']['used'] == 57
    assert api.handle(handler, path, {}, 'POST')[0] == 405
