"""安排管理面：声明、确认、启停、立即发送与记录。"""
import json

from deskcfg import REPO_ROOT

from . import scheduler, store


PREFIX = "/workbench/arrangements"


def owns(p, method):
    return p == PREFIX or p.startswith(PREFIX + "/")


def _body(h):
    try:
        n = int(h.headers.get("Content-Length", 0))
        data = json.loads(h.rfile.read(n) or b"{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _me():
    try:
        import remote_auth
        return "server" if remote_auth.role() == "remote" else "desktop"
    except Exception:
        return "desktop"


def _by_user(h):
    """页面请求才能代表用户。脚本和助理调用不带此标记，创建后等用户确认。"""
    return (h.headers.get("X-Caroline-Settings") == "1"
            and h.headers.get("Sec-Fetch-Site") in (None, "same-origin"))


def _public(row):
    return dict(row, backend=_me())


def handle(h, p, q, method):
    rest = p[len(PREFIX):].strip("/")
    if method != "GET" and h.headers.get("Sec-Fetch-Site") == "cross-site":
        return h._send_json({"ok": False, "error": "不接受其他网站的请求"}, 403)
    if not rest and method == "GET":
        return h._send_json({"items": [_public(x) for x in scheduler.public_items(REPO_ROOT)],
                             "backend": _me(), "peers": []})

    if not rest and method == "POST":
        try:
            decl = scheduler.declaration(_body(h), by_user=_by_user(h))
        except ValueError as ex:
            return h._send_json({"ok": False, "error": str(ex)}, 422)
        return h._send_json({"ok": True, "item": _public(store.create(REPO_ROOT, decl))})

    if rest.startswith("runs/") and method == "GET":
        rid = rest.split("/", 1)[1]
        run = store.run_get(REPO_ROOT, rid)
        return h._send_json({"run": run}) if run else h._send_json({"error": "没有这次运行"}, 404)

    seg = rest.split("/") if rest else []
    aid = seg[0] if seg else ""
    action = seg[1] if len(seg) > 1 else ""
    item = store.get(REPO_ROOT, aid)
    if not item:
        return h._send_json({"ok": False, "error": "没有这项安排"}, 404)

    if not action and method == "PUT":
        body = _body(h)
        try:
            changes = scheduler.declaration(body, item, by_user=_by_user(h))
        except ValueError as ex:
            return h._send_json({"ok": False, "error": str(ex)}, 422)
        row = store.update(REPO_ROOT, aid, changes)
        return h._send_json({"ok": True, "item": _public(row)})

    if not action and method == "DELETE":
        return h._send_json({"ok": store.delete(REPO_ROOT, aid)})

    if action == "run" and method == "POST":
        if not item.get("confirmed"):
            return h._send_json({"ok": False, "error": "请先确认这项安排"}, 409)
        run, fresh = scheduler.enqueue(REPO_ROOT, item)
        return h._send_json({"ok": fresh, "run": run,
                             "error": "" if fresh else "上一次还在等待发送"}, 202 if fresh else 409)

    if action == "confirm" and method == "POST":
        if not _by_user(h):
            return h._send_json({"ok": False, "error": "只能由用户在页面上确认"}, 403)
        due = scheduler.next_at(item.get("trigger")) if item.get("enabled", True) else 0
        if item.get("trigger", {}).get("kind") == "once" and item.get("enabled", True) and not due:
            return h._send_json({"ok": False, "error": "单次时间已过，请先修改日期与时间"}, 422)
        row = store.update(REPO_ROOT, aid, {"confirmed": True, "next_at": due})
        return h._send_json({"ok": True, "item": _public(row)})

    if action == "toggle" and method == "POST":
        enabled = not bool(item.get("enabled", True))
        due = scheduler.next_at(item.get("trigger")) if enabled else 0
        if enabled and item.get("trigger", {}).get("kind") == "once" and not due:
            return h._send_json({"ok": False, "error": "单次执行时间已过，请先修改执行日期与时间"}, 422)
        if enabled and item.get("trigger", {}).get("kind") == "custom" and not due:
            return h._send_json({"ok": False, "error": "重复日程已结束，请先修改日期范围或重复规则"}, 422)
        row = store.update(REPO_ROOT, aid, {"enabled": enabled,
                                            "next_at": due})
        return h._send_json({"ok": True, "item": _public(row)})

    return h._send_json({"error": "method"}, 405)
