"""子代理(由 Shepherd 调度的一次性子运行)的工具审批在前端的三处落点。

1. 全局审批提醒(app-approval.js):账本项 kind 为 agent_tool 时,标题、参数摘要、上下文行与
   完成回执说的是子代理,而不是浏览器页面;它不画进任何会话的主线过程。
2. 代理按钮与菜单(app-chat-tasksbar.js):这段会话派出去的代理正等着批准时说出来。
3. 子代理只读视图:子会话消息里的审批记录画成与主会话相同的回执,待批的不带按钮。

两份脚本整份载入 Node,DOM 用下面那套最小替身。这里验证的是脚本逻辑与文案,不是真实窗口里
的排版与观感。
"""
import json
import os
import re
import shutil
import subprocess
import unittest

from frontend_i18n_js import NODE_PRELUDE

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FRONTEND = os.path.join(ROOT, "frontend")


def read(name):
    return open(os.path.join(FRONTEND, name), encoding="utf-8").read()


APPROVAL = read("app-approval.js")
TASKSBAR = read("app-chat-tasksbar.js")


def fn(name, source):
    i = source.index("function " + name + "(")
    return source[i:source.index("\n}\n", i) + 3]


def const(name, source):
    return re.search(r"^const %s = [\s\S]*?;\n" % name, source, re.M).group(0)


# 主会话里真实的取参与文案函数:子代理这两处复用它们,测试也用真的,不另写一份期望。
SHARED = "\n".join([
    const("HS_TOOL_LABELS", read("app-chat-tools.js")),
    fn("hsToolLabel", read("app-chat-tools.js")),
    fn("hsEsc", read("app-chat-tools.js")),
    fn("hsEllipsis", read("app-chat-detail.js")),
    fn("hsToolArg", read("app-chat-detail.js")),
    fn("hsApprovalLabel", read("app-chat-overlays.js")),
])

HARNESS = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm'), fs = require('node:fs');
globalThis.window = globalThis;
window.addEventListener = () => {};
globalThis.setInterval = () => 1; globalThis.clearInterval = () => {};
globalThis.setTimeout = () => 0; globalThis.clearTimeout = () => {};
globalThis.requestAnimationFrame = (cb) => { cb(); return 0; };
globalThis.cancelAnimationFrame = () => {};

class El {
  constructor(tag) {
    this.tag = tag; this.children = []; this.parentNode = null; this._cls = new Set();
    this._html = ""; this._text = ""; this.hidden = false; this.attrs = {}; this.dataset = {};
    this.style = { setProperty() {} }; this.isConnected = true; this.id = "";
    this.scrollTop = 0; this.scrollHeight = 0; this.clientHeight = 0; this.offsetParent = {};
  }
  get className() { return [...this._cls].join(" "); }
  set className(v) { this._cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get classList() {
    const c = this._cls;
    return { add: (...a) => a.forEach((x) => c.add(x)), remove: (...a) => a.forEach((x) => c.delete(x)),
      contains: (x) => c.has(x),
      toggle: (x, on) => { const want = on === undefined ? !c.has(x) : !!on; if (want) c.add(x); else c.delete(x); return want; } };
  }
  get innerHTML() { return this._html; }
  set innerHTML(html) {
    this._html = String(html); this.children = []; this._text = "";
    const stack = [this];
    const re = /<(\/)?([a-zA-Z0-9]+)((?:"[^"]*"|[^>])*)>|([^<]+)/g;
    let m;
    while ((m = re.exec(this._html))) {
      const top = stack[stack.length - 1];
      if (m[4] !== undefined) { top._text += m[4]; continue; }
      if (m[1]) { if (stack.length > 1) stack.pop(); continue; }
      const el = new El(m[2].toLowerCase());
      const cls = /class="([^"]*)"/.exec(m[3]); if (cls) el.className = cls[1];
      if (/(^|\s)hidden(\s|$)/.test(m[3].replace(/"[^"]*"/g, ""))) el.hidden = true;
      el.parentNode = top; top.children.push(el);
      if (!/\/\s*$/.test(m[3]) && !["path", "br", "img", "input"].includes(el.tag)) stack.push(el);
    }
  }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  set textContent(v) { this._text = String(v); this.children = []; this._html = ""; }
  appendChild(n) { n.remove(); n.parentNode = this; this.children.push(n); return n; }
  insertBefore(n, ref) {
    n.remove(); n.parentNode = this;
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i < 0) this.children.push(n); else this.children.splice(i, 0, n);
    return n;
  }
  remove() {
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i >= 0) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }
  get firstChild() { return this.children[0] || null; }
  all() { return this.children.flatMap((c) => [c, ...c.all()]); }
  // 只认每段选择器的最后一个记号(.类名 或 标签名),够这两份脚本用。
  querySelectorAll(sel) {
    const last = String(sel).split(",").map((s) => s.trim().split(/\s+/).pop());
    return this.all().filter((el) => last.some((t) => t[0] === "." ? el._cls.has(t.slice(1))
      : t[0] === "#" ? el.id === t.slice(1) : el.tag === t));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  contains(n) { return n === this || this.all().includes(n); }
  closest() { return null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 300, height: 40, bottom: 40 }; }
  getClientRects() { return [1]; }
  scrollIntoView() {}
  focus() {}
}
const body = new El("body");
globalThis.document = { documentElement: {}, hidden: false, body, activeElement: null,
  createElement: (tag) => new El(tag),
  querySelectorAll: (sel) => body.querySelectorAll(sel),
  querySelector: (sel) => body.querySelector(sel),
  getElementById: (id) => body.all().find((el) => el.id === id) || null };
