"""项目记忆的时效与事项核销：读取时计算时效，事项有据才核销、可重开、不静默消失。"""
import os

from memory_engine import claims, event_input, project_memory as pm
from memory_engine.frontmatter import read_note

from test_project_memory_events import WS, body_of, engine, ev, make_host, write_model

PENDING = ("### 待决定\n\n- **同步与重启**：是否现在同步并重启后端。\n- **提交方式**：未提交改动是否分笔提交。\n\n"
           "### 待操作\n\n- **验收审批卡**：刷新页面确认灰底和三行回执。")
RULES = ["删除助理须确认，只归档不删外部目录。", "内部交付走 预览站点 的 caroline 别名。"]


def build(tmp_path, mem_root, monkeypatch, rows, tasks=(), pending=PENDING):
    """先生成一版带三项待办、两条约束的底图。"""
    host = make_host(tmp_path, mem_root, rows, tasks)
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(RULES, pending=pending), [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    return host


def table_of(host, mem_root):
    return {claims.title(c["text"]): c for c in pm.read_view(
        mem_root, WS, events=host.events, tasks=host.tasks)["claims"]["changes"]}


def ids_of(mem_root):
    fm, body = read_note(pm.model_path(mem_root, WS))
    table, _ = claims.load(mem_root, WS, body.strip(), fm.get("claims_ver"), rows=[])
    return {claims.title(c["text"]): c["id"] for c in table.values()}


def test_freshness_is_computed_at_read_time_and_never_claims_caught_up_with_unread_rows(
        tmp_path, mem_root, monkeypatch):
    rows = [ev(1), ev(2)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    fm, _ = read_note(pm.model_path(mem_root, WS))
    assert fm["caught_up"] is True
    assert "已追平" in pm.project_context(mem_root, WS, events=host.events)
    # 生成之后追加的流水：frontmatter 仍写着 caught_up，读取时不得照抄。
    rows.append(ev(3))
    rows.append(ev(4, type="task", task_id="a1", intent="progress", revision=2, actor="x"))
    text = pm.project_context(mem_root, WS, events=host.events)
    assert "之后新增 2 条尚未整理进正文" in text and "已追平" not in text
    assert pm.read_view(mem_root, WS, events=host.events)["freshness"]["unread"] == 2


def test_unreadable_event_log_reports_unverified_and_shows_no_marks(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    rows.append(ev(2, kind="决定", closes=[ids_of(mem_root)["同步与重启"]]))

    def broken(_ws):
        raise OSError("disk")
    text = pm.project_context(mem_root, WS, events=broken)
    assert "无法核实" in text and "已追平" not in text and "已办结" not in text
    assert "无法核实" in pm.project_context(mem_root, WS)
    view = pm.read_view(mem_root, WS, events=broken)
    assert view["freshness"]["state"] == "unknown" and view["claims"] is None


def test_late_row_inside_race_window_and_month_boundary_count_as_unread(tmp_path, mem_root, monkeypatch):
    rows = [ev(10, ts="2026-11-30T23:59:58+08:00")]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    # 编号早于游标、但落在迟到窗口内且没读过的行，以及跨月的新行，都算未读。
    late = dict(ev(10), id="ev_%011x%08x" % (1_000_000 + 10 * 10_000 - 3000, 99), text="迟到")
    rows.insert(0, late)
    rows.append(ev(11, ts="2026-12-01T00:00:03+08:00"))
    assert pm.read_view(mem_root, WS, events=host.events)["freshness"]["unread"] == 2


def test_failed_rewrite_is_reported_with_previous_text_kept(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    rows.append(ev(2))
    monkeypatch.setattr(pm, "run_engine", engine([None]))
    pm.refresh(host, workspaces=[WS], force=True)
    state = pm.load_state(pm.state_path(mem_root))
    state["workspace_errors"][WS]["ts"] += 5  # 与上一次成功同秒时也能分出先后
    pm.save_state(pm.state_path(mem_root), state)
    text = pm.project_context(mem_root, WS, events=host.events)
    assert "上次整理失败（invalid-output），正文沿用上一版" in text and "之后新增 1 条" in text


def test_published_body_has_no_anchors_and_every_item_is_registered(tmp_path, mem_root, monkeypatch):
    host = build(tmp_path, mem_root, monkeypatch, [ev(1)])
    fm, body = read_note(pm.model_path(mem_root, WS))
    assert "<!--" not in body and fm["claims_ver"] == 1
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    assert view["claims"]["counts"] == {"decisions": 2, "actions": 1, "doubt": 0, "closed": 0,
                                        "overflow": 0, "tracked": 5}
    assert view["claims"]["body"] == view["body"]


def test_round_pointer_closes_item_and_user_can_reopen(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    target = ids_of(mem_root)["同步与重启"]
    rows.append(ev(2, kind="决定", text="用户同意同步并重启", ref="conv#445", closes=[target]))
    text = pm.project_context(mem_root, WS, events=host.events, tasks=host.tasks)
    assert "- 〔已办结：第 445 轮记录〕 **同步与重启**" in text
    assert "1 项已有办结依据，0 项存疑" in text
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    assert view["claims"]["counts"]["decisions"] == 1
    # “提出”“受阻”不是结果，不能核销；指向不存在的编号也无效。
    rows.append(ev(3, kind="提出", closes=[ids_of(mem_root)["提交方式"]]))
    assert pm.read_view(mem_root, WS, events=host.events)["claims"]["counts"]["decisions"] == 1
    claims.user_action(mem_root, WS, target, "reopen")
    view = pm.read_view(mem_root, WS, events=host.events)
    assert view["claims"]["counts"]["decisions"] == 2 and "已办结" not in view["claims"]["body"]


def test_corrected_evidence_downgrades_to_uncertain_unless_other_evidence_stands(
        tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    target = ids_of(mem_root)["同步与重启"]
    first = ev(2, kind="决定", ref="conv#10", closes=[target])
    rows += [first, ev(3, type="fix", target=first["id"], text="并没有同意")]
    row = table_of(host, mem_root)["同步与重启"]
    assert row["state"] == "doubt" and "后来被修正或取代" in row["basis"]
    # 另一条独立证据仍然成立时，保持已办结。
    rows.append(ev(4, kind="完成", ref="conv#12", closes=[target]))
    row = table_of(host, mem_root)["同步与重启"]
    assert row["state"] == "closed" and row["basis"] == "第 12 轮记录"


def test_done_task_closes_linked_item_and_reopened_task_reopens_it(tmp_path, mem_root, monkeypatch):
    task_row = ev(1, type="task", task_id="a1", intent="create", revision=1, actor="user",
                  after={"title": "验收审批卡", "state": "review"})
    rows, tasks = [task_row], [{"t": "a1", "title": "验收审批卡", "state": "review"}]
    host = make_host(tmp_path, mem_root, rows, tasks)
    linked = PENDING.replace("三行回执。", "三行回执。 <!--m:new %s-->" % task_row["id"])
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(RULES, pending=linked), [])]))
    pm.refresh(host, workspaces=[WS], force=True)
    assert pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)["claims"]["counts"]["actions"] == 1
    tasks[0]["state"] = "done"
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    assert view["claims"]["counts"]["actions"] == 0
    assert "〔已办结：任务 a1 已完成〕 **验收审批卡**" in view["claims"]["body"]
    # 任务账本读不到时不按任务核销。
    assert pm.read_view(mem_root, WS, events=host.events, tasks=None)["claims"]["counts"]["actions"] == 1
    tasks[0]["state"] = "doing"
    assert pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)["claims"]["counts"]["actions"] == 1


