"""iPhone 折叠屏主屏网页（PWA）折叠/展开与回前台视口恢复回归。"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from frontend_context_webkit import pytestmark as _native_webkit, webkit  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
TERM_UI = (ROOT / "frontend/app-assets-term-ui.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend/style.css").read_text(encoding="utf-8")


def _extract_mobile_viewport_fit() -> str:
    match = re.search(r"\(function mobileViewportFit\(\)\s*\{[\s\S]*?\n\}\)\(\);", TERM_UI)
    assert match, "mobileViewportFit IIFE not found in frontend/app-assets-term-ui.js"
    return match.group(0)


def _run_node(script: str) -> dict:
    assert shutil.which("node"), "node is required to execute frontend unit tests"
    iife = _extract_mobile_viewport_fit()
    harness = r"""
let now = 0, seq = 0;
const timers = new Map();
const rafs = new Map();
const winListeners = new Map();
const docListeners = new Map();
const vvListeners = new Map();
const mqListeners = new Set();
const add = (map, type, fn) => {
  if (!map.has(type)) map.set(type, []);
  map.get(type).push(fn);
};
const fire = (map, type, ev) => {
  for (const fn of [...(map.get(type) || [])]) fn(ev || { type });
};

function setTimeout(fn, ms) {
  const id = ++seq;
  timers.set(id, { fn, at: now + (Number(ms) || 0) });
  return id;
}
function clearTimeout(id) { timers.delete(id); }
function requestAnimationFrame(fn) {
  const id = ++seq;
  rafs.set(id, fn);
  return id;
}
function cancelAnimationFrame(id) { rafs.delete(id); }
function flushRaf() {
  const batch = [...rafs.values()];
  rafs.clear();
  for (const fn of batch) fn(now);
}
function advance(ms) {
  const target = now + ms;
  while (true) {
    let nextId = null, nextAt = Infinity;
    for (const [id, item] of timers.entries()) {
      if (item.at <= target && item.at < nextAt) { nextAt = item.at; nextId = id; }
    }
    if (nextId == null) break;
    const item = timers.get(nextId);
    timers.delete(nextId);
    now = item.at;
    item.fn();
  }
  now = target;
}

const props = new Map();
const classes = new Set();
const scrollCalls = [];
let resizeDispatches = 0;
let fitCount = 0;
let sendResizeCount = 0;
let state = {
  mobile: true,
  standalone: true,
  hidden: false,
  innerWidth: 390,
  innerHeight: 844,
  clientHeight: 844,
  scrollX: 0,
  scrollY: 0,
  vvWidth: 390,
  vvHeight: 844,
  vvOffsetTop: 0,
  vvOffsetLeft: 0,
  vvScale: 1,
};

const MOBILE_MQ = "(max-width: 820px), (max-width: 980px) and (pointer: coarse), (max-height: 520px) and (pointer: coarse)";
function isMobileView() { return state.mobile; }
const activeTermId = "t1";
const _termPanes = { t1: { sendResize() { sendResizeCount++; } } };
function _paneFit() { fitCount++; }

class Event { constructor(type) { this.type = type; } }
const visualViewport = {
  get width() { return state.vvWidth; },
  get height() { return state.vvHeight; },
  get offsetTop() { return state.vvOffsetTop; },
  get offsetLeft() { return state.vvOffsetLeft; },
  get scale() { return state.vvScale; },
  addEventListener: (t, fn) => add(vvListeners, t, fn),
};

const document = {
  get hidden() { return state.hidden; },
  addEventListener: (t, fn) => add(docListeners, t, fn),
  documentElement: {
    get clientHeight() { return state.clientHeight; },
    style: {
      setProperty: (k, v) => props.set(k, String(v)),
      removeProperty: (k) => props.delete(k),
      getPropertyValue: (k) => props.get(k) || "",
    },
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      toggle: (c, on) => { if (on) classes.add(c); else classes.delete(c); },
      contains: (c) => classes.has(c),
    },
  },
};

