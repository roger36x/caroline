"""记忆命令的库函数：读取（show / list / search）与 ``_sealed`` 的新增、更新、校验。

直接调用 ``frontmatter`` 与 ``store``，不经 curator（规划 5.1）。保留的纪律：编号格式、
正文非空、emoji 拦截、写前重复检查，以及 ``_sealed`` 条目固定写入
``.memory/_sealed/<编号>.md``。``pinned`` 与 ``fact`` 两档随 ``sot`` 退役，传入时返回提示，
不写文件。项目模型（``notes``）由系统重建，命令行不提供修改入口；界面编辑走
``replace_body``。

出错以 EngineError 抛出（带用户可读信息），不直接退出：进程语义归宿主的命令壳。
"""
import argparse
import os
import re
import sys
from datetime import date

from . import store
from .frontmatter import NoteError, read_note, write_note

TYPES = ("user", "feedback", "project", "reference")
# 命令行仍接受旧档名，以便给出退役提示而不是参数错误；实际只写 sealed。
TIERS = ("sealed", "pinned", "fact", "sot", "shared", "private")
TIER_ALIAS = {"private": "sealed"}
RETIRED_TIERS = ("pinned", "fact", "sot", "shared")
# 旧 --scope 入口：只剩指向 sealed 的几个名字，其余落到退役提示。
SCOPE_ALIAS = {"area": "sot", "local": "sot", "shared": "sealed", "private": "sealed", "journal": "sealed"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿←-⇿⬀-⯿]")

RETIRED_TIER_MSG = ("--tier {tier} 已退役：pinned 与 fact 两档随 sot 一起下线，未写入任何文件。"
                    "长期约束由系统根据对话中的决定写进项目模型的最后一节；"
                    "只有须留在本机的敏感信息和禁止事项用 --tier sealed 保存。")
RETIRED_READ_MSG = ("{sub} 已退役：图谱、冲突、来源追踪和到期复审随 curator 下线。"
                    "可用的读取命令是 show、search、list；"
                    "流水用 caroline-events query 查询。")
RETIRED_VERIFY_MSG = "verify 已退役：记忆条目不再有置信度档位，也没有人工核实入口。"
READ_COMMANDS = ("show", "search", "list")
RETIRED_READ_COMMANDS = ("graph", "conflicts", "trace", "authority", "review-due")


class EngineError(Exception):
    """用户可读的失败。rc：1 一般失败，2 用法或输入错误。"""

    def __init__(self, msg, rc=1):
        super().__init__(msg)
        self.rc = rc


class _Result:
    """沿用旧接口的返回形状（调用方读 stdout / returncode）。"""

    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def _emit(text, echo=True):
    if echo and text:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
    return _Result(text)


def check_emoji(body):
    if EMOJI_RE.search(body or ""):
        raise EngineError("正文不合规:\n  - 正文含 emoji / 装饰符号")


def resolve_tier(tier):
    """档名 → 实际写入的层。只有 sealed 可写；旧档名返回退役提示。"""
    name = TIER_ALIAS.get(tier, tier)
    if name == "sealed":
        return name
    if name in RETIRED_TIERS:
        raise EngineError(RETIRED_TIER_MSG.format(tier=tier), rc=2)
    raise EngineError(f"未知桶 {tier}", rc=2)


def sealed_path(root, note_id):
    return os.path.join(str(root), "_sealed", f"{note_id}.md")


def _csv(value):
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


def _search_ids(root, term, fields=("keywords", "summary")):
    term = str(term)
    # 查重按整条比对；检索默认把空格当作多词同现。
    if any(ch.isspace() for ch in term) and '"' not in term:
        term = f'"{term}"'
    return [note.id for note, _ in store.search(root, term, fields=fields)]


def dup_check(root, terms, self_id, force=False):
    """写前查重：按 terms 搜，命中已有条目（不是自身）时要求 --force。粗查，误报由 force 放行。"""
    if force:
        return
    hits = {}
    for t in terms:
        t = (t or "").strip()
        if len(t) < 2:
            continue
        for i in _search_ids(root, t):
            if i and i != self_id:
                hits.setdefault(i, set()).add(t)
    if hits:
        lines = [f"  {i}  (命中:{', '.join(sorted(ts))})" for i, ts in sorted(hits.items())]
        raise EngineError("疑似重复(写前查重):\n" + "\n".join(lines)
                          + "\n→ 命中已有条目就改用 update;确属新条目加 --force 重试。")


