"""底图切换到流水（规划 4.4）：游标分批、长期约束的保持、迁移行的用法和采纳记录。"""
import os

from memory_engine.frontmatter import read_note, write_note
from memory_engine import event_input, project_memory as pm
from memory_engine.providers import Host

WS = "demo"
MARK = "（来源：旧底图）"


def ev(n, **fields):
    """第 n 行流水；编号按毫秒递增，间隔大于游标附近的回看窗口。"""
    row = {"id": "ev_%011x%08x" % (1_000_000 + n * 10_000, n), "type": "entry", "workflow": WS,
           "kind": "完成", "topic": "topic-a", "text": "第 %d 件事" % n,
           "ts": "2026-12-09T10:%02d:%02d+08:00" % (n // 60 % 60, n % 60)}
    row.update(fields)
    return row


def body_of(constraints, overview="背景。", pending="目前没有需要你决定或操作的事项。",
            progress="### 事项甲\n\n已经完成第一阶段验证，下一步整理上线说明。"):
    if isinstance(constraints, str):
        last = constraints
    else:
        last = "\n".join("- " + line for line in constraints) or "暂无。"
    parts = [overview, pending, progress, last]
    return "\n\n".join("## %s\n\n%s" % pair for pair in zip(pm.HEADINGS, parts)) + "\n"


def write_model(path, body, **extra):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fm = {"id": pm.model_id(WS), "type": "project", "tier": "notes", "kind": "judgment",
          "confidence": "reported", "role": "rollup", "summary": "测试项目", "status": "正常",
          "pending_decisions": 0, "pending_actions": 0, "top_risk": "",
          "created": "2026-12-01", "updated": "2026-12-01"}
    fm.update(extra)
    write_note(path, fm, body)


def engine(outputs, calls=None):
    """按调用次序给出正文的假引擎；走真实的校验、盖章和替换。"""
    queue = list(outputs)

    def run(host, due):
        for ws, item in due:
            if calls is not None:
                calls.append([row["id"] for row in item["batch"]])
            output = queue.pop(0)
            if output is None:
                return False, "invalid-output", "模拟坏输出"
            body, adopted = output(item) if callable(output) else output
            write_model(item["staging"], body, adopted=adopted)
            ok, why = pm._validate(item["staging"], ws, item)
            if not ok:
                os.remove(item["staging"])
                return False, "invalid-output", why
            target = pm.model_path(host.mem_root, ws)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            pm._stamp(item["staging"], target, item)
            os.replace(item["staging"], target)
        return True, "", ""
    return run


def make_host(tmp_path, mem_root, rows, tasks=()):
    os.makedirs(os.path.join(mem_root, WS), exist_ok=True)
    return Host(repo_root=str(tmp_path), mem_root=mem_root, events=lambda _ws: list(rows),
                tasks=lambda _ws: list(tasks))


def state_of(mem_root):
    return pm.load_state(pm.state_path(mem_root))


def test_rebuild_writes_four_sections_summary_fields_and_adoption_record(tmp_path, mem_root, monkeypatch):
    rows = [ev(1), ev(2, kind="决定", text="采用方案乙，排除方案甲")]
    tasks = [{"t": "a1", "title": "任务一", "state": "doing"}, {"t": "a2", "title": "任务二", "state": "done"}]
    host = make_host(tmp_path, mem_root, rows, tasks)
    body = body_of(["采用方案乙，排除方案甲，因为方案甲维护成本更高。"])
    monkeypatch.setattr(pm, "run_engine", engine([
        (body, [rows[0]["id"], rows[1]["id"], "ev_ffffffffffffffffff0"]),
    ]))
    assert "已更新 1 个工作区" in pm.refresh(host, workspaces=[WS], force=True)
    fm, written = read_note(pm.model_path(mem_root, WS))
    assert [name for name, _ in pm._sections(written)] == list(pm.HEADINGS)
    assert fm["status"] == "正常" and "adopted" not in fm
    assert fm["pending_decisions"] == 0 and fm["pending_actions"] == 0 and "top_risk" not in fm
    assert fm["covered_event"] == rows[1]["id"] and fm["covered_ts"] == rows[1]["ts"]
    assert fm["covered_tasks"] == 2 and fm["caught_up"] is True and fm["backlog"] == 0
    assert fm["generated"]
    state = state_of(mem_root)
    assert state["event_cursors"][WS] == rows[1]["id"]
    # 模型申报的编号只认本批的；正文不再带内联编号。
    assert state["last_adopted"][WS]["ids"] == [rows[0]["id"], rows[1]["id"]]
    assert state["adopted"][WS] == [rows[0]["id"], rows[1]["id"]]
    assert rows[1]["id"] not in written
    assert pm.candidates(host, workspaces=[WS]) == []
    assert "覆盖到 %s 的流水，已追平" % rows[1]["ts"] in pm.project_context(mem_root, WS, events=host.events)


def test_backlog_is_read_in_batches_without_skipping_rows(tmp_path, mem_root, monkeypatch):
    rows = [ev(n) for n in range(1, 251)]
    host = make_host(tmp_path, mem_root, rows)
    calls = []
    monkeypatch.setattr(pm, "run_engine", engine([(body_of([]), [])] * 2, calls))
    line = pm.refresh(host, workspaces=[WS], force=True)
    assert "积压另分 1 批读完" in line
    assert [len(batch) for batch in calls] == [event_input.BATCH, 50]
    assert calls[0] + calls[1] == [row["id"] for row in rows]
    fm, _ = read_note(pm.model_path(mem_root, WS))
    assert fm["caught_up"] is True and fm["covered_event"] == rows[-1]["id"]
    assert state_of(mem_root)["event_cursors"][WS] == rows[-1]["id"]


def test_failed_second_batch_keeps_cursor_and_marks_not_caught_up(tmp_path, mem_root, monkeypatch):
    rows = [ev(n) for n in range(1, 251)]
    host = make_host(tmp_path, mem_root, rows)
    monkeypatch.setattr(pm, "run_engine", engine([(body_of([]), []), None]))
    line = pm.refresh(host, workspaces=[WS], force=True)
    assert "第 2 批失败" in line and "游标停在上一批末尾" in line
    fm, _ = read_note(pm.model_path(mem_root, WS))
    assert fm["caught_up"] is False and fm["backlog"] == 50
    assert fm["covered_event"] == rows[199]["id"]
    assert state_of(mem_root)["event_cursors"][WS] == rows[199]["id"]
    assert "之后新增 50 条尚未整理进正文" in pm.project_context(mem_root, WS, events=host.events)
    # 下一轮从第 201 行继续，不重读也不跳过。
    [(_ws, item)] = pm.candidates(host, workspaces=[WS])
    assert [row["id"] for row in item["batch"]] == [row["id"] for row in rows[200:]]


def test_constraints_allow_grouping_and_rewording_but_block_wipeout_and_audit_tags(tmp_path, mem_root, monkeypatch):
    rows = [ev(1, kind="决定", text="日志保留 30 天")]
    host = make_host(tmp_path, mem_root, rows)
    # 正文残留内联编号会被拦截。
    bad_tagged = body_of(["日志保留 30 天（%s）" % rows[0]["id"]])
    monkeypatch.setattr(pm, "run_engine", engine([(bad_tagged, [rows[0]["id"]])]))
    assert "输出无效已丢弃" in pm.refresh(host, workspaces=[WS], force=True)
    assert "内联来源标记" in state_of(mem_root)["last_error"]["detail"]

    # 按主题分组、写自然句子可以通过。
    grouped = "### 日志与存储\n\n- 系统日志统一保留 30 天，到期后自动轮转清理。"
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(grouped), [rows[0]["id"]])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)

    # 没有取代决定时，重新措辞允许通过，但直接清空会被拒绝。
    rows.append(ev(2, text="无关的进展"))
    before = open(pm.model_path(mem_root, WS), "rb").read()
    monkeypatch.setattr(pm, "run_engine", engine([(body_of([]), [rows[1]["id"]])]))
    assert "输出无效已丢弃" in pm.refresh(host, workspaces=[WS], force=True)
    assert open(pm.model_path(mem_root, WS), "rb").read() == before
    assert "不得在没有新决定取代的情况下被清空" in state_of(mem_root)["last_error"]["detail"]

    reworded = "### 日志与存储\n\n- 运行日志按 30 天周期保留，超过周期自动轮转。"
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(reworded), [rows[1]["id"]])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    assert "30 天周期保留" in read_note(pm.model_path(mem_root, WS))[1]

    # 新决定通过 replaces 取代旧决定时，提示带出原记录文字，正文可干净替换为新规则。
    rows.append(ev(3, kind="决定", text="日志保留 90 天", replaces=rows[0]["id"]))
    [(_ws, item)] = pm.candidates(host, workspaces=[WS])
    prompt = pm.build_inline_prompt(host, WS, item)
    assert "取代 %s：日志保留 30 天" % rows[0]["id"] in prompt
    updated = "### 日志与存储\n\n- 运行日志保留周期已调整为 90 天。"
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(updated), [rows[2]["id"]])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    written = read_note(pm.model_path(mem_root, WS))[1]
    assert "90 天" in written and "30 天" not in written


