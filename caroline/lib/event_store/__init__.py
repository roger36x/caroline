"""流水：按月追加的事件记录，回答“走到了哪一步、任务怎么变过”。

每行一条 JSON，写入后不修改；记录分 entry（流水条目）、task（任务变更）、fix（修正）三类。
查询直接扫描按月文件，不建索引，不调用模型。

写入失败不得影响调用方：append() 不抛异常，只在后端日志（标准错误）留一条含幂等键的记录。
失败记录不写在 events 目录内，因为该目录本身可能就是故障点。
"""
import datetime as _dt
import json
import os
import re
import secrets
import sys
import time

import durable_json
import search_terms

VERSION = 1
TYPES = ("entry", "task", "fix")
KINDS = ("完成", "决定", "发现", "发出", "收到", "提出", "受阻")
# 英文界面的 recap 提示不含中文，模型按英文词输出，写入前换回七个结果词。
KIND_ALIASES = {"done": "完成", "decided": "决定", "found": "发现", "sent": "发出",
                "received": "收到", "proposed": "提出", "blocked": "受阻"}
TOPIC_CHARS = 40
TASK_FIELDS = ("title", "state", "done", "next", "blocker", "assignee", "acceptance")
_MONTH = re.compile(r"^events-(\d{4})-(\d{2})\.jsonl$")
_ID = re.compile(r"^ev_[0-9a-f]{19}$")


def normalize_kind(value):
    """返回七个结果词之一；认不出时返回空串。"""
    word = str(value or "").strip()
    return word if word in KINDS else KIND_ALIASES.get(word.lower(), "")


def normalize_topic(value):
    """事项短名：小写、空白与下划线改为短横线，过长截断。"""
    topic = re.sub(r"[\s_]+", "-", str(value or "").strip().lower()).strip("-")
    return topic[:TOPIC_CHARS].rstrip("-")


def root(data_home):
    return os.path.join(str(data_home), "events")


LEGACY_OFF = "legacy-writes.off"


def legacy_writes_enabled(data_home):
    """recap 是否仍向 journal.md 和认知候选池双写（规划第二阶段的退出条件）。

    三项退出条件在运行版本上验证通过后，用 ``caroline-events legacy-writes --off`` 放一个标记
    文件来停写；读取不到目录时按“仍双写”处理，不因为流水目录故障而丢掉旧链路。
    """
    return not os.path.exists(os.path.join(root(data_home), LEGACY_OFF))


def set_legacy_writes(data_home, enabled):
    path = os.path.join(root(data_home), LEGACY_OFF)
    if enabled:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return True
    os.makedirs(root(data_home), mode=0o700, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("stopped %s\n" % now())
    return False


def new_id():
    """按时间可排序：毫秒时间戳加随机后缀。"""
    return "ev_%011x%s" % (int(time.time() * 1000), secrets.token_hex(4))


def valid_id(value):
    return bool(_ID.match(str(value or "")))


def now():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def parse_ts(value):
    """ISO 时间转为带时区的 datetime；无法解析时返回 None。"""
    try:
        at = _dt.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else at.astimezone()


def _month_path(data_home, ts):
    at = parse_ts(ts) or _dt.datetime.now().astimezone()
    return os.path.join(root(data_home), "events-%04d-%02d.jsonl" % (at.year, at.month))


def _report_failure(record, error):
    print("[events] 流水写入失败：receipt=%s workflow=%s type=%s error=%s: %s" % (
        record.get("receipt", ""), record.get("workflow", ""), record.get("type", ""),
        error.__class__.__name__, str(error)[:200]), file=sys.stderr, flush=True)


def _read_lines(path):
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # 写到一半的残行不应让整个文件不可读。
                if isinstance(row, dict):
                    yield row
    except FileNotFoundError:
        return


def append(data_home, record):
    """追加一行。返回写入的记录；幂等键重复时返回已有记录；失败时返回 None，不抛异常。"""
    row = {"v": VERSION, "id": new_id()}
    row.update({k: v for k, v in dict(record or {}).items() if v not in (None, "", {}, [])})
    row.setdefault("ts", now())
    try:
        if row.get("type") not in TYPES:
            raise ValueError("type 非法")
        if not row.get("workflow"):
            raise ValueError("缺少 workflow")
        if row["type"] == "entry" and row.get("kind") not in KINDS and not row.get("migrated"):
            raise ValueError("kind 须为七个结果词之一")
        path = _month_path(data_home, row["ts"])
        line = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        with durable_json.locked(os.path.join(root(data_home), "events")):
            receipt = row.get("receipt")
            if receipt:
                for old in _read_lines(path):
                    if old.get("receipt") == receipt:
                        return old
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, (line + "\n").encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)
        return row
    except Exception as error:  # 流水不得拖垮任务修改和 recap。
        _report_failure(row, error)
        return None