globalThis.localStorage = { getItem() { return null; }, setItem() {} };

const HS_ICONS = { lock: "<svg>lock</svg>", unlock: "<svg>unlock</svg>" };
const md = { render: (s) => "<p>" + String(s) + "</p>" };
const _hsViews = new Map();
const pages = [];
const apiCalls = [];
let apiReply = () => [];
function api(url, opts) { apiCalls.push({ url, opts }); return Promise.resolve(apiReply(url, opts)); }
function _termListedTitle(sid) { return ({ adp_parent: "发版检查", adp_other: "别的会话" })[sid] || ""; }
function hsHidden(v) { return !!v.hiddenNow; }
function hsClock() { return "1m34s"; }
function hsSetText(el, text) { el.textContent = text; }
function hsStTxt(el, label, tail) { el.textContent = label + (tail || ""); }
function hsSetScrollBottom() {}
function hsIsOpenaiReasoningTurn() { return false; }
function hsIsSummaryTitlesOnly() { return false; }
function hsStepDetailMount() { return false; }
function isMobileView() { return false; }
const procCalls = [];
function hsProcHost(t) { procCalls.push("host"); return t.body; }
function hsProcPlace(t, el) { procCalls.push("place"); t.body.appendChild(el); }
function hsProcReveal() { procCalls.push("reveal"); }
function hsPaintTool(v, part, host) {
  part.el = new El("div");
  part.el.className = "hs-step";
  part.el.innerHTML = '<div class="hs-step-h"></div>';
  part.el.querySelector(".hs-step-h").onclick = () => {};
  host.appendChild(part.el);
}
let menuItems = null;
function openCtxMenu(x, y, items) { menuItems = items; }
SHARED
for (const f of FILES) vm.runInThisContext(fs.readFileSync(f, 'utf8'), { filename: f });

const NOW = Date.now();
function agentOp(extra) {
  return Object.assign({ id: "agentask_r1", kind: "agent_tool", name: "bash",
    intent: "", input: { command: "npm test" }, status: "waiting_user", approval_state: "pending",
    session_id: "adp_child", parent_session_id: "adp_parent",
    agent: { run_id: "run_1", label: "跑一遍单元测试\n然后汇报失败项", engine: "freehand", model: "m" },
    created_at: NOW / 1000 - 5, updated_at: NOW / 1000 - 5 }, extra || {});
}
function browserOp(extra) {
  return Object.assign({ id: "op_b1", kind: "action", name: "click", app_id: "browser",
    intent: "", input: { node_id: "5:n2" }, status: "waiting_user", approval_state: "pending",
    session_id: "adp_parent", page_title: "值班表", created_at: NOW / 1000 - 9,
    updated_at: NOW / 1000 - 9 }, extra || {});
}
function row(extra) {
  return Object.assign({ id: "run_1", engine: "freehand", kind: "dispatch", task: "跑一遍单元测试",
    last: "调用 bash", started: NOW - 94000, updated: NOW - 2000, ended: 0, status: "running",
    outcome: "", phase: "", size: 100 }, extra || {});
}
function view(sid) {
  const el = new El("div");
  el.innerHTML = '<div class="hs-wrap"></div><span class="hs-agent" hidden><i class="hs-ag-d"></i>'
    + '<span class="hs-agent-t"></span></span>';
  const v = { sid, busy: false, statusT0: 0, turns: [], agents: [], el };
  _hsViews.set(sid, v);
  return v;
}
"""

FILES = [os.path.join(FRONTEND, "app-chat-tasksbar.js"), os.path.join(FRONTEND, "app-approval.js")]


@unittest.skipUnless(shutil.which("node"), "需要 node 跑前端脚本")
class NodeCase(unittest.TestCase):
    def run_js(self, body):
        code = (NODE_PRELUDE + HARNESS.replace("SHARED", SHARED).replace("FILES", json.dumps(FILES))
                + "\n(async () => {\n" + body + "\n})().catch((e) => { console.error(e); process.exit(1); });\n")
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60,
                             encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        return out.stdout.strip()


class 审批提醒里的子代理条目(NodeCase):
    def test_标题优先用问句_没有问句时说明请求执行哪个工具(self):
        self.run_js("""
