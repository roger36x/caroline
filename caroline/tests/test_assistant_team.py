import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import assistant_team
import event_store
import task_ledger
import tasks

ENTRY = {"id": "alpha", "kind": "assistant", "name": "甲", "session": "lead"}
INDEX = {
    "lead": {"domain": "alpha", "engine": "claude"},
    "kid1": {"domain": "alpha", "assistant_parent": "alpha", "assistant_child_name": "UI",
             "engine": "pi", "time": {"created": 1}},
    "kid2": {"domain": "alpha", "assistant_parent": "alpha", "assistant_child_name": "Icon",
             "engine": "antigravity", "time": {"created": 2}},
    "pending": {"domain": "alpha", "assistant_parent": "alpha", "shepherd_fork_pending": True},
    "other": {"domain": "beta", "assistant_parent": "beta", "assistant_child_name": "X"},
}


def _team():
    return assistant_team.resolve(INDEX, "alpha", ENTRY)


def _repo(tmp_path):
    root = str(tmp_path / "workspace")
    os.makedirs(os.path.join(root, "domains", "alpha"))
    return root, str(tmp_path / "data")


def _state(root, tid):
    return next(x for x in tasks.read_tasks(tasks.tasks_md_path("alpha", root)) if x["t"] == tid)["state"]


def test_resolve_lists_only_ready_children_of_this_assistant():
    team = _team()
    assert team["leader"] == "lead" and list(team["members"]) == ["kid1", "kid2"]
    assert team["members"]["kid1"] == {"name": "UI", "engine": "pi"}
    assert assistant_team.resolve(INDEX, "alpha", {"id": "alpha", "kind": ""}) == {}


def test_find_member_by_name_or_session_prefix():
    team = _team()
    assert assistant_team.find_member(team, "ui")[0] == "kid1"
    assert assistant_team.find_member(team, "kid2")[0] == "kid2"
    assert assistant_team.find_member(team, "nobody")[2].startswith("找不到这个子助理")
    assert assistant_team.find_member({}, "UI")[2] == "当前助理没有子助理，无法指派"


def test_leader_assigns_member_submits_leader_accepts(tmp_path):
    root, data = _repo(tmp_path)
    team = _team()
    item, row, err = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "对齐边距", "assign": "UI"}, {"id": "lead"}, team=team)
    assert not err and row["assignee"] == {"id": "kid1", "name": "UI"}
    tid = item["t"]

    item, row, err = task_ledger.apply(data, root, "alpha",
        {"intent": "complete", "task_id": tid, "done": "左右边距相等"}, {"id": "kid1"}, team=team)
    assert not err and row["acceptance"] == "pending" and row["leader_notice"] == "submitted"
    assert item["state"] == "doing" and _state(root, tid) == "doing"

    hint = task_ledger.consume_team_hint(data, root, "alpha")
    assert hint.startswith("〈子助理进展〉") and tid in hint and '"event":"submitted"' in hint
    assert '"member":"UI"' in hint and "左右边距相等" in hint
    assert task_ledger.consume_team_hint(data, root, "alpha") == ""  # 只提醒一次

    item, row, err = task_ledger.apply(data, root, "alpha",
        {"intent": "complete", "task_id": tid}, {"id": "lead"}, team=team)
    assert not err and item["state"] == "done" and "acceptance" not in row
    # 已关闭的任务不因子助理重复提交而重开
    item, row, err = task_ledger.apply(data, root, "alpha",
        {"intent": "complete", "task_id": tid}, {"id": "kid1"}, team=team)
    assert not err and _state(root, tid) == "done"

    intents = [r["intent"] for r in event_store.trace(data, tid, "alpha")["rows"]]
    assert intents == ["create", "submit", "complete"]
    rows = event_store.trace(data, tid, "alpha")["rows"]
    assert rows[0]["after"]["assignee"] == "UI" and rows[1]["after"]["acceptance"] == "待验收"