def task_changes(before, after):
    """只保留有变化的字段。"""
    before, after = dict(before or {}), dict(after or {})
    old, new = {}, {}
    for field in TASK_FIELDS:
        a, b = before.get(field) or "", after.get(field) or ""
        if a != b:
            if a:
                old[field] = a
            new[field] = b
    return old, new


def append_task(data_home, workflow, task_id, intent, revision, actor, before=None, after=None,
                keep_before=False):
    """记一次任务变更。删除时传 keep_before=True，before 原样保留最后已知的标题和状态。"""
    if keep_before:
        old = {k: v for k, v in dict(before or {}).items() if k in TASK_FIELDS and v}
        new = {}
    else:
        old, new = task_changes(before, after)
    return append(data_home, {
        "type": "task", "workflow": workflow, "task_id": task_id, "intent": intent,
        "revision": int(revision), "actor": actor, "before": old, "after": new,
        "receipt": "task-%s-%s-rev%d" % (workflow, task_id, int(revision))})


def append_fix(data_home, workflow, target, text):
    text = " ".join(str(text or "").split())
    if not valid_id(target):
        raise ValueError("行编号格式不对")
    if not text:
        raise ValueError("修正内容为空")
    found = next((row for row in scan(data_home) if row.get("id") == target), None)
    if not found:
        raise ValueError("找不到被修正的行：%s" % target)
    import hashlib
    digest = hashlib.sha256((target + "\n" + text).encode("utf-8")).hexdigest()[:16]
    row = append(data_home, {"type": "fix", "workflow": workflow or found.get("workflow"),
                             "target": target, "text": text, "receipt": "fix-" + digest})
    if row is None:
        raise OSError("流水写入失败，详见后端日志")
    return row


def _files(data_home, since=None, until=None):
    try:
        names = sorted(os.listdir(root(data_home)))
    except OSError:
        return []
    out = []
    for name in names:
        match = _MONTH.match(name)
        if not match:
            continue
        month = (int(match.group(1)), int(match.group(2)))
        # 按本地月份粗筛，两端各放宽一个月，避免时区换算漏掉月初月末的行。
        if since and month < _shift(since, -1):
            continue
        if until and month > _shift(until, 1):
            continue
        out.append(os.path.join(root(data_home), name))
    return out


def _shift(at, months):
    index = at.year * 12 + at.month - 1 + months
    return index // 12, index % 12 + 1


def scan(data_home, since=None, until=None):
    """按文件顺序和行顺序返回记录；since 含，until 不含。"""
    for path in _files(data_home, since, until):
        for row in _read_lines(path):
            if since or until:
                at = parse_ts(row.get("ts"))
                if at is None or (since and at < since) or (until and at >= until):
                    continue
            yield row


def _text_of(row):
    parts = [row.get("text"), row.get("topic"), row.get("task_id"), row.get("intent")]
    for side in ("before", "after"):
        if isinstance(row.get(side), dict):
            parts.extend(str(v) for v in row[side].values())
    return " ".join(str(p) for p in parts if p)