def test_constraints_block_catastrophic_shrinkage():
    old_items = [
        "侧栏助理入口只负责新建，外部目录经右键关联且不移动原文件。",
        "备忘录采用列表加正文两栏，不照搬文件夹侧栏。",
        "会话正文字重保持 450，经试用确认 500 偏重。",
        "本地模型扩展放在本机扩展目录，不直接写进共享仓库。",
        "重启后端前必须盘点共享工作树并取得用户明确同意。",
        "敏感内容仅保留在本机 sealed 目录，不进入流水或底图。",
    ]
    previous = {"legacy": False, "items": old_items}
    ok, why = event_input.check_constraints("- 保持代码整洁。", previous, [ev(1)])
    assert ok is False and "缩水过多" in why
    # 合理分组与合并保留核心含义时可以通过。
    consolidated = (
        "### 界面与交互\n\n"
        "- 侧栏助理入口只负责新建，外部目录通过右键关联而不移动原文件；备忘录采用列表加正文两栏，会话正文字重保持 450。\n\n"
        "### 安全与发布\n\n"
        "- 本地模型扩展放在本机目录，敏感内容仅保留在 sealed 中；重启后端前须盘点工作树并征得用户同意。"
    )
    assert event_input.check_constraints(consolidated, previous, [ev(1)]) == (True, "")


