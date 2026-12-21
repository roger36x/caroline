"""scheduler 端到端：项目记忆状态与运行状态。"""
import os
from datetime import date, timedelta

from memory_engine import journal, scheduler
from memory_engine.providers import Host

def _fixture(tmp_path):
    root = tmp_path / ".memory"
    (root / ".curator").mkdir(parents=True)
    (root / ".curator" / "layout-v2").write_text("x\n")
    (root / ".curator" / "layout-v3").write_text("x\n")
    (root / ".curator" / "layout-v4").write_text("x\n")
    s0 = root / "incident" / "journal"
    s0.mkdir(parents=True)
    (s0 / "aged.md").write_text(
        "---\nid: aged-note\ntier: journal\nkind: judgment\nconfidence: documented\n"
        "summary: 老草稿\nsource: https://ex/a\ncreated: '2026-06-01'\n---\n正文\n", encoding="utf-8")
    (s0 / "ref.md").write_text(
        "---\nid: ref-note\ntier: journal\nkind: judgment\nconfidence: reported\n"
        "summary: 引用者\ncreated: '2026-07-06'\nlinks: [aged-note]\n---\n正文\n", encoding="utf-8")
    junk = s0 / "junk.md"
    junk.write_text("孤儿裸片段,无 frontmatter\n", encoding="utf-8")
    os.utime(junk, (0, 0))
    days = [(date.today() - timedelta(days=10 + i)).isoformat() for i in range(3)]
    jp = journal.path_of(str(root), "risk")
    os.makedirs(os.path.dirname(jp), exist_ok=True)
    open(jp, "w", encoding="utf-8").write(
        journal.TPL.format(ws="risk") + "".join(f"## d-{d}\n10:00 老流水\n\n" for d in days)
        + f"## d-{date.today().isoformat()}\n09:00 新流水(窗口内,不算)\n\n")
    return str(root)


def test_tick_reports_project_memory_and_run_state(tmp_path, monkeypatch):
    """调度器只刷新项目记忆并写运行状态；不做 GC 分析，不经 journal 发通知。"""
    monkeypatch.setenv("MEMORY_ENGINE_PROJECT_MEMORY", "off")
    mem_root = _fixture(tmp_path)
    host = Host(repo_root=str(tmp_path), mem_root=mem_root)
    assert scheduler.tick(host) == 0
    rep = open(os.path.join(mem_root, ".curator", "dream", "latest.md"), encoding="utf-8").read()
    assert "## 项目记忆" in rep and "risk" in rep
    assert "自动采集(recap)" in rep and "写入流水" in rep
    assert "SOT 合入提名" not in rep and "gc --yes" not in rep
    # 未自动执行任何清理
    assert os.path.exists(os.path.join(mem_root, "incident", "journal", "aged.md"))
    assert os.path.exists(os.path.join(mem_root, "incident", "journal", "junk.md"))
    assert not os.path.exists(journal.path_of(mem_root, "_desktop"))
    last_run = open(os.path.join(mem_root, ".curator", "dream", "last-run"), encoding="utf-8").read()
    assert " candidates=0" in last_run
    lines = "\n".join(scheduler.status_lines(host))
    assert "上次 tick" in lines and "最近失败:无" in lines.replace("：", ":")


def test_record_error_and_status(tmp_path, mem_root):
    host = Host(repo_root=str(tmp_path), mem_root=mem_root)
    try:
        raise RuntimeError("模拟竞态")
    except RuntimeError as e:
        scheduler.record_error(host, e)
    le = os.path.join(mem_root, ".curator", "dream", "last-error")
    body = open(le, encoding="utf-8").read()
    assert "模拟竞态" in body and "Traceback" in body
    assert any("模拟竞态" in x for x in scheduler.status_lines(host))
    # 成功 tick 清失败痕
    import memory_engine.scheduler as s
    s.tick(host)
    assert not os.path.exists(le)