def query(data_home, since=None, until=None, workflow="", topic="", kind="", legacy_kind="",
          task="", q=""):
    """按条件返回流水；被修正的行与修正行一并返回（修正行紧跟在原行之后）。"""
    terms = search_terms.split_terms(q) if q else []
    fixes = {}
    for row in scan(data_home):
        if row.get("type") == "fix" and row.get("target"):
            fixes.setdefault(row["target"], []).append(row)
    out = []
    for row in scan(data_home, since, until):
        if row.get("type") == "fix":
            continue
        if workflow and row.get("workflow") != workflow:
            continue
        if topic and row.get("topic") != topic:
            continue
        if kind and row.get("kind") != kind:
            continue
        if legacy_kind and row.get("legacy_kind") != legacy_kind:
            continue
        if task and row.get("task_id") != task:
            continue
        if terms and not search_terms.contains_all(_text_of(row), terms):
            continue
        out.append(row)
        out.extend(fixes.get(row.get("id"), ()))
    return out


def trace(data_home, task, workflow=""):
    """一个任务的全部变更，按版本号排序；同时报告版本号断档。"""
    rows = [row for row in scan(data_home)
            if row.get("type") == "task" and row.get("task_id") == task
            and (not workflow or row.get("workflow") == workflow)]
    rows.sort(key=lambda row: (row.get("workflow") or "", int(row.get("revision") or 0)))
    missing = []
    seen = {}
    for row in rows:
        seen.setdefault(row.get("workflow") or "", []).append(int(row.get("revision") or 0))
    for name, revisions in seen.items():
        have = set(revisions)
        # 流水启用前已有版本号的任务，从首条记录起算；之前的版本不算缺失。
        gaps = [n for n in range(min(revisions), max(revisions) + 1) if n not in have]
        if gaps:
            missing.append({"workflow": name, "revisions": gaps})
    return {"rows": rows, "missing": missing}


def _clock(row, with_date):
    at = parse_ts(row.get("ts"))
    if at is None:
        return "??:??"
    return at.astimezone().strftime("%m-%d %H:%M" if with_date else "%H:%M")


def _task_line(row):
    old = row.get("before") if isinstance(row.get("before"), dict) else {}
    new = row.get("after") if isinstance(row.get("after"), dict) else {}
    parts = []
    for field in TASK_FIELDS:
        if field in new:
            parts.append("%s：%s → %s" % (field, old.get(field) or "（空）", new[field] or "（空）")
                         if field in old else "%s：%s" % (field, new[field] or "（空）"))
        elif field in old:
            parts.append("%s：%s" % (field, old[field]))
    return "任务 %s rev%s %s（%s）%s" % (
        row.get("task_id", ""), row.get("revision", "?"), row.get("intent", ""),
        row.get("actor", ""), "　" + "；".join(parts) if parts else "")


def render(rows, with_date=False, verbose=False):
    """默认按“时间、结果词、内容”排版；事项短名和引用只在 verbose 时显示。"""
    lines = []
    for row in rows:
        kind = row.get("type")
        if kind == "task":
            body, word = _task_line(row), "任务"
        elif kind == "fix":
            body, word = "修正 %s：%s" % (row.get("target", ""), row.get("text", "")), "修正"
        else:
            word = row.get("kind") or ("旧·" + str(row.get("legacy_kind") or "候选"))
            body = str(row.get("text") or "")
            if row.get("excluded"):
                body += "（已排除）"
            if row.get("replaces"):
                body += "（取代 %s）" % row["replaces"]
        line = "%s %s %s" % (_clock(row, with_date), word, body)
        if verbose:
            extra = [row.get("id", "")] + [str(row[k]) for k in ("workflow", "topic", "ref") if row.get(k)]
            line += "　[" + " · ".join(extra) + "]"
        lines.append(line)
    return "\n".join(lines)
