"""定时留言：到点把用户写好的指令发给一个会话，执行、权限和续接都归会话。"""
import datetime as dt
import calendar
import re
import threading
import time

from . import store


KINDS = {"manual", "once", "interval", "daily", "weekdays", "weekly", "custom"}
MAX_EXPIRE = 10080
_SID_RE = re.compile(r"adp_[A-Za-z0-9_-]{1,150}")
_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_STARTED = False
_START_LOCK = threading.Lock()


def _desk_log(area, message):
    """deskcfg 依赖 ui_server 的 argv 契约；测试与离线工具里没有时静默退化。"""
    try:
        import deskcfg
        deskcfg.log(area, message)
    except Exception:
        pass


def _schedule_date(value, label):
    value = str(value or "")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError()
        return dt.date.fromisoformat(value)
    except ValueError:
        raise ValueError(label + "需要有效日期 YYYY-MM-DD")


def normalize_trigger(raw):
    trig = dict(raw or {})
    kind = str(trig.get("kind") or "manual")
    if kind not in KINDS:
        raise ValueError("触发方式只支持 manual/once/interval/daily/weekdays/weekly/custom")
    out = {"kind": kind}
    if kind == "interval":
        minutes = str(trig.get("minutes", ""))
        if not minutes.isascii() or not minutes.isdigit() or not 1 <= int(minutes) <= 10080:
            raise ValueError("执行间隔需要是 1~10080 分钟的整数")
        out["minutes"] = int(minutes)
    if kind not in {"manual", "interval"}:
        clock = str(trig.get("time") or "09:00")
        if not _TIME_RE.match(clock):
            raise ValueError("时间需要是 HH:MM")
        out["time"] = clock
    if kind == "once":
        date = str(trig.get("date") or "")
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                raise ValueError()
            dt.date.fromisoformat(date)
        except ValueError:
            raise ValueError("单次安排需要有效日期 YYYY-MM-DD")
        out["date"] = date
    if kind == "weekly":
        try:
            weekday = int(trig.get("weekday"))
        except Exception:
            raise ValueError("每周安排需要星期")
        if weekday < 0 or weekday > 6:
            raise ValueError("星期需要是 0~6")
        out["weekday"] = weekday
    if kind == "custom":
        unit = str(trig.get("unit") or "")
        if unit not in {"day", "week", "month"}:
            raise ValueError("重复单位需要是 day/week/month")
        every = str(trig.get("every", ""))
        if not every.isascii() or not every.isdigit() or not 1 <= int(every) <= 999:
            raise ValueError("重复频率需要是 1~999 的整数")
        start = _schedule_date(trig.get("start_date"), "起始日期")
        out.update(unit=unit, every=int(every), start_date=start.isoformat())
        if unit == "week":
            days = trig.get("weekdays")
            if (not isinstance(days, list) or not days
                    or any(type(day) is not int or not 0 <= day <= 6 for day in days)):
                raise ValueError("每周重复至少选择一天，星期需要是 0~6")
            out["weekdays"] = sorted(set(days))
        if trig.get("end_date"):
            end = _schedule_date(trig["end_date"], "截止日期")
            if end < start:
                raise ValueError("截止日期不能早于起始日期")
            out["end_date"] = end.isoformat()
    return out


def normalize_target(raw):
    """发给一个现有会话，或每次在某个助理下新开会话。"""
    raw = raw if isinstance(raw, dict) else {}
    mode = raw.get("mode")
    if mode == "session":
        sid = str(raw.get("session_id") or "").strip()
        if not _SID_RE.fullmatch(sid):
            raise ValueError("请选择接收指令的会话")
        return {"mode": "session", "session_id": sid}
    if mode == "new":
        domain = str(raw.get("domain") or "").strip()
        if len(domain) > 160:
            raise ValueError("助理标识不能超过 160 字")
        return {"mode": "new", "domain": domain}
    raise ValueError("请选择发给现有会话，或每次新开会话")


