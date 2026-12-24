"""助理字段:注册表条目的校验与部分更新,以及角色说明进入系统约定。"""
from io import BytesIO
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import pytest

from workflow import api as wf_api


def test_assistant_fields_are_validated_and_only_present_keys_returned():
    assert wf_api._assistant_clean({"name": "x"}) == {}
    out = wf_api._assistant_clean({"avatar": " 🙂 ", "engine": "claude", "model": "opus",
                                   "session": "abc-1", "role": " 你好 "})
    assert out == {"avatar": "🙂", "engine": "claude", "model": "opus", "session": "abc-1", "role": "你好"}


@pytest.mark.parametrize("body", [
    {"engine": "nope"}, {"avatar": "123456789"}, {"model": "a b"},
    {"session": "../x"}, {"role": 3}, {"role": "x" * 8001},
])
def test_invalid_assistant_fields_are_rejected(body):
    with pytest.raises(ValueError):
        wf_api._assistant_clean(body)


def test_role_file_is_written_and_cleared(tmp_path, monkeypatch):
    monkeypatch.setattr(wf_api, "WB_WS_DIR", str(tmp_path))
    wf_api._assistant_role_write("as-1", "负责研发")
    assert (tmp_path / "as-1.role.md").read_text(encoding="utf-8") == "负责研发\n"
    wf_api._assistant_role_write("as-1", "")
    assert not (tmp_path / "as-1.role.md").exists()


def test_role_enters_the_system_constant(tmp_path, monkeypatch):
    from grounding import builder
    ws_dir = tmp_path / ".workbench" / "workspaces"
    ws_dir.mkdir(parents=True)
    (ws_dir / "as-1.role.md").write_text("称呼我老罗。\n", encoding="utf-8")
    import workbench
    monkeypatch.setattr(workbench, "_wb_domains_read", lambda: [{"id": "as-1", "name": "研发助理"}])

    class _D:
        @staticmethod
        def _grounding_index(*a, **k):
            return ""
    monkeypatch.setattr(builder, "_domains", lambda: _D)
    text = builder.constant(str(tmp_path), "as-1")
    assert "## 助理角色" in text and "你是助理「研发助理」" in text and "称呼我老罗。" in text
    assert "## 助理角色" not in builder.constant(str(tmp_path), "other")


def _assistant_request(path, method="GET", body=None, query="", owner=None):
    raw = json.dumps(body or {}).encode("utf-8")
    handler = SimpleNamespace(headers={"Content-Length": str(len(raw))}, rfile=BytesIO(raw),
                              _adapter_owning=owner or (lambda sid: None),
                              _send_json=lambda data, status=200: (status, data))
    return wf_api.handle(handler, path, query, method)


def test_temporary_assistant_api_uses_registered_parent_and_requires_owned_child_to_stop(monkeypatch):
    from contextlib import nullcontext
    from session import api as session_api
    import self_update

    path = '/workbench/domains/as-parent/assistant-children'
    parent = {'id': 'as-parent', 'kind': 'assistant', 'session': 'adp_parent'}
    index = {'adp_parent': {}, 'adp_child': {'assistant_parent': 'as-parent'},
             'adp_other': {'assistant_parent': 'as-other'}}
    monkeypatch.setattr(wf_api, '_wb_domains_read', lambda: [parent])
    monkeypatch.setattr(self_update, 'tracked_work', lambda **_: nullcontext(True))
    state, events = {'state': 'running'}, []

    def fork(sid, *, owner, assistant_parent, assistant_child_name):
        events.append(('fork', sid, assistant_parent, assistant_child_name))
        cid = 'adp_child2' if sid == 'adp_child' else 'adp_child'
        return {'id': cid, 'assistant_parent': assistant_parent, 'domain': assistant_parent,
                'assistant_child_name': assistant_child_name, 'forked_from': sid,
                'engine': 'pi', 'shepherd_mode': True, 'shepherd_trial': False, 'time': {}}

    def stop(sid):
        events.append(('stop', sid))
        state['state'] = 'ready'

    owner = SimpleNamespace(name='shepherd', index=index, fork_session=fork,
                            turn_state=lambda _: state, abort=stop)
    monkeypatch.setattr(session_api, '_delete_session_permanently',
                        lambda h, sid: events.append(('delete', sid)))
    def request(p, method, q='', body=None):
        return _assistant_request(p, method, body=body, query=q, owner=lambda _: owner)

    for bad in (None, '', '  ', 123, 'A' * 41, '一\n二', 'a\ud800'):
        assert request(path, 'POST', body={'name': bad})[0] == 422
    for bad_src in (123, '  ', '../bad', 'a' * 201):
        assert request(path, 'POST', body={'name': '子分支', 'source': bad_src})[0] == 422
    for wrong_src in ('adp_parent', 'adp_other', 'adp_missing'):
        assert request(path, 'POST', body={'name': '子分支', 'source': wrong_src})[0] == 404
    assert not events
    status, row = request(path, 'POST', body={'name': '  界面检查  '})
    assert status == 201 and row['assistant_child_name'] == '界面检查'
    status2, row2 = request(path, 'POST', body={'name': '  二次检查  ', 'source': 'adp_child'})
    assert status2 == 201 and row2['id'] == 'adp_child2'
    assert row2['assistant_parent'] == 'as-parent' and row2['forked_from'] == 'adp_child'
    assert events == [('fork', 'adp_parent', 'as-parent', '界面检查'),
                      ('fork', 'adp_child', 'as-parent', '二次检查')]
    for sid in ('adp_parent', 'adp_other', 'adp_missing'):
        assert request(f'{path}/{sid}', 'DELETE', 'stop=1')[0] == 404
    assert request(path + '/adp_child', 'DELETE')[1]['code'] == 'assistant_child_busy'
    assert len(events) == 2
    assert request(path + '/adp_child', 'DELETE', 'stop=1') == (200, {'ok': True, 'id': 'adp_child'})
    assert events[2:] == [('stop', 'adp_child'), ('delete', 'adp_child')]