const window = {
  visualViewport,
  get navigator() { return { standalone: state.standalone }; },
  get innerWidth() { return state.innerWidth; },
  get innerHeight() { return state.innerHeight; },
  get scrollX() { return state.scrollX; },
  get scrollY() { return state.scrollY; },
  scrollTo: (x, y) => { scrollCalls.push([x, y]); state.scrollX = x; state.scrollY = y; state.vvOffsetLeft = 0; state.vvOffsetTop = 0; },
  addEventListener: (t, fn) => add(winListeners, t, fn),
  dispatchEvent: (ev) => {
    if (ev && ev.type === "resize") resizeDispatches++;
    fire(winListeners, ev.type, ev);
    return true;
  },
  matchMedia: (q) => {
    if (q === "(display-mode: standalone)") return { matches: state.standalone };
    return {
      get matches() { return state.mobile; },
      addEventListener: (_t, fn) => mqListeners.add(fn),
    };
  },
};

const snap = () => ({
  vvh: props.get("--vvh") || null,
  kb: classes.has("kb-open"),
  scrollCalls: scrollCalls.length,
  resizeDispatches,
  fitCount,
  sendResizeCount,
  pendingTimers: timers.size,
  pendingRafs: rafs.size,
});
"""
    proc = subprocess.run(
        ["node", "-e", harness + "\n" + iife + "\n" + script],
        capture_output=True,
        text=True,
        timeout=15,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip())


def test_mobile_viewport_fit_fold_unfold_and_resume_scenarios():
    got = _run_node(r"""
const out = {};
// 1. 初始主屏竖屏态：不锁死像素高度，交回 CSS 100%，不发多余 resize
out.init = snap();

// 2. 合上/展开瞬间 visualViewport 报 0 高度：不写入 --vvh:0px，清除旧状态并安排有限次复算
state.vvHeight = 0;
fire(vvListeners, "resize");
out.zeroTransient = snap();
// 模拟延迟 120ms 后展开完成（872x672），即使系统未再补发 vv.resize 也能自愈
state.innerWidth = 872; state.innerHeight = 672; state.clientHeight = 672;
state.vvWidth = 872; state.vvHeight = 672;
flushRaf();
advance(130);
out.recoveredUnfold = snap();

// 3. 展开首帧 vv.height 滞后留在旧高度 844，而 layoutH 已是 672：不能把 844 写进 maxH 误触 kb-open
state.vvHeight = 844;
fire(vvListeners, "resize");
out.staleOversizedFrame = snap();
state.vvHeight = 672;
fire(vvListeners, "resize");
out.settledAfterOversized = snap();

// 4. 软键盘弹出（672 -> 360）与收起：仍正确写入 --vvh 与 kb-open，收起后归还 100%
state.vvHeight = 360;
fire(vvListeners, "resize");
advance(150);
out.kbOpen = snap();
state.vvHeight = 672;
fire(vvListeners, "resize");
out.kbClose = snap();

// 5. 最小化进入后台 -> 回到前台且带 82px 视口偏移：后台清状态，回前台拉回 scroll(0,0) 并复算
state.vvHeight = 360;
fire(vvListeners, "resize");
state.hidden = true;
fire(docListeners, "visibilitychange");
out.hiddenCleared = snap();
state.hidden = false;
state.vvHeight = 672;
state.scrollY = 82;
state.vvOffsetTop = 82;
fire(docListeners, "visibilitychange");
flushRaf();
advance(350);
out.resumedFromBackground = snap();

// 6. 主屏 PWA 下无键盘但 vv.height 比 layoutH 少 82px（非键盘差值）：不把 #app 压矮留下白边
state.vvHeight = 590;
fire(vvListeners, "resize");
out.standaloneMinorGap = snap();

// 7. 普通 Safari 浏览器工具栏造成 45px 差值：仍按 visualViewport 避让工具栏
state.standalone = false;
state.innerHeight = 715; state.clientHeight = 760; state.vvHeight = 715;
fire(vvListeners, "resize");
out.safariToolbar = snap();

// 8. Android 同宽键盘（innerHeight 与 vvHeight 一同缩到 420）期间触发 window.focus：保持 kb-open
state.standalone = true;
state.innerWidth = 390; state.innerHeight = 844; state.clientHeight = 844;
state.vvWidth = 390; state.vvHeight = 844;
fire(vvListeners, "resize");
state.innerHeight = 420; state.clientHeight = 420; state.vvHeight = 420;
fire(vvListeners, "resize");
fire(winListeners, "focus");
flushRaf();
advance(350);
out.androidKbFocus = snap();

