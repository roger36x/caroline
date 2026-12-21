"""多助理总表：读各助理底图的 frontmatter 汇总字段，每个助理一行。

固定的格式提取，不调用模型，不落盘。只读 ``<助理>/notes/rollup-current.md``，不读 _sealed。
是否追平、待办数量不采用底图里生成时写下的值：调用方经 ``live`` 提供读取时算出的视图
（``memory_engine.project_memory.read_view``）；没有提供或算不出时，如实标为“无法核实”。
frontmatter 只取本模块用到的单行标量字段，因此不依赖 YAML 解析库；兼容四节新格式与旧六节表格格式。
"""
import os
import re

MODEL_FILE = "rollup-current.md"
# 现行四节与旧六节/旧四节标题。标题与 memory_engine.project_memory 一致；
# 本模块不导入它，命令行查询因此不依赖记忆引擎。
HEADINGS = ("项目概况", "待你处理", "当前进展与风险", "已定方案与长期约束")
EN_HEADINGS = ("Project context", "Needs your input", "Progress and risks", "Decisions and constraints")
V1_HEADINGS = ("项目概况", "等你决定", "等你操作", "各事项的进展与下一步", "风险与问题", "已定方案与长期约束")
V1_EN_HEADINGS = ("Project context", "Awaiting your decision", "Awaiting your action",
                  "Progress and next steps", "Risks and issues", "Decisions and constraints")
OLD_HEADINGS = ("项目概况", "已定方案", "长期约束", "待确认问题")
OLD_EN_HEADINGS = ("Project context", "Decisions & rejections", "Constraints & principles", "Open questions")
_ALIASES = {
    **dict(zip(OLD_EN_HEADINGS, OLD_HEADINGS)),
    **dict(zip(V1_EN_HEADINGS, V1_HEADINGS)),
    **dict(zip(EN_HEADINGS, HEADINGS)),
}
# 底图 frontmatter 中由总表读取的字段。前六个由程序填写，后四个由模型填写并经宿主规范化。
FM_GENERATED = "generated"
FM_COVERED_EVENT = "covered_event"
FM_COVERED_TS = "covered_ts"
FM_COVERED_TASKS = "covered_tasks"
FM_CAUGHT_UP = "caught_up"
FM_BACKLOG = "backlog"
FM_STATUS = "status"
FM_PENDING_DECISIONS = "pending_decisions"
FM_PENDING_ACTIONS = "pending_actions"
FM_TOP_RISK = "top_risk"
STATUSES = ("正常", "需关注", "受阻")
STATUS_ALIASES = {"ok": "正常", "normal": "正常", "attention": "需关注", "needs attention": "需关注",
                  "blocked": "受阻"}
RISK_COLUMNS = ("内容", "content")
RISK_CHARS = 80
_FM = re.compile(r"^---[ \t]*\n(.*?)\n---[ \t]*\n?(.*)$", re.DOTALL)
_HEADING = re.compile(r"(?m)^## ([^#\n].*?)\s*$")
_SUBHEADING = re.compile(r"(?m)^### ([^#\n].*?)\s*$")
_SEPARATOR = re.compile(r"^\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?$|^\|?\s*:?-{3,}:?\s*\|?$")
_EMPTY_RISK = {"", "无", "无。", "暂无", "暂无。", "none", "none.", "-", "—"}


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


def _subsection(text, titles):
    wanted = {t.lower() for t in titles}
    matches = list(_SUBHEADING.finditer(str(text or "")))
    for i, match in enumerate(matches):
        if match.group(1).strip().lower() in wanted:
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            return text[match.end():end]
    return ""


def _bullets(text):
    out = []
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if re.match(r"^[-*] ", stripped):
            item = stripped[2:].strip()
            if item:
                out.append(item)
    return out


def _clean_risk(text):
    plain = re.sub(r"\*\*([^*]+)\*\*", r"\1", " ".join(str(text or "").split())).strip("` ")
    return "" if plain.lower() in _EMPTY_RISK else plain[:RISK_CHARS]


