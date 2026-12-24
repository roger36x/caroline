"""“安排”入口、页面边界与手机布局的结构回归。"""
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[2]
INDEX = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
NAV = (ROOT / "frontend/app-rail-nav.js").read_text(encoding="utf-8")
TOP = (ROOT / "frontend/app-rail-topnav.js").read_text(encoding="utf-8")
PAGE = (ROOT / "frontend/app-panel-arrangements.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend/style.css").read_text(encoding="utf-8")
API = (ROOT / "caroline/lib/arrangement/api.py").read_text(encoding="utf-8")
SCHEDULER = (ROOT / "caroline/lib/arrangement/scheduler.py").read_text(encoding="utf-8")
BUNDLE = (ROOT / "caroline/lib/frontend_bundle.py").read_text(encoding="utf-8")
BOOT = (ROOT / "caroline/lib/ui_boot.py").read_text(encoding="utf-8")
PEERS = (ROOT / "caroline/lib/larkbot/peers.py").read_text(encoding="utf-8")


def test_sidebar_is_arrangements_not_workflow_task_aggregation():
    assert 'id="fx-tasks"' in INDEX
    assert '<span data-desk-key="nav.arrangements">安排</span></button>' in INDEX
    assert 'id="arrangement-cnt"' not in INDEX
    assert '$("#arrangement-cnt")' not in PAGE
    assert 'id="task-cnt"' not in INDEX
    assert "openArrangementsPage();" in NAV
    assert '_resourceIsOpen("arrangements")' in NAV


def test_navigation_replays_arrangements_and_keeps_legacy_tasks_internal():
    assert 'e.kind === "arrangements"' in TOP
    assert "openArrangementsPage()" in TOP
    assert 'e.kind === "tasks"' in TOP  # 老历史仍可回放，不再是侧栏入口
    assert 'entry.kind === "arrangements"' in TOP


def test_page_unifies_user_schedules_and_workshop_system_agents():
    assert 'api("/workbench/arrangements"' in PAGE
    assert '/workbench/lark-bot/agents' not in PAGE
    assert 'api("/workbench/agents/status"' in PAGE
    assert '_arrSysCards(_arrCache.system || {})' in PAGE
    assert "matchingSystem.map(_arrSysCard)" in PAGE
    assert "_arrSysRenderResource" in PAGE
    assert 'c.kind === "memory"' in PAGE
    assert 'c.kind === "lark"' not in PAGE
    assert 'backLabel: "系统安排"' in PAGE
    assert '<span class="agp-sec-title">系统安排</span>' not in PAGE
    assert '<div class="arr-list-head"><b>随 Caroline 运行</b>' in PAGE
    assert '<span class="agp-sec-title">系统 Agents</span>' not in PAGE
    assert 'row_kind: "system"' not in PAGE
    assert "被 @ 或话题消息" not in PAGE
    assert "新建安排" in PAGE
    assert "data-new" in PAGE


def test_system_arrangement_detail_keeps_the_home_page_frame():
    assert 'body.className = "md wf-page arrangements-page";' in PAGE
    assert 'bodyClass: "md wf-page arrangements-page arr-sys-resource-page"' in PAGE
    assert 'bodyClass: "md arrangements-page agents-page agp-resource-page"' not in PAGE
    assert ".arrangements-page.agp-resource-page { max-width: 680px !important; }" not in CSS


def test_search_waits_for_ime_composition():
    assert "oncompositionstart" in PAGE
    assert "oncompositionend" in PAGE
    assert "!e.isComposing" in PAGE


def test_schedule_form_is_message_target_and_time():
    form = PAGE[PAGE.index("function _arrEditSheet("):]
    assert '<button class="arr-primary" type="submit">保存</button>' in form
    assert 'class="arr-compose-foot"' in form and 'name="target" required' in form
    assert '<label for="arr-kind">频率</label>' in form
    assert 'editing ? "配置安排" : "新建安排"' in form and 'editing ? "PUT" : "POST"' in form
    assert "到点以你的身份发送" in form
    for retired in ("试运行", "最长执行时间", 'name="agent"', "/workbench/arrangements/test"):
        assert retired not in PAGE


def test_new_schedule_has_desk_assisted_and_manual_entries():
    assert 'label: "用 Caroline 创建"' in PAGE
    assert 'label: "手动设置"' in PAGE
    assert 'newHtmlSessionWithPrompt({ domain: DESKTOP }, `${_ARR_CREATE_PROMPT}' in PAGE
    assert 'task: true' not in PAGE[PAGE.index("async function _arrCreateWithDesk"):
                                   PAGE.index("function _arrTargetOptions")]
    assert 'make-arrangement skill' in PAGE