// 9. 双指缩放（scale = 2）：不误判键盘，不强行 scrollTo(0, 0)
state.innerHeight = 844; state.clientHeight = 844; state.vvHeight = 844;
fire(vvListeners, "resize");
const beforeZoomScroll = scrollCalls.length;
state.vvScale = 2; state.vvHeight = 422; state.vvOffsetTop = 120;
fire(vvListeners, "resize");
out.pinchZoom = Object.assign(snap(), { scrollDelta: scrollCalls.length - beforeZoomScroll });
state.vvScale = 1; state.vvOffsetTop = 0;

// 10. 切回桌面宽度（matchMedia 变化，无 vv.resize）：清掉 --vvh 与 kb-open
state.vvHeight = 460;
fire(vvListeners, "resize");
state.mobile = false; state.innerWidth = 1280; state.innerHeight = 800; state.clientHeight = 800;
for (const fn of mqListeners) fn();
flushRaf();
advance(350);
out.desktopExit = snap();

// 11. 回到移动态并由 pageshow 恢复（含 NaN 保护）
state.mobile = true; state.innerWidth = 872; state.innerHeight = 672; state.clientHeight = 672;
state.vvWidth = 872; state.vvHeight = Number.NaN;
fire(winListeners, "pageshow", { persisted: true });
out.nanIgnored = snap();
state.vvHeight = 672;
flushRaf();
advance(500);
out.pageshowRecovered = snap();

console.log(JSON.stringify(out));
""")

    assert got["init"]["vvh"] is None
    assert got["init"]["kb"] is False
    assert got["init"]["resizeDispatches"] == 0

    assert got["zeroTransient"]["vvh"] is None
    assert got["zeroTransient"]["kb"] is False
    assert got["recoveredUnfold"]["vvh"] is None
    assert got["recoveredUnfold"]["kb"] is False
    assert got["recoveredUnfold"]["resizeDispatches"] >= 1

    assert got["staleOversizedFrame"]["vvh"] is None
    assert got["staleOversizedFrame"]["kb"] is False
    assert got["settledAfterOversized"]["vvh"] is None
    assert got["settledAfterOversized"]["kb"] is False

    assert got["kbOpen"]["vvh"] == "360px"
    assert got["kbOpen"]["kb"] is True
    assert got["kbOpen"]["fitCount"] >= 1
    assert got["kbOpen"]["sendResizeCount"] >= 1
    assert got["kbClose"]["vvh"] is None
    assert got["kbClose"]["kb"] is False

    assert got["hiddenCleared"]["vvh"] is None
    assert got["hiddenCleared"]["kb"] is False
    assert got["resumedFromBackground"]["vvh"] is None
    assert got["resumedFromBackground"]["kb"] is False
    assert got["resumedFromBackground"]["scrollCalls"] >= 1

    assert got["standaloneMinorGap"]["vvh"] is None
    assert got["standaloneMinorGap"]["kb"] is False

    assert got["safariToolbar"]["vvh"] == "715px"
    assert got["safariToolbar"]["kb"] is False

    assert got["androidKbFocus"]["vvh"] == "420px"
    assert got["androidKbFocus"]["kb"] is True

    assert got["pinchZoom"]["vvh"] is None
    assert got["pinchZoom"]["kb"] is False
    assert got["pinchZoom"]["scrollDelta"] == 0

    assert got["desktopExit"]["vvh"] is None
    assert got["desktopExit"]["kb"] is False

    assert got["nanIgnored"]["vvh"] is None
    assert got["pageshowRecovered"]["vvh"] is None
    assert got["pageshowRecovered"]["kb"] is False
    assert got["pageshowRecovered"]["pendingTimers"] == 0
    assert got["pageshowRecovered"]["pendingRafs"] == 0


def test_mobile_viewport_fit_standalone_resume_nudge_only_on_abnormal_drop():
    assert shutil.which("node"), "node is required to execute frontend unit tests"
    iife = _extract_mobile_viewport_fit()
    script = r"""
let now = 0, seq = 0;
const timers = new Map();
const winListeners = new Map();
const docListeners = new Map();
const vvListeners = new Map();
const add = (m, t, fn) => { if (!m.has(t)) m.set(t, []); m.get(t).push(fn); };
const fire = (m, t, ev) => { for (const fn of [...(m.get(t) || [])]) fn(ev || { type: t }); };
function setTimeout(fn, ms) { const id = ++seq; timers.set(id, { fn, at: now + (Number(ms) || 0) }); return id; }
function clearTimeout(id) { timers.delete(id); }
function requestAnimationFrame(fn) { return setTimeout(() => fn(now), 16); }
function cancelAnimationFrame(id) { clearTimeout(id); }
function advance(ms) {
  const target = now + ms;
  while (true) {
    let nextId = null, nextAt = Infinity;
    for (const [id, item] of timers.entries()) {
      if (item.at <= target && item.at < nextAt) { nextAt = item.at; nextId = id; }
    }
    if (nextId == null) break;
    const item = timers.get(nextId);
    timers.delete(nextId);
    now = item.at;
    item.fn();
  }
  now = target;
}