assert.equal(_apprTitle(agentOp({ intent: "是否允许运行 npm test？" })), "是否允许运行 npm test？");
assert.equal(_apprTitle(agentOp()), "请求执行 Bash");
assert.equal(_apprTitle(agentOp({ name: "write" })), "请求执行 Write");
assert.equal(_apprTitle(agentOp({ name: "" })), "请求执行工具");
assert.ok(!_apprTitle(agentOp()).includes("agent_tool"), "不能把内部 kind 露给用户");
""")

    def test_参数摘要_命令显示命令_写改文件显示路径_过长截断(self):
        self.run_js("""
assert.equal(_apprInputText(agentOp()), "npm test");
assert.equal(_apprInputText(agentOp({ name: "write", input: { file_path: "/tmp/a.txt", content: "x".repeat(900) } })),
  "/tmp/a.txt");
assert.equal(_apprInputText(agentOp({ name: "edit", input: { path: "src/app.py", old: "a", new: "b" } })), "src/app.py");
// 标题用了问句时,摘要前补上工具名,人仍看得到执行的是什么。
assert.equal(_apprInputText(agentOp({ intent: "是否允许？" })), "请求执行 Bash · npm test");
const long = _apprInputText(agentOp({ input: { command: "echo " + "y".repeat(2000) } }));
assert.equal(long.length, 300);
assert.ok(long.endsWith("…") && long.startsWith("echo yyy"));
// 多行命令压成一行,不靠换行把后半段藏到卡片外。
assert.equal(_apprInputText(agentOp({ input: { command: "cd a\\n  rm -rf b" } })), "cd a rm -rf b");
assert.equal(_apprInputText(agentOp({ input: {} })), "请求执行 Bash");
assert.equal(_apprInputText(agentOp({ input: null })), "请求执行 Bash");
""")

    def test_上下文行_子代理任务首行与父会话名称(self):
        self.run_js("""
assert.equal(_apprContext(agentOp()), "子代理：跑一遍单元测试 · 用途：发版检查");
// 用途取父会话,不是隐藏的子会话:子会话没有名称,只会显示成一段 id。
assert.ok(!_apprContext(agentOp()).includes("adp_chil"));
assert.equal(_apprContext(agentOp({ agent: {} })), "来自子代理 · 用途：发版检查");
assert.equal(_apprContext(agentOp({ agent: null, parent_session_id: "" })), "来自子代理");
const clipped = _apprContext(agentOp({ agent: { label: "任".repeat(100) } }));
assert.ok(clipped.startsWith("子代理：" + "任".repeat(39) + "…"), clipped);
""")

    def test_浏览器审批的文案不变(self):
        self.run_js("""
assert.equal(_apprTitle(browserOp()), "点击页面元素");
assert.equal(_apprTitle(browserOp({ intent: "提交值班安排" })), "提交值班安排");
assert.equal(_apprContext(browserOp()), "范围：值班表 · 用途：发版检查");
assert.equal(_apprInputText(browserOp()), "节点 5:n2");
assert.equal(_apprInputText(browserOp({ intent: "提交值班安排" })), "点击页面元素 · 节点 5:n2");
""")

    def test_信息卡条目显示标题_上下文_摘要与按钮(self):
        self.run_js("""
const op = agentOp();
_apprItems.set(op.id, op);
const el = _apprNode(op);
assert.equal(el.querySelector(".appr-title").textContent, "请求执行 Bash");
assert.equal(el.querySelector(".appr-sub").textContent, "子代理：跑一遍单元测试 · 用途：发版检查");
assert.equal(el.querySelector(".appr-what").textContent, "npm test");
assert.equal(el.querySelector(".appr-actions").hidden, false);
assert.ok(el.querySelector(".appr-allow") && el.querySelector(".appr-reject"));
Object.assign(op, { status: "queued", approval_state: "approved:ui_user" });
_apprNodePaint(el, op);
assert.equal(el.querySelector(".appr-actions").hidden, true);
assert.equal(el.querySelector(".appr-state").textContent, "已允许");
assert.ok(el.querySelector(".appr-glyph").innerHTML.includes("unlock"));
""")

    def test_右上通知卡标明来自子代理_且巡检不重复写DOM(self):
        self.run_js("""