def test_main_session_from_before_shepherd_is_branched_by_shepherd(monkeypatch):
    from contextlib import nullcontext
    import engine
    import self_update
    native, calls = SimpleNamespace(name='pi'), []

    def fork(sid, **kwargs):
        calls.append((sid, kwargs))
        return {'id': 'adp_child', 'assistant_parent': 'as-parent', 'domain': 'as-parent',
                'assistant_child_name': '检查', 'forked_from': sid, 'engine': 'pi',
                'shepherd_mode': True, 'shepherd_trial': False, 'time': {}}

    monkeypatch.setattr(wf_api, '_wb_domains_read', lambda: [
        {'id': 'as-parent', 'kind': 'assistant', 'session': 'adp_native'}])
    monkeypatch.setattr(wf_api, '_wb_domains_write', lambda _: pytest.fail('the main conversation stays registered'))
    monkeypatch.setattr(self_update, 'tracked_work', lambda **_: nullcontext(True))
    monkeypatch.setattr(engine, '_shepherd', lambda: SimpleNamespace(name='shepherd', fork_session=fork))
    status, row = _assistant_request('/workbench/domains/as-parent/assistant-children', 'POST',
                                     body={'name': '检查'}, owner=lambda _: native)
    assert status == 201 and row['forked_from'] == 'adp_native'
    assert calls == [('adp_native', {'owner': native, 'assistant_parent': 'as-parent',
                                     'assistant_child_name': '检查'})]


@pytest.mark.parametrize('sid', ['', 'adp_gone'])
def test_missing_main_session_lists_own_conversations_without_relinking(monkeypatch, capsys, sid):
    import memory_targets
    parent = {'id': 'as-parent', 'kind': 'assistant', 'session': sid}
    rows = [{'id': 'adp_new', 'domain': 'as-parent', 'title': '私密标题', 'time': {'updated': 9}},
            {'id': 'adp_child', 'domain': 'as-parent', 'assistant_parent': 'as-parent', 'time': {'updated': 8}},
            {'id': 'adp_task', 'domain': 'as-parent', 'task': True, 'time': {'updated': 7}},
            {'id': 'adp_other', 'domain': 'as-other', 'time': {'updated': 6}},
            {'id': 'adp_old', 'domain': 'as-parent', 'title': '', 'time': {}}]
    monkeypatch.setattr(wf_api, '_wb_domains_read', lambda: [parent])
    monkeypatch.setattr(wf_api, '_wb_domains_write', lambda _: pytest.fail('must not relink by itself'))
    monkeypatch.setattr(memory_targets, 'adapter', lambda: SimpleNamespace(list_sessions=lambda: rows))

    def create():
        return _assistant_request('/workbench/domains/as-parent/assistant-children', 'POST',
                                  body={'name': '检查'}, owner=lambda _: None)

    status, body = create()
    assert status == 409 and body['code'] == 'assistant_session_missing'
    assert body['sessions'] == [{'id': 'adp_new', 'title': '私密标题', 'updated': 9},
                                {'id': 'adp_old', 'title': '', 'updated': 0}]
    logged = capsys.readouterr().out
    assert '登记=' + (sid or '空') in logged and '可关联=2' in logged and '私密标题' not in logged
    # No conversation to relink, or the conversation service is not loaded yet.
    for ad in (SimpleNamespace(list_sessions=lambda: rows[1:4]), None):
        monkeypatch.setattr(memory_targets, 'adapter', lambda ad=ad: ad)
        status, empty = create()
        assert status == 409 and empty['sessions'] == [] and empty['error'] != body['error']