const props = new Map();
const classes = new Set();
const logs = [];
const vpHistory = [];
let vpContent = "width=device-width, initial-scale=1";
let state = {
  mobile: true, standalone: true, hidden: false, activeTag: "",
  innerWidth: 867, innerHeight: 669, clientWidth: 867, clientHeight: 669,
  vvWidth: 867, vvHeight: 669, vvOffsetTop: 0, vvOffsetLeft: 0, vvScale: 1,
};

const MOBILE_MQ = "(max-width: 980px)";
function isMobileView() { return state.mobile; }
function deskLog(...args) { logs.push(args.join(" ")); }
class Event { constructor(type) { this.type = type; } }
const appWidthHistory = [];
let appWidthVal = "";
let blurCalls = 0;
const appEl = {
  style: {
    get width() { return appWidthVal; },
    set width(v) { appWidthVal = String(v); appWidthHistory.push(appWidthVal); },
    removeProperty: (k) => { if (k === "width") { appWidthVal = ""; appWidthHistory.push(""); } },
  },
};
const vpMeta = {
  getAttribute: (k) => k === "content" ? vpContent : null,
  setAttribute: (k, v) => {
    if (k !== "content") return;
    vpContent = String(v);
    vpHistory.push({ at: now, content: vpContent, appWidth: appWidthVal });
    if (vpContent.includes("viewport-fit=cover") && !state.blockFirstHeal) {
      state.innerHeight = 669; state.clientHeight = 669; state.vvHeight = 669;
    }
  },
};
const document = {
  get hidden() { return state.hidden; },
  get activeElement() {
    if (!state.activeTag) return null;
    return {
      tagName: state.activeTag,
      isContentEditable: state.activeTag === "DIV",
      blur: () => { blurCalls++; state.activeTag = ""; },
    };
  },
  addEventListener: (t, fn) => add(docListeners, t, fn),
  querySelector: (sel) => sel === 'meta[name="viewport"]' ? vpMeta : null,
  getElementById: (id) => id === "app" ? appEl : null,
  documentElement: {
    get clientWidth() { return state.clientWidth; },
    get clientHeight() { return state.clientHeight; },
    get offsetHeight() { return state.clientHeight; },
    style: {
      setProperty: (k, v) => props.set(k, String(v)),
      removeProperty: (k) => props.delete(k),
      getPropertyValue: (k) => props.get(k) || "",
    },
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      toggle: (c, on) => { if (on) classes.add(c); else classes.delete(c); },
      contains: (c) => classes.has(c),
    },
  },
};
const visualViewport = {
  get width() { return state.vvWidth; },
  get height() { return state.vvHeight; },
  get offsetTop() { return state.vvOffsetTop; },
  get offsetLeft() { return state.vvOffsetLeft; },
  get scale() { return state.vvScale; },
  addEventListener: (t, fn) => add(vvListeners, t, fn),
};
const window = {
  visualViewport,
  get navigator() { return { standalone: state.standalone }; },
  get innerWidth() { return state.innerWidth; },
  get innerHeight() { return state.innerHeight; },
  scrollX: 0, scrollY: 0,
  scrollTo: () => {},
  addEventListener: (t, fn) => add(winListeners, t, fn),
  dispatchEvent: (ev) => { fire(winListeners, ev.type, ev); return true; },
  matchMedia: (q) => ({ matches: q === "(display-mode: standalone)" ? state.standalone : state.mobile, addEventListener() {} }),
};
""" + iife + r"""
const out = {};

// 1. 正常高度（867x669）回前台：不触发 viewport-fit 切换，零跳变、无临时日志
fire(winListeners, "blur");
fire(winListeners, "focus");
advance(500);
out.healthyResumeVp = vpHistory.splice(0);
out.healthyLogs = logs.splice(0);

