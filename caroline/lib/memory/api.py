"""记忆领域路由:记忆区树/读/就地编辑、项目关键记忆、备忘录存取(蒸馏喂给记忆引擎)。
拆分自 ui_server._workbench;owns() 按路径认领,
handle(h) 内 h 为 Handler 实例,行为与原 if 链一致。"""
import os, json, re, urllib.parse
from deskcfg import REPO_ROOT
from memory_store import _memory_tree, _memory_read, _memory_edit, _project_memory


def _live(dom):
    """读取时算出的时效与事项状态；算不出时返回 None，页面照旧显示正文。"""
    try:
        import memory_host
        view = memory_host.project_view(dom)
    except Exception:
        view = None
    if not view:
        return None
    fresh = view["freshness"]
    return {"freshness": {key: fresh[key] for key in ("state", "unread", "processing", "generated", "covered_ts")}
            | {"reason": (fresh.get("error") or {}).get("reason", "")},
            "claims_state": view["claims_state"], "claims": view["claims"]}


def owns(p, method):
    return p in ("/workbench/memory", "/workbench/memory/edit",
                 "/workbench/project-memory", "/workbench/project-memory/claim", "/workbench/notepad",
                 "/workbench/memory-engine")


def _failure(dom):
    """最近一次整理失败的原因，供没有正文时说明；读不到时返回 None。"""
    try:
        from memory_engine import project_memory
        from memory_store import _memory_root
        return project_memory.failure(_memory_root(), dom)
    except Exception:
        return None


def _engine_state():
    """设置页的整理引擎选择：当前值、可改选的目标、是否有用户自己写的 Pi 模型列表。"""
    import memory_targets
    from memory_engine import project_memory
    from memory_store import _memory_root
    config = project_memory.channel_config(_memory_root())
    models = config.get("pi_models") if isinstance(config.get("pi_models"), list) else []
    forced = bool(project_memory.env_get("CMD") or project_memory.env_get("PI_MODELS"))
    return {"target": str(config.get("target") or ("custom" if models else "follow")),
            "custom": [str(m) for m in models], "forced": forced, "choices": memory_targets.choices()}


def handle(h, p, q, method):
    if p == "/workbench/memory":
        params = urllib.parse.parse_qs(q)
        name = (params.get("name") or [""])[0]
        if name:
            txt = _memory_read(name, count=True)
            if txt is None:
                return h._send_json({"error": "not found"}, 404)
            data = txt.encode("utf-8")
            h.send_response(200)
            h.send_header("Content-Type", "text/plain; charset=utf-8")
            h.send_header("Content-Length", str(len(data)))
            h.end_headers(); h.wfile.write(data)
            return
        return h._send_json({"tree": _memory_tree()})
    if p == "/workbench/memory/edit" and method == "POST":
        # 记忆区就地编辑(#75 拍板:不做待审,用户编辑 = verified)。body 整体替换,frontmatter 由服务端治理
        ln = int(h.headers.get("Content-Length", 0))
        try: body = json.loads(h.rfile.read(ln) or b"{}")
        except Exception: body = {}
        res = _memory_edit(str(body.get("path") or ""), body.get("body"), by=os.environ.get("USER") or "user")
        return h._send_json(res, 200 if res.get("ok") else 422)
    if p == "/workbench/project-memory":
        # 项目(容器)关键记忆:解析 frontmatter 的可读列表(summary/来源/汇总),供总览与 panel 展示
        params = urllib.parse.parse_qs(q)
        dom = (params.get("domain") or [""])[0]
        items = _project_memory(dom)
        if items:
            items[0]["live"] = _live(dom)
        return h._send_json({"items": items, "failure": _failure(dom) if dom else None})
    if p == "/workbench/memory-engine" and method in ("GET", "POST"):
        import memory_targets
        from memory_engine import project_memory
        from memory_store import _memory_root
        try:
            if method == "POST":
                body = json.loads(h.rfile.read(int(h.headers.get("Content-Length", 0))) or b"{}")
                target = str(body.get("target") or "") if isinstance(body, dict) else ""
                if target not in ("follow", "custom"):
                    memory_targets.split(target)
                    if target not in {row["id"] for row in memory_targets.choices()}:
                        return h._send_json({"error": "这个引擎或模型当前不可用，请重新选择"}, 422)
                project_memory.set_target(_memory_root(), target)
            return h._send_json(_engine_state())
        except (ValueError, memory_targets.TargetError) as exc:
            return h._send_json({"error": str(exc)}, 422)
    if p == "/workbench/project-memory/claim" and method == "POST":
        # 用户对一个事项的确认：重开或确认办结。只追加一条记录，不改正文和流水。
        ln = int(h.headers.get("Content-Length", 0))
        try: body = json.loads(h.rfile.read(ln) or b"{}")
        except Exception: body = {}
        dom, claim_id = str(body.get("domain") or ""), str(body.get("id") or "")
        if not re.fullmatch(r"[\w:-]+", dom):
            return h._send_json({"error": "invalid domain"}, 400)
        try:
            from memory_engine import claims
            from memory_store import _memory_root
            claims.user_action(_memory_root(), dom, claim_id, str(body.get("action") or ""))
        except ValueError as exc:
            return h._send_json({"error": str(exc)}, 422)
        return h._send_json({"ok": True, "live": _live(dom)})
    if p == "/workbench/notepad" and method in ("GET", "POST"):
        # 备忘录应用持久化:GET 整份取,POST 整份存(domains/<域>/notepad.json)。
        # 原 localStorage 迁移由前端首载完成;agent 在会话 cwd 直接读写同一份文件。
        import notepad_store
        if method == "GET":
            return h._send_json(notepad_store.load(REPO_ROOT))
        length = int(h.headers.get("Content-Length", 0))
        try:
            jb = json.loads(h.rfile.read(length) or b"{}")
            assert isinstance(jb, dict)
        except Exception:
            return h._send_json({"error": "invalid json"}, 400)
        err = notepad_store.save(REPO_ROOT, jb)
        if err:
            return h._send_json({"error": err}, 422)
        return h._send_json({"ok": True})
    return h._send_json({"error": "unknown"}, 404)