const op = agentOp();
_apprItems.set(op.id, op);
apprSync();                       // 没有可见的信息卡:进右上通知
const notice = document.getElementById("appr-notice");
const card = notice.querySelector(".appr-notice-card");
assert.equal(notice.hidden, false);
assert.equal(card.dataset.op, op.id);
assert.equal(card.querySelector(".hs-t1").textContent, "请求执行 Bash");
assert.equal(card.querySelector(".hs-t2").textContent, "npm test");
const t3 = card.querySelector(".hs-t3");
assert.equal(t3.hidden, false);
assert.equal(t3.textContent, "子代理：跑一遍单元测试 · 用途：发版检查");
assert.equal(card.querySelector(".hs-acts").hidden, false);
// 每秒一次的巡检:内容没变时第三行不再被写。
let writes = 0;
let text = t3._text;
Object.defineProperty(t3, "_text", { get: () => text, set: (v) => { writes++; text = v; } });
_apprRehostNow(); _apprRehostNow();
assert.equal(writes, 0);
// 轮到浏览器审批时这一行收回去,不把上一条的子代理说明留在别人的卡片上。
_apprItems.clear();
const b = browserOp();
_apprItems.set(b.id, b);
apprSync();
assert.equal(card.dataset.op, b.id);
assert.equal(t3.hidden, false);
assert.equal(t3.textContent, "需要你的确认");
""")

    def test_完成回执按刚处理完的是谁来说(self):
        out = self.run_js("""
const texts = [];
function settle(ops) {
  _apprItems.clear();
  for (const id of [..._apprNodes.keys()]) { _apprNodes.get(id).remove(); _apprNodes.delete(id); }
  ops.forEach((op) => _apprItems.set(op.id, op));
  apprSync();
}
function doneLine() {
  const notice = document.getElementById("appr-notice");
  const done = notice.querySelector(".appr-notice-done");
  return done.hidden ? "" : done.querySelector("b").textContent + "|" + done.querySelector("span").textContent;
}
settle([agentOp()]); assert.equal(doneLine(), "");
settle([]); texts.push(doneLine());
settle([browserOp()]); assert.equal(doneLine(), "");
settle([]); texts.push(doneLine());
// 两类并存:先处理浏览器那条,最后剩下并处理的是子代理。
settle([browserOp(), agentOp()]); settle([agentOp()]); settle([]); texts.push(doneLine());
// 反过来:最后处理的是浏览器。
settle([browserOp(), agentOp()]); settle([browserOp()]); settle([]); texts.push(doneLine());
console.log(JSON.stringify(texts));
""")
        self.assertEqual(json.loads(out), [
            "审批已处理|子代理可以继续执行",
            "审批已处理|浏览器可以继续执行",
            "审批已处理|子代理可以继续执行",
            "审批已处理|浏览器可以继续执行",
        ])

    def test_不画进任何会话的主线过程_父会话与子会话开着也不画(self):
        self.run_js("""
function open(sid) {
  const v = view(sid);
  v.turns = [{ msgId: "m1", seq: 1, uat: 1, parts: new Map(), body: new El("div") }];
  return v;
}
const parent = open("adp_parent"), child = open("adp_child");
const op = agentOp({ turn_id: "m1", turn_seq: 1 });
_apprItems.set(op.id, op);
apprOpen(op);
apprSync();
apprRenderView(parent); apprRenderView(child);
assert.equal(_apprCards.size, 0);
assert.deepEqual(procCalls, []);
assert.equal(parent.turns[0].body.children.length, 0);
assert.equal(child.turns[0].body.children.length, 0);
// 决定之后同样不落回执到主线。
Object.assign(op, { status: "queued", approval_state: "approved:ui_user" });
apprSync();
assert.equal(_apprCards.size, 0);
// 浏览器审批照旧画进发起它的那一页。
const b = browserOp({ turn_id: "m1", turn_seq: 1 });
_apprItems.set(b.id, b);
apprOpen(b);
assert.equal(_apprCards.size, 1);
assert.equal(parent.turns[0].body.children.length, 1);
assert.equal(child.turns[0].body.children.length, 0);
""")

    def test_新来的子代理审批成为当前项_排序与下一项对两类一视同仁(self):
        self.run_js("""
