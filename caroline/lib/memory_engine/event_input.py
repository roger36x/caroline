"""底图重建的流水输入（规划 4.4）：游标、分批、提示中的排版，以及长期约束的保持校验。

本模块只做固定的数据处理，不读写文件，不调用模型。流水行由宿主经 ``Host.events`` 注入，
每行是 ``event_store`` 写出的一条记录。
"""
import re

BATCH = 200
# 行编号在取得写锁之前生成，两个进程的写入顺序可能与编号顺序相反。游标之前这段时间内
# 的行按“是否读过”判断，不只比较编号，避免晚到的行被跳过。
RACE_MS = 5000
TYPES = ("entry", "task", "fix")
TASK_FIELDS = ("title", "state", "done", "next", "blocker", "assignee", "acceptance")
# 流水中的结果词固定为中文；英文提示里换成英文词。
KIND_EN = {"完成": "done", "决定": "decided", "发现": "found", "发出": "sent", "收到": "received",
           "提出": "proposed", "受阻": "blocked"}
LEGACY_MARK = "来源：旧底图"
LEGACY_MARK_EN = "source: previous model"
_ID = re.compile(r"^ev_[0-9a-f]{19}$")
_MARKER = re.compile(r"\s*[（(]\s*(ev_[0-9a-f]{19}|来源：旧底图|source: previous model)\s*[）)]\s*$")
_ID_ANY = re.compile(r"ev_[0-9a-f]{19}")


def _ms(event_id):
    return int(event_id[3:14], 16)


def usable(rows, workflow):
    """本工作流的有效流水行，按行编号排序；编号重复时只留第一条。"""
    seen, out = set(), []
    for row in rows or ():
        if not isinstance(row, dict) or row.get("workflow") != workflow:
            continue
        event_id = str(row.get("id") or "")
        if row.get("type") not in TYPES or not _ID.match(event_id) or event_id in seen:
            continue
        seen.add(event_id)
        out.append(row)
    out.sort(key=lambda row: row["id"])
    return out


def pending(rows, cursor, recent=()):
    """游标之后尚未读入的行。``recent`` 是游标附近已读过的行编号。"""
    if not cursor or not _ID.match(str(cursor)):
        return list(rows)
    floor, done = _ms(cursor) - RACE_MS, set(recent or ())
    done.add(cursor)
    return [row for row in rows
            if row["id"] > cursor or (_ms(row["id"]) >= floor and row["id"] not in done)]


def recent_after(batch, cursor, recent=()):
    """游标前移后仍需记住的已读行编号：只留新游标附近的那一段。"""
    if not cursor:
        return []
    floor = _ms(cursor) - RACE_MS
    ids = set(recent or ()) | {row["id"] for row in batch}
    return sorted(i for i in ids if _ID.match(str(i)) and _ms(i) >= floor)


def _clock(row):
    text = str(row.get("ts") or "")
    return text[5:16].replace("T", " ") if len(text) >= 16 else "--"


def _task_text(row, en=False):
    old = row.get("before") if isinstance(row.get("before"), dict) else {}
    new = row.get("after") if isinstance(row.get("after"), dict) else {}
    parts = []
    for field in TASK_FIELDS:
        if field in new:
            parts.append("%s: %s -> %s" % (field, old[field], new[field]) if field in old
                         else "%s: %s" % (field, new[field]))
        elif field in old:
            parts.append("%s: %s" % (field, old[field]))
    head = ("task %s rev%s %s (%s)" if en else "任务 %s rev%s %s（%s）") % (
        row.get("task_id", ""), row.get("revision", "?"), row.get("intent", ""), row.get("actor", ""))
    return head + ((" " if en else "　") + "; ".join(parts) if parts else "")


def render(batch, en=False):
    """提示里的流水行：编号、时间、类别、事项短名、内容。"""
    lines = []
    for row in batch:
        kind = row.get("type")
        if kind == "task":
            word, topic, body = ("task change" if en else "任务变更"), "", _task_text(row, en)
        elif kind == "fix":
            word, topic = ("correction" if en else "修正"), ""
            body = ("corrects %s: %s" if en else "修正 %s：%s") % (row.get("target", ""), row.get("text", ""))
        else:
            topic, body = str(row.get("topic") or ""), str(row.get("text") or "")
            if row.get("migrated") and not row.get("kind"):
                word = ("unconfirmed old candidate" if en else "未确认的旧候选")
                if row.get("legacy_kind"):
                    word += " [%s]" % row["legacy_kind"]
            else:
                word = str(row.get("kind") or "")
                word = KIND_EN.get(word, word) if en else word
            if row.get("excluded"):
                body += " (excluded approach)" if en else "（已排除的做法）"
            if row.get("replaces"):
                body += (" (replaces %s)" if en else "（取代 %s）") % row["replaces"]
        lines.append("  - %s | %s | %s | %s | %s" % (row["id"], _clock(row), word, topic or "-", body))
    return lines


