"""候选迁移（规划 4.6）与多助理总表（规划 4.7）。"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import event_store
import task_ledger
from event_store import board, migrate

BIN = Path(__file__).resolve().parents[1] / "bin"

V2 = """---
id: project-memory-delta
updated: '2026-12-10'
generated: '2026-12-10T19:50:00+08:00'
covered_event: ev_1a25f79e492d60e7fde
covered_ts: '2026-12-10T18:20:29+08:00'
covered_tasks: 5
caught_up: true
backlog: 0
status: 正常
pending_decisions: 2
pending_actions: 1
top_risk: 会话首帧下跳 200px 尚未定位原因
---

## 项目概况

正在改进项目记忆的可读性与结构。

## 待你处理

### 待决定

- **记忆形态**：选择对象页加标签还是底图加节。
- **审阅起点**：指定第一份要审阅的提示文件。

### 待操作

- **验收记忆阅读面**：打开新格式的项目记忆确认排版效果。

## 当前进展与风险

### 通用记忆重构

正文改为四节自然语言，汇总计数已移入 frontmatter。

### 风险与未解问题

- **首帧下跳**：打开会话时首帧向下跳动约 200px，尚未稳定复现。

## 已定方案与长期约束

### 记录与记忆

- 流水只追加，不建检索索引。
"""

V2_FALLBACK = """---
id: project-memory-epsilon
updated: '2026-12-10'
generated: '2026-12-10T19:55:00+08:00'
covered_ts: '2026-12-10T19:00:00+08:00'
covered_tasks: 2
caught_up: true
backlog: 0
status: 需关注
---

## 项目概况

手工编辑后未填汇总计数的新格式底图。

## 待你处理

### 待决定

- **发布时机**：确认本周还是下周发版。

### 待操作

- **更新原生壳**：安装新图标版本。
- **验收备忘录**：确认两栏布局。

## 当前进展与风险

### 风险与未解问题

- **测试基线失败**：全量回归中仍有既有失败未排查。

## 已定方案与长期约束

- 重启前必须先盘点共享工作树。
"""

FIVE = """---
id: project-memory-alpha
updated: '2026-12-09'
generated: '2026-12-09T21:30:00+08:00'
covered_event: ev_1a25ae8ed43b6b92f79
covered_ts: '2026-12-09T21:03:42+08:00'
covered_tasks: 3
caught_up: false
backlog: 12
status: 需关注
---

## 项目概况

背景。

## 等你决定

| 编号 | 事项 | 选项 | 我的倾向 | 不定的后果 |
|---|---|---|---|---|
| D1 | 是否推送 | 推或不推 | 推 | 远端落后 |

## 等你操作

| 事项 | 需要的动作 | 关联任务 |
|---|---|---|
| 试用 | 发一条消息 | 无 |
| 布局 | 打开查看 | e662 |

## 各事项的进展与下一步

**event-log：正常**

## 风险与问题

| 编号 | 类型 | 内容 | 影响 | 下一步 | 状态 |
|---|---|---|---|---|---|
| R1 | 问题 | 工作树有未提交改动 | 可能夹带 | 拆分 | 未处理 |

## 已定方案与长期约束

- 不重启。
"""

FOUR = """---
id: project-memory-beta
updated: '2026-12-08'
---

## 项目概况

a

## 已定方案

b

## 长期约束

c

## 待确认问题

