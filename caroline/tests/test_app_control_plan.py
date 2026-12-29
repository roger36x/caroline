"""连续执行：步骤校验、目标匹配与风险判断。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from app_control import plan

URL = 'https://demo.test/list'
SITE = plan.origin(URL)


def click(name='编辑', role='button', **extra):
    return {'action': 'click', 'target': {'role': role, 'name': name}, 'expect': {'text': 'x'}, **extra}


def node(name='编辑', role='button', **extra):
    return {'node_id': '1:1', 'role': role, 'name': name, 'visible': True, 'states': {}, **extra}


def page(*nodes, **extra):
    return {'url': URL, 'nodes': list(nodes), 'truncated': False, **extra}


def test_valid_steps_are_normalized():
    steps = plan.validate([click(' 编\n辑 ', 'Button'),
                           {'action': 'fill', 'target': {'role': 'textbox', 'name': '名称'}, 'value': ''}])
    assert steps[0]['target'] == {'role': 'button', 'name': '编 辑'} and steps[1]['value'] == ''


@pytest.mark.parametrize('step', [
    {'action': 'navigate', 'target': {'role': 'link', 'name': 'x'}},
    {'action': 'close', 'target': {'role': 'tab', 'name': 'x'}},
    {'action': 'click', 'target': {'role': 'button', 'name': 'x'}},
    {'action': 'click', 'target': {'role': 'button'}, 'expect': {'text': 'x'}},
    {'action': 'click', 'target': {'node_id': '1:2'}, 'expect': {'text': 'x'}},
    {'action': 'click', 'target': {'role': 'button', 'name': 'x', 'selector': '#a'}, 'expect': {'text': 'x'}},
    click(expect={'timeout_ms': 100}), click(expect={'abort_if': '#x', 'text': 'x'}), click(approved=True),
    {'action': 'fill', 'target': {'role': 'textbox', 'name': 'x'}},
    {'action': 'press', 'target': {'role': 'textbox', 'name': 'x'}, 'key': 'Delete', 'expect': {'text': 'x'}},
])
def test_invalid_step_names_its_position(step):
    with pytest.raises(plan.PlanError, match='第 2 步'):
        plan.validate([click(), step])


@pytest.mark.parametrize('steps', [None, [], [click()], [click()] * 9])
def test_group_size_is_bounded(steps):
    with pytest.raises(plan.PlanError):
        plan.validate(steps)


@pytest.mark.parametrize('document,code', [
    (page(), 'target_not_found'),
    (page(node('编辑名称')), 'target_not_found'),
    (page(node(role='link')), 'target_not_found'),
    (page(node(visible=False)), 'target_not_found'),
    (page(node(), node(node_id='1:2')), 'target_ambiguous'),
    (page(node(), truncated=True), 'page_too_large'),
    (page(node(states={'disabled': True})), 'target_disabled'),
    (page(node(sensitive=True)), 'needs_user'),
    (page(node(), url='https://other.test/list'), 'origin_changed'),
    (page(node(), url='http://demo.test/list'), 'origin_changed'),
    (page(node(), url='about:blank'), 'origin_changed'),
])
def test_unproven_target_stops(document, code):
    with pytest.raises(plan.PlanStop) as stopped:
        plan.match(click(), document, SITE)
    assert stopped.value.code == code


def test_node_id_resolves_duplicates_only_while_the_name_still_matches():
    step = click(target={'role': 'button', 'name': '编辑', 'node_id': '1:2'})
    assert plan.match(step, page(node(), node(node_id='1:2'), truncated=True), SITE)['node_id'] == '1:2'
    with pytest.raises(plan.PlanStop):
        plan.match(step, page(node(), node('删除', node_id='1:2')), SITE)


@pytest.mark.parametrize('target,reason', [
    (node('编辑'), ''), (node('下一页'), ''), (node('Search', type='submit'), ''), (node('取消'), ''),
    (node('部署', 'tab'), ''), (node('华北', 'option'), ''), (node('详情', 'link', href=URL + '?id=1'), ''),
    (node('下一步', type='submit'), 'submits_form'),
    (node('提交'), 'sensitive_name'), (node('删除服务'), 'sensitive_name'), (node('Deploy now'), 'sensitive_name'),
    (node('取消订单'), 'sensitive_name'), (node('关闭'), 'sensitive_name'), (node('删除', 'menuitem'), 'sensitive_name'),
    (node('退出登录', 'link', href=URL), 'sensitive_name'),
    (node('好的'), 'uncertain'), (node(''), 'uncertain'), (node('HPA', 'switch'), 'uncertain'),
    (node('详情', 'link'), 'uncertain'), (node('详情', 'link', href='https://other.test/'), 'uncertain'),
])
def test_only_clearly_harmless_clicks_are_covered(target, reason):
    assert plan.needs_confirmation(click(), target, URL) == reason


def test_enter_is_confirmed_but_typing_is_not():
    press = {'action': 'press', 'key': 'Enter'}
    assert plan.needs_confirmation(press, node(role='textbox'), URL) == 'may_submit'
    assert not plan.needs_confirmation({**press, 'key': 'Escape'}, node(), URL)
    assert not plan.needs_confirmation({'action': 'fill'}, node('删除原因', 'textbox'), URL)
    assert plan.needs_confirmation({'action': 'check'}, node('HPA', 'switch'), URL) == 'uncertain'
