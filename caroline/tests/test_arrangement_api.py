"""安排管理面：创建、确认、启停与立即发送。"""
from io import BytesIO
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LIB = os.path.join(ROOT, "caroline", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
_argv = sys.argv
sys.argv = ["ui_server.py", os.path.join(ROOT, "frontend"), "7999", "7998", ROOT]
try:
    from arrangement import api, store
finally:
    sys.argv = _argv

PAGE = {"X-Caroline-Settings": "1", "Sec-Fetch-Site": "same-origin"}
BODY = {"instruction": "看反馈群", "target": {"mode": "session", "session_id": "adp_monica"},
        "trigger": {"kind": "weekdays", "time": "09:00"}}


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "REPO_ROOT", str(tmp_path))
    monkeypatch.setattr(api, "_me", lambda: "desktop")
    return str(tmp_path)


class H:
    def __init__(self, body, headers):
        raw = json.dumps(body or {}).encode()
        self.headers = {"Content-Length": str(len(raw)), **headers}
        self.rfile = BytesIO(raw)

    def _send_json(self, obj, code=200):
        self.out, self.code = obj, code


def call(path="", method="GET", body=None, headers=PAGE):
    h = H(body, headers)
    api.handle(h, api.PREFIX + path, "", method)
    return h


def test_page_creates_confirmed_schedule_then_manages_it():
    made = call("", "POST", BODY)
    item = made.out["item"]
    assert made.code == 200 and item["confirmed"] and item["next_at"]
    assert [x["id"] for x in call().out["items"]] == [item["id"]]
    assert call(f"/{item['id']}/toggle", "POST").out["item"]["enabled"] is False
    assert call(f"/{item['id']}", "DELETE").out == {"ok": True}


def test_script_schedule_waits_for_the_user_to_confirm(root):
    item = call("", "POST", {**BODY, "confirmed": True}, headers={}).out["item"]
    path = f"/{item['id']}"
    assert item["confirmed"] is False
    assert call(path + "/run", "POST").code == 409
    assert call(path + "/confirm", "POST", headers={}).code == 403
    assert call(path + "/confirm", "POST").out["item"]["confirmed"] is True
    assert call(path, "PUT", {"instruction": "改成别的"}, headers={}).out["item"]["confirmed"] is False


@pytest.mark.parametrize("path,method", [("", "POST"), ("/x/run", "POST"), ("/x", "DELETE")])
def test_other_websites_are_rejected(path, method):
    assert call(path, method, BODY, {**PAGE, "Sec-Fetch-Site": "cross-site"}).code == 403


def test_run_now_queues_once():
    item = call("", "POST", BODY).out["item"]
    first, second = (call(f"/{item['id']}/run", "POST") for _ in range(2))
    assert first.code == 202 and first.out["run"]["status"] == "waiting"
    assert second.code == 409 and "等待" in second.out["error"]
    assert call("/runs/" + first.out["run"]["id"]).out["run"]["session_id"] == "adp_monica"


def test_missing_target_is_rejected():
    assert call("", "POST", {**BODY, "target": None}).code == 422


def test_custom_repeat_survives_create_read_and_edit():
    trigger = {"kind": "custom", "unit": "week", "every": 2, "weekdays": [0, 4],
               "start_date": "2090-01-01", "end_date": "2090-12-31", "time": "10:35"}
    row = call("", "POST", {**BODY, "trigger": trigger}).out["item"]
    edited = call(f"/{row['id']}", "PUT", {"instruction": "整理详细周报"}).out["item"]
    assert edited["trigger"] == row["trigger"] == trigger and edited["next_at"] == row["next_at"]


@pytest.mark.parametrize("trigger,text", [
    ({"kind": "custom", "unit": "day", "every": 1, "start_date": "2000-01-01",
      "end_date": "2000-01-02", "time": "09:00"}, "已结束"),
    ({"kind": "once", "date": "2000-01-01", "time": "09:00"}, "时间已过")])
def test_expired_schedule_cannot_be_resumed(root, trigger, text):
    row = store.create(root, {**BODY, "enabled": False, "confirmed": True, "trigger": trigger, "next_at": 0})
    got = call(f"/{row['id']}/toggle", "POST")
    assert got.code == 422 and text in got.out["error"]
    assert store.get(root, row["id"])["enabled"] is False
