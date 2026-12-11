"""已删除助理：删除时把登记条目移入归档，设置页可以查看、恢复或彻底清除。

删除助理只注销登记，不动磁盘上的会话、工作目录和记忆；归档保留名称与删除时间，
让这些数据仍有归属和清理入口。彻底清除只删 Caroline 自己保存的数据：
- 该助理名下的会话（含子助理），走与单个会话删除相同的永久删除路径；
- ``domains/<id>`` 工作目录（其中的软链只解除，不跟随）；
- ``.memory/<id>`` 项目记忆，以及 ``.workbench/workspaces/<id>.md`` 与 ``<id>.role.md``。
不删除关联的外部目录、条目 ``dir`` 指向的外部仓库，也不改写流水与任务账本这类只追加的历史。

归档表出现之前删除的助理没有登记，只剩 ``domains/<id>`` 目录；列表把它们作为
“未命名”条目补出来，同样可以恢复或清除。
"""
import json
import os
import re
import shutil
import time

from deskcfg import REPO_ROOT
from workbench import WB_WS_DIR, _wb_domains_read, _wb_domains_write, _builtin_domain_ids

ARCHIVE = os.path.join(REPO_ROOT, ".workbench", "domains-archived.json")
_ID = re.compile(r"[a-z0-9_-]+")


def _domains_root():
    return os.path.join(REPO_ROOT, "domains")


def _memory_root():
    return os.path.join(REPO_ROOT, ".memory")


def read():
    try:
        with open(ARCHIVE, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and _ID.fullmatch(str(r.get("id") or ""))] \
        if isinstance(rows, list) else []


def _write(rows):
    os.makedirs(os.path.dirname(ARCHIVE), exist_ok=True)
    tmp = ARCHIVE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ARCHIVE)


def is_archived(did):
    return any(r.get("id") == did for r in read())


def archive(did):
    """把登记条目移入归档；不存在时返回 False。登记表先写，归档后写：
    中途失败时最多留下一个可由“未命名”补录找回的目录，不会出现两边都有的条目。"""
    doms = _wb_domains_read()
    entry = next((d for d in doms if d.get("id") == did), None)
    if entry is None:
        return False
    _wb_domains_write([d for d in doms if d.get("id") != did])
    rows = [r for r in read() if r.get("id") != did]
    rows.append({"id": did, "deleted_at": int(time.time()), "entry": entry})
    _write(rows)
    return True


def _orphan_ids(registered, archived):
    """有工作目录、但既不在登记表也不在归档里的助理 id（归档表出现之前删除的）。"""
    root = _domains_root()
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    skip = set(registered) | set(archived) | _builtin_domain_ids() | {"_desktop"}
    return [n for n in names if _ID.fullmatch(n) and n not in skip
            and os.path.isdir(os.path.join(root, n)) and not os.path.islink(os.path.join(root, n))]


def _owned_paths(did):
    """彻底清除时会删除的路径；只含 Caroline 自己的目录与文件。"""
    return [os.path.join(_domains_root(), did), os.path.join(_memory_root(), did),
            os.path.join(WB_WS_DIR, did + ".md"), os.path.join(WB_WS_DIR, did + ".role.md")]


def _size(path):
    """占用字节数；不跟随软链，避免把共享目录算进来。"""
    if os.path.islink(path):
        return 0
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for base, dirs, files in os.walk(path, followlinks=False):
        for name in files:
            p = os.path.join(base, name)
            try:
                if not os.path.islink(p):
                    total += os.path.getsize(p)
            except OSError:
                pass
    return total


def sessions_of(did, adapters):
    """[(adapter, sid)]：归属于该助理（含子助理）的会话。``adapters`` 返回可迭代的适配器。"""
    out, seen = [], set()
    for ad in adapters():
        for sid, rec in list((getattr(ad, "index", None) or {}).items()):
            if not isinstance(rec, dict) or sid in seen:
                continue
            owner = str(rec.get("domain") or "").split(":", 1)[0]
            if owner == did or rec.get("assistant_parent") == did:
                seen.add(sid)
                out.append((ad, sid))
    return out


def listing(adapters):
    registered = {d.get("id") for d in _wb_domains_read()}
    rows = [r for r in read() if r["id"] not in registered]
    out = []
    for r in rows:
        entry = r.get("entry") or {}
        out.append({"id": r["id"], "name": entry.get("name") or "", "kind": entry.get("kind") or "",
                    "avatar": entry.get("avatar") or "", "deleted_at": r.get("deleted_at") or 0,
                    "unregistered": False})
    for did in _orphan_ids(registered, [r["id"] for r in rows]):
        out.append({"id": did, "name": "", "kind": "assistant" if did.startswith("as-") else "",
                    "avatar": "", "deleted_at": 0, "unregistered": True})
    for row in out:
        row["sessions"] = len(sessions_of(row["id"], adapters))
        row["bytes"] = sum(_size(p) for p in _owned_paths(row["id"]) if os.path.lexists(p))
    out.sort(key=lambda r: r["deleted_at"], reverse=True)
    return out


def _known(did):
    """归档或未登记目录里存在、且当前没有登记的 id。"""
    registered = {d.get("id") for d in _wb_domains_read()}
    if did in registered:
        return False
    return is_archived(did) or did in _orphan_ids(registered, [r["id"] for r in read()])


def restore(did, fallback_name):
    """移回登记表。未登记目录没有原条目，按“未命名”补一条助理登记。"""
    if not _known(did):
        return False
    rows = read()
    hit = next((r for r in rows if r.get("id") == did), None)
    entry = dict((hit or {}).get("entry") or {})
    if not entry:
        entry = {"id": did, "name": fallback_name, "desc": "", "icon": "layers", "apps": []}
        if did.startswith("as-"):
            entry["kind"] = "assistant"
    entry["id"] = did
    _wb_domains_write(_wb_domains_read() + [entry])
    if hit:
        _write([r for r in rows if r.get("id") != did])
    return True


def _remove(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)   # rmtree 只解除目录内的软链，不进入链接目标


def purge(did, adapters, delete_session):
    """彻底清除。``delete_session(sid)`` 失败时返回 ``(payload, status)``，此时停下并保留归档，
    已删的会话不回滚；用户可在原处重试。成功返回 ``None``。"""
    if not _known(did):
        return {"error": "找不到这个已删除的助理"}, 404
    for _ad, sid in sessions_of(did, adapters):
        error = delete_session(sid)
        if error:
            return error
    domains_root = os.path.realpath(_domains_root())
    for path in _owned_paths(did):
        if not os.path.lexists(path):
            continue
        parent = os.path.realpath(os.path.dirname(path))
        if parent not in (domains_root, os.path.realpath(_memory_root()), os.path.realpath(WB_WS_DIR)):
            return {"error": f"路径不在 Caroline 数据目录内，已停止：{path}"}, 500
        try:
            _remove(path)
        except OSError as exc:
            return {"error": f"删除失败：{exc}"}, 500
    _write([r for r in read() if r.get("id") != did])
    return None