def add(root, ws, tier, note_id, summary, body, *, type_=None, source=None,
        gaps=None, links=None, force=False, dry_run=False, kind="judgment",
        confirmed_by_user=False, **_legacy):
    """新增一条 ``_sealed`` 条目。``ws`` 仅为兼容旧调用保留：sealed 是用户全局的，不按工作流分。"""
    resolve_tier(tier)
    if kind != "judgment":
        raise EngineError(RETIRED_TIER_MSG.format(tier="fact"), rc=2)
    if not ID_RE.match(note_id or ""):
        raise EngineError("id 非法(仅小写字母数字与连字符,字母 / 数字开头)", rc=2)
    if not (summary or "").strip():
        raise EngineError("summary 为空", rc=2)
    if not (body or "").strip():
        raise EngineError("正文为空", rc=2)
    check_emoji(body)
    if type_ and type_ not in TYPES:
        raise EngineError(f"type 只接受 {' / '.join(TYPES)},得到 {type_}", rc=2)
    path = sealed_path(root, note_id)
    if os.path.exists(path) or store.find_by_id(root, note_id):
        raise EngineError(f"id 已存在:{note_id}(改用 update)", rc=2)
    dup_check(root, [summary], note_id, force)
    fm = {"id": note_id, "tier": "sealed", "kind": "judgment", "summary": summary.strip()}
    if type_:
        fm["type"] = type_
    if gaps:
        fm["gaps"] = gaps
    if source:
        fm["source"] = source
    if links:
        fm["links"] = _csv(links)
    fm["created"] = date.today().isoformat()
    rel = os.path.relpath(path, str(root))
    if dry_run:
        return _emit(f"[dry-run] 将新增 {note_id} → {rel}")
    write_note(path, fm, body)
    return _emit(f"已新增 {note_id} → {rel}")


def update(root, note_id, *, summary=None, source=None, gaps=None, links=None,
           body=None, dry_run=False, confirmed_by_user=False):
    """更新一条 ``_sealed`` 条目的字段或正文。"""
    if body is not None:
        if not body.strip():
            raise EngineError("正文为空", rc=2)
        check_emoji(body)
    note = store.find_by_id(root, note_id, tier="sealed")
    if not note:
        if store.find_by_id(root, note_id, tier="notes"):
            raise EngineError(f"{note_id} 是项目模型,由系统根据流水重建,不经本命令修改。"
                              "需要改动时在界面的记忆区编辑。", rc=2)
        raise EngineError(f"id 不存在:{note_id}", rc=2)
    fm, changed = dict(note.fm), []
    for key, value in (("summary", summary), ("source", source), ("gaps", gaps)):
        if value:
            fm[key] = value
            changed.append(key)
    if links is not None:
        fm["links"] = _csv(links) or None
        changed.append("links")
    new_body = note.body
    if body is not None:
        new_body = body
        changed.append("body")
    if not changed:
        raise EngineError("无改动:指定 --summary / --source / --gaps / --links / --body 之一", rc=2)
    if dry_run:
        return _emit(f"[dry-run] 将更新 {note_id}:{', '.join(changed)}")
    fm["updated"] = date.today().isoformat()
    write_note(note.path, fm, new_body)
    return _emit(f"已更新 {note_id}:{', '.join(changed)}")


def replace_body(path, body):
    """整体替换一条笔记的正文并刷新 ``updated``，其余字段不动。供界面编辑使用。

    路径是否允许编辑由调用方判断（界面不允许编辑 ``_sealed``）。
    """
    try:
        fm, _old = read_note(path)
    except NoteError as e:
        raise EngineError(str(e))
    except (OSError, UnicodeDecodeError) as e:
        raise EngineError(f"读取失败:{e}")
    fm["updated"] = date.today().isoformat()
    write_note(path, fm, str(body or "").rstrip() + "\n")


def verify(root, note_id, by, dry_run=False):
    raise EngineError(RETIRED_VERIFY_MSG, rc=2)