// 2. 展开态回前台掉高 82pt（669 -> 587）：经 36ms 定时器轻触并还原（不依赖 rAF）
state.innerHeight = 587; state.clientHeight = 587; state.vvHeight = 587;
fire(winListeners, "blur");
fire(winListeners, "focus");
advance(600);
out.dropResumeVp = vpHistory.splice(0);
out.dropResumeEndVp = vpContent;
out.dropResumeHeight = state.innerHeight;

// 3. 打开会话触发幽灵焦点（无软键盘弹出，vvHeight === innerHeight === 587）且载入期间最小化重开：
//    纠偏前先 blur 幽灵焦点避免 iOS 误弹软键盘，同时锁定 #app 宽度避免横向晃动
state.activeTag = "DIV";
const blurBeforeGhost = blurCalls;
state.blockFirstHeal = true;
state.innerHeight = 587; state.clientHeight = 587; state.vvHeight = 587;
fire(winListeners, "blur");
fire(winListeners, "focus");
advance(80);
state.blockFirstHeal = false;
advance(900);
out.ghostBlurred = blurCalls - blurBeforeGhost;
out.loadingRetryHeight = state.innerHeight;
out.loadingRetryCount = vpHistory.length;
vpHistory.splice(0);
state.innerHeight = 587; state.clientHeight = 587; state.vvHeight = 587;
window._cdViewportHeal();
advance(600);
out.revealHealVp = vpHistory.splice(0);
out.revealHealHeight = state.innerHeight;
out.appWidthAfterHeal = appWidthVal;
state.activeTag = "";

// 4. focus 当刻还是 669，延迟 200ms 才掉到 587：420ms 复查能兜住并拉回 669
fire(winListeners, "blur");
fire(winListeners, "focus");
advance(200);
state.innerHeight = 587; state.clientHeight = 587; state.vvHeight = 587;
advance(700);
out.delayedDropVp = vpHistory.splice(0);
out.delayedDropHeight = state.innerHeight;

// 5. 轻触中途切回后台：立即还原 viewport meta，不能残留 viewport-fit=cover
state.innerHeight = 587; state.clientHeight = 587; state.vvHeight = 587;
state.hidden = true;
fire(docListeners, "visibilitychange");
state.hidden = false;
fire(docListeners, "visibilitychange");
out.midVp = vpContent;
state.hidden = true;
fire(docListeners, "visibilitychange");
out.afterAbortVp = vpContent;
state.hidden = false;
state.innerHeight = 669; state.clientHeight = 669; state.vvHeight = 669;
vpHistory.splice(0);

// 6. 软键盘真实弹出（Android 掉高 >160 或 iOS innerHeight=669/vvHeight=350）：不触发 viewport 切换
state.innerHeight = 360; state.clientHeight = 360; state.vvHeight = 360;
fire(winListeners, "blur");
fire(winListeners, "focus");
advance(600);
out.largeKbDropVp = vpHistory.splice(0);

state.activeTag = "TEXTAREA";
const blurBeforeKb = blurCalls;
state.innerHeight = 587; state.clientHeight = 587; state.vvHeight = 350;
fire(winListeners, "blur");
fire(winListeners, "focus");
advance(600);
out.iosKbOpenVp = vpHistory.splice(0);
out.kbBlurDelta = blurCalls - blurBeforeKb;
state.activeTag = "";

// 7. 非 standalone 浏览器：即使掉高 82pt 也不改 viewport meta
state.standalone = false;
state.innerHeight = 587; state.clientHeight = 587; state.vvHeight = 587;
fire(winListeners, "blur");
fire(winListeners, "focus");
advance(600);
out.browserVp = vpHistory.splice(0);
out.allLogs = logs.splice(0);
out.finalAppWidth = appWidthVal;
out.pendingTimers = timers.size;