def test_only_the_page_marks_requests_as_the_user():
    script = (ROOT / ".claude/skills/make-arrangement/scripts/create_arrangement.py").read_text(encoding="utf-8")
    assert '"X-Caroline-Settings": "1"' in PAGE
    assert "X-Caroline-Settings" not in script
    assert 'data-act="confirm">确认并启用' in PAGE


def test_runtime_actions_are_wired_without_popup_windows():
    for action in ('/run${at}', '/toggle${at}', '/confirm${at}', 'method: "DELETE"'):
        assert action in PAGE
    assert "window.open" not in PAGE
    assert 'aria-label="关闭"' in PAGE
    assert 'e.key === "Escape"' in PAGE


def test_mobile_has_twenty_pixel_visual_gutter_and_bottom_sheet():
    assert "margin-left: -8px; margin-right: 6px" in CSS
    assert "得到物理上左右各 20px" in CSS
    assert ".arr-freq { flex-wrap: wrap; }" in CSS
    assert "border-radius: 16px 16px 0 0" in CSS


def test_editor_sheet_uses_single_physical_hairline_for_all_colored_edges():
    assert ".arr-sheet {" in CSS
    assert "border: var(--menu-hairline) solid var(--lift-18)" in CSS
    assert "border: var(--menu-hairline) solid var(--border-base)" in CSS
    assert ".arr-test.testing { border-width: var(--menu-hairline)" in CSS
    assert ".arr-test.passed { border-width: var(--menu-hairline)" in CSS
    assert ".arr-test.failed { border-width: var(--menu-hairline)" in CSS
    assert ".arr-run-error { margin-top: 15px; padding: 11px 12px; border: var(--menu-hairline)" in CSS
    assert "border: var(--menu-hairline) solid var(--border-base); border-radius: 10px; background: var(--ink-10)" in CSS
    assert ".arr-field select { appearance: none; -webkit-appearance: none" in CSS
    assert "box-shadow: none" in CSS


def test_custom_repeat_form_serialization_and_summary():
    script = PAGE + r'''
const assert = require("node:assert/strict");
const values = {kind: "custom", repeat_unit: "week", repeat_every: "2", time: "10:35",
  start_date: "2030-01-02", ending: "date", end_date: "2030-12-31"};
const form = {elements: Object.fromEntries(Object.entries(values).map(([k,v]) => [k,{value:v}])),
  querySelectorAll: () => [{value:"4"}, {value:"0"}]};
const trigger = _arrFormTrigger(form);
assert.deepEqual(trigger, {kind:"custom", unit:"week", every:2, time:"10:35",
  start_date:"2030-01-02", end_date:"2030-12-31", weekdays:[0,4]});
assert.match(_arrTrigger(trigger), /每 2 周.*周一.*周五.*10:35/);
assert.match(_arrTrigger(trigger), /2030-12-31（含当天）/);
form.elements.repeat_unit.value = "month";
form.elements.ending.value = "never";
const monthly = _arrFormTrigger(form);
assert.equal(monthly.weekdays, undefined);
assert.equal(monthly.end_date, undefined);
assert.match(_arrTrigger(monthly), /永不截止/);
assert.match(_arrTrigger(monthly), /月末/);
form.elements.kind.value = "manual";
assert.deepEqual(_arrFormTrigger(form), {kind:"manual"});
'''
    subprocess.run(["node"], input=script, check=True, capture_output=True, text=True, encoding="utf-8")


def test_custom_repeat_hidden_fields_do_not_block_other_frequencies():
    assert 'repeat.hidden = !custom; repeat.disabled = !custom;' in PAGE
    assert 'el.disabled = !custom || !weekly' in PAGE
    assert '请至少选择一个星期' in PAGE
    assert 'until.disabled = !custom || until.hidden' in PAGE
    assert 'until.min = form.elements.start_date.value' in PAGE
    assert 'form.elements.repeat_unit.value = trig.unit || "week"' in PAGE
    assert 'aria-live="polite"' in PAGE
    assert 'repeat(7, minmax(0, 1fr))' in CSS
    assert 'input:checked + span { background: var(--ink-85); color: var(--ink-10); }' in CSS


def test_frontend_bundle_and_backend_router_include_arrangements():
    assert '"app-panel-arrangements.js"' in BUNDLE
    assert "arrangement_api" in BOOT
    assert "/workbench/arrangements" not in PEERS     # 目标是本机会话，不跨端转发
