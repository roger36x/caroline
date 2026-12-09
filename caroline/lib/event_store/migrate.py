"""存量认知候选迁入流水（规划 4.6）。一次性操作，可重复执行：同一条候选只写一行。

迁移不调用模型，也没有人逐条确认，所以迁移行一律不写 kind，只带原类别 legacy_kind。
原 receipts 是哈希，还原不出轮次，迁移行的 ref 只有会话号。
"""
import collections
import hashlib
import os
import shutil
import time

import event_store
import task_ledger


def _receipt(key):
    return "migrate-" + hashlib.sha256(str(key).encode("utf-8")).hexdigest()[:24]


def candidates(data_home):
    """返回 ``[(池内键, 候选)]``，按更新时间排序，使流水行的先后与候选一致。"""
    pool = task_ledger.read(data_home).get("memory_candidates") or {}
    rows = [(key, dict(row)) for key, row in pool.items()
            if isinstance(row, dict) and row.get("statement") and row.get("workflow")]
    rows.sort(key=lambda kv: (str(kv[1].get("updated") or ""), kv[0]))
    return rows


def record_of(key, row):
    session = row.get("session") if isinstance(row.get("session"), dict) else {}
    return {
        "type": "entry", "workflow": row["workflow"], "migrated": True,
        "legacy_kind": str(row.get("kind") or ""), "text": str(row.get("statement") or ""),
        "reason": str(row.get("reason") or ""), "ts": str(row.get("updated") or "") or None,
        "ref": str(session.get("id") or ""), "session": session,
        "receipts": list(row.get("receipts") or []), "receipt": _receipt(key)}


def backup(data_home, mem_root, journal_paths):
    """备份任务账本和各工作流的 journal.md，返回备份目录。"""
    stem = os.path.join(str(data_home), "backups", "event-log-migration-" + time.strftime("%Y%m%d-%H%M%S"))
    target, serial = stem, 1
    while os.path.exists(target):  # 同一秒内重复执行时不覆盖上一份备份。
        serial += 1
        target = "%s-%d" % (stem, serial)
    os.makedirs(target, mode=0o700)
    shutil.copy2(task_ledger.path_of(data_home), os.path.join(target, "task-ledger.json"))
    base = os.path.realpath(mem_root)
    for path in journal_paths:
        rel = os.path.relpath(os.path.realpath(path), base)
        if rel.startswith(".."):
            continue
        dest = os.path.join(target, "memory", rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(path, dest)
    return target


def journal_paths(mem_root):
    out = []
    try:
        names = sorted(os.listdir(mem_root))
    except OSError:
        return out
    for name in names:
        path = os.path.join(mem_root, name, "journal", "journal.md")
        if not name.startswith((".", "_sealed")) and os.path.isfile(path):
            out.append(path)
    return out


def migrated_rows(data_home):
    return [row for row in event_store.scan(data_home)
            if row.get("type") == "entry" and row.get("migrated") is True]


def _counts(rows, field):
    return dict(collections.Counter(str(row.get(field) or "") for row in rows))


def run(data_home, mem_root, apply=False):
    """预演或执行迁移，返回可核对的结果。apply=False 时不备份、不写入。"""
    rows = candidates(data_home)
    result = {"candidates": len(rows), "by_kind": _counts([row for _key, row in rows], "kind"),
              "applied": bool(apply), "backup": "", "written": 0, "failed": 0}
    if not apply:
        return result
    result["backup"] = backup(data_home, mem_root, journal_paths(mem_root))
    for key, row in rows:
        if event_store.append(data_home, record_of(key, row)) is None:
            result["failed"] += 1
        else:
            result["written"] += 1
    done = migrated_rows(data_home)
    result["migrated_rows"] = len(done)
    result["migrated_by_kind"] = _counts(done, "legacy_kind")
    result["with_kind"] = sum(1 for row in done if row.get("kind"))
    return result