console.log(JSON.stringify(out));
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=15, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout.strip())

    assert got["healthyResumeVp"] == []
    assert got["healthyLogs"] == []

    assert [x["content"] for x in got["dropResumeVp"]] == [
        "width=device-width, initial-scale=1, viewport-fit=cover",
        "width=device-width, initial-scale=1",
    ]
    assert got["dropResumeVp"][0]["appWidth"] == "867px"
    assert got["dropResumeVp"][1]["at"] - got["dropResumeVp"][0]["at"] == 36
    assert got["dropResumeEndVp"] == "width=device-width, initial-scale=1"
    assert got["dropResumeHeight"] == 669

    assert got["ghostBlurred"] >= 1
    assert got["loadingRetryHeight"] == 669
    assert got["loadingRetryCount"] >= 4
    assert [x["content"] for x in got["revealHealVp"]] == [
        "width=device-width, initial-scale=1, viewport-fit=cover",
        "width=device-width, initial-scale=1",
    ]
    assert got["revealHealVp"][0]["appWidth"] == "867px"
    assert got["revealHealHeight"] == 669
    assert got["appWidthAfterHeal"] == ""

    assert [x["content"] for x in got["delayedDropVp"]] == [
        "width=device-width, initial-scale=1, viewport-fit=cover",
        "width=device-width, initial-scale=1",
    ]
    assert got["delayedDropHeight"] == 669

    assert "viewport-fit=cover" in got["midVp"]
    assert got["afterAbortVp"] == "width=device-width, initial-scale=1"

    assert got["largeKbDropVp"] == []
    assert got["iosKbOpenVp"] == []
    assert got["kbBlurDelta"] == 0
    assert got["browserVp"] == []
    assert got["allLogs"] == []
    assert got["finalAppWidth"] == ""
    assert got["pendingTimers"] == 0

    chat_page = (ROOT / "frontend/app-chat-page.js").read_text(encoding="utf-8")
    assert "window._cdViewportHeal" in chat_page
    assert "if (!hsPhoneInput()) setTimeout(() => v.inp && v.inp.focus(), 60);" in chat_page
    assert "if (!hsPhoneInput()) setTimeout(() => { if (v && v.inp) v.inp.focus(); }, 60);" in chat_page

    index_html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    assert 'content="width=device-width, initial-scale=1, viewport-fit=cover"' in index_html
    assert "padding-left: env(safe-area-inset-left);" in CSS
    assert "padding-right: env(safe-area-inset-right);" in CSS
    assert "left: calc(10px + env(safe-area-inset-left));" in CSS


@pytest.mark.desktop
@_native_webkit
def test_native_webkit_foldable_zero_height_never_blanks_main_and_keeps_draft(webkit):
    iife = _extract_mobile_viewport_fit()
    webkit("", f"""
async function run() {{
  const css = {json.dumps(CSS)}.replaceAll('(pointer: coarse)', '(min-width: 0px)');
  const f = document.createElement('iframe');
  f.style.cssText = 'position:fixed;left:0;top:0;width:390px;height:844px;border:0;';
  document.body.appendChild(f);
  const d = f.contentDocument;
  const w = f.contentWindow;
  d.open();
  d.write('<!doctype html><html lang="zh"><head><style>' + css + '</style></head>'
    + '<body><div id="app"><div id="top-nav"><button id="tn-side">S</button></div>'
    + '<aside id="panel"></aside><main id="main"><div id="main-stage">'
    + '<div id="overlay" class="open hs-head"><div id="overlay-head">Caroline</div>'
    + '<div id="overlay-body"><main class="overlay-content hs-page">'
    + '<div class="hs-wrap"><div class="hs-body"><div class="hs-stream hs-col">'
    + '<p class="hs-text md">折叠屏展开后正文保持可见</p></div></div></div>'
    + '<div class="hs-composer"><div class="hs-box hs-col">'
    + '<div id="draft" class="hs-inp" contenteditable="true">未发送草稿</div>'
    + '</div></div></main></div></div></div></main></div></body></html>');
  d.close();
  await new Promise(r => setTimeout(r, 20));

  let vvState = {{ width: 390, height: 844, offsetTop: 0, offsetLeft: 0, scale: 1 }};
  const vvHandlers = {{ resize: [], scroll: [] }};
  Object.defineProperty(w, 'visualViewport', {{
    configurable: true,
    value: {{
      get width() {{ return vvState.width; }},
      get height() {{ return vvState.height; }},
      get offsetTop() {{ return vvState.offsetTop; }},
      get offsetLeft() {{ return vvState.offsetLeft; }},
      get scale() {{ return vvState.scale; }},
      addEventListener(type, fn) {{ (vvHandlers[type] || (vvHandlers[type] = [])).push(fn); }},
    }},
  }});
  Object.defineProperty(w.navigator, 'standalone', {{ configurable: true, value: true }});
  w.MOBILE_MQ = "(max-width: 820px), (max-width: 980px), (max-height: 520px)";
  w.isMobileView = () => w.innerWidth <= 980;
  w._termPanes = {{}};
  w.activeTermId = "";
  w._paneFit = () => {{}};
  w.eval({json.dumps(iife)});

  const appRect = () => Math.round(d.getElementById('app').getBoundingClientRect().height);
  const mainRect = () => Math.round(d.getElementById('main').getBoundingClientRect().height);
  const fireVV = (type) => vvHandlers[type].forEach(fn => fn());

  // 折叠过渡期上报 0 高度：#app 和 #main 不得塌成 0
  vvState.height = 0;
  fireVV('resize');
  if (appRect() < 800 || mainRect() < 800) throw Error('collapsed during zero transient: ' + appRect() + '/' + mainRect());

  // 展开为 872x672
  f.style.width = '872px';
  f.style.height = '672px';
  vvState.width = 872;
  vvState.height = 672;
  w.dispatchEvent(new w.Event('orientationchange'));
  await new Promise(r => setTimeout(r, 360));
  if (Math.abs(appRect() - 672) > 2 || Math.abs(mainRect() - 672) > 2)
    throw Error('unfolded height wrong: ' + appRect() + '/' + mainRect());
  if (d.documentElement.classList.contains('kb-open'))
    throw Error('false kb-open after unfold');

  // 软键盘弹出：--vvh 与 kb-open 仍正常生效
  vvState.height = 360;
  fireVV('resize');
  if (Math.abs(appRect() - 360) > 2 || !d.documentElement.classList.contains('kb-open'))
    throw Error('keyboard fit broken: ' + appRect() + ' kb=' + d.documentElement.classList.contains('kb-open'));

  // 收起键盘且不丢草稿
  vvState.height = 672;
  fireVV('resize');
  if (Math.abs(appRect() - 672) > 2 || d.documentElement.classList.contains('kb-open'))
    throw Error('keyboard restore broken: ' + appRect());
  if (d.getElementById('draft').textContent !== '未发送草稿')
    throw Error('draft lost');
  f.remove();
}}
""", 1000, 900)


