"""make-arrangement 技能的参数与本地 API 契约。"""
import importlib.util
import json
from pathlib import Path
import sys
from unittest import mock

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".claude/skills/make-arrangement/scripts/create_arrangement.py"
SPEC = importlib.util.spec_from_file_location("make_arrangement_script", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class Response:
    def __init__(self, data):
        self.data = json.dumps(data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.data


def send(monkeypatch, *flags, item=None):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--instruction", "检查", *flags])
    reply = Response({"ok": True, "item": item or {}})
    with mock.patch.object(MODULE.urllib.request, "urlopen", return_value=reply) as call:
        assert MODULE.main() == 0
    return call.call_args.args[0]


def test_defaults_to_the_current_conversation_and_reports_confirmation(monkeypatch, capsys):
    monkeypatch.setenv("CAROLINE_SESSION_ID", "adp_current")
    request = send(monkeypatch, "--kind", "daily", "--time", "09:00", item={"id": "arr_1", "confirmed": False})
    assert request.full_url == "http://127.0.0.1:7865/workbench/arrangements"
    assert json.loads(request.data) == {
        "instruction": "检查", "enabled": True, "expire_minutes": 0,
        "trigger": {"kind": "daily", "time": "09:00"},
        "target": {"mode": "session", "session_id": "adp_current"}}
    assert json.loads(capsys.readouterr().out)["confirmed"] is False


@pytest.mark.parametrize("flags,target", [
    (["--session", "adp_monica"], {"mode": "session", "session_id": "adp_monica"}),
    (["--new-session-in", "as-1"], {"mode": "new", "domain": "as-1"}),
    (["--new-session-in", ""], {"mode": "new", "domain": ""})])
def test_explicit_target_wins(monkeypatch, flags, target):
    monkeypatch.setenv("CAROLINE_SESSION_ID", "adp_current")
    body = json.loads(send(monkeypatch, "--kind", "interval", "--minutes", "30", *flags).data)
    assert body["target"] == target and body["trigger"] == {"kind": "interval", "minutes": 30}


@pytest.mark.parametrize("flags", [[], ["--session", "adp_1", "--expire-minutes", "10081"],
                                   ["--session", "adp_1", "--new-session-in", "as-1"]])
def test_missing_or_conflicting_arguments_send_nothing(monkeypatch, flags):
    monkeypatch.delenv("CAROLINE_SESSION_ID", raising=False)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--instruction", "检查", "--kind", "manual", *flags])
    with mock.patch.object(MODULE.urllib.request, "urlopen") as call, pytest.raises(SystemExit):
        MODULE.main()
    call.assert_not_called()
