"""已删除助理：删除即归档，可列出、恢复、彻底清除；清除不越出 Caroline 自己的目录。"""
from contextlib import nullcontext
from io import BytesIO
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import pytest

from workflow import api as wf_api
from workflow import archive


class _Adapter:
    def __init__(self, index):
        self.index = index


@pytest.fixture
def env(tmp_path, monkeypatch):
    import workbench
    wb = tmp_path / ".workbench"
    (wb / "workspaces").mkdir(parents=True)
    registry = wb / "domains.json"
    registry.write_text(json.dumps([
        {"id": "as-keep", "kind": "assistant", "name": "Keep"},
        {"id": "as-gone", "kind": "assistant", "name": "Gone", "avatar": "G",
         "repos": [{"path": str(tmp_path / "external")}]},
    ]), encoding="utf-8")
    monkeypatch.setattr(workbench, "WB_DOMAINS", str(registry))
    monkeypatch.setattr(archive, "ARCHIVE", str(wb / "domains-archived.json"))
    monkeypatch.setattr(archive, "REPO_ROOT", str(tmp_path))
    monkeypatch.setattr(archive, "WB_WS_DIR", str(wb / "workspaces"))
    monkeypatch.setattr(archive, "_builtin_domain_ids", lambda: set())
    monkeypatch.setattr(wf_api, "_ensure_domain_dir", lambda did: None)
    monkeypatch.setattr(wf_api, "_builtin_domain_ids", lambda: set())
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "big.bin").write_bytes(b"x" * 4096)
    external = tmp_path / "external"
    external.mkdir()
    (external / "keep.txt").write_text("keep", encoding="utf-8")
    for did in ("as-gone", "as-keep", "as-old"):
        home = tmp_path / "domains" / did
        home.mkdir(parents=True)
        (home / "TASKS.md").write_text("x" * 10, encoding="utf-8")
        os.symlink(shared, home / "common")
        (tmp_path / ".memory" / did).mkdir(parents=True)
    (wb / "workspaces" / "as-gone.role.md").write_text("role", encoding="utf-8")
    index = {"adp_main": {"domain": "as-gone"}, "adp_child": {"domain": "as-gone", "assistant_parent": "as-gone"},
             "adp_other": {"domain": "as-keep"}, "adp_old": {"domain": "as-old"}}
    adapter = _Adapter(index)
    monkeypatch.setattr(wf_api, "_all_adapters", lambda: [adapter])
    return SimpleNamespace(root=tmp_path, registry=registry, index=index, shared=shared, external=external)


def _request(path, method="GET", deleted=None):
    from session import api as session_api
    import self_update

    def delete(h, sid):
        if deleted is not None:
            deleted.append(sid)
        return None
    handler = SimpleNamespace(headers={"Content-Length": "0"}, rfile=BytesIO(b""),
                              _adapter_owning=lambda sid: None,
                              _send_json=lambda data, status=200: (status, data))
    orig_delete, orig_work = session_api._delete_session_permanently, self_update.tracked_work
    session_api._delete_session_permanently = delete
    self_update.tracked_work = lambda **_: nullcontext(True)
    try:
        return wf_api.handle(handler, path, "", method)
    finally:
        session_api._delete_session_permanently = orig_delete
        self_update.tracked_work = orig_work


def _registered(env):
    return [d["id"] for d in json.loads(env.registry.read_text(encoding="utf-8"))]


def test_delete_archives_and_listing_includes_unregistered_directories(env):
    assert _request("/workbench/domains/as-gone", "DELETE") == (200, {"ok": True})
    assert _registered(env) == ["as-keep"]
    status, body = _request("/workbench/archived-domains")
    assert status == 200
    rows = {r["id"]: r for r in body["items"]}
    assert set(rows) == {"as-gone", "as-old"}
    gone, old = rows["as-gone"], rows["as-old"]
    assert gone["name"] == "Gone" and gone["avatar"] == "G" and gone["deleted_at"] > 0
    assert gone["sessions"] == 2 and not gone["unregistered"]
    # 软链指向的共享目录不计入占用。
    assert gone["bytes"] == 10 + 4
    assert old["unregistered"] and old["name"] == "" and old["deleted_at"] == 0 and old["sessions"] == 1


def test_restore_returns_entry_and_unregistered_directory_gets_unnamed_entry(env):
    _request("/workbench/domains/as-gone", "DELETE")
    assert _request("/workbench/archived-domains/as-gone/restore", "POST")[1]["ok"]
    assert _request("/workbench/archived-domains/as-old/restore", "POST")[1]["ok"]
    rows = {d["id"]: d for d in json.loads(env.registry.read_text(encoding="utf-8"))}
    assert rows["as-gone"]["name"] == "Gone" and rows["as-gone"]["repos"]
    assert rows["as-old"] == {**rows["as-old"], "name": "未命名助理", "kind": "assistant"}
    assert _request("/workbench/archived-domains")[1]["items"] == []
    # 已登记的助理不能经归档接口恢复或清除。
    assert _request("/workbench/archived-domains/as-keep/restore", "POST")[0] == 404
    assert _request("/workbench/archived-domains/as-keep", "DELETE")[0] == 404


def test_purge_removes_only_caroline_data_and_all_owned_sessions(env):
    _request("/workbench/domains/as-gone", "DELETE")
    deleted = []
    assert _request("/workbench/archived-domains/as-gone", "DELETE", deleted) == (200, {"ok": True, "id": "as-gone"})
    assert sorted(deleted) == ["adp_child", "adp_main"]
    root = env.root
    assert not (root / "domains" / "as-gone").exists()
    assert not (root / ".memory" / "as-gone").exists()
    assert not (root / ".workbench" / "workspaces" / "as-gone.role.md").exists()
    assert (env.shared / "big.bin").exists()
    assert (env.external / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert (root / "domains" / "as-keep").is_dir() and (root / ".memory" / "as-keep").is_dir()
    assert [r["id"] for r in _request("/workbench/archived-domains")[1]["items"]] == ["as-old"]


def test_purge_stops_and_keeps_archive_when_a_session_cannot_be_deleted(env, monkeypatch):
    _request("/workbench/domains/as-gone", "DELETE")
    busy = ({"error": "请等待当前回合结束后再删除", "code": "session_busy"}, 409)
    assert archive.purge("as-gone", lambda: [_Adapter(env.index)], lambda sid: busy) == busy
    assert (env.root / "domains" / "as-gone").is_dir()
    assert archive.is_archived("as-gone")


def test_new_assistant_cannot_take_an_archived_id(env):
    _request("/workbench/domains/as-gone", "DELETE")
    raw = json.dumps({"id": "as-gone", "name": "X", "kind": "assistant"}).encode()
    handler = SimpleNamespace(headers={"Content-Length": str(len(raw))}, rfile=BytesIO(raw),
                              _adapter_owning=lambda sid: None,
                              _send_json=lambda data, status=200: (status, data))
    assert wf_api.handle(handler, "/workbench/domains", "", "POST")[0] == 409
