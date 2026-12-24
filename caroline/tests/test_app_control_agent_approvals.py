"""子代理工具审批并进全局审批接口:一份清单、一条决定路径。

子运行的工具审批不写 operations 表(那张表与浏览器租约、调度器绑定)。api.py 在接口层把
Shepherd 适配器的 agent_approvals() 并进 GET /approvals,把 agentask_ 开头的决定分流给
agent_approval_decide()。这里用假适配器守住:合并与上限、分流、可信审批界面校验对新路径
同样生效、适配器缺席或不完整时安全降级,以及浏览器审批的原有行为不变。
"""
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LIB = os.path.join(ROOT, "caroline", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
if "deskcfg" not in sys.modules:
    sys.argv = ["test", os.path.join(ROOT, "frontend"), "0", "0", tempfile.mkdtemp()]

from app_control import api
from app_control.runtime import AppControlRuntime
from test_app_control_runtime import APPS

TOKEN = "host-only"


class Handler:
    def __init__(self, body=None, token=""):
        raw = json.dumps(body or {}).encode()
        self.rfile = io.BytesIO(raw)
        self.headers = {"Content-Length": str(len(raw))}
        if token:
            self.headers[api.HOST_HEADER] = token
        self.app_control_peer_pid = 0
        self.result = None
        self.code = None

    def _send_json(self, value, code=200):
        self.result, self.code = value, code


def ask(n, **extra):
    row = {"id": "agentask_%s" % n, "kind": "agent_tool", "name": "bash",
           "intent": "是否允许运行 npm test？", "input": {"command": "npm test"},
           "status": "waiting_user", "approval_state": "pending",
           "session_id": "child-%s" % n, "parent_session_id": "parent-1",
           "agent": {"run_id": "run-%s" % n, "label": "跑测试", "engine": "freehand", "model": "m"},
           "created_at": 1000.0 + n, "updated_at": 1000.0 + n}
    row.update(extra)
    return row


class FakeShepherd:
    """ShepherdAdapter 上那两个方法的替身;记下每次决定。"""

    def __init__(self, rows):
        self.rows = {row["id"]: dict(row) for row in rows}
        self.decided = []

    def agent_approvals(self):
        return [dict(row) for row in self.rows.values()]

    def agent_approval_decide(self, op_id, approved):
        self.decided.append((op_id, approved))
        row = self.rows.pop(op_id, None)
        if row is None:
            raise KeyError(op_id)
        row.update(status="queued" if approved else "rejected",
                   approval_state="approved:ui_user" if approved else "rejected:ui_user")
        return row


class ListOnly:
    def __init__(self, rows):
        self.rows = rows

    def agent_approvals(self):
        return list(self.rows)


class Plain:
    """没有这两个方法的普通适配器。"""
    index = {}


class AgentApprovalApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rt = AppControlRuntime(os.path.join(self.tmp.name, "runtime.sqlite3"),
                                    apps_provider=lambda: APPS)
        self.old_runtime = api.runtime
        api.runtime = lambda: self.rt
        self.old_token = os.environ.get("CAROLINE_APP_CONTROL_HOST_TOKEN")
        os.environ["CAROLINE_APP_CONTROL_HOST_TOKEN"] = TOKEN
        self.adapters = []
        # api.py 只查已加载的适配器注册表;测试换成一份假的,不拉起真实引擎适配器。
        patcher = mock.patch.dict(sys.modules, {
            "engine_adapters.persist": types.SimpleNamespace(_ADAPTERS=self.adapters)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        api.runtime = self.old_runtime
        if self.old_token is None:
            os.environ.pop("CAROLINE_APP_CONTROL_HOST_TOKEN", None)
        else:
            os.environ["CAROLINE_APP_CONTROL_HOST_TOKEN"] = self.old_token
        self.rt.close()
        self.tmp.cleanup()

    def call(self, path, method="GET", body=None, token=TOKEN):
        h = Handler(body, token)
        clean, _, query = path.partition("?")
        api.handle(h, clean, query, method)
        return h.code, h.result

    def browser_op(self, n=1):
        self.rt.offer("browser", "tab-%s" % n, "window-%s" % n, session_id="parent-1")
        lease = self.rt.claim("parent-1", "browser", "tab-%s" % n)
        op = self.rt.act(lease["id"], "parent-1", "submit", {}, "", "key-%s" % n)
        self.assertEqual(op["status"], "waiting_user")
        return op

    def listing(self, query="?include_resolved=1&limit=200", token=TOKEN):
        code, result = self.call(api.PREFIX + "/approvals" + query, token=token)
        self.assertEqual(code, 200, result)
        return result

    # ---- 降级 ------------------------------------------------------------
    def test_适配器模块没加载时与原来完全一致(self):
        op = self.browser_op()
        with mock.patch.dict(sys.modules):
            sys.modules.pop("engine_adapters.persist", None)
            self.assertEqual(api._agent_adapters(), [])
            result = self.listing()
            self.assertEqual([x["id"] for x in result["pending"]], [op["id"]])
            self.assertEqual([x["id"] for x in result["approvals"]], [op["id"]])
            code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                     {"operation_id": "agentask_1", "approved": True})
            self.assertEqual(code, 404)
            self.assertEqual(result["error"], "这条审批不存在或已结束")
            self.assertNotIn("engine_adapters.persist", sys.modules, "不能为了查审批去加载引擎适配器")

    def test_没有适配器或适配器没有这两个方法时当作没有子代理审批(self):
        self.adapters.append(Plain())
        self.assertEqual(self.listing(), {"pending": [], "approvals": [], "browsing": []})
        self.assertEqual(self.call(api.PREFIX + "/approvals")[1], {"pending": []})
        code, _ = self.call(api.PREFIX + "/approvals/decide", "POST",
                            {"operation_id": "agentask_1", "approved": True})
        self.assertEqual(code, 404)

    def test_只有清单没有决定方法时可见但不可决定(self):
        self.adapters.append(ListOnly([ask(1)]))
        self.assertEqual([x["id"] for x in self.listing()["pending"]], ["agentask_1"])
        code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                 {"operation_id": "agentask_1", "approved": True})
        self.assertEqual(code, 404)
        self.assertIn("不存在或已结束", result["error"])

    def test_适配器读清单出错不拖垮浏览器审批(self):
        class Broken:
            def agent_approvals(self):
                raise RuntimeError("boom")

            def agent_approval_decide(self, op_id, approved):
                raise AssertionError("不该走到这里")
        op = self.browser_op()
        self.adapters.extend([Broken(), FakeShepherd([ask(1)])])
        result = self.listing()
        self.assertEqual([x["id"] for x in result["pending"]], [op["id"], "agentask_1"])

    # ---- 合并 ------------------------------------------------------------
    def test_待批清单在浏览器审批之后并入子代理审批(self):
        op = self.browser_op()
        self.adapters.append(FakeShepherd([ask(2), ask(1)]))
        result = self.listing()
        self.assertEqual([x["id"] for x in result["pending"]],
                         [op["id"], "agentask_1", "agentask_2"])       # 子代理部分按创建先后
        self.assertEqual([x["id"] for x in result["approvals"]],
                         [op["id"], "agentask_1", "agentask_2"])
        mine = result["pending"][1]
        self.assertEqual(mine["kind"], "agent_tool")
        self.assertEqual(mine["parent_session_id"], "parent-1")
        self.assertEqual(mine["agent"]["engine"], "freehand")
        self.assertEqual(mine["input"], {"command": "npm test"})
        # 不带 include_resolved 时没有 approvals 键,与原来一致。
        self.assertEqual(list(self.call(api.PREFIX + "/approvals?limit=20")[1]), ["pending"])

    def test_只并入待批的子代理审批_已结束与来路不明的条目不进账本(self):
        self.adapters.append(ListOnly([
            ask(1),
            ask(2, status="queued", approval_state="approved:ui_user"),
            ask(3, status="rejected", approval_state="rejected:ui_user"),
            ask(4, id="op_looks_like_browser"),
            "not-a-dict",
        ]))
        result = self.listing()
        self.assertEqual([x["id"] for x in result["pending"]], ["agentask_1"])
        self.assertEqual([x["id"] for x in result["approvals"]], ["agentask_1"])

    def test_多个适配器的条目合并且同一条不重复(self):
        self.adapters.extend([FakeShepherd([ask(1)]), FakeShepherd([ask(1), ask(2)]), Plain()])
        self.assertEqual([x["id"] for x in self.listing()["pending"]], ["agentask_1", "agentask_2"])

    def test_limit_待批总数不超过上限(self):
        first, second = self.browser_op(1), self.browser_op(2)
        self.adapters.append(FakeShepherd([ask(1), ask(2), ask(3)]))
        pending = lambda n: [x["id"] for x in self.listing("?limit=%s" % n)["pending"]]
        self.assertEqual(pending(1), [first["id"]])
        self.assertEqual(pending(2), [first["id"], second["id"]])
        self.assertEqual(pending(3), [first["id"], second["id"], "agentask_1"])
        self.assertEqual(pending(20), [first["id"], second["id"],
                                       "agentask_1", "agentask_2", "agentask_3"])
        code, _ = self.call(api.PREFIX + "/approvals?limit=abc")
        self.assertEqual(code, 400)

    def test_limit_界面清单满了让出的是最早的历史而不是待批的子代理审批(self):
        ops = [self.browser_op(n) for n in (1, 2, 3)]
        for op in ops:
            self.rt.approve(op["id"], True, "ui_user")
        self.adapters.append(FakeShepherd([ask(1), ask(2)]))
        ids = lambda n: [x["id"] for x in self.listing("?include_resolved=1&limit=%s" % n)["approvals"]]
        self.assertEqual(ids(200), [op["id"] for op in ops] + ["agentask_1", "agentask_2"])
        self.assertEqual(ids(3), [ops[2]["id"], "agentask_1", "agentask_2"])
        self.assertEqual(ids(2), ["agentask_1", "agentask_2"])
        self.assertEqual(ids(1), ["agentask_1"])

    # ---- 分流 ------------------------------------------------------------
    def test_agentask_走适配器_允许与拒绝(self):
        fake = FakeShepherd([ask(1), ask(2)])
        self.adapters.extend([Plain(), fake])
        code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                 {"operation_id": "agentask_1", "approved": True,
                                  "anchor": {"turn_id": "m", "turn_seq": 3}})
        self.assertEqual(code, 200, result)
        self.assertEqual((result["id"], result["status"], result["approval_state"]),
                         ("agentask_1", "queued", "approved:ui_user"))
        self.assertEqual(result["kind"], "agent_tool")
        code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                 {"operation_id": "agentask_2", "approved": False})
        self.assertEqual((code, result["status"], result["approval_state"]),
                         (200, "rejected", "rejected:ui_user"))
        self.assertEqual(fake.decided, [("agentask_1", True), ("agentask_2", False)])
        # 决定后不再留在账本里:记录在子会话自己的历史中。
        self.assertEqual(self.listing(), {"pending": [], "approvals": [], "browsing": []})
        with self.rt._lock:
            count = self.rt.db.execute("SELECT COUNT(*) c FROM operations").fetchone()["c"]
        self.assertEqual(count, 0, "子代理审批不写 operations 表")

    def test_approved_按布尔取值(self):
        fake = FakeShepherd([ask(1)])
        self.adapters.append(fake)
        self.call(api.PREFIX + "/approvals/decide", "POST", {"operation_id": "agentask_1"})
        self.assertEqual(fake.decided, [("agentask_1", False)])     # 缺省不是放行

    def test_多个适配器时交给持有这一条的那个(self):
        first, second = FakeShepherd([ask(1)]), FakeShepherd([ask(2)])
        self.adapters.extend([first, second])
        code, _ = self.call(api.PREFIX + "/approvals/decide", "POST",
                            {"operation_id": "agentask_2", "approved": True})
        self.assertEqual(code, 200)
        self.assertEqual((first.decided, second.decided), ([], [("agentask_2", True)]))

    def test_其余编号照旧走浏览器审批(self):
        op = self.browser_op()
        fake = FakeShepherd([ask(1)])
        self.adapters.append(fake)
        code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                 {"operation_id": op["id"], "approved": True,
                                  "anchor": {"turn_id": "msg-2", "turn_seq": 2,
                                             "after_part_id": "p", "after_part_index": 1}})
        self.assertEqual(code, 200, result)
        self.assertEqual((result["status"], result["approval_state"]), ("queued", "approved:ui_user"))
        self.assertEqual(result["turn_id"], "msg-2")
        self.assertEqual(fake.decided, [])
        result = self.listing()
        self.assertEqual([x["id"] for x in result["pending"]], ["agentask_1"])
        self.assertEqual([x["id"] for x in result["approvals"]], [op["id"], "agentask_1"])
        # 浏览器审批的错误码不变。
        self.assertEqual(self.call(api.PREFIX + "/approvals/decide", "POST",
                                   {"operation_id": op["id"], "approved": True})[0], 409)
        self.assertEqual(self.call(api.PREFIX + "/approvals/decide", "POST",
                                   {"operation_id": "missing", "approved": True})[0], 404)

    # ---- 错误 ------------------------------------------------------------
    def test_不存在的编号返回404与中文说明(self):
        fake = FakeShepherd([ask(1)])
        self.adapters.append(fake)
        code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                 {"operation_id": "agentask_missing", "approved": True})
        self.assertEqual((code, result), (404, {"error": "这条审批不存在或已结束"}))
        self.assertEqual(fake.decided, [])

    def test_清单与决定之间结束了返回409而不是参数非法(self):
        for error in (KeyError("gone"), ValueError("already resolved"), RuntimeError("closed")):
            class Racing(FakeShepherd):
                def agent_approval_decide(self, op_id, approved, _error=error):
                    raise _error
            self.adapters[:] = [Racing([ask(1)])]
            code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                     {"operation_id": "agentask_1", "approved": True})
            self.assertEqual((code, result), (409, {"error": "这条审批已经结束，无法再处理"}), error)

    # ---- 权限 ------------------------------------------------------------
    def test_可信审批界面校验对新路径同样生效(self):
        fake = FakeShepherd([ask(1)])
        self.adapters.append(fake)
        body = {"operation_id": "agentask_1", "approved": True}
        for token in ("", "wrong-token"):
            code, result = self.call(api.PREFIX + "/approvals/decide", "POST", body, token=token)
            self.assertEqual(code, 403, result)
            code, result = self.call(api.PREFIX + "/approvals?include_resolved=1", token=token)
            self.assertEqual(code, 403, result)
            self.assertNotIn("pending", result)
        self.assertEqual(fake.decided, [])
        self.assertIn("agentask_1", fake.rows)

    def test_浏览器端必须是同源且已登录的审批界面(self):
        """没有宿主令牌时走 require_browser:缺审批头、跨站、没有登录 Cookie 都被拒。"""
        import remote_auth
        fake = FakeShepherd([ask(1)])
        self.adapters.append(fake)

        def decide(headers):
            h = Handler({"operation_id": "agentask_1", "approved": True})
            h.headers.update(headers)
            api.handle(h, api.PREFIX + "/approvals/decide", "", "POST")
            return h.code

        good = {"X-Desk-Approval-UI": "1", "Host": "127.0.0.1:7777",
                "Origin": "http://127.0.0.1:7777", "Sec-Fetch-Site": "same-origin",
                "Cookie": "%s=%s" % (remote_auth.COOKIE, "cookie-secret")}
        with mock.patch.object(remote_auth, "token", lambda: "cookie-secret"):
            self.assertEqual(decide({k: v for k, v in good.items() if k != "X-Desk-Approval-UI"}), 403)
            self.assertEqual(decide(dict(good, Origin="http://evil.example")), 403)
            self.assertEqual(decide(dict(good, Cookie="%s=nope" % remote_auth.COOKIE)), 403)
            self.assertEqual(fake.decided, [])
            self.assertEqual(decide(good), 200)
        self.assertEqual(fake.decided, [("agentask_1", True)])

    def test_查看后延长等待只要求同源且不返回账本(self):
        """桌面主页面没有审批 Cookie,原生桥又只认固定几种动作;这条只放宽一次等待时间。"""
        op = self.browser_op(1)
        good = {"X-Desk-Approval-UI": "1", "Host": "127.0.0.1:7777",
                "Origin": "http://127.0.0.1:7777", "Sec-Fetch-Site": "same-origin"}

        def viewed(headers):
            h = Handler({"operation_id": op["id"]})
            h.headers.update(headers)
            api.handle(h, api.PREFIX + "/approvals/viewed", "", "POST")
            return h.code, h.result

        before = self.rt.pending_all()[0]["approval_expires_at"]
        for bad in ({}, dict(good, Origin="http://evil.example"), dict(good, **{"Sec-Fetch-Site": "cross-site"})):
            self.assertEqual(viewed(bad)[0], 403)
        self.assertEqual(self.rt.pending_all()[0]["approval_expires_at"], before)
        code, result = viewed(good)
        self.assertEqual((code, list(result)), (200, ["approval_expires_at"]))
        self.assertGreater(result["approval_expires_at"], before)
        self.assertEqual(self.rt.pending_all()[0]["approval_state"], "pending")

    def test_带票据时拒绝_子代理审批不支持飞书深链(self):
        fake = FakeShepherd([ask(1)])
        self.adapters.append(fake)
        for token in (TOKEN, ""):
            code, result = self.call(api.PREFIX + "/approvals/decide", "POST",
                                     {"operation_id": "agentask_1", "approved": True,
                                      "ticket": "any-ticket"}, token=token)
            self.assertEqual(code, 400, result)
            self.assertIn("不支持通过链接处理", result["error"])
        code, result = self.call(api.PREFIX + "/approvals/ticket", "POST",
                                 {"operation_id": "agentask_1", "ticket": "any-ticket"}, token="")
        self.assertEqual(code, 403, result)
        self.assertEqual(fake.decided, [])
        self.assertIn("agentask_1", fake.rows)

    def test_浏览器审批的票据路径不受影响(self):
        op = self.browser_op()
        self.adapters.append(FakeShepherd([ask(1)]))
        code, _ = self.call(api.PREFIX + "/approvals/decide", "POST",
                            {"operation_id": op["id"], "approved": True, "ticket": "wrong"}, token="")
        self.assertEqual(code, 403)
        self.assertEqual(self.rt.get_operation(op["id"])["status"], "waiting_user")


class 源码约束(unittest.TestCase):
    SRC = open(os.path.join(LIB, "app_control", "api.py"), encoding="utf-8").read()

    def test_不在模块顶层导入引擎适配器(self):
        head = self.SRC[:self.SRC.index("def owns(")]
        self.assertNotIn("engine_adapters", head)
        self.assertNotIn("ui_contract", self.SRC)

    def test_新路径先过审批界面校验再决定(self):
        seg = self.SRC[self.SRC.index('if path == PREFIX + "/approvals/decide"'):
                       self.SRC.index('if path == PREFIX + "/approvals/clear"')]
        self.assertLess(seg.index("_approval_ui(h)"), seg.index("_agent_decide("))
        self.assertEqual(seg.count("_approval_ui(h)"), 2)


if __name__ == "__main__":
    unittest.main()