const b = browserOp(), a = agentOp();
_apprItems.set(b.id, b);
apprSync();
assert.equal(_apprOpenId, b.id);
_apprItems.set(a.id, a);
apprSync();
assert.ok(_apprSeen.has(a.id));
assert.equal(_apprOpenId, a.id);                       // 新来的那条自动成为当前项
assert.deepEqual(_apprSortedIds(), [b.id, a.id]);      // 待批先到先处理
const notice = document.getElementById("appr-notice");
const next = notice.querySelector(".appr-notice-next");
assert.equal(next.hidden, false);
assert.equal(next.textContent, "查看下一项 · 2/2");
next.onclick();
assert.equal(_apprOpenId, b.id);
assert.equal(notice.querySelector(".appr-notice-card").dataset.op, b.id);
next.onclick();
assert.equal(notice.querySelector(".appr-notice-card").dataset.op, a.id);
""")

    def test_决定走同一条路_浏览器端与原生桥都不带主线锚点(self):
        self.run_js("""
view("adp_parent").turns = [{ msgId: "m1", seq: 1, uat: 1, parts: new Map(), body: new El("div") }];
const op = agentOp();
_apprItems.set(op.id, op);
apprSync();
apiReply = (url) => /\/agents$/.test(url) ? []
  : Object.assign({}, op, { status: "queued", approval_state: "approved:ui_user" });
await apprDecide(op.id, true);
const decides = () => apiCalls.filter((c) => c.url === "/workbench/app-control/approvals/decide");
assert.equal(decides().length, 1);
assert.equal(decides()[0].opts.headers["X-Desk-Approval-UI"], "1");
assert.deepEqual(JSON.parse(decides()[0].opts.body), { operation_id: op.id, approved: true });
assert.ok(!apiCalls.some((c) => c.url.includes("/permission")), "不走会话自己的权限回执接口");
assert.equal(_apprItems.get(op.id).approval_state, "approved:ui_user");
assert.equal(_apprPending(_apprItems.get(op.id)), false);
assert.equal(_apprNodes.get(op.id).querySelector(".appr-state").textContent, "已允许");
const done = document.getElementById("appr-notice").querySelector(".appr-notice-done");
assert.equal(done.hidden, false);
assert.equal(done.querySelector("span").textContent, "子代理可以继续执行");

// 原生壳:同一个 decide 动作,只是经固定能力桥代发。
const sent = [];
window.webkit = { messageHandlers: { approvalControl: { postMessage(m) {
  sent.push(m);
  window.__approvalNativeResult({ requestId: m.requestId,
    result: Object.assign({}, op2, { status: "rejected", approval_state: "rejected:ui_user" }) });
} } } };
const op2 = agentOp({ id: "agentask_r2" });
_apprItems.set(op2.id, op2);
apprSync();
await apprDecide(op2.id, false);
assert.equal(sent.length, 1);
assert.equal(sent[0].action, "decide");
assert.equal(sent[0].operationId, "agentask_r2");
assert.equal(sent[0].approved, false);
assert.ok(!("anchor" in sent[0]));
assert.equal(decides().length, 1, "有原生桥时不再走浏览器请求");
assert.equal(_apprNodes.get(op2.id).querySelector(".appr-state").textContent, "已拒绝");
""")

    def test_提交失败回滚成待批(self):
        self.run_js("""
const op = agentOp();
_apprItems.set(op.id, op);
apprSync();
apiReply = () => { throw new Error("这条审批已经结束，无法再处理"); };
await apprDecide(op.id, true);
assert.equal(_apprPending(_apprItems.get(op.id)), true);
const state = _apprNodes.get(op.id).querySelector(".appr-state");
assert.equal(state.textContent, "提交失败");
assert.ok(state.title.includes("已经结束"));
""")


class 代理按钮与菜单(NodeCase):
    def test_只认本会话派出的待批子代理审批(self):
        self.run_js("""
const v = view("adp_parent");
_apprItems.set("a", agentOp());
_apprItems.set("b", agentOp({ id: "agentask_r2", parent_session_id: "adp_other", agent: { run_id: "run_2" }, session_id: "c2" }));
_apprItems.set("c", agentOp({ id: "agentask_r3", status: "queued", approval_state: "approved:ui_user", agent: { run_id: "run_3" }, session_id: "c3" }));
_apprItems.set("d", browserOp());
const asks = hsAgentAsksRead(v);
assert.deepEqual([...asks.keys()].sort(), ["adp_child", "run_1"]);
assert.equal(asks.get("run_1").id, "agentask_r1");
assert.equal(hsAgentAsksRead({ sid: "" }).size, 0);
assert.equal(hsAgentAsksRead(view("adp_none")).size, 0);
// 后端名单行的 id 是 row_id(shepherd:agent:<运行号>),不是裸运行号。
_apprItems.set("e", agentOp({ id: "agentask_r5", session_id: "c5",
  agent: { run_id: "run_5", row_id: "shepherd:agent:run_5" } }));