def test_kept_item_can_be_linked_to_a_ledger_task_but_not_to_an_unknown_one(tmp_path, mem_root, monkeypatch):
    rows, tasks = [ev(1)], [{"t": "a1", "title": "验收审批卡", "state": "review"}]
    host = build(tmp_path, mem_root, monkeypatch, rows, tasks)
    ids = ids_of(mem_root)
    rows.append(ev(2))
    linked = (PENDING.replace("三行回执。", "三行回执。 <!--m:%s task:a1-->" % ids["验收审批卡"])
              .replace("是否分笔提交。", "是否分笔提交。 <!--m:%s task:zz-->" % ids["提交方式"]))
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(RULES, pending=linked), [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    tasks[0]["state"] = "done"
    tasks.append({"t": "zz", "title": "后来才建的任务", "state": "done"})
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    assert [row["title"] for row in view["claims"]["changes"]] == ["验收审批卡"]
    assert view["claims"]["counts"]["decisions"] == 2


def test_item_dropped_without_evidence_is_kept_outside_the_body_as_uncertain(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    ids = ids_of(mem_root)
    rows.append(ev(2, kind="完成", text="做了一些事"))
    seen = {}

    def rewrite(item):
        seen["previous"] = open(pm._annotated_previous(mem_root, WS, item), encoding="utf-8").read()
        kept = ("### 待决定\n\n- **提交方式**：未提交改动是否分笔提交。 <!--m:%s-->" % ids["提交方式"])
        return body_of(["- 删除助理须确认。 <!--m:%s-->" % ids[claims.title(RULES[0])]][0][2:].splitlines(),
                       pending=kept), []
    monkeypatch.setattr(pm, "run_engine", engine([rewrite]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    for claim_id in ids.values():
        assert "<!--m:%s-->" % claim_id in seen["previous"]
    fm, body = read_note(pm.model_path(mem_root, WS))
    assert "同步与重启" not in body and "<!--" not in body and fm["claims_ver"] == 2
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    loose = {row["title"]: row for row in view["claims"]["overflow"]}
    assert set(loose) == {"同步与重启", "验收审批卡", claims.title(RULES[1])}
    assert all(row["state"] == "doubt" and "没有办结依据" in row["basis"] for row in loose.values())
    # 计数仍包含它们：移出正文不等于办结。
    assert view["claims"]["counts"]["decisions"] == 2 and view["claims"]["counts"]["actions"] == 1
    text = pm.project_context(mem_root, WS, events=host.events, tasks=host.tasks)
    assert "另有 3 项未结事项不在正文中" in text and "**同步与重启**" in text
    # 用户确认办结后才真正结束。
    claims.user_action(mem_root, WS, loose["同步与重启"]["id"], "close")
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    assert "同步与重启" not in {row["title"] for row in view["claims"]["overflow"]}
    assert view["claims"]["recent"][0]["basis"] == "用户确认"


def test_removal_with_cited_decision_or_done_task_is_accepted(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    tasks = [{"t": "a1", "title": "任务", "state": "done"}]
    host = build(tmp_path, mem_root, monkeypatch, rows, tasks)
    ids = ids_of(mem_root)
    decided = ev(2, kind="决定", text="交付改走新通道，不再用 预览站点")
    done = ev(3, type="task", task_id="a1", intent="complete", revision=3, actor="x", after={"state": "done"})
    rows += [decided, done]

    def rewrite(_item):
        keep = "\n".join("- %s <!--m:%s-->" % (line, ids[claims.title(line)]) for line in RULES[:1])
        body = body_of(keep + "\n- 交付走新通道。 <!--m:new %s-->" % decided["id"],
                       pending="### 待决定\n\n- **同步与重启**：是否现在同步。 <!--m:%s-->\n"
                               "- **提交方式**：是否分笔提交。 <!--m:%s-->" % (ids["同步与重启"], ids["提交方式"]))
        return body, []
    resolved = ["%s %s" % (ids[claims.title(RULES[1])], decided["id"]), "%s %s" % (ids["验收审批卡"], done["id"])]
    original = pm._stamp

    def stamp(staging, target, item=None):
        fm, body = read_note(staging)
        fm["resolved"] = resolved
        pm.write_note(staging, fm, body)
        return original(staging, target, item)
    monkeypatch.setattr(pm, "_stamp", stamp)
    monkeypatch.setattr(pm, "run_engine", engine([rewrite]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    fm, _ = read_note(pm.model_path(mem_root, WS))
    assert "resolved" not in fm
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    assert view["claims"]["overflow"] == [] and view["claims"]["counts"]["doubt"] == 0
    assert {row["title"] for row in view["claims"]["recent"]} == {claims.title(RULES[1]), "验收审批卡"}


def test_output_without_any_anchor_is_rejected_when_previous_items_were_anchored(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    rows.append(ev(2))
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(["全新的一条。"]), [])]))
    assert "输出无效" in pm.refresh(host, workspaces=[WS], force=True)
    assert read_note(pm.model_path(mem_root, WS))[0]["claims_ver"] == 1


def test_missing_anchor_is_matched_by_text_and_merge_keeps_both_ids(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    ids = ids_of(mem_root)
    rows.append(ev(2))
    merged = "- 删除助理须确认，只归档；内部交付走 预览站点。 <!--m:%s %s-->" % (
        ids[claims.title(RULES[0])], ids[claims.title(RULES[1])])
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(merged, pending=PENDING), [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    view = pm.read_view(mem_root, WS, events=host.events, tasks=host.tasks)
    assert view["claims"]["overflow"] == [] and view["claims"]["counts"]["tracked"] == 4
    assert ids_of(mem_root)["同步与重启"] == ids["同步与重启"]


def test_interrupted_publish_is_ignored_and_first_seen_body_is_seeded(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    before = ids_of(mem_root)
    # 变更记录已写、正文尚未替换时中断：这条记录不在版本链上。
    claims.append_ops(mem_root, WS, [{"op": "publish", "ver": 2, "base": 1, "at": "2026-12-21T10:00:00+08:00",
                                      "drop": [], "placed": [], "add": [{"id": "m_zzzz", "kind": "todo",
                                                                         "text": "幽灵事项"}]}])
    assert ids_of(mem_root) == before
    assert claims.next_ver(claims.read_ops(mem_root, WS)) == 3
    # 没有登记过的旧底图：第一次整理前登记其中的条目。
    os.remove(claims._path(mem_root, WS))
    assert claims.seed(mem_root, WS, read_note(pm.model_path(mem_root, WS))[1]) == 6
    assert claims.seed(mem_root, WS, "") == 0


def test_open_items_for_round_pointing_and_digest_knowledge(tmp_path, mem_root, monkeypatch):
    ask = ev(1, kind="提出", text="是否删除备份分支", ref="conv#3")
    rows = [ask]
    host = make_host(tmp_path, mem_root, rows)
    sourced = PENDING + "\n- **备份分支**：是否删除。 <!--m:new %s-->" % ask["id"]
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(RULES, pending=sourced), [ask["id"]])]))
    pm.refresh(host, workspaces=[WS], force=True)
    later = ev(2, kind="受阻", text="推送被拒绝")
    rows.append(later)
    listed = pm.open_items(mem_root, WS, rows)
    assert [row["kind"] for row in listed].count("待决定") == 2 and listed[-1] == {
        "id": later["id"], "kind": "受阻", "text": "推送被拒绝"}
    assert ask["id"] not in {row["id"] for row in listed}
    assert pm.entry_knowledge(mem_root, WS, rows) == ({}, {ask["id"]})
    # 指向来源条目的记录：该条目是事项唯一的提问来源时，等同于指向事项。
    rows.append(ev(3, kind="决定", text="删除", ref="conv#9", closes=[ask["id"], later["id"]]))
    settled, _adopted = pm.entry_knowledge(mem_root, WS, rows)
    assert settled == {ask["id"]: 9}
    assert later["id"] not in {row["id"] for row in pm.open_items(mem_root, WS, rows)}


def test_switch_off_keeps_freshness_and_drops_marks(tmp_path, mem_root, monkeypatch):
    rows = [ev(1)]
    host = build(tmp_path, mem_root, monkeypatch, rows)
    rows.append(ev(2, kind="决定", closes=[ids_of(mem_root)["同步与重启"]]))
    monkeypatch.setenv("MEMORY_ENGINE_CLAIMS", "off")
    text = pm.project_context(mem_root, WS, events=host.events)
    assert "之后新增 1 条" in text and "已办结" not in text and "无法核实" not in text
    assert pm.open_items(mem_root, WS, rows) == []


def test_event_rows_render_pointers_for_the_rewrite_prompt():
    row = ev(1, kind="决定", closes=["m_ab12"])
    assert "（指认已办结：m_ab12）" in event_input.render([row])[0]
