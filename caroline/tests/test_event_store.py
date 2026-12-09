"""流水：追加、去重、失败处理、查询、任务轨迹与修正。"""
import datetime as dt
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import event_store
import task_ledger
import tasks

CLI = str(Path(__file__).resolve().parents[1] / "bin" / "caroline-events")


def _repo(tmp_path):
    root = str(tmp_path / "workspace")
    os.makedirs(os.path.join(root, "domains", "alpha"))
    return root, str(tmp_path / "data")


def _lines(data):
    out = []
    for name in sorted(os.listdir(event_store.root(data))):
        if name.endswith(".jsonl"):
            with open(os.path.join(event_store.root(data), name), encoding="utf-8") as handle:
                out.extend(json.loads(line) for line in handle if line.strip())
    return out


def _entry(**extra):
    row = {"type": "entry", "workflow": "alpha", "kind": "决定", "topic": "pi-agy",
           "text": "恢复 agy 常驻进程", "ref": "adp_x#121"}
    row.update(extra)
    return row


def _cli(data, *args):
    env = dict(os.environ, CAROLINE_DATA_HOME=data)
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, env=env)


def test_append_writes_one_private_line_per_month(tmp_path):
    data = str(tmp_path / "data")
    row = event_store.append(data, _entry(ts="2026-11-30T23:59:00+08:00", receipt="recap-a-1"))
    event_store.append(data, _entry(ts="2026-12-01T00:01:00+08:00", receipt="recap-b-1"))
    assert event_store.valid_id(row["id"]) and row["v"] == 1
    names = sorted(n for n in os.listdir(event_store.root(data)) if n.endswith(".jsonl"))
    assert names == ["events-2026-11.jsonl", "events-2026-12.jsonl"]
    mode = stat.S_IMODE(os.stat(os.path.join(event_store.root(data), names[0])).st_mode)
    assert mode == 0o600


def test_same_receipt_is_written_once(tmp_path):
    data = str(tmp_path / "data")
    first = event_store.append(data, _entry(receipt="recap-abc-1"))
    again = event_store.append(data, _entry(receipt="recap-abc-1", text="换一种说法"))
    assert again["id"] == first["id"]
    assert len(_lines(data)) == 1


def test_entry_requires_a_known_kind_unless_migrated(tmp_path, capsys):
    data = str(tmp_path / "data")
    assert event_store.append(data, _entry(kind="纠正")) is None
    assert "流水写入失败" in capsys.readouterr().err
    assert event_store.append(data, {"type": "entry", "workflow": "alpha", "migrated": True,
                                     "legacy_kind": "decision", "text": "旧候选"})
    assert "kind" not in _lines(data)[0]


@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="需要非 root 的 POSIX 权限")
def test_unwritable_event_dir_never_blocks_a_task_change(tmp_path, capsys):
    root, data = _repo(tmp_path)
    os.makedirs(event_store.root(data))
    os.chmod(event_store.root(data), 0o500)
    try:
        item, row, err = task_ledger.apply(data, root, "alpha", {"intent": "create", "title": "照常提交"})
        assert not err and row["revision"] == 1
        logged = capsys.readouterr().err
        assert "流水写入失败" in logged and "task-alpha-%s-rev1" % item["t"] in logged
        assert os.listdir(event_store.root(data)) == []
    finally:
        os.chmod(event_store.root(data), 0o700)


def test_task_lifecycle_is_traced_with_continuous_revisions(tmp_path):
    root, data = _repo(tmp_path)
    item, _, err = task_ledger.apply(data, root, "alpha", {"intent": "create", "title": "接入流水"},
                                     session={"id": "s1"})
    assert not err
    tid = item["t"]
    _, _, err = task_ledger.apply(data, root, "alpha",
                                  {"intent": "progress", "task_id": tid, "done": "写入已接好"})
    assert not err
    path = tasks.tasks_md_path("alpha", root)
    # 界面把状态改为待办，再删除；与 task/api.py 的 set、del 同一顺序。
    before = {"title": "接入流水", "state": "doing"}
    revision = task_ledger.ui_override(data, "alpha", tid, state="todo")
    line = task_ledger._task_by_id(path, tid)["line"]
    assert not tasks.update_task(path, line, "接入流水", state="todo")
    task_ledger.ui_event(data, "alpha", tid, revision, before, {"title": "接入流水", "state": "todo"})
    assert not tasks.update_task(path, line, "接入流水", delete=True)
    revision = task_ledger.ui_override(data, "alpha", tid, deleted=True)
    task_ledger.ui_event(data, "alpha", tid, revision, {"title": "接入流水", "state": "todo"}, deleted=True)

    result = event_store.trace(data, tid)
    assert [(r["revision"], r["intent"], r["actor"]) for r in result["rows"]] == [
        (1, "create", "agent"), (2, "progress", "agent"), (3, "ui", "user"), (4, "delete", "user")]
    assert result["missing"] == []
    created, progressed, edited, deleted = result["rows"]
    assert created["after"] == {"title": "接入流水", "state": "doing"} and "before" not in created
    assert progressed["after"] == {"done": "写入已接好"} and "before" not in progressed
    assert edited["before"] == {"state": "doing"} and edited["after"] == {"state": "todo"}
    assert deleted["before"] == {"title": "接入流水", "state": "todo"} and "after" not in deleted
    assert task_ledger.get(data, "alpha", tid) == {}  # 任务已删，轨迹仍可查。