assert.equal(hsAgentAsksRead(v).get("shepherd:agent:run_5").id, "agentask_r5");
""")

    def test_freehand子运行在按钮_菜单_面板头里正常显示(self):
        self.run_js("""
const v = view("adp_parent");
apiReply = () => [row()];
await hsAgentsSync(v);
const btn = v.el.querySelector(".hs-agent");
assert.equal(btn.hidden, false);
assert.equal(btn.querySelector(".hs-agent-t").textContent, "1 个代理运行中");
assert.ok(btn.classList.contains("run"));
hsAgentPick(v, btn);
assert.equal(menuItems.length, 2);
assert.equal(menuItems[1].label, "跑一遍单元测试");
assert.equal(menuItems[1].dot, "run");
assert.equal(menuItems[1].value, "处理中 1m34s");
// 收场后报收场方式与时长。
apiReply = () => [row({ status: "done", outcome: "", ended: NOW })];
v.statusT0 = NOW - 200000;                          // 已交回的只列本回合派出去的
v.agentOpen = "run_1";                              // 面板开着时入口留着
await hsAgentsSync(v);
hsAgentPick(v, btn);
assert.equal(menuItems[1].dot, "done");
assert.equal(menuItems[1].value, "执行完成 1m34s");
""")

    def test_有待批时按钮与菜单行说等待你批准(self):
        out = self.run_js("""
const v = view("adp_parent");
const other = view("adp_other");
_apprItems.set("agentask_r1", agentOp());
// 安静了十分钟也不能报「无响应」:它在等人。
apiReply = () => [row({ updated: NOW - 600000 }), row({ id: "run_9", task: "另一个", started: NOW - 1000 })];
await hsAgentsSync(v);
await hsAgentsSync(other);
const label = (x) => x.el.querySelector(".hs-agent").querySelector(".hs-agent-t").textContent;
const btn = v.el.querySelector(".hs-agent");
hsAgentPick(v, btn);
const zh = { btn: label(v), other: label(other), rows: menuItems.map((x) => [x.label, x.dot, x.value]),
  state: hsAgentState(v, v.agents[0]) };
// 面板头
v.agentOpen = "run_1"; v.agentCurrent = v.agents[0];
const host = new El("div");
host.className = "hs-agview";
host.innerHTML = '<i class="rp-dot"></i><span class="hs-agv-st"></span>';
v.el.appendChild(host);
hsAgentHead(v, v.agents[0]);
zh.head = host.querySelector(".hs-agv-st").textContent;
zh.dot = host.querySelector(".rp-dot").className;
// 名单行的 id 若是子会话号也认。
const bySession = view("adp_p2");
_apprItems.set("agentask_s", agentOp({ id: "agentask_s", parent_session_id: "adp_p2", session_id: "child_2", agent: {} }));
apiReply = () => [row({ id: "child_2" })];
await hsAgentsSync(bySession);
zh.bySession = hsAgentState(bySession, bySession.agents[0]).note;
// 批完之后恢复原状。
_apprItems.clear();
apiReply = () => [row()];
await hsAgentsSync(v);
zh.after = label(v);
zh.afterState = hsAgentState(v, v.agents[0]);
DeskI18n.setLocale("en");
_apprItems.set("agentask_r1", agentOp());
await hsAgentsSync(v);
console.log(JSON.stringify({ zh, en: { btn: label(v), note: hsAgentState(v, v.agents[0]).note } }));
""")
        got = json.loads(out)
        zh = got["zh"]
        self.assertEqual(zh["btn"], "等待你批准")
        self.assertEqual(zh["other"], "2 个代理运行中")       # 别的会话不受影响
        self.assertEqual(zh["rows"][1], ["跑一遍单元测试", "run", "等待你批准 1m34s"])
        self.assertEqual(zh["rows"][2], ["另一个", "run", "处理中 1m34s"])
        self.assertEqual(zh["state"], {"dot": "run", "note": "等待你批准"})
        self.assertTrue(zh["head"].startswith("等待你批准 · "), zh["head"])
        self.assertEqual(zh["dot"], "rp-dot rp-dot-run")
        self.assertEqual(zh["bySession"], "等待你批准")
        self.assertEqual(zh["after"], "1 个代理运行中")
        self.assertEqual(zh["afterState"], {"dot": "run", "note": ""})
        self.assertEqual(got["en"], {"btn": "Waiting for your approval", "note": "Waiting for your approval"})

    def test_账本变化才重取名单_藏着的页面不取(self):
        self.run_js("""
