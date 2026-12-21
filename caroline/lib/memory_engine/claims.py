"""项目记忆的事项登记：给正文中的待办、长期约束和进展分配稳定编号，并判断它们现在的状态。

正文仍由模型撰写。本模块只做固定的数据处理，不调用模型：

- 事项的增删改写进一份只追加的变更清单（``<状态目录>/project-memory/claims/<助理>.jsonl``）。
- 事项的状态不落盘。每次读取时由变更清单、流水和任务账本折叠得出，所以证据被修正或
  取代后，状态自动跟着变；变更清单丢失时可以从正文重新登记。
- 锚点（``<!--m:编号-->``）只出现在给模型的输入和模型的输出里，发布时剥掉；成品正文
  里没有锚点，事项按条目文字定位。

核销分三级：A 是程序记录（任务账本、用户在界面上的确认），B 是指向具体事项的记录
（回合结束时的指认、合并整理时引用的任务或决定），C 是没有指向的推断。只有 A、B 能
核销，C 只标存疑。被模型移出正文却没有 A、B 依据的事项不会消失，改列为“未在正文展示”。
"""
import datetime as _dt
import json
import os
import re
import secrets

from . import event_input, layout

RECENT_DAYS = 7           # “最近核销”在页面上保留的天数；只影响展示，不影响状态
STALE_DAYS = 7            # 进展事项这么久没有被新记录触及就提示
OPEN_LIST_MAX = 40        # 回合记录时给模型看的未结事项上限
OPEN_ASKS_MAX = 12        # 其中尚未写进正文的“提出”“受阻”条目上限
OPEN_TEXT_CHARS = 60
OVERFLOW_SHOWN = 10       # 注入上下文时逐条列出的“未在正文展示”事项数
TODO, CONSTRAINT, PROGRESS = "todo", "constraint", "progress"
# 能核销待办的结果词；“提出”“受阻”“发出”说明事情还没有结果。
CLOSERS = ("完成", "决定", "收到", "发现")
ASKS = ("提出", "受阻")
_SECTIONS = {"待你处理": TODO, "needs your input": TODO,
             "已定方案与长期约束": CONSTRAINT, "decisions and constraints": CONSTRAINT,
             "当前进展与风险": PROGRESS, "progress and risks": PROGRESS}
_SUBS = {"待决定": "decision", "decisions": "decision", "待操作": "action", "actions": "action"}
_RISK_HEADS = {"风险与未解问题", "风险与问题", "risks and open issues", "risks and issues"}
_ANCHOR = re.compile(r"[ \t]*<!--\s*m:([^>]*?)-->")
_CLAIM_ID = re.compile(r"^m_[0-9a-z]{4,8}$")
_EV_ID = re.compile(r"^ev_[0-9a-f]{19}$")
_REF = re.compile(r"#(\d+)$")
_BOLD = re.compile(r"^\*\*(.+?)\*\*")


def valid_id(value):
    return bool(_CLAIM_ID.match(str(value or "")))


def enabled():
    """事项标注与自动核销的开关；关闭后各读取方只保留时效信息。"""
    value = os.environ.get("MEMORY_ENGINE_CLAIMS", os.environ.get("CAROLINE_CLAIMS", ""))
    return value.lower() not in ("off", "0", "false")


def _now():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _time(value):
    """ISO 时间转成可比较的秒数；认不出时按 0 处理。"""
    try:
        at = _dt.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return 0.0
    return (at if at.tzinfo else at.astimezone()).timestamp()


def clean(text):
    return " ".join(_ANCHOR.sub("", str(text or "")).split())


def strip_anchors(body):
    return _ANCHOR.sub("", str(body or ""))


def title(text):
    text = clean(text)
    match = _BOLD.match(text)
    if match:
        return match.group(1).strip(" ：:")
    return text if len(text) <= 30 else text[:30] + "…"


def _tokens(line):
    out = []
    for match in _ANCHOR.finditer(line):
        out += [token.strip(",;，；") for token in match.group(1).split()]
    return [token for token in out if token]


