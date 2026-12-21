"""底图重建的流水输入：游标、分批、提示中的排版，以及正文与长期约束的校验。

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
_INLINE_AUDIT = re.compile(r"[（(]\s*(?:ev_[0-9a-f]{19}|来源：旧底图|source:\s*previous model)\s*[）)]", re.IGNORECASE)
_ID_ANY = re.compile(r"ev_[0-9a-f]{19}")
_FENCE_BLOCK = re.compile(r"(?m)^([`~]{3,})[^\n]*\n[\s\S]*?^\1[ \t]*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$|^\s*\|\s*:?-{3,}:?\s*\|\s*$")
_EMPTY_VALUES = {"", "无", "无。", "暂无", "暂无。", "目前无", "目前无。", "none", "none.", "n/a", "-", "—"}
_EMPTY_PHRASE = re.compile(
    r"^(?:目前|当前)?(?:暂)?(?:没有|无)(?:已定方案|长期约束|相关约束|需要保留的|待决定|待操作).*$"
    r"|^there are no (?:settled )?(?:decisions|constraints|items).*$"
    r"|^no (?:settled )?(?:decisions|constraints) yet\.?$",
    re.IGNORECASE,
)
_LOOKUP_CHARS = 120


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


def valid_cursor(cursor):
    return bool(_ID.match(str(cursor or "")))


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


def _lookup_text(lookup, event_id):
    if not lookup or not event_id:
        return ""
    raw = lookup.get(event_id)
    if isinstance(raw, dict):
        raw = raw.get("text") or ""
    text = " ".join(str(raw or "").split())
    return text[:_LOOKUP_CHARS]


def build_lookup(all_rows, batch):
    """为本批中 replaces/target 指向的历史行提取原文，帮助模型无需内联编号也能定位旧结论。"""
    refs = set()
    for row in batch or ():
        if row.get("type") == "entry" and row.get("replaces"):
            refs.add(str(row["replaces"]))
        elif row.get("type") == "fix" and row.get("target"):
            refs.add(str(row["target"]))
    if not refs:
        return {}
    out = {}
    for row in all_rows or ():
        row_id = str(row.get("id") or "")
        if row_id in refs and row.get("text"):
            out[row_id] = str(row["text"])
    return out


def render(batch, en=False, lookup=None):
    """提示里的流水行：编号、时间、类别、事项短名、内容。"""
    lines = []
    for row in batch:
        kind = row.get("type")
        if kind == "task":
            word, topic, body = ("task change" if en else "任务变更"), "", _task_text(row, en)
        elif kind == "fix":
            word, topic = ("correction" if en else "修正"), ""
            target = str(row.get("target") or "")
            origin = _lookup_text(lookup, target)
            if origin:
                body = (("corrects %s (was: %s): %s" if en else "修正 %s（原记录：%s）：%s")
                        % (target, origin, row.get("text", "")))
            else:
                body = ("corrects %s: %s" if en else "修正 %s：%s") % (target, row.get("text", ""))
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
            if isinstance(row.get("closes"), list) and row["closes"]:
                targets = ", ".join(str(i) for i in row["closes"])
                body += (" (points at %s as settled)" if en else "（指认已办结：%s）") % targets
            if row.get("replaces"):
                rep = str(row["replaces"])
                origin = _lookup_text(lookup, rep)
                if origin:
                    body += ((" (replaces %s: %s)" if en else "（取代 %s：%s）") % (rep, origin))
                else:
                    body += (" (replaces %s)" if en else "（取代 %s）") % rep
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


def strip_marker(text):
    """去掉旧版末尾的来源标记，返回纯正文。"""
    return split_marker(text)[0]


def _strip_code_fences(text):
    return _FENCE_BLOCK.sub("", str(text or ""))


def find_audit_marker(body):
    """检查正文（代码块外）是否残留流水行编号或“来源：旧底图”尾缀；有则返回首处命中。"""
    match = _INLINE_AUDIT.search(_strip_code_fences(body))
    return match.group(0) if match else ""


def has_markdown_table(body):
    """检查正文（代码块外）是否包含 Markdown 管道表格。"""
    lines = _strip_code_fences(body).splitlines()
    for i in range(1, len(lines)):
        if "|" in lines[i - 1] and _TABLE_SEP.match(lines[i]):
            return True
    return False


def is_empty_placeholder(text):
    cleaned = str(text or "").strip()
    if cleaned.lower() in _EMPTY_VALUES:
        return True
    return bool(_EMPTY_PHRASE.match(cleaned))


def constraint_items(section):
    """提取一节中的有效约束条目（兼容按主题 ### 分组的列表与普通段落），忽略空占位句。"""
    out = []
    para = []

    def flush_para():
        if para:
            text = strip_marker(" ".join(para))
            if text and not is_empty_placeholder(text):
                out.append(text)
            para.clear()

    for line in str(section or "").splitlines():
        stripped = line.strip()
        if not stripped:
            flush_para()
            continue
        if re.match(r"^#{1,6}\s+", stripped):
            flush_para()
            continue
        if re.match(r"^[-*] ", stripped):
            flush_para()
            text = strip_marker(stripped[2:].strip())
            if text and not is_empty_placeholder(text):
                out.append(text)
        elif out and not para and line[:1] in (" ", "\t"):
            out[-1] = strip_marker(out[-1] + " " + stripped)
        else:
            para.append(stripped)
    flush_para()
    return [item for item in out if item and not is_empty_placeholder(item)]