def test_keyboard_publishes_full_height_and_clears_it_when_closed():
    result = _run_node(r"""
      state.vvHeight = 500;
      fire(vvListeners, "resize"); flushRaf(); advance(400);
      const open = [props.get("--vvh"), props.get("--vvh-full")];
      state.vvHeight = 844;
      fire(vvListeners, "resize"); flushRaf(); advance(400);
      const closed = [props.has("--vvh"), props.has("--vvh-full")];
      // Android：整屏高度也随键盘缩小，基准仍是弹出前的高度
      state.vvHeight = state.innerHeight = state.clientHeight = 500;
      fire(vvListeners, "resize"); flushRaf(); advance(400);
      console.log(JSON.stringify({ open, closed, android: [props.get("--vvh"), props.get("--vvh-full")] }));
    """)
    assert result == {"open": ["500px", "844px"], "closed": [False, False], "android": ["500px", "844px"]}


@_native_webkit
def test_native_webkit_browser_blank_page_stays_put_when_keyboard_opens(webkit):
    """键盘只压矮外框；空白页图标不移动，也不盖住地址栏（2026-12-23 用户要求）。"""
    body = """<div id="app"><div id="main"><div class="browser-host" style="flex:1;min-width:0;display:flex;flex-direction:column">
      <div class="br-bar" style="flex:none"><input class="br-url"></div>
      <div class="br-view"><div class="br-empty"><div class="br-new-page"><div class="br-empty-mark" style="height:32px"></div>
      <div class="br-empty-title">浏览并验证</div><div class="br-empty-desc">在上方输入网址开始浏览</div></div></div></div>
      </div></div></div>"""
    webkit(body, r"""
async function run() {
  const root = document.documentElement, full = root.clientHeight;
  const rect = (s) => document.querySelector(s).getBoundingClientRect();
  const before = rect(".br-empty-mark").top;
  for (const h of [full - 300, full - 440]) {
    root.style.setProperty("--vvh", h + "px");
    root.style.setProperty("--vvh-full", full + "px");
    if (Math.abs(rect("#app").height - h) > 1) throw Error("外框没有随键盘变矮");
    const top = rect(".br-empty-mark").top;
    if (Math.abs(top - before) > 0.5) throw Error(`图标移动 ${before} -> ${top}`);
    if (top < rect(".br-bar").bottom) throw Error("图标盖住地址栏");
  }
}
""", width=390, height=844)
