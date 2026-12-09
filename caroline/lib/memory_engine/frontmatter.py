"""记忆笔记的 frontmatter 读写。

替换 ``curator.note``（规划 5.1）。字段按固定顺序写出，其余字段按原有顺序追加在后，
使同一条笔记反复写入时差异稳定；写入经临时文件原子替换，中途失败不留半截文件。
"""
import os
import re
import tempfile

import yaml

FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)

# 写出顺序。沿用 curator 时期的顺序，已有文件重写后不产生无关差异。
FIELD_ORDER = [
    "id",
    "type",
    "sub_kb",
    "tier",
    "kind",
    "user_confirmed",
    "confidence",
    "gaps",
    "source",
    "verified_by",
    "verified_at_hash",
    "last_verified",
    "created",
    "review_every",
    "next_review",
    "last_review",
    "summary",
    "doc_type",
    "status",
    "keywords",
    "links",
    "tracks",
    "distilled",
]


class NoteError(Exception):
    """笔记文件不可读或 frontmatter 不合法。信息可直接给用户看。"""


def parse_note(text, where="笔记"):
    """正文文本 → (frontmatter 字典, 正文)。"""
    m = FM_RE.match(text)
    if not m:
        raise NoteError(f"{where}: 缺 frontmatter(--- 包裹)")
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        raise NoteError(f"{where}: frontmatter 解析失败:{e}")
    if not isinstance(fm, dict):
        raise NoteError(f"{where}: frontmatter 不是映射")
    return fm, m.group(2)


def read_note(path):
    """文件读不到时抛 OSError（调用方据此区分“不存在”和“内容不合法”）。"""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return parse_note(text, str(path))


def _ordered(fm):
    out = {}
    for k in FIELD_ORDER:
        if k in fm and fm[k] is not None:
            out[k] = fm[k]
    for k, v in fm.items():
        if k not in out and v is not None:
            out[k] = v
    return out


def dump_note(fm, body):
    head = yaml.safe_dump(_ordered(fm), sort_keys=False, allow_unicode=True,
                          default_flow_style=False)
    return f"---\n{head}---\n\n{str(body).rstrip(chr(10))}\n"


def atomic_write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_note(path, fm, body):
    atomic_write(path, dump_note(fm, body))