def check_constraints(section, previous, batch, has_memos=False):
    """核对“已定方案与长期约束”一节。

    新格式允许按主题分组、合并表达并移除已被取代的旧规则，不再强制逐字保留或挂内联编号，
    同时守住三条底线：
    1. 正文不残留内联审计标记（ev_ 编号或“来源：旧底图”）；
    2. 上一版已有的长期约束不能在没有新决定取代的情况下被清空或大幅缩水；
    3. 只有未确认的旧候选且上一版没有约束时，不能把未确认候选写成长期约束。
    """
    marker = find_audit_marker(section)
    if marker:
        return False, "已定方案与长期约束中不应保留内联来源标记：%s" % marker
    new_items = constraint_items(section)
    previous = previous or {}
    old_raw = previous.get("items") or ()
    old_items = [strip_marker(text) for text in old_raw if not is_empty_placeholder(strip_marker(text))]
    free = released(batch)
    if old_items and not new_items:
        if not (free and len(free) >= len(old_items)):
            return False, "已定方案与长期约束不得在没有新决定取代的情况下被清空"
    if len(old_items) >= 4 and len(free) < len(old_items):
        old_chars = sum(len(text) for text in old_items)
        new_chars = sum(len(text) for text in new_items)
        min_items = max(2, len(old_items) // 4)
        if old_chars >= 120 and len(new_items) < min_items and new_chars < old_chars * 0.25:
            return False, (
                "已定方案与长期约束相对上一版缩水过多（原 %d 条/%d 字，现 %d 条/%d 字）；"
                "允许按主题分组和合并表达，但不得删去仍有效的约束"
                % (len(old_items), old_chars, len(new_items), new_chars)
            )
    if not old_items and new_items and batch and not has_memos:
        has_confirmed = any(
            (row.get("type") == "entry" and not (row.get("migrated") and not row.get("kind")))
            or row.get("type") == "fix"
            for row in batch
        )
        has_migrated = any(
            row.get("type") == "entry" and row.get("migrated") and not row.get("kind")
            for row in batch
        )
        if has_migrated and not has_confirmed:
            return False, "未确认的旧候选不得写入已定方案与长期约束"
    return True, ""


def cited(body, batch):
    """正文中出现的本批行编号。"""
    ids = {row["id"] for row in batch or ()}
    return sorted(set(_ID_ANY.findall(str(body or ""))) & ids)
