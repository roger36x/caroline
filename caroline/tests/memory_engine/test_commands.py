"""commands：_sealed 的新增、更新、校验，退役档名的提示，以及读取命令。不经 curator。"""
import os

import pytest

from memory_engine import commands, store
from memory_engine.commands import EngineError
from memory_engine.frontmatter import read_note, write_note


@pytest.fixture
def root(tmp_path):
    return str(tmp_path / ".memory")


def _files(root):
    out = []
    for d, _dirs, names in os.walk(root):
        out += [os.path.relpath(os.path.join(d, n), root) for n in names]
    return sorted(out)


def test_resolve_tier(root):
    assert commands.resolve_tier("sealed") == "sealed"
    assert commands.resolve_tier("private") == "sealed"
    with pytest.raises(EngineError, match="未知桶"):
        commands.resolve_tier("nope")


@pytest.mark.parametrize("tier", ["pinned", "fact", "sot", "shared"])
def test_retired_tiers_return_notice_and_write_nothing(root, tier):
    with pytest.raises(EngineError, match="已退役") as err:
        commands.add(root, "incident", tier, f"{tier}-one", "锁定约束", "正文",
                     confirmed_by_user=True, kind="fact" if tier == "fact" else "judgment")
    assert err.value.rc == 2
    assert not os.path.exists(root) or _files(root) == []


def test_fact_kind_is_retired_even_under_sealed(root):
    with pytest.raises(EngineError, match="已退役"):
        commands.add(root, "incident", "sealed", "fact-one", "术语", "正文", kind="fact")
    assert not os.path.exists(os.path.join(root, "_sealed", "fact-one.md"))


def test_add_precheck(root):
    with pytest.raises(EngineError, match="id 非法"):
        commands.add(root, "incident", "sealed", "Bad_ID", "s", "b")
    with pytest.raises(EngineError, match="正文为空"):
        commands.add(root, "incident", "sealed", "ok-id", "s", "  ")
    with pytest.raises(EngineError, match="emoji"):
        commands.add(root, "incident", "sealed", "ok-id", "s", "含表情🙂")
    with pytest.raises(EngineError, match="summary 为空"):
        commands.add(root, "incident", "sealed", "ok-id", " ", "正文")
    assert not os.path.exists(os.path.join(root, "_sealed"))


def test_sealed_add_always_lands_in_sealed_dir(root):
    commands.add(root, "incident", "sealed", "m-red", "红线判断", "封存正文",
                 type_="feedback", source="用户口述", gaps="缺日期", links="a, b")
    path = os.path.join(root, "_sealed", "m-red.md")
    assert _files(root) == [os.path.join("_sealed", "m-red.md")]
    fm, body = read_note(path)
    assert fm["id"] == "m-red" and fm["tier"] == "sealed" and fm["kind"] == "judgment"
    assert fm["type"] == "feedback" and fm["source"] == "用户口述" and fm["gaps"] == "缺日期"
    assert fm["links"] == ["a", "b"] and fm["summary"] == "红线判断"
    assert body.strip() == "封存正文"
    # 旧名 private 等价 sealed；工作流参数不影响落点
    commands.add(root, "risk", "private", "m-two", "另一条", "正文二")
    assert os.path.exists(os.path.join(root, "_sealed", "m-two.md"))


def test_add_rejects_existing_id_and_duplicates(root):
    commands.add(root, "incident", "sealed", "m-one", "阈值判断", "结论正文")
    with pytest.raises(EngineError, match="id 已存在"):
        commands.add(root, "incident", "sealed", "m-one", "别的摘要", "正文")
    with pytest.raises(EngineError, match="疑似重复"):
        commands.add(root, "incident", "sealed", "m-dup", "阈值判断", "重复")
    commands.add(root, "incident", "sealed", "m-dup", "阈值判断", "确属新条目", force=True)
    assert os.path.exists(os.path.join(root, "_sealed", "m-dup.md"))