def parse(body):
    """正文中可登记的事项，按出现顺序。

    待办和长期约束取两节里的顶层列表项（续行并入），进展取“当前进展与风险”下的三级标题。
    每项是 ``{kind, sub, start, end, text, tokens}``，行号从 0 起。
    """
    out, section, sub, fence, current = [], "", "", False, None
    for index, line in enumerate(str(body or "").split("\n")):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fence, current = not fence, None
            continue
        if fence:
            continue
        head = re.match(r"^(#{2,3}) ([^#\n].*?)\s*$", line)
        if head:
            current = None
            name = clean(head.group(2))
            if head.group(1) == "##":
                section, sub = _SECTIONS.get(name.lower(), ""), ""
            elif section == TODO:
                sub = _SUBS.get(name.lower(), "")
            elif section == PROGRESS and name.lower() not in _RISK_HEADS:
                out.append({"kind": PROGRESS, "sub": "", "start": index, "end": index,
                            "text": name, "tokens": _tokens(line)})
            continue
        if section in (TODO, CONSTRAINT) and re.match(r"^[-*] ", line):
            current = {"kind": section, "sub": sub if section == TODO else "", "start": index,
                       "end": index, "text": clean(line[2:]), "tokens": _tokens(line)}
            if current["text"] and not event_input.is_empty_placeholder(current["text"]):
                out.append(current)
            else:
                current = None
            continue
        if current is not None and stripped and line[:1] in (" ", "\t"):
            current["end"] = index
            current["text"] = clean(current["text"] + " " + stripped)
            current["tokens"] += _tokens(line)
        elif stripped:
            current = None
    for item in out:
        item["tasks_named"] = [t for t in item["tokens"] if t.startswith("task:") and len(t) > 5]
    return out


# ---- 变更清单 ----

def _path(mem_root, ws):
    safe = re.sub(r"[^\w-]+", "-", ws).strip("-") or "workspace"
    return os.path.join(layout.state_dir(mem_root, "project-memory"), "claims", safe + ".jsonl")