def test_retired_capture_cursor_is_inert(tmp_path, mem_root, monkeypatch):
    """升级不删除历史游标,也不再读取或改写它。"""
    monkeypatch.setenv("MEMORY_ENGINE_PROJECT_MEMORY", "off")
    dream = os.path.join(mem_root, ".curator", "dream")
    os.makedirs(dream, exist_ok=True)
    cursor = os.path.join(dream, "capture-cursor.json")
    body = '{"claude:old": {"mtime": 1, "day": "2026-08-27"}}\n'
    open(cursor, "w", encoding="utf-8").write(body)
    scheduler.tick(Host(repo_root=str(tmp_path), mem_root=mem_root))
    assert open(cursor, encoding="utf-8").read() == body


class _Clock:
    """假时钟：sleep 只推进时间；按时间表给出流水文件的写入时间。"""
    def __init__(self, stamps):
        self.now, self.stamps = 1000.0, stamps

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def stamp(self):
        return max([at for at in self.stamps if at <= self.now] or [0.0])


def _wait(clock, wait=1800, seen=900.0, **host_fields):
    host = Host(repo_root="/tmp/none", mem_root="/tmp/none/.memory", **host_fields)
    start = clock.now
    reason, stamp = scheduler.wait_for_next(host, wait, seen, sleep=clock.sleep, clock=clock.time)
    return reason, stamp, clock.now - start


def test_new_events_bring_the_next_run_forward_after_a_quiet_minute():
    clock = _Clock([1100.0])
    reason, stamp, waited = _wait(clock, events_stamp=lambda: clock.stamp())
    assert reason == "events" and stamp == 1100.0
    assert 100 + scheduler.EVENT_QUIET <= waited <= 100 + scheduler.EVENT_QUIET + scheduler.POLL


def test_continuous_events_wait_no_longer_than_the_cap_and_idle_waits_the_full_interval(monkeypatch):
    clock = _Clock([1010.0 + 30 * n for n in range(40)])
    reason, _stamp, waited = _wait(clock, events_stamp=lambda: clock.stamp())
    assert reason == "events" and waited <= scheduler.EVENT_MAX_WAIT + 2 * scheduler.POLL
    # 没有新流水：等满固定间隔，不提前。
    clock = _Clock([900.0])
    assert _wait(clock, events_stamp=lambda: clock.stamp())[0::2] == ("interval", 1800)
    # 读不到写入时间、未注入或已关闭：同样只按固定间隔。
    clock = _Clock([])

    def broken():
        raise OSError("gone")
    assert _wait(clock, events_stamp=broken)[0] == "interval"
    clock = _Clock([1100.0])
    assert _wait(clock)[0::2] == ("interval", 1800)
    monkeypatch.setenv("MEMORY_ENGINE_EVENT_TRIGGER", "off")
    clock = _Clock([1100.0])
    assert _wait(clock, events_stamp=lambda: clock.stamp())[0] == "interval"


def test_tick_seeds_items_of_an_existing_model_without_calling_the_engine(tmp_path, monkeypatch):
    from memory_engine import claims, project_memory as pm
    from memory_engine.frontmatter import write_note
    monkeypatch.setenv("MEMORY_ENGINE_PROJECT_MEMORY", "off")
    mem_root = _fixture(tmp_path)
    body = "\n\n".join("## %s\n\n%s" % pair for pair in zip(pm.HEADINGS, (
        "背景。", "### 待操作\n\n- **验收**：刷新页面。", "### 事项甲\n\n进行中。", "- 不直接推主干。")))
    write_note(pm.model_path(mem_root, "incident"), {"id": pm.model_id("incident"), "role": "rollup"}, body)
    scheduler.tick(Host(repo_root=str(tmp_path), mem_root=mem_root))
    table = claims.fold(claims.read_ops(mem_root, "incident"))
    assert sorted(c["kind"] for c in table.values()) == ["constraint", "progress", "todo"]
    rep = open(os.path.join(mem_root, ".curator", "dream", "latest.md"), encoding="utf-8").read()
    assert "首次登记事项：1 个工作区" in rep