def _first_risk(text):
    header, rows = table_rows(text)
    if not rows:
        return ""
    index = next((i for i, name in enumerate(header) if name.lower() in RISK_COLUMNS), 2)
    cell = rows[0][index] if index < len(rows[0]) else ""
    return _clean_risk(cell)


def _int_field(fields, key, fallback):
    raw = str((fields or {}).get(key, "")).strip()
    return int(raw) if raw.isdigit() else fallback


def _live(row, view):
    """用读取时算出的时效和事项状态覆盖底图里生成时写下的值。"""
    fresh = (view or {}).get("freshness") or {}
    state = fresh.get("state") or "unknown"
    row.update(freshness=state, caught_up=state == "caught_up", processing=fresh.get("processing") or "idle",
               backlog=int(fresh.get("unread") or 0) if state != "unknown" else row.get("backlog", 0))
    counts = ((view or {}).get("claims") or {}).get("counts")
    if counts and counts.get("tracked"):
        row.update(decisions=counts["decisions"], actions=counts["actions"], doubt=counts["doubt"],
                   overflow=counts["overflow"], counted="live")
    return row


def row_of(mem_root, workflow, live=None):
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
    if fields is None or names not in (HEADINGS, V1_HEADINGS):
        legacy = fields is not None and names == OLD_HEADINGS
        return dict(out, structure="legacy" if legacy else "invalid",
                    updated=(fields or {}).get("updated", ""))
    sec = dict(parts)
    if names == HEADINGS:
        decisions = _int_field(fields, FM_PENDING_DECISIONS,
                               len(_bullets(_subsection(sec["待你处理"], ("待决定", "decisions")))))
        actions = _int_field(fields, FM_PENDING_ACTIONS,
                             len(_bullets(_subsection(sec["待你处理"], ("待操作", "actions")))))
        risk_bullets = _bullets(_subsection(
            sec["当前进展与风险"], ("风险与未解问题", "风险与问题", "risks and open issues", "risks and issues")))
        first_risk = _clean_risk(fields.get(FM_TOP_RISK, "")) or (_clean_risk(risk_bullets[0]) if risk_bullets else "")
    else:
        decisions = _int_field(fields, FM_PENDING_DECISIONS, len(table_rows(sec["等你决定"])[1]))
        actions = _int_field(fields, FM_PENDING_ACTIONS, len(table_rows(sec["等你操作"])[1]))
        first_risk = _clean_risk(fields.get(FM_TOP_RISK, "")) or _first_risk(sec["风险与问题"])
    backlog = fields.get(FM_BACKLOG, "")
    view = None
    if callable(live):
        try:
            view = live(workflow)
        except Exception:
            view = None
    return _live(dict(
        out, structure="current", status=normalize_status(fields.get(FM_STATUS)),
        generated=fields.get(FM_GENERATED, ""), covered_event=fields.get(FM_COVERED_EVENT, ""),
        covered_ts=fields.get(FM_COVERED_TS, ""), covered_tasks=fields.get(FM_COVERED_TASKS, ""),
        caught_up=fields.get(FM_CAUGHT_UP, "").lower() == "true",
        backlog=int(backlog) if backlog.isdigit() else 0,
        decisions=decisions, actions=actions, first_risk=first_risk, counted="model"), view)


def board(mem_root, live=None):
    """``live``：助理 id -> 读取时算出的视图；省略时时效一律标为无法核实。"""
    return [row_of(mem_root, name, live) for name in workflows(mem_root)]


def render(rows):
    if not rows:
        return "没有助理。"
    lines = ["助理 | 总体状态 | 等你决定 | 等你操作 | 首要风险 | 生成时间 | 覆盖到 | 是否追平"]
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
            caught = {"caught_up": "是", "pending": "否，新增 %d 行未整理" % row.get("backlog", 0)}.get(
                row.get("freshness"), "无法核实")
            if row.get("processing") == "failed":
                caught += "（上次整理失败）"
            if row.get("doubt"):
                caught += "；%d 项存疑" % row["doubt"]
            lines.append(" | ".join([
                row["workflow"], row.get("status") or "未填写", str(row["decisions"]),
                str(row["actions"]), row.get("first_risk") or "无", row.get("generated") or "未记录",
                covered, caught]))
    return "\n".join(lines)
