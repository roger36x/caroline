"""Capacity must be observed, never guessed from the requested alias or a child model."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from shepherd.model_window import ClaudeWindow, WindowCache


def cache(tmp_path, engine='claude', model='opus', provider='', binding='a', env=None):
    connector = SimpleNamespace(engine=engine, binding={'binding_id': binding}, native_cwd='/fixture',
                                archive=SimpleNamespace(directory=tmp_path))
    return WindowCache(connector, {'model': model, 'provider': provider}, env or {})


@pytest.mark.native
def test_pi_missing_catalog_recovers_only_prior_matching_window(tmp_path):
    from contextlib import closing
    from shepherd_product_fixture import ProductFixture
    with closing(ProductFixture(tmp_path)) as product:
        worker = product.adapter._worker('pi')
        for index, expected in enumerate(('catalog', 'pi_catalog_cache', 'catalog')):
            text = 'first-turn-marker' + ' history item' * 7000 if index == 0 else 'continue'
            ctx = product.context('pi', text)
            window = (443000, 0, 320000)[index]
            catalog = {'models':[{'id':'fixture/fixture','contextWindow':window}]} if window else {}
            with patch.object(worker, 'options_catalog', return_value=catalog):
                assert product.dispatch('pi', ctx, use_real_catalog=True) is None
            diag = ctx['_shepherd_runner'].connector.admission
            assert diag['window_source'] == expected
            assert diag['planning_window'] == (window or 443000)
            assert not diag['reason']
            if index:
                assert diag['history_tokens'] > 16384
                assert 'first-turn-marker' in str(product.model.requests[-1])
        assert len(product.model.requests) == 3


def test_parent_result_uses_actual_model_not_alias_or_child():
    tracker = ClaudeWindow('session')
    assistant = dict(type='assistant', session_id='session', message={'model':'actual'})
    result = dict(type='result', subtype='success', session_id='session', modelUsage={
        'opus':{'contextWindow':300000}, 'actual':{'contextWindow':250000}, 'child':{'contextWindow':900000}})
    tracker.observe(result)
    assert tracker.window == 0
    tracker.observe(assistant)
    tracker.observe(dict(assistant, parent_tool_use_id='tool', message={'model':'child'}))
    tracker.observe(dict(assistant, message={'model':'<synthetic>'}))
    for changed in ({'is_error':True}, {'subtype':'error'}, {'session_id':'other'},
                    {'parent_tool_use_id':'tool'}, {'modelUsage':{'child':{'contextWindow':500000}}}):
        tracker.observe({**result, **changed})
        assert tracker.window == 0
    tracker.observe(result)
    assert tracker.window == 250000


@pytest.mark.parametrize('bad', [False, True, None, '100000', 1.25, 0, -5, 2**40, {}, []])
def test_invalid_windows_are_not_reused(tmp_path, bad):
    tracker = ClaudeWindow('s')
    tracker.observe(dict(type='assistant', session_id='s', message={'model':'actual'}))
    tracker.observe(dict(type='result', session_id='s', subtype='success',
                         modelUsage={'actual':{'contextWindow':bad}}))
    assert tracker.window == 0
    hint = cache(tmp_path)
    hint.save(bad)
    assert not hint.path.exists()


def test_cache_is_private_and_bound_to_route(tmp_path):
    hint = cache(tmp_path)
    hint.save(250000)
    assert 'opus' not in hint.path.read_text() and '/fixture' not in hint.path.read_text()
    assert cache(tmp_path).resolve(0, 0) == (250000, 'claude_usage')
    assert hint.resolve(0, 200000) == (200000, 'configured')
    assert hint.resolve(0, 400000) == (250000, 'claude_usage')
    for change in ({'provider':'other'}, {'env':{'ANTHROPIC_BASE_URL':'https://fixture.invalid'}},
                   {'model':'sonnet'}, {'binding':'b'}, {'model':''}, {'model':'default'}, {'engine':'pi'}):
        assert cache(tmp_path, **change).resolve(0, 0) == (0, 'unknown')
    hint.path.write_text('bad json')
    assert hint.load() == 0
    with patch('shepherd.model_window._replace_json', side_effect=OSError):
        hint.save(400000)  # No side effect on a committed turn.


@pytest.mark.parametrize('engine,ttl,source', [('pi',1800,'pi_catalog_cache'), ('claude',86400,'claude_usage')])
def test_window_expires_without_refresh_from_cache_hits(tmp_path, engine, ttl, source):
    hint = cache(tmp_path, engine)
    with patch('shepherd.model_window.time.time', return_value=100):
        hint.save(443000)
    with patch('shepherd.model_window.time.time', return_value=99+ttl):
        assert hint.resolve(0, 0) == (443000, source)
        assert hint.resolve(100000, 0) == (100000, 'catalog')
        hint.save(0)
    with patch('shepherd.model_window.time.time', return_value=100+ttl):
        assert hint.resolve(0, 0) == (0, 'unknown')
        assert hint.resolve(0, 200000) == (200000, 'configured')