d
"""


def _pool(data, rows):
    doc = task_ledger.read(data)
    doc["memory_candidates"] = rows
    os.makedirs(data, exist_ok=True)
    import durable_json
    durable_json.write(task_ledger.path_of(data), doc)


def _candidate(kind, statement, workflow="alpha", updated="2026-11-30T23:50+08:00"):
    return {"kind": kind, "statement": statement, "reason": "因为", "workflow": workflow,
            "receipts": ["recap-abc"], "session": {"id": "adp_x", "engine": "shepherd", "title": "t"},
            "updated": updated, "confirmed": False}


def _memory(tmp_path):
    root = tmp_path / "workspace" / ".memory"
    (root / "alpha" / "journal").mkdir(parents=True)
    (root / "alpha" / "journal" / "journal.md").write_text("# journal\n", encoding="utf-8")
    return str(root)


def test_dry_run_writes_nothing(tmp_path):
    data, mem = str(tmp_path / "data"), _memory(tmp_path)
    _pool(data, {"a": _candidate("lesson", "先确认 PATH")})
    result = migrate.run(data, mem)
    assert result["candidates"] == 1 and not result["applied"]
    assert not os.path.exists(event_store.root(data))
    assert not os.path.exists(os.path.join(data, "backups"))


def test_migration_keeps_text_and_origin_without_a_kind(tmp_path):
    data, mem = str(tmp_path / "data"), _memory(tmp_path)
    _pool(data, {"a": _candidate("lesson", "先确认 PATH"),
                 "b": _candidate("decision", "补齐原生包", updated="2026-12-09T00:37+08:00"),
                 "c": _candidate("lesson", "分别验收", workflow="beta")})
    result = migrate.run(data, mem, apply=True)
    assert result["written"] == 3 and result["failed"] == 0 and result["with_kind"] == 0
    assert result["migrated_by_kind"] == result["by_kind"] == {"lesson": 2, "decision": 1}
    rows = migrate.migrated_rows(data)
    first = next(row for row in rows if row["text"] == "先确认 PATH")
    assert first["ts"] == "2026-11-30T23:50+08:00" and first["ref"] == "adp_x"
    assert first["legacy_kind"] == "lesson" and "kind" not in first and "topic" not in first
    assert first["receipts"] == ["recap-abc"] and first["session"]["engine"] == "shepherd"
    # 按候选的更新时间落到对应月份的文件。
    assert sorted(os.listdir(event_store.root(data)))[:2] == ["events-2026-11.jsonl", "events-2026-12.jsonl"]
    # 备份可读，含账本和 journal。
    with open(os.path.join(result["backup"], "task-ledger.json"), encoding="utf-8") as handle:
        assert len(json.load(handle)["memory_candidates"]) == 3
    assert os.path.isfile(os.path.join(result["backup"], "memory", "alpha", "journal", "journal.md"))
    # 按结果词查不到迁移行，按原类别和关键词能查到。
    assert event_store.query(data, kind="决定") == []
    assert len(event_store.query(data, legacy_kind="lesson")) == 2
    assert [row["text"] for row in event_store.query(data, q="原生包")] == ["补齐原生包"]


def test_migration_is_repeatable(tmp_path):
    data, mem = str(tmp_path / "data"), _memory(tmp_path)
    _pool(data, {"a": _candidate("lesson", "先确认 PATH")})
    migrate.run(data, mem, apply=True)
    again = migrate.run(data, mem, apply=True)
    assert again["migrated_rows"] == 1


def test_migrate_cli_reports_counts(tmp_path):
    data, mem = str(tmp_path / "data"), _memory(tmp_path)
    _pool(data, {"a": _candidate("context", "仓库在 threecats")})
    done = subprocess.run([sys.executable, str(BIN / "migrate-candidates-to-events.py"), data, mem, "--apply"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["migrated_rows"] == 1


def _notes(mem, workflow, text):
    path = os.path.join(mem, workflow, "notes")
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, "rollup-current.md"), "w", encoding="utf-8") as handle:
        handle.write(text)


def test_board_reads_v2_frontmatter_v2_fallback_and_v1_tables(tmp_path):
    mem = _memory(tmp_path)
    _notes(mem, "alpha", FIVE)
    _notes(mem, "beta", FOUR)
    _notes(mem, "delta", V2)
    _notes(mem, "epsilon", V2_FALLBACK)
    os.makedirs(os.path.join(mem, "gamma"))
    sealed = os.path.join(mem, "_sealed")
    os.makedirs(sealed)
    with open(os.path.join(sealed, "secret.md"), "w", encoding="utf-8") as handle:
        handle.write("---\nid: s\n---\n\n不得外传的内容\n")
    rows = {row["workflow"]: row for row in board.board(mem)}
    assert sorted(rows) == ["alpha", "beta", "delta", "epsilon", "gamma"]
    # 新四节格式直接读取 frontmatter 汇总字段。
    delta = rows["delta"]
    assert delta["structure"] == "current" and delta["status"] == "正常"
    assert (delta["decisions"], delta["actions"]) == (2, 1)
    assert delta["first_risk"] == "会话首帧下跳 200px 尚未定位原因"
    # 没有读取时的视图就无法核实是否追平：不照抄底图里生成时写下的 caught_up。
    assert delta["caught_up"] is False and delta["freshness"] == "unknown"
    # 新四节格式缺少 frontmatter 汇总字段时，从分组列表回退提取。
    eps = rows["epsilon"]
    assert eps["structure"] == "current" and (eps["decisions"], eps["actions"]) == (1, 2)
    assert eps["first_risk"] == "测试基线失败：全量回归中仍有既有失败未排查。"
    # 旧六节表格底图仍兼容显示。
    alpha = rows["alpha"]
    assert alpha["structure"] == "current" and alpha["status"] == "需关注"
    assert (alpha["decisions"], alpha["actions"]) == (1, 2)
    assert alpha["first_risk"] == "工作树有未提交改动"
    assert alpha["caught_up"] is False and alpha["backlog"] == 12
    assert alpha["covered_ts"] == "2026-12-09T21:03:42+08:00" and alpha["covered_tasks"] == "3"
    assert rows["beta"]["structure"] == "legacy" and rows["beta"]["updated"] == "2026-12-08"
    assert rows["gamma"]["structure"] == "none"
    text = board.render(list(rows.values()))
    assert "gamma | 无底图" in text and "beta | 旧结构 | 更新时间 2026-12-08" in text
    assert "delta | 正常 | 2 | 1 | 会话首帧下跳 200px 尚未定位原因" in text
    assert "无法核实" in text and "是否追平" in text and "不得外传" not in text
    # 提供读取时的视图后，时效和待办数量以它为准。
    views = {"delta": {"freshness": {"state": "pending", "unread": 12, "processing": "failed"},
                       "claims": {"counts": {"decisions": 1, "actions": 0, "doubt": 2, "overflow": 1,
                                             "tracked": 4}}},
             "alpha": {"freshness": {"state": "caught_up", "unread": 0, "processing": "idle"}, "claims": None}}

    def live(workflow):
        if workflow == "epsilon":
            raise OSError("unreadable")
        return views.get(workflow)
    rows = {row["workflow"]: row for row in board.board(mem, live=live)}
    assert (rows["delta"]["decisions"], rows["delta"]["actions"], rows["delta"]["counted"]) == (1, 0, "live")
    assert rows["delta"]["backlog"] == 12 and rows["delta"]["caught_up"] is False
    assert rows["alpha"]["caught_up"] is True and rows["alpha"]["counted"] == "model"
    assert rows["epsilon"]["freshness"] == "unknown"
    text = board.render(list(rows.values()))
    assert "否，新增 12 行未整理（上次整理失败）；2 项存疑" in text


def test_board_cli(tmp_path):
    mem = _memory(tmp_path)
    _notes(mem, "alpha", FIVE)
    env = dict(os.environ, CAROLINE_MEMORY_ROOT=mem, CAROLINE_DATA_HOME=str(tmp_path / "data"))
    done = subprocess.run([sys.executable, str(BIN / "caroline-events"), "board", "--json"],
                          capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)[0]["decisions"] == 1