def test_temporary_assistant_rename_validates_name_and_only_touches_owned_child():
    path = '/workbench/domains/as-parent/assistant-children'
    calls = []

    def rename(sid, parent, name):
        calls.append((sid, parent, name))
        return sid == 'adp_child' and parent == 'as-parent'

    owner = SimpleNamespace(name='shepherd', rename_assistant_child=rename)

    def request(sid, body, own=owner):
        return _assistant_request(f'{path}/{sid}', 'PUT', body=body, owner=lambda _: own)

    for bad in (None, '', '  ', 123, 'A' * 41, '一\n二'):
        assert request('adp_child', {'name': bad})[0] == 422
    assert not calls
    assert request('adp_child', {'name': '  图标  '}) == (
        200, {'id': 'adp_child', 'assistant_parent': 'as-parent', 'assistant_child_name': '图标'})
    assert request('adp_other', {'name': 'X'})[0] == 404
    assert request('adp_child', {'name': 'X'}, own=SimpleNamespace(name='pi'))[0] == 404
    assert calls == [('adp_child', 'as-parent', '图标'), ('adp_other', 'as-parent', 'X')]


def test_assistant_links_and_unlinks_multiple_folders_without_replacing_cwd_or_session(tmp_path, monkeypatch):
    import domains
    primary = tmp_path / "domains" / "as-1"
    first, second = tmp_path / "资料 1", tmp_path / "资料 2"
    for folder in (first, second):
        folder.mkdir()
    document = first / "README.md"
    document.write_text("Directory contents must stay on disk.", encoding="utf-8")
    assistant = {"id": "as-1", "kind": "assistant", "session": "sid-1"}
    rows, writes = [assistant], []
    monkeypatch.setattr(domains, "REPO_ROOT", str(tmp_path))
    monkeypatch.setattr(wf_api, "_wb_domains_read", lambda: rows)
    monkeypatch.setattr(wf_api, "_wb_domains_write", lambda value: writes.append(value))
    monkeypatch.setattr(wf_api, "_ensure_domain_dir", lambda did: None)
    monkeypatch.setattr(domains, "_domain_entry", lambda did: assistant if did == "as-1" else None)
    monkeypatch.setattr(wf_api, "_repo_scan_sessions", lambda path: pytest.fail("assistant folder scanned"))

    def request(method="GET", body=None, query=""):
        return _assistant_request("/workbench/domains/as-1/repos", method, body, query)

    assert request() == (200, {"repos": []})
    for invalid in ("", "relative", None, str(tmp_path / "missing")):
        assert request("POST", {"op": "add", "path": invalid})[0] == 422
    assert not writes
    for folder in (first, second):
        assert request("POST", {"op": "add", "path": str(folder)})[1]["ok"]
    assert request("POST", {"op": "add", "path": str(first)})[0] == 422
    assert [item["path"] for item in request(query="scan=1")[1]["repos"]] == [str(first), str(second)]
    for op in ("list-sessions", "import-sessions"):
        assert request("POST", {"op": op, "path": str(first)})[0] == 400
    assert request("POST", {"op": "remove", "path": str(first)})[1]["ok"]
    assert [item["path"] for item in request()[1]["repos"]] == [str(second)]
    assert len(writes) == 3
    assert domains._domain_dir("as-1") == str(primary) and assistant["session"] == "sid-1"
    assert document.read_text(encoding="utf-8") == "Directory contents must stay on disk."