def lint(root, echo=True):
    """校验 ``_sealed`` 条目：frontmatter 可解析、编号合法且与文件名一致、编号唯一、
    summary 与正文非空、正文不含 emoji。有问题时抛 EngineError。"""
    base = os.path.join(str(root), "_sealed")
    problems, seen, count = [], {}, 0
    if os.path.isdir(base):
        for d, dirs, files in os.walk(base):
            dirs[:] = sorted(n for n in dirs if not n.startswith("."))
            for n in sorted(files):
                if not n.endswith(".md") or n.startswith("."):
                    continue
                path = os.path.join(d, n)
                rel = os.path.relpath(path, str(root))
                count += 1
                try:
                    fm, body = read_note(path)
                except NoteError as e:
                    problems.append(f"{rel}: {str(e).split(': ', 1)[-1]}")
                    continue
                except (OSError, UnicodeDecodeError) as e:
                    problems.append(f"{rel}: 读取失败:{e}")
                    continue
                nid = str(fm.get("id") or "")
                if not ID_RE.match(nid):
                    problems.append(f"{rel}: id 缺失或非法")
                elif nid != n[:-3]:
                    problems.append(f"{rel}: id({nid})与文件名不一致")
                elif nid in seen:
                    problems.append(f"{rel}: id 与 {seen[nid]} 重复")
                else:
                    seen[nid] = rel
                if not str(fm.get("summary") or "").strip():
                    problems.append(f"{rel}: 缺 summary")
                if not body.strip():
                    problems.append(f"{rel}: 正文为空")
                elif EMOJI_RE.search(body):
                    problems.append(f"{rel}: 正文含 emoji / 装饰符号")
    if problems:
        raise EngineError(f"校验未通过({len(problems)} 处):\n  - " + "\n  - ".join(problems))
    return _emit(f"校验通过:_sealed 共 {count} 条", echo)


# —— 读取命令（mem_read.py 的实现） ——

def _read_parser():
    ap = argparse.ArgumentParser(prog="mem_read.py", description="读取记忆（只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("show", help="看单条：路径、frontmatter 与正文")
    sp.add_argument("--id", required=True)
    sp.add_argument("--raw", action="store_true", help="只输出笔记原文，不带路径行")
    sp.add_argument("--caller", help=argparse.SUPPRESS)   # 旧参数，访问计数已下线
    se = sub.add_parser("search", help="在 summary / keywords / 正文中按关键词查找")
    se.add_argument("query", nargs="+", help="多个词须同时出现；引号内保持整句")
    se.add_argument("--fields", help="逗号分隔，默认 summary,keywords,body")
    se.add_argument("--tier", help="notes 或 sealed；默认两者都查")
    se.add_argument("--paths", action="store_true", help="只输出文件路径")
    ls = sub.add_parser("list", help="列出条目")
    ls.add_argument("--tier", help="notes 或 sealed；默认两者都列")
    ls.add_argument("--paths", action="store_true", help="只输出文件路径")
    return ap


def read_text(root, argv):
    """执行一条读取命令，返回输出文本。用法或输入有误时抛 EngineError(rc=2)。"""
    argv = [str(a) for a in argv]
    if argv and argv[0] in RETIRED_READ_COMMANDS:
        raise EngineError(RETIRED_READ_MSG.format(sub=argv[0]), rc=2)
    if not argv or argv[0] not in READ_COMMANDS:
        got = argv[0] if argv else "(空)"
        raise EngineError(f"{got} 不是读取命令。可用:{' '.join(READ_COMMANDS)};"
                          "写入走 mem_add / mem_update。", rc=2)
    try:
        a = _read_parser().parse_args(argv)
    except SystemExit:
        raise EngineError(f"{argv[0]} 的参数有误,见上方用法说明", rc=2)
    if a.cmd == "show":
        note = store.find_by_id(root, a.id)
        if not note:
            raise EngineError(f"id 不存在:{a.id}", rc=2)
        return store.format_show(note, raw=a.raw)
    if a.cmd == "search":
        fields = _csv(a.fields) if a.fields else None
        return store.format_search(store.search(root, " ".join(a.query), fields, a.tier), a.paths)
    return store.format_list(store.iter_notes(root, a.tier), a.paths)