const v = view("adp_parent"), idle = view("adp_idle"), hid = view("adp_hidden");
hid.hiddenNow = true;
apiReply = () => [row()];
const count = () => apiCalls.filter((c) => /\\/agents$/.test(c.url)).length;
apprSync();                                  // 没有子代理审批:谁都不取
assert.equal(count(), 0);
_apprItems.set("agentask_r1", agentOp());
_apprItems.set("agentask_h", agentOp({ id: "agentask_h", parent_session_id: "adp_hidden" }));
apprSync();
assert.equal(count(), 1);
assert.ok(apiCalls[0].url.includes("adp_parent"));
apprSync(); apprSync();                      // 同一批待批:五秒一轮的轮询不重复取
assert.equal(count(), 1);
await Promise.resolve(); await Promise.resolve();
assert.equal(v.el.querySelector(".hs-agent-t").textContent, "等待你批准");
_apprItems.delete("agentask_r1");            // 批完:再取一次,把文字换回去
apprSync();
assert.equal(count(), 2);
assert.equal(hid.agentAsks.size > 0, true);  // 藏着的页面只记下,露面时自己会同步
""")


class 只读视图里的审批记录(NodeCase):
    MESSAGES = [
        {"info": {"role": "user"}, "parts": [{"type": "text", "text": "Task: 跑一遍单元测试"}]},
        {"info": {"role": "assistant"}, "parts": [
            {"type": "tool", "id": "t1", "tool": "read",
             "state": {"status": "completed", "input": {"file_path": "a.py"}}},
            {"type": "approval", "id": "ap1", "tool": "bash", "input": {"command": "npm test"},
             "resolution": "approved", "at": 1700000000000, "resolvedAt": 1700000005000},
            {"type": "approval", "id": "ap2", "tool": "write", "input": {"file_path": "/tmp/x"},
             "reason": "是否允许写入 /tmp/x？", "resolution": "denied"},
            {"type": "approval", "id": "ap3", "tool": "bash", "input": {"command": "rm -rf build"},
             "resolution": "timeout"},
            {"type": "approval", "id": "ap4", "tool": "bash", "input": {"command": "make"},
             "resolution": "pending"},
            {"type": "text", "text": "完成"},
        ]},
    ]

    def render(self, extra=""):
        out = self.run_js("""
const v = view("adp_parent");
const MSGS = %s;
apiReply = (url) => /\\/agents$/.test(url) ? [row()] : MSGS;
await hsAgentOpen(v, row());
const host = v.el.querySelector(".hs-agview");
const proc = host.querySelector(".hs-agv-proc");
const cards = host.querySelectorAll(".hs-agv-ask");
%s
console.log(JSON.stringify({
  order: proc.querySelector(".hs-proc-body").children.map((c) => c.className),
  cards: cards.map((c) => ({ cls: c.className, ico: c.querySelector(".hs-ico").innerHTML,
    t1: c.querySelector(".hs-t1").textContent, t2: c.querySelector(".hs-t2").textContent,
    t3: c.querySelector(".hs-t3").textContent, html: c.innerHTML,
    buttons: c.querySelectorAll("button").length + c.querySelectorAll(".hs-acts").length
      + c.querySelectorAll(".hs-pill").length + c.querySelectorAll(".hs-lnk").length })),
  open: proc.classList.contains("open"),
  status: proc.querySelector(".hs-st-t").textContent,
  result: host.querySelector(".hs-agv-result").textContent,
  extra: typeof extra === "undefined" ? null : extra,
}));
""" % (json.dumps(self.MESSAGES, ensure_ascii=False), extra))
        return json.loads(out)

    def test_画成与主会话相同的回执_待批的不带按钮(self):
        got = self.render()
        self.assertEqual(got["order"], ["hs-step hs-agv-s"] + ["hs-card hs-ask hs-agv-ask"] * 4)
        ok, denied, timeout, pending = got["cards"]
        self.assertIn("unlock", ok["ico"])
        self.assertEqual(ok["t1"], "请求执行 Bash")
        self.assertEqual(ok["t2"], "npm test")
        self.assertTrue(ok["t3"].startswith("已允许 · "), ok["t3"])
        self.assertIn("lock", denied["ico"])
        self.assertNotIn("unlock", denied["ico"])
        self.assertEqual(denied["t1"], "是否允许写入 /tmp/x？")
        self.assertEqual(denied["t2"], "/tmp/x")
        self.assertEqual(denied["t3"], "已拒绝")
        self.assertEqual(timeout["t3"], "审批已过期，操作未执行")
        self.assertEqual(pending["t1"], "请求执行 Bash")
        self.assertEqual(pending["t2"], "make")
        self.assertEqual(pending["t3"], "等待审批")
        self.assertNotIn("unlock", pending["ico"])
        for card in got["cards"]:
            self.assertEqual(card["buttons"], 0, card["html"])
            self.assertNotIn("允许</button>", card["html"])
        self.assertEqual(got["result"], "完成")
        # 审批不算步数:只有一步工具。
        self.assertEqual(got["status"], "处理中 · 1 步")

    def test_与主会话历史回执同一套字段与文案(self):
        """主会话那张卡由 hsPaintApproval 画。两处模板与取值逐项相同,只差挂载位置与类名。"""
        overlays = read("app-chat-overlays.js")
        main = fn("hsPaintApproval", overlays)
        mine = fn("hsAgentApproval", TASKSBAR)
        for same in ("'<div class=\"hs-ico\"></div><div class=\"hs-card-t\">'",
                     "'<div class=\"hs-t1\"></div><div class=\"hs-t2\"></div><div class=\"hs-t2 hs-t3\"></div></div>'",
                     "`请求执行 ${hsToolLabel(", "hsToolArg({ state: { input:", '|| "无参数"',
                     "hsApprovalLabel(", "HS_ICONS.unlock : HS_ICONS.lock",
                     '(at ? " · " + new Date(at).toLocaleString() : "")'):
            self.assertIn(same, main)
            self.assertIn(same, mine)
        self.assertNotIn("hs-acts", mine)
        self.assertNotIn("apprDecide", mine)
        self.assertNotIn("/permission", mine)

    def test_待批的那一步主动展开一次_人收起后轮询不再替他打开(self):
        got = self.render("""