def test_trace_reports_a_removed_revision(tmp_path):
    root, data = _repo(tmp_path)
    item, _, _ = task_ledger.apply(data, root, "alpha", {"intent": "create", "title": "断档"})
    for text in ("一", "二"):
        task_ledger.apply(data, root, "alpha", {"intent": "progress", "task_id": item["t"], "done": text})
    name = next(n for n in os.listdir(event_store.root(data)) if n.endswith(".jsonl"))
    path = os.path.join(event_store.root(data), name)
    kept = [line for line in open(path, encoding="utf-8") if '"revision":2' not in line]
    open(path, "w", encoding="utf-8").writelines(kept)
    out = _cli(data, "trace", "--task", item["t"])
    assert out.returncode == 0 and "rev2" in out.stdout and "缺失" in out.stdout
    assert event_store.trace(data, item["t"])["missing"] == [{"workflow": "alpha", "revisions": [2]}]


def test_ui_create_gives_the_task_a_first_revision(tmp_path):
    root, data = _repo(tmp_path)
    assert task_ledger.ui_create(data, root, "alpha", "界面新建") == ""
    assert task_ledger.ui_create(data, root, "alpha", "界面新建") == ""  # 同名仍各建一条
    items = tasks.read_tasks(tasks.tasks_md_path("alpha", root))
    assert [x["state"] for x in items] == ["todo", "todo"] and items[0]["t"] != items[1]["t"]
    for item in items:
        row = task_ledger.get(data, "alpha", item["t"])
        assert row["revision"] == 1 and row["source"] == "user"
        rows = event_store.trace(data, item["t"])["rows"]
        assert [(r["intent"], r["actor"], r["after"]) for r in rows] == [
            ("create", "user", {"title": "界面新建", "state": "todo"})]
    assert task_ledger.ui_create(data, root, "alpha", "  ") == "标题为空"


def test_query_filters_and_keeps_fixes_next_to_their_target(tmp_path):
    data = str(tmp_path / "data")
    day = "2026-12-09T%s:00+08:00"
    a = event_store.append(data, _entry(ts=day % "11:38", receipt="r-1"))
    event_store.append(data, _entry(ts=day % "11:09", kind="发出", topic="release",
                                    text="内部仓提交 fd7a834", receipt="r-2"))
    event_store.append(data, _entry(ts="2026-12-08T10:00:00+08:00", receipt="r-3", workflow="beta"))
    event_store.append(data, {"type": "entry", "workflow": "alpha", "migrated": True,
                              "legacy_kind": "decision", "text": "旧候选 agy", "ts": day % "09:00"})
    fix = event_store.append_fix(data, "", a["id"], "原行的时间应为 11:30")
    assert fix["workflow"] == "alpha" and fix["target"] == a["id"]

    since = event_store.parse_ts("2026-12-09T00:00:00+08:00")
    until = since + dt.timedelta(days=1)
    decided = event_store.query(data, since=since, until=until, kind="决定")
    assert [r["type"] for r in decided] == ["entry", "fix"] and decided[0]["id"] == a["id"]
    assert [r["text"] for r in event_store.query(data, topic="release")] == ["内部仓提交 fd7a834"]
    assert len(event_store.query(data, workflow="beta")) == 1
    assert [r["text"] for r in event_store.query(data, legacy_kind="decision")] == ["旧候选 agy"]
    # 两个词须在同一行：迁移行只有 agy，不命中；命中的原行带着它的修正一起返回。
    assert [r["type"] for r in event_store.query(data, workflow="alpha", q="agy 常驻")] == ["entry", "fix"]
    with pytest.raises(ValueError):
        event_store.append_fix(data, "", "ev_0000000000000000000", "没有这一行")


def test_cli_query_renders_time_kind_and_text(tmp_path):
    data = str(tmp_path / "data")
    event_store.append(data, _entry(ts="2026-12-09T12:04:10+08:00", receipt="r-1", excluded=True))
    out = _cli(data, "query", "--date", "2026-12-09", "--kind", "决定")
    assert out.returncode == 0, out.stderr
    line = out.stdout.strip()
    assert line.endswith("决定 恢复 agy 常驻进程（已排除）") and "pi-agy" not in line and "adp_x" not in line
    assert "pi-agy" in _cli(data, "query", "--since", "2026-12-01", "--verbose").stdout
    assert json.loads(_cli(data, "query", "--json").stdout)[0]["ref"] == "adp_x#121"
    assert "没有符合条件的流水" in _cli(data, "query", "--date", "2026-12-10").stdout
    assert _cli(data, "query", "--kind", "纠正").returncode != 0
