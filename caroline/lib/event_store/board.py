"""多助理总表（规划 4.7）：读各工作流底图的 frontmatter 和表格行数，每个工作流一行。

固定的格式提取，不调用模型，不落盘。只读 ``<工作流>/notes/rollup-current.md``，不读 _sealed。
frontmatter 只取本模块用到的单行标量字段，因此不依赖 YAML 解析库。
"""
import os
import re

MODEL_FILE = "rollup-current.md"
# 现行六节：规划 4.4 的五节之前保留“项目概况”。标题与 memory_engine.project_memory 一致；
# 本模块不导入它，命令行查询因此不依赖记忆引擎。
HEADINGS = ("项目概况", "等你决定", "等你操作", "各事项的进展与下一步", "风险与问题", "已定方案与长期约束")
EN_HEADINGS = ("Project context", "Awaiting your decision", "Awaiting your action",
               "Progress and next steps", "Risks and issues", "Decisions and constraints")
OLD_HEADINGS = ("项目概况", "已定方案", "长期约束", "待确认问题")
OLD_EN_HEADINGS = ("Project context", "Decisions & rejections", "Constraints & principles", "Open questions")
_ALIASES = {**dict(zip(OLD_EN_HEADINGS, OLD_HEADINGS)), **dict(zip(EN_HEADINGS, HEADINGS))}
# 底图 frontmatter 中由总表读取的字段（规划 4.4）。前六个由程序填写，status 由模型填写。
FM_GENERATED = "generated"
FM_COVERED_EVENT = "covered_event"
FM_COVERED_TS = "covered_ts"
FM_COVERED_TASKS = "covered_tasks"
FM_CAUGHT_UP = "caught_up"
FM_BACKLOG = "backlog"
FM_STATUS = "status"
STATUSES = ("正常", "需关注", "受阻")
STATUS_ALIASES = {"ok": "正常", "normal": "正常", "attention": "需关注", "needs attention": "需关注",
                  "blocked": "受阻"}
RISK_COLUMNS = ("内容", "content")
RISK_CHARS = 80
_FM = re.compile(r"^---[ \t]*\n(.*?)\n---[ \t]*\n?(.*)$", re.DOTALL)
_HEADING = re.compile(r"(?m)^## ([^#\n].*?)\s*$")
_SEPARATOR = re.compile(r"^\|?\s*:?-{3,}")


def normalize_status(value):
    word = str(value or "").strip()
    return word if word in STATUSES else STATUS_ALIASES.get(word.lower(), "")


def workflows(mem_root):
    try:
        names = sorted(os.listdir(mem_root))
    except OSError:
        return []
    return [name for name in names
            if not name.startswith(".") and name not in ("_sealed", "graph")
            and os.path.isdir(os.path.join(mem_root, name))]


def _scalar(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1]
    return text


def read_frontmatter(text):
    """返回 ``(单行标量字段, 正文)``；没有 frontmatter 时返回 ``(None, 原文)``。"""
    match = _FM.match(text)
    if not match:
        return None, text
    fields = {}
    for line in match.group(1).splitlines():
        pair = re.match(r"^([A-Za-z_][\w-]*):[ \t]*(.*)$", line)
        if pair and pair.group(2).strip():
            fields[pair.group(1)] = _scalar(pair.group(2))
    return fields, match.group(2)


def sections(body):
    """按二级标题切分正文，返回 ``[(标题, 内容)]``。"""
    matches = list(_HEADING.finditer(body))
    return [(_ALIASES.get(m.group(1), m.group(1)),
             body[m.end():matches[i + 1].start() if i + 1 < len(matches) else len(body)])
            for i, m in enumerate(matches)]


def table_rows(text):
    """返回 ``(表头, 数据行)``；每行是单元格列表。没有表格时返回 ``([], [])``。"""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip().startswith("|")]
    if len(lines) < 2 or not _SEPARATOR.match(lines[1]):
        return [], []
    split = lambda line: [cell.strip() for cell in line.strip("|").split("|")]
    return split(lines[0]), [split(line) for line in lines[2:] if not _SEPARATOR.match(line)]


def _first_risk(text):
    header, rows = table_rows(text)
    if not rows:
        return ""
    index = next((i for i, name in enumerate(header) if name.lower() in RISK_COLUMNS), 2)
    cell = rows[0][index] if index < len(rows[0]) else ""
    return cell[:RISK_CHARS]


def row_of(mem_root, workflow):
    path = os.path.join(mem_root, workflow, "notes", MODEL_FILE)
    out = {"workflow": workflow, "structure": "none"}
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return out
    except OSError as error:
        return dict(out, structure="unreadable", error=str(error)[:120])
    fields, body = read_frontmatter(text)
    parts = sections(body)
    names = tuple(name for name, _text in parts)
    if fields is None or names != HEADINGS:
        legacy = fields is not None and names == OLD_HEADINGS
        return dict(out, structure="legacy" if legacy else "invalid",
                    updated=(fields or {}).get("updated", ""))
    text = dict(parts)
    backlog = fields.get(FM_BACKLOG, "")
    return dict(
        out, structure="current", status=normalize_status(fields.get(FM_STATUS)),
        generated=fields.get(FM_GENERATED, ""), covered_event=fields.get(FM_COVERED_EVENT, ""),
        covered_ts=fields.get(FM_COVERED_TS, ""), covered_tasks=fields.get(FM_COVERED_TASKS, ""),
        caught_up=fields.get(FM_CAUGHT_UP, "").lower() == "true",
        backlog=int(backlog) if backlog.isdigit() else 0,
        decisions=len(table_rows(text["等你决定"])[1]), actions=len(table_rows(text["等你操作"])[1]),
        first_risk=_first_risk(text["风险与问题"]))


def board(mem_root):
    return [row_of(mem_root, name) for name in workflows(mem_root)]


def render(rows):
    if not rows:
        return "没有工作流。"
    lines = ["工作流 | 总体状态 | 等你决定 | 等你操作 | 首要风险 | 生成时间 | 覆盖到 | 是否追平"]
    for row in rows:
        kind = row.get("structure")
        if kind == "none":
            lines.append("%s | 无底图" % row["workflow"])
        elif kind == "legacy":
            lines.append("%s | 旧结构 | 更新时间 %s" % (row["workflow"], row.get("updated") or "未记录"))
        elif kind != "current":
            lines.append("%s | 底图无法读取或结构不符" % row["workflow"])
        else:
            covered = "%s，任务 %s 条" % (row.get("covered_ts") or "未记录", row.get("covered_tasks") or "?")
            caught = "是" if row.get("caught_up") else "否，剩 %d 行" % row.get("backlog", 0)
            lines.append(" | ".join([
                row["workflow"], row.get("status") or "未填写", str(row["decisions"]),
                str(row["actions"]), row.get("first_risk") or "无", row.get("generated") or "未记录",
                covered, caught]))
    return "\n".join(lines)