def test_dry_run_writes_nothing(root, capsys):
    commands.add(root, "incident", "sealed", "m-one", "摘要", "正文", dry_run=True)
    assert "[dry-run]" in capsys.readouterr().out
    assert not os.path.exists(os.path.join(root, "_sealed", "m-one.md"))
    commands.add(root, "incident", "sealed", "m-one", "摘要", "正文")
    commands.update(root, "m-one", body="新正文", dry_run=True)
    assert read_note(os.path.join(root, "_sealed", "m-one.md"))[1].strip() == "正文"


def test_update_fields_and_body(root):
    commands.add(root, "incident", "sealed", "m-one", "摘要", "正文", links="a")
    path = os.path.join(root, "_sealed", "m-one.md")
    created = read_note(path)[0]["created"]
    commands.update(root, "m-one", summary="新摘要", source="https://example", body="更新后的正文")
    fm, body = read_note(path)
    assert fm["summary"] == "新摘要" and fm["source"] == "https://example"
    assert body.strip() == "更新后的正文"
    assert fm["created"] == created and fm["updated"]
    assert fm["links"] == ["a"]
    commands.update(root, "m-one", links="")
    assert "links" not in read_note(path)[0]
    with pytest.raises(EngineError, match="无改动"):
        commands.update(root, "m-one")
    with pytest.raises(EngineError, match="emoji"):
        commands.update(root, "m-one", body="含表情🙂")
    with pytest.raises(EngineError, match="id 不存在"):
        commands.update(root, "missing", body="x")


def test_update_refuses_project_model(root):
    path = os.path.join(root, "wf", "notes", "rollup-current.md")
    write_note(path, {"id": "project-memory-wf", "summary": "项目模型"}, "## 项目概况\n\n原文")
    with pytest.raises(EngineError, match="项目模型"):
        commands.update(root, "project-memory-wf", body="改写")
    assert "原文" in read_note(path)[1]


def test_replace_body_keeps_other_fields(root):
    path = os.path.join(root, "wf", "notes", "rollup-current.md")
    write_note(path, {"id": "project-memory-wf", "summary": "项目模型", "role": "rollup",
                      "created": "2026-07-20", "updated": "2026-07-20"}, "旧正文")
    commands.replace_body(path, "新正文")
    fm, body = read_note(path)
    assert body == "新正文\n"
    assert fm["id"] == "project-memory-wf" and fm["role"] == "rollup"
    assert str(fm["created"]) == "2026-07-20" and str(fm["updated"]) != "2026-07-20"


def test_verify_is_retired(root):
    with pytest.raises(EngineError, match="已退役"):
        commands.verify(root, "m-one", by="tester")


def test_lint(root, capsys):
    commands.lint(root)                      # 没有 _sealed 目录也通过
    commands.add(root, "incident", "sealed", "m-one", "摘要", "正文")
    commands.lint(root)
    assert "共 1 条" in capsys.readouterr().out
    bad = os.path.join(root, "_sealed")
    write_note(os.path.join(bad, "wrong-name.md"), {"id": "other-id", "summary": "x"}, "正文")
    write_note(os.path.join(bad, "no-summary.md"), {"id": "no-summary"}, "正文")
    write_note(os.path.join(bad, "emoji.md"), {"id": "emoji", "summary": "x"}, "含表情🙂")
    with open(os.path.join(bad, "broken.md"), "w", encoding="utf-8") as f:
        f.write("没有 frontmatter\n")
    with pytest.raises(EngineError) as err:
        commands.lint(root)
    text = str(err.value)
    assert "4 处" in text
    for needle in ("与文件名不一致", "缺 summary", "emoji", "缺 frontmatter"):
        assert needle in text


# —— 读取 ——

@pytest.fixture
def populated(root):
    write_note(os.path.join(root, "wf", "notes", "rollup-current.md"),
               {"id": "project-memory-wf", "summary": "wf 项目模型", "keywords": ["底图"]},
               "## 项目概况\n\n负责 Alpha 与 Beta 两条线。")
    write_note(os.path.join(root, "other", "notes", "rollup-current.md"),
               {"id": "project-memory-other", "summary": "other 项目模型"}, "只谈 Gamma。")
    write_note(os.path.join(root, "_sealed", "red-line.md"),
               {"id": "red-line", "summary": "禁止事项", "tier": "sealed"}, "不得外发 Alpha 的明细。")
    # 不在读取范围内的目录
    write_note(os.path.join(root, "wf", "sot", "old.md"), {"id": "old-sot", "summary": "旧 sot"}, "Alpha 旧事实")
    write_note(os.path.join(root, "wf", "journal", "j.md"), {"id": "j", "summary": "流水"}, "Alpha 流水")
    os.makedirs(os.path.join(root, ".curator"), exist_ok=True)
    with open(os.path.join(root, "wf", "notes", "broken.md"), "w", encoding="utf-8") as f:
        f.write("Alpha 但没有 frontmatter\n")
    return root