def test_leader_can_return_a_submitted_task(tmp_path):
    root, data = _repo(tmp_path)
    team = _team()
    item, _, _ = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "画头像", "assign": "kid2"}, {"id": "lead"}, team=team)
    tid = item["t"]
    task_ledger.apply(data, root, "alpha", {"intent": "complete", "task_id": tid}, {"id": "kid2"}, team=team)
    _, row, err = task_ledger.apply(data, root, "alpha",
        {"intent": "progress", "task_id": tid, "next": "补深色版"}, {"id": "lead"}, team=team)
    assert not err and "acceptance" not in row and "leader_notice" not in row
    assert row["assignee"]["id"] == "kid2" and row["next"] == "补深色版"
    assert task_ledger.consume_team_hint(data, root, "alpha") == ""


def test_member_cannot_assign_and_owns_what_it_creates(tmp_path):
    root, data = _repo(tmp_path)
    team = _team()
    _, _, err = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "转交", "assign": "Icon"}, {"id": "kid1"}, team=team)
    assert err == "只有主助理可以指派任务"
    _, _, err = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "指给不存在的人", "assign": "nobody"}, {"id": "lead"}, team=team)
    assert err and tasks.read_tasks(tasks.tasks_md_path("alpha", root)) == []  # 不留孤儿任务
    item, row, err = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "用户直接交代的事"}, {"id": "kid1"}, team=team)
    assert not err and row["assignee"]["id"] == "kid1"
    _, row, _ = task_ledger.apply(data, root, "alpha",
        {"intent": "block", "task_id": item["t"], "blocker": "等设计稿"}, {"id": "kid1"}, team=team)
    assert row["leader_notice"] == "blocked"
    hint = task_ledger.consume_team_hint(data, root, "alpha")
    assert '"event":"blocked"' in hint and "等设计稿" in hint


def test_without_team_completion_is_unchanged(tmp_path):
    root, data = _repo(tmp_path)
    item, _, _ = task_ledger.apply(data, root, "alpha", {"intent": "create", "title": "普通任务"}, {"id": "s1"})
    item, row, err = task_ledger.apply(data, root, "alpha", {"intent": "complete", "task_id": item["t"]}, {"id": "s1"})
    assert not err and item["state"] == "done" and "assignee" not in row and "acceptance" not in row


def test_user_marking_done_replaces_acceptance(tmp_path):
    root, data = _repo(tmp_path)
    team = _team()
    item, _, _ = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "界面关闭", "assign": "UI"}, {"id": "lead"}, team=team)
    task_ledger.apply(data, root, "alpha", {"intent": "complete", "task_id": item["t"]}, {"id": "kid1"}, team=team)
    task_ledger.ui_override(data, "alpha", item["t"], state="done")
    row = task_ledger.get(data, "alpha", item["t"])
    assert "acceptance" not in row and "leader_notice" not in row


def test_segments_for_leader_member_and_outsider(tmp_path):
    root, data = _repo(tmp_path)
    team = _team()
    a, _, _ = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "对齐边距", "assign": "UI", "next": "先量左侧"}, {"id": "lead"}, team=team)
    b, _, _ = task_ledger.apply(data, root, "alpha",
        {"intent": "create", "title": "画头像", "assign": "Icon"}, {"id": "lead"}, team=team)
    task_ledger.apply(data, root, "alpha", {"intent": "complete", "task_id": b["t"]}, {"id": "kid2"}, team=team)
    rows = task_ledger.team_rows(data, root, "alpha")

    lead = assistant_team.segment(team, "lead", rows)
    assert "### 子助理" in lead and "UI（pi，`kid1`）" in lead
    assert f"{a['t']} 对齐边距 [进行中]" in lead and f"{b['t']} 画头像 [待验收]" in lead
    kid = assistant_team.segment(team, "kid1", rows)
    assert "助理「甲」的子助理「UI」" in kid and "下一步：先量左侧" in kid and "画头像" not in kid
    assert assistant_team.segment(team, "stranger", rows) == ""
    assert assistant_team.segment({**team, "members": {}}, "lead", rows) == ""

    gone = {**team, "members": {"kid2": team["members"]["kid2"]}}
    assert "负责人已清除" in assistant_team.segment(gone, "lead", rows)
    en = assistant_team.segment(team, "lead", rows, "en")
    assert "### Sub-assistants" in en and "awaiting acceptance" in en
    import re
    assert not re.search(r"[一-鿿]", en.replace("对齐边距", "").replace("画头像", ""))