def read_ops(mem_root, ws):
    """变更清单的全部记录；文件不存在时为空。读取失败向上抛，由调用方按“无法核实”处理。"""
    out = []
    try:
        with open(_path(mem_root, ws), encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # 写到一半的残行不让整份清单不可读
                if isinstance(row, dict) and row.get("op"):
                    out.append(row)
    except FileNotFoundError:
        pass
    return out


def append_ops(mem_root, ws, ops):
    path = _path(mem_root, ws)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    data = "".join(json.dumps(op, ensure_ascii=False, separators=(",", ":")) + "\n" for op in ops)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, data.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def _chain(ops, ver):
    """与正文版本号相连的那几次发布。正文替换前中断留下的发布记录不在链上，读取时忽略。"""
    by_ver = {}
    for op in ops:
        if op.get("op") == "publish" and isinstance(op.get("ver"), int):
            by_ver[op["ver"]] = op
    keep, at = set(), ver
    while isinstance(at, int) and at in by_ver and at not in keep:
        keep.add(at)
        at = by_ver[at].get("base")
    return keep


def next_ver(ops):
    return max([op["ver"] for op in ops if op.get("op") == "publish" and isinstance(op.get("ver"), int)]
               or [0]) + 1


def fold(ops, ver=None):
    """变更清单折叠成 ``{编号: 事项}``。``ver`` 是正文 frontmatter 里的 ``claims_ver``。"""
    chain = _chain(ops, ver)
    claims = {}

    def add(row, at):
        claim_id = str(row.get("id") or "")
        if not valid_id(claim_id) or claim_id in claims or row.get("kind") not in (TODO, CONSTRAINT, PROGRESS):
            return
        claims[claim_id] = {
            "id": claim_id, "kind": row["kind"], "sub": str(row.get("sub") or ""),
            "text": clean(row.get("text")), "sources": [str(i) for i in row.get("sources") or ()],
            "tasks": [str(i) for i in row.get("tasks") or ()], "added_at": at, "touched_at": at,
            "placed": False, "merged_into": "", "dropped": False, "closes": [], "doubt": None,
            "reopened_at": ""}

    for op in ops:
        kind, at = op.get("op"), str(op.get("at") or "")
        if kind == "user":
            claim = claims.get(str(op.get("id") or ""))
            if claim is None:
                continue
            if op.get("action") == "reopen":
                claim["reopened_at"], claim["doubt"] = at, None
            elif op.get("action") == "close":
                claim["closes"].append({"level": "A", "by": "user", "at": at})
                claim["doubt"] = None
            continue
        if kind == "publish" and op.get("ver") not in chain:
            continue
        if kind not in ("publish", "seed"):
            continue
        for row in op.get("add") or ():
            if isinstance(row, dict):
                add(row, at)
        for row in op.get("text") or ():
            claim = claims.get(str((row or {}).get("id") or ""))
            if claim is not None:
                claim.update(text=clean(row.get("text")), sub=str(row.get("sub") or claim["sub"]),
                             touched_at=at)
        for row in op.get("merge") or ():
            claim, into = claims.get(str((row or {}).get("id") or "")), claims.get(str((row or {}).get("into") or ""))
            if claim is not None and into is not None and claim is not into:
                claim["merged_into"] = into["id"]
                into["sources"] = sorted(set(into["sources"]) | set(claim["sources"]))
                into["tasks"] = sorted(set(into["tasks"]) | set(claim["tasks"]))
        for claim_id, evs in (op.get("touch") or {}).items():
            claim = claims.get(claim_id)
            if claim is not None:
                claim["touched_at"] = at
                claim["sources"] = sorted(set(claim["sources"]) | {str(i) for i in evs or ()})
        for claim_id, tasks in (op.get("link") or {}).items():
            claim = claims.get(claim_id)
            if claim is not None:
                claim["tasks"] = sorted(set(claim["tasks"]) | {str(i) for i in tasks or ()})
        for row in op.get("close") or ():
            claim = claims.get(str((row or {}).get("id") or ""))
            if claim is not None:
                claim["closes"].append({"level": "B", "by": "merge", "at": at, "ev": str(row.get("ev") or "")})
        for claim_id in op.get("drop") or ():
            if claim_id in claims:
                claims[claim_id]["dropped"] = True
        placed = set(op.get("placed") or ())
        for claim in claims.values():
            claim["placed"] = claim["id"] in placed
            if claim["placed"] and claim["doubt"] and claim["doubt"].get("by") == "merge":
                claim["doubt"] = None  # 模型把它放回了正文
        for row in op.get("doubt") or ():
            claim = claims.get(str((row or {}).get("id") or ""))
            if claim is not None:
                claim["doubt"] = {"by": "merge", "at": str(row.get("at") or at), "ev": str(row.get("ev") or ""),
                                  "why": str(row.get("why") or "")}
    return claims


# ---- 状态判断 ----

def _round(row):
    match = _REF.search(str((row or {}).get("ref") or ""))
    return int(match.group(1)) if match else 0


def _index(rows, ws):
    """流水里与核销有关的索引：行、被修正或取代的行、指向各编号的记录、任务完成时间。"""
    by_id, void, closers, done_at = {}, set(), {}, {}
    for row in rows or ():
        if not isinstance(row, dict) or row.get("workflow") != ws:
            continue
        kind = row.get("type")
        if kind == "fix" and row.get("target"):
            void.add(str(row["target"]))
        elif kind == "task" and row.get("task_id"):
            state = (row.get("after") or {}).get("state") if isinstance(row.get("after"), dict) else None
            if state == "done":
                done_at[str(row["task_id"])] = str(row.get("ts") or "")
            by_id[str(row.get("id") or "")] = row
        elif kind == "entry":
            by_id[str(row.get("id") or "")] = row
            if row.get("replaces"):
                void.add(str(row["replaces"]))
            if row.get("kind") in CLOSERS and isinstance(row.get("closes"), list):
                for target in row["closes"]:
                    closers.setdefault(str(target), []).append(row)
    return {"rows": by_id, "void": void, "closers": closers, "done_at": done_at}


def evaluate(claims, rows, ws, tasks=None, now=None):
    """给每个事项算出 ``state``（open、doubt、closed、gone）、``basis`` 和 ``closed_at``。

    ``tasks`` 为 None 表示任务账本读不到：这时不按任务核销，也不因此重开。
    """
    index = _index(rows, ws)
    task_state = None if tasks is None else {str(t.get("t") or ""): str(t.get("state") or "")
                                             for t in tasks if isinstance(t, dict)}
    now = now if now is not None else _dt.datetime.now().timestamp()
    for claim in claims.values():
        claim["stale"] = False
        if claim["merged_into"] or claim["dropped"]:
            claim.update(state="gone", basis=None, closed_at="")
            continue
        if claim["kind"] == PROGRESS:
            claim.update(state="open" if claim["placed"] else "gone", basis=None, closed_at="")
            claim["stale"] = bool(claim["placed"] and now - _time(claim["touched_at"]) > STALE_DAYS * 86400)
            continue
        found = [dict(item) for item in claim["closes"]]
        for item in found:
            row = index["rows"].get(item.get("ev") or "")
            if item.get("ev") and row is not None:
                item["round"] = _round(row)
                item["disputed"] = item["ev"] in index["void"]
                if row.get("type") == "task":
                    item["task"] = str(row.get("task_id") or "")
        if task_state is not None and claim["kind"] == TODO:
            for task in claim["tasks"]:
                if task_state.get(task) == "done":
                    found.append({"level": "A", "by": "task", "task": task,
                                  "at": index["done_at"].get(task, "")})
        asks = [i for i in claim["sources"] if (index["rows"].get(i) or {}).get("kind") in ASKS]
        for target in [claim["id"]] + claim["sources"]:
            for row in index["closers"].get(target, ()):
                if claim["kind"] == CONSTRAINT and row.get("kind") != "决定":
                    continue
                # 指向来源条目的记录，只有当该条目是事项唯一的提问来源时才等同于指向事项本身。
                direct = target == claim["id"] or asks == [target]
                found.append({"level": "B" if direct else "C", "by": "round", "ev": str(row.get("id") or ""),
                              "at": str(row.get("ts") or ""), "round": _round(row),
                              "disputed": str(row.get("id") or "") in index["void"]})
        floor = _time(claim["reopened_at"]) if claim["reopened_at"] else -1.0
        found = [item for item in found if _time(item.get("at")) > floor]
        valid = [item for item in found if item["level"] in ("A", "B") and not item.get("disputed")]
        if valid:
            best = sorted(valid, key=lambda item: (item["level"], _time(item.get("at"))))[0]
            claim.update(state="closed", basis=best, closed_at=str(best.get("at") or ""))
        elif found:
            weak = found[0]
            claim.update(state="doubt", closed_at="", basis=dict(
                weak, why="disputed" if weak.get("disputed") else "indirect"))
        elif claim["doubt"] and _time(claim["doubt"].get("at")) > floor:
            doubt = dict(claim["doubt"])
            row = index["rows"].get(doubt.get("ev") or "")
            if row is not None:
                doubt["round"] = _round(row)
            claim.update(state="doubt", basis=doubt, closed_at="")
        else:
            claim.update(state="open", basis=None, closed_at="")
    return claims


def locate(body, claims):
    """把正文条目对应到事项，返回 ``[(条目, 编号或 None)]``。先按文字，再按加粗短标题。"""
    items = parse(body)
    live = [c for c in claims.values() if not c["merged_into"] and not c["dropped"]]
    by_text, by_title = {}, {}
    for claim in live:
        by_text.setdefault((claim["kind"], claim["text"]), []).append(claim["id"])
    out, used = [], set()
    for item in items:
        pool = [i for i in by_text.get((item["kind"], item["text"]), ()) if i not in used]
        out.append([item, pool[0] if pool else None])
        used.update(pool[:1])
    for claim in live:
        if claim["id"] not in used:
            by_title.setdefault((claim["kind"], title(claim["text"])), []).append(claim["id"])
    for pair in out:
        if pair[1] is None:
            pool = [i for i in by_title.get((pair[0]["kind"], title(pair[0]["text"])), ()) if i not in used]
            if len(pool) == 1:
                pair[1] = pool[0]
                used.add(pool[0])
    return [(item, claim_id) for item, claim_id in out]


def load(mem_root, ws, body, ver, rows=None, tasks=None, now=None):
    """读出本助理的事项及其当前状态。"""
    claims = fold(read_ops(mem_root, ws), ver)
    evaluate(claims, rows, ws, tasks=tasks, now=now)
    located = locate(body, claims)
    in_body = {claim_id for _item, claim_id in located if claim_id}
    for claim in claims.values():
        claim["in_body"] = claim["id"] in in_body
    return claims, located


# ---- 登记与发布 ----

def _new_id(taken):
    while True:
        claim_id = "m_" + "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(4))
        if claim_id not in taken:
            taken.add(claim_id)
            return claim_id


def seed(mem_root, ws, body):
    """第一次遇到一份没有登记过的正文时，把其中的条目登记为事项。返回新登记的数量。"""
    ops = read_ops(mem_root, ws)
    if any(op.get("op") in ("publish", "seed") for op in ops):
        return 0
    taken, added = set(), []
    for item in parse(body):
        added.append({"id": _new_id(taken), "kind": item["kind"], "sub": item["sub"], "text": item["text"]})
    if not added:
        return 0
    append_ops(mem_root, ws, [{"op": "seed", "at": _now(), "add": added,
                               "placed": [row["id"] for row in added]}])
    return len(added)


def annotate(body, located):
    """给模型看的上一版正文：已登记的条目末尾带上锚点。"""
    lines = str(body or "").split("\n")
    for item, claim_id in located:
        if claim_id:
            lines[item["start"]] = lines[item["start"]].rstrip() + " <!--m:%s-->" % claim_id
    return "\n".join(lines)


def _task_of(row):
    return str(row.get("task_id") or "") if isinstance(row, dict) and row.get("type") == "task" else ""


def plan(claims, body, batch, resolved=(), ver=1, base=None, cursor="", now=None, task_ids=()):
    """对照模型交回的正文（带锚点）与现有事项，算出这次发布的变更记录。

    ``claims`` 须已经过 ``evaluate``。``resolved`` 是模型在 frontmatter 里申报的
    ``"事项编号 流水行编号"``，只接受本批流水中的任务完成、决定和修正记录。
    ``task_ids`` 是任务账本里现有的任务号：锚点中的 ``task:任务号`` 只有指向其中之一才记为关联。
    返回 ``(发布记录, 缺少依据而被保留的事项编号)``。
    """
    at = now or _now()
    rows = {row["id"]: row for row in batch or () if isinstance(row, dict) and row.get("id")}
    taken = set(claims)
    op = {"op": "publish", "ver": ver, "base": base, "at": at, "cursor": cursor, "add": [], "text": [],
          "merge": [], "close": [], "doubt": [], "drop": [], "touch": {}, "link": {}, "placed": []}
    live = {i: c for i, c in claims.items() if c["state"] != "gone"}
    pool = {}
    for claim in live.values():
        pool.setdefault((claim["kind"], claim["text"]), []).append(claim["id"])
        pool.setdefault((claim["kind"], "\0" + title(claim["text"])), []).append(claim["id"])
    placed = []
    for item in parse(body):
        ids = [t for t in item["tokens"]
               if t in live and live[t]["kind"] == item["kind"] and t not in placed]
        evs = [t for t in item["tokens"] if t in rows]
        if not ids:
            # 模型漏写锚点时按文字或加粗短标题认回原事项，避免把它当成新事项、把旧的当成被删。
            for key in ((item["kind"], item["text"]), (item["kind"], "\0" + title(item["text"]))):
                match = [i for i in pool.get(key, ()) if i not in placed]
                if len(match) == 1 or (match and key[1] == item["text"]):
                    ids = match[:1]
                    break
        named = {t[5:] for t in item["tasks_named"]} & set(task_ids or ()) if item["kind"] == TODO else set()
        tasks = sorted(({_task_of(rows[e]) for e in evs} | named) - {""})
        if not ids:
            claim_id = _new_id(taken)
            op["add"].append({"id": claim_id, "kind": item["kind"], "sub": item["sub"], "text": item["text"],
                              "sources": evs, "tasks": tasks})
            placed.append(claim_id)
            continue
        first = ids[0]
        placed.append(first)
        if live[first]["text"] != item["text"] or (item["sub"] and live[first]["sub"] != item["sub"]):
            op["text"].append({"id": first, "text": item["text"], "sub": item["sub"]})
        for other in ids[1:]:
            op["merge"].append({"id": other, "into": first})
            placed.append(other)
        if evs:
            op["touch"][first] = evs
        if tasks:
            op["link"][first] = tasks
    op["placed"] = [i for i in placed if not any(m["id"] == i for m in op["merge"])]
    cited = {}
    for entry in resolved or ():
        parts = str(entry).replace("=", " ").split()
        if len(parts) >= 2 and parts[0] in live and parts[1] in rows:
            cited.setdefault(parts[0], parts[1])
    kept = []
    for claim in live.values():
        if claim["id"] in placed:
            continue
        if claim["kind"] == PROGRESS:
            op["drop"].append(claim["id"])
            continue
        if claim["state"] == "closed":
            continue
        row = rows.get(cited.get(claim["id"]) or "")
        if row is not None and _accepts(claim, row):
            op["close"].append({"id": claim["id"], "ev": row["id"]})
            continue
        kept.append(claim["id"])
        if claim["reopened_at"]:
            continue  # 用户已说明这一项仍未结：保留为未结，不再标存疑
        old = claim["doubt"] if claim["doubt"] and claim["doubt"].get("by") == "merge" else None
        op["doubt"].append({"id": claim["id"], "why": "merge-dropped",
                            "ev": old.get("ev", "") if old else (row["id"] if row is not None else ""),
                            **({"at": old["at"]} if old and old.get("at") else {})})
    return {key: value for key, value in op.items() if value not in ([], {})} | {"placed": op["placed"]}, kept


def _accepts(claim, row):
    """合并整理时模型引用的一行流水能否作为核销依据。"""
    if row.get("type") == "fix":
        return claim["kind"] == CONSTRAINT and str(row.get("target") or "") in claim["sources"]
    if row.get("type") == "task":
        return claim["kind"] == TODO and (row.get("after") or {}).get("state") == "done"
    if row.get("type") == "entry" and row.get("kind") == "决定":
        return claim["kind"] == CONSTRAINT
    return False


def user_action(mem_root, ws, claim_id, action):
    """用户在界面上重开或确认办结一个事项。历史不改，只追加一条记录。"""
    if action not in ("reopen", "close"):
        raise ValueError("action 须为 reopen 或 close")
    ops = read_ops(mem_root, ws)
    known = set()
    for op in ops:
        known.update(str(row.get("id") or "") for row in op.get("add") or () if isinstance(row, dict))
    if claim_id not in known:
        raise ValueError("找不到事项：%s" % claim_id)
    append_ops(mem_root, ws, [{"op": "user", "id": claim_id, "action": action, "at": _now()}])


# ---- 读取 ----

def open_list(claims, rows, ws, cursor=""):
    """回合记录时给模型看的未结事项：正文里的待办，加上游标之后还没写进正文的提出和受阻。"""
    out = []
    todo = [c for c in claims.values() if c["kind"] == TODO and c["state"] in ("open", "doubt")]
    todo.sort(key=lambda c: (c["state"] != "doubt", -_time(c["touched_at"])))
    for claim in todo[:OPEN_LIST_MAX - OPEN_ASKS_MAX]:
        word = "存疑" if claim["state"] == "doubt" else ("待决定" if claim["sub"] == "decision" else "待操作"
                                                      if claim["sub"] == "action" else "待处理")
        out.append({"id": claim["id"], "kind": word, "text": _clip(title(claim["text"]))})
    index = _index(rows, ws)
    sourced = {i for c in claims.values() for i in c["sources"]}
    asks = []
    for row in event_input.usable(rows, ws):
        if (row.get("type") == "entry" and row.get("kind") in ASKS and row["id"] > str(cursor or "")
                and row["id"] not in sourced and row["id"] not in index["void"]
                and row["id"] not in index["closers"] and not row.get("excluded")):
            asks.append({"id": row["id"], "kind": row["kind"], "text": _clip(row.get("text"))})
    return out + asks[-OPEN_ASKS_MAX:]


def _clip(text):
    text = " ".join(str(text or "").split())
    return text if len(text) <= OPEN_TEXT_CHARS else text[:OPEN_TEXT_CHARS - 1] + "…"


def basis_text(basis, en=False):
    """一条依据的说明文字，给人和后续会话看。"""
    basis = basis or {}
    by, number = basis.get("by"), basis.get("round")
    if by == "user":
        return "confirmed by the user" if en else "用户确认"
    if by == "task" or basis.get("task"):
        return ("task %s is done" if en else "任务 %s 已完成") % basis.get("task", "")
    where = (("round %d record" if en else "第 %d 轮记录") % number) if number else (
        ("record %s" if en else "记录 %s") % basis["ev"] if basis.get("ev") else "")
    if basis.get("why") == "merge-dropped":
        if where:
            return ("removed at the last rewrite citing %s, which does not point at this item" if en
                    else "上次整理时依据%s移出正文，但该记录没有指向这一项") % where
        return "removed at the last rewrite without evidence" if en else "上次整理时被移出正文，没有办结依据"
    if basis.get("why") == "disputed":
        return ("its evidence (%s) was later corrected or superseded" if en
                else "依据（%s）后来被修正或取代") % where
    if basis.get("why") == "indirect":
        return ("%s settled a related record, not this item itself" if en
                else "%s办结了相关条目，没有直接指向这一项") % where
    return where or ("recorded" if en else "已有记录")


def view(claims, located, body, generated="", en=False, now=None):
    """各读取方共用的呈现：带标记的正文、上版以来的变化、未在正文展示的事项和最近核销。"""
    now = now if now is not None else _dt.datetime.now().timestamp()
    since = _time(generated)
    lines = str(body or "").split("\n")
    for item, claim_id in located:
        claim = claims.get(claim_id or "")
        if claim is None:
            continue
        if claim["state"] == "closed":
            mark = ("〔settled: %s〕" if en else "〔已办结：%s〕") % basis_text(claim["basis"], en)
        elif claim["state"] == "doubt":
            mark = ("〔uncertain: %s〕" if en else "〔存疑：%s〕") % basis_text(claim["basis"], en)
        elif claim.get("stale"):
            mark = ("〔no new record for %d days〕" if en else "〔%d 天没有新记录〕") % STALE_DAYS
        else:
            continue
        line = lines[item["start"]]
        if item["kind"] == PROGRESS:
            lines[item["start"]] = line.rstrip() + " " + mark
        else:
            lines[item["start"]] = line[:2] + mark + " " + line[2:]
    tracked = [c for c in claims.values() if c["kind"] in (TODO, CONSTRAINT) and c["state"] != "gone"]
    row = lambda c: {"id": c["id"], "kind": c["kind"], "sub": c["sub"], "title": title(c["text"]),
                     "text": c["text"], "state": c["state"], "in_body": c["in_body"],
                     "basis": basis_text(c["basis"], en), "at": c["closed_at"] or (c["basis"] or {}).get("at", "")}
    closed = [c for c in tracked if c["state"] == "closed"]
    recent = [c for c in closed if c["in_body"] or now - _time(c["closed_at"]) <= RECENT_DAYS * 86400]
    doubts = [c for c in tracked if c["state"] == "doubt"]
    changes = [c for c in closed if c["in_body"] or _time(c["closed_at"]) > since] + doubts
    live = [c for c in tracked if c["state"] in ("open", "doubt")]
    todo = [c for c in live if c["kind"] == TODO]
    return {
        "body": "\n".join(lines),
        "changes": [row(c) for c in changes],
        "overflow": [row(c) for c in live if not c["in_body"]],
        "recent": [row(c) for c in sorted(recent, key=lambda c: -_time(c["closed_at"]))],
        "counts": {"decisions": sum(1 for c in todo if c["sub"] == "decision"),
                   "actions": sum(1 for c in todo if c["sub"] != "decision"),
                   "doubt": len(doubts), "closed": sum(1 for c in closed if c["in_body"]),
                   "overflow": sum(1 for c in live if not c["in_body"]), "tracked": len(tracked)},
    }