const first = proc.classList.contains("open");
// 人把过程收起来。
proc.querySelector(".hs-proc-bar").onclick();
const collapsed = !proc.classList.contains("open");
await hsAgentOpen(v, v.agentCurrent);        // 轮询重画同一个子代理
const again = v.el.querySelector(".hs-agview").querySelector(".hs-agv-proc");
const extra = { first, collapsed, reopened: again.classList.contains("open") };
""")
        self.assertEqual(got["extra"], {"first": True, "collapsed": True, "reopened": False})

    def test_没有待批时过程保持折叠(self):
        resolved = json.loads(json.dumps(self.MESSAGES))
        resolved[1]["parts"] = [p for p in resolved[1]["parts"] if p.get("resolution") != "pending"]
        old = self.MESSAGES
        try:
            self.MESSAGES = resolved
            got = self.render()
        finally:
            self.MESSAGES = old
        self.assertFalse(got["open"])
        self.assertEqual(len(got["cards"]), 3)


class 文案键(unittest.TestCase):
    def test_中英文语言包都有新增键(self):
        for pack in ("app-i18n-zh.js", "app-i18n-en.js"):
            self.assertRegex(read(pack), r'"agent\.awaitingApproval": "[^"]+"', pack)
        self.assertIn('"agent.awaitingApproval": "等待你批准"', read("app-i18n-zh.js"))
        self.assertIn('"agent.awaitingApproval": "Waiting for your approval"', read("app-i18n-en.js"))

    def test_按钮与菜单的文案走语言模块(self):
        self.assertIn('DeskI18n.t("agent.awaitingApproval")', fn("hsAgentState", TASKSBAR))
        self.assertIn('DeskI18n.t("agent.awaitingApproval")',
                      TASKSBAR[TASKSBAR.index("async function hsAgentsSync("):TASKSBAR.index("function hsBashPaint(")])

    def test_审批提醒不为子代理另开决定路径(self):
        # 完整写出决定地址的只有票据那一条(子代理审批不带票据);其余经 _apprBrowser / 原生桥。
        self.assertEqual(APPROVAL.count("/workbench/app-control/approvals/decide"), 1)
        self.assertEqual(APPROVAL.count('"decide"'), 3)    # 与改动前相同:判别、原生桥、浏览器各一处
        self.assertNotIn("/permission", APPROVAL)
        self.assertNotIn("/permission", fn("hsAgentAsksSync", TASKSBAR) + fn("hsAgentAsksRead", TASKSBAR))
        self.assertIn("if (_apprIsAgent(op)) return;", fn("apprOpen", APPROVAL))


if __name__ == "__main__":
    unittest.main()
