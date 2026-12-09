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


def body_of(constraints, overview="背景。"):
    parts = [overview, "无。", "无。", "### 事项甲（`topic-a`）：正常\n\n- 进展：已完成。", "无。",
             "\n".join("- " + line for line in constraints) or "无。"]
    return "\n\n".join("## %s\n\n%s" % pair for pair in zip(pm.HEADINGS, parts)) + "\n"


def write_model(path, body, **extra):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fm = {"id": pm.model_id(WS), "type": "project", "tier": "notes", "kind": "judgment",
          "confidence": "reported", "role": "rollup", "summary": "测试项目", "status": "正常",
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


def test_rebuild_writes_six_sections_coverage_fields_and_adoption_record(tmp_path, mem_root, monkeypatch):
    rows = [ev(1), ev(2, kind="决定", text="采用方案乙，排除方案甲")]
    tasks = [{"t": "a1", "title": "任务一", "state": "doing"}, {"t": "a2", "title": "任务二", "state": "done"}]
    host = make_host(tmp_path, mem_root, rows, tasks)
    body = body_of(["采用方案乙，排除方案甲（%s）" % rows[1]["id"]])
    monkeypatch.setattr(pm, "run_engine", engine([(body, [rows[0]["id"], "ev_ffffffffffffffffff0"])]))
    assert "已更新 1 个工作区" in pm.refresh(host, workspaces=[WS], force=True)
    fm, written = read_note(pm.model_path(mem_root, WS))
    assert [name for name, _ in pm._sections(written)] == list(pm.HEADINGS)
    assert fm["status"] == "正常" and "adopted" not in fm
    assert fm["covered_event"] == rows[1]["id"] and fm["covered_ts"] == rows[1]["ts"]
    assert fm["covered_tasks"] == 2 and fm["caught_up"] is True and fm["backlog"] == 0
    assert fm["generated"]
    state = state_of(mem_root)
    assert state["event_cursors"][WS] == rows[1]["id"]
    # 模型申报的编号只认本批的；正文引用到的编号也记入。
    assert state["last_adopted"][WS]["ids"] == [rows[0]["id"], rows[1]["id"]]
    assert state["adopted"][WS] == [rows[0]["id"], rows[1]["id"]]
    assert pm.candidates(host, workspaces=[WS]) == []
    assert "覆盖到 %s 的流水，已追平" % rows[1]["ts"] in pm.project_context(mem_root, WS)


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
    assert "之后还有 50 行未读入" in pm.project_context(mem_root, WS)
    # 下一轮从第 201 行继续，不重读也不跳过。
    [(_ws, item)] = pm.candidates(host, workspaces=[WS])
    assert [row["id"] for row in item["batch"]] == [row["id"] for row in rows[200:]]


def test_constraint_is_kept_verbatim_until_a_decision_replaces_it(tmp_path, mem_root, monkeypatch):
    rows = [ev(1, kind="决定", text="日志保留 30 天")]
    host = make_host(tmp_path, mem_root, rows)
    kept = "日志保留 30 天（%s）" % rows[0]["id"]
    monkeypatch.setattr(pm, "run_engine", engine([(body_of([kept]), [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)

    # 没有取代它的“决定”时，换一种说法也判失败，上一版保留。
    rows.append(ev(2, text="无关的进展"))
    before = open(pm.model_path(mem_root, WS), "rb").read()
    reworded = "日志保留三十天（%s）" % rows[0]["id"]
    monkeypatch.setattr(pm, "run_engine", engine([(body_of([reworded]), [])]))
    assert "输出无效已丢弃" in pm.refresh(host, workspaces=[WS], force=True)
    assert open(pm.model_path(mem_root, WS), "rb").read() == before
    assert "约束被改写或删除" in state_of(mem_root)["last_error"]["detail"]
    assert state_of(mem_root)["event_cursors"][WS] == rows[0]["id"]

    monkeypatch.setattr(pm, "run_engine", engine([(body_of([kept]), [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    assert kept in read_note(pm.model_path(mem_root, WS))[1]

    # 有一条 replaces 指向它的“决定”后，才按新决定更新。
    rows.append(ev(3, kind="决定", text="日志保留 90 天", replaces=rows[0]["id"]))
    updated = "日志保留 90 天（%s）" % rows[2]["id"]
    monkeypatch.setattr(pm, "run_engine", engine([(body_of([updated]), [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    written = read_note(pm.model_path(mem_root, WS))[1]
    assert updated in written and kept not in written


def test_first_switch_keeps_every_old_constraint_with_the_legacy_mark(tmp_path, mem_root, monkeypatch):
    old = ("## 项目概况\n\n背景。\n\n## 已定方案\n\n采用方案乙，不采用方案甲。\n\n- 图标用内联 SVG\n\n"
           "## 长期约束\n\n同步前先盘点共享工作树。\n\n## 待确认问题\n\n测试是否不稳定。\n")
    path = pm.model_path(mem_root, WS)
    write_model(path, old)
    host = make_host(tmp_path, mem_root, [ev(1)])
    [(_ws, item)] = pm.candidates(host, workspaces=[WS])
    assert item["previous"]["legacy"] is True
    assert item["previous"]["items"] == ["采用方案乙，不采用方案甲。", "图标用内联 SVG", "同步前先盘点共享工作树。"]
    full = [text + MARK for text in item["previous"]["items"]]
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(full[:2]), [])]))
    assert "输出无效已丢弃" in pm.refresh(host, workspaces=[WS], force=True)
    assert read_note(path)[1].strip() == old.strip()
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(full), [])]))
    assert "已更新" in pm.refresh(host, workspaces=[WS], force=True)
    # 旧底图来的约束此后同样受原文保留的约束。
    host.events = lambda _ws: [ev(1), ev(2)]
    monkeypatch.setattr(pm, "run_engine", engine([(body_of(full[1:]), [])]))
    assert "输出无效已丢弃" in pm.refresh(host, workspaces=[WS], force=True)


def test_migrated_rows_and_unknown_ids_cannot_back_a_constraint(tmp_path, mem_root):
    migrated = ev(1, migrated=True, legacy_kind="constraint", text="未确认的旧候选")
    del migrated["kind"]
    confirmed = ev(2, kind="发现", text="接口每分钟限 60 次")
    previous = {"legacy": False, "items": []}
    ok, why = event_input.check_constraints("- 未确认的旧候选（%s）" % migrated["id"], previous, [migrated, confirmed])
    assert ok is False and "不可用的流水行编号" in why
    ok, why = event_input.check_constraints("- 编出来的约束（ev_0000000000000000abc）", previous, [confirmed])
    assert ok is False and "不可用的流水行编号" in why
    ok, why = event_input.check_constraints("- 没有来源的约束", previous, [confirmed])
    assert ok is False and "没有来源标记" in why
    assert event_input.check_constraints(
        "- 接口每分钟限 60 次（%s）" % confirmed["id"], previous, [migrated, confirmed]) == (True, "")
    # 迁移行在提示里标为未确认的旧候选，不带结果词。
    line = event_input.render([migrated])[0]
    assert "未确认的旧候选 [constraint]" in line


def test_fix_row_releases_the_constraint_it_targets():
    base = ev(1, kind="决定", text="端口用 7865")
    previous = {"legacy": False, "items": ["端口用 7865（%s）" % base["id"]]}
    fix = ev(2, type="fix", target=base["id"], text="端口应为 7765")
    new = "- 端口用 7765（%s）" % base["id"]
    assert event_input.check_constraints(new, previous, [ev(3)])[0] is False
    assert event_input.check_constraints(new, previous, [fix]) == (True, "")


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