def test_switch_from_v1_six_section_and_old_four_section_strips_markers_and_guards_wipeout(tmp_path, mem_root, monkeypatch):
    v1 = (
        "## 项目概况\n\n背景。\n\n## 等你决定\n\n无。\n\n## 等你操作\n\n无。\n\n"
        "## 各事项的进展与下一步\n\n无。\n\n## 风险与问题\n\n无。\n\n"
        "## 已定方案与长期约束\n\n"
        "- 不设单条记忆对象。（来源：旧底图）\n"
        "- 同步前先盘点共享工作树。（来源：旧底图）\n"
    )
    path = pm.model_path(mem_root, WS)
    write_model(path, v1)
    host = make_host(tmp_path, mem_root, [ev(1, kind="决定", text="需要对象记忆，取代不设单条记忆对象")])
    [(_ws, item)] = pm.candidates(host, workspaces=[WS])
    assert item["previous"]["legacy"] is True and item["previous"]["current"] is False
    assert item["previous"]["items"] == ["不设单条记忆对象。", "同步前先盘点共享工作树。"]
    # 迁移到新四节时，若直接把约束清空则判失败并保留旧文件。
    monkeypatch.setattr(pm, "run_engine", engine([(body_of([]), [])]))
    assert "输出无效已丢弃" in pm.refresh(host, workspaces=[WS], force=True)
    assert read_note(path)[1].strip() == v1.strip()
    # 去掉旧标记并移除已被取代的旧底图条目后，顺利切换为新四节。
    cleaned = body_of(["项目需要支持对象记忆。", "执行同步与重启前须先盘点共享工作树。"])
    monkeypatch.setattr(pm, "run_engine", engine([(cleaned, [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    written = read_note(path)[1]
    assert "来源：旧底图" not in written and "对象记忆" in written

    # 旧四节底图同样能被识别为待迁移并提取约束基线。
    old4 = ("## 项目概况\n\n背景。\n\n## 已定方案\n\n采用方案乙。\n\n"
            "## 长期约束\n\n同步前先盘点工作树。\n\n## 待确认问题\n\n测试是否稳定。\n")
    write_model(path, old4)
    [(_ws, item4)] = pm.candidates(host, workspaces=[WS])
    assert item4["previous"]["legacy"] is True
    assert item4["previous"]["items"] == ["采用方案乙。", "同步前先盘点工作树。"]


def test_migrated_rows_cannot_promote_constraints_and_render_as_unconfirmed():
    migrated = ev(1, migrated=True, legacy_kind="constraint", text="未确认的旧候选")
    del migrated["kind"]
    confirmed = ev(2, kind="决定", text="接口每分钟限 60 次")
    previous = {"legacy": False, "items": []}
    ok, why = event_input.check_constraints("- 未确认的旧候选。", previous, [migrated])
    assert ok is False and "未确认的旧候选" in why
    assert event_input.check_constraints("- 接口每分钟限 60 次。", previous, [migrated, confirmed]) == (True, "")
    assert event_input.check_constraints("暂无。", previous, [migrated]) == (True, "")
    # 迁移行在提示里标为未确认的旧候选，不带结果词。
    line = event_input.render([migrated])[0]
    assert "未确认的旧候选 [constraint]" in line


def test_fix_and_replaces_render_original_text_from_lookup():
    base = ev(1, kind="决定", text="端口用 7865")
    fix = ev(2, type="fix", target=base["id"], text="端口应为 7765")
    rep = ev(3, kind="决定", replaces=base["id"], text="端口改用 8080")
    lookup = event_input.build_lookup([base, fix, rep], [fix, rep])
    rendered = event_input.render([fix, rep], lookup=lookup)
    assert "修正 %s（原记录：端口用 7865）：端口应为 7765" % base["id"] in rendered[0]
    assert "端口改用 8080（取代 %s：端口用 7865）" % base["id"] in rendered[1]
    previous = {"legacy": False, "items": ["端口用 7865"]}
    assert event_input.check_constraints("- 服务监听 7765 端口。", previous, [fix]) == (True, "")


def test_rows_written_out_of_order_near_the_cursor_are_not_skipped():
    """行编号先于写锁生成：编号比游标小、但上次没读到的行，下一次仍要读入。"""
    first, late, cursor = ev(1), ev(2), ev(2)
    late["id"] = "ev_%011x%08x" % (1_000_000 + 2 * 10_000 - 3, 99)   # 比游标早 3 毫秒生成，写入更晚
    rows = event_input.usable([first, late, cursor], WS)
    recent = event_input.recent_after([first, cursor], cursor["id"])
    assert [row["id"] for row in event_input.pending(rows, cursor["id"], recent)] == [late["id"]]
    assert event_input.pending(rows, cursor["id"], recent + [late["id"]]) == []
    # 其他工作流的行、类型不对的行和重复编号不进入输入。
    other = ev(5, workflow="other")
    assert event_input.usable([first, first, other, ev(6, type="note")], WS) == [first]


def test_event_read_failure_is_an_input_error_not_an_empty_batch(tmp_path, mem_root, monkeypatch):
    def broken(_ws):
        raise OSError("流水目录不可读")
    os.makedirs(os.path.join(mem_root, WS), exist_ok=True)
    host = Host(repo_root=str(tmp_path), mem_root=mem_root, events=broken)
    monkeypatch.setattr(pm, "run_engine", lambda *_: (_ for _ in ()).throw(AssertionError("must not launch")))
    assert "本轮失败（input" in pm.refresh(host, workspaces=[WS], force=True)
    assert "流水读取失败" in state_of(mem_root)["last_error"]["detail"]


def test_task_ledger_state_enters_the_prompt(tmp_path, mem_root):
    tasks = [{"t": "a1", "title": "迁移候选", "state": "doing", "next": "等同意后执行", "steps": "2/6"},
             {"t": "a2", "title": "旧任务", "state": "done"}]
    host = make_host(tmp_path, mem_root, [ev(1, type="task", task_id="a1", intent="progress",
                                             revision=3, actor="agent", after={"next": "等同意后执行"})], tasks)
    [(_ws, item)] = pm.candidates(host, workspaces=[WS])
    prompt = pm.build_inline_prompt(host, WS, item)
    assert "a1 [doing] 迁移候选；下一步：等同意后执行；步骤 2/6" in prompt
    assert "另有 1 条已完成的任务未列出" in prompt and "旧任务" not in prompt
    assert "任务 a1 rev3 progress（agent）" in prompt