def test_store_scans_only_notes_and_sealed(populated):
    assert sorted(n.id for n in store.iter_notes(populated)) == [
        "project-memory-other", "project-memory-wf", "red-line"]
    assert [n.id for n in store.iter_notes(populated, "sealed")] == ["red-line"]
    assert [n.id for n in store.iter_notes(populated, "private")] == ["red-line"]
    assert sorted(n.id for n in store.iter_notes(populated, "notes")) == [
        "project-memory-other", "project-memory-wf"]
    assert list(store.iter_notes(populated, "sot")) == []
    assert list(store.iter_notes(populated, "journal")) == []
    assert store.find_by_id(populated, "old-sot") is None


def test_search_semantics(populated):
    ids = lambda hits: sorted(n.id for n, _ in hits)  # noqa: E731
    assert ids(store.search(populated, "alpha")) == ["project-memory-wf", "red-line"]
    assert ids(store.search(populated, "alpha beta")) == ["project-memory-wf"]
    assert ids(store.search(populated, '"Alpha 与 Beta"')) == ["project-memory-wf"]
    assert ids(store.search(populated, '"Alpha Beta"')) == []
    assert ids(store.search(populated, "alpha", tier="sealed")) == ["red-line"]
    assert ids(store.search(populated, "alpha", tier="sot")) == []
    assert ids(store.search(populated, "底图", fields=["keywords"])) == ["project-memory-wf"]
    assert ids(store.search(populated, "底图", fields=["summary"])) == []
    assert store.search(populated, "") == []
    # 词分布在不同字段也算同时出现
    (note, where), = store.search(populated, "项目模型 gamma")
    assert note.id == "project-memory-other" and where == ["summary", "body"]


def test_read_text_formats(populated):
    out = commands.read_text(populated, ["search", "alpha", "--tier", "notes"])
    assert out == ("project-memory-wf  (body)  " + os.path.join("wf", "notes", "rollup-current.md")
                   + "\n    wf 项目模型")
    assert commands.read_text(populated, ["search", "不存在的词"]) == "(无匹配)"
    assert commands.read_text(populated, ["search", "alpha", "--paths", "--tier", "sealed"]) == \
        os.path.join("_sealed", "red-line.md")
    listed = commands.read_text(populated, ["list"])
    assert "project-memory-wf  [notes]" in listed and "red-line  [sealed]" in listed
    assert "old-sot" not in listed
    assert commands.read_text(populated, ["list", "--tier", "sealed", "--paths"]) == \
        os.path.join("_sealed", "red-line.md")
    shown = commands.read_text(populated, ["show", "--id", "project-memory-wf"])
    assert shown.startswith("# " + os.path.join("wf", "notes", "rollup-current.md") + "\n\n---\nid: project-memory-wf\n")
    assert "负责 Alpha 与 Beta 两条线。" in shown
    raw = commands.read_text(populated, ["show", "--id", "red-line", "--raw"])
    assert raw.startswith("---\nid: red-line\n")


def test_read_text_errors(populated):
    with pytest.raises(EngineError, match="id 不存在") as err:
        commands.read_text(populated, ["show", "--id", "old-sot"])
    assert err.value.rc == 2
    for sub in ("graph", "conflicts", "trace", "authority", "review-due"):
        with pytest.raises(EngineError, match="已退役"):
            commands.read_text(populated, [sub, "neighbors", "x"])
    for argv in (["add"], ["reindex"], []):
        with pytest.raises(EngineError, match="不是读取命令"):
            commands.read_text(populated, argv)