def normalize_expire(value):
    """等待超过这么多分钟仍未送达就作废；0 表示一直等。"""
    text = "" if isinstance(value, bool) else str(value)
    if not text.isascii() or not text.isdigit() or int(text) > MAX_EXPIRE:
        raise ValueError("等待时限需要是 0~10080 分钟的整数")
    return int(text)


def _next_custom(trig, after):
    start = dt.date.fromisoformat(trig["start_date"])
    end = dt.date.fromisoformat(trig["end_date"]) if trig.get("end_date") else dt.date.max
    today = dt.datetime.fromtimestamp(after).date()
    if today > end:
        return 0
    every, unit = trig["every"], trig["unit"]
    clock = dt.time.fromisoformat(trig["time"])
    # 直接跳到当前周期，不逐日扫描，也不以恢复/重启时间重置重复周期。
    if unit == "day":
        period = max(0, (today - start).days // every)
    elif unit == "week":
        anchor = start - dt.timedelta(days=start.weekday())  # 周一为周期起点
        period = max(0, (today - anchor).days // (7 * every))
    else:
        period = max(0, ((today.year - start.year) * 12 + today.month - start.month) // every)
    for index in range(period, period + 3):
        try:
            if unit == "day":
                days = [start + dt.timedelta(days=index * every)]
            elif unit == "week":
                week = anchor + dt.timedelta(weeks=index * every)
                days = [week + dt.timedelta(days=day) for day in trig["weekdays"]]
            else:
                month = start.year * 12 + start.month - 1 + index * every
                year, month = divmod(month, 12)
                month += 1
                # 月末规则：1 月 31 日 → 2 月末 → 3 月 31 日，不累计漂移。
                days = [dt.date(year, month, min(start.day, calendar.monthrange(year, month)[1]))]
        except (OverflowError, ValueError):
            return 0
        for day in days:
            if day < start:
                continue
            if day > end:
                return 0
            candidate = dt.datetime.combine(day, clock).timestamp()
            if candidate > after:
                return int(candidate)
    return 0


def next_at(trigger, after=None):
    trig = normalize_trigger(trigger)
    if trig["kind"] == "manual":
        return 0
    after = float(after if after is not None else time.time())
    if trig["kind"] == "custom":
        return _next_custom(trig, after)
    if trig["kind"] == "interval":
        return int(after) + trig["minutes"] * 60
    if trig["kind"] == "once":
        candidate = dt.datetime.fromisoformat(trig["date"] + "T" + trig["time"]).timestamp()
        return int(candidate) if candidate > after else 0
    # 用本地 naive datetime 再交给 timestamp() 解释。若跨过夏令时边界，它会按候选日
    # 的本地时区规则换算；把 base.tzinfo 直接钉过去只会复制“今天的固定偏移”。
    base = dt.datetime.fromtimestamp(after)
    hour, minute = [int(x) for x in trig["time"].split(":")]
    for offset in range(9):
        day = base.date() + dt.timedelta(days=offset)
        if trig["kind"] == "weekdays" and day.weekday() > 4:
            continue
        if trig["kind"] == "weekly" and day.weekday() != trig["weekday"]:
            continue
        candidate = dt.datetime.combine(day, dt.time(hour, minute))
        if candidate.timestamp() > after + 0.5:
            return int(candidate.timestamp())
    return 0


def declaration(body, existing=None, *, by_user=False):
    """by_user 只由页面请求给出。到点后指令以用户本人身份发出，未经确认的内容不得触发。"""
    body = dict(body or {})
    old = dict(existing or {})
    instruction = str(body.get("instruction", old.get("instruction") or "")).strip()
    if not instruction:
        raise ValueError("请写清每次要做什么")
    if len(instruction) > 8000:
        raise ValueError("运行指令不能超过 8000 字")
    target = normalize_target(body.get("target", old.get("target")))
    expire = normalize_expire(body.get("expire_minutes", old.get("expire_minutes", 0)))
    name = str(body.get("name", old.get("name") or "")).strip()
    if not name:
        name = re.split(r"[，。,.\n]", instruction, maxsplit=1)[0].strip()[:40] or "新安排"
    if len(name) > 80:
        raise ValueError("名称不能超过 80 字")
    trigger = normalize_trigger(body.get("trigger", old.get("trigger") or {}))
    enabled = bool(body.get("enabled", old.get("enabled", True)))
    # 修改指令或绑定身份不推迟下一次运行，也不让已领取的单次安排再次入队。
    unchanged = trigger == old.get("trigger") and enabled == old.get("enabled", True)
    due = old["next_at"] if unchanged and "next_at" in old else next_at(trigger)
    if trigger["kind"] == "once" and not unchanged and not due:
        raise ValueError("单次执行时间必须晚于当前时间（按运行端本地时间）")
    if trigger["kind"] == "custom" and enabled and not unchanged and not due:
        raise ValueError("重复规则范围内已没有未来执行时间，请调整日期或星期")
    # 确认的是具体内容：非页面来源改动指令、目标或时间后，必须由用户重新确认。
    same = all(new == old.get(key) for key, new in
               (("instruction", instruction), ("target", target), ("trigger", trigger)))
    confirmed = bool(by_user or (old.get("confirmed") and same))
    return {"name": name, "instruction": instruction, "target": target,
            "expire_minutes": expire, "confirmed": confirmed,
            "trigger": trigger, "enabled": enabled,
            "next_at": due if enabled else 0}


def public_items(root):
    latest = {}
    for run in store.runs(root):
        aid = run.get("arrangement_id")
        if aid and aid not in latest:
            latest[aid] = run
    out = []
    for item in store.list_all(root):
        row = dict(item)
        run = latest.get(row.get("id"))
        if run:
            row["last_run"] = {k: run.get(k) for k in
                               ("id", "status", "started_at", "finished_at", "error", "output", "used")}
            # 清单只承担概览。完整结果由 /runs/<id> 按需读取，避免一次打开“安排”
            # 就把各端最近一次的长输出全部跨隧道搬回来。
            row["last_run"]["output"] = str(row["last_run"].get("output") or "")[:1200]
        out.append(row)
    return out


def enqueue(root, item, now=None):
    """记一条待投递。同一安排只保留一条等待中的记录，再次到点只计数，不叠加。"""
    return store.run_enqueue(root, {
        "arrangement_id": item["id"], "arrangement_name": item.get("name") or "",
        "instruction": item["instruction"], "target": item["target"],
        "session_id": item["target"].get("session_id") or "",
        "expire_minutes": item.get("expire_minutes") or 0,
        "status": "waiting", "created_at": int(now if now is not None else time.time())})


def _new_session(domain):
    from engine import _shepherd
    from workbench import _engine_pref, _wb_state_read
    from deskcfg import SHEPHERD_ENGINES
    engine = _wb_state_read().get("shepherd_engine") or _engine_pref()
    if engine not in SHEPHERD_ENGINES:
        engine = SHEPHERD_ENGINES[0]
    row = _shepherd().create_session(domain, opts={"shepherd_mode": True, "active_engine": engine})
    return row.get("id") or row.get("sessionID")


def _options(ad, sid):
    from workbench import _wb_state_read
    legacy = _wb_state_read().get("engine_opts", {}).get(ad.session_engine(sid), {})
    return ad.execution_options(sid, legacy)


def _settle(root, run, receipt):
    """状态只取自会话的持久回执；送达不等于完成，结果不明也不当成失败。"""
    status, reason = receipt.get("status"), str(receipt.get("reason") or "")
    now = int(time.time())
    if status in ("accepted", "preparing", "started", "dispatched"):
        changes = {"status": "running", "started_at": run.get("started_at") or now}
    elif status == "uncertain":
        changes = {"status": "unknown", "error": "会话尚未确认这次执行的结果，请到会话中核对"}
    elif status == "finished" and reason == "completed":
        changes = {"status": "succeeded", "finished_at": now, "error": ""}
    elif status in ("finished", "rejected", "cancelled"):
        label = {"interrupted": "执行被中断", "conversation_deleted": "目标会话已删除"}.get(reason, reason)
        changes = {"status": "failed", "finished_at": now, "error": (label or "没有执行完成")[:1000]}
    else:
        return False
    if any(run.get(k) != v for k, v in changes.items() if k != "finished_at"):
        store.run_update(root, run["id"], changes)
    return True


def _deliver(root, run, slots):
    fail = lambda text: store.run_update(root, run["id"], {
        "status": "failed", "finished_at": int(time.time()), "error": text})
    # 确认可能在排队期间被撤回，或安排已删除、暂停；此时不再以用户身份发出。
    item = store.get(root, run["arrangement_id"])
    if not item or not item.get("confirmed"):
        return fail("安排已删除或尚未确认，未发送")
    expire = run.get("expire_minutes") or 0
    if expire and time.time() > run["created_at"] + expire * 60:
        return fail("等待超过设定时限，未发送")
    sid = run.get("session_id")
    if not sid:
        try:
            sid = _new_session(run["target"].get("domain") or "")
        except Exception as exc:
            return fail("未能新开会话：" + str(exc)[:300])
        # 先落盘再发送：重启后沿用同一会话，不会再建一个。
        run = store.run_update(root, run["id"], {"session_id": sid})
    ad = slots.owner(sid)
    if not ad or sid not in ad.index:
        return fail("目标会话不存在或已删除，未发送")
    if ad.name != "shepherd":
        return fail("目标会话不支持定时留言，未发送")
    if not slots.idle(sid):
        return None
    rid = "schedule_" + run["id"]
    try:
        receipt = ad.prompt_async(sid, run["instruction"], _options(ad, sid), [],
                                  refresh_opts=lambda: _options(ad, sid), client_request_id=rid)
    except Exception as exc:
        if getattr(exc, "code", "") in ("request_pending", "session_busy"):
            return None
        receipt = ad.request_status(sid, rid)
        if receipt.get("status") not in ("accepted", "preparing", "started", "uncertain", "finished"):
            return fail("未能发送：" + str(exc)[:300])
    _settle(root, run, receipt)


def pump(root, slots):
    """投递等待中的留言，并跟进已送达的执行结果。编号固定，重启后重试不会重复发送。"""
    import self_update
    for run in reversed(store.runs(root)):
        try:
            rid, sid = "schedule_" + run["id"], run.get("session_id")
            if run.get("status") in ("running", "unknown"):
                ad = slots.owner(sid)
                _settle(root, run, ad.request_status(sid, rid) if ad and sid in ad.index
                        else {"status": "rejected", "reason": "conversation_deleted"})
            elif run.get("status") == "waiting":
                ad = slots.owner(sid) if sid else None
                # 发送后、落盘前退出：回执已存在，只跟进结果。
                if ad and sid in ad.index and _settle(root, run, ad.request_status(sid, rid)):
                    continue
                with self_update.admit_work(user_activity=False) as admitted:
                    if admitted:
                        _deliver(root, run, slots)
        except Exception as ex:
            _desk_log("arrangements", f"投递 {run.get('id')} 失败:{type(ex).__name__} {str(ex)[:120]}")


def tick(root, now=None):
    now = int(now if now is not None else time.time())
    claimed = store.claim_due(root, now, next_at)
    # 机器离线跨过截止日期后，不补发已过期的重复安排。
    today = dt.datetime.fromtimestamp(now).date().isoformat()
    claimed = [item for item in claimed if not (
        item.get("trigger", {}).get("kind") == "custom"
        and item["trigger"].get("end_date")
        and today > item["trigger"]["end_date"])]
    for item in claimed:
        enqueue(root, item, now)
    return len(claimed)


def start_background(root, slots):
    global _STARTED
    with _START_LOCK:
        if _STARTED:
            return False
        _STARTED = True
    store.retire_legacy(root)

    def loop():
        while True:
            try:
                tick(root)
                pump(root, slots)
            except Exception as ex:
                _desk_log("arrangements", "调度轮失败:" + str(ex)[:160])
            time.sleep(5)

    threading.Thread(target=loop, daemon=True, name="arrangements-scheduler").start()
    return True
