"""定时留言：到点以用户身份发给会话；未经确认不发，重启后不重复发。"""
from contextlib import nullcontext
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from arrangement import scheduler, store
import test_shepherd_agy

SID = "adp_monica"
BODY = {"instruction": "看一下反馈群", "target": {"mode": "session", "session_id": SID},
        "trigger": {"kind": "interval", "minutes": 30}}


class Busy(Exception):
    code = "session_busy"


class World:
    def __init__(self, root):
        self.root, self.receipts, self.idle, self.sent = str(root), {}, True, []
        self.ad = SimpleNamespace(name="shepherd", index={SID: {}},
                                  request_status=lambda sid, rid: self.receipts.get(rid, {"status": "unknown"}),
                                  prompt_async=self.prompt)
        self.slots = SimpleNamespace(owner=lambda sid: self.ad, idle=lambda sid: self.idle)

    def prompt(self, sid, text, opts, atts, **kw):
        rid = kw["client_request_id"]
        assert "peer_head" not in kw      # 普通用户消息，不是跨会话留言
        if rid not in self.receipts:
            self.sent.append((sid, text))
            self.receipts[rid] = {"status": "accepted"}
        return self.receipts[rid]

    def add(self, by_user=True, **changes):
        return store.create(self.root, scheduler.declaration({**BODY, **changes}, by_user=by_user))

    def due(self, item):
        store.update(self.root, item["id"], {"next_at": 1})
        return scheduler.tick(self.root)

    def pump(self):
        scheduler.pump(self.root, self.slots)
        return store.runs(self.root)


@pytest.fixture
def world(tmp_path):
    with mock.patch.object(scheduler, "_options", return_value={}), \
            mock.patch("self_update.admit_work", side_effect=lambda **kw: nullcontext(True)):
        yield World(tmp_path)


def test_due_message_is_sent_as_the_user_and_tracks_the_real_result(world):
    world.due(world.add())
    run, = world.pump()
    assert world.sent == [(SID, "看一下反馈群")] and run["status"] == "running"
    world.receipts["schedule_" + run["id"]] = {"status": "finished", "reason": "completed"}
    assert world.pump()[0]["status"] == "succeeded"
    assert len(world.sent) == 1


@pytest.mark.parametrize("receipt,status", [
    ({"status": "finished", "reason": "interrupted"}, "failed"),
    ({"status": "rejected", "reason": "x"}, "failed"),
    ({"status": "uncertain"}, "unknown")])
def test_undone_or_unclear_results_are_not_success(world, receipt, status):
    world.due(world.add())
    run, = world.pump()
    world.receipts["schedule_" + run["id"]] = receipt
    assert world.pump()[0]["status"] == status


def test_assistant_created_schedule_never_speaks_for_the_user(world):
    item = world.add(by_user=False)
    assert item["confirmed"] is False
    assert world.due(item) == 0 and world.pump() == [] and not world.sent


@pytest.mark.parametrize("change", [
    {"instruction": "删除所有文件"}, {"target": {"mode": "session", "session_id": "adp_other"}},
    {"trigger": {"kind": "interval", "minutes": 1}}])
def test_assistant_edit_revokes_confirmation(world, change):
    item = world.add()
    assert scheduler.declaration({"name": "改名"}, item)["confirmed"] is True
    assert scheduler.declaration(change, item)["confirmed"] is False
    assert scheduler.declaration({**change, "confirmed": True}, item)["confirmed"] is False


def test_queued_message_is_dropped_when_confirmation_is_revoked(world):
    item = world.add(); world.idle = False
    world.due(item); world.pump()
    store.update(world.root, item["id"], {"confirmed": False}); world.idle = True
    assert world.pump()[0]["status"] == "failed" and not world.sent


def test_busy_conversation_keeps_one_waiting_message(world):
    item = world.add(); world.idle = False
    for _ in range(3):
        world.due(item); world.pump()
    run, = store.runs(world.root)
    assert run["status"] == "waiting" and run["skipped"] == 2
    world.idle = True; world.pump()
    assert len(world.sent) == 1


def test_race_with_user_message_waits_instead_of_failing(world):
    world.due(world.add())
    with mock.patch.object(world.ad, "prompt_async", side_effect=Busy()):
        assert world.pump()[0]["status"] == "waiting"
    assert world.pump()[0]["status"] == "running" and len(world.sent) == 1