def render_tasks(tasks, en=False):
    """任务账本当前状态：未完成的逐条列出，已完成的只给数量。"""
    rows = [t for t in tasks or () if isinstance(t, dict)]
    open_rows = [t for t in rows if t.get("state") != "done"]
    lines = []
    for task in open_rows:
        parts = ["%s [%s] %s" % (task.get("t") or "-", task.get("state") or "todo", task.get("title") or "")]
        for key, zh, label in (("done", "已完成", "done"), ("next", "下一步", "next"), ("blocker", "受阻", "blocker")):
            if task.get(key):
                parts.append("%s: %s" % (label, task[key]) if en else "%s：%s" % (zh, task[key]))
        if task.get("steps"):
            parts.append(("steps %s" if en else "步骤 %s") % task["steps"])
        lines.append("  - " + ("; " if en else "；").join(parts))
    done = len(rows) - len(open_rows)
    lines.append(("  - %d completed tasks are not listed" if en else "  - 另有 %d 条已完成的任务未列出") % done)
    return lines


def split_marker(text):
    """把一条约束拆成 ``(正文, 来源标记)``；没有标记时标记为空串。"""
    match = _MARKER.search(text)
    if not match:
        return text.strip(), ""
    mark = match.group(1)
    return text[:match.start()].strip(), (LEGACY_MARK if mark == LEGACY_MARK_EN else mark)


def bullets(section):
    """一节中的列表项，续行并入上一项。返回不带列表符号的文字。"""
    out = []
    for line in str(section or "").splitlines():
        stripped = line.strip()
        if re.match(r"^[-*] ", stripped):
            out.append(stripped[2:].strip())
        elif stripped and out and line[:1] in (" ", "\t"):
            out[-1] += " " + stripped
    return out


def legacy_items(*sections):
    """旧四节结构中“已定方案”“长期约束”的每一段或每个列表项。"""
    out = []
    for section in sections:
        for block in re.split(r"\n\s*\n", str(section or "").strip()):
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            if not lines or lines[0].startswith("#"):
                continue
            if any(re.match(r"^[-*] ", line) for line in lines):
                out.extend(bullets(block))
            else:
                out.append(" ".join(lines))
    return [item for item in out if item]


def released(batch):
    """本批输入中被取代或被修正的行编号：只有这些约束允许改写。"""
    out = set()
    for row in batch or ():
        if row.get("type") == "entry" and row.get("kind") == "决定" and row.get("replaces"):
            out.add(row["replaces"])
        elif row.get("type") == "fix" and row.get("target"):
            out.add(row["target"])
    return out


def check_constraints(section, previous, batch):
    """核对最后一节。``previous`` 是 ``{"legacy": bool, "items": [...]}``，取自上一版底图。

    - 每条列表项必须带来源标记；行编号只能来自本批的非迁移条目或上一版已有的标记。
    - 上一版带标记的约束，本批没有取代或修正它的行时，必须原文保留。
    - 上一版是旧四节结构时，其中每条约束原文保留并标“来源：旧底图”。
    """
    items = [split_marker(text) for text in bullets(section)]
    missing = [text for text, mark in items if not mark]
    if missing:
        return False, "最后一节有 %d 条没有来源标记，例如：%s" % (len(missing), missing[0][:60])
    previous = previous or {}
    old = [split_marker(text) for text in previous.get("items") or ()]
    allowed = {row["id"] for row in batch or ()
               if row.get("type") == "entry" and not (row.get("migrated") and not row.get("kind"))}
    allowed |= {mark for _text, mark in old if mark and mark != LEGACY_MARK}
    unknown = [mark for _text, mark in items if mark != LEGACY_MARK and mark not in allowed]
    if unknown:
        return False, "最后一节引用了不可用的流水行编号：%s" % unknown[0]
    have = set(items)
    free = released(batch)
    for text, mark in old:
        if previous.get("legacy"):
            mark = LEGACY_MARK
        elif not mark or mark in free:
            continue
        if (text, mark) not in have:
            return False, "上一版的约束被改写或删除：%s" % text[:60]
    return True, ""


def cited(body, batch):
    """正文中出现的本批行编号。"""
    ids = {row["id"] for row in batch or ()}
    return sorted(set(_ID_ANY.findall(str(body or ""))) & ids)
