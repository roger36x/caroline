"""记忆笔记的读取：按编号查找、show、list、search。

替换 ``curator`` 的读取命令（规划 5.1）。直接扫描 ``.memory/<工作流>/notes`` 与
``.memory/_sealed``，不依赖 ``INDEX.md`` 或 ``ontology.yaml``。``journal``、``sot`` 等
其他目录不在读取范围内。

文本输出与原 ``curator search`` / ``list`` / ``show`` 的格式兼容，供 ``mem_read.py``
和解析这些输出的调用方继续使用。
"""
import os

from .frontmatter import NoteError, dump_note, read_note

TIERS = ("notes", "sealed")
_TIER_ALIAS = {"private": "sealed", "_sealed": "sealed", "s1": "notes"}
SEARCH_FIELDS = ("summary", "keywords", "body")


class Note:
    __slots__ = ("path", "rel", "tier", "ws", "fm", "body")

    def __init__(self, path, rel, tier, ws, fm, body):
        self.path, self.rel, self.tier, self.ws = path, rel, tier, ws
        self.fm, self.body = fm, body

    @property
    def id(self):
        return str(self.fm.get("id") or os.path.splitext(os.path.basename(self.path))[0])

    @property
    def summary(self):
        return str(self.fm.get("summary") or "")


def resolve_tier(tier):
    """别名归一。不认识的层原样返回，调用方得到空结果而不是全部结果。"""
    tier = str(tier or "").strip()
    return _TIER_ALIAS.get(tier, tier)


def _md_files(base):
    for d, dirs, files in os.walk(base):
        dirs[:] = sorted(n for n in dirs if not n.startswith("."))
        for n in sorted(files):
            if n.endswith(".md") and not n.startswith("."):
                yield os.path.join(d, n)


def _bases(root, tier):
    """(层, 工作流, 目录) 列表。tier 为空时取全部可读层。"""
    out = []
    if tier in ("", "notes"):
        try:
            names = sorted(os.listdir(root))
        except OSError:
            names = []
        for ws in names:
            if ws.startswith((".", "_")):
                continue
            d = os.path.join(root, ws, "notes")
            if os.path.isdir(d):
                out.append(("notes", ws, d))
    if tier in ("", "sealed"):
        d = os.path.join(root, "_sealed")
        if os.path.isdir(d):
            out.append(("sealed", "", d))
    return out


def iter_notes(root, tier=None):
    """逐条返回可读笔记。frontmatter 不合法的文件跳过，不中断整次扫描。"""
    root = str(root)
    for t, ws, base in _bases(root, resolve_tier(tier)):
        for path in _md_files(base):
            try:
                fm, body = read_note(path)
            except (NoteError, OSError, UnicodeDecodeError):
                continue
            yield Note(path, os.path.relpath(path, root), t, ws, fm, body)


def find_all_by_id(root, note_id, tier=None):
    return [n for n in iter_notes(root, tier) if n.id == note_id]


def find_by_id(root, note_id, tier=None):
    """按编号取一条；多处同名时取工作流笔记，其次 ``_sealed``（扫描顺序）。"""
    hits = find_all_by_id(root, note_id, tier)
    return hits[0] if hits else None


def _terms(query):
    try:
        from search_terms import split_terms
    except ImportError:  # 本包单独使用、宿主的 lib 不在路径上时退回整串匹配
        q = str(query or "").strip()
        return [q] if q else []
    return split_terms(query)


def search(root, query, fields=None, tier=None):
    """返回 [(Note, 命中字段列表)]。

    空格分开的几个词须同时出现在同一条笔记里（可以分布在不同字段）；双引号内保持整句。
    """
    terms = [t.casefold() for t in _terms(query)]
    fields = [f for f in (fields or SEARCH_FIELDS) if f in SEARCH_FIELDS]
    if not terms or not fields:
        return []
    hits = []
    for note in iter_notes(root, tier):
        texts = {}
        if "summary" in fields:
            texts["summary"] = note.summary.casefold()
        if "keywords" in fields:
            kws = note.fm.get("keywords") or []
            if isinstance(kws, str):
                kws = [kws]
            texts["keywords"] = " ".join(str(k) for k in kws).casefold()
        if "body" in fields:
            texts["body"] = note.body.casefold()
        if not all(any(t in text for text in texts.values()) for t in terms):
            continue
        hits.append((note, [name for name, text in texts.items() if any(t in text for t in terms)]))
    return hits


# —— 文本输出（与原 curator 命令兼容） ——

def format_search(hits, paths=False):
    if not hits:
        return "(无匹配)"
    if paths:
        return "\n".join(note.rel for note, _ in hits)
    return "\n".join(f"{note.id}  ({'/'.join(where)})  {note.rel}\n    {note.summary}"
                     for note, where in hits)


def format_list(notes, paths=False):
    notes = sorted(notes, key=lambda n: (n.tier, n.id))
    if not notes:
        return "(无匹配)"
    if paths:
        return "\n".join(n.rel for n in notes)
    return "\n".join(f"{n.id}  [{n.tier}]  {n.rel}\n    {n.summary}" for n in notes)


def format_show(note, raw=False):
    text = dump_note(note.fm, note.body)
    return text if raw else f"# {note.rel}\n\n{text}"
