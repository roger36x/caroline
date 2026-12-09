"""frontmatter：读写往返、字段顺序、原子写入。"""
import os

import pytest

from memory_engine import frontmatter
from memory_engine.frontmatter import NoteError, dump_note, read_note, write_note


def test_roundtrip_and_field_order(tmp_path):
    path = str(tmp_path / "a" / "note.md")
    fm = {"summary": "摘要", "role": "rollup", "updated": "2026-12-09", "id": "note",
          "links": ["x"], "tier": "notes", "gaps": None, "created": "2026-12-01"}
    write_note(path, fm, "第一行\n\n第二行\n\n\n")
    text = open(path, encoding="utf-8").read()
    keys = [ln.split(":")[0] for ln in text.split("---\n")[1].splitlines() if ln and not ln.startswith(("-", " "))]
    assert keys == ["id", "tier", "created", "summary", "links", "role", "updated"]   # 固定顺序在前，其余按原顺序
    assert "gaps" not in text                                                           # 空值不写出
    assert text.endswith("---\n\n第一行\n\n第二行\n")
    got, body = read_note(path)
    assert got == {k: v for k, v in fm.items() if v is not None}
    assert body == "第一行\n\n第二行\n"
    assert dump_note(got, body) == text                                                  # 反复写入不产生差异


def test_unicode_and_multiline_summary(tmp_path):
    path = str(tmp_path / "n.md")
    long = "项目目的、当前状态、下一步与关键约束。" * 12
    write_note(path, {"id": "n", "summary": long}, "正文")
    assert "项目目的" in open(path, encoding="utf-8").read()   # 不转义成 \u
    assert read_note(path)[0]["summary"] == long


@pytest.mark.parametrize("text,needle", [
    ("没有 frontmatter\n", "缺 frontmatter"),
    ("---\nid: [unclosed\n---\n\n正文\n", "解析失败"),
    ("---\n- a\n- b\n---\n\n正文\n", "不是映射"),
])
def test_invalid_notes_raise_note_error(tmp_path, text, needle):
    path = tmp_path / "bad.md"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(NoteError, match=needle):
        read_note(str(path))


def test_missing_file_raises_os_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_note(str(tmp_path / "none.md"))


def test_atomic_write_keeps_old_file_on_failure(tmp_path, monkeypatch):
    path = str(tmp_path / "n.md")
    write_note(path, {"id": "n"}, "旧正文")

    def boom(_src, _dst):
        raise OSError("磁盘错误")

    monkeypatch.setattr(frontmatter.os, "replace", boom)
    with pytest.raises(OSError):
        write_note(path, {"id": "n"}, "新正文")
    monkeypatch.undo()
    assert read_note(path)[1].strip() == "旧正文"
    assert os.listdir(tmp_path) == ["n.md"]      # 临时文件已清理