def test_crash_after_send_does_not_send_again(world):
    world.due(world.add())
    with mock.patch.object(scheduler, "_settle", side_effect=[False, RuntimeError("crash")]):
        world.pump()
    assert store.runs(world.root)[0]["status"] == "waiting" and len(world.sent) == 1
    assert world.pump()[0]["status"] == "running" and len(world.sent) == 1


def test_expired_message_is_not_sent_late(world):
    world.idle = False
    world.due(world.add(expire_minutes=10))
    run, = world.pump()
    store.run_update(world.root, run["id"], {"created_at": time.time() - 601}); world.idle = True
    run, = world.pump()
    assert run["status"] == "failed" and "时限" in run["error"] and not world.sent


def test_new_conversation_is_created_once(world):
    world.idle = False
    item = world.add(target={"mode": "new", "domain": "as-1"})
    with mock.patch.object(scheduler, "_new_session", return_value=SID) as create:
        world.due(item); world.pump(); world.pump(); world.idle = True; world.pump()
    create.assert_called_once_with("as-1")
    assert len(world.sent) == 1


def test_new_conversation_failure_is_reported_and_not_retried(world):
    item = world.add(target={"mode": "new", "domain": "gone"})
    with mock.patch.object(scheduler, "_new_session", side_effect=RuntimeError("no engine")) as create:
        world.due(item); world.pump(); run, = world.pump()
    create.assert_called_once(); assert run["status"] == "failed" and "no engine" in run["error"]


def test_deleted_conversation_is_reported(world):
    world.due(world.add()); world.ad.index = {}
    assert world.pump()[0]["status"] == "failed" and not world.sent


def test_legacy_schedules_are_backed_up_and_never_fire(world):
    old = store.create(world.root, {"name": "旧", "instruction": "x", "enabled": True, "next_at": 1})
    keep = world.add()
    assert scheduler.tick(world.root) == 0
    assert store.retire_legacy(world.root) == 1 and store.retire_legacy(world.root) == 0
    assert [x["id"] for x in store.list_all(world.root)] == [keep["id"]]
    assert old["id"] in (Path(world.root) / ".workbench/arrangements-legacy.json").read_text()


@pytest.mark.parametrize("target", [None, {}, {"mode": "session"}, {"mode": "session", "session_id": "../x"}])
def test_target_is_required(target):
    with pytest.raises(ValueError):
        scheduler.declaration({**BODY, "target": target})


class RealConversation(test_shepherd_agy.Product):
    """真实 Shepherd 适配器与留言箱；引擎进程用本地替身，不发模型请求。"""

    def test_schedule_runs_as_an_ordinary_user_message(self):
        from peer_slots import PeerSlots
        box = PeerSlots(str(self.root / "data"), self.bus, lambda sid: self.adapter)
        root = str(self.root / "schedules")
        item = store.create(root, scheduler.declaration(
            {**BODY, "target": {"mode": "session", "session_id": self.sid}}, by_user=True))
        store.update(root, item["id"], {"next_at": 1})
        with mock.patch("workbench._wb_state_read", return_value={}), \
                mock.patch("self_update.admit_work", side_effect=lambda **kw: nullcontext(True)):
            scheduler.tick(root)
            seen, end = [], time.monotonic() + 30
            while time.monotonic() < end and "succeeded" not in seen:
                scheduler.pump(root, box)
                seen.append(store.runs(root)[0]["status"])
                time.sleep(.05)
        self.assertEqual(seen[-1], "succeeded", store.runs(root)[0])
        self.assertIn("running", seen)
        users = [m for m in self.adapter.messages(self.sid) if m["info"]["role"] == "user"]
        self.assertEqual(len(users), 1)
        part = next(p for p in users[0]["parts"] if p["type"] == "text")
        self.assertEqual(part["text"], BODY["instruction"])
        self.assertFalse(part.get("peer_head"))
        self.assertEqual(len(self.log("prompt")), 1)


for _name in [name for name in dir(test_shepherd_agy.Product) if name.startswith("test_")]:
    if _name not in vars(RealConversation):
        setattr(RealConversation, _name, None)
del test_shepherd_agy   # 导入的用例归原模块