def test_assistant_independent_directory_and_legacy_folder_compatibility(tmp_path, monkeypatch):
    import assets
    import domains
    import workbench

    legacy_dir = tmp_path / "old-work"
    legacy_dir.mkdir()
    document = legacy_dir / "existing.txt"
    document.write_text("keep", encoding="utf-8")
    registry = tmp_path / ".workbench" / "domains.json"
    registry.parent.mkdir()
    original = [{"id": "as-old", "kind": "assistant", "dir": str(legacy_dir),
                 "session": "sid-old", "engine": "claude", "model": "opus", "avatar": "C"}]
    registry.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(workbench, "WB_DOMAINS", str(registry))
    monkeypatch.setattr(wf_api, "WB_WS_DIR", str(registry.parent / "workspaces"))
    monkeypatch.setattr(wf_api, "_builtin_domain_ids", lambda: ())
    monkeypatch.setattr(domains, "REPO_ROOT", str(tmp_path))
    monkeypatch.setattr(domains, "_legacy_agents_md_off", lambda: True)
    monkeypatch.setattr(domains, "_provision_memory", lambda *args: None)

    old_home = tmp_path / "domains" / "as-old"
    new_home = tmp_path / "domains" / "as-new"
    assert domains._domain_dir("as-old") == str(old_home)
    assert assets._fs_base("as-old") == str(old_home) and old_home.is_dir()
    assert [r["path"] for r in _assistant_request("/workbench/domains/as-old/repos")[1]["repos"]] == [str(legacy_dir)]
    assert json.loads(registry.read_text(encoding="utf-8")) == original  # Read-time projection only.

    body = {"id": "as-new", "kind": "assistant", "name": "New", "role": "Prompt", "engine": "pi"}
    assert _assistant_request("/workbench/domains", "POST", {**body, "dir": str(legacy_dir)})[0] == 422
    assert _assistant_request("/workbench/domains", "POST", body)[0] == 200
    assert assets._fs_base("as-new") == str(new_home) and new_home.is_dir()
    assert new_home != old_home
    edit = "/workbench/domains/as-old/assistant"
    assert _assistant_request(edit, "POST", {"dir": str(new_home)})[0] == 422
    assert _assistant_request(edit, "POST", {"name": "Renamed", "engine": "claude"})[0] == 200
    assert _assistant_request(edit)[1]["model"] == "opus"
    assert _assistant_request(edit, "POST", {"engine": "pi"})[0] == 200
    row = _assistant_request(edit)[1]
    assert row["session"] == "sid-old" and row["avatar"] == "C" and row["model"] == ""
    assert _assistant_request("/workbench/domains/as-old/repos", "POST", {"op": "remove", "path": str(legacy_dir)})[0] == 200
    assert _assistant_request("/workbench/domains/as-old/repos")[1]["repos"] == []
    assert document.read_text(encoding="utf-8") == "keep"


def test_assistant_folder_context_does_not_read_linked_files(tmp_path, monkeypatch):
    import domains
    from grounding import builder

    assistant = {"id": "as-1", "kind": "assistant", "repos": [{"path": str(tmp_path)}]}
    monkeypatch.setattr(domains, "_domain_entry", lambda did: assistant)
    monkeypatch.setattr(builder, "_read", lambda *args: pytest.fail("linked folder contents were read"))
    for locale, heading in (("zh", "关联目录"), ("en", "Linked folders")):
        context = builder._repos_with_conventions(domains, "as-1", "", locale=locale)
        assert heading in context and str(tmp_path) in context


def test_assistant_folder_context_says_where_to_look_first(tmp_path, monkeypatch):
    import domains
    from grounding import builder

    folder = tmp_path / "demo-shop"
    (folder / "private-subfolder").mkdir(parents=True)
    assistant = {"id": "as-1", "kind": "assistant", "repos": [{"path": str(folder)}]}
    monkeypatch.setattr(domains, "_domain_entry", lambda did: assistant)
    expected = {
        "zh": ("默认在以下目录中", "先在这些目录中定位", "`AGENTS.md`", "以用户指定的为准",
               "不要扫描整个用户主目录或磁盘"),
        "en": ("in these folders by default", "Locate the target here first", "`AGENTS.md`",
               "names another location", "do not scan the home directory"),
    }
    for locale, phrases in expected.items():
        context = builder._repos_with_conventions(domains, "as-1", "", locale=locale)
        assert all(phrase in context for phrase in phrases)
        assert "private-subfolder" not in context  # Names inside a folder are never sent unasked.
    assistant["repos"] = []
    assert builder._repos_with_conventions(domains, "as-1", "") == ""
